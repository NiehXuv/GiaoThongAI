#!/usr/bin/env python3
"""
Thoi gian den THEO GIO TRONG NGAY, suy tu so lieu camera (signal_timing.csv).

Y tuong: moi nut den co mot "lich" gom cac doan gio, moi doan mot ke hoach (chu ky, thoi gian xanh/do).
Mo phong bat dau tai mot gio dong ho (vd 07:30, ngay thuong); khi dong ho mo phong qua moc doi ke hoach
thi chuong trinh den cua nut do duoc doi (xem TodManager).

DO TIN CAY cua tung nut (cot 'bac' khi in bang):
  A = do truc tiep tren den (dong CSV co source = light:...): co chu ky + xanh/vang/do, thay doi theo gio.
  B = chi uoc luong duoc CHU KY tu dong xe (source = view) va cac lan do du nhat quan; ti le xanh giu cua mang
      (netconvert); gio doi ke hoach muon cua nut bac A co cung chu ky ban ngay (cung cum dieu khien - GIA DINH).
  C = khong co so lieu dung duoc: dung lich cua nut mau (default_group trong signal_map.json) - GIA DINH.

Cach suy ra lich cua nut bac A (lam lai tu dau moi khi CSV doi, khong co so nao gan cung):
  1. Bo dong den co sharpness < 0.6 (chu ky khong dang tin).
  2. Gom cac chu ky cach nhau <= 2.5 s thanh mot ke hoach (vd 47.9-48.1 -> ke hoach 48 s).
  3. Xep cac lan do theo gio trong ngay; hai lan do lien tiep khac ke hoach -> moc doi nam giua khoang trong
     (lam tron 15 phut; neu hai lan do sat nhau thi moc la chinh xac). Ngay thuong va cuoi tuan duoc gop lai
     neu khong mau thuan nhau.
  4. Xanh cua moi ke hoach = trung vi (co trong so theo so mau) cua cac dong co edge_gap <= 6 s.

Dung:
  python tod_signals.py                       in bang lich cua moi nut + canh bao
  python tod_signals.py --at 07:30 --day weekday    in chuong trinh den cua moi nut tai gio do
  python tod_signals.py --json signal_plans.json    xuat lich ra json
"""
import argparse, csv, json, os, sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "signal_timing.csv")
MAP_PATH = os.path.join(HERE, "signal_map.json")
NET_PATH = os.path.join(HERE, "hcm_v10.net.xml")

DAYMIN = 1440
LAMP_SHARP = 0.6        # dong den: sharpness toi thieu de tin chu ky
SPLIT_EDGE_GAP = 6.0    # dong den: edge_gap toi da de tin xanh/do
CL_TOL = 2.5            # s: hai chu ky cach nhau <= muc nay la cung mot ke hoach
REL_TOL = 0.025         # dong view: sai so tuong doi khi gom chu ky
MULT_TOL = 2.0          # s: sai so khi nhan ra chu ky gap 2-3 lan (bo lo mot lan doi mau)
VIEW_MIN_ROWS = 4       # dong view: so lan do trung nhau toi thieu
VIEW_MIN_SUPPORT = 0.3  # dong view: ti le lan do trung nhau toi thieu
MIN_STAGE = 5           # s: pha ngan nhat cho phep
DAYS = ("weekday", "weekend")
DAY_VI = {"weekday": "ngày thường", "weekend": "cuối tuần"}


def hm(s):
    h, m = str(s).strip().split(":")[:2]
    return int(h) * 60 + int(m)


def fmt(m):
    m = int(round(m)) % DAYMIN
    return f"{m // 60:02d}:{m % 60:02d}"


def wmedian(pairs):
    """trung vi co trong so; pairs = [(gia tri, trong so)]"""
    pairs = sorted((v, w) for v, w in pairs if v is not None and w > 0)
    if not pairs:
        return None
    half, acc = sum(w for _, w in pairs) / 2.0, 0.0
    for v, w in pairs:
        acc += w
        if acc >= half:
            return v
    return pairs[-1][0]


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


