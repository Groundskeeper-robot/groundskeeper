# Runs
<!-- order: 20 -->

Every run, and how each one went.

## The overview

One table of every run (short runs are dimmed), then totals, trends over time, and the problem spots that keep
coming back across runs. Trends need two runs or more. The words follow the head: a year of mowing reads "Mows" and
"Time mowing", snow runs read "Snow runs" and "Time clearing", and when both are counted the page says "Runs" and
"Time working". Drives the Yarbo app started (a waypoint drive, Follow Me) are tagged in the table, and **Plans**,
**All** and a button for each kind show them apart.

## A run

Open a run for its stats (duration, distance, RTK share, coverage, gaps, battery and energy per 100 m²), replay
with a scrubber (Play draws the track as it goes; the Speed menu next to it runs 1× to 300× real time, hurrying
through stretches where the robot stood still, or the whole run in about 30 s), coverage by area, and the points
below. A run's page speaks for the head the run was driven with (a snow run from last winter still says clearing
with the mower on now), and a run with no head, or one the panel does not know, gets neutral words.

- **Duration** is working time: a pause or a charging stop mid-plan is not counted, so a run paused overnight and
  finished in the morning shows its real length (and pace). A break of half an hour or more shows underneath.
- **Gaps:** only RTK-fixed track counts. Where the position was not fixed the ground is "unknown", never a gap.
  Gaps under 1 m² are ignored; each gap is labelled missed, boundary margin or next to RTK loss. A run that picks a
  plan up again after an earlier run (one that was not joined onto it) counts what that run covered as done.
- **Planned vs driven:** the robot plans the run's areas (a preview; nothing is sent to drive) and the track is
  compared with it. Off-plan stretches are pink: across the stripes, or away from the plan.
- **Problems in this run:** stuck spells, place-related errors, steep ground, weak positioning (naming a weak HaLow
  link or late corrections where there was one) and hard going.
- **Colour:** the track by RTK, satellites, HaLow, battery, slope, speed or wheel slip, and by blade load for a mow
  (or a run recorded before its head was heard).
- **Snow blower readings** (a snow run): the same raw readings as Health, at the replay's point while a replay
  plays (else at the run's end), one of them charted over the run, and the waits the plan named while it went
  ("waiting for the auger to reach speed", "waiting for the chute", "chute over-current", "waiting for the blower").
  The plan is asked about once a minute, so a short wait may not be listed. **Download the readings as CSV** gives every recorded
  row. The raw numbers are for working out what they mean; nothing acts on them.
  A blower run's page lists its plan's waits ("waiting for the blower") the same way, when it had any.
- **The plan's replies** are kept each time the plan's state changes during a run (the area it is on, finished
  areas, a pause, its end), without the paths, up to 60 a run plus a few for how it ended; a join keeps the newest.
  They are for working out how a plan ended (a sidewalk plan's progress can stay at 0 to the end), at
  `/api/runs/<id>/plan-steps` (signed in), oldest first. The first one can be the previous plan's ending, as the
  robot answers with its last plan until a new one starts.
- **Join with previous:** one job split into two runs (a long charge break) can be joined.
- **A head change ends a run.** Swapping heads with a run open (the mower off, the snow blower on) ends that run as
  "head changed", recorded with the head it had; driving with the new head is a run of its own.
