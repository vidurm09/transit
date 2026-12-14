import json
import os
import sys
from collections import defaultdict

import requests
from dateutil import parser, tz

API_URL = "https://api.511.org/transit/StopMonitoring"
DEFAULT_STOP_IDS = [
    "14434", "14435",  # 24 Divisadero (Divisadero & Sutter)
    "14640", "14641",  # 22 Fillmore (Fillmore & Sutter)
    "17954", "14295",  # 38 / 38R Geary (Geary & Fillmore)
    "14761", "14760",  # 38 Geary (Geary & Scott)
    "13885", "13884",  # 1 California (California & Pierce)
]


def convert_time(old_date: str) -> str:
    pst_timezone = tz.gettz("America/Los_Angeles")
    parsed_datetime = parser.parse(old_date)
    pst_datetime = parsed_datetime.astimezone(pst_timezone)
    return pst_datetime.strftime("%-I:%M %p")


def main() -> None:
    api_key = os.environ.get("TRANSIT_API_KEY", "").strip()
    if not api_key:
        print("Error: TRANSIT_API_KEY environment variable is not set.", file=sys.stderr)
        sys.exit(1)

    stop_ids = set(sys.argv[1:] or DEFAULT_STOP_IDS)

    response = requests.get(
        API_URL,
        params={"agency": "SF", "api_key": api_key},
        timeout=10,
    )
    response.raise_for_status()
    data = json.loads(response.content.decode("utf-8-sig"))

    visits = (
        data.get("ServiceDelivery", {})
        .get("StopMonitoringDelivery", {})
        .get("MonitoredStopVisit", [])
    )

    grouped_data = defaultdict(lambda: defaultdict(list))
    for visit in visits:
        stop_id = str(visit.get("MonitoringRef", ""))
        if stop_id not in stop_ids:
            continue
        journey = visit.get("MonitoredVehicleJourney", {})
        call = journey.get("MonitoredCall", {})
        arrival = (
            call.get("ExpectedArrivalTime")
            or call.get("ExpectedDepartureTime")
            or call.get("AimedArrivalTime")
        )
        bus_line = journey.get("LineRef")
        if not arrival or not bus_line:
            continue
        key = (stop_id, bus_line)
        grouped_data[key]["stopId"] = stop_id
        grouped_data[key]["stopPointName"] = call.get("StopPointName", "")
        grouped_data[key]["busLine"] = bus_line
        grouped_data[key]["estimatedArrivalTimes"].append(convert_time(arrival))

    formatted_data = [
        {
            "stopId": entry["stopId"],
            "stopPointName": entry["stopPointName"],
            "busLine": entry["busLine"],
            "estimatedArrivalTimes": entry["estimatedArrivalTimes"],
        }
        for entry in grouped_data.values()
    ]
    sorted_data = sorted(formatted_data, key=lambda x: (x["busLine"], x["stopId"]))
    print(json.dumps(sorted_data, indent=2))


if __name__ == "__main__":
    main()