class Obs:
    __slots__ = ("cam", "name", "src", "day", "period", "a", "b", "samples", "cycle", "green", "amber", "red", "gap", "sharp", "cid")

    def __init__(self, r):
        self.cam, self.name, self.src, self.day, self.period = r["camera"], r["name"], r["source"], r["day_type"], r["period"]
        self.a, self.b = hm(r["from"]), hm(r["to"]) + 1          # 'to' la phut cuoi (tinh ca phut do)
        if self.b <= self.a:
            self.b += DAYMIN
        self.samples = _f(r["samples"]) or 1.0
        self.cycle, self.green, self.amber, self.red = _f(r["cycle_s"]), _f(r["green_s"]), _f(r["amber_s"]), _f(r["red_s"])
        self.gap, self.sharp = _f(r["edge_gap_s"]), _f(r["sharpness"]) or 0.0

    @property
    def lamp(self):
        return self.src.startswith("light")


def read_csv(path=CSV_PATH):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [Obs(r) for r in csv.DictReader(f) if _f(r.get("cycle_s")) is not None]


# ====================================================================== nut bac A: lich tu den do truc tiep
def _clusters(obs):
    cl = []
    for o in sorted(obs, key=lambda o: o.cycle):
        if cl and o.cycle - cl[-1][-1].cycle <= CL_TOL:
            cl[-1].append(o)
        else:
            cl.append([o])
    return cl


def _drop_multiples(good, notes):
    """bo lan do co chu ky ~ 2x hoac 3x mot ke hoach khac (den doi mau ma camera bo lo mot lan -> do ra gap doi)"""
    cl = _clusters(good)
    centers = [(wmedian([(o.cycle, o.samples) for o in g]), len(g)) for g in cl]
    keep, drop = [], []
    for g in cl:
        c = wmedian([(o.cycle, o.samples) for o in g])
        mult = any(n > len(g) and any(abs(c - k * c0) <= MULT_TOL * k for k in (2, 3)) for c0, n in centers if c0 < c)
        (drop if mult else keep).extend(g)
    if drop:
        notes.append("bỏ %d lần đo có chu kỳ gấp 2–3 lần một kế hoạch khác (camera bỏ lỡ một lần đổi màu): %s" % (
            len(drop), ", ".join(f"{DAY_VI[o.day]} {fmt(o.a)} → {o.cycle:.0f} s" for o in drop)))
    return keep


def _hour_votes(obs):
    """phieu theo tung gio: {gio: {cid: trong so}} (trong so = so phut chong len gio do x so mau)"""
    v = {}
    for o in obs:
        for h in range(24):
            for k in (0, DAYMIN):
                ov = min(o.b, h * 60 + 60 + k) - max(o.a, h * 60 + k)
                if ov > 0:
                    v.setdefault(h, {}); v[h][o.cid] = v[h].get(o.cid, 0) + ov * o.samples
    return v


def _day_hours(good, day):
    """ke hoach (cid) cho tung gio 0..23 cua mot loai ngay.
    Gio co so do: ke hoach nhieu phieu nhat. Gio khong co: lay gio do cua loai ngay kia neu co, khong thi gio gan nhat."""
    mine = _hour_votes([o for o in good if o.day == day])
    other = _hour_votes([o for o in good if o.day != day])
    plan, src = {}, {}
    for h in range(24):
        if h in mine:
            plan[h], src[h] = max(mine[h], key=mine[h].get), "do"
        elif h in other:
            plan[h], src[h] = max(other[h], key=other[h].get), "ngay_khac"
    for h in range(24):
        if h not in plan:
            for d in range(1, 13):
                for hh in ((h - d) % 24, (h + d) % 24):
                    if hh in mine or hh in other:
                        vv = mine.get(hh) or other.get(hh)
                        plan[h], src[h] = max(vv, key=vv.get), "gan_nhat"
                        break
                if h in plan:
                    break
    return plan, src


def _hours_to_segments(plan, src):
    """gop cac gio lien tiep cung ke hoach thanh doan [start, end) (phut); doan qua nua dem co start < 0"""
    segs = []
    for h in range(24):
        if segs and segs[-1]["plan"] == plan[h]:
            segs[-1]["end"] = h * 60 + 60; segs[-1]["filled"] += src[h] != "do"
        else:
            segs.append(dict(start=h * 60, end=h * 60 + 60, plan=plan[h], filled=int(src[h] != "do")))
    if len(segs) > 1 and segs[0]["plan"] == segs[-1]["plan"]:
        last = segs.pop()
        segs[0]["start"] = last["start"] - DAYMIN; segs[0]["filled"] += last["filled"]
    for sg in segs:
        sg["exact"] = None; sg["gap"] = 0
    return segs


