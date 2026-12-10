"""Bo dieu khien den co so (khong xe uu tien): Fixed / MaxPressure / RL (DQN dung chung tham so).

Moi nut den "co the dieu chinh" la nut co >=2 pha xanh, moi pha xanh deu theo sau boi 1 pha vang.
Hanh dong chung cho moi thuat toan: tai moi thoi diem quyet dinh (moi DEC giay, khi da qua MIN_GREEN):
    0 = GIU xanh them DEC giay      1 = CHUYEN sang pha xanh ke tiep (qua pha vang cua chuong trinh)
=> tat ca thuat toan duoc so sanh tren cung khong gian hanh dong; thu tu pha va thoi gian vang khong doi.
"""
import numpy as np
import traci

MIN_GREEN = 8.0
MAX_GREEN = 60.0
DEC = 4.0            # chu ky ra quyet dinh (s)
MOVING_W = 0.35      # trong so xe dang chay so voi xe dang dung
OUT_W = 0.5          # trong so ap luc ha luu (xe tren lan ra)
GUARD = None         # neu dat (vd 0.85): huong di co lan ra day hon nguong nay khong duoc tinh ap luc (chong ket nut)


class TLInfo:
    def __init__(self, tl):
        self.tl = tl
        prog = [p for p in traci.trafficlight.getAllProgramLogics(tl) if p.programID == "0"][0]
        self.phases = [(p.duration, p.state) for p in prog.phases]
        n = len(self.phases)
        self.greens = [i for i, (_, s) in enumerate(self.phases) if "y" not in s and any(c in "Gg" for c in s)]
        self.adaptive = (len(self.greens) >= 2 and
                         all("y" in self.phases[(g + 1) % n][1] for g in self.greens))
        links = traci.trafficlight.getControlledLinks(tl)
        self.links = {}                 # g -> list (in,out)
        out_deg, in_deg = {}, {}
        for i, ls in enumerate(links):
            for (a, b, _) in ls:
                out_deg.setdefault(a, set()).add(b)
                in_deg.setdefault(b, set()).add(a)
        self.out_deg = {k: len(v) for k, v in out_deg.items()}
        self.in_deg = {k: len(v) for k, v in in_deg.items()}
        for g in self.greens:
            st = self.phases[g][1]
            s = set()
            for i, c in enumerate(st):
                if c in "Gg" and i < len(links):
                    for (a, b, _) in links[i]:
                        s.add((a, b))
            self.links[g] = sorted(s)
        self.in_lanes = sorted(out_deg.keys())
        self.lane_len = {}
        for l in set(self.in_lanes) | set(in_deg.keys()):
            self.lane_len[l] = traci.lane.getLength(l)
        # trang thai theo doi
        self.last_dec = -1e9
        self.acc_cost = 0.0
        self.acc_t = 0.0


def lane_stats(l):
    """(PCU dang dung, PCU tren lan). v10: tinh theo PCU (xe may 0.3) - voi toan o to thi bang dung so xe nhu v6-v9"""
    from ev_layer import pcu
    h = n = 0.0
    for v in traci.lane.getLastStepVehicleIDs(l):
        w = pcu(v); n += w
        if traci.vehicle.getSpeed(v) < 0.1:
            h += w
    return h, n


def lane_load(l):
    h, n = lane_stats(l)
    return h + MOVING_W * (n - h)


def phase_features(info: TLInfo, g, cache):
    """tra ve (pressure, queue_in, load_in, wait_in, out_occ) cua pha g"""
    pr = 0.0; q = 0.0; w = 0.0; outs = []
    seen_in = set()
    for (a, b) in info.links[g]:
        if a not in cache:
            h_, n_ = lane_stats(a)
            cache[a] = (h_ + MOVING_W * (n_ - h_), h_, traci.lane.getWaitingTime(a))
        if b not in cache:
            cache[b] = (lane_load(b), traci.lane.getLastStepHaltingNumber(b), 0.0)
        la, ha, wa = cache[a]
        lb = cache[b][0]
        if GUARD is not None and lb / max(1.0, info.lane_len[b] / 7.5) > GUARD:
            pass                                   # lan ra gan day -> cho di cung vo ich
        else:
            pr += la / info.out_deg[a] - OUT_W * lb / info.in_deg[b]
        if a not in seen_in:
            seen_in.add(a); q += ha; w += wa
        outs.append(min(1.5, cache[b][0] / max(1.0, info.lane_len[b] / 7.5)))
    return pr, q, sum(cache[a][0] for a in seen_in), w, (float(np.mean(outs)) if outs else 0.0)


