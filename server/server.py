from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import defaultdict

import requests
from flask import Flask, jsonify, make_response, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

try:
    from server.feeds import fetch_all_feeds
except ImportError:
    from feeds import fetch_all_feeds

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

API_511_URL = "https://api.511.org/transit/StopMonitoring"
API_511_TIMEOUT = float(os.environ.get("TRANSIT_API_TIMEOUT", "10"))
TRANSIT_CACHE_TTL = int(os.environ.get("TRANSIT_CACHE_TTL", "90"))
FEEDS_CACHE_TTL = int(os.environ.get("FEEDS_CACHE_TTL", "1800"))

# 10 verified SFMTA stops near 1626 Pierce St, San Francisco:
#   24 Divisadero (Divisadero & Sutter): 14434 (NB), 14435 (SB)
#   22 Fillmore (Fillmore & Sutter):     14640 (NB), 14641 (SB)
#   38 / 38R Geary (Geary & Fillmore):   17954 (EB), 14295 (WB)
#   38 Geary (Geary & Scott):            14761 (EB), 14760 (WB)
#   1 California (California & Pierce):  13885 (EB), 13884 (WB)
DEFAULT_STOP_IDS = [
    "14434", "14435",
    "14640", "14641",
    "17954", "14295",
    "14761", "14760",
    "13885", "13884",
]

DEFAULT_CORS_ORIGINS = {
    "https://vidur.us",
    "https://vidurm09.github.io",
}
_extra_origins = {
    o.strip().rstrip("/")
    for o in os.environ.get("CORS_ORIGINS", "").split(",")
    if o.strip()
}
ALLOWED_CORS_ORIGINS = DEFAULT_CORS_ORIGINS | _extra_origins

STOP_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")

_transit_lock = threading.Lock()
_transit_cache: dict = {"visits": None, "fetched_at": 0.0}

_feeds_lock = threading.Lock()
_feeds_cache: dict = {"data": None, "fetched_at": 0.0}


def get_api_key() -> str:
    return os.environ.get("TRANSIT_API_KEY", "").strip()


@app.before_request
def handle_cors_preflight():
    if request.method == "OPTIONS":
        resp = make_response("", 204)
        return resp
    return None


@app.after_request
def apply_cors_headers(response):
    origin = request.headers.get("Origin", "").rstrip("/")
    if origin in ALLOWED_CORS_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Max-Age"] = "86400"
        response.headers.add("Vary", "Origin")
    return response


def parse_stop_ids(raw_stops: str | None) -> list[str]:
    if not raw_stops:
        return list(DEFAULT_STOP_IDS)
    seen: set[str] = set()
    parsed: list[str] = []
    for token in raw_stops.split(","):
        stop_id = token.strip()
        if stop_id and STOP_ID_RE.match(stop_id) and stop_id not in seen:
            seen.add(stop_id)
            parsed.append(stop_id)
    return parsed or list(DEFAULT_STOP_IDS)


def fetch_sf_visits_from_511(api_key: str) -> list[dict]:
    response = requests.get(
        API_511_URL,
        params={"agency": "SF", "api_key": api_key},
        timeout=API_511_TIMEOUT,
    )
    response.raise_for_status()
    payload = json.loads(response.content.decode("utf-8-sig"))
    visits = (
        payload.get("ServiceDelivery", {})
        .get("StopMonitoringDelivery", {})
        .get("MonitoredStopVisit", [])
    )
    if not isinstance(visits, list):
        return []
    return visits


def get_cached_sf_visits() -> tuple[list[dict] | None, str | None, int]:
    """Return (visits, error_message, status_code) using a 90s in-memory snapshot."""
    now = time.monotonic()
    if _transit_cache["visits"] is not None and (now - _transit_cache["fetched_at"]) < TRANSIT_CACHE_TTL:
        return _transit_cache["visits"], None, 200

    api_key = get_api_key()
    if not api_key:
        logger.error("TRANSIT_API_KEY is not configured.")
        return None, "TRANSIT_API_KEY is not configured on the server.", 503

    with _transit_lock:
        now = time.monotonic()
        if _transit_cache["visits"] is not None and (now - _transit_cache["fetched_at"]) < TRANSIT_CACHE_TTL:
            return _transit_cache["visits"], None, 200

        try:
            visits = fetch_sf_visits_from_511(api_key)
            _transit_cache["visits"] = visits
            _transit_cache["fetched_at"] = time.monotonic()
            return visits, None, 200
        except requests.Timeout:
            logger.warning("511.org StopMonitoring request timed out after %.1fs", API_511_TIMEOUT)
            if _transit_cache["visits"] is not None:
                return _transit_cache["visits"], None, 200
            return None, "Upstream 511.org API timed out.", 504
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            logger.warning("511.org StopMonitoring request failed (status=%s)", status)
            if _transit_cache["visits"] is not None:
                return _transit_cache["visits"], None, 200
            return None, "Upstream 511.org API request failed.", 502
        except (ValueError, KeyError, TypeError) as exc:
            logger.warning("Failed to parse 511.org StopMonitoring response: %s", exc)
            if _transit_cache["visits"] is not None:
                return _transit_cache["visits"], None, 200
            return None, "Invalid response from upstream 511.org API.", 502


