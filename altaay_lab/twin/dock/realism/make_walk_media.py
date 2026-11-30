#!/usr/bin/env python3
"""SIM video of the disc dock with run D and with run E. Sim pass only.

  ODM_PLAYGROUND=<shared lab gym checkout> python3 -m altaay_lab.twin.dock.realism.make_walk_media --seed 11 --out <dir>

Both walks use the realism "after" options and the same start. Each walk
uses its own dock gait (disc_dock.WALKS). Same frame rule as make_media:
25 fps, 1.0x sim time, every phase recorded.
"""
from __future__ import annotations

import argparse
import json
import os

import numpy as np

from altaay_lab.twin.dock.camera import disc_dock as D
from altaay_lab.twin.dock.realism import make_media as M
from altaay_lab.twin.dock.realism import realism_sim as R

TAGS = {"run_d": "RUN D walk, run_d gait", "run_e": "RUN E walk, reverse gait"}


def record(walk, spec, limit_s):
    old = os.environ.get("DUCKIE_DOCK_WALK")
    os.environ["DUCKIE_DOCK_WALK"] = walk
    try:
        row, log, video = M.run_recorded(spec, R.AFTER, limit_s)
    finally:
        if old is None:
            os.environ.pop("DUCKIE_DOCK_WALK", None)
        else:
            os.environ["DUCKIE_DOCK_WALK"] = old
    frames = []
    for wide, cam, phase, t, charging in video:
        sitting = phase in ("crouch", "docked", "sit")
        frames.append(M.compose(wide, cam, phase, t, charging, TAGS[walk],
                                forces=M.pole_forces_at(log, t) if sitting else None))
    keep = {k: row[k] for k in ("reason", "charging", "t_s", "fell", "yaw_err_deg")}
    return keep, R.episode_metrics(log), frames


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=11)
    p.add_argument("--limit", type=float, default=48.0)
    p.add_argument("--clip", type=float, default=30.0, help="longest side-by-side clip, seconds")
    p.add_argument("--out", required=True)
    args = p.parse_args()
    os.makedirs(args.out, exist_ok=True)
    spec = next(s for s in D.forty_specs() if s["seed"] == args.seed)
    res = dict(label="sim pass only", seed=args.seed)
    shots = {}
    for walk in ("run_d", "run_e"):
        row, walk_met, frames = record(walk, spec, args.limit)
        res[walk] = dict(row=row, walk=walk_met)
        shots[walk] = frames
    res["run_e"]["video_bytes"] = M.encode(shots["run_e"], os.path.join(args.out, "disc_dock_run_e_sim.mp4"))
    res["run_e"]["video_s"] = round(len(shots["run_e"]) / R.FPS, 2)
    a, b = shots["run_d"], shots["run_e"]
    n = min(max(len(a), len(b)), int(args.clip * R.FPS))
    # The shorter run holds its last frame.
    stacked = [np.vstack([a[min(i, len(a) - 1)], b[min(i, len(b) - 1)]]) for i in range(n)]
    res["compare_bytes"] = M.encode(stacked, os.path.join(args.out, "run_d_vs_run_e_sim.mp4"))
    res["compare_s"] = round(n / R.FPS, 2)
    with open(os.path.join(args.out, "walk_media_summary.json"), "w", encoding="utf-8") as h:
        json.dump(res, h, indent=1, sort_keys=True)
        h.write("\n")
    print(json.dumps(res, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
