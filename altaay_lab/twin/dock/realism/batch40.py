#!/usr/bin/env python3
"""Forty disc dock starts, before and after the realism fixes, same box. Sim pass only.

  python3 -m altaay_lab.twin.dock.realism.batch40 --jobs 8
  DUCKIE_DOCK_WALK=run_d python3 -m altaay_lab.twin.dock.realism.batch40 --variants after --out run_d.json

The committed disc_batch.json was made on another machine. The before
column here is re-run so both columns share one simulator build.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))


def VARIANTS(R):
    return {
        "before": R.BEFORE,
        "after": R.AFTER,
        "steady_head": R.STEADY_HEAD,
        "hold": dict(R.AFTER, head="hold"),
        "blend": dict(R.AFTER, head="blend"),
        "smooth_only": dict(R.BEFORE, smooth=True, slew=True),
    }


RSS_CAP_MB = 3000


def _watchdog():
    """A run whose memory runs away is ended alone and scored sim_error."""
    import time
    page = os.sysconf("SC_PAGE_SIZE")
    while True:
        with open("/proc/self/statm") as h:
            rss = int(h.read().split()[1]) * page / 1e6
        if rss > RSS_CAP_MB:
            sys.stderr.write("rss cap hit %.0f MB\n" % rss)
            sys.stderr.flush()
            os._exit(3)
        time.sleep(0.5)


def _child(name, seed, limit):
    threading.Thread(target=_watchdog, daemon=True).start()
    out = _job((name, seed, limit))
    sys.stdout.write("RESULT " + json.dumps(out) + "\n")


def _run_sub(job):
    name, seed, limit = job
    cmd = [sys.executable, "-m", "altaay_lab.twin.dock.realism.batch40", "--child", name, str(seed), str(limit)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        for line in res.stdout.splitlines():
            if line.startswith("RESULT "):
                row = json.loads(line[7:])
                print(json.dumps(row), flush=True)
                return row
        err = (res.stderr or "").strip().splitlines()[-1:] or ["no output"]
    except subprocess.TimeoutExpired:
        err = ["timeout"]
    row = dict(variant=name, seed=seed, reason="sim_error", charging=False, fell=False, t_s=None,
               yaw_err_deg=None, walk=None, error=err[0][:200], label="sim pass only")
    print(json.dumps(row), flush=True)
    return row


def _job(job):
    os.environ.setdefault("MUJOCO_GL", "egl")
    from altaay_lab.twin.dock.camera import disc_dock as D
    from altaay_lab.twin.dock.realism import realism_sim as R
    name, seed, limit = job
    spec = next(s for s in D.forty_specs() if s["seed"] == seed)
    opts = VARIANTS(R)[name]
    row, log, _ = R.run_episode(spec, opts, record=False, limit_s=limit, hold_s=0.0)
    met = R.episode_metrics(log)
    out = dict(variant=name, seed=seed, reason=row["reason"], charging=bool(row["charging"]),
               fell=bool(row["fell"]), t_s=row["t_s"], yaw_err_deg=row.get("yaw_err_deg"), walk=met,
               label="sim pass only")
    print(json.dumps(out), flush=True)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--limit", type=float, default=48.0)
    p.add_argument("--out", default=os.path.join(HERE, "batch40.json"))
    p.add_argument("--variants", default="before,after")
    p.add_argument("--merge", default=None, help="an earlier batch40 json whose rows are kept")
    p.add_argument("--child", nargs=3, default=None, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.child:
        _child(args.child[0], int(args.child[1]), float(args.child[2]))
        return
    from altaay_lab.twin.dock.camera import disc_dock as D
    seeds = [s["seed"] for s in D.forty_specs()]
    names = args.variants.split(",")
    jobs = [(v, s, args.limit) for s in seeds for v in names]
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        rows = list(pool.map(_run_sub, jobs))
    if args.merge:
        with open(args.merge, encoding="utf-8") as h:
            old = json.load(h)["rows"]
        rows += [r for r in old if r["variant"] not in names]
    rows.sort(key=lambda r: (r["variant"], r["seed"]))
    summ = {}
    for v in sorted(set(r["variant"] for r in rows)):
        rs = [r for r in rows if r["variant"] == v]
        fails = {}
        for r in rs:
            if not r["charging"]:
                fails[r["reason"]] = fails.get(r["reason"], 0) + 1
        keys = ("roll_rms_deg", "pitch_rms_deg", "trunk_rate_rms_dps", "cam_rate_rms_dps", "cam_rate_p95_dps",
                "head_yaw_jumps_over_3deg")
        mean = {}
        for k in keys:
            vals = [r["walk"][k] for r in rs if r["walk"]]
            mean[k] = round(sum(vals) / len(vals), 3) if vals else None
        summ[v] = dict(n=len(rs), charging=sum(r["charging"] for r in rs), fell=sum(r["fell"] for r in rs),
                       failures=fails, walk_mean=mean)
    with open(args.out, "w", encoding="utf-8") as h:
        json.dump(dict(label="sim pass only", walk=D.walk_name(), summary=summ, rows=rows), h, indent=1, sort_keys=True)
        h.write("\n")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
