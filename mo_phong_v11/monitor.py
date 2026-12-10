#!/usr/bin/env python3
"""
Ghi lai va theo doi mo phong cho GUI phu tro (gui_helper.py).

  * Recorder : moi buoc doc trang thai xe uu tien (vi tri, toc do, giay dung, nut den ke tiep), moi 1 s mo phong ghi
               so xe thuong dang dung / toc do trung binh. Phat su kien (xuat hien, dung, hoan thanh) qua `emit`.
  * Session  : chay baseline (tien trinh con, co luu cache) roi chay ban "dang xem" (co the mo SUMO-GUI), nhan lenh
               tu GUI (tam dung, tiep tuc, dung, zoom vao xe, toan canh...), danh dau xe uu tien trong SUMO-GUI.
  * CLI      : python monitor.py --record --scenario s04_bon_loai_J26 --algo fixed --ev 0 --seed 1 --out base.json
"""
import argparse, bisect, hashlib, json, os, queue, re, subprocess, sys, tempfile, threading, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if "SUMO_HOME" in os.environ:
    sys.path.append(os.path.join(os.environ["SUMO_HOME"], "tools"))
import traci
import scenarios as SC, run, ev_layer, tod_signals, camera_data, demand

STEP = run.STEP
KIND_VI = {"fire_truck": "Cứu hỏa", "ambulance": "Cứu thương", "military": "Quân sự", "police": "Công an"}
_GEO = {"fn": None}


def _utm_inverse(net, x, y):
    """Doi (x,y) SUMO -> (lon,lat) bang cong thuc UTM nghich (Kruger) khi KHONG co pyproj.
    Chi dung cho mang co projParameter dang '+proj=utm +zone=N' (mang v6 la UTM zone 48, WGS84)."""
    import math
    loc = net.getLocationOffset()                      # (ox, oy): toa do that = (x - ox, y - oy)
    zone = int(re.search(r"\+zone=(\d+)", net._location.get("projParameter", "") if hasattr(net, "_location") else "").group(1))
    E, N = x - loc[0], y - loc[1]
    a, f = 6378137.0, 1 / 298.257223563
    k0, E0 = 0.9996, 500000.0
    n = f / (2 - f)
    A = a / (1 + n) * (1 + n * n / 4 + n ** 4 / 64)
    b = [n / 2 - 2 * n ** 2 / 3 + 37 * n ** 3 / 96, n ** 2 / 48 + n ** 3 / 15, 17 * n ** 3 / 480]
    xi, eta = N / (k0 * A), (E - E0) / (k0 * A)
    xi_p = xi - sum(b[j] * math.sin(2 * (j + 1) * xi) * math.cosh(2 * (j + 1) * eta) for j in range(3))
    eta_p = eta - sum(b[j] * math.cos(2 * (j + 1) * xi) * math.sinh(2 * (j + 1) * eta) for j in range(3))
    chi = math.asin(math.sin(xi_p) / math.cosh(eta_p))
    e2 = f * (2 - f)
    d = [e2 / 2 + 5 * e2 ** 2 / 24 + e2 ** 3 / 12, 7 * e2 ** 2 / 48 + 29 * e2 ** 3 / 240, 7 * e2 ** 3 / 120]
    lat = chi + sum(d[j] * math.sin(2 * (j + 1) * chi) for j in range(3))
    lon0 = math.radians((zone - 1) * 6 - 180 + 3)
    lon = lon0 + math.atan2(math.sinh(eta_p), math.cos(xi_p))
    return math.degrees(lon), math.degrees(lat)


def xy_to_lonlat(net, x, y):
    """uu tien sumolib (can pyproj); thieu pyproj thi dung cong thuc tu viet; that bai het -> (None, None)"""
    if _GEO["fn"] is None:
        try:
            net.convertXY2LonLat(x, y)
            _GEO["fn"] = net.convertXY2LonLat
        except Exception:
            try:
                _utm_inverse(net, x, y)
                _GEO["fn"] = lambda a, b: _utm_inverse(net, a, b)
            except Exception:
                _GEO["fn"] = lambda a, b: (None, None)
    return _GEO["fn"](x, y)


KIND_RGBA = {"fire_truck": (255, 40, 40, 255), "ambulance": (0, 200, 255, 255),
             "military": (60, 220, 60, 255), "police": (255, 150, 0, 255)}
CACHE = os.path.join(SC.TMP, "ev_gui_cache")