def lamp_schedule(obs):
    """-> dict(plans, segments, per_day, notes) cho mot nut co so lieu den truc tiep; None neu khong du.
    Du lieu nhieu ngay: moi gio trong ngay chon ke hoach co nhieu lan do nhat (bo phieu), khong xep cac lan do thanh mot day."""
    good = [o for o in obs if o.lamp and o.sharp >= LAMP_SHARP]
    if not good:
        return None
    notes = []
    dropped = [o for o in obs if o.lamp and o.sharp < LAMP_SHARP]
    if dropped:
        notes.append("bỏ %d dòng đèn có sharpness < %.1f" % (len(dropped), LAMP_SHARP))
    good = _drop_multiples(good, notes)
    plans = []
    for cid, grp in enumerate(_clusters(good)):
        for o in grp:
            o.cid = cid
        split = [o for o in grp if o.green is not None and o.gap is not None and o.gap <= SPLIT_EDGE_GAP]
        plans.append(dict(cycle=int(round(wmedian([(o.cycle, o.samples) for o in grp]))), n=len(grp), n_split=len(split),
                          green=wmedian([(o.green, o.samples) for o in split]),
                          amber=wmedian([(o.amber, o.samples) for o in split]),
                          red=wmedian([(o.red, o.samples) for o in split]),
                          # xanh rieng theo loai ngay chi dung khi co >= 3 lan do cua loai ngay do (it hon thi gop chung)
                          green_day={d: (wmedian([(o.green, o.samples) for o in split if o.day == d])
                                         if sum(o.day == d for o in split) >= 3 else None) for d in DAYS},
                          green_range=(min((o.green for o in split), default=None), max((o.green for o in split), default=None))))
    per_day = {}
    for d in DAYS:
        plan, src = _day_hours(good, d)
        per_day[d] = _hours_to_segments(plan, src)
    nfill = {d: sum(sg["filled"] for sg in per_day[d]) for d in DAYS}
    notes.append("giờ không có lần đo được lấp từ loại ngày kia hoặc giờ gần nhất: " +
                 ", ".join(f"{DAY_VI[d]} {nfill[d]}/24 giờ" for d in DAYS))
    return dict(plans=plans, segments=per_day["weekday"], per_day=per_day, notes=notes)


# ====================================================================== nut bac B: chu ky tu dong xe
ZONES_PATH = os.path.join(HERE, "camera", "camera_zones_sumo.csv")
_QZ = None


def queue_zones():
    """(camera_id, zone) cua cac vung HANG CHO truoc vach dung. Vung 'sau nut' va 'trong nut' thay xe xa ra tu ca hai pha
    nen do ra NUA chu ky (~38-42 s thay vi ~84 s) -> khong dung de uoc luong chu ky."""
    global _QZ
    if _QZ is None:
        _QZ = set()
        if os.path.exists(ZONES_PATH):
            for z in csv.DictReader(open(ZONES_PATH, encoding="utf-8-sig")):
                if "before" in z["role"]:
                    _QZ.add((z["camera_id"], z["zone"]))
    return _QZ


def view_cycle(obs):
    qz = queue_zones()
    rows = [o for o in obs if not o.lamp and (o.src == "view" or (o.src.startswith("zone:") and (o.cam, o.src[5:]) in qz))]
    if not rows:
        return None
    best = None
    for r in rows:
        mem = [x for x in rows if abs(x.cycle - r.cycle) <= REL_TOL * r.cycle]
        score = sum(x.sharp for x in mem)
        if best is None or score > best[0]:
            best = (score, mem)
    mem = best[1]
    c = wmedian([(x.cycle, x.sharp) for x in mem])
    return dict(cycle=c, n=len(rows), hits=len(mem), support=len(mem) / len(rows),
                ok=len(mem) >= VIEW_MIN_ROWS and len(mem) / len(rows) >= VIEW_MIN_SUPPORT)


