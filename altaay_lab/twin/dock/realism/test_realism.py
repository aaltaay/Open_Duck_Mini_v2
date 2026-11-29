"""Fast checks with no simulator. Run: python3 -m pytest altaay_lab/twin/dock/realism/test_realism.py"""
import math

import numpy as np

from altaay_lab.software.autonomy import motion_smooth as MS
from altaay_lab.twin.dock.realism import charge_proof as CP


def test_no_load_speed_is_the_cited_number():
    assert abs(MS.NO_LOAD_RAD_S - math.radians(60.0) / 0.222) < 1e-9
    assert MS.NO_LOAD_RAD_S < 5.24  # the upstream slew it replaces


def test_smoother_slews():
    s = MS.CommandSmoother(acc_xy=0.4, acc_wz=1.6)
    out = s((0.18, 0.0, 0.8, -0.35, 0.0), 0.02)
    assert abs(out[0] - 0.008) < 1e-9 and abs(out[2] - 0.032) < 1e-9
    assert out[3] == -0.35  # head commands pass through
    for _ in range(100):
        out = s((0.18, 0.0, 0.8, 0.0, 0.0), 0.02)
    assert abs(out[0] - 0.18) < 1e-9 and abs(out[2] - 0.8) < 1e-9


def test_head_stays_in_soft_stops_and_rate():
    g = MS.HeadGaze(max_rate=2.0)
    lo, hi = g.stops["head_yaw"]
    q = g(0.0, 0.0, 0.0, 0.0, 0.0, 0.02, start={"head_pitch": 0.0, "head_yaw": 0.0, "head_roll": 0.0})
    prev = q["head_yaw"]
    for _ in range(200):
        q = g(-5.0, 9.0, 0.0, 0.0, 0.0, 0.02)
        assert q["head_yaw"] - prev <= 2.0 * 0.02 + 1e-9
        prev = q["head_yaw"]
        assert lo - 1e-9 <= q["head_yaw"] <= hi + 1e-9
    assert abs(q["head_yaw"] - hi) < 1e-9
    assert abs(q["head_pitch"] - g.stops["head_pitch"][0]) < 1e-9


def test_blend_cannot_outrun_the_cited_servo_step():
    step = MS.NO_LOAD_RAD_S * 0.02  # cited no-load speed, one 50 Hz tick
    # Weight jumps from 0 to 1 with the targets a radian apart. The raw mix
    # would step 1 rad. The sent command stops at the servo step.
    sent = MS.blend_and_slew(0.0, 0.0, 1.0, 1.0, step)
    assert abs(sent - step) < 1e-12
    # A 0.05 fade across that same gap is 0.05 rad, under the servo step.
    fade = MS.blend_and_slew(0.0, 0.0, 1.0, 0.05, step)
    assert abs(fade - 0.05) < 1e-12
    # Policy motion already at the cap is kept. That is the walking head.
    walking = MS.blend_and_slew(0.0, step, 0.0, 0.0, step)
    assert abs(walking - step) < 1e-12
    assert abs(math.degrees(step) - 5.405) < 0.001


def test_head_rate_over_cited_speed_refused():
    try:
        MS.HeadGaze(max_rate=5.0)
    except ValueError:
        return
    raise AssertionError("expected a refusal")


def test_action_filter_matches_upstream_alpha():
    f = MS.ActionFilter(50.0, 37.5)
    assert abs(f.alpha - (1 / 37.5) / (1 / 50.0 + 1 / 37.5)) < 1e-12
    a = f(np.ones(3))
    assert np.allclose(a, 1.0)


def test_charge_path_matches_netlist_budget():
    p = CP.path_numbers()
    assert p["v_nest"] == 15.0 and p["i_charge"] == 1.006 and p["v_floor"] == 13.6
    # NEST_TWO_NET.md stacked bound with the 0.200 V bench ceiling: 13.583 V.
    res = CP.charger_input(0.200 / 1.006, p)
    assert abs(res["v_pvcc"] - 13.583) < 0.002
    assert not res["charging"]
    rmax = CP.r_contact_max(p)
    assert 0.17 < rmax < 0.19
    assert CP.charger_input(rmax - 1e-6, p)["charging"]


def test_gate_is_30_grams():
    assert abs(CP.F_GATE_N - 0.2942) < 1e-3
