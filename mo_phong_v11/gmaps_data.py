#!/usr/bin/env python3
"""
Du lieu mau giao thong Google Maps (bo cong cu TrafficDensityAnalysis) cho mo phong v11.

Nguon: TrafficAnalysis xuat traffic_by_capture.csv: moi anh chup (5 phut/lan) x 21 vung duong -> diem mau 1-4
(1 xanh = thong thoang, 2 vang = cham, 3 cam, 4 do = un tac nang; trung binh theo pixel cua vung).
Google KHONG cho so xe; mau la muc TOC DO so voi binh thuong. Vi vay du lieu nay duoc dung de:
  - so sanh muc un tac mo phong voi Google tren 20 vung ghep duoc vao edge SUMO (gmaps/segments_sumo.json)
  - hieu chuan luu luong cung voi camera (calibrate_demand.py --gmaps): camera cho SO XE o 17 vung, Google cho MUC TAC o 20 vung
Mat do (xe/km, PCU/km) la KET QUA cua mo phong sau hieu chuan, khong do truc tiep tu Google.

Cac buoc:
  python gmaps_data.py import <csv> [<csv> ...] [--json-dir DIR]  -> gmaps/targets.json (loc khung lap, gom theo khung gio)
      nhieu file CSV duoc gop (vd du lieu cu zoom 17.25 + du lieu moi zoom 17); 21 vung cung ten nen so sanh duoc
  python gmaps_data.py show                                         -> in muc tieu theo khung gio

Loc khung lap: tab Maps chay nen thuong KHONG cap nhat lop giao thong, nen nhieu anh lien tiep giong het nhau
(du lieu 17-19/11/2026, tien ich 2.4.0: 264 anh nhung chi 30 khung khac nhau). Quy tac:
  - neu co file JSON cua anh (tien ich 2.5.0, cung thu muc anh, hoac --json-dir):
      refreshedBeforeCapture = true  -> GIU (anh moi tai, giong anh truoc van hop le, vd ban dem mau khong doi)
      sameAsPreviousFrame = true va khong tai lai -> BO (anh cu)
  - anh khong co JSON / JSON cu (2.4.0): chi giu anh DAU TIEN cua moi chuoi anh giong het nhau lien tiep.

Do trong SUMO (GMapsMeter): moi 2 s, moi xe tren phan edge cua vung: ti so toc do / toc do cho phep cua chinh xe do;
gom theo o 25 m doc edge va cua so 60 s; ti so TB cua o -> muc: >= 0.75 xanh (1), 0.40-0.75 vang (2), < 0.40 do (4)
(nguong tu dat giong congestion_feed.py, Google khong cong bo nguong); o khong co xe = xanh (Google ve xanh khi duong vang).
Diem vung = trung binh muc cua cac o (theo chieu dai) va cua cac cua so.
"""
import csv, json, math, os, sys
from collections import defaultdict
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
GM_DIR = os.path.join(HERE, "gmaps")
SEG_JSON = os.path.join(GM_DIR, "segments_sumo.json")
TARGETS_JSON = os.path.join(GM_DIR, "targets.json")
T_GREEN, T_JAM = 0.75, 0.40                       # mac dinh (tu dat); neu co gmaps/nguong_mau.json (fit_thresholds) thi dung nguong uoc luong
THRESH_JSON = os.path.join(GM_DIR, "nguong_mau.json")
if os.path.exists(THRESH_JSON):
    _t = json.load(open(THRESH_JSON, encoding="utf-8"))
    T_GREEN, T_JAM = float(_t["t_green"]), float(_t["t_jam"])
MIN_COVERAGE = 3.0          # % pixel co mau nhan dien duoc; thap hon thi bo dong do
MIN_FRAMES = 2              # khung gio can it nhat 2 khung khac nhau moi dung lam muc tieu


def ratio_class(r, tg=None, tj=None):
    tg = T_GREEN if tg is None else tg; tj = T_JAM if tj is None else tj
    return 1 if r >= tg else (2 if r >= tj else 4)


# ------------------------------------------------------------------ ghep vung -> edge
_SEG = None


def segments():
    """{ten vung: {street, direction, edges: {edge: [tu m, den m]}, length_m}} chi cac vung co edge"""
    global _SEG
    if _SEG is None:
        d = json.load(open(SEG_JSON, encoding="utf-8"))["segments"]
        _SEG = {k: v for k, v in d.items() if v["edges"]}
    return _SEG


def segment_edges():
    out = set()
    for s in segments().values():
        out |= set(s["edges"])
    return out


# ------------------------------------------------------------------ nhap CSV
def _day_type(d):
    return "weekday" if d.weekday() < 5 else "weekend"


