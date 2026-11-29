"""Dome force over time, then the nest charge path at that contact. 

Forces are sim pass only (MuJoCo contact normal force on each gold dome,
from a recorded dock episode). Everything electrical is calc only, using
the ratings in circuitry/nest_two_net.yaml and the stacked drop table in
circuitry/NEST_TWO_NET.md. The contact resistance of a gold dome on the
copper foil has no datasheet. It is BLOCKER. So this file does not claim a
current at a measured resistance. It shows:

  1. when each pole closes (force at or over the 0.294 N gate),
  2. the charger input voltage and current for a swept contact resistance,
  3. the largest total contact resistance that still keeps the BQ24133
     input at or over the 13.6 V window floor while it draws 1.006 A.
"""
from __future__ import annotations

import json
import os

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
NET = os.path.join(LAB, "circuitry", "nest_two_net.yaml")

# Gate. Samtec plating note, 30 g normal force floor (twin/dock/camera/camera_dock.py F_MIN_N).
F_GATE_N = 0.030 * 9.80665


def _part(doc, pid):
    for c in doc["components"]:
        if c["id"] == pid:
            return c
    raise KeyError(pid)


def path_numbers():
    """Series path from nest_two_net.yaml. Labels in the returned dict."""
    with open(NET, encoding="utf-8") as h:
        doc = yaml.safe_load(h)
    sp = doc["setpoints"]
    ptc = _part(doc, "PTC")["ratings"]["r_max_ohm"]
    ss = _part(doc, "SS")["ratings"]["v_f_max_at_3a"]
    ovp = _part(doc, "OVP")["ratings"]["r_on_mohm_max"] / 1000.0
    return dict(
        v_nest=float(sp["v_nest"]),  # calc only set point
        i_charge=float(sp["i_charge_a"]),  # calc only, ISET divider
        v_floor=float(sp["v_window_min"]),  # calc only, 12.6 + 1.0 EVM note
        v_pack=float(sp["v_pack"]),  # cited
        r_ptc=float(ptc),  # cited RXEF185 RMAX
        r_rim=0.013,  # cited, Pololu 2815, 13 mOhm max at 4.5 V gate (NEST_TWO_NET.md)
        r_wire=0.038,  # calc only from cited 52.96 mOhm/m (NEST_V2.md)
        r_efuse=float(ovp),  # cited TPS259470 RON max
        v_diodes=2.0 * float(ss),  # cited SS33 VF max at 3 A, two in the loop, used as a bound at 1 A
    )


def charger_input(r_contact_total, p=None):
    """Charger PVCC and the charge current at a total (both poles) contact resistance. Calc only."""
    p = p or path_numbers()
    i = p["i_charge"]
    r_fixed = p["r_ptc"] + p["r_rim"] + p["r_wire"] + p["r_efuse"]
    v = p["v_nest"] - p["v_diodes"] - i * (r_fixed + r_contact_total)
    on = v >= p["v_floor"]
    return dict(v_pvcc=v, i_a=i if on else 0.0, charging=bool(on))


def r_contact_max(p=None):
    p = p or path_numbers()
    r_fixed = p["r_ptc"] + p["r_rim"] + p["r_wire"] + p["r_efuse"]
    return (p["v_nest"] - p["v_diodes"] - p["v_floor"]) / p["i_charge"] - r_fixed


def pole_series(log):
    """Per tick: max dome force on the plus pole and on the minus pole. Sim pass only."""
    out = []
    for r in log:
        fp = [f for f, pol in zip(r["wells"], r["poles"]) if pol == "P"]
        fm = [f for f, pol in zip(r["wells"], r["poles"]) if pol == "M"]
        out.append(dict(t=r["t"], phase=r["phase"], plus_n=sum(fp), minus_n=sum(fm),
                        plus_max_dome_n=max(fp) if fp else 0.0, minus_max_dome_n=max(fm) if fm else 0.0))
    return out


