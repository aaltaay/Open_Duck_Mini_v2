# Dock video realism pass

Every number below carries a label: sim pass only, calc only, cited, or BLOCKER.
All sim numbers come from one CPU box running MuJoCo 4.0.1. The committed 29/40 dock score
came from MuJoCo 3.17.0 and does not reproduce on this build, so every before/after pair here
was run on the same box with the same seeds.

Files:
- `media/disc_dock_realtime_sim.mp4`: the new real time video, labeled SIM, seed 25 (start facing 140 deg away, day room).
- `media/before_after_sim.mp4`: the first 14 s, before on top, after below.
- `media/dock_contact_charge.png`, `media/dock_contact_series.json`: dome force per pole and charge current.
- `../../thermal/heat_profile.png`, `../../thermal/heat_profile.json`: heat estimate.
- `batch40.json`: 40 start batch for every variant (run D). `batch40_run_d.json`, `batch40_run_e.json`: section 7. `walk_tests.json`: straight walk and standing sweep.
- Code: `realism_sim.py`, `batch40.py`, `charge_proof.py`, `make_media.py`, `../../../software/autonomy/motion_smooth.py`.

## 1. Slow, laggy video

Cause: the old recorder kept one frame every 6 policy ticks (0.12 s of sim per frame) and
encoded at 8 fps, so it ran at 0.96x and looked choppy. It also skipped the crouch and sit, and the
camera re-centred on the trunk every frame, which shook the whole picture.

Fix: one frame every 2 ticks (0.04 s) encoded at 25 fps, so 1.0x real time. Physics dt 0.002 s,
decimation 10, policy 50 Hz. The header on every frame prints the speed. All phases are recorded.
The third person camera follows a 1 s low-pass of the trunk at a fixed height.

## 2. Drunk walk

Measured on a straight walk, vx 0.12 m/s (sim pass only):
- Trunk roll sway about 6.2 deg peak to peak at 1.82 Hz. This is the trained gait of policy run D,
  not noise. Roll RMS 2.08 deg before and after over the 40 start batch.
- The dock loop stepped its command by up to 1.1 rad/s in yaw rate and 0.18 m/s in vx in one
  50 Hz tick. Those steps made the duck lurch at every phase change.
- PD gains: kp 15.584 and force range 2.942 N m match the cited ST-3215-C018 30 kg cm stall at 12 V.
  The joint speed cap was 5.24 rad/s, above the cited no-load speed of 0.222 s per 60 deg
  = 4.72 rad/s (cited). That cap was out of spec.

Fix without a retrain: `CommandSmoother` slew limits vx, vy and yaw rate
(0.40 m/s^2, 1.6 rad/s^2), and the joint targets are slew limited to 4.72 rad/s.

| metric (sim pass only) | before | after |
|---|---|---|
| max vx step per tick | 0.18 m/s | 0.008 m/s |
| max yaw rate step per tick | 1.1 rad/s | 0.032 rad/s (seed 25), 0.176 rad/s worst over 40 starts |
| trunk roll RMS, 40 starts | 2.08 deg | 2.08 deg |
| charging, 40 starts | 21/40 | 20/40 |
| falls, 40 starts | 3 | 3 |

The sway itself stays: it is in the policy. Reducing it needs a retrain with a lower roll
penalty target or a slower gait.

## 3. Head wiggle and camera shake

