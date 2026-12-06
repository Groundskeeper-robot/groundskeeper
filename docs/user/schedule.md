# Schedule
<!-- order: 40 -->

The panel does the scheduling. The robot keeps schedules of its own only if you save one in the Yarbo app, and
those start runs **without** any of the run rules (dry lawn, yard clear, someone home, daylight). The panel never
makes them; when the robot has one, this page shows it under **On the robot itself** and Events notes it. Remove it
in the app to let the panel decide.

- A **window** is days, a start and end time, a plan, and a head (mower: the lawn mower, Mower Pro or Lawn Mini;
  snow: the snow blower or the Plower; or any). Times are in the panel's
  time zone: `TZ` if it is set, otherwise the local time of the machine or container that runs the panel (UTC in
  the Docker image).
- Plans are listed with the heads their areas are labelled for (in the Yarbo app or [Map Studio](#help/studio)).
  A plan for another head than the one on the robot is refused at the start check like any start.
- Inside a window the checks run every minute. When they all pass the panel raises **one** confirmation (valid
  30 minutes) and notifies you with a link and a camera snapshot. Confirm or dismiss on Live or here: **Start it**
  takes two taps (the first arms it for 4 seconds, the second starts the robot), like Pause and Stop.
- **Auto-start** skips your confirmation but not the checks. If the robot gives no clear answer to **Areas
  connected** right at the start, the window tries again the next minute rather than failing for the day.
- A **snow** window needs a temperature: it waits while it is colder than **Coldest snow start** or no reading
  is known ([Safety](#help/safety)). With the Plower it also waits for a dry lawn when **Lawn must be dry** is on.
- Each window's outcome for the day is kept: pending, started, dismissed, expired, skipped, failed. A skipped window
  says why and what would fix it, and sends a notification. A window set for another head than the one attached
  waits quietly: it is marked skipped at its end, with no notification (a mower window through the snow season).
- The "Ready to start" check is unfolded here so you can see every gate.
- **It won't charge in time** shows on a window when the robot sits on its charger below the battery minimum
  ([Settings → Run rules](#settings/rules)), not charging because of a no-charging period set in the Yarbo app, and
  the period lasts to the window's end, with the time the period ends. When the period ends inside the window it says
  **It may start late** instead: the window keeps checking each minute until its end, so the robot can still go
  once it has charged to the minimum. Change the period in the app, or move the window. Nothing is said once the
  robot charges anyway (Start Charging in the app), and a period that only begins later is not counted, since the
  panel can't tell how much the robot charges before it. This is a note only: it never stops a start.

Starting needs control switched on ([Safety](#help/safety)).