class FixedCtl:
    """Chuong trinh den co dinh cua netconvert (khong lam gi)."""
    name = "fixed"

    def __init__(self, tls=None):
        pass

    def step(self, now, busy=()):
        pass


class AdaptiveBase:
    def __init__(self, tls=None):
        ids = tls or list(traci.trafficlight.getIDList())
        self.info = {t: TLInfo(t) for t in ids}
        self.info = {t: i for t, i in self.info.items() if i.adaptive}
        self.n_switch = 0
        self.min_green = MIN_GREEN

    def decide(self, info, g, nxt, spent, now, feat_cur, feat_next):
        raise NotImplementedError

    def step(self, now, busy=()):
        for tl, info in self.info.items():
            self.accumulate(info, now)
            if tl in busy:
                continue
            ph = traci.trafficlight.getPhase(tl)
            if ph not in info.links:           # dang vang -> khong lam gi
                continue
            spent = traci.trafficlight.getSpentDuration(tl)
            if spent < self.min_green or now - info.last_dec < DEC - 1e-6:
                continue
            n = len(info.phases)
            yidx = (ph + 1) % n
            nxt = (yidx + 1) % n
            while nxt not in info.links:
                nxt = (nxt + 1) % n
            cache = {}
            fc = phase_features(info, ph, cache)
            fn = phase_features(info, nxt, cache)
            a = self.decide(info, ph, nxt, spent, now, fc, fn)
            info.last_dec = now
            if a == 1:
                traci.trafficlight.setPhase(tl, yidx)
                self.n_switch += 1
            else:
                traci.trafficlight.setPhaseDuration(tl, DEC + 1.0)

    def accumulate(self, info, now):
        pass


class MaxPressureCtl(AdaptiveBase):
    name = "maxpressure"

    def __init__(self, tls=None, switch_cost=1.5, min_green=MIN_GREEN, out_w=None, guard="keep", sw_k=0.0):
        super().__init__(tls)
        self.switch_cost = switch_cost
        self.min_green = min_green
        self.sw_k = sw_k                     # tang nguong chuyen pha theo tong hang doi (tai cao -> pha dai hon)
        if out_w is not None:
            globals()["OUT_W"] = out_w
        globals()["GUARD"] = None if guard == "keep" else guard

    def decide(self, info, g, nxt, spent, now, fc, fn):
        if spent >= MAX_GREEN:
            return 1 if fn[0] > 0 else 0
        return 1 if fn[0] - fc[0] > self.switch_cost + self.sw_k * (fc[1] + fn[1]) else 0


class ActuatedCtl(AdaptiveBase):
    """Den cam ung kieu thuc te (gap-out / max-out): giu xanh khi con xe sap toi vach dung (trong gap_dist m),
    chuyen pha khi het xe toi (va huong khac co xe cho) hoac dat MAX_GREEN."""
    name = "actuated"

    def __init__(self, tls=None, gap_dist=30.0, min_green=MIN_GREEN):
        super().__init__(tls)
        self.gap_dist, self.min_green = gap_dist, min_green

    def _arriving(self, info, g):
        n = 0
        for a in {a for a, _ in info.links[g]}:
            L = info.lane_len[a]
            for v in traci.lane.getLastStepVehicleIDs(a):
                if L - traci.vehicle.getLanePosition(v) < self.gap_dist:
                    n += 1
        return n

    def decide(self, info, g, nxt, spent, now, fc, fn):
        waiting_next = fn[2] > 0
        if spent >= MAX_GREEN:
            return 1 if waiting_next else 0
        if waiting_next and self._arriving(info, g) == 0:
            return 1
        return 0


class ShortCycleCtl(AdaptiveBase):
    """Chu ky co dinh NGAN (moi pha xanh `green` giay): moc 'co dinh duoc chinh tay' de so voi RL/MP."""
    name = "cyc"

    def __init__(self, tls=None, green=16.0):
        super().__init__(tls)
        self.green = green
        self.min_green = min(MIN_GREEN, green)

    def decide(self, info, g, nxt, spent, now, fc, fn):
        return 1 if spent >= self.green else 0