class StopRun(Exception):
    pass


def fmt_num(x, d=1):
    return None if x is None else round(float(x), d)


# ============================================================================ RECORDER
class Recorder:
    def __init__(self, scn, baseline=None, emit=None):
        self.scn, self.baseline = scn, baseline
        self.emit = emit or (lambda *a, **k: None)
        self.series, self.ev, self.events = [], {}, []
        self.cum_halt, self.cum_n = 0.0, 0
        self.last_t = 0.0
        self.new_ev = []
        self.final = None
        self.net = SC.net()
        self._base_ev = {e["id"]: e for e in baseline["ev"]} if baseline else {}

    # ---- tien ich
    def _ev_event(self, tag, now, text, vid):
        self.events.append(dict(t=now, tag=tag, text=text, vid=vid))
        self.emit(tag, now, text, vid)

    def _update_pos(self, v, e, with_tls):
        e["edge"] = traci.vehicle.getRoadID(v)
        x, y = traci.vehicle.getPosition(v)
        e["x"], e["y"] = round(x, 1), round(y, 1)
        lon, lat = xy_to_lonlat(self.net, x, y)
        e["lon"], e["lat"] = (round(lon, 6), round(lat, 6)) if lon is not None else (None, None)
        if with_tls:
            nt = traci.vehicle.getNextTLS(v)
            if nt:
                e["next_tl"], e["next_dist"], e["next_state"] = nt[0][0], round(nt[0][2], 0), nt[0][3]
            else:
                e["next_tl"] = e["next_dist"] = e["next_state"] = None

    def pop_new(self):
        n, self.new_ev = self.new_ev, []
        return n

    # ---- goi moi buoc
    def __call__(self, base, now):
        self.last_t = now
        ids = traci.vehicle.getIDList()
        present = [v for v in ids if v.startswith("EV")]
        seen = set(present)
        on_second = abs(now - round(now)) < 1e-6
        for v in present:
            e = self.ev.get(v)
            if e is None:
                ty = traci.vehicle.getTypeID(v)
                e = self.ev[v] = dict(id=v, kind=ev_layer.TYPE_TO_CLASS.get(ty, "?"), first=now, done=False,
                                      done_t=None, stopped=0.0, hist=[], stop_run=0.0, stop_next=3.0, edge="",
                                      x=0, y=0, lon=0, lat=0, speed=0.0, next_tl=None, next_dist=None, next_state=None)
                self._update_pos(v, e, True)
                self.new_ev.append(v)
                e["speed"] = traci.vehicle.getSpeed(v)
                tl = f"; nút đèn kế tiếp {e['next_tl']} cách {e['next_dist']:.0f} m ({e['next_state']})" if e["next_tl"] else ""
                self._ev_event("APPEAR", now,
                               f"{KIND_VI.get(e['kind'], e['kind'])} {v} xuất hiện tại cạnh {e['edge']} "
                               f"(lon {e['lon']:.5f}, lat {e['lat']:.5f}), v={e['speed']:.1f} m/s{tl}", v)
            sp = traci.vehicle.getSpeed(v)
            e["speed"] = sp
            if sp < 0.1:
                e["stopped"] += STEP; e["stop_run"] += STEP
            else:
                e["stop_run"] = 0.0; e["stop_next"] = 3.0
            self._update_pos(v, e, on_second)
            if e["stop_run"] >= e["stop_next"]:
                tl = f" trước nút {e['next_tl']} ({e['next_state']})" if e["next_tl"] else ""
                self._ev_event("STOP", now, f"{v} đang dừng {e['stop_run']:.0f} s tại cạnh {e['edge']}{tl}", v)
                e["stop_next"] += 10.0
        for v, e in self.ev.items():
            if not e["done"] and v not in seen:
                e["done"], e["done_t"] = True, now
                dur = now - e["first"]
                txt = f"{v} đã tới đích: hành trình ≈{dur:.0f} s, dừng {e['stopped']:.1f} s"
                b = self._base_ev.get(v)
                if b and b.get("done"):
                    txt += f" (baseline: {b['done_t'] - b['first']:.0f} s, dừng {b['stopped']:.1f} s)"
                self._ev_event("DONE", now, txt, v)
        if on_second:
            halt, n, spd = 0, 0, 0.0
            for v in ids:
                if v.startswith("EV") or v == "INCIDENT":
                    continue
                sp = traci.vehicle.getSpeed(v)
                n += 1; spd += sp
                if sp < 0.1:
                    halt += 1
            self.series.append([now, halt, n, round(spd / n, 2) if n else 0.0])
            self.cum_halt += halt; self.cum_n += 1
            for v in present:
                e = self.ev[v]; e["hist"].append([now, round(e["stopped"], 1)])

    def finish(self, res):
        self.final = {k: v for k, v in res.items() if k not in ("ev_log",)}
        for vid, r in res["ev_results"].items():
            e = self.ev.get(vid)
            if e is not None:
                e["final"] = r

    def to_json(self, params=None):
        return dict(params=params or {}, series=self.series, ev=list(self.ev.values()), events=self.events,
                    final=self.final)


