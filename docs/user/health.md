# Health
<!-- order: 60 -->

Under **Robot → Health**: the robot now and over the last 24 hours, 7 days or 30 days. Hover (or touch) a chart
to read the value at that time.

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
- **Driving without RTK:** how far the robot may drive on its own reckoning after it loses its RTK fix, before it
  stops: inside an area, along a boundary or pathway, and while a map is drawn (0 to 100 m each). These are the
  Yarbo app's PPVS (Beta) settings under Yarbo Lab, read from the robot when the card opens. Change a distance and
  **Save**: a longer one asks with a warning, since the robot can drift off its path the further it drives without
  RTK. The robot gets the whole set as the app sends it, the panel reads it back, and a mismatch puts the old values
  back. The PPVS and Global apply switches, and the robot's own limits per area (Map Studio shows them), are set in
  the Yarbo app; whether an area's own limits win over these is not known yet. Saving needs map writing on and the
  robot on its charger with no plan.
- **Snow blower preferences:** shown while the snow blower is on the robot. These are the six snow blower settings
  from the Yarbo app's Work Preference page, read from the robot when the card opens:
    - **Auger in work plan:** off means the robot does not run the auger during a plan. Yarbo recommends that only
      when there is no snow.
    - **Turn off auger at battery:** the battery level (10 to 15%) at which the robot stops the auger, to be sure it
      gets back to its charger.
    - **Snow intake effect:** the app's slider from Performance (30) to Efficiency (55), in steps of 5. Read-only on
      a robot that does not offer it.
    - **Auger anti-freeze:** on means the auger turns by itself for 2 seconds every 30 minutes so it does not
      freeze. Nobody starts those turns, so keep people and pets clear of the auger while it is on.
    - **Dock clearing passes:** how many times the robot clears the snow around its charger (0, 1 or 2).
    - **Dock snow throw direction:** where that snow goes: left, front or right, front being the lower side of the
      slope. Read-only while dock clearing passes is 0.

    Change what you want, then **Send to robot**: the panel lists the changes and asks first, and switching
    anti-freeze on asks with a warning. The robot gets its whole set of global settings back as the app sends it,
    with only your changes different; the panel reads it back, and a mismatch puts the old values back. Sending
    needs map writing on, the robot on its charger with no plan, and the snow blower on the robot.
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
  motors' temperatures. Nothing is read from the snow blower yet (its auger and chute values are not known to the
  panel), and the card says so, as it does for any other head or none. Another head's readings are never shown.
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
