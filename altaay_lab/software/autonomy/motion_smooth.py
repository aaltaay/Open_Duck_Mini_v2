"""Command slew, action low-pass, and a head gaze hold. No simulator here.

These run between the dock loop and the servos. They were added after the
SIM review of the disc dock video (walk looked drunk, head wiggled, camera
shook). The numbers in this file are set points unless a line says cited.

Cited limits used here:
  * Head soft stops, software/servo_limits.json (soft_lo_deg, soft_hi_deg).
  * ST-3215-C018 no-load speed 0.222 s per 60 deg at 12 V, Feetech product
    page as read in problems/sts12.py. That is 4.72 rad/s (calc only).
  * The low-pass formula is the LowPassActionFilter in the shared lab gym
    at b9be205 (common utils).
"""
from __future__ import annotations

import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LIMITS = os.path.join(HERE, "..", "servo_limits.json")

# 60 deg in 0.222 s, cited no-load speed of the 12 V servo. Calc only.
NO_LOAD_RAD_S = math.radians(60.0) / 0.222


def soft_stops(names=("head_pitch", "head_yaw", "head_roll")):
    """Soft stops in radians from servo_limits.json. Cited (that file)."""
    with open(LIMITS, encoding="utf-8") as handle:
        doc = json.load(handle)
    out = {}
    for n in names:
        j = doc["joints"][n]
        out[n] = (math.radians(j["soft_lo_deg"]), math.radians(j["soft_hi_deg"]))
    return out


def _clip(v, lo, hi):
    return float(max(lo, min(hi, v)))


def blend_and_slew(prev, policy, gaze, weight, max_step):
    """Mix the gaze target with the policy target, then step from the last command.

    A fade of the weight is not a rate limit. A small weight change times a
    large gap between the two targets is still a jump, and neither target's
    own slew sees that jump. max_step is the largest step the caller allows
    on the command that is actually sent (the cited no-load step in the sim).
    """
    w = float(weight)
    mixed = w * float(gaze) + (1.0 - w) * float(policy)
    step = abs(float(max_step))
    return float(prev) + _clip(mixed - float(prev), -step, step)


class CommandSmoother:
    """Slew limit on (vx, vy, wz). Set points.

    The dock loop can step wz from 0 to 0.55 rad/s in one 20 ms tick and
    back. A walk policy given a step like that lurches. The limits below
    still reach the loop's largest command (0.18 m/s, 0.80 rad/s) in under
    1 s.
    """

    def __init__(self, acc_xy=0.40, acc_wz=1.6):
        self.acc_xy = float(acc_xy)
        self.acc_wz = float(acc_wz)
        self.v = [0.0, 0.0, 0.0]

    def reset(self):
        self.v = [0.0, 0.0, 0.0]

    def __call__(self, cmd, dt):
        lims = (self.acc_xy * dt, self.acc_xy * dt, self.acc_wz * dt)
        for i in range(3):
            d = float(cmd[i]) - self.v[i]
            self.v[i] += _clip(d, -lims[i], lims[i])
        out = list(cmd)
        out[0], out[1], out[2] = self.v
        return tuple(out)


class ActionFilter:
    """First order low-pass on the policy action. Upstream formula."""

    def __init__(self, control_hz=50.0, cutoff_hz=37.5):
        self.alpha = (1.0 / cutoff_hz) / (1.0 / control_hz + 1.0 / cutoff_hz)
        self.y = None

    def __call__(self, a):
        if self.y is None:
            self.y = a.copy()
        else:
            self.y = self.alpha * self.y + (1.0 - self.alpha) * a
        return self.y.copy()


class HeadGaze:
    """One owner for head pitch, head yaw and head roll. The neck stays the policy's.

    look_pitch and look_yaw are the dock loop's head commands, radians. Head
    roll holds level on the trunk. Every target is clipped to the soft stops
    and slewed at max_rate, which is under the cited no-load speed.

    The IMU terms (gain_roll, gain_pitch, gain_yaw) take the trunk sway out
    of the view. They default to 0 because in the SIM straight walk they did
    not beat a plain hold (REALISM.md). The neck is never held: holding it
    made the run D walk fall (sim pass only).
    """

    JOINTS = ("head_pitch", "head_yaw", "head_roll")

    def __init__(self, stops=None, max_rate=2.0, gain_roll=0.0, gain_pitch=0.0, gain_yaw=0.0, yaw_tau=0.6):
        self.stops = stops or soft_stops(self.JOINTS)
        if max_rate > NO_LOAD_RAD_S:
            raise ValueError("head slew over the cited no-load speed")
        self.max_rate = float(max_rate)
        self.g = (float(gain_roll), float(gain_pitch), float(gain_yaw))
        self.yaw_tau = float(yaw_tau)
        self.yaw_lp = None
        self.q = None

    def reset(self):
        self.yaw_lp = None
        self.q = None

    def __call__(self, look_pitch, look_yaw, roll, pitch, yaw, dt, start=None):
        """start: the head targets in use now, so the first call slews from there."""
        if self.q is None and start is not None:
            self.q = {k: _clip(float(start[k]), *self.stops[k]) for k in self.JOINTS}
        if self.yaw_lp is None:
            self.yaw_lp = yaw
        d = math.atan2(math.sin(yaw - self.yaw_lp), math.cos(yaw - self.yaw_lp))
        self.yaw_lp += dt / (self.yaw_tau + dt) * d
        wobble = math.atan2(math.sin(yaw - self.yaw_lp), math.cos(yaw - self.yaw_lp))
        want = {
            "head_pitch": look_pitch - self.g[1] * pitch,
            "head_yaw": look_yaw - self.g[2] * wobble,
            "head_roll": -self.g[0] * roll,
        }
        if self.q is None:
            self.q = {k: _clip(v, *self.stops[k]) for k, v in want.items()}
        step = self.max_rate * dt
        for k, v in want.items():
            lo, hi = self.stops[k]
            v = _clip(v, lo, hi)
            self.q[k] += _clip(v - self.q[k], -step, step)
            self.q[k] = _clip(self.q[k], lo, hi)
        return dict(self.q)