def tod_arg(p):
    """tham so GUI/CLI -> doi so `tod` cua run.run_episode"""
    mode = (p or {}).get("tod_mode", "scenario")
    if mode == "on":
        return (p.get("clock") or "07:30", p.get("day") or "weekday")
    return "off" if mode == "off" else "scenario"


def tod_text(scn, tod):
    """mo ta ngan den theo gio se dung cho kich ban nay (khong can chay SUMO)"""
    try:
        mgr = run.make_tod(scn, tod)
    except Exception as ex:
        return f"Lỗi đèn theo giờ: {ex}"
    if mgr is None:
        return "Đèn theo giờ: TẮT — dùng chương trình của mạng (netconvert: 42 s xanh / 3 s vàng, chu kỳ 90 s) như bản v8."
    end = mgr.minute(scn.end)
    chg = sorted({m for tl in mgr.pl.tl for m in mgr.pl.change_minutes(tl, mgr.day)
                  if any(mgr.m0 < m + k <= end for k in (0, tod_signals.DAYMIN))})
    return mgr.summary() + ("" if not chg else " · trong kịch bản sẽ đổi kế hoạch lúc " + ", ".join(tod_signals.fmt(m) for m in chg)) + "."


def demand_text(scn, tod):
    """mo ta ngan luong xe thuong se dung (v10)"""
    try:
        mgr = run.make_tod(scn, tod)
    except Exception:
        mgr = None
    clock, day = (mgr.clock, mgr.day) if mgr else (scn.clock or "07:30", scn.day or "weekday")
    d, p = scn.demand_period(clock, day)
    mix = "xe máy + ô tô + buýt + xe tải nhỏ (tỉ lệ camera)" if scn.vmix == "hcmc" else "chỉ ô tô"
    if scn.od_mode == "gmaps":
        if demand.has_gmaps(d, p):
            return (f"Luồng xe: theo camera + mức tắc Google Maps — {camera_data.PERIOD_VI[p]} {'ngày thường' if d == 'weekday' else 'cuối tuần'} "
                    f"(giờ {clock}), x{scn.scale:g} mức hiệu chuẩn; {mix}.")
        return (f"Luồng xe: chọn camera + Google Maps nhưng khung giờ {camera_data.PERIOD_VI[p]} "
                f"{'ngày thường' if d == 'weekday' else 'cuối tuần'} chưa có dữ liệu Google → dùng lưu lượng camera (giờ {clock}), x{scn.scale:g}; {mix}.")
    if scn.od_mode == "camera":
        cal = "đã hiệu chỉnh" if demand.is_calibrated(d, p) else "CHƯA hiệu chỉnh (mỗi tuyến 30 xe/giờ)"
        return (f"Luồng xe: theo camera thật — {camera_data.PERIOD_VI[p]} {'ngày thường' if d == 'weekday' else 'cuối tuần'} "
                f"(giờ {clock}), x{scn.scale:g} mức đo được, {cal}; {mix}.")
    return f"Luồng xe: {'14 luồng thiết kế (như v6–v9)' if scn.od_mode == 'design' else 'ngẫu nhiên điểm đi–đến'}, x{scn.scale:g}; {mix}."


def stopped_at(e, t):
    """so giay dung cua xe e (ban ghi) tai thoi diem mo phong t; None neu chua xuat hien"""
    if t < e["first"]:
        return None
    if e["done"] and t >= e["done_t"]:
        return round(e["stopped"], 1)
    h = e["hist"]
    if not h:
        return 0.0
    i = bisect.bisect_right([x[0] for x in h], t) - 1
    return h[max(i, 0)][1]


