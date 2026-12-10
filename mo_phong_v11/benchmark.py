#!/usr/bin/env python3
"""Chay ma tran kich ban x cau hinh x seed, ghi results.jsonl (co the chay lai: bo qua cac muc da co)."""
import argparse, json, multiprocessing, os, signal, sys, time, traceback
# chay nhieu tien trinh song song: moi tien trinh chi dung 1 luong cho numpy/torch, neu khong OpenBLAS
# tao ~20 luong x bo dem rieng cho MOI tien trinh -> het bo nho ("OpenBLAS error: Memory allocation still failed")
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenarios as SC, run

CONFIGS = {                      # ten -> (algo, ev)
    "fixed": ("fixed", 0), "fixed+EVv6": ("fixed", 1), "fixed+EVv7": ("fixed", 2),
    "cyc12": ("cyc", 0),
    "act": ("act", 0), "act+EVv7": ("act", 2),
    "mp": ("mp", 0), "mp+EVv7": ("mp", 2),
    "rl": ("rl", 0), "rl+EVv7": ("rl", 2),
    "fixed+EVv10": ("fixed", 3), "mp+EVv10": ("mp", 3), "rl+EVv10": ("rl", 3),     # v10: chi do hang doi o doan co camera
}
LIB = SC.library()
_model = None


def _init_worker():
    signal.signal(signal.SIGINT, signal.SIG_IGN)      # Ctrl+C chi tien trinh chinh xu ly -> dung gon, khong do traceback


def job(a):
    global _model
    name, cfg, seed, mp_params, model_path, tod = a
    algo, ev = CONFIGS[cfg]
    ctl = None
    if algo == "mp":
        from base_ctl import MaxPressureCtl
        ctl = lambda: MaxPressureCtl(**mp_params)
    if algo == "cyc":
        from base_ctl import ShortCycleCtl
        ctl = lambda: ShortCycleCtl(green=12.0)
    try:
        if algo == "rl" and _model is None:
            import torch
            torch.set_num_threads(1)
            _model = run.load_rl(model_path)
        last = None
        for attempt in range(2):                      # SUMO doi khi chet luc khoi dong (thieu RAM, trung cong) -> thu lai 1 lan
            try:
                r = run.run_episode(LIB[name], algo, ev, seed, model=_model, ctl=ctl,
                                    work=f"{SC.TMP}/bm/{name}_{cfg}_{seed}", tod=tod)
                r["config"] = cfg
                return r
            except Exception as ex:
                last = ex
                try:
                    import traci; traci.close(False)
                except Exception:
                    pass
                time.sleep(3)
        raise last
    except Exception as ex:
        return {"_error": f"{type(ex).__name__}: {ex}", "scenario": name, "config": cfg, "seed": seed,
                "trace": traceback.format_exc()[-1500:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results.jsonl"); ap.add_argument("--seeds", default="101,102,103")
    ap.add_argument("--scenarios", default=""); ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--mp", default='{"switch_cost":1.5,"min_green":8,"out_w":0.5}')
    ap.add_argument("--model", default="rl_model.pt"); ap.add_argument("--procs", type=int, default=2)
    ap.add_argument("--clock", help="HH:MM: ep MOI kich ban chay voi den theo gio thuc te tu gio nay (mac dinh: theo tung kich ban)")
    ap.add_argument("--day", default="weekday", choices=["weekday", "weekend"])
    ap.add_argument("--no-tod", action="store_true", help="tat den theo gio cho moi kich ban")
    a = ap.parse_args()
    tod = "off" if a.no_tod else ((a.clock, a.day) if a.clock else "scenario")
    seeds = [int(x) for x in a.seeds.split(",")]
    names = a.scenarios.split(",") if a.scenarios else list(LIB)
    cfgs = a.configs.split(",")
    done = set()
    if os.path.exists(a.out):
        for l in open(a.out, encoding="utf-8"):
            d = json.loads(l); done.add((d["scenario"], d["config"], d["seed"]))
    jobs = []
    for n in names:
        s = LIB[n]; hasev = bool(s.evs or s.random_evs)
        for c in cfgs:
            algo, ev = CONFIGS[c]
            if ev and not hasev:
                continue
            for sd in seeds:
                if (n, c, sd) not in done:
                    jobs.append((n, c, sd, json.loads(a.mp), a.model, tod))
    print(f"{len(jobs)} luot chay, {a.procs} tien trinh song song", flush=True)
    errf = os.path.splitext(a.out)[0] + "_loi.jsonl"
    nerr = 0
    p = Pool(a.procs, initializer=_init_worker)
    k = 0
    try:
      with open(a.out, "a", encoding="utf-8") as f:
        it = p.imap_unordered(job, jobs)
        while True:
            try:
                r = it.next(timeout=1)                  # cho tung giay de Ctrl+C tren Windows co tac dung ngay
            except multiprocessing.TimeoutError:
                continue
            except StopIteration:
                break
            k += 1
            if "_error" in r:                         # khong ghi vao file ket qua -> chay lai lenh cu se thu lai luot nay
                nerr += 1
                with open(errf, "a", encoding="utf-8") as fe:
                    fe.write(json.dumps(r, ensure_ascii=False) + "\n")
                print(f"  LOI {r['scenario']} / {r['config']} / seed {r['seed']}: {r['_error'][:150]}", flush=True)
            else:
                f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
            if k % 10 == 0: print(f"  {k}/{len(jobs)}" + (f"  ({nerr} loi)" if nerr else ""), flush=True)
      p.close(); p.join()
    except KeyboardInterrupt:
        p.terminate(); p.join()
        print(f"\nDA DUNG (Ctrl+C). {k - nerr} luot da luu trong {a.out}. Go lai dung lenh nay de chay tiep.", flush=True)
        return
    print(f"xong: {len(jobs) - nerr} luot thanh cong, {nerr} loi" +
          (f" (chi tiet: {errf}; chay lai dung lenh nay de thu lai cac luot loi)" if nerr else ""), flush=True)


if __name__ == "__main__":
    main()
