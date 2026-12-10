#!/usr/bin/env python3
"""
GUI phu tro (chay trong trinh duyet, khong can cai them thu vien) cho mo phong uu tien den tin hieu.

    python gui_helper.py            -> mo http://localhost:8765
    python gui_helper.py --port 9000 --no-browser

Chuc nang: chon kich ban/thuat toan, chay baseline de so sanh, danh dau + bao cao vi tri xe uu tien khi xuat hien,
bang bam vao xe de SUMO-GUI zoom toi xe, do thi so sanh, nhat ky su kien, xuat bao cao HTML.
"""
import argparse, html, json, os, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scenarios as SC
import monitor, tod_signals, camera_data
from monitor import KIND_VI

STATE = {"session": None}
LOCK = threading.Lock()

# ---------------------------------------------------------------- du lieu that (Google Maps) - v11
import csv as _csv, subprocess, time as _time
from datetime import datetime as _dt
LIVE_CFG = os.path.join(HERE, "gmaps", "nguon_du_lieu.json")
OLD_CSV = os.path.join(HERE, "gmaps", "traffic_by_capture_17-19_11_zoom17.25.csv")
DEFAULT_CSV = r"D:\TrafficDensityAnalysis\data\GoogleMapsTraffic\analysis_output\traffic_by_capture.csv"
LIVE = {"job": None, "log": [], "running": False, "last": None}


