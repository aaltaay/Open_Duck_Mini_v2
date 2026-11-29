"""Disc dock sim with the realism fixes switchable. Sim pass only.

RealSim is the disc dock DiscSim with three switches:
  smooth  CommandSmoother on (vx, vy, wz)
  head    HeadGaze owns head pitch, yaw and roll all the time (no hand-off
          between the policy and a forced sweep). The neck stays the policy's.
  slew    motor target slew at the cited 12 V no-load speed, 4.72 rad/s,
          instead of the upstream 5.24 rad/s
  afilt   upstream low-pass on the policy action (cutoff in Hz, 0 = off)

Every control tick is logged (trunk attitude, camera rate, head targets,
dome forces). The recorder keeps one frame every 2 ticks, 25 fps, through
every phase including the crouch and the torque-off sit, so a video written
at 25 fps plays at 1.0x sim time.
"""
from __future__ import annotations

import math
import os

import numpy as np

from altaay_lab.software.autonomy import motion_smooth as MS
from altaay_lab.twin.dock.camera import camera_dock as CD
from altaay_lab.twin.dock.camera import disc_dock as D

HEAD = ("neck_pitch", "head_pitch", "head_yaw", "head_roll")
# head: "policy" is the old hand-off (forced yaw only while standing past 0.12 rad);
# "hold" owns head pitch, yaw and roll all the time; "blend" owns them while
# standing and cross-fades back to the policy while walking; "blend_lp" is
# blend plus a low-pass on the policy's head yaw and roll while walking.
BEFORE = dict(smooth=False, head="policy", slew=False, afilt=0.0, clean=False, lp_hz=1.5, fade_s=0.4)
AFTER = dict(smooth=True, head="blend", slew=True, afilt=0.0, clean=True, lp_hz=1.5, fade_s=0.4)
# Steadier camera while walking, at a docking cost in SIM (REALISM.md). Not the default.
STEADY_HEAD = dict(AFTER, head="blend_lp")
FPS = 25
CTRL_HZ = int(round(1.0 / CD.CTRL_DT))
REC_EVERY = CTRL_HZ // FPS
# The lab's internal part boxes in em_twin.model_folder are painted this red.
DEBUG_RED = (0.85, 0.1, 0.1)


def rpy(r):
    roll = math.atan2(r[2, 1], r[2, 2])
    pitch = math.asin(max(-1.0, min(1.0, -r[2, 0])))
    yaw = math.atan2(r[1, 0], r[0, 0])
    return roll, pitch, yaw