def filter_and_format_visits(visits: list[dict], desired_stop_ids: list[str]) -> list[dict]:
    desired_set = set(desired_stop_ids)
    grouped: dict[tuple[str, str], dict] = defaultdict(
        lambda: {
            "stopId": "",
            "stopPointName": "",
            "busLine": "",
            "destinationName": "",
            "estimatedArrivalTimes": [],
        }
    )

    for visit in visits:
        stop_id = str(visit.get("MonitoringRef", ""))
        if stop_id not in desired_set:
            continue

        journey = visit.get("MonitoredVehicleJourney") or {}
        call = journey.get("MonitoredCall") or {}
        bus_line = journey.get("LineRef")
        arrival_time = (
            call.get("ExpectedArrivalTime")
            or call.get("ExpectedDepartureTime")
            or call.get("AimedArrivalTime")
        )
        if not bus_line or not arrival_time:
            continue

        destination = call.get("DestinationDisplay") or journey.get("DestinationName") or ""
        if isinstance(destination, list):
            destination = destination[0] if destination else ""

        key = (stop_id, str(bus_line))
        entry = grouped[key]
        entry["stopId"] = stop_id
        entry["stopPointName"] = call.get("StopPointName") or ""
        entry["busLine"] = str(bus_line)
        entry["destinationName"] = str(destination)
        entry["estimatedArrivalTimes"].append(arrival_time)

    formatted = []
    for entry in grouped.values():
        formatted.append(
            {
                "stopId": entry["stopId"],
                "stopPointName": entry["stopPointName"],
                "busLine": entry["busLine"],
                "estimatedArrivalTimes": sorted(entry["estimatedArrivalTimes"]),
                "destinationName": entry["destinationName"],
            }
        )

    return sorted(formatted, key=lambda x: (x["busLine"], x["stopId"]))


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/health")
def health():
    now = time.monotonic()
    transit_age = (
        round(now - _transit_cache["fetched_at"], 1)
        if _transit_cache["visits"] is not None
        else None
    )
    feeds_age = (
        round(now - _feeds_cache["fetched_at"], 1)
        if _feeds_cache["data"] is not None
        else None
    )
    return jsonify(
        {
            "status": "ok",
            "apiKeyConfigured": bool(get_api_key()),
            "defaultStops": DEFAULT_STOP_IDS,
            "transitCacheAgeSec": transit_age,
            "feedsCacheAgeSec": feeds_age,
        }
    )


@app.route("/updateData")
def update_data():
    desired_stop_ids = parse_stop_ids(request.args.get("stops"))
    visits, error_msg, status_code = get_cached_sf_visits()
    if error_msg is not None or visits is None:
        return jsonify({"error": error_msg or "Unable to fetch transit data."}), status_code
    return jsonify(filter_and_format_visits(visits, desired_stop_ids))


@app.route("/feeds")
def feeds():
    now = time.monotonic()
    if _feeds_cache["data"] is not None and (now - _feeds_cache["fetched_at"]) < FEEDS_CACHE_TTL:
        return jsonify(_feeds_cache["data"])

    with _feeds_lock:
        now = time.monotonic()
        if _feeds_cache["data"] is not None and (now - _feeds_cache["fetched_at"]) < FEEDS_CACHE_TTL:
            return jsonify(_feeds_cache["data"])

        data = fetch_all_feeds()
        if data.get("items"):
            _feeds_cache["data"] = data
            _feeds_cache["fetched_at"] = time.monotonic()
            return jsonify(data)

        if _feeds_cache["data"] is not None:
            return jsonify(_feeds_cache["data"])

        return jsonify({"error": "Unable to fetch RSS feeds right now.", "items": []}), 502


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