# ============================================================================ RECORD (headless)
def record_run(scenario, algo, ev, seed, gui=False, hook=None, emit=None, baseline=None, gui_args=None, ctx=None,
               model_path=None, custom=None, tod="scenario"):
    scn = SC.resolve(scenario, custom)
    rec = Recorder(scn, baseline=baseline, emit=emit)
    model = run.load_rl(model_path or os.path.join(HERE, "rl_model.pt")) if algo == "rl" else None

    def on_step(base, now):
        rec(base, now)
        if hook:
            hook(base, now)

    res = run.run_episode(scn, algo, ev, seed, model=model, gui=gui, on_step=on_step, ctx=ctx, gui_args=gui_args, tod=tod)
    rec.finish(res)
    return rec


# ============================================================================ SESSION
ORCH_KEEP = ("CHUYEN PHA", "GIU XANH", "CAT NGANG", "phuc vu tiep", "them xe tuong thich", "MAX_HOLD", "xe da qua")
KIND_EN2VI = {k: v for k, v in KIND_VI.items()}


def translate_orch(line):
    m = re.match(r"\[t=\s*([\d.]+)\]\s+(\S+)\s+(.*)", line)
    if not m:
        return None, line
    t, tl, rest = float(m.group(1)), m.group(2), m.group(3)
    vi = lambda s: ", ".join(KIND_VI.get(x.strip(), x.strip()) for x in s.split(","))
    if rest.startswith("CHUYEN PHA cho"):
        mm = re.match(r"CHUYEN PHA cho (.+?) \(eta=([\d.]+), q=([\d.]+)\)", rest)
        return t, (f"Nút {tl}: đổi pha cho {vi(mm.group(1))} (dự kiến tới t={mm.group(2)} s, hàng đợi {float(mm.group(3)):g} PCU)"
                   if mm else f"Nút {tl}: đổi pha cho xe ưu tiên")
    if rest.startswith("GIU XANH cho"):
        mm = re.match(r"GIU XANH cho (.+?) \(eta=([\d.]+)\)", rest)
        return t, (f"Nút {tl}: giữ xanh cho {vi(mm.group(1))} (dự kiến tới t={mm.group(2)} s)" if mm
                   else f"Nút {tl}: giữ xanh cho xe ưu tiên")
    if rest.startswith("CAT NGANG"):
        mm = re.match(r"CAT NGANG: (.+?) \(bac (\d)\)", rest)
        return t, (f"Nút {tl}: CẮT NGANG, {vi(mm.group(1))} (bậc {mm.group(2)}) ưu tiên hơn xe đang được phục vụ"
                   if mm else f"Nút {tl}: cắt ngang")
    if rest.startswith("phuc vu tiep"):
        return t, f"Nút {tl}: phục vụ tiếp xe ưu tiên đang chờ"
    if rest.startswith("them xe tuong thich"):
        return t, f"Nút {tl}: thêm xe cùng đi được (hướng không xung đột)"
    if "MAX_HOLD" in rest:
        return t, f"Nút {tl}: giữ quá 60 s, nhả nút"
    if rest.startswith("xe da qua"):
        return t, f"Nút {tl}: xe đã qua, trả nút về thuật toán nền"
    return t, f"Nút {tl}: {rest}"


