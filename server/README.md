# Transit Backend (`transit.vidur.us`)

Flask backend for live SF Muni arrivals (511.org SIRI StopMonitoring) and Morning Wire RSS feeds for [vidur.us](https://vidur.us).

## Endpoints

- `GET /` — Standalone nearby bus display
- `GET /health` — Health check & cache status JSON
- `GET /updateData` — Live SF Muni arrivals (90s cached SF snapshot). Defaults to 10 verified stops near 1626 Pierce St; pass `?stops=id1,id2,...` to query specific SFMTA stop IDs.
- `GET /feeds` — 30-minute cached RSS aggregator (F1, NFL, EDM/Rap/Psych Rock)

## Environment Variables

- `TRANSIT_API_KEY` (required) — 511.org Open Data token from <https://511.org/open-data/token>
- `PORT` (optional, default `8080`) — HTTP listen port
- `CORS_ORIGINS` (optional) — Extra comma-separated CORS origins in addition to `https://vidur.us` and `https://vidurm09.github.io`
- `TRANSIT_CACHE_TTL` (optional, default `90`) — Seconds to cache 511.org SF snapshot
- `FEEDS_CACHE_TTL` (optional, default `1800`) — Seconds to cache `/feeds` RSS output

## Local Development

```bash
python3 -m venv server/.venv
source server/.venv/bin/activate
pip install -r server/requirements.txt

export TRANSIT_API_KEY="your-511-org-token"
gunicorn --chdir server --bind 0.0.0.0:8080 --workers 1 --threads 4 server:app
```

## Docker

```bash
docker build -t transit .
docker run --rm -p 8080:8080 -e TRANSIT_API_KEY="your-511-org-token" transit
```