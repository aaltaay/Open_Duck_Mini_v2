#!/usr/bin/env python3
"""Heat profile, docked and charging versus walking. Calc only roll-up.

  python3 altaay_lab/twin/thermal/heat_profile.py

Each bar is a component temperature against its cited limit. The air a part
sits in is the shell twin's trunk air or room (sim pass only, named per
row). The rise on top is watts times a cited junction-to-ambient figure
(calc only). Every theta below is a datasheet board figure, not this trunk.
In-trunk theta is BLOCKER for every part, as the earlier thermal notes say.

Writes altaay_lab/twin/thermal/heat_profile.png and heat_profile.json.
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

ROOM = 32.0  # the warm room the shell twin already runs (set point)
I_CHG = 1.006  # calc only, ISET divider, circuitry/nest_two_net.yaml
# Trunk air while docked, high corner, 32 C room, 6 h, DOCKED_AWAKE.md. Sim pass only.
AIR_DOCKED = 40.43
# Cells while docked, same run. Sim pass only.
CELL_DOCKED = 38.11
# Walking, continuous, 32 C room, 70 C cut on, KNEE_HEAT_CHAFE.md. Sim pass only.
KNEE_WALK = 70.03
CELL_WALK = 50.44
WALL_WALK = 36.51
# Home duty, 90 s walk then 6 min sit, 32 C room, same file. Sim pass only.
KNEE_DUTY = 55.76
CELL_DUTY = 39.35

ROWS = []


def row(mode, part, temp, limit, limit_name, how, label, note=""):
    ROWS.append(dict(mode=mode, part=part, temp_c=round(temp, 2), limit_c=limit, limit=limit_name,
                     margin_c=round(limit - temp, 2), how=how, label=label, note=note))


def build():
    ROWS.clear()
    # ---- docked, charging at 1.006 A, servo rail off (SERVO_RAIL.md) ----
    p_bq = 0.969  # calc only, 12.6 V x 1.006 A x (1/0.929 - 1), Figure 10-4 read (DOCKED_AWAKE.md)
    row("charging", "BQ24133 die", AIR_DOCKED + 35.7 * p_bq, 120.0, "thermal regulation 120 C (cited SLUSAF7D)",
        "40.43 C air + 35.7 C/W (cited) x 0.969 W, all converter loss on the die", "calc only, upper bound")
    p_ef = I_CHG ** 2 * 0.045
    row("charging", "TPS259470 eFuse", AIR_DOCKED + 74.5 * p_ef, 125.0, "TJ max operating 125 C (cited SLVSFC9C)",
        "1.006^2 A x 45 mOhm max = %.3f W, x 74.5 C/W JEDEC (cited)" % p_ef, "calc only")
    p_d = 0.50 * I_CHG
    row("charging", "SS33 steering diode", AIR_DOCKED + 55.0 * p_d, 150.0, "TJ max 150 C (cited Vishay 88751)",
        "0.50 V (cited max at 3 A) x 1.006 A = %.3f W, x 55 C/W (cited, 14 mm pad)" % p_d, "calc only, upper bound")
    row("charging", "P45B cells", CELL_DOCKED, 60.0, "charge limit 60 C (P45B sheet, as cited in NEST_TWO_NET.md)",
        "shell twin, 6 h docked, high corner", "sim pass only")
    row("charging", "Pi 5 SoC (idle)", 45.0 + (AIR_DOCKED - 25.0), 80.0, "throttle starts 80 C (cited Raspberry Pi docs)",
        "cited Active Cooler idle about 45 C on an open bench, shifted by trunk air minus an assumed 25 C bench room",
        "BLOCKER", "bench room not published; in-trunk airflow unknown")
    row("charging", "knee servo (rail off)", AIR_DOCKED, 70.0, "torque cut 70 C (cited C001 sheet; C018 BLOCKER)",
        "no current, sits at trunk air", "sim pass only")
    # ---- walking, continuous, 32 C room ----
    row("walking", "knee servo", KNEE_WALK, 70.0, "torque cut 70 C (cited C001 sheet; C018 BLOCKER)",
        "shell twin, continuous walk, reading reaches the cut", "sim pass only",
        "continuous walking hits the 70 C cut; 90 s walk / 6 min sit peaks at %.2f C" % KNEE_DUTY)
    row("walking", "P45B cells", CELL_WALK, 60.0, "discharge limit 60 C (as cited in the thermal twin)",
        "shell twin, continuous walk", "sim pass only", "home duty peaks at %.2f C" % CELL_DUTY)
    row("walking", "Pi 5 SoC (full load)", 63.0 + (WALL_WALK + 4.0 - 25.0), 80.0,
        "throttle starts 80 C (cited Raspberry Pi docs)",
        "cited 62 to 63 C max under sustained load with Active Cooler on an open bench, shifted by trunk air "
        "(wall + 4 C, assumed) minus an assumed 25 C bench room", "BLOCKER",
        "may reach the throttle band in a closed trunk; fan has headroom on the bench")
    row("walking", "BQ24133 die (off)", WALL_WALK + 4.0, 120.0, "thermal regulation 120 C (cited)",
        "no nest, no loss; sits at trunk air, assumed wall + 4 C", "calc only, air assumed")
    row("walking", "TPS259470 eFuse (off)", WALL_WALK + 4.0, 125.0, "TJ max 125 C (cited)",
        "no nest, no loss; sits at trunk air, assumed wall + 4 C", "calc only, air assumed")
    return ROWS


def plot(rows, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    modes = ("charging", "walking")
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))
    for ax, mode in zip(axes, modes):
        rs = [r for r in rows if r["mode"] == mode]
        y = list(range(len(rs)))
        colors = []
        for r in rs:
            if r["label"].startswith("BLOCKER"):
                colors.append("#999999")
            elif r["margin_c"] < 5.0:
                colors.append("#d9534f")
            elif r["margin_c"] < 20.0:
                colors.append("#f0ad4e")
            else:
                colors.append("#5cb85c")
        ax.barh(y, [r["temp_c"] for r in rs], color=colors, edgecolor="k")
        for yi, r in zip(y, rs):
            ax.plot([r["limit_c"], r["limit_c"]], [yi - 0.4, yi + 0.4], color="k", lw=2)
            ax.text(min(r["temp_c"], r["limit_c"]) + 1, yi, "%.0f C  (%s)" % (r["temp_c"], r["label"]),
                    va="center", fontsize=7)
        ax.set_yticks(y)
        ax.set_yticklabels([r["part"] for r in rs], fontsize=8)
        ax.invert_yaxis()
        ax.set_xlim(0, 160)
        ax.set_xlabel("deg C  (black tick = cited limit)")
        title = "Docked, charging 1.006 A, 32 C room" if mode == "charging" else "Walking continuously, 32 C room"
        ax.set_title(title, fontsize=10)
    fig.suptitle("Heat profile. Calc only on cited datasheet theta, shell numbers sim pass only, grey = BLOCKER",
                 fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def main():
    rows = build()
    with open(os.path.join(HERE, "heat_profile.json"), "w", encoding="utf-8") as h:
        json.dump(dict(label="calc only roll-up; see each row", room_c=ROOM, rows=rows), h, indent=1)
        h.write("\n")
    plot(rows, os.path.join(HERE, "heat_profile.png"))
    for r in rows:
        print("%-9s %-24s %6.1f C  limit %5.1f  margin %6.1f  %s" % (r["mode"], r["part"], r["temp_c"], r["limit_c"],
                                                                     r["margin_c"], r["label"]))


if __name__ == "__main__":
    main()