class Session:
    ZOOM_FACTOR = {"near": 18.0, "mid": 9.0, "far": 4.0}

    def __init__(self, p):
        self.p = p
        self.cmds = queue.Queue()
        self.lock = threading.RLock()
        self.phase, self.error = "starting", None
        self.logs = []
        self.base_rec = None
        self.rec = None
        self.paused = False
        self.stop = False
        self.delay = max(0.0, p.get("delay_ms", 40) / 1000.0)
        self.opts = dict(ff=bool(p.get("ff", True)), pause_on_ev=bool(p.get("pause_on_ev", True)),
                         autozoom=bool(p.get("autozoom", True)))
        self.zoom_level = p.get("zoom", "mid")
        self.gui = bool(p.get("gui", False))
        self.first_ev_seen = False
        self.view = None
        self.z0 = None
        self.marked = set()
        self.oi = 0
        self.ti = 0
        self.tod = tod_arg(p)
        self.focused = None
        self.ctx = {}
        self.custom = SC.clean_custom(p.get("custom")) if p["scenario"] == "custom" else None
        self.scn = SC.resolve(p["scenario"], self.custom)
        self.t_end = self.scn.end
        self.result_base = None
        self.thread = threading.Thread(target=self._main, daemon=True)

    # ---- log
    def log(self, tag, t, text, vid=None):
        with self.lock:
            self.logs.append(dict(i=len(self.logs), t=t, tag=tag, text=text, vid=vid))

    def _emit(self, tag, now, text, vid):
        self.log(tag, now, text, vid)

    # ---- chay
    def start(self):
        self.thread.start()

    def _main(self):
        try:
            self._baseline()
            if self.stop:
                self.phase = "stopped"; return
            self._live()
        except StopRun:
            self.phase = "stopped"
            self.log("INFO", self.rec.last_t if self.rec else 0, "Đã dừng mô phỏng.")
        except Exception:
            self.error = traceback.format_exc()
            self.phase = "error"
            self.log("ERROR", 0, "Lỗi: " + self.error.strip().splitlines()[-1])
        finally:
            try:
                traci.close()
            except Exception:
                pass

    def _baseline(self):
        b = self.p.get("baseline", "none")
        if b == "none":
            self.log("INFO", 0, "Không có baseline để so sánh.")
            return
        algo, ev = b.split(":"); ev = int(ev)
        cj = json.dumps(self.custom, sort_keys=True) if self.custom else ""
        tk = f"{self.tod}|{os.path.getmtime(tod_signals.CSV_PATH)}|{os.path.getmtime(tod_signals.MAP_PATH)}"
        key = hashlib.md5(f"{tk}|{self.p['scenario']}{cj}|{algo}|{ev}|{self.p['seed']}|{os.path.getmtime(os.path.join(HERE, 'rl_model.pt')) if algo == 'rl' and os.path.exists(os.path.join(HERE, 'rl_model.pt')) else 0}".encode()).hexdigest()[:12]
        os.makedirs(CACHE, exist_ok=True)
        path = os.path.join(CACHE, f"base_{key}.json")
        if not os.path.exists(path):
            self.phase = "baseline"
            self.log("INFO", 0, f"Đang chạy baseline ({algo}, ưu tiên={ev}) ở chế độ không giao diện...")
            cmd = [sys.executable, os.path.join(HERE, "monitor.py"), "--record", "--scenario", self.p["scenario"],
                   "--algo", algo, "--ev", str(ev), "--seed", str(self.p["seed"]), "--out", path,
                   "--tod-mode", self.p.get("tod_mode", "scenario"), "--clock", self.p.get("clock") or "07:30",
                   "--day", self.p.get("day") or "weekday"]
            if self.custom:
                cpath = path + ".custom.json"
                json.dump(self.custom, open(cpath, "w", encoding="utf-8"))
                cmd += ["--custom", cpath]
            r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, timeout=600)
            if r.returncode != 0 or not os.path.exists(path):
                raise RuntimeError("Baseline lỗi: " + (r.stderr or r.stdout)[-600:])
        self.base_rec = json.load(open(path, encoding="utf-8"))
        self.log("INFO", 0, f"Baseline sẵn sàng ({algo}, ưu tiên={ev}); xe ưu tiên trong kịch bản: "
                            f"{len(self.base_rec['ev'])}.")

    def _live(self):
        algo, ev = self.p["algo"], int(self.p["ev"])
        self.phase = "running"
        self.log("INFO", 0, f"Bắt đầu chạy: {self.p['scenario']} · thuật toán {algo} · ưu tiên={ev} · seed {self.p['seed']}"
                            + (" · SUMO-GUI" if self.gui else " · không mở SUMO-GUI"))
        self.log("SIGNAL", 0, tod_text(self.scn, self.tod))
        self.rec = Recorder(self.scn, baseline=self.base_rec, emit=self._emit)
        model = run.load_rl(os.path.join(HERE, "rl_model.pt")) if algo == "rl" else None
        gui_args = ["--start", "--window-size", "1100,800"] + (["--quit-on-end"] if self.p.get("quit_on_end") else [])
        res = run.run_episode(self.scn, algo, ev, self.p["seed"], model=model, gui=self.gui,
                              on_step=self._hook, ctx=self.ctx, gui_args=gui_args, tod=self.tod)
        with self.lock:
            self.rec.finish(res)
            self.result = res
        self.phase = "done"
        self.log("INFO", self.rec.last_t, "Mô phỏng kết thúc. Bảng so sánh cuối đã cập nhật; bấm 'Xuất báo cáo' để lưu.")

    # ---- moi buoc
    def _hook(self, base, now):
        with self.lock:
            self.rec(base, now)
        self._forward_orch()
        self._forward_tod()
        newly = self.rec.pop_new()
        if newly:
            if not self.first_ev_seen:
                self.first_ev_seen = True
            if self.opts["autozoom"] and self.gui:
                self._focus(newly[-1])
            if self.opts["pause_on_ev"]:
                self.paused = True
                self.log("INFO", now, "Tạm dừng vì có xe ưu tiên xuất hiện. Bấm 'Tiếp tục' để chạy tiếp.")
        if self.gui:
            self._marks()
        self._process_cmds()
        while self.paused and not self.stop:
            self.phase = "paused"
            self._process_cmds()
            time.sleep(0.05)
        self.phase = "running"
        if self.stop:
            raise StopRun()
        if not (self.opts["ff"] and not self.first_ev_seen) and self.delay > 0:
            time.sleep(self.delay)

    def _forward_orch(self):
        orch = self.ctx.get("orch")
        if not orch:
            return
        ev = orch.events
        while self.oi < len(ev):
            line = ev[self.oi]; self.oi += 1
            if any(k in line for k in ORCH_KEEP):
                t, txt = translate_orch(line)
                self.log("PRIORITY", t if t is not None else self.rec.last_t, txt)

    def _forward_tod(self):
        mgr = self.ctx.get("tod")
        if not mgr:
            return
        ev = mgr.events
        self.ti = max(self.ti, 1)                      # dong dau (tom tat luc t=0) da duoc ghi khi bat dau
        while self.ti < len(ev):
            line = ev[self.ti]; self.ti += 1
            m = re.match(r"\[t=\s*([\d.]+)\]\s+DEN\s+(.*)", line)
            self.log("SIGNAL", float(m.group(1)) if m else self.rec.last_t, "Nút " + m.group(2) if m else line)

    def _marks(self):
        """vong tron mau bam theo xe uu tien (highlight co dinh, mau theo loai xe), dat 1 lan khi xe xuat hien"""
        for vid, e in self.rec.ev.items():
            if e["done"] or vid in self.marked:
                continue
            try:
                traci.vehicle.highlight(vid, KIND_RGBA.get(e["kind"], (255, 0, 255, 255)), 22)
                self.marked.add(vid)
            except Exception as ex:
                self.marked.add(vid)
                self.log("INFO", self.rec.last_t, f"Không đánh dấu được {vid} trong SUMO-GUI: {ex}")

    # ---- lenh tu GUI
    def command(self, cmd, **kw):
        if cmd == "pause":
            self.paused = True
        elif cmd == "resume":
            self.paused = False
        elif cmd == "stop":
            self.stop = True; self.paused = False
        elif cmd == "delay":
            self.delay = max(0.0, float(kw.get("ms", 40)) / 1000.0)
        elif cmd == "opts":
            for k in ("ff", "pause_on_ev", "autozoom"):
                if k in kw:
                    self.opts[k] = bool(kw[k])
        elif cmd == "zoom":
            self.zoom_level = kw.get("level", "mid")
            if self.focused:
                self.cmds.put(("focus", self.focused))
        elif cmd == "shot":
            self.cmds.put(("shot", kw.get("path")))
        elif cmd in ("focus", "overview"):
            if self.phase in ("done", "stopped", "error"):
                self.log("INFO", self.rec.last_t if self.rec else 0,
                         "Mô phỏng đã kết thúc nên SUMO-GUI không còn điều khiển được. Chạy lại để zoom vào xe.")
            elif not self.gui:
                self.log("INFO", self.rec.last_t if self.rec else 0,
                         "Chưa mở SUMO-GUI (đang chạy không giao diện), không có gì để zoom. Tick 'Mở SUMO-GUI' rồi chạy lại.")
            else:
                self.cmds.put((cmd, kw.get("vid")))

    def _process_cmds(self):
        while True:
            try:
                cmd, arg = self.cmds.get_nowait()
            except queue.Empty:
                return
            try:
                if cmd == "focus":
                    self._focus(arg)
                elif cmd == "overview":
                    self._overview()
                elif cmd == "shot":
                    traci.gui.screenshot(self._view_id(), arg)
                    self.log("INFO", self.rec.last_t if self.rec else 0, f"Đã chụp ảnh SUMO-GUI: {arg}")
            except Exception as ex:
                self.log("INFO", self.rec.last_t if self.rec else 0, f"Không điều khiển được SUMO-GUI: {ex}")

    def _view_id(self):
        if self.view is None:
            ids = traci.gui.getIDList()
            self.view = ids[0] if ids else traci.gui.DEFAULT_VIEW
            self.z0 = traci.gui.getZoom(self.view)
        return self.view

    def _focus(self, vid):
        e = self.rec.ev.get(vid) if self.rec else None
        if e is None or e["done"]:
            self.log("INFO", self.rec.last_t if self.rec else 0,
                     f"{vid} chưa xuất hiện hoặc đã rời mạng, không zoom được.")
            return
        v = self._view_id()
        traci.gui.trackVehicle(v, vid)
        traci.gui.setZoom(v, self.z0 * self.ZOOM_FACTOR.get(self.zoom_level, 9.0))
        self.focused = vid
        self.log("INFO", self.rec.last_t, f"SUMO-GUI đang theo dõi và zoom vào {vid}.")

    def _overview(self):
        v = self._view_id()
        try:
            traci.gui.trackVehicle(v, "")
        except Exception:
            pass
        (x0, y0, x1, y1) = SC.net().getBBoxXY()[0] + SC.net().getBBoxXY()[1]
        traci.gui.setBoundary(v, x0, y0, x1, y1)
        self.focused = None
        self.log("INFO", self.rec.last_t, "SUMO-GUI về toàn cảnh.")

    # ---- anh chup trang thai cho GUI web
    def snapshot(self, since=0):
        with self.lock:
            rec, base = self.rec, self.base_rec
            t = rec.last_t if rec else 0.0
            rows = self._ev_rows(rec, base, t)
            mgr = self.ctx.get("tod")
            meter, dem = self.ctx.get("meter"), self.ctx.get("demand")
            cam = meter.compare(*dem) if (meter and dem and meter.n) else None
            gm = self.ctx.get("gmeter")
            gmc = gm.compare(*dem) if (gm and dem and gm.win_scores) else None
            snap = dict(camera=cam, gmaps=gmc,phase=self.phase, error=self.error, t=t, end=self.t_end, paused=self.paused, gui=self.gui,
                        clock=mgr.clock_at(t) if mgr else None, day=mgr.day if mgr else None,
                        params=self.p, delay_ms=int(self.delay * 1000), opts=self.opts, zoom=self.zoom_level,
                        focused=self.focused, ev=rows, metrics=self._metrics(rec, base, t),
                        live_series=[[s[0], s[1]] for s in rec.series] if rec else [],
                        base_series=[[s[0], s[1]] for s in base["series"]] if base else [],
                        ev_marks=[dict(t=e["first"], kind=e["kind"], id=e["id"]) for e in rec.ev.values()] if rec else [],
                        logs=self.logs[since:], log_total=len(self.logs))
        return snap

    def _ev_rows(self, rec, base, t):
        be = {e["id"]: e for e in base["ev"]} if base else {}
        le = rec.ev if rec else {}
        ids = sorted(set(be) | set(le), key=lambda v: le[v]["first"] if v in le else be[v]["first"])
        rows = []
        for v in ids:
            l, b = le.get(v), be.get(v)
            src = l or b
            r = dict(id=v, kind=src["kind"], kind_vi=KIND_VI.get(src["kind"], src["kind"]),
                     prio=ev_layer.PRIORITY.get(src["kind"], 0))
            if l:
                dur = (l["done_t"] if l["done"] else t) - l["first"]
                fin = l.get("final")
                if fin and fin.get("finished"):
                    dur = fin["duration"]
                r.update(status="done" if l["done"] else ("stopped" if l["stop_run"] >= 3 else "moving"),
                         first=l["first"], edge=l["edge"], lon=l["lon"], lat=l["lat"], speed=fmt_num(l["speed"]),
                         next_tl=l["next_tl"], next_dist=l["next_dist"], next_state=l["next_state"],
                         stop_live=fmt_num(l["stopped"]), dur_live=fmt_num(dur, 0))
            else:
                r.update(status="wait", first=None, plan_first=b["first"], edge=None, stop_live=None, dur_live=None)
            if b:
                bd = None
                if b["done"]:
                    bd = (b.get("final") or {}).get("duration") or (b["done_t"] - b["first"])
                r.update(stop_base_now=stopped_at(b, t), stop_base_final=fmt_num(b["stopped"]), dur_base=fmt_num(bd, 0),
                         base_first=b["first"])
            rows.append(r)
        return rows

    def _metrics(self, rec, base, t):
        if rec is None:
            return []
        rows = []

        def base_at(t):
            if not base or not base["series"]:
                return None
            ts = [s[0] for s in base["series"]]
            i = bisect.bisect_right(ts, t) - 1
            if i < 0:
                return None
            ser = base["series"][:i + 1]
            return dict(halt=ser[-1][1], spd=ser[-1][3], avg=sum(s[1] for s in ser) / len(ser))

        b = base_at(t)
        ls = rec.series[-1] if rec.series else None
        live = dict(halt=ls[1], spd=ls[3], avg=rec.cum_halt / max(rec.cum_n, 1)) if ls else None

        def add(label, bv, lv, better, unit="", d=1):
            row = dict(label=label, base=fmt_num(bv, d), live=fmt_num(lv, d), better=better, unit=unit)
            if bv is not None and lv is not None:
                row["delta"] = fmt_num(lv - bv, d)
            rows.append(row)

        add("Xe thường đang dừng (lúc này)", b and b["halt"], live and live["halt"], "lower", " xe", 0)
        add("Xe thường đang dừng (trung bình từ đầu)", b and b["avg"], live and live["avg"], "lower", " xe")
        add("Tốc độ trung bình xe thường", b and b["spd"], live and live["spd"], "higher", " m/s")
        be = {e["id"]: e for e in base["ev"]} if base else {}
        sl = sum(e["stopped"] for e in rec.ev.values()) if rec.ev else 0.0
        sb = sum(stopped_at(e, t) or 0.0 for e in be.values()) if be else None
        add("Xe ưu tiên: tổng giây dừng đến giờ", sb, sl if (rec.ev or be) else None, "lower", " s")
        nb = sum(1 for e in be.values() if e["done"] and e["done_t"] <= t) if be else None
        nl = sum(1 for e in rec.ev.values() if e["done"])
        add("Xe ưu tiên đã tới đích", nb, nl, "higher", f" / {len(be) or len(rec.ev) or '?'}", 0)
        if rec.final:
            bf = base["final"] if base else None
            add("Time loss trung bình xe thường (kết thúc)", bf and bf["mean_timeloss"], rec.final["mean_timeloss"], "lower", " s")
            def evavg(f, key):
                vals = [v[key] for v in f["ev_results"].values() if v.get("finished")]
                return sum(vals) / len(vals) if vals else None
            add("Hành trình TB xe ưu tiên (kết thúc)", bf and evavg(bf, "duration"), evavg(rec.final, "duration"), "lower", " s", 0)
            add("Giây dừng TB mỗi xe ưu tiên (kết thúc)", bf and sum(v["stopped"] for v in bf["ev_results"].values()) / max(len(bf["ev_results"]), 1),
                sum(v["stopped"] for v in rec.final["ev_results"].values()) / max(len(rec.final["ev_results"]), 1), "lower", " s")
            add("Số lần đổi pha do thuật toán nền", bf and bf.get("switches"), rec.final.get("switches"), None, "", 0)
        return rows


