# 0029. No-charging periods: a person may add, change, switch and delete them, as the app allows

- **Status:** Accepted
- **Date:** 2026-12-07
- **Links:** #324, #246; ADR 0003, 0014, 0017, 0024, 0025; `docs/dev/protocol.md` → No-charging periods: the app's
  writes

## Context
The panel reads the robot's no-charging periods and shows them read only (Robot → Settings → Charging, release
0.20.5). ADR 0024 made a period a device setting, not a robot schedule (it starts nothing; it keeps the robot off
charge for a daily time range), and left the writes to a later decision. **[static read]** (app 3.20.2):

- Four commands, each awaited 15 s: `save_no_charge_period {id, start_time, end_time, enable, timezone}` for a new
  period or a change (one period a message; a new one takes the lowest free id from 1), `enable_no_charge_period {id,
  enable}`, `del_no_charge_period {id}`, and `read_no_charge_period {}`, which the app sends again after each.
- Times are "HH:MM:00", daily, an end before the start meaning the next day; `timezone` is the saving phone's UTC
  offset ("-5:00", "+5:30").
- The page is reachable only with a mower, Mower Pro, Lawn Mini or plower head attached. Its delete asks nothing.
- None of these is in the SDK.

Not settled: whether the robot keeps a period after a switch to the snow blower (the app only hides the page),
whether it uses the stored `timezone` or its own offset, and what it does with a period changed while it charges
inside one. A wrong period costs charge, not safety: the robot sits on its dock uncharged, and a window may start
late or not at all (the panel's "won't charge in time" mark, design §8.3). Unlike an area, a period can be put back
with its own id, and a disabled period at a free id is a harmless test object.

## Decision
Agreed by the maintainer on 2026-12-08, as recommended except that every write needs the charger:
- **The four writes join ADR 0024's device-setting class**, sent exactly as the app sends them: by a person at the
  panel only (no scheduler, guard, assistant or API token), behind the map-writing switch, through `RobotLink` and the
  control log.
- **As the app allows:** only while a mower, Mower Pro, Lawn Mini or plower head is reported. Any other head, or none,
  keeps the read-only list with the reason. **No plan open** (a paused one included), and the robot's own planning
  flag down, as the writer's hold reads it (unknown blocks). The save holds the writer's lock from its first read to
  its last put-back, so no start goes out mid-save; a save while another write holds it is refused.
- **On the charger, no exception.** Every one of the four writes needs the robot on its charger, as the global record
  does (ADR 0017). This is stricter than ADR 0024's device settings (child lock, Sentry Mode, person detection), which
  may be sent away from the charger; nothing here loosens either rule.
- **Whose offset.** A new period carries the UTC offset of the panel's local time (the one its windows run on) at
  that moment, in the app's format, as the app sends the phone's. A change keeps the period's own offset, so its
  hours mean what they meant when it was saved; one whose offset can't be read is changed in the app. (Maintainer's
  call, 2026-12-08: the app would send the phone's, but a panel container is easily left on UTC.) A panel with no
  `TZ` whose clock reads UTC adds no period: it says to set `TZ`, since "+0:00" would hold charging at the wrong
  hours.
- **Confirm in words.** Add, change and switch say what the robot will do ("won't charge 22:00 to 06:00 every day");
  delete asks too. All plain confirms.
- **Read back and put back.** The list is kept as a version before the send, read again after it, and the one period
  compared. A change that didn't take is saved back as it was; an added period that reads back wrong is deleted; a
  period still listed after a delete is reported, never re-sent.
- **First proof on a harmless object** (ADR 0014): a new period, switched off, at a free id; then switching it,
  changing its times and deleting it. Until that is recorded, each write is marked "untested on a robot"
  (`control.UNPROVED`, as in ADR 0024).
- **"Charge anyway"** (`wireless_charging_cmd` at `charging_status` 4) stays out until its `cmd` 2 is understood.

## Consequences
- A mower or plower owner can manage periods without the app; snow blower owners can't, as in the app, and a period
  left from the mowing season shows read only with that reason.
- A period set from the panel can keep the robot off charge; the confirm's words and the existing "won't charge in
  time" mark are the guard against that.
- If the robot turns out to use its own offset, the panel's offset is harmless; if it uses the stored one, a panel in
  another time zone than the yard writes the wrong hours.

**What would change it:** a capture showing the robot keeps enforcing a period with the snow blower on (then a
person may switch off or delete one with any head, as that only adds charge); a capture showing which offset the
robot uses; or the maintainer preferring to keep periods read only.

## Enforced by
`app/control.py`: `PERIODS` in `DEVICE`, `UNPROVED` and `SAVED` ("Charging": sent only from the period writer);
`check()` adds As the Yarbo app sends it, A head the app offers periods for (`app/heads.py` `periods`), On its
charger and No plan, unknown failing closed; `payload_for` builds only the app's shapes. `app/nocharge.py` and
`tests/test_period_writes.py`.

## Built
- `app/nocharge.py`: add (lowest free id, the panel's offset, refused while the panel's zone is unset), change (keeps the
  switch and the period's own offset),
  switch and delete, one period a message; the list read fresh before (and compared with what the page showed, its offset too),
  kept as a version, read back after. A change or switch that reads back wrong is sent back as it was (its own
  offset); an add that reads back wrong is deleted; a period still listed after a delete is reported, not sent again.
  A period the panel can't read in full may only be deleted. No answer after the send is reported as unverified.
- `POST /api/robot/charging` (a person only, after the page's confirm); `GET` says why the list is read only now.
- Robot → Settings → Charging: the list, and a card under it to add, change, switch and delete, each with a worded
  plain confirm and the "untested on a robot" mark until the first proof.
