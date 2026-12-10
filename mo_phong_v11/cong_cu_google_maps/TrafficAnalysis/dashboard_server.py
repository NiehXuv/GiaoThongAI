from __future__ import annotations

import argparse
import csv
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


APP_DIR = Path(__file__).resolve().parent
CAPTURE_DIR = APP_DIR.parent / "data" / "GoogleMapsTraffic"
OUTPUT_DIR = CAPTURE_DIR / "analysis_output"
REGIONS_PATH = APP_DIR / "traffic_segments.json"
STATIC_FILES = {
    "/": (APP_DIR / "dashboard.html", "text/html; charset=utf-8"),
    "/dashboard.css": (APP_DIR / "dashboard.css", "text/css; charset=utf-8"),
    "/dashboard.js": (
        APP_DIR / "dashboard.js",
        "text/javascript; charset=utf-8",
    ),
}


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def load_dashboard_data() -> dict[str, Any]:
    regions_data: dict[str, Any] = {}
    if REGIONS_PATH.is_file():
        regions_data = json.loads(REGIONS_PATH.read_text(encoding="utf-8"))
    details = _read_csv(OUTPUT_DIR / "traffic_by_capture.csv")
    summary = _read_csv(OUTPUT_DIR / "traffic_by_period.csv")

    latest_image: str | None = None
    latest_timestamp = ""
    for row in details:
        timestamp = row.get("captured_at_local", "")
        if timestamp > latest_timestamp:
            latest_timestamp = timestamp
            latest_image = row.get("image")
    image_path = CAPTURE_DIR / latest_image if latest_image else None
    if image_path and not image_path.is_file():
        latest_image = None

    return {
        "regions": regions_data.get("regions", {}),
        "referenceImageSize": regions_data.get("referenceImageSize"),
        "details": details,
        "summary": summary,
        "latestImage": latest_image,
        "latestTimestamp": latest_timestamp,
    }


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "TrafficDashboard/1.0"

    def do_GET(self) -> None:
        request_path = urlparse(self.path).path
        if request_path == "/api/data":
            self._send_json(load_dashboard_data())
            return
        if request_path == "/api/latest-image":
            self._serve_latest_image()
            return
        static = STATIC_FILES.get(request_path)
        if static:
            path, content_type = static
            if not path.is_file():
                self.send_error(404, "Dashboard asset not found")
                return
            self._send_bytes(path.read_bytes(), content_type)
            return
        self.send_error(404, "Not found")

    def _serve_latest_image(self) -> None:
        data = load_dashboard_data()
        image_name = data["latestImage"]
        if not image_name:
            self.send_error(404, "No captured image is available")
            return
        image_path = (CAPTURE_DIR / image_name).resolve()
        if image_path.parent != CAPTURE_DIR.resolve() or not image_path.is_file():
            self.send_error(404, "Latest image is unavailable")
            return
        content_type = mimetypes.guess_type(image_path.name)[0] or "image/png"
        self._send_bytes(image_path.read_bytes(), content_type)

    def _send_json(self, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8")

    def _send_bytes(self, body: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[dashboard] {self.address_string()} {format % args}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Local traffic analysis dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    print(f"Traffic dashboard: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping traffic dashboard.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