def _find_json_dirs(csv_path, json_dir=None):
    if json_dir:
        return [json_dir]
    d = os.path.dirname(os.path.abspath(csv_path))
    return [d, os.path.dirname(d)]                 # .../GoogleMapsTraffic/analysis_output/ -> .../GoogleMapsTraffic/


def _capture_meta(image, dirs):
    if not image:
        return None
    base = os.path.splitext(os.path.basename(image))[0] + ".json"
    for d in dirs:
        p = os.path.join(d, base)
        if os.path.exists(p):
            try:
                return json.load(open(p, encoding="utf-8"))
            except (OSError, ValueError):
                return None
    return None


def read_frames(path, json_dir=None, stats=None):
    """-> (khung dung duoc [{t, rows: {vung: dong}, fresh}], so anh goc). Xem quy tac loc o dau file."""
    by_t = defaultdict(dict)
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            by_t[r["captured_at_local"]][r["segment"]] = r
    dirs = _find_json_dirs(path, json_dir)
    st = stats if stats is not None else {}
    st.update(fresh=0, stale_flagged=0, identical_dropped=0, no_json=0)
    frames, last = [], None
    for t in sorted(by_t):
        rows = by_t[t]
        sig = tuple((k, rows[k]["mean_congestion_score"], rows[k]["color_coverage_percent"], rows[k]["sample_pixels"]) for k in sorted(rows))
        meta = _capture_meta(next(iter(rows.values())).get("image"), dirs)
        if meta is not None and "refreshedBeforeCapture" in meta:
            if meta.get("refreshedBeforeCapture"):
                st["fresh"] += 1
                last = sig
                frames.append(dict(t=datetime.fromisoformat(t[:19]), rows=rows, fresh=True))
                continue
            if meta.get("sameAsPreviousFrame"):
                st["stale_flagged"] += 1
                continue
        else:
            st["no_json"] += 1
        if sig == last:
            st["identical_dropped"] += 1
            continue
        last = sig
        frames.append(dict(t=datetime.fromisoformat(t[:19]), rows=rows, fresh=False))
    return frames, len(by_t)