# ============================================================================ CLI
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--scenario"); ap.add_argument("--algo", default="fixed"); ap.add_argument("--ev", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1); ap.add_argument("--out"); ap.add_argument("--custom")
    ap.add_argument("--tod-mode", default="scenario", choices=["scenario", "off", "on"],
                    help="den theo gio: scenario = theo kich ban; off = tat; on = dung --clock/--day")
    ap.add_argument("--clock", default="07:30"); ap.add_argument("--day", default="weekday", choices=tod_signals.DAYS)
    a = ap.parse_args()
    if not a.record:
        ap.error("dung gui_helper.py de mo giao dien; monitor.py --record chi ghi baseline khong giao dien")
    rec = record_run(a.scenario, a.algo, a.ev, a.seed, custom=json.load(open(a.custom, encoding="utf-8")) if a.custom else None,
                     tod=tod_arg(dict(tod_mode=a.tod_mode, clock=a.clock, day=a.day)))
    json.dump(rec.to_json(dict(scenario=a.scenario, algo=a.algo, ev=a.ev, seed=a.seed)), open(a.out, "w", encoding="utf-8"))
    print("ghi", a.out, "| EV:", len(rec.ev), "| time loss:", rec.final["mean_timeloss"])


if __name__ == "__main__":
    main()