def live_cfg():
    try:
        c = json.load(open(LIVE_CFG, encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    c.setdefault("csv", DEFAULT_CSV); c.setdefault("merge_old", True)
    return c


def _now_period():
    n = _dt.now()
    return n, ("weekday" if n.weekday() < 5 else "weekend"), camera_data.period_of(n.hour * 60 + n.minute)


def live_status():
    import demand, gmaps_data
    c = live_cfg(); now, day, per = _now_period()
    info = dict(csv=c["csv"], merge_old=c["merge_old"], exists=os.path.exists(c["csv"]), now=now.strftime("%H:%M"),
                day=day, period=per, period_vi=camera_data.PERIOD_VI.get(per, per), running=LIVE["running"],
                log=LIVE["log"][-14:], last=LIVE["last"])
    if info["exists"]:
        try:
            frames, n = gmaps_data.read_frames(c["csv"])
            info["n_images"] = n; info["n_frames"] = len(frames)
            if frames:
                info["latest"] = frames[-1]["t"].strftime("%d/%m %H:%M")
                info["age_min"] = round((now - frames[-1]["t"]).total_seconds() / 60)
            cur = [f for f in frames if (("weekday" if f["t"].weekday() < 5 else "weekend") == day and
                                         camera_data.period_of(f["t"].hour * 60 + f["t"].minute) == per)]
            info["frames_now"] = len(cur)
        except Exception as ex:                      # CSV dang duoc ghi do / sai dinh dang
            info["csv_error"] = str(ex)
    gmaps_data._TG = None
    info["targets_now"] = len(gmaps_data.targets(day, per))
    demand._WG = None
    info["calibrated_now"] = demand.has_gmaps(day, per)
    try:
        info["calib_time"] = _dt.fromtimestamp(os.path.getmtime(demand.GMAPS_CALIB_JSON)).strftime("%d/%m %H:%M")
    except OSError:
        info["calib_time"] = None
    return info


def _live_job(iters):
    """nap CSV moi + hieu chuan lai khung gio hien tai, chay nen; ghi tien do vao LIVE['log']"""
    import demand, gmaps_data
    c = live_cfg(); _, day, per = _now_period()
    LIVE["log"] = []; LIVE["running"] = True
    log = lambda s: LIVE["log"].append(f"{_dt.now().strftime('%H:%M:%S')}  {s}")
    ok = False
    try:
        if not os.path.exists(c["csv"]):
            raise RuntimeError(f"Không thấy file CSV: {c['csv']}. Mở bộ phân tích và bấm 'Phân tích tất cả ảnh và xuất CSV'.")
        csvs = ([OLD_CSV] if c["merge_old"] and os.path.exists(OLD_CSV) else []) + [c["csv"]]
        steps = [("Nạp dữ liệu Google", [sys.executable, os.path.join(HERE, "gmaps_data.py"), "import", *csvs]),
                 (f"Hiệu chuẩn lượng xe khung {camera_data.PERIOD_VI.get(per, per)} ({day})",
                  [sys.executable, os.path.join(HERE, "calibrate_demand.py"), "--gmaps", "--only", f"{day}:{per}",
                   "--iters", str(iters), "--procs", "1"])]
        for title, cmd in steps:
            log(title + " …")
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            p = subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace", env=env)
            for line in p.stdout:
                line = line.rstrip()
                if line and not line.startswith(("Retrying", " Retrying")) and "TraCI" not in line:
                    log("   " + line[:220])
            if p.wait() != 0:
                raise RuntimeError(f"{title} lỗi (mã {p.returncode}).")
            gmaps_data._TG = None
        demand._WG = None; gmaps_data._TG = None
        log("Xong. Bấm 'Giờ hiện tại' rồi 'Chạy' để mô phỏng với lượng xe vừa hiệu chuẩn.")
        ok = True
    except Exception as ex:
        log(f"LỖI: {ex}")
    finally:
        LIVE["running"] = False
        LIVE["last"] = dict(ok=ok, at=_dt.now().strftime("%H:%M"), day=day, period=per)
        demand._WG = None; gmaps_data._TG = None

ALGOS = [("fixed", "Đèn cố định (theo giờ thực tế nếu bật, không thì netconvert)"), ("act", "Đèn cảm ứng"),
         ("mp", "Max-Pressure"), ("rl", "DQN (học tăng cường)")]
EVMODES = [(0, "Tắt"), (1, "Bật, bản v6 (hàng đợi giả định)"), (2, "Bật, bản v7 (đo hàng đợi từng cạnh)"),
           (3, "Bật, bản v10 (chỉ đo hàng đợi ở đoạn camera thật nhìn thấy)")]
BASELINES = [("fixed:0", "Đèn cố định, không ưu tiên xe (mặc định)"), ("fixed:2", "Đèn cố định + ưu tiên xe"),
             ("act:0", "Đèn cảm ứng, không ưu tiên"), ("mp:0", "Max-Pressure, không ưu tiên"),
             ("rl:0", "DQN, không ưu tiên"), ("none", "Không so sánh")]


def scenario_list():
    out = [dict(name="custom", desc="Tự do: bạn chọn mật độ giao thông, cách sinh xe thường, số lượng/loại/tuyến xe ưu tiên ngẫu nhiên",
                end=SC.CUSTOM_DEFAULT["end"], evs=[], random_evs=0, custom=True)]
    for name, s in SC.library().items():
        evs = [dict(kind=e.kind, kind_vi=KIND_VI[e.kind], at=e.at_junction, t=e.at_time) for e in s.evs]
        out.append(dict(name=name, desc=s.desc, end=s.end, evs=evs, random_evs=s.random_evs, clock=s.clock, day=s.day,
                        od_mode=s.od_mode, mix=s.vmix))
    return out


def report_html(snap):
    esc = html.escape
    p = snap["params"]
    custom_txt = (" (" + esc(json.dumps(p["custom"], ensure_ascii=False)) + ")") if p.get("custom") else ""
    rows = "".join(
        f"<tr><td>{esc(m['label'])}</td><td class=n>{'' if m['base'] is None else str(m['base']) + m['unit']}</td>"
        f"<td class=n>{'' if m['live'] is None else str(m['live']) + m['unit']}</td>"
        f"<td class=n>{'' if m.get('delta') is None else format(m['delta'], '+')}</td></tr>" for m in snap["metrics"])
    evrows = ""
    for r in snap["ev"]:
        evrows += (f"<tr><td>{esc(r['id'])}</td><td style='white-space:nowrap'>{esc(r['kind_vi'])} (bậc {r['prio']})</td>"
                   f"<td class=n>{'' if r.get('first') is None else r['first']}</td><td>{esc(str(r.get('edge') or ''))}</td>"
                   f"<td class=n>{'' if not r.get('lon') else str(r['lon']) + ', ' + str(r['lat'])}</td>"
                   f"<td class=n>{r.get('stop_live', '')}</td><td class=n>{r.get('stop_base_final', '')}</td>"
                   f"<td class=n>{r.get('dur_live', '')}</td><td class=n>{r.get('dur_base', '')}</td></tr>")
    cam = snap.get("camera")
    camrows = "".join(f"<tr><td>{esc(r['camera'])}</td><td>{esc(r['zone'])}</td><td>{esc(r['role'])}</td><td class=n>{r['real']}</td>"
                      f"<td class=n>{r['sim']}</td></tr>" for r in (cam or {}).get("rows", []))
    camhtml = (f"<h2>So với camera thật</h2><p>PCU trung bình trong vùng camera ({esc(camera_data.PERIOD_VI[cam['period']])}, "
               f"{'ngày thường' if cam['day'] == 'weekday' else 'cuối tuần'}): tổng thật {cam['total_real']} / mô phỏng {cam['total_sim']}, "
               f"{cam['within_50pct']}/{cam['n']} vùng lệch trong ±50 %.</p><table><tr><th>Camera</th><th>Vùng</th><th>Vị trí</th>"
               f"<th class=n>Thật</th><th class=n>Mô phỏng</th></tr>{camrows}</table>") if cam else ""
    gm = snap.get("gmaps")
    gmrows = "".join(f"<tr><td>{esc(r['segment'])}</td><td>{esc(r['street'])}</td><td class=n>{r.get('target', '–')}</td>"
                     f"<td class=n>{r['sim']}</td><td class=n>{r['veh_per_km']}</td><td class=n>{r['pcu_per_km']}</td></tr>"
                     for r in (gm or {}).get("rows", []))
    gmhtml = (f"<h2>So với Google Maps</h2><p>Mức tắc 1 (xanh) – 2 (vàng) – 4 (đỏ), Google: trung bình các khung ảnh thật cùng khung giờ; "
              f"mô phỏng: tỉ số tốc độ / tốc độ cho phép theo ô 25 m. "
              + (f"Sai lệch trung bình {gm['err']} mức, {gm['within_05']}/{gm['n']} vùng lệch ≤ 0,5 mức." if gm.get('err') is not None
                 else "Khung giờ này chưa có dữ liệu Google, chỉ hiện mật độ mô phỏng.")
              + f"</p><table><tr><th>Vùng Google</th><th>Đường</th><th class=n>Google</th><th class=n>Mô phỏng</th>"
              f"<th class=n>Xe/km</th><th class=n>PCU/km</th></tr>{gmrows}</table>") if gm else ""
    logs = "".join(f"<tr><td class=n>{l['t']:.1f}</td><td>{esc(l['tag'])}</td><td>{esc(l['text'])}</td></tr>" for l in snap["logs"])
    return f"""<!doctype html><meta charset=utf-8><title>Báo cáo mô phỏng {esc(p['scenario'])}</title>
<style>body{{font:14px system-ui,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#14181c}}
table{{border-collapse:collapse;width:100%;margin:8px 0 24px}}td,th{{border-bottom:1px solid #ccd;padding:6px 8px;text-align:left;vertical-align:top}}
.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}h2{{margin-top:28px}}</style>
<h1>Báo cáo mô phỏng ưu tiên xe</h1>
<p>{esc(monitor.tod_text(SC.resolve(p['scenario'], p.get('custom')), monitor.tod_arg(p)))}<br>{esc(monitor.demand_text(SC.resolve(p['scenario'], p.get('custom')), monitor.tod_arg(p)))}</p>
<p>Kịch bản <b>{esc(p['scenario'])}</b>{custom_txt}  · seed {p['seed']} · chạy: <b>{esc(p['algo'])}</b>, ưu tiên={p['ev']} · so sánh với: <b>{esc(p['baseline'])}</b> · tới t={snap['t']:.1f}/{snap['end']:.0f} s (trạng thái: {esc(snap['phase'])})</p>
<h2>So sánh</h2><table><tr><th>Chỉ số</th><th class=n>Baseline</th><th class=n>Đang chạy</th><th class=n>Chênh lệch</th></tr>{rows}</table>
<h2>Xe ưu tiên</h2><table><tr><th>Xe</th><th>Loại</th><th class=n>Xuất hiện (s)</th><th>Cạnh</th><th class=n>Lon, lat</th><th class=n>Dừng (s)</th><th class=n>Dừng baseline (s)</th><th class=n>Hành trình (s)</th><th class=n>Hành trình baseline (s)</th></tr>{evrows}</table>
<p>Toạ độ lon/lat của mạng v6 chỉ gần đúng.</p>
{camhtml}{gmhtml}
<h2>Nhật ký sự kiện</h2><table><tr><th class=n>t (s)</th><th>Loại</th><th>Nội dung</th></tr>{logs}</table>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            self._send(200, open(os.path.join(HERE, "gui", "index.html"), "rb").read(), "text/html; charset=utf-8")
        elif u.path == "/api/scenarios":
            self._send(200, json.dumps(dict(scenarios=scenario_list(), algos=ALGOS, evmodes=EVMODES, baselines=BASELINES,
                                            custom_defaults=SC.CUSTOM_DEFAULT, kinds=[[k, v] for k, v in KIND_VI.items()]),
                                       ensure_ascii=False))
        elif u.path == "/api/tod":
            g = lambda k, d: q.get(k, [d])[0]
            p = dict(tod_mode=g("mode", "scenario"), clock=g("clock", "07:30"), day=g("day", "weekday"))
            try:
                custom = json.loads(g("custom", "null"))
                scn = SC.resolve(g("scenario", "s01_hai_den"), custom)
                txt = monitor.tod_text(scn, monitor.tod_arg(p)) + "\n" + monitor.demand_text(scn, monitor.tod_arg(p))
            except Exception as ex:
                txt = f"Lỗi đèn theo giờ: {ex}"
            self._send(200, json.dumps(dict(text=txt), ensure_ascii=False))
        elif u.path == "/api/live":
            try:
                self._send(200, json.dumps(live_status(), ensure_ascii=False))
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
                snap = s.snapshot(0)
                self._send(200, report_html(snap), "text/html; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain")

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
                p = dict(scenario=data["scenario"], seed=int(data.get("seed", 1)), baseline=data.get("baseline", "fixed:0"),
                         algo=data.get("algo", "mp"), ev=int(data.get("ev", 2)), gui=bool(data.get("gui", False)),
                         delay_ms=int(data.get("delay_ms", 40)), ff=bool(data.get("ff", True)),
                         pause_on_ev=bool(data.get("pause_on_ev", True)), autozoom=bool(data.get("autozoom", True)),
                         zoom=data.get("zoom", "mid"), quit_on_end=bool(data.get("quit_on_end", False)),
                         tod_mode=data.get("tod_mode", "scenario") if data.get("tod_mode") in ("scenario", "off", "on") else "scenario",
                         clock=str(data.get("clock") or "07:30"),
                         day=data.get("day") if data.get("day") in tod_signals.DAYS else "weekday")
                if p["tod_mode"] == "on":
                    try:
                        tod_signals.parse_clock(p["clock"])
                    except ValueError as ex:
                        self._send(200, json.dumps(dict(ok=False, error=str(ex)), ensure_ascii=False))
                        return
                if p["scenario"] == "custom":
                    p["custom"] = SC.clean_custom(data.get("custom"))
                s = monitor.Session(p)
                STATE["session"] = s
                s.start()
            self._send(200, json.dumps(dict(ok=True)))
        elif u.path == "/api/live/config":
            c = live_cfg()
            if "csv" in data:
                c["csv"] = str(data["csv"]).strip().strip('"')
            if "merge_old" in data:
                c["merge_old"] = bool(data["merge_old"])
            json.dump(c, open(LIVE_CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            self._send(200, json.dumps(dict(ok=True)))
        elif u.path == "/api/live/update":
            if LIVE["running"]:
                self._send(200, json.dumps(dict(ok=False, error="Đang cập nhật, đợi xong đã."), ensure_ascii=False))
            else:
                it = max(1, min(10, int(data.get("iters", 6))))
                LIVE["job"] = threading.Thread(target=_live_job, args=(it,), daemon=True); LIVE["job"].start()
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://localhost:{a.port}"
    print(f"GUI phụ trợ chạy tại {url}  (Ctrl+C để thoát)")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        s = STATE["session"]
        if s:
            s.command("stop")
        print("thoát")


if __name__ == "__main__":
    main()