def summarize(series):
    closed = [s for s in series if s["plus_max_dome_n"] >= F_GATE_N and s["minus_max_dome_n"] >= F_GATE_N]
    if not closed:
        return dict(both_poles_closed_s=0.0, label="sim pass only")
    t0 = closed[0]["t"]
    tail = [s for s in series if s["t"] >= t0]
    held = [s for s in tail if s["plus_max_dome_n"] >= F_GATE_N and s["minus_max_dome_n"] >= F_GATE_N]
    dt = series[1]["t"] - series[0]["t"] if len(series) > 1 else 0.02
    return dict(
        first_closed_t_s=round(t0, 2),
        both_poles_closed_s=round(len(held) * dt, 2),
        closed_share_after_first=round(len(held) / max(1, len(tail)), 3),
        plus_min_n_closed=round(min(s["plus_max_dome_n"] for s in held), 3),
        minus_min_n_closed=round(min(s["minus_max_dome_n"] for s in held), 3),
        plus_median_n_closed=round(sorted(s["plus_max_dome_n"] for s in held)[len(held) // 2], 3),
        minus_median_n_closed=round(sorted(s["minus_max_dome_n"] for s in held)[len(held) // 2], 3),
        gate_n=round(F_GATE_N, 3),
        label="sim pass only",
    )


def plot(series, path, title="SIM dome force per pole, sim pass only"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    p = path_numbers()
    rmax = r_contact_max(p)
    cases = [
        ("0.029 ohm, lab assumption (BLOCKER)", 0.029),
        ("%.3f ohm, the most the path allows (calc only)" % rmax, rmax),
        ("0.199 ohm, BENCH_CONTACT 0.10 V ceiling x2 (calc only)", 0.199),
    ]
    t = [s["t"] for s in series]
    fig, ax = plt.subplots(3, 1, figsize=(9.0, 7.6), sharex=True)
    ax[0].plot(t, [s["plus_max_dome_n"] for s in series], label="plus pole, best dome")
    ax[0].plot(t, [s["minus_max_dome_n"] for s in series], label="minus pole, best dome")
    ax[0].axhline(F_GATE_N, color="k", ls="--", lw=1, label="gate 0.294 N")
    ax[0].set_ylabel("normal force N")
    ax[0].set_title(title)
    ax[0].legend(fontsize=8, loc="upper left")
    closed = [1.0 if (s["plus_max_dome_n"] >= F_GATE_N and s["minus_max_dome_n"] >= F_GATE_N) else 0.0 for s in series]
    for label, r in cases:
        res = charger_input(r, p)
        ax[1].plot(t, [res["v_pvcc"] if c else 0.0 for c in closed], label=label)
        ax[2].plot(t, [res["i_a"] if c else 0.0 for c in closed], label=label)
    ax[1].axhline(p["v_floor"], color="k", ls="--", lw=1, label="13.6 V window floor")
    ax[1].set_ylim(12.0, 15.2)
    ax[1].set_ylabel("BQ24133 PVCC V\ncalc only")
    ax[1].legend(fontsize=7, loc="lower left")
    ax[2].set_ylabel("charge current A\ncalc only")
    ax[2].set_xlabel("sim time s (SIM)")
    ax[2].set_ylim(-0.05, 1.2)
    ax[2].legend(fontsize=7, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def table(p=None):
    p = p or path_numbers()
    rows = []
    for r in (0.0, 0.029, 0.05, 0.10, 0.15, round(r_contact_max(p), 3), 0.199, 0.25, 0.40):
        res = charger_input(r, p)
        rows.append(dict(r_contact_total_ohm=r, v_pvcc=round(res["v_pvcc"], 3), i_a=round(res["i_a"], 3),
                         contact_heat_w=round(res["i_a"] ** 2 * r, 4), label="calc only"))
    return rows


if __name__ == "__main__":
    p = path_numbers()
    print(json.dumps(dict(path=p, r_contact_max_ohm=round(r_contact_max(p), 4), table=table(p)), indent=1))
