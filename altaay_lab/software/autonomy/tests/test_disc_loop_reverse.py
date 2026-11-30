"""The reverse dock gait on a kinematic stand-in. No simulator. Calc only."""
import math

from altaay_lab.software.autonomy import disc_loop as L

DT = 0.02


def _est(fwd, left):
    return {"seen": True, "clipped": False, "cliff": False, "obstacle": False, "obstacle_right": 0.0,
            "ring": True, "occluded": False, "sun_fwd": fwd, "sun_left": left}


def _drive(loop, first_est, steps=3000):
    """Disc seen once, then lost (it is under the chin). Yaw follows the command."""
    yaw = 0.0
    seen = []
    for k in range(steps):
        est = first_est if k < 3 else None
        cmd = loop.command(est, yaw, DT)
        yaw += cmd[2] * DT
        seen.append((loop.phase, cmd))
        if loop.phase in ("sit", "fail"):
            break
    return yaw, seen


def test_default_gait_is_unchanged():
    assert L.DiscLoop().gait == "run_d"
    assert not L.DiscLoop().rev


def test_unknown_setting_is_refused():
    try:
        L.DiscLoop(gait="reverse", turn_speed=9.0)
    except ValueError:
        return
    raise AssertionError("expected a refusal")


def test_reverse_turns_half_then_backs_in_then_sits():
    loop = L.DiscLoop(gait="reverse")
    yaw, seen = _drive(loop, _est(0.45, 0.0))
    phases = [p for p, _ in seen]
    assert loop.phase == "sit"
    for want in ("turn", "backin", "settle"):
        assert want in phases
    assert abs(L.wrap(yaw - math.pi)) < 0.06
    g = L.GAITS["reverse"]
    dist = g["seat_goal"] + 0.45 - L.SEAT_BACK_M - g["turn_drift"]
    assert abs(loop.back_s - dist / g["back_speed"]) < 1e-9
    back = [c for p, c in seen if p == "backin"]
    assert abs(len(back) * DT - loop.back_s) <= DT + 1e-9
    # The first back-in tick is the turn finishing.
    assert all(c[0] == g["back_vx"] for c in back[1:])
    # No head sweep while the body turns, and nothing past the cited 4.72 rad/s.
    for p, c in seen:
        if p in ("turn", "backin"):
            assert c[4] == 0.0 or abs(c[4]) < 0.2
        assert abs(c[2]) <= L.WZ_MAX
    settle = [c for p, c in seen if p == "settle"]
    assert abs(len(settle) * DT - g["settle_s"]) <= 2 * DT


def test_far_fix_searches_again_and_asks_for_a_tracker_reset():
    loop = L.DiscLoop(gait="reverse")
    loop.phase = "turn"
    loop.turn0 = 0.0
    loop.t_phase = 0.0
    loop.last_fwd = 0.90
    loop.last_left = 0.0
    loop.command(None, 0.0, DT)
    assert loop.phase == "search" and loop.reset_track