# ====================================================================== tong hop
class Plans:
    def __init__(self, csv_path=CSV_PATH, map_path=MAP_PATH, net_path=NET_PATH):
        self.csv_path = csv_path
        self.map = json.load(open(map_path, encoding="utf-8"))
        root = ET.parse(net_path).getroot()
        self.net_prog = {t.get("id"): [(float(p.get("duration")), p.get("state")) for p in t.findall("phase")]
                         for t in root.findall("tlLogic")}
        obs = read_csv(csv_path)
        cams = self.map["cameras"]
        self.unmapped = sorted({f"{o.name} ({o.cam})" for o in obs if o.cam not in cams})
        self.unused = sorted({cams[o.cam]["name"] + " → " + cams[o.cam].get("node", "không có trong mạng")
                              for o in obs if o.cam in cams and not cams[o.cam].get("tl")})
        by_tl = {}
        for o in obs:
            tl = cams.get(o.cam, {}).get("tl")
            if tl in self.net_prog:
                by_tl.setdefault(tl, []).append(o)
        self.tl = {}
        # ---- bac A
        for tl, ob in by_tl.items():
            sch = lamp_schedule(ob)
            if sch:
                street = next((cams[o.cam].get("lamp_street", "main") for o in ob if o.lamp), "main")
                self.tl[tl] = dict(tier="A", lamp_street=street, follow=None, view=view_cycle(ob), **sch)
        leaders = list(self.tl)
        default = self.map.get("default_group") if self.map.get("default_group") in self.tl else (leaders[0] if leaders else None)
        # ---- bac B / C
        for tl in self.net_prog:
            if tl in self.tl:
                continue
            v = view_cycle(by_tl.get(tl, []))
            notes = []
            if v and v["ok"]:
                lead = self._match_leader(v["cycle"], leaders)
                if lead:
                    self.tl[tl] = dict(tier="B", follow=lead, view=v, notes=[
                        f"camera: {v['hits']}/{v['n']} lần đo ra ≈{v['cycle']:.0f} s → cùng chu kỳ ban ngày với {lead}; giờ đổi kế hoạch mượn của {lead}"])
                else:
                    self.tl[tl] = dict(tier="B", follow=None, view=v, own_cycle=int(round(v["cycle"])), notes=[
                        f"camera: {v['hits']}/{v['n']} lần đo ra ≈{v['cycle']:.0f} s; không trùng nút bậc A nào → giữ chu kỳ này cả ngày (không có số liệu đêm)"])
                continue
            if v:
                notes.append(f"camera có {v['n']} lần đo nhưng không nhất quán (nhiều nhất {v['hits']} lần trùng ≈{v['cycle']:.0f} s) → không dùng")
            else:
                notes.append("không có camera")
            if default:
                notes.append(f"dùng lịch của nút mẫu {default}")
            self.tl[tl] = dict(tier="C", follow=default, view=v, notes=notes)

    def _match_leader(self, cyc, leaders):
        """nut bac A co ke hoach DAI NHAT trong ngay trung chu ky (sai so 2.5%)"""
        for lead in leaders:
            L = self.tl[lead]
            dur = {}
            for s in L["segments"]:
                dur[s["plan"]] = dur.get(s["plan"], 0) + s["end"] - s["start"]
            main = L["plans"][max(dur, key=dur.get)]["cycle"]
            if abs(main - cyc) <= REL_TOL * main:
                return lead
        return None

    # ---- tra cuu
    def name(self, tl):
        return self.map.get("tl_names", {}).get(tl, tl)

    def _segs(self, tl, day):
        T = self.tl[tl]
        src = self.tl[T["follow"]] if T.get("follow") else T
        if "segments" not in src:
            return None, src
        segs = (src.get("per_day") or {}).get(day) or src["segments"]
        return segs, src

    def at(self, tl, minute, day="weekday"):
        """-> dict(cycle, green(lamp)|None, lamp_street, seg=(start,end), basis) tai phut `minute` trong ngay"""
        T = self.tl[tl]
        segs, src = self._segs(tl, day)
        if segs is None:                                  # bac B khong theo ai: mot chu ky ca ngay
            return dict(cycle=T["own_cycle"], green=None, lamp_street=None, seg=(0, DAYMIN), key=(T["own_cycle"], None))
        m = minute % DAYMIN
        for s in segs:
            for k in (-DAYMIN, 0, DAYMIN):
                if s["start"] <= m + k < s["end"]:
                    p = src["plans"][s["plan"]]
                    g = None
                    if T["tier"] == "A":
                        g = p["green_day"].get(day) if p["green_day"].get(day) is not None else p["green"]
                    return dict(cycle=p["cycle"], green=g, lamp_street=T.get("lamp_street"), seg=(s["start"], s["end"]),
                                key=(p["cycle"], None if g is None else round(g)))
        raise RuntimeError(f"lich cua {tl} khong phu het 24 h")

    def program(self, tl, minute, day="weekday"):
        """chuong trinh den [(giay, state)] cua nut tl tai phut `minute`; giu nguyen thu tu pha + pha vang cua mang"""
        orig = self.net_prog[tl]
        a = self.at(tl, minute, day)
        C = a["cycle"]
        ys = [i for i, (_, s) in enumerate(orig) if "y" in s]
        st = [i for i in range(len(orig)) if i not in ys]
        if not ys:                                        # nut luon xanh (K0): chi them pha do khi co so lieu den
            if a["green"] is None:
                return list(orig)
            s0 = orig[0][1]
            amber = 3.0
            orig = [(0, s0), (amber, "".join("y" if c in "Gg" else c for c in s0)),
                    (0, "".join("r" if c in "Gg" else c for c in s0))]
            ys, st = [1], [0, 2]
        ysum = sum(orig[i][0] for i in ys)
        avail = C - ysum
        dur = {}
        if a["green"] is not None and len(st) == 2:
            g = a["green"]
            if a["lamp_street"] == "cross":               # den do duoc la cua duong cat ngang
                B = g + (orig[ys[0]][0] if len(ys) == 1 else 0)   # 1 pha vang: do cua huong trong mang = xanh + vang cua duong ngang
                A = avail - B
            else:
                A = g
                B = avail - A
            A = int(round(min(max(A, MIN_STAGE), avail - MIN_STAGE)))
            dur[st[0]], dur[st[1]] = A, avail - A
        else:                                             # khong biet ti le xanh: giu ti le cua mang
            tot = sum(orig[i][0] for i in st)
            left = avail
            for i in st[:-1]:
                dur[i] = int(round(min(max(avail * orig[i][0] / tot, MIN_STAGE), avail - MIN_STAGE * (len(st) - 1))))
                left -= dur[i]
            dur[st[-1]] = left
        return [((dur[i] if i in dur else d), s) for i, (d, s) in enumerate(orig)]

    def change_minutes(self, tl, day="weekday"):
        segs, _ = self._segs(tl, day)
        return [] if segs is None or len(segs) < 2 else sorted({s["start"] % DAYMIN for s in segs})

    # ---- bao cao
    def describe(self, tl, day="weekday"):
        T = self.tl[tl]
        segs, src = self._segs(tl, day)
        out = []
        if segs is None:
            pr = self.program(tl, 0, day)
            out.append(dict(span="cả ngày", cycle=T["own_cycle"], prog=pr, exact=None))
            return out
        for s in sorted(segs, key=lambda s: s["start"] % DAYMIN):
            mid = (s["start"] + s["end"]) / 2.0
            out.append(dict(span=f"{fmt(s['start'])}–{fmt(s['end'])}", cycle=src["plans"][s["plan"]]["cycle"],
                            prog=self.program(tl, mid, day), exact=s["exact"], gap=s["gap"]))
        return out

    def report(self, day="weekday"):
        L = [f"LỊCH ĐÈN THEO GIỜ ({DAY_VI[day]}) — nguồn: {os.path.basename(self.csv_path)}",
             "Bậc A = đo trực tiếp trên đèn · B = chỉ ước lượng được chu kỳ từ dòng xe · C = không có số liệu, dùng lịch nút mẫu", ""]
        order = sorted(self.tl, key=lambda t: ("ABC".index(self.tl[t]["tier"]), t))
        for tl in order:
            T = self.tl[tl]
            L.append(f"[{T['tier']}] {tl:4s} {self.name(tl)}" + (f"   (lịch theo {T['follow']})" if T.get("follow") else ""))
            if T["tier"] == "A":
                for d in self.describe(tl, day):
                    ph = " | ".join(f"{s} {x:g}s" for x, s in d["prog"])
                    mark = ""
                    L.append(f"       {d['span']:13s} chu kỳ {d['cycle']:3d} s :  {ph}{mark}")
                for p in T["plans"]:
                    if p["green"] is not None:
                        L.append(f"       · kế hoạch {p['cycle']} s: đèn đo được xanh {p['green']:.1f} / vàng {p['amber']:.1f} / đỏ {p['red']:.1f} s "
                                 f"({p['n']} lần đo, {p['n_split']} lần dùng cho xanh/đỏ, xanh dao động {p['green_range'][0]:.1f}–{p['green_range'][1]:.1f})")
                L.append("       · đèn đo được là của " + ("hướng có trong mạng" if T["lamp_street"] == "main" else
                         "đường cắt ngang → hướng trong mạng xanh khi đèn đó đỏ") + " (lamp_street trong signal_map.json)")
            else:
                L.append("       " + " · ".join(f"{d['span']}: {d['cycle']} s ({'/'.join(f'{x:g}' for x, _ in d['prog'])})"
                                                for d in self.describe(tl, day)))
            for n in T.get("notes", []):
                L.append(f"       · {n}")
        if self.unused:
            L += ["", "Camera có số liệu nhưng giao lộ không có đèn trong mạng v6 (không dùng):"] + [f"  - {u}" for u in self.unused]
        if self.unmapped:
            L += ["", "Camera CHƯA được ghép trong signal_map.json:"] + [f"  - {u}" for u in self.unmapped]
        return "\n".join(L)

    def to_json(self):
        return {d: {tl: dict(name=self.name(tl), tier=self.tl[tl]["tier"], follow=self.tl[tl].get("follow"),
                             notes=self.tl[tl].get("notes", []),
                             plans=[dict(span=x["span"], cycle=x["cycle"], exact=x["exact"],
                                         phases=[dict(duration=du, state=s) for du, s in x["prog"]])
                                    for x in self.describe(tl, d)])
                    for tl in sorted(self.tl)} for d in DAYS}