class RealSim(D.DiscSim):
    def __init__(self, spec, opts=None, record=False):
        super().__init__(spec, record=record)
        self.opts = dict(BEFORE)
        self.opts.update(opts or {})
        self.smoother = MS.CommandSmoother()
        self.gaze = MS.HeadGaze()
        self.afilt = MS.ActionFilter(CTRL_HZ, self.opts["afilt"]) if self.opts["afilt"] else None
        if self.opts["slew"]:
            self.m.max_motor_velocity = MS.NO_LOAD_RAD_S
        mj = self.mujoco
        self.head_ids = {n: mj.mj_name2id(self.model, mj.mjtObj.mjOBJ_ACTUATOR, n) for n in HEAD}
        self.red_ids = [g for g in range(self.model.ngeom)
                        if np.allclose(self.model.geom_rgba[g, :3], DEBUG_RED, atol=1e-3) and self.model.geom_rgba[g, 3] > 0]
        if self.opts["clean"]:
            # Visual only. These boxes carry no mass in the render path and
            # their contact bits are not changed.
            for g in self.red_ids:
                self.model.geom_rgba[g] = (0.93, 0.93, 0.90, 1.0)
        self.log = []
        self.video = []
        self.phase = "start"
        self.k_rec = 0
        self.last_cam = None
        self.last_raw_cam = None
        self.charging = False
        self._ctrl_before = None
        self._own = 1.0
        self._lp = {}

    # ----- logging and recording -----
    def _tick_log(self, cmd):
        r = self.data.xmat[self.trunk].reshape(3, 3)
        roll, pitch, yaw = rpy(r)
        cam = self.data.cam_xmat[self.cam].reshape(3, 3).copy()
        rate = 0.0
        if self.last_cam is not None:
            rr = self.last_cam.T @ cam
            rate = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(rr) - 1.0) / 2.0)))) / CD.CTRL_DT
        self.last_cam = cam
        w = np.array(self.m.get_gyro(self.data), float)
        forces = CD.well_forces(self, 0, 0, 0)
        p = self.data.xpos[self.trunk]
        poles = []
        for wx, wy in CD.well_world(float(p[0]), float(p[1]), yaw):
            on = (CD.FIELD_X0 + CD.WELL_R < wx < CD.FIELD_X1 - CD.WELL_R) and abs(wy) + CD.WELL_R < 0.280
            poles.append(CD.band(wy) if on else "off")
        self.log.append(dict(
            t=round(self.t, 3), phase=self.phase,
            cmd=[round(float(c), 4) for c in cmd],
            roll=roll, pitch=pitch, yaw=yaw, x=float(p[0]), y=float(p[1]), z=float(p[2]),
            gyro=[float(v) for v in w], cam_rate_dps=rate,
            head=[float(self.data.ctrl[self.head_ids[n]]) for n in HEAD],
            wells=[float(f) for f in forces],
            poles=poles,
            sitting=bool(self.sitting),
        ))

    def _record(self, shown=None):
        if self.ren3 is None:
            return
        self.k_rec += 1
        if self.k_rec % REC_EVERY:
            return
        if shown is None:
            self.ren.update_scene(self.data, camera="onboard")
            shown = self.ren.render().copy()
        self.video.append((self.third(), shown, self.phase, round(self.t, 2), self.charging))

    # ----- control -----
    def step_policy(self, cmd, capture=False, blur=False):
        o = self.opts
        if o["smooth"]:
            cmd = self.smoother(cmd, CD.CTRL_DT)
        m = self.m
        md, dd = self.model, self.data
        for _ in range(m.decimation):
            self.mujoco.mj_step(md, dd)
        self.t += CD.CTRL_DT
        self._ctrl_before = dd.ctrl.copy()
        hp = float(cmd[3]) if len(cmd) > 3 else 0.0
        hy = float(cmd[4]) if len(cmd) > 4 else 0.0
        hy = max(D.HEAD_YAW_LO, min(D.HEAD_YAW_HI, hy))
        m.commands = [float(cmd[0]), float(cmd[1]), float(cmd[2]), 0.0, hp, hy, 0.0]
        m.imitation_i = (m.imitation_i + m.phase_frequency_factor) % m.PRM.nb_steps_in_period
        ph = m.imitation_i / m.PRM.nb_steps_in_period * 2 * math.pi
        m.imitation_phase = np.array([math.cos(ph), math.sin(ph)])
        obs = m.get_obs(dd, m.commands)
        act = m.policy.infer(obs)
        m.last_last_last_action = m.last_last_action.copy()
        m.last_last_action = m.last_action.copy()
        m.last_action = act.copy()
        if self.afilt is not None:
            act = self.afilt(act)
        m.motor_targets = m.default_actuator + act * m.action_scale
        lim = m.max_motor_velocity * (m.sim_dt * m.decimation)
        m.motor_targets = np.clip(m.motor_targets, m.prev_motor_targets - lim, m.prev_motor_targets + lim)
        m.prev_motor_targets = m.motor_targets.copy()
        dd.ctrl[:] = m.motor_targets
        mode = o["head"] if o["head"] not in (True, False) else ("hold" if o["head"] else "policy")
        if mode != "policy":
            # One owner for the head. IMU attitude is the imu site frame.
            rimu = dd.site_xmat[m.imu_site_id].reshape(3, 3)
            roll, pitch, yaw = rpy(rimu)
            start = {n: float(self._ctrl_before[self.head_ids[n]]) for n in MS.HeadGaze.JOINTS}
            q = self.gaze(hp, hy, roll, pitch, yaw, CD.CTRL_DT, start=start)
            if mode == "hold":
                w = 1.0
            else:
                standing = abs(float(cmd[0])) < 0.03 and abs(float(cmd[2])) < 0.08
                step = CD.CTRL_DT / max(1e-3, o["fade_s"])
                self._own += step if standing else -step
                self._own = min(1.0, max(0.0, self._own))
                w = self._own
            for n, v in q.items():
                i = self.head_ids[n]
                pol = float(dd.ctrl[i])
                if mode == "blend_lp" and n in ("head_yaw", "head_roll"):
                    a = CD.CTRL_DT / (1.0 / (2.0 * math.pi * o["lp_hz"]) + CD.CTRL_DT)
                    prev = self._lp.get(n, pol)
                    pol = prev + a * (pol - prev)
                    self._lp[n] = pol
                if n == "head_pitch":
                    # Same rule as before: the look-down command when there
                    # is one, else the policy's own pitch. Owning the pitch
                    # at the sit moved the seat off the stripes (sim pass only).
                    lo, hi = self.model.actuator_ctrlrange[i]
                    if abs(hp) > 1e-4:
                        dd.ctrl[i] = min(hi, max(lo, hp))
                else:
                    # HeadGaze already slews its own target at 2.0 rad/s, and
                    # the policy target was slewed above. The weight fade can
                    # still jump by the gap between those two. Limit the
                    # command that is sent, from the previous command, to the
                    # same servo step. The walking head is allowed to use that
                    # full cited step. It is not cut down to the gaze rate.
                    prev = float(self._ctrl_before[i])
                    sent = MS.blend_and_slew(prev, pol, v, w, lim)
                    dd.ctrl[i] = sent
                    if abs(sent - (w * float(v) + (1.0 - w) * pol)) > 1e-9:
                        m.prev_motor_targets[i] = sent
                        m.motor_targets[i] = sent
        else:
            aid = self.head_ids["head_pitch"]
            lo, hi = self.model.actuator_ctrlrange[aid]
            dd.ctrl[aid] = min(hi, max(lo, hp if abs(hp) > 1e-4 else float(dd.ctrl[aid])))
            standing = abs(float(cmd[0])) < 0.03 and abs(float(cmd[2])) < 0.08
            if standing and abs(hy) > 0.12:
                yid = self.head_ids["head_yaw"]
                ylo, yhi = self.model.actuator_ctrlrange[yid]
                dd.ctrl[yid] = min(yhi, max(ylo, hy))
        self._integrate_gyro()
        x, y, yaw, z, up = self.true_pose()
        self._check_fall(z, up)
        self._tick_log(cmd)
        self._record(self.last_raw_cam)
        return x, y, yaw

    def perceive(self):
        est, shown, raw = super().perceive()
        self.last_raw_cam = shown
        return est, shown, raw

    def go_pose(self, target, seconds, sitting=True):
        self.sitting = sitting
        self.gaze.reset()
        self.smoother.reset()
        c0 = self.data.ctrl.copy()
        n = max(1, int(round(seconds / self.model.opt.timestep)))
        for i in range(n):
            s = 0.5 - 0.5 * math.cos(math.pi * (i + 1) / n)
            self.data.ctrl[:] = c0 * (1 - s) + target * s
            self.mujoco.mj_step(self.model, self.data)
            if (i + 1) % 10 == 0:
                self.t += CD.CTRL_DT
                self._integrate_gyro()
                _, _, _, z, up = self.true_pose()
                self._check_fall(z, up)
                self._tick_log((0, 0, 0, 0, 0))
                self._record()

    def torque_off(self, seconds):
        self.model.actuator_gainprm[:, 0] = 0.0
        self.model.actuator_biasprm[:, 1] = 0.0
        n = max(1, int(round(seconds / self.model.opt.timestep)))
        for i in range(n):
            self.mujoco.mj_step(self.model, self.data)
            if (i + 1) % 10 == 0:
                self.t += CD.CTRL_DT
                _, _, _, z, up = self.true_pose()
                self._check_fall(z, up)
                self._tick_log((0, 0, 0, 0, 0))
                self._record()


