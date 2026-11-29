#!/usr/bin/env python3
"""Real-time SIM video, before/after clip, force plot. Sim pass only.

  ODM_PLAYGROUND=<shared lab gym checkout> python3 -m altaay_lab.twin.dock.realism.make_media --out <dir>

Frame rule: the physics step is 0.002 s, the policy runs every 10 steps
(50 Hz), and one frame is kept every 2 policy ticks (25 fps, 0.04 s of sim
per frame). The encoder is told 25 fps, so playback is 1.0x sim time. The
old disc_dock_sim.mp4 kept one frame every 6 ticks (0.12 s) and played it
at 8 fps, and it skipped the crouch and the sit, so it looked jerky.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess

import numpy as np

from altaay_lab.twin.dock.camera import camera_dock as CD
from altaay_lab.twin.dock.camera import disc_dock as D
from altaay_lab.twin.dock.realism import charge_proof as CP
from altaay_lab.twin.dock.realism import realism_sim as R

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1000, 452


class SmoothCam:
    """Third-person camera that follows the duck through a 1 s low-pass.

    The old camera re-centred on the trunk every frame, so every hip sway
    moved the whole picture. That shake was the viewer, not the duck.
    """

    def __init__(self, tau=1.0):
        self.tau = tau
        self.p = None

    def __call__(self, sim, dt):
        x, y = float(sim.data.xpos[sim.trunk][0]), float(sim.data.xpos[sim.trunk][1])
        if self.p is None:
            self.p = [x, y]
        a = dt / (self.tau + dt)
        self.p[0] += a * (x - self.p[0])
        self.p[1] += a * (y - self.p[1])
        cam = sim.mujoco.MjvCamera()
        cam.type = sim.mujoco.mjtCamera.mjCAMERA_FREE
        cam.lookat[:] = [self.p[0], self.p[1], 0.12]
        cam.distance = 1.9
        cam.azimuth = 78
        cam.elevation = -18
        sim.ren3.update_scene(sim.data, cam)
        return sim.ren3.render().copy()


def _font(size, bold=False):
    from PIL import ImageFont
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/" + name, size)
    except OSError:
        return ImageFont.load_default()


def compose(wide, cam, phase, t, charging, tag, forces=None, red_note=False):
    from PIL import Image, ImageDraw
    canvas = Image.new("RGB", (W, H), (24, 26, 28))
    if wide is not None:
        canvas.paste(Image.fromarray(wide), (12, 40))
    ch, cw = cam.shape[:2]
    scale = 360 / float(ch)
    cam_w = int(cw * scale)
    canvas.paste(Image.fromarray(cam).resize((cam_w, 360)), (W - cam_w - 12, 40))
    d = ImageDraw.Draw(canvas)
    d.text((12, 8), "SIM", fill=(255, 220, 80), font=_font(22, True))
    d.text((70, 12), "%s   1.0x real time (25 fps, physics 0.002 s, policy 50 Hz)   sim pass only" % tag,
           fill=(230, 230, 230), font=_font(14))
    d.text((12, 404), "t = %5.2f s   %s" % (t, phase), fill=(220, 220, 220), font=_font(15))
    d.text((W - cam_w - 12, 404), "head camera", fill=(200, 200, 200), font=_font(13))
    if charging:
        msg, col = "Both poles over the 0.294 N gate, charge lamp green. Current: calc only. Contact ohms: BLOCKER", (120, 240, 140)
    elif forces is not None:
        msg, col = "best dome force  plus %.2f N   minus %.2f N   (gate 0.294 N)" % forces, (220, 220, 220)
    elif red_note:
        msg, col = "red on the body = internal part placeholder boxes (debug paint). Wall dot = charge lamp, off", (255, 150, 150)
    else:
        msg, col = "wall dot = charge lamp (dark = off). Black strip = cliff test. Dark box = obstacle test", (190, 190, 190)
    d.text((12, 428), msg, fill=col, font=_font(13))
    return np.asarray(canvas)


def encode(frames, path, fps=R.FPS):
    if not frames:
        raise SystemExit("no frames")
    h, w = frames[0].shape[:2]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h),
           "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "30",
           "-preset", "medium", "-movflags", "+faststart", path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for fr in frames:
        proc.stdin.write(np.ascontiguousarray(fr).tobytes())
    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        raise SystemExit("encode failed")
    size = os.path.getsize(path)
    if size > 5_000_000:
        raise SystemExit("%s is over 5 MB" % path)
    return size


def run_recorded(spec, opts, limit_s):
    """run_episode with a smooth third-person camera swapped in."""
    smooth = SmoothCam()
    base_third = R.RealSim.third

    def third(self):
        if self.ren3 is None:
            return None
        if not self.opts.get("clean"):
            return base_third(self)
        return smooth(self, CD.CTRL_DT * R.REC_EVERY)

    R.RealSim.third = third
    try:
        return R.run_episode(spec, opts, record=True, limit_s=limit_s)
    finally:
        R.RealSim.third = base_third


def pole_forces_at(log, t):
    best = None
    for r in log:
        if r["t"] <= t:
            best = r
        else:
            break
    if best is None:
        return None
    fp = max([f for f, p in zip(best["wells"], best["poles"]) if p == "P"] or [0.0])
    fm = max([f for f, p in zip(best["wells"], best["poles"]) if p == "M"] or [0.0])
    return fp, fm


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=8)
    p.add_argument("--limit", type=float, default=48.0)
    p.add_argument("--clip", type=float, default=14.0, help="seconds of the before/after clip")
    p.add_argument("--out", required=True)
    args = p.parse_args()
    os.makedirs(args.out, exist_ok=True)
    spec = next(s for s in D.forty_specs() if s["seed"] == args.seed)
    results = {}
    shots = {}
    for name, opts in (("before", R.BEFORE), ("after", R.AFTER)):
        row, log, video = run_recorded(spec, opts, args.limit)
        results[name] = dict(row={k: row[k] for k in ("reason", "charging", "t_s", "fell", "yaw_err_deg")},
                             walk=R.episode_metrics(log))
        frames = []
        for wide, cam, phase, t, charging in video:
            sitting = phase in ("crouch", "docked", "sit")
            frames.append(compose(wide, cam, phase, t, charging, name.upper(),
                                  forces=pole_forces_at(log, t) if sitting else None,
                                  red_note=(name == "before" and not sitting)))
        shots[name] = frames
        if name == "after":
            series = CP.pole_series(log)
            results["after"]["contact"] = CP.summarize(series)
            CP.plot(series, os.path.join(args.out, "dock_contact_charge.png"))
            with open(os.path.join(args.out, "dock_contact_series.json"), "w", encoding="utf-8") as h:
                json.dump(dict(label="sim pass only (force); calc only (electrical)",
                               series=[s for s in series if s["phase"] in ("crouch", "docked", "sit")]), h)
    # Full real-time video of the after run.
    results["after"]["video_bytes"] = encode(shots["after"], os.path.join(args.out, "disc_dock_realtime_sim.mp4"))
    results["after"]["video_s"] = round(len(shots["after"]) / R.FPS, 2)
    # Before over after, same seed, same start, first clip seconds.
    n = int(args.clip * R.FPS)
    a, b = shots["before"][:n], shots["after"][:n]
    m = min(len(a), len(b))
    stacked = [np.vstack([a[i], b[i]]) for i in range(m)]
    results["clip_bytes"] = encode(stacked, os.path.join(args.out, "before_after_sim.mp4"))
    results["clip_s"] = round(m / R.FPS, 2)
    results["label"] = "sim pass only"
    results["seed"] = args.seed
    with open(os.path.join(args.out, "media_summary.json"), "w", encoding="utf-8") as h:
        json.dump(results, h, indent=1, sort_keys=True)
        h.write("\n")
    print(json.dumps(results, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