_PLANS = None


def plans():
    global _PLANS
    if _PLANS is None:
        _PLANS = Plans()
    return _PLANS


def parse_clock(s):
    """'07:30' -> phut trong ngay; bao loi ro rang neu sai dinh dang"""
    try:
        m = hm(s)
    except Exception:
        raise ValueError(f"gio '{s}' sai dinh dang, can HH:MM (vd 07:30)")
    if not (0 <= m < DAYMIN) or int(str(s).split(":")[1]) > 59:
        raise ValueError(f"gio '{s}' ngoai khoang 00:00-23:59")
    return m


# ====================================================================== chay cung mo phong (TraCI)
class TodManager:
    """Ap chuong trinh den theo gio vao mo phong dang chay.

    * start(): dat chuong trinh "0" cua moi nut theo gio bat dau (giu ten "0" de base_ctl / ev_layer dung nhu cu).
    * step(now): khi dong ho mo phong qua moc doi ke hoach cua mot nut -> doi chuong trinh nut do o DAU CHU KY ke tiep
      (pha 0 vua bat dau), va chi khi lop uu tien xe khong giu nut. Nut dang do thuat toan nen (mp/act/rl) tu dieu
      khien thi chi ghi nhan chu ky moi (thuat toan do khong chay theo thoi luong co dinh).
    """

    def __init__(self, clock, day="weekday", pl=None):
        self.pl = pl or plans()
        self.m0 = parse_clock(clock) if isinstance(clock, str) else float(clock)
        if day not in DAYS:
            raise ValueError(f"day phai la {DAYS}")
        self.clock, self.day = fmt(self.m0), day
        self.cur = {tl: self.pl.program(tl, self.m0, day) for tl in self.pl.tl}
        self.key = {tl: self.pl.at(tl, self.m0, day)["key"] for tl in self.pl.tl}
        self.pending = {}
        self.events = []
        self.n_switch = 0
        self._next = 0.0

    def minute(self, now):
        return self.m0 + now / 60.0

    def clock_at(self, now):
        m = self.minute(now)
        return f"{fmt(int(m))}:{int(round((m * 60) % 60)) % 60:02d}"

    def patch_net(self, evnet):
        """ghi de chuong trinh trong ev_layer.Net (lop uu tien xe doc thoi luong pha + pha vang tu day)"""
        for tl, pr in self.cur.items():
            if tl in evnet.programs:
                evnet.programs[tl] = list(pr)

    def summary(self):
        cyc = {}
        for tl, pr in self.cur.items():
            cyc.setdefault(int(round(sum(d for d, _ in pr))), []).append(tl)
        parts = [f"{c} s: {', '.join(sorted(v))}" for c, v in sorted(cyc.items())]
        return f"Đèn theo giờ thực tế: bắt đầu {self.clock} ({DAY_VI[self.day]}). Chu kỳ → " + " · ".join(parts)

    def _set(self, tl, prog, idx=0):
        import traci
        ph = [traci.trafficlight.Phase(float(d), s) for d, s in prog]
        traci.trafficlight.setProgramLogic(tl, traci.trafficlight.Logic("0", 0, idx, ph))
        traci.trafficlight.setProgram(tl, "0")
        traci.trafficlight.setPhase(tl, idx)

    def start(self):
        for tl, pr in self.cur.items():
            self._set(tl, pr, 0)
        self.events.append(f"[t={0.0:6.1f}] DEN {self.summary()}")

    def step(self, now, orch=None, base=None):
        import traci
        if now >= self._next:                              # moi giay mo phong kiem tra moc doi mot lan
            self._next = now + 1.0
            m = self.minute(now)
            for tl in self.cur:
                k = self.pl.at(tl, m, self.day)["key"]
                if k != self.key[tl] and self.pending.get(tl, (None,))[0] != k:
                    self.pending[tl] = (k, self.pl.program(tl, m, self.day))
        if not self.pending:
            return
        adaptive = getattr(base, "info", {}) if base is not None else {}
        noted = []
        for tl in list(self.pending):
            k, pr = self.pending[tl]
            jc = orch.jc.get(tl) if orch else None
            if tl not in adaptive:
                if jc is not None and jc.mode != "NORMAL":
                    continue                               # lop uu tien xe dang giu nut
                if traci.trafficlight.getProgram(tl) != "0" or traci.trafficlight.getPhase(tl) != 0 \
                        or traci.trafficlight.getSpentDuration(tl) > 0.5:
                    continue                               # cho dau chu ky
                self._set(tl, pr, 0)
            old = int(round(sum(d for d, _ in self.cur[tl])))
            new = int(round(sum(d for d, _ in pr)))
            self.cur[tl], self.key[tl] = pr, k
            del self.pending[tl]
            if jc is not None:
                jc.phases = list(pr)
            if orch is not None and tl in orch.net.programs:
                orch.net.programs[tl] = list(pr)
            self.n_switch += 1
            if tl in adaptive:
                noted.append((tl, old, new))
            else:
                self.events.append(f"[t={now:6.1f}] DEN {tl} ({self.pl.name(tl)}): {self.clock_at(now)} đổi kế hoạch, chu kỳ {old} s → "
                                   f"{new} s ({' / '.join(f'{d:g}' for d, _ in pr)}), đổi ở đầu chu kỳ")
        if noted:
            grp = {}
            for tl, old, new in noted:
                grp.setdefault((old, new), []).append(tl)
            for (old, new), tls in grp.items():
                self.events.append(f"[t={now:6.1f}] DEN {', '.join(sorted(tls))}: {self.clock_at(now)} lịch đổi chu kỳ {old} s → {new} s, nhưng "
                                   f"{len(tls)} nút này do thuật toán nền tự điều khiển nên chỉ ghi nhận (không ép thời lượng pha)")


def main():
    ap = argparse.ArgumentParser(description="Lich den theo gio suy tu signal_timing.csv")
    ap.add_argument("--csv", default=CSV_PATH); ap.add_argument("--map", default=MAP_PATH)
    ap.add_argument("--day", default="weekday", choices=DAYS)
    ap.add_argument("--at", help="HH:MM: in chuong trinh den cua moi nut tai gio nay")
    ap.add_argument("--json", help="xuat lich ra file json")
    a = ap.parse_args()
    pl = Plans(a.csv, a.map)
    if a.at:
        m = parse_clock(a.at)
        print(f"Chương trình đèn lúc {a.at} ({DAY_VI[a.day]}):")
        for tl in sorted(pl.tl):
            pr = pl.program(tl, m, a.day)
            print(f"  [{pl.tl[tl]['tier']}] {tl:4s} chu kỳ {sum(d for d, _ in pr):5.0f} s : " + " | ".join(f"{s} {d:g}s" for d, s in pr))
    else:
        print(pl.report(a.day))
    if a.json:
        json.dump(pl.to_json(), open(a.json, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("ghi", a.json)


if __name__ == "__main__":
    main()
