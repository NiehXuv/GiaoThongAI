#!/usr/bin/env python3
"""Huan luyen DQN (Double DQN, dung chung tham so cho moi nut den) tren kich ban nhu cau ngau nhien, khong xe uu tien.
   python train_rl.py --episodes 120 --out rl_model.pt [--bc 20]
--bc N: tien huan luyen bang bat chuoc MaxPressure N tap (imitation) roi tinh chinh bang DQN.
"""
import argparse, copy, os, random, sys, time
from collections import deque
import numpy as np, torch, torch.nn as nn
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenarios as SC, run
from rl_ctl import QNet, RLCtl
from base_ctl import MaxPressureCtl, phase_features, DEC
GAMMA = 0.9


def val_loss(model, seeds):
    tot = []
    for sd in seeds:
        s = SC.training_scenario(sd)
        r = run.run_episode(s, "rl", 0, sd, model=model, work=SC.TMP + "/val_rl", camera=False, gmaps=False)
        tot.append(r["mean_timeloss"])
    return float(np.mean(tot))


def baseline(seeds, algo):
    tot = []
    for sd in seeds:
        r = run.run_episode(SC.training_scenario(sd), algo, 0, sd, work=SC.TMP + "/val_" + algo, camera=False, gmaps=False)
        tot.append(r["mean_timeloss"])
    return float(np.mean(tot))


class BCRecorder(MaxPressureCtl):
    """chay MaxPressure nhung ghi lai (trang thai, hanh dong) de bat chuoc"""
    def __init__(self):
        super().__init__(switch_cost=1.5)
        self.data = []

    def decide(self, info, g, nxt, spent, now, fc, fn):
        from rl_ctl import featurize
        a = super().decide(info, g, nxt, spent, now, fc, fn)
        self.data.append((featurize(spent, fc, fn), a))
        return a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=120); ap.add_argument("--out", default="rl_model.pt")
    ap.add_argument("--bc", type=int, default=0); ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--val-every", type=int, default=10)
    a = ap.parse_args()
    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    model = QNet(); target = copy.deepcopy(model)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    val_seeds = [9001, 9002, 9003]
    mp_v = baseline(val_seeds, "mp"); fx_v = baseline(val_seeds, "fixed")
    print(f"[val] fixed={fx_v:.1f}  maxpressure={mp_v:.1f}", flush=True)
    if a.bc:
        X, Y = [], []
        for k in range(a.bc):
            holder = {}
            def mk():
                holder["c"] = BCRecorder(); return holder["c"]
            run.run_episode(SC.training_scenario(5000 + k), "mp", 0, 5000 + k, work=SC.TMP + "/bc", ctl=mk, camera=False, gmaps=False)
            for s, y in holder["c"].data:
                X.append(s); Y.append(y)
        X = torch.tensor(np.array(X).tolist(), dtype=torch.float32); Y = torch.tensor(Y)
        w = torch.tensor([1.0, float((Y == 0).sum()) / max(1, float((Y == 1).sum()))])
        for ep in range(300):
            idx = torch.randint(0, len(X), (256,))
            loss = nn.functional.cross_entropy(model(X[idx]), Y[idx], weight=w)
            opt.zero_grad(); loss.backward(); opt.step()
        # bien logit thanh Q-gia: chenh lech ~ +-1
        target.load_state_dict(model.state_dict())
        v = val_loss(model, val_seeds)
        print(f"[bc] {len(X)} mau, ti le CHUYEN={float(Y.float().mean()):.2f}  val={v:.1f}", flush=True)
    buf = deque(maxlen=100000); best = 1e9; steps = 0
    t0 = time.time()
    for ep in range(1, a.episodes + 1):
        eps = max(0.05, (0.3 if a.bc else 1.0) * (1 - ep / (0.6 * a.episodes)))
        holder = {}
        def mk():
            holder["c"] = RLCtl(model=model, eps=eps, train=True); return holder["c"]
        stat = {"n": 0, "loss": 0.0}

        def on_step(base, now):
            nonlocal steps
            while base.trans:
                buf.append(base.trans.pop())
            steps += 1
            if len(buf) >= 1000 and steps % 2 == 0:
                B = random.sample(buf, 128)
                s = torch.tensor(np.array([b[0] for b in B]).tolist(), dtype=torch.float32); ac = torch.tensor([b[1] for b in B])
                r = torch.tensor([b[2] for b in B], dtype=torch.float32)
                s2 = torch.tensor(np.array([b[3] for b in B]).tolist(), dtype=torch.float32)
                g = torch.tensor([GAMMA ** (b[4] / DEC) for b in B], dtype=torch.float32)
                with torch.no_grad():
                    a2 = model(s2).argmax(1, keepdim=True)
                    y = r + g * target(s2).gather(1, a2).squeeze(1)
                q = model(s).gather(1, ac.unsqueeze(1)).squeeze(1)
                loss = nn.functional.smooth_l1_loss(q, y)
                opt.zero_grad(); loss.backward(); nn.utils.clip_grad_norm_(model.parameters(), 5.0); opt.step()
                stat["n"] += 1; stat["loss"] += loss.item()
                if steps % 400 == 0:
                    target.load_state_dict(model.state_dict())
        sd = 1000 + ep
        r = run.run_episode(SC.training_scenario(sd), "rl", 0, sd, work=SC.TMP + "/train_ep", ctl=mk, on_step=on_step, camera=False, gmaps=False)
        msg = f"ep {ep:3d} eps={eps:.2f} buf={len(buf)} loss={stat['loss']/max(1,stat['n']):.4f} train_timeloss={r['mean_timeloss']:.1f} sw={r['switches']} t={time.time()-t0:.0f}s"
        if ep % a.val_every == 0 or ep == a.episodes:
            v = val_loss(model, val_seeds)
            msg += f"  | VAL rl={v:.1f} (fixed={fx_v:.1f}, mp={mp_v:.1f})"
            if v < best:
                best = v; torch.save(model.state_dict(), a.out); msg += "  *saved*"
        print(msg, flush=True)
    print(f"best val = {best:.1f}", flush=True)


if __name__ == "__main__":
    main()