def walk_metrics(log, t0, t1=None, phase=None):
    rows = [r for r in log if r["t"] >= t0 and (t1 is None or r["t"] <= t1) and (phase is None or r["phase"] == phase)]
    if len(rows) < 10:
        return None
    roll = np.array([r["roll"] for r in rows])
    pitch = np.array([r["pitch"] for r in rows])
    yaw = np.unwrap(np.array([r["yaw"] for r in rows]))
    cam = np.array([r["cam_rate_dps"] for r in rows[1:]])
    gyro = np.array([r["gyro"] for r in rows])
    x = np.array([r["x"] for r in rows])
    y = np.array([r["y"] for r in rows])
    head = np.array([r["head"] for r in rows])
    y0 = yaw[0]
    dx, dy = x[-1] - x[0], y[-1] - y[0]
    fwd = dx * math.cos(y0) + dy * math.sin(y0)
    lat = -dx * math.sin(y0) + dy * math.cos(y0)
    # Body yaw wobble: yaw minus a 1 s moving mean, so a commanded turn is not counted.
    k = max(1, int(1.0 / CD.CTRL_DT))
    ker = np.ones(k) / k
    yaw_s = np.convolve(np.pad(yaw, (k // 2, k - 1 - k // 2), mode="edge"), ker, mode="valid")
    wob = yaw - yaw_s
    return dict(
        seconds=round(rows[-1]["t"] - rows[0]["t"], 2),
        roll_rms_deg=round(float(np.degrees(np.std(roll))), 3),
        roll_pp_deg=round(float(np.degrees(np.ptp(roll))), 3),
        pitch_rms_deg=round(float(np.degrees(np.std(pitch))), 3),
        yaw_wobble_rms_deg=round(float(np.degrees(np.std(wob))), 3),
        trunk_rate_rms_dps=round(float(np.degrees(np.sqrt(np.mean(np.sum(gyro ** 2, axis=1))))), 2),
        cam_rate_rms_dps=round(float(np.sqrt(np.mean(cam ** 2))), 2),
        cam_rate_p95_dps=round(float(np.percentile(cam, 95)), 2),
        head_yaw_target_std_deg=round(float(np.degrees(np.std(head[:, 2]))), 3),
        head_yaw_target_jump_max_deg=round(float(np.degrees(np.max(np.abs(np.diff(head[:, 2]))))), 3),
        fwd_m=round(float(fwd), 4),
        lat_m=round(float(lat), 4),
        lat_per_m=round(float(lat / fwd), 4) if abs(fwd) > 0.05 else None,
        yaw_change_deg=round(float(np.degrees(yaw[-1] - yaw[0])), 2),
    )


def straight_walk(opts, seconds=8.0, vx=0.12, look=-0.35, seed=1):
    """Stand 1 s, then a straight walk with the dock's look-down. Sim pass only."""
    spec = D._spec_of(D.CASES[0])
    spec.update(x=-1.6, y=0.0, yaw=0.0, seed=seed, hazard=False, cover=False)
    sim = RealSim(spec, opts)
    try:
        CD._place(sim, spec["x"], spec["y"], 0.0)
        while sim.t < seconds and not sim.fallen:
            walking = sim.t >= 1.0
            sim.phase = "walk" if walking else "stand"
            sim.step_policy((vx if walking else 0.0, 0.0, 0.0, look, 0.0))
        met = walk_metrics(sim.log, 2.0)
        met["fell"] = bool(sim.fallen)
        return met, sim.log
    finally:
        sim.close()


def sweep_stand(opts, seconds=7.0, seed=1):
    """The dock's standing head sweep alone. Sim pass only."""
    from altaay_lab.software.autonomy.disc_loop import DiscLoop
    spec = D._spec_of(D.CASES[0])
    spec.update(x=-1.6, y=0.0, yaw=0.0, seed=seed, hazard=False, cover=False)
    sim = RealSim(spec, opts)
    loop = DiscLoop()
    try:
        CD._place(sim, spec["x"], spec["y"], 0.0)
        while sim.t < seconds and not sim.fallen:
            cmd = loop.command(None, sim.imu_yaw, CD.CTRL_DT)
            sim.phase = loop.phase + ":" + loop.scan
            sim.step_policy(cmd)
        met = walk_metrics(sim.log, 0.5, 3.2)
        met["fell"] = bool(sim.fallen)
        return met, sim.log
    finally:
        sim.close()


def run_episode(spec, opts, record=False, limit_s=70.0, hold_s=None):
    """disc_dock.run_case with RealSim in place of DiscSim. Sim pass only.

    run_case looks up DiscSim, DiscLoop, _sit_once and _back_out by module
    name, so they are swapped for the length of this call and put back.
    Returns (row, sim log, video frames).
    """
    held = {}
    base_loop = D.DiscLoop
    base_sim = D.DiscSim
    base_sit = D._sit_once
    base_back = D._back_out

    class Loop(base_loop):
        def command(self, est, imu_yaw, dt):
            out = base_loop.command(self, est, imu_yaw, dt)
            if "sim" in held:
                held["sim"].phase = self.phase
            return out

    def make(spec_, record=False):
        sim = RealSim(spec_, opts, record=record)
        held["sim"] = sim
        return sim

    def sit(sim):
        sim.phase = "crouch"
        out = base_sit(sim)
        if out[0]:
            sim.charging = True
            sim.set_led(True)
            hold = (3.0 if record else 0.0) if hold_s is None else hold_s
            if hold > 0:
                # Hold the sit so the lamp and the forces are on the clip.
                # Batch scoring passes hold 0 so it matches disc_dock.run_case.
                sim.phase = "docked"
                sim.torque_off(hold)
        return out

    def back(sim):
        sim.phase = "stand+walk out"
        return base_back(sim)

    D.DiscLoop, D.DiscSim, D._sit_once, D._back_out = Loop, make, sit, back
    try:
        row, _frames = D.run_case(spec, privileged=False, record=record, limit_s=limit_s)
    finally:
        D.DiscLoop, D.DiscSim, D._sit_once, D._back_out = base_loop, base_sim, base_sit, base_back
    sim = held.get("sim")
    return row, (sim.log if sim else []), (sim.video if sim else [])


def episode_metrics(log):
    """Walk shake over the walking ticks only (|vx| or |wz| commanded, not sitting)."""
    walk = [r for r in log if not r["sitting"] and r["phase"] not in ("crouch", "docked", "sit")
            and (abs(r["cmd"][0]) > 0.03 or abs(r["cmd"][2]) > 0.08)]
    if len(walk) < 20:
        return None
    roll = np.array([r["roll"] for r in walk])
    pitch = np.array([r["pitch"] for r in walk])
    cam = np.array([r["cam_rate_dps"] for r in walk])
    gyro = np.array([r["gyro"] for r in walk])
    allr = [r for r in log if not r["sitting"]]
    head = np.array([r["head"][2] for r in allr])
    cmd = np.array([r["cmd"][:3] for r in allr])
    return dict(
        walk_s=round(len(walk) * CD.CTRL_DT, 2),
        roll_rms_deg=round(float(np.degrees(np.std(roll))), 3),
        roll_p95_abs_deg=round(float(np.degrees(np.percentile(np.abs(roll - np.mean(roll)), 95))), 3),
        pitch_rms_deg=round(float(np.degrees(np.std(pitch))), 3),
        trunk_rate_rms_dps=round(float(np.degrees(np.sqrt(np.mean(np.sum(gyro ** 2, axis=1))))), 2),
        cam_rate_rms_dps=round(float(np.sqrt(np.mean(cam ** 2))), 2),
        cam_rate_p95_dps=round(float(np.percentile(cam, 95)), 2),
        head_yaw_jump_max_deg=round(float(np.degrees(np.max(np.abs(np.diff(head))))), 3),
        head_yaw_jumps_over_3deg=int(np.sum(np.abs(np.diff(head)) > math.radians(3.0))),
        cmd_wz_step_max=round(float(np.max(np.abs(np.diff(cmd[:, 2])))), 3),
        cmd_vx_step_max=round(float(np.max(np.abs(np.diff(cmd[:, 0])))), 3),
    )
