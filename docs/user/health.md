# Health
<!-- order: 60 -->

Under **Robot → Health**: the robot now and over the last 24 hours, 7 days or 30 days.

- **The top card** gives the range at a glance: satellites, HaLow signal, the hottest battery cell and the CPU
  temperature, each with its trend under it (move over a trend to read a past value in its place), and a bar of
  what the robot was doing: working (mowing or clearing snow, with the planning and the driving between areas that
  are part of the plan), driving otherwise (heading home, docking, a waypoint drive from the Yarbo app), paused, on
  the charger or idle, each with its total time. A stretch the panel heard nothing from the robot for more than five
  minutes stays empty (with nothing running and a slow idle poll, for more than two and a half polls); a shorter
  silence counts as what came before it. The time spent working is shaded on every chart below, in the colour of the head
  that did it.
- **The charts:** hover (or touch) one to read every chart on the page at that time. With a mouse, drag across a
  chart to zoom every chart into that stretch; **Reset zoom** next to its name goes back. A stretch with no readings
  is left open, not drawn across.

- **Positioning:** fix now, share of time fixed, satellites, DOP, correction age.
  - **Correction gaps:** times the RTK corrections from the base station stopped arriving for 20 s or more, with
    what the fix fell to and the HaLow signal then. Without corrections the fix drops to DGPS or single point however
    many satellites the robot sees. With HaLow strong, look at the base station (its power, its view of the sky);
    with HaLow weak, the link is the likely cause. Each gap is also an event (*rtk_corrections_gap*) when it ends
    (one that ends while the panel is restarting is listed here but has no event).
  - The **RTK** pill in the top bar reads *no corrections* in amber while they are more than 10 s old, docked too.
    None at all (-1) is normal on the dock and doesn't count.
- **Link:** the connection through the Yarbo cloud (messages and read requests) and HaLow over time.
  - **Cloud broker:** which of Yarbo's cloud brokers the panel is connected to, the **new** or the **legacy** one,
    as Yarbo's SDK picks it at sign-in (the address is in Settings → Yarbo account). Yarbo may move robots from one broker
    to another; naming it here lets you spot a change, for example when the cloud is connected but quiet.
- **Network:** each link's strength now, and the robot's Wi-Fi.
  - **HaLow** in dBm: amber below −77, red at −82 (where the robot switches to 4G).
  - **4G:** the values the robot reports, as it reports them; "not reported" when they are all zero.
  - **Wi-Fi:** the network it is on and its signal (0–100 %), from the latest scan by the panel or the phone app.
  - **Scan** asks the robot for nearby networks (a few seconds; up to a minute on a weak link). Not during a plan.
  - **Join** a network from the list with its password, **Rejoin** one the robot has saved (it uses the password it
    keeps), or **Forget** a saved one. If the router's password changed, Forget the network, then Join it with the
    new one. An open network (no password) is joined after a confirm, as in the app. All three need
    map writing on (Settings → Safety) and the robot on its charger with no plan. The panel then asks the robot
    which network it is on, or scans again, and says whether it worked. A forgotten network needs its password to
    join again. Changing Wi-Fi can drop the robot's connection for a moment.
- **Driving without RTK** and the **Snow blower preferences** moved to
  [Robot → Settings](#help/robot-settings), where the robot's own settings are changed.
- **Power:** charge, voltage, cell temperatures. A charging problem the robot reports shows here, on Live's status
  card and in the top bar: **Charging failed** in red (put Yarbo at the centre of the dock) and **Charging delayed**
  in amber (the battery is overheating). A **No-charging period** you scheduled (the robot does not charge then)
  is plain text here and on the status card, with no chip, and says when the period ends ("No-charging period until
  06:00"). Each is an event (*charging*) when the robot enters it; Charging failed is also a notification.
  **No-charging periods** lists the periods set in the Yarbo app (Work Preference, shown there only with a mower or
  plow head on), each with its times, "next day" when it runs past midnight, and on or off ("?" when the robot's
  answer can't be read). They run every day, at the time zone of the phone that saved them (in the tooltip). The
  times are shown as saved: a period saved at another UTC offset than your browser's says which ("23:00–06:00 next
  day · UTC-5:00 · on"). The panel only reads them: change them in the app.
- **Head and compute:** the head on the robot and its own readings, then the CPU temperature. A mower shows its blade
  motors' temperatures. The snow blower shows its raw readings (auger speed and its error, auger motor current, chute
  motor current, deflector angle and chute direction) under the robot's own names, with a chart of the auger speed.
  Their names are inferred from a run with the auger on (the Yarbo app shows them only on its debug page, unnamed),
  so they are marked
  "inferred" and nothing acts on them. The auger is stopped when its speed reads the robot's stop speed (1000, not 0)
  and its current is about 0. Any other head or none says nothing is read from it. Another head's readings are never shown.
- **Firmware history** and **error codes**, with a dictionary of the robot's status codes.
  - **Update:** a firmware update the robot reports (its version, progress and state, as the robot sends them; what
    each state means is not known yet). While progress is between 0 and 100 %, Live's status card says so too, and
    starts wait for it (see [Safety](#help/safety)). Events note when a version is first reported, when its
    progress first appears and when it reaches 100 %. The panel only listens: it never starts, approves or
    configures an update.
  - **Restart the robot…** (Firmware card) restarts the robot's system, as the Yarbo app's **Restart Yarbo System**
    does. It asks first, and goes only with control on (Settings → Safety), the robot on its charger and no plan
    open, not even a paused one. The robot is then silent for about two minutes: the top bar shows **Restarting**,
    what Live shows is from before, and starts and changes to the robot wait until it reports again. Events note when
    it is back. Two
    minutes later the panel checks it is charging again and notifies you if it isn't (seen once after a restart);
    switch wireless charging back on in the Yarbo app. There is no Shut down: once off, nothing can switch the
    robot back on from afar.
  - **Emergency stop** (Errors card): off, pressed (the button on the robot), locked (a software lock, unlocked in the
    Yarbo app) or unknown (no report in the last 2 minutes, or a value the panel does not know). See
    [Live](#help/live); the panel never unlocks it.

The top bar's connections pill shows the same as **signal bars**: HaLow (4 bars from −60 dBm, none at the 4G
level), Wi-Fi when the robot is on it (from the latest scan), and GPS (RTK fixed 4, or 3 with a high heading DOP;
float 2; single 1; no fix 0).
