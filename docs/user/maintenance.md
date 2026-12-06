# Maintenance
<!-- order: 50 -->

Under **Robot → Maintenance**: timers counted from what the robot actually did, not from the calendar alone.

- Units: blade-motor hours, km driven, mows, runs, snow blower runs, charge cycles, days, once per head change, when
  an item's head goes on or another head replaces it, or as needed (no count, never due: it keeps the date you last did it).
- Items start at Yarbo's own advice where Yarbo gives a number (blades every 3 months, tracks greased every two
  weeks, battery at 500 cycles), with a link to Yarbo's page. Where Yarbo only says "regularly", set your own.
- **Mark done** when you do the job; the count starts again.
- An item at 85 % is "due soon"; at 100 % it is overdue and an alert is sent (checked daily). An item set to every
  run is "due" after one finished run; it shows on this page but isn't sent in the daily alert, which would carry it
  most days of the season.
- Add your own items at the foot of the page, and say which head each is for. Changing an item's unit starts its
  count again: from when you last did it for days, from now for anything counted.

## Items by head

Each item is for the mower, the snow blower or any head; a tag on the card says which.

- **An item for a head that is not attached is paused** while another head the panel knows is on. With the snow
  blower on, the mower's items (blades, deck cleaning, and any of your own that you made for the mower) stop: the
  count stands still, nothing is due and no alert is sent. With a mower on, the snow blower's items are paused the
  same way; with a blower, a plower, a trimmer or a Smart Cover on, both are. Paused items sit in a fold under the
  others, named for the reason ("Paused while the snow blower is attached").
- When the head comes back the count carries on from where it stopped: a blade set with 20 days of mowing on it
  still has 20 days after the winter.
- With no head attached (as during a swap) or a head the panel doesn't know, nothing is paused. Until the robot
  reports its head after a panel restart, the items stay as they were.
- Items for any head (tracks, lenses, battery, **Season service (head change)**) are never paused. Season service
  comes due at every head change, so it is also the snow blower's pre-winter check.

## Snow blower items

Yarbo gives no hours or distance for the snow blower, so its items aren't counted that way:

| Item | When it is due |
|---|---|
| Chute: check for clogs | after every snow blower run |
| Auger, impeller and shear pins: inspect | after every snow blower run |
| Shear pins: replace | as needed |
| Scraper bar and skid shoes: replace | as needed |
| Auger shaft and gearbox: lubricate | when the snow blower goes on |
| Off-season storage | when another head goes on after the snow blower (the one snow blower item that isn't paused then) |

A snow blower run counts each time it ends having moved. A job the robot picks up again (after a recharge, a pause
or an error) shows as one run on the Runs page but counts once for each time it stopped, so an item due after the
first stop stays due. A restart of the panel is not a stop: the job counts when it ends, if the panel sees it go
on. A job that ends while the panel is down isn't counted. Taking the head off for a moment (no head, then the snow
blower again) sets nothing due.

An install from before these items keeps every item, interval and date it had. Its blades and deck items, and any
item counted in blade-motor hours or mows, become mower items; the snow blower items are added beside them, with
lubrication due straight away if the snow blower is on. Lawn Mini runs now count as mows too; an item counted in
mows keeps the count it showed, and its Lawn Mini runs count from the update on.

Going back to an earlier version of the panel after this one: delete the snow blower items first. The earlier
version doesn't know their units and refuses every change on this page while they are there.
