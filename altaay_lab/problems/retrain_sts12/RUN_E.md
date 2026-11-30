# Run E: walk backward and turn in place (2026-11-29)

Every number is sim pass only unless marked calc only or cited. Nothing here is proven on hardware.

Run D stays in this folder and stays selectable for the disc dock (`DUCKIE_DOCK_WALK=run_d`).
`sts12_runE_policy.onnx` is run E3 at 30,474,240 steps (101 in, 14 out, same format as run D;
sha256 b6d1d3514650279d7effa61fb26a0e63222fc946c81f7cfdbe967f8d8b67b809 for the file). It is the disc dock default walk
(`twin/dock/camera/disc_dock.py`, `WALKS`), with the "reverse" dock gait.

## Why

Run D trained on lin_vel_x -0.15 to 0.40, but in the dock sim it barely reverses
(about -0.01 m/s at a -0.15 command) and cannot turn in place (0.01 rad/s at 0.6). It sways
(roll 6.3 deg peak to peak at 0.12 m/s), the head swings (18.3 deg peak to peak) and the camera
shakes (100.7 deg/s RMS) (sim pass only, dock sim with the -0.35 rad look-down).

## Training

Same pipeline as run D in the shared lab gym (Open_Duck_Playground b9be205 runner,
flat_terrain_backlash, joystick env, jax 0.7.0, mujoco 3.3.4, brax 0.12.4), 4,096 envs
(8,192 did not fit the 12 GB card), on a local GPU. Joint speed cap 4.72 rad/s, the cited
ST-3215-C018 no-load speed (0.222 s per 60 deg at 12 V). No power set point changed.

- E1: warm start from the run D final checkpoint. 35 percent of commands in the backward band,
  backward tracking weight 4.0, trunk rate cost -2, head rate cost -0.3. Stopped at 40.6M steps:
  with the dock look-down head pitch it stopped walking backward.
- E2: from E1 40.6M, plus a head pitch override in 50 percent of episodes (the dock look-down).
- E3: from E2 20.3M, plus 15 percent turn-in-place commands, turn tracking weight 4.0,
  trunk rate cost -0.5. The 30.5M export is this policy.
- A later E4 (from E3 30M, dock-loop command sequences in training) is not shipped: its 30M export
  fell more in the dock batch.

## Walk, dock sim, look-down head (sim pass only)

| command | run D | run E3 30M |
|---|---|---|
| vx -0.15 m/s | about -0.01 m/s | -0.102 m/s |
| vx -0.20 m/s | | -0.129 m/s |
| vx 0.12 m/s, speed | 0.082 m/s | 0.115 m/s |
| vx 0.12 m/s, roll peak to peak | 6.3 deg | 5.1 deg |
| vx 0.12 m/s, head peak to peak | 18.3 deg | 7.6 deg |
| vx 0.12 m/s, camera rate RMS | 100.7 deg/s | 47.6 deg/s |
| wz 0.6 rad/s in place | 0.01 rad/s | 0.68 rad/s |
| wz -0.6 rad/s in place | | -0.30 rad/s |
| wz 0.3 rad/s in place | | 0.00 rad/s (dead band) |

The dead band under about 0.3 rad/s in place and the slower right turn are why the dock gait
turns left at up to 0.60 rad/s and keeps a 14 s time limit on the half turn.

## Docking

See `twin/dock/realism/REALISM.md`, section "Run E dock".