def import_csv(path, out=TARGETS_JSON, json_dir=None):
    import camera_data
    paths = [path] if isinstance(path, str) else list(path)
    fstats, frames, n_cap = {}, [], 0
    for p in paths:
        st = {}
        f, n = read_frames(p, json_dir, st)
        frames += f; n_cap += n
        for k, v in st.items():
            fstats[k] = fstats.get(k, 0) + v
    frames.sort(key=lambda fr: fr["t"])
    acc = defaultdict(lambda: defaultdict(list))       # (day, period) -> vung -> [diem]
    when = defaultdict(list)
    for fr in frames:
        day, per = _day_type(fr["t"]), camera_data.period_of(fr["t"].hour * 60 + fr["t"].minute)
        when[(day, per)].append(fr["t"].strftime("%d/%m %H:%M"))
        for seg, r in fr["rows"].items():
            if r["mean_congestion_score"] in ("", None) or float(r["color_coverage_percent"]) < MIN_COVERAGE:
                continue
            acc[(day, per)][seg].append(float(r["mean_congestion_score"]))
    tg = {}
    for (day, per), segs in acc.items():
        tg.setdefault(day, {})[per] = {
            s: dict(score=round(sum(v) / len(v), 3), n=len(v),
                    sd=round(math.sqrt(sum((x - sum(v) / len(v)) ** 2 for x in v) / (len(v) - 1)), 3) if len(v) > 1 else 0.0)
            for s, v in sorted(segs.items())}
    meta = dict(source=[os.path.abspath(p) for p in paths], imported=datetime.now().isoformat(timespec="seconds"), n_captures=n_cap,
                n_frames=len(frames), frozen_share=round(1 - len(frames) / max(n_cap, 1), 3), filter_stats=fstats,
                first=frames[0]["t"].isoformat() if frames else None, last=frames[-1]["t"].isoformat() if frames else None,
                frames_by_period={f"{d}|{p}": v for (d, p), v in sorted(when.items())}, min_frames=MIN_FRAMES,
                min_coverage=MIN_COVERAGE)
    json.dump(dict(meta=meta, targets=tg), open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    global _TG
    _TG = None
    return meta


_TG = None


def _load():
    global _TG
    if _TG is None:
        _TG = json.load(open(TARGETS_JSON, encoding="utf-8")) if os.path.exists(TARGETS_JSON) else {"targets": {}, "meta": {}}
    return _TG


def targets(day, period):
    """{vung: {score, n, sd}} chi vung ghep duoc vao SUMO va khung gio co >= MIN_FRAMES khung"""
    t = _load()["targets"].get(day, {}).get(period, {})
    seg = segments()
    t = {k: v for k, v in t.items() if k in seg}
    if not t or max(v["n"] for v in t.values()) < MIN_FRAMES:
        return {}
    return t


def has_targets(day, period):
    return bool(targets(day, period))


def meta():
    return _load().get("meta", {})


# ------------------------------------------------------------------ do trong SUMO
class GMapsMeter:
    """goi moi buoc mo phong; sau warmup lay mau moi `sample` giay"""

    def __init__(self, warmup=300.0, sample=2.0, window=60.0, bin_m=25.0):
        import camera_data
        self.PCU = camera_data.PCU
        self.warmup, self.sample, self.window, self.bin = warmup, sample, window, bin_m
        self.seg = segments()
        self.edge_range = defaultdict(list)                      # edge -> [(vung, lo, hi)]
        for s, d in self.seg.items():
            for e, (lo, hi) in d["edges"].items():
                self.edge_range[e].append((s, lo, hi))
        self.lanes, self.lane_speed = {}, {}
        self._next, self._win_end = warmup, warmup + window
        self.bins = defaultdict(lambda: [0.0, 0])                # (edge, i) -> [tong ti so, so mau] trong cua so
        self.win_scores = defaultdict(list)                      # vung -> [diem moi cua so]
        self.win_ratio = defaultdict(list)
        self.win_bins = defaultdict(list)                        # vung -> [[(chieu dai o, ti so)] moi cua so] de tinh lai voi nguong khac
        self.dens = defaultdict(lambda: [0.0, 0.0, 0])            # vung -> [tong xe, tong PCU, so mau]
        self._vt, self._sf, self._vmax = {}, {}, {}

    def _init(self, traci):
        # toc do cho phep GOC cua lan (doc tu file mang): canh ra bien co the bi ha toc do de mo phong tac phia ngoai,
        # khi do muc tac van phai so voi toc do binh thuong cua duong, giong cach Google so voi toc do binh thuong
        import scenarios as SC
        net = SC.net()
        for e in self.edge_range:
            n = traci.edge.getLaneNumber(e)
            self.lanes[e] = [f"{e}_{i}" for i in range(n)]
            for i, l in enumerate(self.lanes[e]):
                self.lane_speed[l] = net.getEdge(e).getLanes()[i].getSpeed()

    def _veh(self, traci, v):
        t = self._vt.get(v)
        if t is None:
            t = self._vt[v] = traci.vehicle.getTypeID(v)
            self._sf[v] = traci.vehicle.getSpeedFactor(v)
            self._vmax[v] = traci.vehicle.getMaxSpeed(v)
        return t

    def __call__(self, traci, now):
        if now + 1e-9 < self._next:
            return
        if not self.lanes:
            self._init(traci)
        self._next = now + self.sample
        cnt = defaultdict(lambda: [0.0, 0.0])
        for e, rngs in self.edge_range.items():
            for l in self.lanes[e]:
                ls = self.lane_speed[l]
                for v in traci.lane.getLastStepVehicleIDs(l):
                    t = self._veh(traci, v)
                    if t.startswith("ev_"):
                        continue
                    pos = traci.vehicle.getLanePosition(v)
                    allowed = max(0.5, min(ls * self._sf[v], self._vmax[v]))
                    r = min(1.0, traci.vehicle.getSpeed(v) / allowed)
                    b = self.bins[(e, int(pos // self.bin))]; b[0] += r; b[1] += 1
                    for s, lo, hi in rngs:
                        if lo <= pos <= hi:
                            c = cnt[s]; c[0] += 1; c[1] += self.PCU.get(t, 1.0)
        for s in self.seg:
            d = self.dens[s]; d[0] += cnt[s][0]; d[1] += cnt[s][1]; d[2] += 1
        if now + 1e-9 >= self._win_end:
            self._close_window()
            self._win_end += self.window

    def _close_window(self):
        for s, d in self.seg.items():
            tot_w = tot_c = tot_r = 0.0
            wb = []
            for e, (lo, hi) in d["edges"].items():
                i0, i1 = int(lo // self.bin), int(max(lo, hi - 1e-6) // self.bin)
                for i in range(i0, i1 + 1):
                    a, b = max(lo, i * self.bin), min(hi, (i + 1) * self.bin)
                    w = max(0.0, b - a)
                    if w <= 0:
                        continue
                    sr, n = self.bins.get((e, i), (0.0, 0))
                    r = sr / n if n else 1.0
                    tot_w += w; tot_c += w * ratio_class(r); tot_r += w * r
                    wb.append((round(w, 1), round(r, 3)))
            if tot_w > 0:
                self.win_scores[s].append(tot_c / tot_w); self.win_ratio[s].append(tot_r / tot_w); self.win_bins[s].append(wb)
        self.bins.clear()

    def bins_dump(self):
        return {s: v for s, v in self.win_bins.items()}

    def sim_scores(self):
        return {s: sum(v) / len(v) for s, v in self.win_scores.items() if v}

    def compare(self, day, period, keep_bins=False):
        """-> dict(rows, err, within_05, n) ; rows co ca mat do mo phong (xe/km, PCU/km) cua tung vung"""
        if not self.win_scores:
            return None
        tg, sim = targets(day, period), self.sim_scores()
        rows = []
        for s, d in self.seg.items():
            n = max(self.dens[s][2], 1); km = max(d["length_m"], 1.0) / 1000.0
            row = dict(segment=s, street=d["street"], direction=d["direction"], length_m=d["length_m"],
                       sim=round(sim.get(s, 1.0), 2),
                       speed_ratio=round(sum(self.win_ratio[s]) / len(self.win_ratio[s]), 2) if self.win_ratio[s] else None,
                       veh_per_km=round(self.dens[s][0] / n / km, 1), pcu_per_km=round(self.dens[s][1] / n / km, 1))
            if s in tg:
                row.update(target=tg[s]["score"], n_frames=tg[s]["n"], diff=round(row["sim"] - tg[s]["score"], 2))
            rows.append(row)
        cmp_ = [r for r in rows if "target" in r]
        err = sum(abs(r["diff"]) for r in cmp_) / len(cmp_) if cmp_ else None
        return dict(day=day, period=period, rows=rows, n=len(cmp_), err=round(err, 3) if err is not None else None,
                    bins=(self.bins_dump() if keep_bins else None),
                    within_05=sum(1 for r in cmp_ if abs(r["diff"]) <= 0.5),
                    mean_target=round(sum(r["target"] for r in cmp_) / len(cmp_), 2) if cmp_ else None,
                    mean_sim=round(sum(r["sim"] for r in cmp_) / len(cmp_), 2) if cmp_ else None)


def scores_from_bins(bins, tg, tj):
    """diem mo phong moi vung tinh lai tu cac o (chieu dai, ti so toc do) voi nguong (tg, tj)"""
    out = {}
    for s, wins in bins.items():
        sc = []
        for wb in wins:
            W = sum(w for w, _ in wb)
            if W > 0:
                sc.append(sum(w * ratio_class(r, tg, tj) for w, r in wb) / W)
        if sc:
            out[s] = sum(sc) / len(sc)
    return out


def fit_error(c):
    return c["err"] if c and c.get("err") is not None else 0.0


def fmt_compare(c):
    if not c:
        return "(khong co so do Google Maps)"
    L = [f"So voi Google Maps ({c['day']}, {c['period']}): sai lech TB {c['err']} muc; {c['within_05']}/{c['n']} vung lech <= 0.5 muc"
         if c.get("err") is not None else f"Google Maps: chua co muc tieu cho ({c['day']}, {c['period']}) - chi in mat do mo phong"]
    L.append(f"  {'vung':44s} {'Google':>6s} {'mo phong':>8s} {'ti so v':>7s} {'xe/km':>6s} {'PCU/km':>6s}")
    for r in c["rows"]:
        L.append(f"  {r['segment'][:44]:44s} {r.get('target', '-'):>6} {r['sim']:>8} {r['speed_ratio'] if r['speed_ratio'] is not None else '-':>7} "
                 f"{r['veh_per_km']:>6} {r['pcu_per_km']:>6}")
    return "\n".join(L)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "import":
        args = sys.argv[2:]
        jd = None
        if "--json-dir" in args:
            i = args.index("--json-dir"); jd = args[i + 1]; args = args[:i] + args[i + 2:]
        m = import_csv(args, json_dir=jd)
        fs = m["filter_stats"]
        print(f"Da nhap {m['n_captures']} anh -> {m['n_frames']} khung dung duoc ({m['frozen_share']:.0%} bi bo)")
        print(f"  anh tai moi (tien ich 2.5.0): {fs['fresh']} | anh cu bi danh dau: {fs['stale_flagged']} | "
              f"anh khong co JSON 2.5.0: {fs['no_json']} | anh lap lien tiep bi bo: {fs['identical_dropped']}")
        for k, v in m["frames_by_period"].items():
            print(f"  {k:22s} {len(v):3d} khung  {'' if len(v) >= MIN_FRAMES else '(it hon ' + str(MIN_FRAMES) + ', khong dung)'}  {', '.join(v[:8])}{' ...' if len(v) > 8 else ''}")
        print(f"-> {TARGETS_JSON}")
    elif len(sys.argv) >= 2 and sys.argv[1] == "show":
        d = _load()
        for day, pers in d["targets"].items():
            for per in pers:
                t = targets(day, per)
                if t:
                    print(f"{day} {per}: {len(t)} vung, diem TB {sum(v['score'] for v in t.values()) / len(t):.2f}")
    else:
        print(__doc__)


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    main()
