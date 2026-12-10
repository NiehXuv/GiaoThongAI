"""RL: DQN dung chung tham so cho moi nut den (hanh dong GIU/CHUYEN, cung khong gian hanh dong voi MaxPressure)."""
import random
import numpy as np
import torch, torch.nn as nn
import traci
from base_ctl import AdaptiveBase, MIN_GREEN, MAX_GREEN, DEC

FEAT = 10


def featurize(spent, fc, fn):
    # fc/fn = (pressure, queue, load, wait, out_occ)
    return np.array([fc[1] / 8, fn[1] / 8, fc[2] / 12, fn[2] / 12, fc[3] / 150, fn[3] / 150,
                     fc[4], fn[4], spent / MAX_GREEN, np.clip((fn[0] - fc[0]) / 10, -2, 2)], dtype=np.float32)


class QNet(nn.Module):
    def __init__(self, h=64):
        super().__init__()
        self.f = nn.Sequential(nn.Linear(FEAT, h), nn.ReLU(), nn.Linear(h, h), nn.ReLU(), nn.Linear(h, 2))

    def forward(self, x):
        return self.f(x)


class RLCtl(AdaptiveBase):
    name = "rl"

    def __init__(self, tls=None, model: QNet = None, eps=0.0, train=False):
        super().__init__(tls)
        self.model = model or QNet()
        self.eps, self.train = eps, train
        self.pending = {}          # tl -> (s, a, t)
        self.trans = []            # (s, a, r, s2, dt)

    def accumulate(self, info, now):
        h = 0
        from base_ctl import lane_stats
        for l in info.in_lanes:
            h += lane_stats(l)[0]
        info.acc_cost += h

    def decide(self, info, g, nxt, spent, now, fc, fn):
        s = featurize(spent, fc, fn)
        if spent >= MAX_GREEN:
            a = 1 if fn[0] > 0 else 0
        elif self.train and random.random() < self.eps:
            a = random.random() < 0.35 and 1 or 0
        else:
            with torch.no_grad():
                # khong dung torch.from_numpy: loi 'Numpy is not available' khi torch va numpy lech phien ban (numpy 2.x)
                a = int(self.model(torch.tensor(s.tolist(), dtype=torch.float32)).argmax().item())
        if self.train:
            if info.tl in self.pending:
                s0, a0, t0 = self.pending[info.tl]
                dt = max(now - t0, 0.5)
                r = -info.acc_cost * self.dt_step / (10.0 * DEC)
                self.trans.append((s0, a0, r, s, dt))
            info.acc_cost = 0.0
            self.pending[info.tl] = (s, a, now)
        return a

    dt_step = 0.5
