"""Standalone HTTP + SSE server for TrafficViz3D Digital Twin."""
import argparse
import json
import mimetypes
import os
import queue
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
VIZ_ROOT = os.path.dirname(HERE)
PROJECT_ROOT = os.path.dirname(VIZ_ROOT)
SIM_DIR = os.path.join(PROJECT_ROOT, "mo_phong_v11")
if VIZ_ROOT not in sys.path:
    sys.path.insert(0, VIZ_ROOT)
if SIM_DIR not in sys.path:
    sys.path.insert(0, SIM_DIR)

import gui_helper
import monitor
import scenarios as SC
import tod_signals
from backend.network_export import get_network_data
from backend.viz_session import VizSession, clamp_traffic_scale, resolve_scaled_scenario

DIST_DIR = os.path.join(VIZ_ROOT, "frontend", "dist")
CLASSIC_HTML = os.path.join(SIM_DIR, "gui", "index.html")

STATE = {"session": None}
LOCK = threading.Lock()

mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("application/javascript", ".js")


class VizHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra_headers=None):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _serve_static(self, rel_path):
        clean = rel_path.lstrip("/") or "index.html"
        target = os.path.normpath(os.path.join(DIST_DIR, clean))
        if not target.startswith(os.path.normpath(DIST_DIR)):
            self._send(403, "Forbidden", "text/plain")
            return
        if os.path.isdir(target):
            target = os.path.join(target, "index.html")
        if not os.path.exists(target):
            # SPA fallback to index.html if built, else helpful message
            idx = os.path.join(DIST_DIR, "index.html")
            if clean == "index.html" or not os.path.exists(idx):
                self._send(
                    404,
                    "Frontend chưa được build. Chạy: cd TrafficViz3D/frontend && npm run build (hoặc npm run dev).",
                    "text/plain; charset=utf-8",
                )
                return
            target = idx
        ctype, _ = mimetypes.guess_type(target)
        if target.endswith(".glb"):
            ctype = "model/gltf-binary"
        elif target.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif target.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif target.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        with open(target, "rb") as f:
            data = f.read()
        cache = "public, max-age=3600" if target.endswith(".glb") else "no-store"
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _handle_sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        attached_session = None
        sub_q = None
        try:
            while True:
                cur_session = STATE["session"]
                if cur_session is not attached_session:
                    if attached_session is not None and sub_q is not None:
                        attached_session.remove_subscriber(sub_q)
                    attached_session = cur_session
                    sub_q = attached_session.add_subscriber() if attached_session else None

                if sub_q is None:
                    self.wfile.write(b": idle\n\n")
                    self.wfile.flush()
                    threading.Event().wait(0.4)
                    continue

                try:
                    msg = sub_q.get(timeout=1.5)
                    self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            if attached_session is not None and sub_q is not None:
                attached_session.remove_subscriber(sub_q)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/api/network":
            self._send(200, json.dumps(get_network_data(), ensure_ascii=False))
        elif u.path == "/api/stream":
            self._handle_sse()
        elif u.path == "/api/scenarios":
            self._send(
                200,
                json.dumps(
                    dict(
                        scenarios=gui_helper.scenario_list(),
                        algos=gui_helper.ALGOS,
                        evmodes=gui_helper.EVMODES,
                        baselines=gui_helper.BASELINES,
                        custom_defaults=SC.CUSTOM_DEFAULT,
                        kinds=[[k, v] for k, v in monitor.KIND_VI.items()],
                    ),
                    ensure_ascii=False,
                ),
            )
        elif u.path == "/api/tod":
            g = lambda k, d: q.get(k, [d])[0]
            p = dict(tod_mode=g("mode", "scenario"), clock=g("clock", "07:30"), day=g("day", "weekday"))
            try:
                custom = json.loads(g("custom", "null"))
                ts = clamp_traffic_scale(g("traffic_scale", "1.0"))
                scn = resolve_scaled_scenario(g("scenario", "s01_hai_den"), custom, ts)
                txt = monitor.tod_text(scn, monitor.tod_arg(p)) + "\n" + monitor.demand_text(scn, monitor.tod_arg(p))
            except Exception as ex:
                txt = f"Lỗi đèn theo giờ: {ex}"
            self._send(200, json.dumps(dict(text=txt), ensure_ascii=False))
        elif u.path == "/api/live":
            try:
                self._send(200, json.dumps(gui_helper.live_status(), ensure_ascii=False))
            except Exception as ex:
                self._send(200, json.dumps(dict(error=str(ex)), ensure_ascii=False))
        elif u.path == "/api/state":
            s = STATE["session"]
            if s is None:
                self._send(200, json.dumps(dict(phase="idle")))
            else:
                self._send(200, json.dumps(s.snapshot(int(q.get("since", ["0"])[0])), ensure_ascii=False))
        elif u.path == "/report.html":
            s = STATE["session"]
            if s is None:
                self._send(404, "Chưa có phiên chạy nào.", "text/plain; charset=utf-8")
            else:
                self._send(200, gui_helper.report_html(s.snapshot(0)), "text/html; charset=utf-8")
        elif u.path == "/classic":
            self._send(200, open(CLASSIC_HTML, "rb").read(), "text/html; charset=utf-8")
        else:
            self._serve_static(u.path)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(n) or b"{}")
        u = urlparse(self.path)
        if u.path == "/api/start":
            with LOCK:
                old = STATE["session"]
                if old is not None:
                    old.command("stop")
                    old.thread.join(timeout=15)
                p = dict(
                    scenario=data["scenario"],
                    seed=int(data.get("seed", 1)),
                    baseline=data.get("baseline", "fixed:0"),
                    algo=data.get("algo", "mp"),
                    ev=int(data.get("ev", 2)),
                    gui=bool(data.get("gui", False)),
                    delay_ms=int(data.get("delay_ms", 40)),
                    ff=bool(data.get("ff", True)),
                    pause_on_ev=bool(data.get("pause_on_ev", False)),
                    autozoom=bool(data.get("autozoom", True)),
                    zoom=data.get("zoom", "mid"),
                    quit_on_end=bool(data.get("quit_on_end", False)),
                    tod_mode=data.get("tod_mode", "scenario")
                    if data.get("tod_mode") in ("scenario", "off", "on")
                    else "scenario",
                    clock=str(data.get("clock") or "07:30"),
                    day=data.get("day") if data.get("day") in tod_signals.DAYS else "weekday",
                    traffic_scale=clamp_traffic_scale(data.get("traffic_scale", 1.0)),
                )
                if p["tod_mode"] == "on":
                    try:
                        tod_signals.parse_clock(p["clock"])
                    except ValueError as ex:
                        self._send(200, json.dumps(dict(ok=False, error=str(ex)), ensure_ascii=False))
                        return
                if p["scenario"] == "custom":
                    raw_c = dict(data.get("custom") or {})
                    clean_c = SC.clean_custom(raw_c)
                    if "density" in raw_c:
                        clean_c["density"] = clamp_traffic_scale(raw_c["density"])
                    p["custom"] = clean_c
                s = VizSession(p)
                STATE["session"] = s
                s.start()
            self._send(200, json.dumps(dict(ok=True)))
        elif u.path == "/api/live/config":
            c = gui_helper.live_cfg()
            if "csv" in data:
                c["csv"] = str(data["csv"]).strip().strip('"')
            if "merge_old" in data:
                c["merge_old"] = bool(data["merge_old"])
            json.dump(c, open(gui_helper.LIVE_CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self._send(200, json.dumps(dict(ok=True)))
        elif u.path == "/api/live/update":
            if gui_helper.LIVE["running"]:
                self._send(200, json.dumps(dict(ok=False, error="Đang cập nhật, đợi xong đã."), ensure_ascii=False))
            else:
                it = max(1, min(10, int(data.get("iters", 6))))
                gui_helper.LIVE["job"] = threading.Thread(target=gui_helper._live_job, args=(it,), daemon=True)
                gui_helper.LIVE["job"].start()
                self._send(200, json.dumps(dict(ok=True)))
        elif u.path == "/api/cmd":
            s = STATE["session"]
            if s is None:
                self._send(200, json.dumps(dict(ok=False)))
            else:
                cmd = data.pop("cmd")
                s.command(cmd, **data)
                self._send(200, json.dumps(dict(ok=True)))
        else:
            self._send(404, "{}")


def run_server(port=8766, open_browser=True):
    # Pre-warm network export so /api/network responds instantly
    get_network_data()
    srv = ThreadingHTTPServer(("127.0.0.1", port), VizHandler)
    url = f"http://localhost:{port}"
    print(f"TrafficViz3D Digital Twin chạy tại {url}  (Ctrl+C để thoát)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        s = STATE["session"]
        if s:
            s.command("stop")
        print("Đã dừng TrafficViz3D.")


def main():
    ap = argparse.ArgumentParser(description="TrafficViz3D server")
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    run_server(port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
