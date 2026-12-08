# Schedule
<!-- order: 40 -->

The panel does the scheduling. The robot keeps schedules of its own only if you save one in the Yarbo app, and
those start runs **without** any of the run rules (dry lawn, yard clear, someone home, daylight). The panel never
makes them; when the robot has one, this page shows it under **On the robot itself** and Events notes it.
Smart Cover patrol schedules made in the app are listed apart there, as patrols. Remove it
in the app to let the panel decide.

- A **window** is days, a start and end time, a plan, and a head (mower: the lawn mower, Mower Pro or Lawn Mini;
  snow: the snow blower or the Plower; or any). Times are in the panel's
  time zone: `TZ` if it is set, otherwise the local time of the machine or container that runs the panel (UTC in
  the Docker image).
- A window may **cross midnight**: an end earlier than its start, such as 22:00 to 05:00, ends the next morning. The
  night belongs to the day it starts on, so tick Monday for Monday evening into Tuesday morning; it starts at most
  once a night, and its outcome is kept under that evening; a skip notification says "last night". On the night the clocks change the window
  still ends at its time, so it is an hour longer or shorter. A start and end at the same time is refused.
- Plans are listed with the heads their areas are labelled for (in the Yarbo app or [Map Studio](#help/studio)).
  A plan for another head than the one on the robot is refused at the start check like any start.
- Inside a window the checks run every minute. When they all pass the panel raises **one** confirmation (valid
  30 minutes) and notifies you with a link and a camera snapshot. While it waits, no other window starts or asks,
  so a confirmation left open can hold another window back, or past its end. Confirm or dismiss on Live or here:
  **Start it** takes two taps (the first arms it for 4 seconds, the second starts the robot), like Pause and Stop.
  The confirmation is used up by the first **Start it** that reaches the panel, from any page or phone: a second is
  told the start is already being sent. If the start is refused, the window is logged as failed; start from Live.
- **Auto-start** skips your confirmation but not the checks. If the robot gives no clear answer to **Areas
  connected** right at the start, the window tries again the next minute rather than failing for the day.
- A **snow** window needs a temperature: it waits while it is colder than **Coldest snow start** or no reading
  is known ([Safety](#help/safety)). With the Plower it also waits for a dry lawn when **Lawn must be dry** is on.
- A snow window may have **start conditions**: it waits for them before it checks anything else. Without any it is
  a clock window like the others: it runs the checks from its start time, and with **Auto-start** on it starts by
  itself once they pass, snow or no snow. Pick one or more conditions, and whether all or any must be met:
  - **New snow since the last clear (measured)**: how much the snow depth sensor's reading has risen since the
    last snow run that finished its plan (a clear that was stopped part way does not count). With no finished clear
    in the last 7 days it counts over those 7 days.
  - **Snow on the ground (measured)**: the depth sensor's reading.
  - **New snow since the last clear (estimate)**: the Snowfall input's amount or rate, added up.
  - **Stopped snowing for at least** some minutes, and **Still snowing**: from the Snowfall input.

  Only a snow depth sensor in the yard counts as measured ([Integrations](#help/integrations)): the panel takes a
  reading for as long as Home Assistant's value is under 15 minutes old, and keeps it for 15 minutes more, so a
  measured depth can be up to about 30 minutes old. Each depth is the middle one of the last three readings, so one
  bad reading, too high or too low, is never used. A reading the panel does not have counts as not met. An
  auto-start window starts by itself only when what it met is measured, and only once that has held for 10 minutes
  without a break; one met on an estimate, or on whether it is snowing, asks you first like any other window. Each
  window shows its conditions as they stand now.
- **Start again the same day after each clear** lets a snow window with conditions start more than once. After a
  start it waits for a snow run that finishes its plan, then for its conditions to be not met (that clear sets new
  snow back to nothing) and met again, at least an hour after the last start. A clear that was stopped part way
  doesn't count. A restart of the panel makes it wait to see them unmet again. A start you dismiss, or that expires
  or fails, ends the window's repeats for that day.
- The Yarbo app can schedule snow runs by itself: with the snow blower attached, its Schedule page has **Snowfall
  Notification** and, under it, **Automatically Schedules**. Those runs start with none of the panel's checks, so
  switch Automatically Schedules off in the app while the panel schedules snow. The panel reads both switches each
  time it reads the map, and when both are on this page says so under **On the robot itself**.
- Each window's outcome for the day is kept: pending, started, dismissed, expired, skipped, failed. A skipped window
  says why and what would fix it, and sends a notification. A window set for another head than the one attached,
  or a snow window whose conditions were never met, waits quietly: it is marked skipped at its end, with no
  notification (a mower window through the snow season).
- The "Ready to start" check is unfolded here so you can see every gate.
- **It won't charge in time** shows on a window when the robot sits on its charger below the battery minimum
  ([Settings → Run rules](#settings/rules)), not charging because of a no-charging period set in the Yarbo app, and
  the period lasts to the window's end, with the time the period ends. When the period ends inside the window it says
  **It may start late** instead: the window keeps checking each minute until its end, so the robot can still go
  once it has charged to the minimum. Change the period in the app, or move the window. Nothing is said once the
  robot charges anyway (Start Charging in the app), and a period that only begins later is not counted, since the
  panel can't tell how much the robot charges before it. This is a note only: it never stops a start.

Starting needs control switched on ([Safety](#help/safety)).
