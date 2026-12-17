# Map, plan and schedule writes

The write commands the panel uses, and the ones it knows but does not use, with their payload shapes. Yarbo's SDK
has no map, plan or schedule writes at all. Everything here was **captured from the official app** (October 2026,
firmware 3.x) with the panel's "Record an app edit", one change per save, or **read statically from it** and marked
**[static read]** (read from the app's code, see [`protocol.md`](protocol.md);
[ADR 0014](decisions/0014-commands-from-captures-or-static-reads.md)), or is cited from public community projects
where noted. Locations are omitted from every payload below.

All of these went over the **cloud** broker. Every reply was `data_feedback` with `state: 0` unless noted.

Frame for every `range`: metres from the feature's own `ref` (`{latitude, longitude}`), **x west, y north**, each
point `{x, y, phi}` where `phi` is the direction of the segment.

## Rules that follow from the robot's behaviour

- **No id = create; the robot assigns the id** (except plans and schedules, where the app picks it). A save with an
  existing id changes that record in place.
- **A delete whose reply is lost may still have landed** (#306). Before undoing a Map Studio send that stopped at a
  failed delete, the panel reads the map: a feature that is gone is put back with the rest, one still there is left
  alone (no copy beside it), and a map it can't read is reported so you check it in the app. That read is one
  snapshot: a delete that lands after it is caught only by the read after the undo ("check the map").
- **Ids are referenced elsewhere.** Plans hold `areaIds`; pathways hold `start_id`/`end_id`; area mow settings are
  keyed by area id. Deleting and re-adding an area breaks all three, so areas are only ever edited in place.
- **Ids are global across kinds and the robot reuses freed ids.** A new area was given the id of a dead end deleted
  minutes earlier. Never key history on id alone.
- **The robot re-links pathways on every area save.** `start_id`/`end_id` can change (to 0 or −1) after an area is
  added, deleted or reshaped; check them on read-back. What the values mean (#123): **0 = not connected**
  **[static read]**, app 3.19.10, below under Pathways. **−1 is not explained by the app**: it never writes either
  field, and whether it treats −1 as "not connected" too is not recoverable from its code. The panel doesn't need to
  read it: after an area write, `mapwrite.link_problems` reports any pathway end that changed to something other
  than the area the edit puts it in (0 and −1 included) and the write is undone; and before every start the panel
  asks the robot itself whether the plan's areas are connected (`check_map_connectivity`, the **Areas connected**
  start check, #229), which is what a −1 would matter for.
- **After a map save or delete the app sends `upload_cloud_map_backup {"email": <account>}`**, which uploads a copy
  to the cloud only.
- Every write needs the robot **docked with no plan running**. None needed a `get_controller` handshake.

## One write sequence

The settings writers that save one record go through one sequence, `app/writeseq.py` `write`: the global settings
(`app/globalrecord.py`, the snow preferences' writer), the dead-reckoning limits (`app/lowcfd.py`), the snow blower
settings (`app/snowsettings.py`), and a dead end's and a pathway's mow settings (`app/mapwrite.py`
`write_deadend_params`, `write_pathway_params`). Under the map writer's lock, in this order:

1. the gate again (`app/writegate.py`, through the route's check); then the writer's own first refusal, if it has one
   (the feature still on a fresh map);
2. the record read fresh; a read that fails refuses the write, and so does the writer's own check of that read
   (a value the page showed that the robot no longer has, a record never saved, bad input);
3. a change that changes nothing sends nothing;
4. the record as read kept in the panel's version history, **before anything is sent**;
5. a robot backup, for the writers that make one first (snow settings, dead ends, pathways; not the global
   settings or the limits). If the gate refuses the send after it (the robot left the charger meanwhile), the result
   is a failure that names the refusal and carries `robot_backup`; a writer with no backup is refused with a 409, as
   nothing has been sent;
6. the save, then a read-back compared with what was sent. A read-back still showing the old record is read once
   more (a late reply can hand back the old record); if the robot still has the old record, the save is reported as
   not applied and nothing is sent back. A good save keeps its read-back as a version too (the limits' is the
   recorder's copy);
7. on any other mismatch, a second look showing neither the old record nor the save included, the previous record
   is sent back (`rollback=True`: by another route if the write's is gone) and read back. **The read-back decides**
   whether it was put back, not the robot's reply: one read matching the old record when the put-back's reply was
   good, **two** when that reply failed or timed out (a late reply could hand back a stale read), both matching.
   The result's `after` is the **last read-back**: the restored record when it could be read, otherwise the read
   that showed the mismatch, which is also in `rejected`.

Every outcome after the send is an event, `<x>_written`, `<x>_failed` or `<x>_unverified`. A pathway's good save
returns `undo`, the id of the version kept before it. Area mow settings (`app/areasettings.py`) and an area's delete
(`app/areadelete.py`) send more than one command and keep their own sequences. Plans (`write_plan`, `delete_plan`)
save a list and keep theirs, under the same rules: the plans as read kept (`plan_writes`) before a save or a delete,
a read-back still showing the old plan read once more and, if it still does, reported as not applied with nothing
sent back, an edit's put-back sent with `rollback=True` and judged by its read-backs as above, and the result's
`plans` the last read-back (`rejected` the one that showed the mismatch). A new plan that doesn't read back as sent
is not taken back: it is only reported, with `plans` as the read-back and no `rollback_ok`.

## Areas

### Save in place: `save_clean_area`

Payload = **the app's keys only**:

```
{id, name, algorithm_type, labels, leaf_piles, push_snow_dir, range, ref, slope_degrees, snowPiles, trimming_edges}
```

Do **not** send back the robot-computed keys (`area`, `mapping_module_type`, `mult_grid`, `humps`,
`area_max_low_cfd_dis`, `path_max_low_cfd_dis`, `first_finish`). The reply carries the stored record (18 keys).

- A rename in the app is exactly this, with the full range included: confirmation of the in-place edit.
- A reshape is the same command with a new `range`, converted through lat/lon onto the live area's `ref`.
  Counter-clockwise order is recommended (the edge-lap direction follows vertex order).
- Traps (from community projects): a bare record whose id is not an area's creates a NEW area;
  `{areas: [...]}` wrapping is acknowledged and ignored.
- `labels` are the app's head labels in app order (e.g. `[3]` = Lawn Mower, `[1]` = Snow Blower). **[static read]**
  (Yarbo app 3.19.10): 1 Snow Blower, 2 Blower, 3 Lawn Mower, 4 SAM (Smart Cover, offered on some robot bodies only),
  the robot's head numbers (`robot-states.md`).
- **Changing the labels** (which heads the area is for) is this same save with only `labels` changed: Map Studio's
  head toggles (op `labels`) put one or more of 1–4 in the robot's own record, and the map read back must show them
  (a read back without labels counts as a mismatch and is undone). The app's area page edits the same field. The
  undo's read-back must show the original heads again, or the undo is reported as not done.
  **Replayed on a robot** (a snow blower area `[1]`: the lawn mower added, then removed): both saves were read back
  and verified. After the first, the robot's map and its own area record (`read_all_clean_area`) both showed
  `[1, 3]`; after the second, `[1]` again, with the same points and `push_snow_dir`. The reply to `save_clean_area`
  carries no labels of its own; the map read back is what confirms them.

**What the other area keys mean** **[static read]** (Yarbo app 3.19.10):

- `snowPiles` are the snow-throwing direction lines drawn along the edge of an area, pathway or sidewalk: where the
  snow is thrown. Each line is at least 1 m long. The panel's map draws each one with two or more points as a line
  (in its own `ref`, else its feature's), in the order its points come; which side the snow goes to is not read.
- `leaf_piles` is the leaf-blowing direction: one line per area and one per pathway, at least 3 m long.
- `trimming_edges` are the trimmer's edge lines (areas, no-go zones, dead ends, path memory).
- All three are lists of `{range, ref, id}` and are saved by sending the whole area (`save_clean_area`) or pathway
  (`save_pathway`) again. Areas carry all three; pathways too; sidewalks `snowPiles` and `trimming_edges`; dead ends
  and no-go zones `trimming_edges` only.
- `push_snow_dir` is the plowing (push-snow) direction the user drags, in radians in (−π, π]. **9999 = not set**;
  the app's Redraw puts it back to 9999. 0.0 is a real direction.
- `slope_degrees` is a slope direction the user draws on the app's slope page, in degrees 0–360. **9999 = not set.**
  Whether the robot also writes it is not shown by the app's code.

**Safe procedure, as the panel implements it:** docked, no plan; read `get_map`, `read_all_clean_area` and the plans
and keep them locally; change only `range` and/or `name`; send one `save_clean_area` with the same id; verify the
reply id, the range within 5 cm, no new area, and pathway links unchanged; undo = send the original record back.

### Add: `save_clean_area` without an id

```
{algorithm_type: 0, labels: [], leaf_piles: [], name: "Area 1", push_snow_dir: 9999.0, range: [...],
 ref: {...}, slope_degrees: 9999.0, snowPiles: [], trimming_edges: []}
```

The app's full flow when an area is recorded by driving:

1. `set_combined_odom_path_state` (start/stop; `{state, type}`, states 0 → 3 → 1; type 0 = area, 1 = pathway),
   `lidar_extend`, the joystick (`cmd_vel`), `set_auto_mapping_state`. The robot streams the driven trail on
   `device/combined_odom_path`.
2. `save_clean_area` without id → the robot assigns one.
3. Only if the user presses Save on the settings page that opens: `save_mower_area_params {"id": <new>, ...}` with
   what that page shows (below). The app sends no settings with a new area by itself **[static read]** (app 3.20.2).
4. `lidar_extend {"state": 0}`, `save_clean_area` again **with** the new id and the same range,
   `set_auto_mapping_state {"state": 0, "dir": 1}`.

Steps 1 and 4's driving commands are how the app records an outline; they are not needed when the outline is drawn.
The panel does not offer adding areas (ADR 0021; the research is #310).

One recorded app session sent two saves a second apart: the driven section saved **over an existing area's id**, then
the whole edited yard saved as a new area. The result broke the plan that used the old area. Whether that was the
app's intended flow or an app bug is not known; the panel never replicates it.

### Delete: `del_clean_area {"id": N}`

Drops the area's mow settings, and the plans that use it: the app sends no plan change of its own and re-reads the
plans afterwards, so the robot drops them (**inferred**, app 3.20.2). The app's error table gives this command's −3 as "the current
plan is paused and cannot be deleted" **[static read]**; the robot's refusal hasn't been seen (−3 means something else
in other replies, such as `on_going_recharging`). Never use it as part of an edit.

The panel sends it only from **Delete area** in an area's card (`app/areadelete.py`, ADR 0021), never in a send:
`GET /api/areas/{id}/delete` says whether it may (`blocked`, with the plans and links in the way) and `POST` with the
name the page showed deletes it. That route needs a signed-in person (no API token, no MCP tool). Under the writer's
lock it reads the map, the area records and the plans fresh and refuses while a plan names the area, a pathway, dead
end or sidewalk links to it (`connectids`, else `start_id`/`end_id`), a no-go zone belongs to it (`area_id`) or a Map
Studio draft is open. Before the send it keeps a "prewrite" version, every area's mow settings (`area_params:all`)
and the robot backup. Afterwards another area's record or settings that
changed is put back (`save_clean_area`, `save_mower_area_params`), a plan that changed or went is saved again
(`save_plan`), and any other feature that changed is only reported. A settings copy kept for the deleted id is never
sent again (`area_deleted:{id}` versions, made as soon as the delete is sent unless the robot refuses it), because
the robot hands freed ids to the next feature of any kind. If the map can't be read back, the rest is still put back
and the result is "not confirmed".

### Area mow settings: `save_mower_area_params`

The full params record minus `clean_times_dis`, `current_blade_height`, `move2area_offset_count` (and
`mapping_module_type: null`). Reply `data: ""`. **Each settings save is followed by `save_clean_area` with the
unchanged area record**, then `upload_cloud_map_backup` and `read_all_clean_area`.

Fields: `id, gap, route_order, clean_times, buffer_dis, avoidance_level, auto_step_angle, sensor_switch,
m1pro_sensor_switch, mower_target_height_count, current_index, edge_circles, contract_dis, ngz_expand_dis,
mower_ngz_edge_sw, edge_area_first, en_trimmer, edge_direction_mode, edge_bypass_sw, move2area_offset_enable,
move2area_max_offset, move2area_step_offset, first_clean_params {blade_speed, blade_height, turn_type,
land_push_pod_place, route_angle, route_dis, plan_speed}, double_clean_params {same}, side_enable,
enable_clean_times_dis, parallel_offset_mode, parallel_angle_max, parallel_angle_min, enable_explore`.

What one recorded app session saved for a new area (the user pressed Save on its settings page, unchanged): `gap 0.40, route_order 1, clean_times 1, buffer_dis 0.0, avoidance_level 1,
auto_step_angle 10, sensor_switch 8, m1pro_sensor_switch 136, mower_target_height_count 5, edge_circles 2,
contract_dis 0.10, ngz_expand_dis 0.30, mower_ngz_edge_sw false, edge_area_first true, en_trimmer true,
edge_direction_mode 0, edge_bypass_sw true, move2area_offset_enable true, move2area_max_offset 2.0,
move2area_step_offset 0.10`, first pass `{blade_speed 80, blade_height 0, turn_type 1, route_angle 0,
plan_speed 0.7}`, second pass `{blade_height 0, turn_type 1, route_angle 90, plan_speed 0.5}`, `side_enable true`.

**Restore defaults** (#235): `del_mower_area_params {"id": N}` (and `del_mower_pathway_params {"id": N}` for a
pathway), 15 s reply, a non-zero `state` an error; no role gate. After an area's the app sends `read_clean_area {id}`
to refresh the area and closes the page; the settings are read again when it reopens **[static read]** (app 3.20.2).
The panel offers it for an area: gated and backed up like a save, then read back, done when the read is the robot's
defaults (id 0, as for an area never saved) on two reads in a row; a second read that shows other changes is put
back like any mismatch. A restore the robot answers with an error is not reported as done, even when the area reads as
its defaults. If the robot kept the area's own settings nothing changed; anything else puts the area's own back.
**Undo restore** saves the whole earlier record, and is done only when the area reads back under its own id again (its
values can equal the defaults). A failed save of an area that was on the defaults goes back with the restore, so the
area doesn't get a record of its own. **Undo of a save** names the copy the panel kept before that save, so a value
off today's height table (set under another mower head) can go back; no other off-table value is taken.

**Replayed on a robot** (a mower area on the robot's defaults, docked with the snow blower on, through the panel's
`PUT /api/areas/{id}/settings` and `POST .../settings/defaults`): one save changed obstacle avoidance, mowing height
and turn type together; it read back as sent with the area's own id, both sensor words' bits 2-3 moved with the
avoidance level and their other bits kept, and every other field as before. The save putting them back read back
as sent. Restore defaults then read back as id 0 with the robot's defaults, Undo restore gave the area its own
record again, and a second restore left it on the defaults as found. The panel's robot backup and the every-area
copy were made before each send. Not replayed: pathway settings, and Target height (`current_index`) on.

**Every area's settings before a write** (#235): the robot's one read of all areas (`read_all_area_params`) is a
debug command in app 3.20.2, so before any area settings save or restore the panel reads each area with
`read_mower_area_params` and keeps the set as one local version (`area_params:all`). An area that can't be read is
listed with the copy; only the area being written must read.

**What the panel sends with a change, as the app does** **[static read]**: a new obstacle avoidance mode moves the
area vision level (bits 2–3) of both `sensor_switch` and `m1pro_sensor_switch` with it and keeps their other bits
(the app's tables give whole values for each body; keeping the other bits is the panel's choice, so a boundary
setting is never reset). It refuses when the bits read don't match the level as the app pairs them. A new mowing
height sets `current_index` to 0 (Target height off), unless Target height is changed in the same save.

**Route pattern and Boundary obstacle avoidance** (#14) are shown and saved as two keys of the panel's own,
`route_pattern` (the app's index, 0–4) and `boundary_avoidance`, worked out from the robot's values as above and never
stored or sent as such. A new pattern sends the settings save (Checkerboard: step 90 and mode 2; Diamond: 60 and 2;
Parallel from a step and mode that would read back as one of those two: 0 and 0, what the app's rotation switch sends
when switched off, since the app's own Parallel leaves them and the robot would read the same pattern again, except that an Undo, back
to any pattern, puts back the step and mode kept before the save it undoes when they read as that pattern; Spiral
and Adaptive: as read), then the area's record with the new `algorithm_type`; the panel reads both back, and a
mismatch puts both back. Spiral is refused with U-Turn and U-Turn with Spiral (on the values being saved, as the app
does), and so is a route angle change in the same save as Spiral (the app puts the angles back as read), except an
Undo sending back the angle kept before the save it undoes. The page reads the pattern from the area's own record,
not the map the panel holds, which can be older after a pattern was put back. A pattern
the app doesn't list (`algorithm_type` other than 0, 1, 4) leaves the row read only. Boundary avoidance uses the
mower head as the heights do (the head on the robot, else the last mower head seen mowing) and is read only without
one; on the Mower Pro a new avoidance level with it on moves bits 6–7 too, and an Undo of either puts bits 6–7 back
as they were before the save. The two drawings in Map Studio are the
panel's own; what the lanes look like on the ground (the step turning them between mows, Adaptive, the boundary
laps) is **inferred** from the app's wording.

### App setting ↔ robot field

Matched by changing one setting in the app per save.

| App (section) | Robot field | Status |
|---|---|---|
| Moving Speed: Slowest/Slow/Medium/Fast/Fastest | `first_clean_params.plan_speed` (m/s); Fastest = 0.7, default 0.5 | 0.7 matched; levels 0.3/0.4/0.5/0.6/0.7 **[static read]** |
| Route Angle | `first_clean_params.route_angle` (degrees) | matched |
| Turning Mode: Smart Turn / U-Turn / Zero Turn / Curve Turn | `turn_type`: 1 = Smart Turn | 1 matched; rest below **[static read]** |
| Obstacle Avoidance Mode | `avoidance_level`: 1 = Moderate bypass | 1 matched; 0, 2 below **[static read]** |
| Perimeter Direction: Follow Original Path / CCW / CW | `edge_direction_mode`: 0 / 1 / 2 | 0 matched; 1, 2 **[static read]** |
| Overlap 0/4/8 in | `gap` = 0.5 m − overlap (8 in → 0.30; default 0.40) | matched (0.5 inferred); tiers below |
| Transit Path Offset, Range 0–78.7 in, Step 3.9–19.7 in | `move2area_offset_enable`, `move2area_max_offset` (m), `move2area_step_offset` (m) | matched |
| No-Go Zone Edges | `mower_ngz_edge_sw` | matched |
| Perimeter Mowing Laps 2/3/4 | `edge_circles` | matched |
| Perimeter Buffer 0–16 in | `contract_dis` (m) | matched |
| NGZ Buffer 0–16 in | `ngz_expand_dis` (m) | matched |
| Labels | area record `labels` | matched |
| Mowing Order (Boundary first) | `edge_area_first` | probable |
| Perimeter First / NGZ Edge First | `route_order` | probable |
| Extend Area Boundary 0–3.3 ft | `buffer_dis` | probable |
| Mowing Height (in) | `first_clean_params.blade_height` = the deck lift position, not mm | 25 matched; tables below **[static read]** |
| Module Gap: Loose/Medium/Tight | `first_clean_params.land_push_pod_place`: 50 / 30 / 10 | 50 and 30 seen; table **[static read]** |
| Route Pattern: Parallel/Spiral/Checkerboard/Diamond/Adaptive | the area record's `algorithm_type`, with `auto_step_angle` and `parallel_offset_mode` | **[static read]**, below |
| Boundary Obstacle Avoidance | Mower Pro: bits 4–7 of `m1pro_sensor_switch`; other heads: `edge_bypass_sw` | **[static read]**, below |
| Target Height (max → mowing height over 5 mows) | `current_index`: 1 on, 0 off | **[static read]** |
| Perimeter Mowing (laps on/off) | `side_enable` | **[static read]** |
| Path Offset (shifts the second pass) | `enable_clean_times_dis` | **[static read]**; not built |

What the app's settings screens send **[static read]** (Yarbo app 3.19.10):

- **`turn_type`** on an area: 0 Zero turn, 1 the option the app keys `THREE_POINT_TURN` (its display text is not in
  the app's code; the capture showed 1 as Smart Turn), 2 U-turn, 3 Curve turn. A pathway offers Smart turn (1) and
  Zero turn (0).
- **`plan_speed`**: the five levels are 0.3, 0.4, 0.5, 0.6 and 0.7 m/s. A second table, used by one robot body's
  plan-speed card, stops the top level at 0.65 for mower and blower areas.
- **Overlap (`gap`, metres)**: four tiers, Efficient 0.45 ("no overlap"), Standard 0.40 (the default, "approx. 1–2
  in"), Thorough 0.35 ("3–4 in") and Intensive 0.30 ("5–6 in"). The values sent agree with the captures (0.40 by
  default, 0.30 for the most overlap), and the captured 8 in → 0.30 fits 0.5 m − overlap exactly; only the inch
  labels differ, perhaps because an earlier app version showed 0/4/8 in. 3.19.10's labels fit about 0.45 m − overlap.
- **`sensor_switch`** (area) is a bit field: bits 0–1 area ultrasonic, bits 2–3 area vision level, bits 4–5 edge
  ultrasonic, bits 6–7 edge (boundary) vision level. On the Mower Pro the same bits are in `m1pro_sensor_switch`.
  A vision level is 1 Gentle contact, 2 Moderate bypass or 3 Sensitive bypass. The captured defaults fit: 8 is area
  vision 2 (Moderate), and `m1pro_sensor_switch` 136 is area and edge vision 2. On a pathway, bit 0 is the front
  ultrasonic, which is the captured 10/11 off/on pair.
- **`avoidance_level`**, derived from the app's level → `sensor_switch` tables (mower 0 → 12, 1 → 8, 2 → 4; Mower
  Pro 13, 9, 5): 0 Sensitive bypass, 1 Moderate bypass, 2 Gentle contact. This numbering is not `by_pass_level`'s
  (No-vision zones, below).
- **Perimeter direction** (`edge_direction_mode`): the option's index as is, 0 Follow Original Path, 1
  Counterclockwise, 2 Clockwise. With a trimmer fitted the app sets 1 when it reads and saves (app 3.20.2).
- **Target Height** is a switch the app writes to `current_index`: 1 on, 0 off. Changing the mowing height sets it to
  0. The app's text has the height start at 4 in and step down over 5 mows; `mower_target_height_count` has no
  control and is only sent back as read (probably the robot's count: **inferred**) (app 3.20.2).
- **Module Gap**: `land_push_pod_place` Loose 50, Medium 30, Tight 10, in an area's `first_clean_params` and in a
  pathway's own record (app 3.20.2).
- **Route Pattern** is saved on the area's own record as `algorithm_type` (through `save_clean_area`): Parallel 0,
  Spiral 1, Adaptive 4. Checkerboard and Diamond send `algorithm_type` 0 with `auto_step_angle` 90 or 60 and
  `parallel_offset_mode` 2; picking Parallel leaves those two as they were, so Parallel and Checkerboard can't be
  told apart from the robot's values alone. Spiral also puts back both passes' `route_angle` and `auto_step_angle`
  from the last read, and is refused while the turning mode is U-turn ("Cannot switch to Spiral pattern while in
  U-Turn mode"). `auto_step_angle` is the app's Route Rotation Degree slider; any non-zero value also sets
  `parallel_offset_mode` 2. No head or firmware gate on the list; `route_order` is only sent back as read. Reading
  it back, the app takes `algorithm_type` 1 or 4 as Spiral or Adaptive, and 0 as Checkerboard with step 90 and mode
  2, Diamond with 60 and 2, else Parallel. The rotation slider shows only on Parallel with `parallel_offset_mode` other
  than 1 (10–170°); its switch off sends step 0 and mode 0 (app 3.20.2). The app saves the settings first, then the
  area record with the new `algorithm_type`.
- **Perimeter Mowing**: `side_enable` is the switch for the boundary laps; `edge_circles` the number (2, 3 or 4).
  `enable_clean_times_dis` is the app's **Path Offset** switch, which shifts the second pass, not Target Height.
  `slope_compensate_switch` is the Work Preferences page's **Adaptive Slope** (global settings), only sent back as
  read on an area (app 3.20.2).
- **Which height table**: the Mower Pro's when the head on the robot is the Mower Pro (`head_type` 5), the other
  otherwise; the body plays no part (app 3.20.2). The app looks only at the head on the robot, so with the snow
  blower on it would show the other table. The panel uses the head on the robot when it is a mower, else the mower
  head of its latest mowing run, else keeps the height read only.
- **Boundary Obstacle Avoidance** depends on the head on the robot (app 3.20.2). With the Mower Pro (`head_type` 5)
  the switch reads bit 4 of `m1pro_sensor_switch` (edge ultrasonic). Switching it on sets bits 4 and 5 and, when the
  area vision level (bits 2–3) is above 0, copies that level into bits 6–7; switching it off clears bits 4 and 5 and
  leaves 6–7 alone. With any other head the switch is `edge_bypass_sw` (absent = off) and the sensor bits are not
  touched. That explains the area the app showed off with 139: bit 4 is 0, whatever bits 6–7 hold. With the switch
  on, the app's avoidance-level sheet also writes the level into bits 6–7.
- **`blade_height`** is the deck lift position, 0–100: 100 is the lowest cut and 0 is listed as 4.0 in, the top
  of the scale (whether the robot treats 0 as a separate "up" position is not shown). The app has one table per
  mower, in 0.1 in steps:
  - Mower Pro, 0.8 to 4.0 in: 100, 97, 94, 91, 88, 85, 82, 79, 76, 73, 70, 67, 64, 61, 58, 55, 52, 49, 46, 43, 40,
    37, 34, 31, 28, 25, 22, 19, 14, 10, 6, 3, 0. The captured 25 = 3.3 in is on this table.
  - Other mower heads, 1.2 to 4.0 in: 100, 95, 92, 88, 85, 81, 78, 74, 70, 67, 63, 60, 56, 53, 49, 45, 42, 38, 35,
    31, 28, 24, 20, 17, 13, 10, 6, 3, 0.
  - Each height also has a range of lift positions (Mower Pro 3.3 in = 22–25), which the app uses to turn a
    measured `lift_motor_place` back into a height. The app warns below 2.7 in.

**Mowing height:** `blade_height` matches the deck's `mower_head_info01.lift_motor_place` while mowing (50 when
parked or in transit). Known pairs: 25 = 3.3 in, and 0 = blades up / 4.0 in on pathways. The panel offers the app's
table for the mower head and only its positions; a pathway's page uses the same row, so the same table (app 3.20.2).
A pathway's `blade_speed` has no control in any of the app's settings pages; it is only sent back as read. Yarbo's
published cutting range is 0.8–4.0 in (20–102 mm); the SDK's `mower_target_cmd` takes 20–100 mm. Yarbo advises not
cutting below 2.7 in.

### Snow blower area settings: `save_area_params` (#131)

What the official app's snow blower area settings page reads and saves. **[static read]** (Yarbo app 3.19.7; 3.19.10
was not read for this, so check a later app before relying on a value). Nothing was run or sent, except in the
bullet marked Captured. It adds to the
captured `read_area_params` / `save_area_params` payloads in #131. The app's small integers follow the doubling rule
described under the patrol line's `head_type` (Not yet known, below).

- **Which commands.** The page reads with `read_area_params {id}` and saves with `save_area_params`. The pairs
  `read_blower_area_params` / `save_blower_area_params` belong to the Blower head's (leaf blower) page, not this one.
  A third pair, `read_ps_area_params` / `save_ps_area_params`, belongs to a separate push-snow (plowing) area manager.
- **What the save sends.** The app builds the record from its own model of the reply, not by echoing the reply:
  - always `id`, `gap`, `clean_times`;
  - when the read had them, `first_clean_params`, `double_clean_params`, `edge_circles`, `route_offset_enable`,
    `edge_direction_mode`, `contract_dis`, `mapping_module_type` and the patrol keys (`patrol_level`,
    `patrol_turn_mode`, `patrol_custom_push_freq`, `patrol_ped_or_ani`, `custom_app_title`, `patrol_photo`,
    `single_alert_or_five_sec`, `detected_abnormal_push_options`, `turning_mode`);
  - each pass has `roller_speed`, `chute_0_angle`, `chute_180_angle`, `pitch_0_angle`, `pitch_45_angle`,
    `land_push_pod_place`, `plan_speed` and `heavy_snow_mode`, plus `obs_avoid` only when the read had it.
- **`rotate_push_pod_place` is never sent.** It is not in the snow blower page's model; only the push-snow model knows
  the key. That fits the captured save leaving it out of both passes. A read after such a save still had it
  (Captured, below), but that area had never been saved, so whether the robot keeps a stored value or falls back to
  its default is not shown.
- **The `id` sent is the area's id from the map**, not the one in the reply, which matters for the capture's "read
  for id 1, reply says id 0" case. If the area itself changed on the same screen, the app also saves the area.
  **Inferred**: that routine's command was not traced; the capture shows `save_clean_area` right after.
- **Captured: the app saves on opening.** In the docked capture (`protocol.md`, app 3.20.2) opening a snow area's,
  a pathway's and a sidewalk's settings and backing out with nothing changed sent `save_area_params`,
  `save_pathway_params` and `save_sidewalk_params`, with the values as read. Each answered state 0 with empty
  `data` (the area save with "Area settings saved successfully."). The area read id 0 before and its own id after,
  so id 0 means nobody has opened that feature's settings in the app, not that its settings were never chosen.
  - The area save sends `id` (the map's), `gap`, `clean_times`, `contract_dis` and both passes, and leaves out
    `rotate_push_pod_place`, as the static read says. The read after the save still had the key.
  - The pathway save sends the record's pass keys, `obs_avoid` and `id`, adds `heavy_snow_mode: null`, and leaves out
    `rotate_push_pod_place` and `sensor_switch`.
  - The sidewalk save sends `id`, `clean_times`, the patrol keys, `turning_mode` and both passes, adds `gap: 0.0`
    (the read has no `gap`) and `heavy_snow_mode: null` in each pass, and leaves out `tow_length`, `tow_width` and
    `rotate_push_pod_place`.
- **The pathway page.** A screenshot of the app's Pathway Settings with the snow blower attached (app version
  not noted) shows Moving Speed, Auger Speed Mode, Auger Minimum Height, Deflector Angle and an **Obstacle
  Avoidance (Beta)** switch, to detect obstacles on the path as it works: **inferred** to be the record's `obs_avoid`
  (no toggle was captured). It has no Cleaning Mode, Overlap or Work Twice. A static read of app 3.20.2
  had said the switch was gone and Moving Speed hidden; the page calls its controls through the dispatch table, which
  the decompile does not resolve, so a static read can't say which controls a page shows.

Per pass (the Work Twice box repeats the same controls for `double_clean_params`):

- `roller_speed` is the **Auger Speed Mode** (Quiet, Balanced, Power, Turbo). First pass on the body the app calls
  EssentialCore: 1600, 1700, 1800, 1900. First pass on other bodies: 1250, 1400, 1600, 1800. Second pass on any body:
  1300, 1600, 1800, 1900. On opening, the app highlights the option within 50 of the stored value. The app shows no
  unit; **inferred** rpm. **[static read]** (app 3.20.2): the first-pass table is picked by whether the robot's body,
  worked out from its serial (`protocol.md`, "The robot's body from its serial"), is EssentialCore.
- `land_push_pod_place` is the **Auger Minimum Height** slider (High and Low ends), 10 to 64, a push-rod position. A
  larger number is a lower auger: 10 shows 5.1 cm (about 2.0 in), 60 shows 0.35 cm, 64 shows 0. The height table runs
  6.1 cm at 0 down by about 0.1 cm per step to 0.0 cm at 64. Its keys are stored doubled in the app, and halved they
  are exactly 0 to 64 with no gaps, which supports the doubling rule.
- `pitch_0_angle` and `pitch_45_angle` are the **Deflector Angle**, a two-handle slider. `pitch_0_angle` is the upper
  end (the app's max snow distance), `pitch_45_angle` the lower. Each runs 0 to 42, or 0 to 55 on a body the app calls
  "Snow24". The title shows 71 minus the value (50 minus it for Snow24) in degrees: by the formulas the captured
  42 / 10 would read 29° to 61°, or 8° to 40° on Snow24. Observed (app 3.20.2): a maintainer's robot, which the serial
  rule reads as EssentialCore, shows that 8° to 40°, the 50-minus formula. Which body is Snow24 can't be read: the
  code that sets the page's flag is not in the static read (**inferred**: compiled to the same code as another
  function and listed under that one). **Inferred** EssentialCore: the app's general "is24" check is EssentialCore,
  and the observation above fits it. Not UniversalBody (**inferred**: the app's "is23"). The leaf
  blower page's own "24" check counts EssentialCore and the three Y40 bodies, so Snow24 may take in the Y40 bodies
  too; that is not settled.
- `chute_0_angle` and `chute_180_angle` have no control on this page and are sent back as read; **inferred** degrees.
- `heavy_snow_mode` is the **Cleaning Mode**: Thin Snow (under 2 in) is false, Heavy Snow (over 2 in) true.
- `plan_speed` is the **Moving Speed**, the five levels above (the capture's 0.4 is Slow). The Y40Series body shows a
  slider instead; its range was not traced.
- `obs_avoid` has no control on this page; it is sent only if the read had it.

Top-level fields:

- `gap` is the **Overlap**, three options, sent as 0.6 minus the overlap, with overlap 0, 0.15 or 0.30 m, so `gap`
  0.60, 0.45 or 0.30. The captured 0.3 is the most overlap. A push-snow area uses overlaps 0, 0.2 and 0.4. These are
  not the mower tiers above.
- `clean_times` is **Work Twice**: 1 or 2. Turning it on starts the second-pass editor from the stored
  `double_clean_params`.
- `route_offset_enable` is the **Offset** switch in the Work Twice box: the second pass is shifted by half the gap.
- `edge_circles`, `edge_direction_mode`, `contract_dis`, `mapping_module_type` and the patrol keys were not traced and
  are sent back when present.

**The two sliders send live motor commands.** Releasing Auger Minimum Height pauses a running plan, takes the
controller (**inferred** to be only when needed) and sends `push_rod_target {"push_rod_target": <value>}`, which moves
the auger. Releasing Deflector Angle does the same with `chute_streeing_engine_cmd {"angle": <value>}` (the app's
spelling), which moves the deflector. These are motor commands like `cmd_roller`; the panel must not send them. The
settings themselves are only the `save_area_params` record.

**The reads, as the panel uses them** **[static read]** (Yarbo app 3.19.10, the command table): the same record is read
for a snow blower area with `read_area_params {id}`, for a pathway with `read_pathway_params {id}` and for a sidewalk
(and the Smart Cover's patrol line) with `read_sidewalk_params {id}`; each waits 15 s for its `data_feedback`. The
plower's areas use `read_ps_area_params`, which the panel doesn't send. Map Studio's Snow tab
(`GET /api/snow-settings/{kind}/{id}`, `app/snowsettings.py`) sends one of the three, one at a time, only for an area
labelled for the snow blower (1), a sidewalk of `head_type` 1, or a pathway, and shows the record (saving it is the
next section). The
`read_area_params` answer in the #131 capture (firmware 3.14.11, through the robot's own broker) has the record itself
as `data`, with its `id` (0 for a read of id 1: the defaults); the pathway pair is in the same capture, and all
three replies are in a later docked capture (`protocol.md`). So the panel also takes `data` as JSON text or wrapped
once more, accepts the id asked for or 0, refuses another id, no id or a `state` other than 0, and shows a missing
key as "—". As for
dead ends, an id-0 answer can't say which feature it is for: while a read of the same command timed out in the last
60 s, an answer for another id is dropped and the read asked again. The robot's body comes from its serial
(`app/robotbody.py`, `protocol.md`); only its name is in the answer. The Auger speed mode is named from the body's
first-pass table, or, with the body not known, when one mode, on any of the tables that apply, is within 50 of the
stored value (the second pass has one table). The deflector shows the stored number and the app's degrees on the row
itself (a tooltip can't be read on a touch screen): 50 − value on EssentialCore, 71 − value on UniversalBody, and
both ("on some robots") on any other body or one not known. The auger height is the table above, interpolated
between 0, 10, 60 and 64.

### Snow blower settings: the saves (#131)

**[static read]** (Yarbo app 3.20.2) unless marked otherwise; it agrees with the docked capture above.

**Replayed on a robot** (one snow blower area, one pathway and one sidewalk, docked: Moving speed changed, then put
back, through the panel's save, `PUT /api/snow-settings`): every save answered state 0 and read back as sent, every
other field as before, and each put-back restored the first read in full. The panel's robot backup was made before
each send. The keys the save leaves out (`rotate_push_pod_place`, a pathway's `sensor_switch`, a sidewalk's
`tow_length` and `tow_width`) read the same after every save. They held the same value on all three features, likely
the robot's default, so this does not show whether the robot keeps a stored value or resets it to its default (still
open, below).

- **Commands.** An area saves with `save_area_params`, a pathway with `save_pathway_params`, a sidewalk with
  `save_sidewalk_params`. Each waits 15 s for its `data_feedback` and treats a `state` other than 0 as failed. The
  area and pathway saves check the account's role first; the sidewalk save doesn't.
- **A pass, as sent.** Always `roller_speed`, `chute_0_angle`, `chute_180_angle`, `pitch_0_angle`, `pitch_45_angle`,
  `land_push_pod_place` (integers), `plan_speed` and `heavy_snow_mode`; `obs_avoid` only when it is not null.
- **Nulls and missing keys.** The app's model turns a key that is present but null into its default (an integer 0,
  `plan_speed` 0.0, `heavy_snow_mode` and `obs_avoid` false), and leaves a key the read lacks as null. That is where
  the capture's `heavy_snow_mode: null` on a pathway's and a sidewalk's save comes from. `rotate_push_pod_place` is not
  in the model, so it is never sent; nor are a pathway's `sensor_switch` and a sidewalk's `tow_length` and
  `tow_width`.
- **The record around the passes** (area and sidewalk): always `id`, `gap` (0.0 when the read has none, hence the
  sidewalk's `gap: 0.0`) and `clean_times`; the patrol keys, `custom_app_title`, `patrol_photo`,
  `single_alert_or_five_sec`, `detected_abnormal_push_options`, `turning_mode`, `contract_dis`, both passes,
  `edge_direction_mode`, `mapping_module_type`, `route_offset_enable` and `edge_circles` only when not null.
- **A pathway** sends its one flat pass with `id` added. Its Auger Minimum Height writes `land_push_pod_place`, its
  Deflector Angle writes `pitch_45_angle` (the lower end) and `pitch_0_angle` (the upper), and its Auger Speed Mode
  writes `roller_speed`, as on an area's page.
- **The id.** The app reads with the map feature's id and saves with that id, never the reply's, and doesn't check
  the reply's id: after an id-0 read (the robot's defaults) it saves the defaults under the feature's id.
- **No follow-up.** The area page also sends `save_clean_area` (and then `read_all_clean_area`) only when the area
  itself changed on the page: its algorithm, slope or labels. The panel's Snow tab changes none of them, so it sends
  neither, and no cloud map backup.
- **Restore defaults.** The app's "restore defaults" sends `del_area_params`, `del_pathway_params` or
  `del_sidewalk_params` `{id}`. The panel doesn't send them.
- **Work twice.** Turning it on copies the stored second pass into the editor; a save with `clean_times` 2 carries
  the edited copy. `double_clean_params` is sent whenever the read had it, whatever `clean_times` is.
- **Ranges.** The deflector's two handles keep 0 ≤ `pitch_45_angle` ≤ `pitch_0_angle` ≤ 42 (55 on Snow24); the auger
  minimum height runs 10 to 64; `plan_speed` is one of the five levels 0.3 to 0.7; `gap` 0.6, 0.45 or 0.3;
  `clean_times` 1 or 2; `roller_speed` one of the tables above.

**The panel's save** (`PUT /api/snow-settings/{kind}/{id}` with `{"changes": {"<key>": value}}`, `app/snowsettings.py`
`write`). A key is a top-level field (`gap`) or `<pass>.<field>` (`first_clean_params.roller_speed`); a pathway's are
the bare field names. Gated like the area and pathway mow settings (map writing on, on the charger, no plan running);
closed to API tokens and MCP. Under the map writer's lock it checks the gate again, reads the map fresh (the feature
must still be the snow blower's), reads the settings, builds the save as the app's model does from that read plus the
changes, saves a version, makes the robot backup, sends, reads back and compares every field.

- **What it edits.** A pathway's Moving speed, Auger speed mode, Auger minimum height and deflector ends. An area's and
  a sidewalk's the same per pass (the second only with Work twice on), Cleaning mode when the read holds a true or
  false, and Work twice; an area's also Overlap and, with Work twice on, Offset. The chute angles, `obs_avoid` (its
  switch is **inferred**), `turning_mode`, `edge_circles` and the patrol keys are sent back as read, as is a deflector
  end or auger height stored outside the ranges below (a Snow24 deflector above 42).
- **What it refuses**, before anything is sent: an id-0 read (the app would save the defaults; the panel asks the
  owner to open the settings once in the app instead), a read lacking a key the save needs or holding a key the panel
  doesn't know (a save would drop it), a value outside the ranges above, a deflector lower end above its upper end,
  and a second-pass change with Work twice off.
- **The robot's body** (`app/robotbody.py`, from the serial; only its name reaches the page). A first pass's
  `roller_speed` takes its body's table when the body is known, and any value of both first-pass tables when it
  isn't (**inferred** to be safe: each is a value the app sends on some body). A pathway's takes either table's
  values whatever the body, since which table the app's pathway page uses is not known; a second pass, its own table.
  The deflector keeps to 42 on every body, EssentialCore included: the 55 is the body the app calls Snow24, which is
  only **inferred** to be EssentialCore (above), and 42 is inside the slider's range whichever body it is.
- **The check.** A changed field must read back as sent; another field as before, or as the save sent it (a null the
  model turned into its default; a key the read lacked and the save sent as null may also come back as that
  default). The id must be the feature's own: id 0 after a save means the robot didn't keep it. A read-back that is
  still the old record is read once more (a late reply); if it still is, the save is reported as not applied and
  nothing is sent back. Any other mismatch sends the old record back (built the same way) and reads again (the one
  write sequence above); a key the robot reset that the app's model leaves out can't be put back, and is reported as
  not restored. Events:
  `snow_settings_written`, `snow_settings_failed`, `snow_settings_unverified`.

Still open for #131: the units of `roller_speed` and the angles; whether Snow24 is EssentialCore and also takes in the
Y40 bodies (and so whether the deflector may reach 55); which table the pathway page's Auger speed mode uses; the values
of `turning_mode`; what the robot does with a save that leaves out `rotate_push_pod_place`, `sensor_switch` or
`tow_length` and `tow_width` (they read the same after every replayed save, but only ever holding what looks like the
default, so keeping and resetting look alike); and whether a partial save merges or replaces (next section). Settling
the first needs a feature whose left-out key holds a value other than the default.

### Dead-reckoning limits (#51)

**[static read]** (Yarbo app 3.19.7; checked against 3.20.2: the same keys, a whole-record save, 15 s replies, the
three 0–100 m sliders in steps of one display unit, and the save role-gated like the other settings saves). The
reply keys and default distances of `read_low_cfd_config` are in `protocol.md`. The app has no restore for them.

**What the panel does** (Robot → Settings → Driving without RTK): it reads the record fresh, changes only the three
distances (0–100 m), sends the whole record back with `save_low_cfd_config` as the app does (the per-area table as
read, left out when empty), reads it back and compares every key and the per-area table (an empty table and none
count as the same), and on a mismatch sends the earlier record back (the one write sequence above: limits the robot
did not take at all are reported as not applied, with nothing sent back). The page sends
the values it showed for the distances it changes; if the robot's differ by then (set in the app meanwhile), the save
is refused.
The two switches are shown, not changed. It does not send the per-area `save_area_params` (the open risk below).
Gated like the settings saves (map writing on, docked, no plan).

**Replayed on a robot** (docked, through `PUT /api/low-cfd`): the drawing distance raised by one metre, then put
back. Each save read back as sent, with the other distances, both switches and the non-empty per-area table as
before. The per-area `save_area_params` was not sent, so the open risk below stands.

- **Where the app sets them.** A "PPVS (Beta)" screen under Yarbo Lab in the device settings (PPVS is the app's
  Precise Positioning Vision System), and a per-area page reached from it. That is why #51 found no setting next to
  the area mow settings. Whether Yarbo Lab is hidden on some accounts or robots was not checked.
- **Labels.** `area_max_low_cfd_dis` In-Area Travel Distance (without GPS, inside the working area);
  `path_max_low_cfd_dis` Boundary Travel Distance (along the boundary); `draw_path_max_low_cfd_dis` Drawing Max Travel
  Distance (during mapping); `use_global_low_cfd_dis` Global Apply (a change on the Area Settings page applies to
  every area in the current map); `enable_advanced_fusion` the PPVS (Beta) switch.
- **`save_low_cfd_config`** takes one object with whichever the screen holds: `use_global_low_cfd_dis`,
  `enable_advanced_fusion`, the three distances (metres) and `area_low_cfd_configs`. That table is the per-area list as
  last read, keyed by the area id as a string, each entry `{area, area_max_low_cfd_dis, path_max_low_cfd_dis, name}`;
  it is sent whole and left out when empty. It is a whole-config save shaped like the read's reply. It pairs with
  `read_low_cfd_config`, sent with no parameters, which the screen loads from.
- **Per area**, the page saves with `save_area_params {"path_max_low_cfd_dis": <m>, "area_max_low_cfd_dis": <m>,
  "id": <area id>}`: the snow area command above with only these keys, and nothing is sent if neither value is set.
  With Global Apply on, the app sends one such save per area of the current map and updates its table to match. So
  both exist: global values in `save_low_cfd_config`, per-area values in `save_area_params`. What the robot does with
  `use_global_low_cfd_dis` is **inferred** from its label only.
- **Range.** Each distance is a slider from 0 to 100 m, shown in m or ft by the unit setting. Before the first read
  the screen starts at Boundary 10 m, In-Area 50 m and Drawing 5 m, the robot's reported defaults.
- **Open risk: a partial `save_area_params` may merge or replace.** A replace would drop a snow area's settings
  (above) or a mower area's. The test-object replay must read the area back before and after (`read_area_params`, and
  `read_mower_area_params` for a mower area) as well as `read_low_cfd_config`, and put the old record back on a change.
  The docked capture does not settle it: the keys its saves left out had never been saved. The test needs a left-out
  key holding a value other than the default.
- **Not settled.** Whether the robot accepts `save_low_cfd_config` over the cloud and keeps each key; which of
  `area_low_cfd_configs` and the per-area save wins if they disagree.

## No-go zones

| Command | Payload |
|---|---|
| `save_nogozone` | `{range, ref, name, type: 0, enable: true, trimming_edges: []}`. No id: the robot assigns it |
| `del_nogozone` | `{"id": N}` |

Changing an existing zone's shape in place is not captured; the panel sends add-new then delete-old (nothing refers
to a no-go zone's id).

## Pathways

| Command | Payload |
|---|---|
| `save_pathway` | `{range, ref, name, connectids: [], snowPiles: [], leaf_piles: [], trimming_edges: []}`. No id, no `start_id`/`end_id`: the robot assigns and computes them |
| `save_mower_pathway_params` | Sent right after `save_pathway`, for the new id (below) |
| `save_pathway_params` | A replaced pathway's snow blower settings, sent next for the new id when the old one's were ever saved (`read_pathway_params` answers its own id, not 0): the record as read, in the save shape of "Snow blower settings: the saves", read back field by field (also after an undo puts the old pathway back). The keys the app's save leaves out (`rotate_push_pod_place`, `sensor_switch`) are not carried: the new pathway has the robot's own values for them. A read that fails or a record with fields the panel doesn't know refuses the send before anything goes out, for a plain pathway delete too (the undo needs them). **Off until replayed** (below) |
| `del_pathway` | `{"id": N}` |

`save_mower_pathway_params` fields: `id, blade_speed (80), blade_height (0), turn_type (0), land_push_pod_place (50),
route_angle, route_dis, offset_enable, en_blade, plan_speed (0.5), pathway_obs_perception_sw, sensor_switch,
en_trimmer, offset_range ([-0.5, 0.5]), offset_step (0.1)`.

- `en_blade` is the blades switch; `plan_speed` the speed (m/s).
- Obstacle sensing off/on pairs with `sensor_switch` 10/11.
- `offset_enable`, `offset_range` and `offset_step` are the transit path offset in metres. The app's Range Offset
  slider runs ±1.0 m (−39.4 to 39.4 in) and Step Offset 0.1–0.5 m (3.9–19.7 in). A read-only `current_offset`
  moves to the start of the range when the offset is switched on.
- `blade_height` and `blade_speed` are not yet matched to the app (one save with blades on carried `blade_height` 3).
- **Links** **[static read]** (Yarbo app 3.19.10): the app takes a pathway's or dead end's links from `connectids`
  when the record has them, else from `start_id` then `end_id`, leaving out 0: **`start_id`/`end_id` 0 = not
  connected**. Whether it also leaves out −1 is not shown. The app never writes `start_id` or `end_id`.
- Map Studio's pathway settings save with `save_mower_pathway_params` through the one write sequence above.

### Carrying a pathway's snow settings

`save_pathway_params` is proved on a robot for a pathway that already exists ("Snow blower settings: the saves"), not
for one the same send has just created. Until a replay is recorded here, the carry is off (`mapwrite.SNOW_CARRY_PROVED`
is False; tests/test_pathway_snow_carry.py keeps the two in step):

- a send that would replace a pathway whose snow settings were ever saved is refused before anything goes out, since
  they would go back to the robot's defaults; a pathway still on the defaults (read id 0) is replaced as before;
- a plain pathway delete reads no snow settings, and an undo that puts a pathway back carries none (as before the
  carry existed).

The replay that lifts it: on a test pathway, docked, save snow settings that differ from the defaults, change its
shape in Map Studio with the carry on, and read the new pathway's settings back; then record it here in the usual
replay line, in bold like the others, and set `SNOW_CARRY_PROVED` to True.

Settle these too before turning it on (raised in review; the gate makes them moot while off):

- A defaults reply (id 0) names no pathway, so a defaults reply to a Yarbo app read at the same moment could be
  taken for this pathway's, and the carry would skip it.
- The record is read before the send; the Yarbo app could save new snow settings to the pathway in between, and the
  carry would copy the older ones.
- An undo that can't put the pathway back leaves its snow settings only in the control log's audit of the save that
  was tried; nothing keeps them for a later put-back.

## Dead ends

| Command | Payload |
|---|---|
| `save_deadend` | `{connectids: [], name, range, ref, trimming_edges: []}`: the same shape as `save_pathway` |
| `save_deadend_params` | The pathway params without the offset fields: `{blade_speed, blade_height, turn_type, land_push_pod_place, route_angle, route_dis, en_blade, plan_speed, sensor_switch, en_trimmer, id}` |
| `read_deadend_params` | `{"id": N}`; an answer with id 0 = never configured (robot defaults) |
| `del_deadend` | `{"id": N}` |

Reshape in place is not captured; the panel sends add-new then delete-old and carries the settings over.
Map Studio's dead end settings save with `save_deadend_params` through the one write sequence above.

## Sidewalks

**[static read]** (Yarbo app 3.19.10; `save_sidewalk` unchanged in 3.20.2), #16. Sidewalks, patrol lines and path
memory are one record kind, told apart by the record's own `head_type`: **1 sidewalk, 4 patrol line, 99 path
memory**. All three commands wait 15 s for their `data_feedback`.

| Command | Payload |
|---|---|
| `save_sidewalk` (create) | `{range, ref, name, snowPiles, trimming_edges, head_type}`: no `id`, no `connectids`; the robot assigns the id |
| `save_sidewalk` (edit) | `{id, name, connectids, ref, snowPiles, trimming_edges, range, head_type}`: the record's own id and links, changed in place |
| `del_sidewalk` | `{"id": N}` |
| `del_all_sidewalk` | `{}`: deletes every one. **Never sent by the panel** (not in `mapwrite.WRITE_COMMANDS`) |

A third-party record (firmware 3.14.11, a LAN broker, not a capture of the app; **unverified** on current firmware)
shows a create without an id answered with the stored record: the robot adds `id`, `start_id`, `end_id`,
`connectd_points`, `first_finish`, `humps`, `tow_length` and `tow_width`, and keeps `head_type` as sent (it doesn't
correct a wrong one). A delete answered state 0 with empty `data`.

The panel (`app/mapwrite.py`) writes only the snow blower's sidewalks (`head_type` 1):
- **Add:** the create payload with `head_type: 1`. A new sidewalk is always 1, whatever its neighbours are.
- **Rename and reshape:** in place, with the record's whole edit payload; only `range` and `name` change. A sidewalk's
  id is in plans' `areaIds` and keys its snow settings (`read_sidewalk_params`), so it is never replaced by add +
  delete. The record must carry every key of the edit payload (an empty `connectids` filled in here could unlink
  it), and it must still be as Map Studio read it.
- **Delete:** `del_sidewalk {id}`, after the explicit OK (its snow settings go with it). Refused while a plan names
  it, in the plans Map Studio showed or in a fresh `read_all_plan` made under the writer's lock (as a plan save
  is); a failed or malformed read refuses. The fresh read can hold a delete back, never add one that wasn't shown.
  The send also carries the labels of the steps the confirm dialog showed, and any step not among them refuses the
  write: a delete shown as blocked stays unsent even if its plan is gone by the time you press Send.
- Every write is read back: shape, name and `head_type`, and after an edit `connectids`, `snowPiles` and
  `trimming_edges` as sent; a mismatch undoes it. A delete can't be undone as it was: it comes back as a new
  sidewalk with a new id, no links and default snow settings, and the panel says so (not "everything undone").

**Replayed on a robot** (a test sidewalk of three points beside an existing one, docked, through the panel's Map
Studio send with each step confirmed): add, rename, reshape (the middle point moved 0.6 m) and delete each answered
state 0, read back as sent and verified; the panel's robot backup was made before each send, and the existing
sidewalk read back unchanged throughout. The create came back with a new id and the keys the third-party record
shows (`start_id`, `end_id`, `connectd_points`, `first_finish`, `humps`, `tow_length`, `tow_width`), `head_type` 1
as sent, `connectids` and `snowPiles` empty. The robot set `start_id` and `end_id` itself (the same id at both ends): it
fills a sidewalk's ends as it does a pathway's, but adds no `connectids`. The rename and the reshape kept the id
and both ends; the reshape left the end points exactly where they were. After the delete the sidewalk was gone and
the other one unchanged. Sends that left the delete out of the confirmed list, or lacked the explicit OK, were
refused with nothing sent. Still open: what an edit's reply carries (the panel only needs its state).

## No-vision zones

| Command | Payload |
|---|---|
| `read_novisionzone` | `{"id": N}` → `{area_id: -1, by_pass_level, enable, id, name, range, ref}`. The app reads before and after each save |
| `save_novisionzone` | `{range, ref, name, id, enable, by_pass_level}`: an existing id changes the zone in place; `id: -1` creates one. Reply = the saved zone |
| `del_novisionzone` | `{"id": N}` |

`by_pass_level` is the app's obstacle bypass for the zone. **[static read]** (Yarbo app 3.19.10, the option list of
the zone's settings sheet): **1 Gentle contact, 2 Moderate bypass, 3 Sensitive bypass**, 0 not set (a new zone's
default until the sheet sets one). Values 0 and 3 have been seen on robots. This page used to give 1 as Moderate
bypass, by analogy with the area's `avoidance_level`, where 1 is Moderate (captured); the two fields number the
levels differently. Inside a no-vision zone the robot ignores its cameras, so the panel asks for an explicit
confirmation before adding one.

## Plans

Plans are not part of the map: no map change, no `save_clean_area` or cloud backup follows a plan save.

| Command | Payload | Reply |
|---|---|---|
| `save_plan` | exactly `{id, areaIds, name, enable_self_order}` | `{"data": "", "msg": "The plan was saved successfully.", "state": 0}` |
| `del_plan` | `{"id": N}` | `"Plan deleted successfully."` |
| `read_all_plan` | `{}` | `{"data": {"data": [{areaIds, enable_self_order, id, name}, ...]}}`; empty robot `{"data": {"data": []}}` |

- **The app picks the id**: the lowest free integer in the captures (a deleted id was reused for the next new plan).
- Create, rename and change of areas are all `save_plan`; the same id replaces the plan in place. `areaIds` keeps the
  app's order (mowing order).
- `enable_self_order` was true on every save (presumably the app's "optimise order" toggle).
- The app re-reads after every save (not after a delete).
- `areaIds` also holds a plan's **sidewalks**: the app marks a sidewalk as part of a plan when its id is in that list
  **[static read]** (app 3.19.10, the plan editor's sidewalk list). A sidewalk's `head_type` says which head it is
  for (1 sidewalk: snow blower and plower; 4 patrol line: Smart Cover; 99 path memory: trimmer), so the panel counts
  it as that head in a plan. Not yet seen in a capture of a plan with a sidewalk.
- The panel's `save_plan` accepts a sidewalk's id in `areaIds` (`mapwrite.plan_payload`, ids checked against the map's
  areas and sidewalks). It refuses an id that is both an area and a sidewalk (the robot reuses ids across kinds, so
  the plan can't say which), a plan whose sidewalks are for different heads, and a plan that names a sidewalk together
  with an area whose labels are known and leave out that sidewalk's head (a sidewalk: snow blower 1; a patrol line:
  Smart Cover 4; a path memory: trimmer 99). That rule is the panel's own, not the app's: the static read doesn't say
  what the app allows. An area with no labels, or labels not read, is let through and left to the start check
  (`control.head_check`). The read-back compares the set of ids, the name and self-order, sidewalks included.
- `POST /api/plans/check` {id?, name, areaIds} runs the same `plan_payload` as a save, against the plans as last read,
  and answers {ok, why}; nothing is sent, and it works with map writing off. The plan editor uses it, so the rule
  lives on the server only.
- Not yet known: plans with more fields (per-plan settings), and what happens when `areaIds` names a deleted area.

## Schedules

The robot keeps schedules only if the app saves them. The panel runs its own windows instead (see `design.md` §8.1),
because a robot-side schedule starts without the panel's gates.

| Command | Payload | Reply |
|---|---|---|
| `save_schedule` | 11 keys: `id, plan_id, start_time, end_time, enable, schedule_type, enable_last_progress, last_progress, name, week_day, return_method` | The stored record plus `completed_this_window false, interval_time 0, is_weather_schedule 0, times 0, timezone ""` |
| `enable_schedule` | `{id, enable}` | The full record |
| `del_schedule` | `{"id"}` | `"Schedule deleted successfully."` |
| `read_schedules` | `{}` | `{"data": [record, ...]}` (a list directly under `data`, unlike `read_all_plan`) |

- **Times are UTC, `"HH:MM:SS"`.** `timezone` comes back empty, so a client converts local ↔ UTC itself (and
  watches daylight-saving changes).
- **`week_day` is a 7-bit mask: Sun 1, Mon 2, Tue 4, Wed 8, Thu 16, Fri 32, Sat 64.** Mon/Wed/Fri = 42; every day =
  127.
- The app picks the id (lowest free) and re-saves with the same id to edit; the default name is "Schedule 1".
- Constant in the captures, meaning not yet known: `schedule_type 3`, `return_method 1`, `enable_last_progress
  false`, `last_progress 0` (presumably "continue from last progress"). Only weekly windows with one plan were seen;
  one-off, interval and weather-aware schedules (`is_weather_schedule`, `interval_time`, `times`) were not exercised.
- **Snow schedule switches are global settings, not schedule records** (Global settings, below). In the docked
  capture (`protocol.md`, app 3.20.2) switching one on sent `save_global_params` with `enable_weather_schedule:
  true`, and `read_schedules` stayed `[]`.
- **Auto schedules** **[static read]** (app 3.20.2): the app's Schedule page splits schedules into Manual and Auto
  tabs; a schedule with `is_weather_schedule` 1 is listed under Auto (with a weather icon). The app never sets
  `is_weather_schedule` to 1 itself, so such schedules are made by the robot or Yarbo's cloud; none has been seen.

## Global settings

`read_global_params {id}` answers with about 70 keys (`protocol.md`); the app saves them with `save_global_params`.
From the docked capture (app 3.20.2):

| Command | Payload | Reply |
|---|---|---|
| `save_global_params` | The record as read, **less 12 keys**: `close_blade_battery`, `close_blower_battery`, `fence_mini_area`, `low_battery_shutdown_enable`, `max_blower_speed`, `max_vel`, `min_vel`, `over_time`, `push_pod_min_place_24`, `stop_blower_speed`, `tolerance_location`, `use_global_low_cfd_dis` | State 0, empty `data`; "Global parameters updated successfully." when something changed, "No changes detected, parameters unchanged." when nothing did |

- A read after the saves still had the 12 left-out keys, unchanged; only the changed key and `id` differed. The
  record had never been saved (`id` 0), so this does not tell a merge from a replace that falls back to defaults.
- `id` was 0 before the app's two saves and 1 after; which of them set it is not shown. The app reads with
  `{"id": 1}` (Not yet known, below), like the area read that answers id 0 to a request for id 1.
- **The snow schedule switches** **[static read]** (app 3.20.2), on the Schedule page and shown only while the snow
  blower is attached:
  - **Snowfall Notification** is `enable_weather_schedule` (bool). The docked capture switched this one on.
  - **Automatically Schedules** is `enable_no_notice` (bool), shown only while Snowfall Notification is on. The app
    describes it as creating a schedule directly to automate snow blowing, so a run could start without anyone
    pressing start, and without the panel's checks. What the robot or cloud does with it is not shown.
  - Both default to false and are sent in a whole `save_global_params`. The app refuses both on robot firmware
    below 3.4.0.
- **`enable_charging_retry`** (bool or null) is the one global key new in app 3.20.2; the app has no control for it
  and sends back what it read.
- The panel reads global settings at each map refresh (`read_global_params {"id": 1}`, as the app does) and uses
  the two snow schedule switches: when both are on, the Schedule page says the robot may start snow runs by
  itself (ADR 0016). It never changes them: its one save of this record (below) sends both back as read.

### Snow blower Work Preferences (#319)

Six keys of the global settings are the snow blower's settings on the app's Work Preference page. **[static read]**
(Yarbo app 3.20.2) unless marked; the docked capture's read carries all six keys and its save sends all six.

| App control | Key | Values |
|---|---|---|
| Auger in Work Plan | `plan_roller_stop` | bool, stored the other way round: the switch on is `false`. Off: the robot does not run the auger during a plan |
| Turn off Auger Battery Level | `close_roller_battery` | whole per cent, the slider runs 10 to 15 |
| Snow Intake Effect | `stable_roller_current` | 30 (the slider's Performance end) to 55 (its Efficiency end); 5 steps, so 30, 35 … 55 (**inferred** from the slider's divisions) |
| Auger Anti-freeze Mode | `anti_freeze_ctl` | bool, default false. On: the auger turns for 2 seconds every 30 minutes (the app's text) |
| Docking Station Cleaning Times | `docking_station_clean_times` | three choices; **inferred** to be stored as 0, 1, 2 |
| Docking Station Snow Throw Direction | `docking_station_snow_throw_dir` | Left / Front / Right: 0 / 90 / 180 on the body the app calls UniversalBody, 10 / 105 / 200 on every other body |

- **When the app shows them.** The section only with the snow blower attached. Snow Intake Effect only when the
  robot reports `stable_roller_current` above 0. Docking Station Snow Throw Direction only when
  `docking_station_clean_times` is above 0. None is held back by a firmware version.
- **How the app saves them.** Each control changes the page's copy of the record; the page then saves the whole
  record with `save_global_params`, as in the table above.
- What the robot does with `stable_roller_current` beyond the app's wording is not known (its name suggests an auger
  current the robot holds, **inferred**).
- **Reverse auger** is the app's joystick, a motor command like `cmd_roller`; the panel does not send it.

**The panel's save** (`PUT /api/snow-preferences` with `{"changes": {"<key>": value}}`, `app/snowprefs.py` `write`
through the shared writer `app/globalrecord.py`; ADR 0022). Under the writer's lock it asks the gate again (map
writing on, on the charger, no plan, the snow blower on the robot), reads the record fresh, and builds the save as the
app's is: the 56 keys of the capture's save in that order (`MODEL_KEYS`), plus `enable_charging_retry` as read when
the robot has it, with only the changed keys different. It refuses a read that lacks one of those keys or carries a
key that is in neither the save nor the twelve left out. It sends, reads back and compares every key, the left-out
twelve against what they held before, and on a mismatch sends the previous record again. Only the six keys above can
change, each within the values above; the throw direction's values follow the robot's body (`app/robotbody.py`), or
the list its stored value belongs to when the body is not known. Switching anti-freeze on needs `"confirm": true` in
the request.

The read, the save built from it, the read-back and the put-back are one shared writer (`app/globalrecord.py` `write`,
through the one write sequence above). A feature that changes keys of this record passes it a `Caller`: the keys it may
change (only keys of the app's save, never `id`), its check of each value, and the name of its events. Any other key in
a change is refused before anything is sent; the snow preferences' caller lists the six keys above.

The callers today: the snow preferences (the six keys above), the geo-fence alert (`enable_elec_fence`, on only;
`protocol.md` → Device settings), the Leaf Blower (`enable_blower_bypass`) and the trimmer (`en_trimmer`,
`trimming_moving_speed`, `trimmer_line_feed_frequency`), the last two in `app/headprefs.py`
(`protocol.md` → Work Preferences of heads nobody here owns, **[static read]** app 3.20.2). A caller whose writes are
not yet proved on a robot says so (`Caller.untested`: a head nobody here owns, `heads.untested`, or a command still
in `control.UNPROVED`): each of its events starts with "untested on a robot", and so does the control log's entry for
its save and any put-back. The control log keeps the record's `id`, the caller's name and its own keys as sent, never
the rest of the record.

**Identity replay** (ADR 0025; `globalrecord.replay`, `POST /api/snow-preferences/replay`). The first proof for this
record, which has no harmless copy to change: the record read fresh is saved back exactly as read (`as_read`) through
the same sequence (version kept first, read back, compared key by key, put back as read on a mismatch). The result
says whether the read-back matched (`matched`); it is `ok` only when the robot's reply confirmed the save too, since a
refused save of an unchanged record reads back the same. A person only, after a danger confirm, gated as the snow
preferences' save and with the robot's planning flag down. Untested on a robot until its **Replayed on a robot** line
is in `protocol.md` → Work Preferences of heads nobody here owns.

## Map backups

| Command | Payload | Notes |
|---|---|---|
| `get_all_map_backup` | `{}` | List of `{id, name, timestamp, is_auto_backup}` |
| `get_map_buckup_from_id` | `{"id": N}` | One backup's map (sic) |
| `save_map_backup_and_get_all_map_backup_nameandid` | `{}` | A manual backup ("Manually Saved N"); reply = saved + the new list. 10 manual + 10 auto slots |
| `del_map_backup` | `{"ids": [N]}` | "Map backup has been successfully deleted." |
| `rename_map_backup` | `{"id": N, "name": "..."}` | |
| `map_recovery` | `{"id": N}` | "The map has been successfully restored." |
| `upload_cloud_map_backup` | `{"email": <account>}` | Cloud copy only |

**`map_recovery` replaces the whole map, deletes every plan and resets every area's mow settings**; area ids come
back as they were in the backup. A safe restore therefore reads and keeps the plans and all area settings first,
waits until `get_map` matches the backup, then puts settings back on same-id areas (`save_mower_area_params`, then
`save_clean_area` unchanged) and recreates the plans with the same ids.

**A robot backup before each panel write** (#230, `Backups.before_write`, called through `MapWriter.backup_first`
with the write's lock held). A Map Studio send and an area, pathway or dead-end settings save first ask the write's
own gate (`start_block`), so nothing reaches the robot for a write that would be refused; then the panel saves a
backup and renames it `Groundskeeper before <what>`. The panel's own are the backups it made (id and timestamp kept
in setting `panel_backups`) that still carry that name, read back after the rename: a backup the owner renamed is
theirs, and so is one whose name could not be set or a save where two new entries appeared (the app saved one at the
same moment). A new backup replaces the panel's last (deleted after the new one is made, or first when all ten slots
are full). With ten that are not the panel's, a list or save that fails, or an unclear new entry, the write goes
ahead without one and its result (`robot_backup`) says why: a safety net, not an interlock. The backup's round trips
lengthen the gap between the write's reads (the map compared, an area's record) and its first send; the write's own
gate is still asked again at that send. Plan saves get none.

## Route preview

`preview_snowbot_area_path {range, id, push_snow_dir, snowPiles, leaf_piles, ref, algorithm_type, slope_degrees}` →
`{path: [{x, y, phi}], total_time}` (~48 KB for a large area). Computes the mowing route with the area's saved
settings; it does not move the robot. The panel sends it through the cloud (it also worked on the local broker
before firmware V3.14.4x).

## Not yet known

- **Electric fences (geo fences)** **[static read]** (app 3.20.2, the same in 3.19.10; #307): Device settings →
  General → Geo Fence shows and edits **one** fence, the first of the map's. A new one is `save_elec_fence {name,
  range, ref}` with no id (the app names it "Geo Fence N"); a reshape is `save_elec_fence {id, name, range, ref}`;
  the page's Delete sends `del_all_elec_fence`. There is no single-fence delete (`del_elec_fence` appears only in the
  app's error table) and no rename. The page's switch is `enable_elec_fence`, a work preference (its command is
  **inferred** to be `save_global_params`). What the robot does with a second fence or an unknown id isn't known. The
  panel sends no fence write (`save_elec_fence`, `del_all_elec_fence`; ADR 0031); switching the alert on is the
  separate geo-fence switch (ADR 0024). Patrol
  lines and path memory are written with `save_sidewalk` ([Sidewalks](#sidewalks)) but the panel leaves them to the
  app. The record's `head_type` is not `HeadMsg.head_type`, though it uses the same head numbers: 4 is the Smart
  Cover (SAM) head's and 99 the trimmer's. The app makes a patrol line from a drawn pathway and lists it only when
  the SAM module is present.
  - An earlier version of this page gave a patrol line's `head_type` as 8 (path memory would have been 198). That
    was the integer as written in the app's compiled code, read at face value. In that code a small integer stored
    straight into a map slot is kept in a tagged form, which doubles it, so 8 is the stored form of 4. The rule is
    proven against captures: the app's code stores 2 for `set_auto_mapping_state`'s `dir` where the captured payload
    is `{"dir": 1}`, and 2 for `read_global_params`'s `id` where the capture has `{"id": 1}`.
- Reshaping a no-go zone, pathway or dead end in place.
- How area m² is recomputed and how a running plan resumes after an area save.
- Validation rules on the robot side (point limits beyond the 252 seen, self-intersection).

## Sources

- Captures of the official app, October 2026 (one change per save).
- Community projects: `yarbo-local/yarbo-local` (`protocol/commands.yaml`, `payloads.py`) and
  `martyndix/yarbo-control-panel` (`src/YarboMapBackup.php`, CHANGELOG 2.0.45–2.0.55).
- Yarbo forum threads "Settings to Improve Mowing Efficiency" (forum.yarbo.com/t/1406) and "Mowing height and speed"
  (forum.yarbo.com/t/2704); Yarbo product pages; the SDK's `devices/yarbo_Y.json`.