Cause: the head wiggle is the policy's own head yaw output, about 17 deg peak to peak at the gait
frequency of 1.82 Hz, p95 163 deg/s, peak 300 deg/s (sim pass only). The cited C018 maximum is
about 270 deg/s, so a real servo would follow nearly all of it: on hardware the head would wiggle the
same way, a little softer at the peaks. Real tracking may be lower than the sim (SERVO_DEEP_DIVE #48),
which is a hardware check.

On top of that the old dock loop forced head yaw only while standing with |yaw| over 0.12 rad and
gave it back to the policy otherwise. Each hand-off was a jump of up to 49.8 deg in one tick.

Fix shipped (`HeadGaze`, blend mode): head yaw and roll fade between the loop and the policy over
0.4 s. The gaze target slews at 2.0 rad/s (set point). The blended command is then slew limited
to the cited no-load speed, 4.72 rad/s, measured from the previous command, so a fade cannot
step faster than the servo. The policy head while walking is allowed that full cited step. It is
not cut down to the gaze rate, because a real C018 follows the wiggle up to about 270 deg/s
(cited) and taking the head away costs docking. Head pitch keeps the old rule, because
owning pitch moved the seat off the stripes at the sit (0/40 in a trial, sim pass only).

| metric (sim pass only) | before | after |
|---|---|---|
| head yaw max jump per tick, 40 starts | 49.8 deg | 5.4 deg |
| head yaw max jump per tick, standing sweep | 4.05 deg | 1.38 deg |
| head camera rate RMS, 40 starts | 97.9 deg/s | 98.2 deg/s |

The 5.4 deg step is the cited 4.72 rad/s cap over one 20 ms tick (sim pass only). The recorded walking head already sat on that cap, so the fade limit does not cut it.

Options tried and not shipped (sim pass only, 40 starts):

| variant | charging | falls | camera rate RMS |
|---|---|---|---|
| steady head (low-pass the policy head yaw and roll at 1.5 Hz) | 11/40 | 0 | 72.0 deg/s |
| hold head yaw and roll fixed | 8/40 | 1 | 42.6 deg/s |
| IMU gaze stabilisation terms | no gain over a plain hold on the straight walk | | |
| hold the neck joints too | the walk falls | | |

So a steady camera is possible but the policy uses its head as a balance and steering input,
and taking it away costs docking. A steady walking head needs a retrain with a head-steady
reward, or a retuned dock loop. The camera still shakes on the walk in the shipped video.

## 4. The red thing

The red patches on the body are the internal part placeholder boxes (rgba 0.85 0.1 0.1) from the
twin model and the added mass test. They are debug paint for hidden parts, not real parts. The dark
red dot on the wall is the charge lamp while it is off; it turns green on charge.
The after video repaints the placeholder boxes off-white; the before clip labels them on screen.

## 5. Charging proof

Seed 25, after run (sim pass only): first contact at 36.92 s, both poles closed for 3.76 s
until the end of the run, and closed 100 percent of the time after first contact.
Plus pole (dome 0) median 1.80 N, min 1.39 N. Minus pole (domes 1 and 2) median 1.82 N,
min 1.46 N. Gate 0.294 N. So about 4.7 times the gate at the worst sample (sim pass only).

Electrical path from `nest_two_net.yaml` (calc only): V nest 15.0 V, charge current 1.006 A,
RXEF185 0.12 ohm, Pololu 2815 0.013 ohm, wire 0.038 ohm, TPS259470 RON max 0.045 ohm, two SS33
at 0.50 V each. PVCC must stay over 13.6 V.

| total contact ohms | PVCC | charge current | label |
|---|---|---|---|
| 0.029 | 13.754 V | 1.006 A | lab assumption, BLOCKER |
| 0.182 | 13.60 V | 1.006 A | the most the path allows, calc only |
| 0.199 | 13.583 V | 0 A, under the floor | bench ceiling, calc only |

Open items:
- Contact resistance of gold dome on copper stripe is not cited. BLOCKER until a four wire bench
  measurement at 1.4 N.
- The two 5 A fuse resistances are not in the netlist budget. BLOCKER.
- TVS1400 leakage at 15 V not cited. BLOCKER.

## 6. Heat profile

Calc only estimate, see `../../thermal/heat_profile.png`.

Charging, 32 deg C room, docked:

| part | estimate | limit | label |
|---|---|---|---|
| BQ24133 charger | 75.0 deg C upper bound (0.969 W, RthJA 35.7) | 120 deg C regulation | calc only, RthJA cited |
| TPS259470 eFuse | 43.8 deg C (0.0455 W, RthJA 74.5) | 125 deg C | calc only, cited |
| SS33 diode | 68.1 deg C (0.503 W, RthJA 55) | 150 deg C | calc only, cited |
| cells | 38.1 deg C | 60 deg C | sim pass only |
| Pi 5 idle | about 60.4 deg C | 80 deg C throttle | BLOCKER, bench room temperature not published |
| knee servo | 40.4 deg C | 70 deg C | sim pass only, rail off |

Walking, continuous, 32 deg C room:

| part | estimate | limit | label |
|---|---|---|---|
| knee servo | 70.0 deg C | 70 deg C torque cut (C001 sheet; C018 limit BLOCKER) | sim pass only |
| cells | 50.4 deg C | 60 deg C | sim pass only |
| Pi 5 full load | about 78.5 deg C | 80 deg C | BLOCKER |
| charger, eFuse | about 40.5 deg C, off | | calc only |

With a 90 s walk and 6 min sit duty cycle the knee peaks at 55.8 deg C and the cells at 39.4 deg C
(sim pass only). Continuous walking in a hot room reaches the servo cut. Feetech publishes no
thermal resistance, so the servo numbers are a BLOCKER until a bench thermocouple run.

## 7. Run E dock

Run E (`problems/retrain_sts12/RUN_E.md`) walks backward and turns in place. With the old loop it
docked 0 to 10 of 40: the half turn was tuned for run D drifting about 10 cm toward the wall while
it turned, so run E sat 13 to 19 cm short of the foil, and some crouches right after walking
tipped it over (sim pass only).

The disc dock now picks a walk and its own loop gait (`camera/disc_dock.py`, `WALKS`,
`DUCKIE_DOCK_WALK`). Run D keeps the old loop unchanged ("run_d" gait). Run E uses the
"reverse" gait in `software/autonomy/disc_loop.py`:

1. Approach and line-up as before, head looking down at the disc.
2. Half turn in place, closed on the IMU yaw: P on the angle left, 0.25 to 0.60 rad/s, head
   centred and level. No head sweep while the body turns.
3. Back-in for a time set by the camera: last range to the disc, less any creep since that fix,
   less the 0.108 m trunk to seat (CAD check only), plus 0.07 m of measured turn drift and range
   bias, to put the seat 2 cm short of the disc centre. At -0.15 m/s commanded (edge of the trained
   range), the walk makes 0.085 m/s here (sim pass only). The IMU heading from the start of the turn
   is held while reversing (run E yaws when it walks backward).
4. Stand 1.2 s, then crouch. 0.5 s left 2 of 40 crouches rolling onto the back.
5. A first fix too far for the back-in (over 0.65 m, or 0.20 m to the side) goes back to search
   and resets the camera jump gate, which otherwise kept rejecting every new sighting.

Command and head set points stay inside the cited limits: yaw rate commands up to 0.80 rad/s, head
yaw inside the -105 to 79 deg soft stops, joint targets slewed at 4.72 rad/s (cited no-load speed).

40-start batch, realism "after" options, same box, MuJoCo 4.0.1 (sim pass only):

| walk, gait | charging | fell | other failures | camera rate RMS | roll RMS | head yaw jumps over 3 deg |
|---|---|---|---|---|---|---|
| run D, run_d (stock tree) | 24/40 | 1 | sat_off 14, heading 1 | 98.5 deg/s | 2.08 deg | 171.5 |
| run D, run_d (this tree) | 24/40 | 1 | sat_off 14, heading 1 | 98.5 deg/s | 2.08 deg | 171.5 |
| run E3 30M, old loop | 0/40 | 12 | sat_off 27, missed_line 1 | | | |
| run E3 30M, reverse | 38/40 | 0 | sat_off 1, missed_line 1 | 50.1 deg/s | 1.28 deg | 4.4 |

Walk columns are means over the walking ticks of each start. The committed `batch40.json` has run D
"after" at 20/40; re-run on this box it gives 24/40, so 24 is the bar here.
Files: `batch40_run_e.json`, `batch40_run_d.json`, `media/disc_dock_run_e_sim.mp4` (seed 11, run E,
whole episode), `media/run_d_vs_run_e_sim.mp4` (seed 11, run D on top, run E below).

Left for run E: seed 14 approaches from 0.3 m to the side, so its first sit is about 27 deg off the
nest axis (the loop has no wall heading, only the line to the disc), and the retry runs out of time. Seed 27
never lines up (missed_line); run D also fails it (sat_off). Run E has a dead band in place under about 0.3 rad/s
and turns right at half the commanded rate, so the half turn is always to the left.

## What still needs hardware or a retrain

- Run E (section 7) halves the camera shake and keeps docking in sim. Not yet on hardware.
- Hardware: dome contact resistance, fuse resistance, TVS leakage, real C018 head tracking,
  C018 temperature limit and servo thermal resistance, Pi 5 temperature in the shell.
