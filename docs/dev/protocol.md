# Yarbo MQTT protocol reference

What the robot exposes over MQTT, locally and through Yarbo's cloud, as observed from a Yarbo with the mower head
in autumn 2026. Write commands are in [`map-writes.md`](map-writes.md); state and error codes in
[`robot-states.md`](robot-states.md).

Tools in `tools/`: `yarbo_cloud.py` (a cloud diagnostic on Yarbo's SDK) and `yarbo_capture.py` (records the cloud
broker). Firmware V3.14.4x closes the local broker (see Access control).

## Brokers

| Thing | Value |
|---|---|
| Robot (rover) | `<robot-ip>`, EMQX on **1883 plain, anonymous** (closed from firmware V3.14.4x). Open TCP ports: 22, 1883, 8083 (EMQX WebSocket), 8084 (TLS), 8088, 8089, 8090, 8883 |
| Data Center (base station) | No open ports. The rover talks to it over HaLow. |
| Serial in topics | `{SN}`, the robot's serial, e.g. `YB0000DEMO0001` (uppercase works; lowercase is also granted) |

Find the robot on the network by its DHCP client name (it contains "yarbo"), not by a MAC vendor prefix.

**Cloud routing** (from the SDK source, `yarbo_robot_sdk/client.py` and `mqtt_client.py`): per serial, the SDK asks
a migration endpoint whether the robot has moved to the newer dedicated EMQX broker. New broker: `user=email,
pass=JWT`. Legacy broker: `user=JWT, pass=""`. Hosts come from the unauthenticated
`GET https://data-api.yarbo.ai/sdk/config`. A `Not authorized` from the new broker usually means a stale session
(the SDK can swallow a failed token refresh), not a problem with the account.

**How the official app picks a broker** **[static read]** (Yarbo app 3.19.10; see Access control for the label): it
asks its own migration query whether the robot is migrated (`data.migrated`). Migrated selects a **Tencent TDMQ**
broker with username = the JWT and an empty password; not migrated selects a **dedicated EMQX Cloud** broker with
username = the account email and password = the JWT. Both hosts are fixed in the app (port 8883), which never calls
`/sdk/config`. Its other modes are the Rover Hotspot (below) and a legacy one that 3.19.10 never selects.

The app's query is not the SDK's: it is a different path (an MQTT migration query, where the SDK asks an EMQX
migration query) on a different cloud host. The two agree on one broker: the SDK's built-in default for its new
broker is the same dedicated EMQX Cloud host the app uses when not migrated, with the same email + JWT credentials.
So "migrated" means different things to the two. The likelier reading is two separate migrations: from the legacy
broker to EMQX (the SDK's flag), then from EMQX to TDMQ (the app's flag). The other reading is that the app's flag
reverses the SDK's; the code alone does not settle it.

The panel follows the SDK, not the app (`app/cloud.py`): migrated → the SDK config's `new_mqtt_host` with the SDK's
new-broker credentials, otherwise its `mqtt_host` with the legacy ones; `cloud.status()["broker"]` says which
(`new` or `legacy`) and the host. Whether any robot is on the app's TDMQ broker yet has not been seen.

The panel also asks the app's own query, once per connection, and only reads it (#233): **[static read]** (Yarbo app
3.19.10, unchanged in 3.20.2) `GET …/Stage/yarbo/mqtt-migration/query?sn=<SN>` on the app's migration host
(`APP_MIGRATION_QUERY_URL` in `app/cloud.py`), a second Yarbo host the SDK doesn't use, with the JWT as a bearer
(**inferred**: the app's request goes through its HTTP client, whose headers were not read; the SDK's query sends
one); the answer's
`data.migrated` is a bool. `true` means the app now uses the TDMQ broker, so Health warns that the panel may stop
hearing the robot (`cloud.status()["app_moved"]`). A failed or unclear answer says nothing. The panel never switches
brokers on this answer: no robot has been seen on TDMQ, and the panel has no credentials scheme tested for it.

**Official command catalogue:** the SDK's `devices/yarbo_Y.json` → `control_topics`. It covers plan run control
(`start_plan`, `pause`, `resume`, `stop`, `cmd_recharge`), blade, lights, sound, child lock, follow mode, person
detection, obstacle handling, wireless charging and the read requests. **It has no map, plan or schedule writes and
no manual drive.** Those are learned by watching the official app on `snowbot/{SN}/app/#`.

**Run command payloads** (the SDK's `modules.py`): `start_plan {"id": <plan id>}`, and
`start_plan {"id": <plan id>, "percent": <whole number>}` to start part-way through the plan
(`start_plan(plan_id, start_percent)`; the SDK adds `percent` only when it is above 0). A capture of the official app
showed `percent` on its `start_plan` too, equal to the one in the `preview_plan_path` just before. The panel sends
`percent` 1 to 99 only (`control.START_PERCENT_MAX`). **Not yet shown on a robot from the panel:** how the robot
measures the percent (area or route length) and what it reports as plan progress after such a start.
`cmd_recharge {"cmd": 2}`; `pause`, `resume` and `stop` take `{}`.

## Message format

- **Requests:** `snowbot/{SN}/app/{cmd}`, payload `zlib.compress(json.dumps({...}))`. **[static read]** The app
  compresses only when the robot's firmware version, as the app reads it, is 3.9.0 or later (or not yet known),
  and sends plain JSON otherwise; it decides per incoming message whether a payload is compressed.
- **Replies:** `snowbot/{SN}/device/data_feedback`, zlib JSON `{topic: <cmd>, state: 0, msg, data}`. `state` 0 is
  success; negative values are errors with a message.
- **Replies are matched by topic name only.** There is no request id. Two requests for the same command in flight
  cannot be told apart, so a client must serialise them and check any id the reply carries. **[static read]** The
  app does the same: it takes the first `data_feedback` whose `topic` equals the command name. It waits 5 s by
  default and 15 s for most reads and writes; some wait longer (for example 60 s for `change_to_wifi` and
  `read_global_params`, 90 s for `preview_plan_path`). Run commands, the keep-awake and `clear_plan_state` are sent
  without waiting for one.
- **Subscriptions** **[static read]**: the app subscribes to one filter, `snowbot/{SN}/device/+`, not to `app/#`,
  and drops a message whose topic names another serial. The panel subscribes to `snowbot/{SN}/device/#` and
  `snowbot/{SN}/app/#`, the second to see the official app's commands (`app/cloud.py`).
- **Heartbeat:** `snowbot/{SN}/device/heart_beat`, **plain** JSON `{"working_state":0|1}`, about 0.6 Hz, always on.
- **`DeviceMSG`** streams at about 1–2 Hz only while the phone app is connected. Otherwise poll `get_device_msg`.
- **Run commands get no reply** on either broker. Confirm them by the robot's state changing.
- Other device streams seen: `device/recharge_feedback`, `device/cloud_points_feedback`, `device/combined_odom_path`
  (the trail while the app records a boundary by driving).
- **Firmware update reports** **[static read]** (3.19.10): `snowbot/{SN}/device/ota_feedback` carries
  `deployment_id`, `update_version`, `progress`, `start_time` and `state`; the app shows an update dialog or a
  progress dialog from it. What each `state` value means, the range and unit of `progress` and `start_time`, and how
  often the robot sends it are not known: no robot has been seen sending it yet. The panel keeps the latest version,
  progress (taken as 0–100) and state, never `deployment_id`, and holds starts while progress is strictly between 0
  and 100 (`app/recorder.py` `_on_ota`). It sends nothing about updates (`set_ota_config` stays unsent). A progress
  the panel can't read (not a number, or outside 0–100) starts no hold and ends none: only 100 from the held update,
  or 10 minutes without an in-progress report, ends one. The report is kept in memory only and forgotten when the
  robot changes, so a panel restart during an update loses the hold until the robot reports again.
- The official app no longer sends a `get_controller` handshake (recordings of 2026-10-21: lights, sound,
  undocking, manual driving and return to dock, none with a handshake). It sends `set_working_state` every few seconds
  while open, apparently a keep-awake. Read requests and plan/map saves never needed a handshake.

## Access control (after the September 2026 "cleaning up MQTT" firmware)

Firmware V3.14.4x closes the local broker: connections to 1883 are refused. The panel is cloud only since then (#91).
The local rows below are what earlier firmware showed.

| Operation | Result |
|---|---|
| CONNECT, no credentials | **accepted** |
| SUBSCRIBE `#`, `$SYS/#` | **refused** (128) |
| SUBSCRIBE `snowbot/{SN}/device/#`, `snowbot/{SN}/app/#`, `snowbot/{SN}/#` | **granted** |
| SUBSCRIBE `snowbot/+/device/heart_beat` (serial unknown) | **granted**; heartbeats arrive every few seconds with the serial in the topic (checked 2026-10-20). The panel's robot discovery relied on it before it went cloud only |
| PUBLISH read requests (`get_device_msg`, `get_map`, `read_gps_ref`, `read_all_plan`, …) | **answered** |
| Action commands, locally | **accepted** for `set_sound_param`: published on the local broker with no cloud and no handshake, it answered "Sound settings updated successfully." (state 0) on `device/data_feedback` and `StateMSG.enable_sound` followed, both ways. **Run commands too** (from the dock): `start_plan {"id": 2}`, `pause`, `stop` and `cmd_recharge {"cmd": 2}` on the local broker each showed in the robot's state within about 2 s (planning 2 and off the dock; `planning_paused` 1; planning 0 with "no plan working"; `on_going_recharging` 2, then docked and charging). Still no reply to run commands: confirm by state |
| `light_ctrl` from the official app | **ignored** on the dock and when off it (2026-10-21): `LedInfoMSG` never showed the sent values; the lights seen while driving are the robot's own (head 50, sides 150) |
| **Cloud broker** (account session): SUBSCRIBE `snowbot/{SN}/#`, `/app/#`, `/device/#` | **granted for the account's own robot**; `snowbot/#` and `#` refused. The phone app's commands are visible here. |

Re-check after any firmware update whether the local broker accepts a connection on 1883.

**The phone app talks to the robot through the cloud broker, even on the home Wi-Fi.**

Lines marked **[static read]** on this page come from the official Android app's code (version 3.19.10, compared with
3.19.7), read without running it: nothing was sent to a robot and none of it is a capture. They say what the app is
written to do, not what a robot was seen to do.

**The official app's other routes** **[static read]**, the same in 3.19.7 and 3.19.10: besides the cloud broker it has
a Rover Hotspot mode, in which the phone joins the robot's own Wi-Fi access point and speaks MQTT to a fixed address
on it, port 1883, and a Bluetooth (BLE GATT) link to the rover that carries the same command names. Neither is the
home-network broker that V3.14.4x closed, which the app never used. In 3.19.10 a publish goes over Bluetooth only when
a new link watchdog says the link can deliver it now, and through the cloud otherwise; 3.19.7 used Bluetooth whenever
the rover was connected over it. Neither route has been tried from the panel, which stays cloud only (ADR 0007);
Bluetooth is open to contributors under ADR 0011.

**Yarbo's own read-only set** **[static read]**, 3.19.10: for a session whose sign-in token carries the after-sale
role (which the app also gives to `view` sessions), the app refuses before sending any command whose topic is not one
of these 28. It is a gate in the app, not on the robot or broker. Other roles are not limited to this list. Two of
its commands have a second gate, which an earlier version of this page read the wrong way round: the app refuses
`set_plan_roller`, and `mower_head_sensor_switch` with a state of 0 or more, **for the after-sale (and `view`) role
only** and sends them for every other role (**[static read]**, app 3.20.2, where the gate is unchanged; it agrees with
an owner's app sending `set_plan_roller {"state": 99}` in the docked capture). The 28:
`get_device_msg`, `set_working_state`, `get_map`, `read_gps_ref`, `read_all_plan`, `read_schedules`,
`get_all_map_backup`, `get_plan_history`, `set_plan_roller`, `read_global_params`, `read_all_area_params`,
`read_area_params`, `read_blower_area_params`, `read_blower_pathway_params`, `read_deadend_params`,
`read_mower_area_params`, `get_clean_area_path`, `preview_plan_path`, `preview_snowbot_area_path`,
`check_map_connectivity`, `get_connected_wifi_info`, `get_connect_wifi_name`, `get_wifi_list`,
`get_saved_wifi_list`, `bag_record`, `get_plan_feedback`, `get_recharge_path`, `mower_head_sensor_switch`.
Not all of them are reads: `set_working_state`, `set_plan_roller`, `bag_record` and `mower_head_sensor_switch` are on
it. Nine of the panel's `READ_ONLY_COMMANDS` are not: `read_all_clean_area`, `read_low_cfd_config`,
`read_tow_params`, `get_map_buckup_from_id`, `read_mower_pathway_params`, `read_pathway_params`,
`read_sidewalk_params`, `read_no_charge_period` and `get_grid_map_mirror`. The 28 are as read in 3.19.10;
`get_grid_map_mirror` comes from the 3.20.2 read (Detected obstacles, below).

## Read commands

| Command | Returns |
|---|---|
| `get_device_msg` | Everything: battery (capacity, health, six cell temperatures, voltage, current); RTK (lat/lon, status, satellites, heading and DOP, raw GNGGA for rover and base); `CombinedOdom` x/y/phi and confidence; IMU pitch/roll/yaw; wheel speeds, distances, currents; blade motor rpm/current/temperature per blade; rain sensor; HaLow link strength; RTCM stats per source; `StateMSG` (working_state, error_code, stuck, obstacle, pedestrian, schedule_id, on_going_*); firmware versions; camera states; CPU/memory |
| `get_map` | `data` = base64(zlib(JSON)) with `areas`, `nogozones`, `novisionzones`, `pathways`, `sidewalks`, `allchargingData`, `deadends`, `elec_fence`, plus per-area `snowPiles`/`leaf_piles`/`humps`/`trimming_edges`. Each feature has `range: [{x, y, phi}]` in **local metres** from its own `ref: {latitude, longitude}` (x west, y north) |
| `read_gps_ref` | The map origin (lat/lon/height, `rtkFixType`) |
| `read_all_plan` | `{"data": [{id, name, areaIds, enable_self_order}, ...]}` |
| `read_all_clean_area` | Every area's full record (what an in-place area save starts from) |
| `read_mower_area_params {id}` | One area's mow settings; id 0 in the answer = never saved (robot defaults) |
| `read_mower_pathway_params {id}` | One pathway's mow settings |
| `read_deadend_params {id}` | One dead end's settings; id 0 = never saved, which does not say which dead end it is |
| `read_area_params {id}` | A snow blower area's settings. **[static read]** (app 3.19.10): the app waits 15 s for the answer; its keys are in `map-writes.md` (Snow blower area settings). Answer captured in #131 (firmware 3.14.11): `data` is the record, with its `id`; id 0 = never saved. Docked capture (below), read by the panel: an area never saved answers state 0, "Area settings details retrieved successfully.", with the defaults and id 0; the same read after the app saved the area answers with the area's own id |
| `read_pathway_params {id}` | A pathway's snow blower settings, the same record. **[static read]** (app 3.19.10), 15 s; in the same #131 capture as `read_area_params`. Docked capture: answers with the id asked; one flat record (no first and second pass) with `roller_speed`, `chute_0_angle`, `chute_180_angle`, `pitch_0_angle`, `pitch_45_angle`, `land_push_pod_place`, `rotate_push_pod_place`, `plan_speed`, `obs_avoid` (bool) and `sensor_switch` (int); no `heavy_snow_mode` |
| `read_sidewalk_params {id}` | A snow blower sidewalk's settings (the app also reads a patrol line's with it). **[static read]** (app 3.19.10), 15 s. Docked capture: answers with the id asked and an empty `msg`. `data` has `id`, `clean_times`, `first_clean_params` and `double_clean_params` (the area's pass keys without `heavy_snow_mode`), the patrol keys (`patrol_level`, `patrol_turn_mode`, `patrol_custom_push_freq`, `patrol_ped_or_ani`, `custom_app_title`, `single_alert_or_five_sec`, `detected_abnormal_push_options`), `turning_mode`, and `tow_length` and `tow_width` (floats); no `gap` |
| `read_novisionzone {id}` | `{area_id: -1, by_pass_level, enable, id, name, range, ref}` |
| `read_low_cfd_config` | Per-area low-confidence (dead-reckoning) limits, each area's size in m², `enable_advanced_fusion` |
| `read_tow_params` | `{enable, move_speed}` |
| `read_global_params {id}` | Global settings (read by the app on opening). Docked capture: about 70 keys, among them the battery thresholds (`recharge_battery`, `resume_battery` and their `_min`/`_max`), speed and auger limits, the low-confidence limits, the bypass switches, `default_plan_id`, `standby_time`, and the app's two snow schedule switches `enable_weather_schedule` and `enable_no_notice` (see `map-writes.md`, Global settings). `id` 0 before the app's saves, 1 after. **[static read]** (app 3.19.10 and 3.20.2): the app sends `{"id": 1}` and waits 60 s. The panel sends the same at each map refresh for the two snow switches (ADR 0016), and when Robot → Settings → Snow preferences opens or saves (ADR 0022) |
| `read_schedules` | `{"data": [record, ...]}`; `[]` when the robot has no schedules |
| `read_no_charge_period` | `[]` when none. **[static read]** (app 3.20.2): each period is `{id, start_time "HH:MM:00", end_time, enable, timezone "±H:MM"}`, every day (no weekday mask); the app waits 15 s. Its only way in is a row on the Work Preference page shown only while a mower or plow head is attached, so with the snow blower on there is no way to see or set one in the app. **[static read]** (app 3.20.2): the app reads a missing `enable` as on, and `timezone` is the phone's UTC offset when the period was saved, unpadded hours ("-5:00", "+5:30"); a period whose end is before its start is labelled "next day". **Inferred**: the times are wall-clock times at that offset, and `charging_status` 4 is the robot inside an enabled one. Whether the robot still keeps a period after the head is swapped to the snow blower is not known (the app only hides the row). The panel reads it at each map refresh and when `charging_status` turns 4 (#246); a period with an unreadable time or offset, equal start and end, or an `enable` that is neither a bool nor a whole number (shown "?"), is listed but not judged. Robot → Settings → Charging shows them, read only |
| `read_recharge_point` | The active charging point: `chargingPoint`/`startPoint` `{x, y, phi}`, `straightPhi`, flags |
| `get_plan_feedback` | The running plan's progress, or "no plan working" |
| `get_all_map_backup` | `data` is a JSON string: a list of `{id, name, timestamp (s), is_auto_backup}` |
| `get_map_buckup_from_id {id}` | One backup's map (**sic, the robot's spelling**) |
| `get_wifi_list` | `{"wifi_list": [...]}`: about 20 networks, strongest first |
| `get_connect_wifi_name` | The connected network, `{ip, name, signal}` [static read]; no answer when there is none |
| `read_clean_area` | `state: -2` "An error occurred while reading the area data"; use `read_all_clean_area` |
| `get_grid_map_mirror` | The obstacles the robot detected, as polygons. **[static read]** (app 3.20.2), below |

Compute-only requests (the robot calculates and answers; nothing on it changes):

| Command | Returns |
|---|---|
| `preview_snowbot_area_path {range, id, ref, algorithm_type, push_snow_dir, snowPiles, leaf_piles, slope_degrees}` | `{path: [{x, y, phi}], total_time (s)}` in the area's `ref` frame, using the area's saved settings. Works locally; takes about ten seconds and a thousand-odd points for a large area |
| `preview_plan_path {id, percent}` | The app sends it right before `start_plan`. Docked capture (the app's Preview button, backed out of without starting): answered in under a second, state 0, `data` = `{planId, areaIds, cleanAreaId, cleanPathProgress: [{id, type, clean_index, clean_times, path: [{x, y}], path_slope}], totalCleanArea, actualCleanArea, finishCleanArea, finishIds, totalTime, leftTime, duration, startTime, state}`: the route per area, about 400 points for one small area. Nothing visible changed: the robot stayed docked and idle. That it only computes is **inferred**, and whether it leaves any state on the robot is open; how the app reads the reply, and how the panel uses it: [Plan preview](#plan-preview-preview_plan_path) below |
| `check_map_connectivity {ids}` | In Yarbo's own read-only set **[static read]** (app 3.19.10, above); community projects describe it as a check after a map write. Not sent by the app in the docked capture's Preview. **[static read]** (app 3.20.2): the start-plan sheet sends it right before a start, with `ids` the plan's area ids, and waits 15 s; a state other than 0 is an error. `data.disconnected` and `data.invalid` are each a list of ids. Disconnected areas: a dialog names them and offers to edit the map or continue, and continue starts the plan (in 3.19.10 they stopped the start). Invalid areas, looked at only when none is disconnected: a map-invalid dialog, then the map and plans are read again, and the plan does not start. Both empty: the start goes on. The app sends nothing else after it. The panel asks it before every start (`Recorder.check_connectivity`, the **Areas connected** start check, #229). **Inferred**, not yet seen on a robot: it only computes, so nothing on the robot changes; the reply carries no ids of the request, so an answer naming ids that were not asked is another request's; what "disconnected" is measured from (the dock, or the other areas) is not said |

### Plan preview (`preview_plan_path`)

How the app asks for and reads a whole plan's route **[static read]** (app 3.20.2):

- It is sent from the Preview button of the start-plan sheet, with `{id, percent}` (both whole numbers: the plan's
  id and the start point, 0 = the beginning, as in `start_plan`). The app waits up to 90 s for the reply.
- State 0: the app reads `data`. State −5: `data.state` is a planning-error code, which the app shows as the planning
  error's text. Any other state is an error.
- `data` goes through the same parser as the robot's `get_plan_feedback` reply. Each `cleanPathProgress[]` entry
  has an `id`, a `type` (0 area, 1 edge lap, 2 pathway, 3 driving to an area, 4 dead end, 5 sidewalk; 0 when
  missing), a `path` of `{x, y, phi}` in metres in the same local map frame as the areas, `clean_index` and
  `path_slope`. So the driving between areas comes as its own entries, type 3.
- `totalTime` and `leftTime` are shown as seconds.
- The app sends no follow-up command for the preview. The only other request it can cause is a read
  (`read_mower_area_params`, with a mower on).

That is what the app sends, not what the robot does. The capture above (one area) had only types 0 and 1; no reply
with a type 3 entry has been seen yet. Whether the robot drives or cuts on a type 2 (pathway) entry is not known.

**Inferred**, not read: that the robot only computes for it and changes nothing. What supports it: the one docked
capture above (nothing visible changed) and the command being in Yarbo's own read-only set (above), which also holds
`set_working_state`, so it supports this without proving it. **Open:** whether it leaves any state on the robot. The
reply has plan-progress fields, and the panel's `parse_plan_feedback` would read a state-0 reply of that shape to
`get_plan_feedback` as a plan in progress. Check at the first real use, docked: `get_plan_feedback` and the planning
flags (`planning`, `planning_paused`) before and after one preview from the panel.

How the panel uses it (`app/recorder.py` `preview_plan_path`, `app/planned.py` `place_plan_preview`): Map Studio's
Plans → Preview sends it with percent 0 and draws the entries in the robot's order, type 3 dashed. One request at a
time (replies match by topic), checked against the plan id in the reply. It is kept per plan, start point, plan
record, map and head, and every kept preview goes when the panel or another client sends any command that is not a
read (a settings or map write, a run command, driving; not the keep-awake and camera beats), since the area settings
it depends on are not in the map. A reply is not kept when that happened during the wait or another client asked for
a preview then. **Preview again** asks the robot whatever is kept. It is not sent while a plan runs or while the plan
state is unknown: the app only sends it before a start, and the reply has plan-progress fields. **Inferred:** every
entry of a reply is drawn in one frame: of the area's own reference and the map's, the first that puts the first
area entry inside its area and every area entry inside its own area (as for `get_plan_feedback`'s paths,
`place_robot_path`). When no frame fits them all, the first that fits the first entry is used, the preview is marked
not checked and the areas that do not fit are named; when the first entry fits neither, nothing is drawn. A reply
with no area entry is placed with the map's reference, unchecked.

**Privacy:** `get_map`, `read_gps_ref` and `get_device_msg` contain the home's GPS position, and the device
snapshot also carries the LTE SIM ICCID. `get_wifi_list` names nearby networks. Keep raw dumps out of anything
committed or synced.

### Docked capture

The lines on this page marked "Docked capture" come from one recording on the panel (Map Studio → More → Record an
app edit) of a robot on its charger with the snow blower fitted, official app 3.20.2, nothing run. The panel's
firmware readout gave the body as 3.2.35; that is not the same version number as the 3.14.x firmware cited above,
which this capture did not read.
The panel sent the three snow settings reads from its Snow tab; everything else is the official app. Nothing in it
moved the robot.

### Map backups

- `get_all_map_backup {}` lists up to 20 backups (10 manual + 10 automatic slots). Names seen: "Auto Saved",
  "Manually Saved N", or user names.
- `get_map_buckup_from_id {"id": N}` answers in about 0.25 s on reply topic `get_map_buckup_from_id`
  (`get_map_backup_from_id` is reported to be an alias). `data` is a **plain dict** (not base64): the same map as
  `get_map` but with **singular keys**: `area`, `nogozone`, `novisionzone`, `pathway`, `sidewalk`, `deadend`,
  `elec_fence`, `chargingPoint`, `chargingPoints`, plus `id`, `name`, `timestamp`, `is_auto_backup`, `ref`, `dc`.
- **Backups hold a second copy of every pathway and sidewalk** (same name and points, fresh ids, other start/end
  ids). De-duplicate before comparing a backup with the live map.
- **Feature ids are global across kinds and look sequential, and the robot reuses freed ids.**

### Detected obstacles

`get_grid_map_mirror`. Everything in this section is **[static read]** (Yarbo app 3.20.2) unless marked otherwise:
none of it is a capture, and what the robot does is not shown by it.

- **What the app sends:** `get_grid_map_mirror` with the payload `{}`, and it waits 15 s for the answer. Despite the
  name, the answer is not a raster.
- **When the app sends it:** the robot names its set of detected obstacles with an integer, `key_map_obstacle`, in
  the device message. When the key differs from the one the app last kept for that robot, the app offers its
  obstacle page, and opening that page sends the request. The device message also carries `map_obstacle_switch`
  (int), which the app stores and never reads.
- **The answer:** a `state` other than 0 is an error, with the reason in `msg`. Otherwise `data` is a list, one item
  per obstacle: `id` (int), `state` (int, default 0; the app names 0 DISABLE and 1 ENABLE), `area_id` (int, default
  0), `label` (int, default 0; the app parses it and never uses it) and `range`, a list of `{x, y, phi}` points
  (default empty). The app keeps only obstacles with at least 3 points. There is no width, height, resolution,
  origin or encoding.
- **Frame:** the local map frame of the other features (metres, x west, y north). When the app makes an obstacle
  into a no-go zone, it gives the zone the obstacle's `range` and the `ref` of the area whose id is the obstacle's
  `area_id`, and shows an error if no area has that id.
- **How the app draws it:** each obstacle a closed polygon, filled and outlined, with a look of its own for state 1.
- **What the app writes:** its Save button on the obstacle page sends `ignore_obstacles {zone: [{id, state}, ...]}`
  (15 s), and "make no-go zone" saves the outline with `save_nogozone`. The panel sends neither.
- **Not known:** what `label` means; whether `phi` is ever non-zero; how long a detection lasts; how large the answer
  gets; and what ENABLE and DISABLE do on the robot. That `state` says whether the robot heeds an obstacle is
  **inferred** from the write's name only.

What the panel does with it: it sends the read only when someone presses Refresh on the Obstacles map layer (never on
a timer), one at a time, waiting 15 s as the app does. It keeps the last good list, with the robot's serial and the
answer's time, including an answer to the phone app's own read, since replies are matched by topic name. A refused or
odd answer is shown beside that list and never replaces it, and a list kept for another serial is not shown. It draws
each obstacle in the `ref` of the area its `area_id` names, and in the map origin (`read_gps_ref`) when no area has
that id: **inferred**, since the app's own drawing of that case was not read. The on/off look follows `state` 1 (on)
and anything else (off), as the app's drawing does.

### Wi-Fi list

`signal` is a **string, 0–100** (a quality percentage, not dBm); `security` like `WPA2`, `WPA3`, `WPA2/WPA3`;
`saved` true for networks the robot has joined before. Each request is a fresh scan of about 4 s. While mowing on a
weak link the answer can take 30–60 s, and a request sent after a timeout can be answered together with the old one
(two answers about 0.1 s apart), so a client should use long timeouts, drop repeats and not place late answers on a
map.

The `get_connect_wifi_name` answer, seen on a robot (firmware V3.14.41, #56): `data` is
`{"ip": "<robot's LAN address>", "name": "<SSID>", "saved": true, "security": "WPA2", "signal": "64"}`. About 25 s
after the robot came back from a restart every field was an empty string and `saved` false, until its Wi-Fi was back.
**[static read]** (3.19.10): the app reads `ip`, `name` and `signal`, with `signal` `"-1"` when it is missing. The panel takes the name from `name` (or `wifi_name`,
`ssid`, or a plain string), shows the signal from the latest scan only, does not show the address, and reads no
answer as "no network".

### Wi-Fi writes

Both seen from the phone app on the robot's `app/` topics (`forget_wifi` 2026-10-05, `change_to_wifi` 2026-10-10,
the latter mid-plan). Their `data_feedback` replies, seen on a robot (firmware V3.14.41, #56): `change_to_wifi`
`{"data": {}, "msg": "change to wifi succ", "state": 0}`, `forget_wifi` `{"data": null, "msg": "forget wifi succ",
"state": 0}`.

| Command | Payload | Notes |
|---|---|---|
| `change_to_wifi` | `{"wifi_name": "<SSID>", "password": "<password>"}` | Join a network. The robot kept mowing when the app sent it mid-plan |
| `change_to_wifi` | `{"wifi_name": "<SSID>"}` | Rejoin a **saved** network with the password the robot keeps (#56) |
| `forget_wifi` | `{"wifi_name": "<SSID>"}` | Forget a saved network |

**[static read]** (3.19.10): the app adds `password` to `change_to_wifi` only when it has one. To rejoin a saved
network it sends `{"wifi_name": "<SSID>"}` alone. It waits up to 60 s for the reply to `change_to_wifi` and 30 s for
`forget_wifi`. The rejoin was seen from the app on a robot (app 3.20.2, firmware V3.14.41, #56): the name alone, no
`password` key, and the robot rejoined with its stored password and answered `change to wifi succ`.

The panel (`app/network.py`) confirms a join by `get_connect_wifi_name` naming the
network and a forget by a fresh `get_wifi_list` no longer marking it `saved`. It sends both as captured writes
(through the map writer and the cloud route), only while the robot is docked with no plan. The password is a secret:
`codec.redact` masks it in stored captures and events, and the control log stores neither it nor the network's name.

The panel rejoins a saved network with the name alone and never sends it an empty password (it might replace the
saved one); a secured network it hasn't saved is joined with a password, an open one with an empty password (below). **An open network** reports an empty `security` in `get_wifi_list`. The
app joins one it hasn't saved with `{"wifi_name", "password": ""}`: its Wi-Fi page asks for no password when
`security` is empty and passes the empty string on; a saved one is rejoined by name from the saved list
(**[static read]** app 3.20.2, the same in 3.19.10). The robot has joined an open network without a password
and answered `change to wifi succ` (#56), though that message was not recorded; that it was this one is **inferred**. The panel does the same. `get_connect_wifi_name`'s answer is read as `data.name` (empty =
not connected), `data.ip` and `data.signal` (a string) **[static read]**.

### Link strengths in the device message

`halow_status.strength` is the HaLow link in dBm (the robot falls back to 4G at −82 dBm and returns at −77,
`robot-states.md`). `net_module_status` carries `lte_status`, `lte_signal`, `lte_rssi`, `lte_rsrp`, `lte_rsrq`,
`lte_csq` and `lte_netera`: all 0 on a robot that was on HaLow and Wi-Fi; their units are not confirmed, so the panel
shows them as reported. The app does not decode them either **[static read]** (app 3.20.2): only its diagnosis page
shows them, as raw numbers; the one value it tests is `lte_status` 1 = cellular on (its Cellular switch), and its
home-screen 4G icon has two states, on and off. It switches cellular with `ctrl_net_module_4G {"state": 1|0}`. Which
link the robot is using comes from a separate `route_priority` message (`hg0` HaLow, `wlan0` Wi-Fi, `wwan0` 4G: the
lowest positive value wins), not from these fields. Wi-Fi strength is not in the device message; only a scan gives
it.

### Snow blower readings (#132)

With the snow blower on, `RunningStatusMSG` carries `snow_roller_motor`, `snow_roller_motor_err`,
`chute_steering_engine_info` and `chute_angle`, and `EletricMSG` (the robot's spelling) carries
`brushless_motor_current` and `current_chute`; the key names are from the robot's own messages. The app shows none of
them **[static read]** (app 3.20.2), so what each measures and its unit are not known. The panel records them with
the track (`app/telemetry.py` FIELDS, `app/store.py` SNOW_READINGS) and shows them raw on Health and a snow run's
page (`/api/runs/{id}/snow-readings`, and `.csv` for every row); nothing acts on them. The first run with the auger
on settles what they mean. `EletricMSG` also has `chute_streeing_engine_current` and `push_pod_current`, not recorded.

### The robot's own CPU, memory and disk (`system_info`)

The device message carries a `system_info` block with the robot computer's own readings. Its keys are **flat dotted
strings** (`"cpu.Usage"` is one key, not `cpu` then `Usage`); the panel reads either form. Every key may be missing.

| Key | Value | Unit |
|---|---|---|
| `cpu.Temperature` | string such as `"40.5 °C"` | °C (the panel reads the number) |
| `cpu.Usage` | number | percent of the whole CPU, 0 to 100, as reported (not clamped) |
| `mem.MemAvailable`, `mem.MemFree`, `mem.Cached` | integer | kB, as in `/proc/meminfo` |
| `userdata.disk.availableSize`, `userdata.disk.usedSize` | integer | bytes, the robot's user-data partition |
| `topProc` | list of `{command, cpuUsage, pid}` | `cpuUsage` is per process and can pass 100 |

`topProc` exists but the panel does not read it: process names and PIDs are not needed and the list has no fixed
size. The metrics endpoint turns these into `yarbo_cpu_usage_ratio`, `yarbo_memory_*_bytes` (kB times 1024) and
`yarbo_disk_*_bytes`. The units come from one robot's messages.

## Commands the phone app sends that are not writes

| Command | Payload | Notes |
|---|---|---|
| `set_working_state` | `{"state":1}` | Keep-awake while the app is open; see below the table |
| `cmd_vel` | `{"vel":0.0,"rev":0.0}` | **Manual drive** (linear/angular velocity). The app zeroes it on opening and streams it from its joystick. Not in the SDK. **Never send it.** |
| `cmd_roller` | `{"vel": 1000}` | A motor command sent in bursts around blade switches and on opening. Never send it |
| `smart_vision_control` | `{"state":0}` / `{"state":1}` | Live view off/on; see [Robot video](#robot-video-agora) |
| `mower_head_sensor_switch` | `{"cmd": 0}` or `{"state": -99}` | A status query on opening; reply state 33, "status query feedback" |
| `wireless_charging_cmd` | `{"cmd": 0}` | Sent by the app on opening and closing. **[static read]**: 0 ends charging (the app's "docking station off"), 1 turns the docking station on, 2 is sent after a 0 when the app's no-charging-period alert fires (one reading: when the user picks Start Charging in the dialog shown at `charging_status` 4, `robot-states.md`) |
| `cmd_recharge` | `{"cmd": 2}` | Return to dock |
| `cmd_motor_protect` | `{"state": 15}` | Seen once after a boundary recording |
| `correct_map` | `{}` | The app's map-drift correction. Refused with state −5 "yarbo rtk status is not 4" without a fixed RTK; never sent by the panel ([below](#map-drift-correction-correct_map), ADR 0027) |
| `set_plan_roller` | `{"state": 99}` | Docked capture: sent by an owner's app 3.20.2, reply state 0, "set roller cb", `data {"state": <bool>}`. **[static read]** (app 3.20.2): 99 reads the plan roller's state (the bool); 0 and 1 set it, from the app's admin page and its plow settings, with no reply awaited. Refused by the app for the after-sale role only (above). Never sent by the panel |
| `bag_record` | `{"data": -99}` | Docked capture: reply state 0 with empty `data`. What it does is not known; never sent by the panel |
| `device_control` | `{"type": "uplink_mode", "mode": "pb", "id", "ttl_s", "app_ver"}` | Docked capture, app 3.20.2. **Inferred** from its keys: a request to change how the robot sends its data (`pb` perhaps protobuf). The robot refused it: state −1, a message in Chinese meaning "unsupported command type: uplink_mode". Never sent by the panel |

`emergency_unlock {"confirm": 1}` **[static read]** (app 3.20.2): the app's unlock for the emergency stop's software
lock (`BodyMsg.body_stop_button_state` 3, `robot-states.md`), sent only when a person taps Unlock; it waits 15 s for a
reply. Not captured. **The panel never sends it** (#236) and has no way to: it is in none of the lists of what may be
sent, and `tests/test_estop.py` keeps it out. Clearing a stop is for a person at the robot or in the Yarbo app.

Restart and shut down, from the app's Settings (**Restart Yarbo System**, **Shutdown Yarbo**). The panel sends the
restart (#55) and never the shut down: once off, nothing can switch the robot back on remotely.

| Command | Payload | Notes |
|---|---|---|
| `restart_container` | `{}` | Restart the robot's system. Seen from the app; **[static read]** it waits 15 s for a reply. Reply: `{"data": "", "msg": "Container restarted successfully.", "state": 0}` (a third-party tool's record, firmware 3.14.11: **unverified**, not a capture of the app or the SDK). Then the robot is silent for about 100–120 s and comes back by itself, awake and idle; seen on firmware V3.14.41 over the cloud, the panel heard it again with nothing done |
| `shutdown` | `{}` | **[static read]**: shut the robot down; waits 15 s for a reply |

The panel's Restart (Robot → Health → Firmware, `control.CATALOGUE`): a person only, the robot on its charger, no plan
open (a paused one included), no write or firmware update under way, and no start this panel sent still waiting to
show. It is confirmed by its reply; a reply with a non-zero `state` ends it there. From the send until the robot has
been seen quiet (nothing for 30 s) and is then heard again, at most 5 minutes, starts, resumes and every write to the
robot are refused ("Not restarting", "the robot is restarting") and Live shows **Restarting**. A robot that never goes
quiet is held the full 5 minutes and Events say it may not have restarted. Two minutes after the robot is back, and
once a full report from after its return has arrived, the panel looks at `charging_status`: one record (the
third-party tool's, on a local broker; **unverified**) has the robot coming back with its charging off, so a robot that
was on its charger and now reports none is notified ("switch wireless charging on in the Yarbo app"). The panel sends
nothing to switch it back on. A panel restart while the robot restarts loses the follow-up (no "back" event, no
charging look); "Robot online" still holds starts until the robot reports again.

`set_working_state {"state":1}` [observed]: the app sends it about every 4 s while it is open. The robot streams its
cameras only while someone sends it: with `smart_vision_control` on and no keep-awake it publishes nothing. The app
switches the cameras off when it goes to the background. The panel sends it only for the Cameras tile, state 1 only,
through the controller like any command, at most 15 min per press of play (design.md §13).

What the app's code adds **[static read]**:

- **Keep-awake.** In 3.19.10 a timer sends `set_working_state {"state":1}` every 4 s for as long as the app's MQTT
  session is connected or the phone is linked over Bluetooth, on every screen, and the app sends one more on each
  `heart_beat` with `working_state` 0. It goes through the cloud when connected, else over Bluetooth, else not at
  all. It is the app's only wake command. 3.19.7 had no fixed timer: it sent the wake, throttled, on robot messages
  and on heartbeats.
- **The app's assistant ("Yarbie")**, new in 3.19.10, can send `cmd_vel` (spoken "move forward", "turn", "back up",
  repeated every 200 ms), `start_plan` with a start percent, `stop`, `cmd_recharge`, `light_ctrl`, `cmd_buzzer`,
  `set_sound_param`, `mower_speed_cmd {"state": n}`, a blade-height command, `correct_map` and `set_working_state`.
  So a `cmd_vel` or `start_plan` seen on the robot's `app/` topics need not come from a person's joystick or plan
  screen. Whether the assistant is switched on for every user is not known. The panel still never sends `cmd_vel`
  (ADR 0002).
- **Calibration status.** 3.19.10 listens on `snowbot/{SN}/device/odc_calib_state` for `{state, code}`, where `state`
  can be `"rejected"` and `code` can be `"BUSY"`. What it calibrates is not confirmed, and no robot has been seen
  sending it. While the Bluetooth link is up, it is one of three device topics the app still takes from the cloud
  (with `data_feedback` and `ota_feedback`).
- 3.19.10 adds and removes no `app/` command names, and its telemetry protobuf schema is the same as 3.19.7's.

### Map drift correction (`correct_map`)

**[static read]** (Yarbo app 3.20.2, the same command in 3.19.10; #326, ADR 0027). None of it is a capture.

- **Where.** The map view's More menu, "Correct Map Drift". The app's assistant can send it too (it opens the yard
  page and sends the command). After the owner changes the positioning service, the app's guide says the change
  causes map drift and tells them to pick Correct Map Drift.
- **What it sends.** `correct_map {}`, alone: no robot backup first, no read before or after, no other command. In
  this path there is no confirm; the app carries a confirm text (the docking station not moved, the robot parked on
  it, a strong RTK signal) that no code was found to show. A loading spinner covers the wait, 15 s for the reply.
- **The reply.** State 0 ends it with nothing shown (the app's "Map drift corrected" text is used by no code found).
  −3 is shown as a charging station read error, −4 as the robot not charging, −5 as no fixed RTK signal; any other
  non-zero state shows the reply's message.
- **Drift detected.** The app shows "Map drift detected, please correct before proceeding" (titled "Map Drift") when
  bit 53 of the robot's compact status word `bds` is 1 (counted as for the emergency stop's bits 36–37,
  `robot-states.md`). No named field for it was found in the JSON device message. The device message the panel
  receives through the cloud carries `bds` as a top-level whole number in some snapshots only (seen in the
  maintainer's recordings), so the panel holds the last value seen (`telemetry.map_drift`).
- **Inferred, not read:** what the robot changes. It most likely re-anchors the map to the dock as it now measures it
  (every feature moved at once) or moves the dock's recorded position. Whether a robot backup taken before it
  (`map_recovery`) restores the old map is not known.

The panel never sends it (ADR 0027).

### Waypoint navigation and Follow Me

**[static read]** (Yarbo app 3.20.2, the same commands in 3.19.10; #331, ADR 0028). None of it is a capture; the
panel sends none of these.

| Command | Payload | Notes |
|---|---|---|
| `start_way_point` | `{"points": [{x, y, phi}, ...]}` | Points in the map's local frame (metres, x west, y north, as a feature's `range`). No reply awaited. No blade or head command goes with it |
| `resume_way_point` | `{}` | From the paused plan card while a waypoint drive is paused. No reply awaited |
| `set_follow_state` | `{"state": 1}` / `{"state": 0}` | Follow Me on / off. While on, the app sends it again every 2 s. No reply awaited. The SDK has it too (`{"state": 1 if on else 0}`) |
| `hands_free_follow` | `{"state": ...}` | The Follow Me page's "Hands-Free Follow" switch: keep following with the phone's screen off ("use with caution", the app's text). Reply awaited 15 s |

- **Waypoints.** The owner taps a target on the map. Before sending, the app refuses a point inside a no-go zone
  ("Can not set waypoint in No-go Zone …") and one outside every area, pathway and patrol line ("Please set the
  coordinate points inside the map"); these are the app's checks, not known to be the robot's. It also shows its
  weak-RTK and tow-mode warnings, as before a plan. How many points one drive takes was not settled.
- **Follow Me (Beta)** lives on the camera page. The app's text says the robot follows a person using its own vision
  technology, so it is not following the phone's position. It warns that Follow Me is limited while a work plan runs,
  and that the camera screen does not work over cellular.
- **In the robot's state:** `StateMSG.on_mul_points` 1 is a waypoint drive (the app reads it as "at waypoints");
  `planning_paused` 13 is a paused one, titled "Waypoint Navigation" (`robot-states.md`). `StateMSG.robot_follow_state`
  is stored by the app with no reader found; the SDK presents it as an on/off "Follow Mode" (**inferred** 1 following,
  0 not).
- **What the panel does with them (ADR 0028):** a waypoint drive (`on_mul_points` 1, believed only off the charger
  with no plan under way, so a flag left over is not a drive) is its own activity and the guards act on it; pause 13 is named; Follow Me is named on Live with its activity unchanged. A
  run either one starts is stored with its kind.
- **Needs a capture:** whether the blades or the head run during either; whether a waypoint drive also shows in
  `on_going_planning`; what the robot does with a point in a no-go zone or off the map when no app checks it; what
  `stop` and `pause` do mid-drive.

## Device settings

The robot's own settings that are neither runs nor map writes (ADR 0024): Sentry Mode, the child lock, person
detection, the geo-fence alert, sound, and Find my Yarbo. Everything here is a **[static read]** of Yarbo app 3.20.2 unless it says
**inferred** or **needs a capture**; none of it has been captured from the app.

**First proof.** None of these has been sent to a robot yet. Each is in `control.UNPROVED`, so the page marks it
"untested on a robot" in its row and its confirm (AGENTS.md, ADR 0014). A maintainer's first send, with what was sent,
put back and read back, goes here as a **Replayed on a robot** line under the command; the command then comes out of
`control.UNPROVED`.

**Where the robot reports them.** In `StateMSG` (the device message and the `get_device_msg` reply), each stored by
the app only when the key is present:

| Key | Type the app reads | Meaning |
|---|---|---|
| `sentry_mode_status` | bool | Sentry Mode on. Also at the top level of `DeviceMSG`, read the same way |
| `child_lock_status` | bool | The robot's own child lock (see below) |
| `person_detect_status` | int | Person detection: 1 on, 0 off. In tow mode the app shows a work-preference flag instead |
| `enable_sound` | bool | Sound on |
| `volume` | double, 0.0–1.0 | The app shows it ×100 as a percentage |
| `voice_locale` | string | The voice: `en`, `en_amanda` (shown "English (Amanda)") or `japanese`; the app reads `auto` as `en` |

`is_pedestrian` and `is_animal` in the same message are live "seen now" flags, not the person detection setting.
The robot reports these keys. The panel treats a missing key as unknown, never as off. The panel reads all six (`telemetry.DEVICE_SETTINGS`), each from the
last message that carried it, and treats a value of another type, or one older than the Robot online limit, as
unknown.

**Sentry Mode.** The app switches it with `set_sentry_mode {"state": <bool>}` and waits 15 s for a reply (state 0 is
success). While it is on, the app covers its whole home screen and leaves only Smart Vision (the cameras), Find my
Yarbo and a Turn Off Sentry Mode button. What the robot itself refuses while it is on **needs a capture**: the app
only hides its own controls. So the panel holds starts and resumes itself while it reads Sentry Mode on (the "Sentry
Mode off" start check, ADR 0024); Pause, Stop and Return to dock still go.

The panel sends `set_sentry_mode` both ways (`control.CATALOGUE`, `app/devicesettings.py`), for a person at the panel
only, after a danger confirm, behind the map-writing switch and the route but not the charger. What the robot does
with Sentry Mode switched on mid-plan **needs a capture**, so on goes only with no plan open (a paused one included;
unknown refuses), no start of the panel's still settling and the robot's planning flag (`on_going_planning`) down
(0, or a negative last-plan error code; missing or not a whole number refuses); off goes any time. The panel reads
`sentry_mode_status` back from a report after the save; a value it can't read counts as not reported (unverified),
never as a mismatch. On a refusal or a mismatch in the same save it puts back what took, except person detection,
which stays on: the result names it in `kept_on`. From the moment it sends Sentry Mode on, the panel treats Sentry
Mode as on (the start check refuses every start and resume, from anyone) until a report stored after the send says
what the robot has, as true or false. A reply with a state other than 0, or a send that never went out, ends that at once; a reply that
never comes leaves it until a later report. If the robot reports nothing more, it ends after the Robot online limit,
when the last report is stale too, so Sentry Mode reads as unknown and the unknown rule holds the start instead.

Every switch in the Protections card and the geo-fence alert needs the page's confirm: the save carries
`confirm: true` (danger or plain, as below) and the server answers 400 without it.

**Child lock.** Two locks share the name. On every model except the Yarbo Mini (`YarboMini`, `YarboMiniLadar`, by
the serial: [The robot's body from its serial](#the-robots-body-from-its-serial)) the app's switch is a lock in the
phone only and sends nothing. Only on a Mini does the app send `set_child_lock {"state": <bool>}` (reply awaited 15
s). Whether another model takes the command **needs a capture**. The panel shows `child_lock_status` on every model
and sends `set_child_lock` both ways only to a Yarbo Mini (the "Yarbo Mini only" check: an unknown model refuses), as
Sentry Mode: a person, a danger confirm, on only with no plan open, read back. **Untested on a robot**: nobody here
has a Mini.

**Person detection.** `set_person_detect {"state": 1|0}` (reply awaited 15 s). The panel sends only
`{"state": 1}` (on), for a person, with the plain confirm, and reads `person_detect_status` back; off stays in the
Yarbo app, and a put-back never switches it off.

**Geo-fence alert.** Device settings → General → Geo Fence has a switch, "When enabled, you will receive a
notification if Yarbo exits the Geo-fence." It sets `enable_elec_fence` (bool; absent reads as false) in the global
settings record and saves the record with `save_global_params`, as the Work Preference page does ([Global
settings](map-writes.md)). The panel switches it on only (`app/geofence.py`, a caller of `app/globalrecord.py` with
that one key and the value `true`): a person, the plain confirm, on the charger with no plan, read back and the record
put back on a mismatch. Off stays in the Yarbo app. The fence itself (`save_elec_fence`) is not sent.

**Sound** (`control.CATALOGUE`, `app/devicesettings.py`): `set_sound_param` carries only the keys given, and the app
sends two shapes, each awaited 15 s (reply state 0 is success):

| What changes | Payload |
|---|---|
| Sound on/off, or the volume | `{"enable": <bool>, "vol": <0.0–1.0, rounded to 2 places>, "mode": 0}`: the one not changed as the robot has it |
| The voice | `{"voice_locale": "en" \| "en_amanda" \| "japanese"}` alone |

`mode` is always 0 from every caller in the app; other values **need a capture**, as do whether the robot clamps or
refuses a `vol` outside 0–1, whether it takes `voice_locale` in the same message as the pair (the app never combines
them), and whether its reply carries the new values. The app skips a send when nothing changed.

The panel sends exactly those two shapes and nothing else (`control.sound_problem`: no `mode` from a caller, nothing
rounded into range), for a person at the panel only, behind the map-writing switch and the route but not the charger
(ADR 0024). The page shows the volume as a whole percentage. A save of both the pair and the voice sends the pair
first. It then reads the robot's state (`get_device_msg`) until `enable_sound`, `volume` and `voice_locale` from after
the send match, for up to 20 s; a mismatch sends the old values back the same way and reads again; no report after
the send is "saved, not checked". A reply with a state other than 0 to the first message ends the save there.

**Find my Yarbo** (`control.CATALOGUE`): `song_cmd {"song_name": "find yarbo"}` plays the robot's locating sound and
`song_cmd {"song_name": "null"}` (the four-letter string, not JSON null) stops it. Fire and forget: the app awaits no
reply, and keeps "playing" only on its own page. Whether the robot stops by itself, and whether it reports a playing
state, **needs a capture**. `cmd_buzzer {"state", "timeStamp"}` is a different thing, a debug hold-to-honk the app
re-sends every 200 ms while a button is held; the panel never sends it.

The panel sends Find my Yarbo as the app does, for a person at the panel only, behind the map-writing switch and the
route but not the charger (ADR 0024), and never while a restart is under way. It shows only that it was sent.

### No-charging periods: the app's writes

**[static read]** (Yarbo app 3.20.2; #324, ADR 0029). The read, `read_no_charge_period`, and the period's shape are
under [Read commands](#read-commands). None of the writes is a capture. The panel sends all three, as the app does,
from Robot → Settings → Charging (`app/nocharge.py`, ADR 0029), each marked untested on a robot until its first
proof (a new period, switched off, at a free id; then switching, changing and deleting it). **Replayed on a robot:**
not yet.

| Action | Command | Payload |
|---|---|---|
| Add or change | `save_no_charge_period` | One period: `{id, start_time "HH:MM:00", end_time "HH:MM:00", enable, timezone "±H:MM"}` |
| Switch on or off | `enable_no_charge_period` | `{id, enable}` |
| Delete | `del_no_charge_period` | `{id}` |

- Each waits 15 s for a reply, and the app reads the list again after it.
- A new period takes the lowest free id from 1; a change sends the period's own id. Seconds are always 00, and
  `timezone` is the phone's UTC offset at the save, hours unpadded ("-5:00", "+5:30").
- The page is reached only from Work Preference with a mower, Mower Pro, Lawn Mini or plower head attached. Its delete
  asks no question.
- When `charging_status` turns 4 the app offers to charge anyway: `wireless_charging_cmd {"cmd": 0}` then `{"cmd": 2}`
  (above). What `cmd` 2 does was not read.
- **Needs a capture:** whether the robot keeps a period with the snow blower attached, whether it uses the stored
  `timezone` or its own offset, and what it does with a period changed while it is inside one.

## Plan order (`sort_plan`)

**[static read]** (Yarbo app 3.20.2; #325, ADR 0033). `sort_plan {"ids": [every plan id, in the new order]}`, the
whole list, not only the plan moved. The app checks nothing first, applies the move on screen, and puts its list
back if the reply fails (−1 "failed to sort plan", −2 unknown); it does not read the plans again. **Inferred:** the
order only changes how the list is shown. The panel sends it from Map Studio → Plans (↑, ↓ or a drag), reads the
plans back, and reports a different order without sending anything back. **Replayed on a robot:** not yet.

## Charging points

**[static read]** (Yarbo app 3.20.2; #327). The map's `allchargingData` is a list of `{id, name, enable,
chargingPoint {x, y, phi}, startPoint {x, y, phi}, straightPhi, hasChargingStation}`; the points are in the map's
frame and units (**inferred**, as a feature's `range`). The panel draws each charging point, its start point, the
heading of each (`chargingPoint.phi`; `straightPhi`, else `startPoint.phi`, read as the robot's own phi,
`telemetry.heading_deg`) and its name; a point with `enable` false is muted. The app changes them with
`cmd_charging_point`, `save_charging_point` and `del_charging_point`; the panel sends none of these.

## Smart Cover

**[static read]** (Yarbo app 3.20.2; #321, #322). Nothing here writes; the panel reads and shows.

- `read_sam_area_params {id}` and `read_sam_pathway_params {id}` answer `{id, first_clean_params, double_clean_params,
  clean_times, patrol_level, patrol_turn_mode, patrol_custom_push_freq, patrol_ped_or_ani, patrol_photo,
  single_alert_or_five_sec, detected_abnormal_push_options, turning_mode, mapping_module_type, custom_app_title,
  contract_dis, plan_speed, en_trimmer}`. A patrol line (a sidewalk with `head_type` 4) is read with
  `read_sidewalk_params {id}`; the app shows its turn mode, trimmer and speed.
- **Inferred:** an answer with `id` 0 means nothing is saved for that feature, as the mower and snow reads answer
  (captured). The app doesn't settle it: it never looks at the answer's `id`, and a save sets `id` to the feature's
  own. The panel says the answer came with id 0 and marks this as inferred.
- **Inferred:** Speed (`plan_speed`) and Trimmer (`en_trimmer`) can come both at the top of the answer and under
  `first_clean_params`; the panel shows the nested one when there is one, and marks the rows so.

  | Key | The app's meaning | Status |
  |---|---|---|
  | `patrol_level` | 1–4: Low, Medium, High, Customize | inferred from the widget's index |
  | `custom_app_title` | the custom level's name | |
  | `patrol_ped_or_ani` | 1 people, 2 animals, 3 both | inferred |
  | `single_alert_or_five_sec` | 1 Instant, 2 Continuously | |
  | `detected_abnormal_push_options` | bits: voice prompt, app push, email; 0 none | the bit order is inferred |
  | `patrol_custom_push_freq` | seconds (the app shows h, min or s) | |
  | `patrol_turn_mode` | zero-turn or three-point | values not read: shown raw |
  | `patrol_photo` | no page in the app sets it | shown raw |

- Patrol schedules are in `read_schedules` with `schedule_type` 4 (the decoding is tentative), with `week_day` and
  `end_time`; the Schedule page lists them apart, as made in the app.
- `snowbot/{sn}/device/patrol_feedback` carries one key the app reads, `is_out_elec_fence` (bool), for an "out of the
  electronic fence" warning: no detection type, photo or time. The panel records leaving and coming back as events,
  shows "Left its electronic fence" on Live and notifies. **Seen on a robot:** not yet. Detection alerts and photos
  reach the owner through Yarbo's own push and email (**inferred**, `detected_abnormal_push_options`), not this topic.

## Work Preferences of heads nobody here owns

Settings in the global settings record ([Global settings](map-writes.md#global-settings)) for the Leaf Blower and the
trimmer module (#328, #332), and the identity replay that is the record's first proof (ADR 0025). Everything here is a
**[static read]** (Yarbo app 3.20.2) unless it says **inferred**; none of it has been captured from the app, and
nobody here has either head, so every write here **needs a first send** on a robot with that head, reported by an
owner. Until then the panel marks each "untested on a robot" (`heads.untested`, ADR 0025) in its row, its confirm, its
events and the control log.

**Which head shows what.** The app's Work Preference page picks its rows by the head: the snow blower's (ADR 0022),
the mowers', the Leaf Blower's and the Smart Cover's; the app's Trimmer head type gets none. The Leaf Blower's page
shows only rows other heads share (auto light mode, recharge battery level, the recharging turn mode); its one row of
its own is on General Settings (below). The app's head list numbers the heads differently from `head_type`; the panel
uses `head_type` (2 Blower, 3 Mower, 4 Smart Cover, 5 Mower Pro, 99 Trimmer: `app/heads.py`).

### Leaf Blower: Obstacle Avoidance Mode

| App control | Key | Values |
|---|---|---|
| Obstacle Avoidance Mode (General Settings, shown only while the Leaf Blower is the head) | `enable_blower_bypass` | bool; absent reads as false. The app always sends it |

- The app flips the switch and saves the whole record at once (no Save button, no confirm, no busy check on this
  path). Its sister switches `enable_sam_bypass` (Smart Cover) and `enable_snowbot_bypass` (snow blower) work the
  same way; the panel does not offer them.
- What the robot does differently with it on is not known: "bypass" suggests going around an obstacle rather than
  stopping (**inferred**). It changes how the robot handles obstacles on later blower runs; writing it moves nothing.
- The blower's own global keys `max_blower_speed`, `stop_blower_speed` and `close_blower_battery` are not in the app's
  model, its texts or its save: three of the twelve keys the save leaves out. The app gives them no range, unit or
  control, so the panel builds nothing for them and never sends them.
- `blower_speed {vel}` is a direct blower motor command (it spins the impeller), not a setting. The panel never sends
  it.

### Trimmer

The trimmer is a module fitted to a Mower or Mower Pro head or the Smart Cover, not a head swap in the app's settings.
The app shows its rows while `trimmer_comm_status` is 1 with the Mower or Mower Pro on, and with the Smart Cover on;
when the value turns 1 on a head that takes the trimmer, the app reads the global record again. On another head it
says only the mower module and the Smart Cover support the trimmer. The value is an int in the app's running status;
that it arrives in `RunningStatusMSG` is **inferred** from that name (the panel reads it there, as
`telemetry.DEVICE_SETTINGS` `trimmer_comm`), and a robot that never reports it keeps the trimmer's settings shut.

| App control | Key | Values |
|---|---|---|
| Trimmer (a switch: "Once enabled, the trimmer will start edge trimming.") | `en_trimmer` | bool or null; null shown off. Not the area's, pathway's or dead end's own `en_trimmer` |
| Trimming Moving Speed | `trimming_moving_speed` | double, three buttons: 0.1, 0.2, 0.3 (m/s). The button within 0.01 of the stored value is selected; none for anything else, 0.0 (absent) included |
| Line Feed Frequency | `trimmer_line_feed_frequency` | int, a stepper of 1 from 0 with no practical top; unit shown "min"; absent reads as 3 |
| (none) | `trimmer_blade_speed` | the app saves the constant 6500 on every save of the record, from any page, whatever it read |

- Each row changes the page's copy; the page's save sends the whole record with `save_global_params`, as for the snow
  blower's preferences.
- Before a Work Preference save the app checks the robot's planning and recharging state (planning idle at 0 or below
  or 5; recharging idle at 0 or below or 4) and, if either is busy, offers to halt and sends a pause first. The panel
  never pauses: it refuses the save while a plan or a recharge is under way.
- The app has no charger precondition for these saves; the panel's write gate (ADR 0017) applies anyway.
- `cmd_trimmer {mode, param}` is a direct trimmer motor command (it spins the line). The panel never sends it.

**The panel's saves** (`PUT /api/blower-preferences`, `PUT /api/trimmer-preferences`; `app/headprefs.py`, callers of
`app/globalrecord.py`). For a person at the panel only, with the page's danger confirm (`confirm: true`, 400 without
it), map writing on, the robot on its charger, no plan running (the planning flag down and known), no recharge under
way (`on_going_recharging` idle by the app's rule; unknown refuses), and by a report inside the Robot online limit the
Leaf Blower on the robot, or a Mower, Mower Pro or Smart Cover with `trimmer_comm_status` 1. Each changes only its own
keys, within the app's values, and tightens where the app's are open (ADR 0025): Line Feed Frequency 1 to 30 only, a
stored value outside that read-only; a Moving Speed the robot holds off the three choices other than 0.0 read-only.
`trimmer_blade_speed` is shown read-only and sent back as read, not as the app's 6500. **Needs a first send:** each
save, with an owner of the head.

### The identity replay

The global record is one per robot, so a changed save has no harmless test object (ADR 0025). Its first proof is the
identity replay (`POST /api/snow-preferences/replay`, `app/globalrecord.py` `replay`): under the writer's lock the
record is read fresh, kept in the panel's version history, sent back with `save_global_params` exactly as the panel
would save it unchanged (the save's 56 keys as read, `enable_charging_retry` as read when present), read back and
compared key by key, the left-out keys too; a read-back that differs puts the record back as read. It counts only
when the robot's reply confirms the save as well: a refused identity save reads back the same. The panel offers it
with the snow blower on the robot, docked with no plan, to a person after the danger confirm. It is marked untested
(`control.UNPROVED`, `global_params_replay`) until a maintainer records its first send here as a **Replayed on a
robot** line; `tests/test_head_prefs.py` keeps the mark and that line in step. **Needs a first send.**

### Open questions

1. `trimmer_line_feed_frequency`: what 0 means, the robot's own upper limit, and whether the unit is minutes ("min" is
   the app's display text only).
2. `enable_blower_bypass`: what the robot does differently (go around or stop), and whether the app describes it.
3. `trimmer_blade_speed`: whether the robot uses it, and whether the app's 6500 matters on a robot that holds another
   value.
4. Whether the robot takes, ignores or refuses a trimmer row saved with no trimmer fitted.
5. Where the robot reports `trimmer_comm_status` (**inferred** `RunningStatusMSG`).
6. The second save the app has for mower heads (a mower-only record, not traced): whether the mower page sends it
   with the trimmer rows.
7. An identity replay can't catch a key the robot ignores on a write: the first changed save still needs the owner's
   eyes on the app.

## Robot video (Agora)

The robot's cameras are not served on the LAN. The robot publishes each camera to Agora's real-time network, and the
phone app joins as a viewer with a token it asks Yarbo's cloud for. The panel uses this route (`design.md` §13)
for the Cameras tile. Evidence is a recorder that has run daily against one robot and a live check of the
token request, not a stored capture of the app, so each line is marked **[observed]** (seen working in that recorder or
check, with no capture to link) or **[unconfirmed]**. Nothing here is **[captured]**. A static read can show what the
app sends (ADR 0014), but what the robot does in reply needs evidence from traffic, so a capture is still wanted for
the observed lines.
No value here is real; serials, tokens, keys and salts are synthetic or shortened.
Lines marked **[static read]** say what the official app's code does (see Access control), not what was seen.

**Switching the view on.** The app publishes `smart_vision_control {"state":1}` on
`snowbot/{SN}/app/smart_vision_control` over the cloud broker (see the table above). The reply is "Smart vision
control command sent: N". No stream URL, SDP or token goes over MQTT. **[observed]** that the robot publishes
video after `{"state":1}`.
`{"state":0}` is the app's "off". **[observed]**: `{"state":0}` sent from another cloud session switched off the
official app's live view on the owner's phone, so it cuts the view for anyone else watching. **[unconfirmed,
untested]**: whether it changes anything during a run besides the live view (obstacle detection in particular).
That is why a client sends only `{"state":1}`: the panel's controller refuses any other state (`control.check`,
"Cameras on only") and leaves switching off to the robot or the app. `{"state":1}` is allowed idle or during a run,
with the same robot-online and route checks as pause, stop and dock. Only a person at the panel can send it (not
tokens, the MCP server, the scheduler or the guards), and only through the cloud broker, the panel's only route
(`ON_ONLY` in `app/link.py`).

**[static read]** The app sends `{"state":1}` when its camera screen opens and when it comes back from the
background, without waiting for the reply, and `{"state":0}` when the screen closes and when the app goes to the
background.

**Token request.** An authenticated POST to the cloud's *robot service*, a different host from the `data-api.yarbo.ai`
used for sign-in and broker discovery: an AWS API Gateway stage,
`https://4zx17x5q7l.execute-api.us-east-1.amazonaws.com/Stage` (`video.DEFAULT_SERVICE_URL`). The address is a fixed
string in the official Android app's package **[observed]**; without a sign-in the route answers code `A0230`
**[observed]**. The sign-in JWT, as `Authorization: Bearer <jwt>`, is accepted by it **[observed]**. Whether other
regions or accounts use another address is **[unconfirmed]**.

```
POST <robot-service>/yarbo/robot-service/robot/commonUser/getAgoraToken
Authorization: Bearer <jwt>

{"channel_name": "YB0000DEMO0001_middle_image", "sn": "YB0000DEMO0001", "uid": 888882}
```

```
{"code": "00000",
 "data": {"token": "007eJxSYmBg...", "key": "<hex>", "salt": "<base64>"},
 "message": "...", "sign": "..."}
```

- `code` `"00000"` is success. Any other code is an error with a `message`. **[observed]**
- `data.token` is an Agora AccessToken2 (`007` + base64 of zlib-compressed bytes). `data.key` and `data.salt` are the
  stream's encryption material. Together they give a live, decryptable view, so treat all three as secrets.
- **The App ID is not a response field.** It is the 32 hex characters embedded in the token (decompress the base64
  after `007` and match `[0-9a-f]{32}`). **[observed]** It belongs to Yarbo's Agora project. Never commit one.
- The token is minted for the `uid` in the request, so the viewer must join with exactly that `uid`.
- **Lifetime is not known** **[unconfirmed]**: the recorder fetches once per session and has not seen one expire.
- **Auth failures** **[observed]**: HTTP 401, and HTTP 200 with a body `code` of `A0230` (seen when every session was
  invalidated at once). A client should refresh its sign-in once and retry once.
- **What the official app sends** **[static read]**, the same in 3.19.7 and 3.19.10: one request with
  `"channel_name": "<SN>_*"` (a wildcard), `uid` as a decimal string and `"update_key": false`, then it joins all
  four camera channels with that one token. Whether the cloud grants a wildcard token to another client is
  **[unconfirmed]**; the recorder's one token per channel is what has been seen working.
- **Retries** **[static read]**: 3.19.10 makes up to 3 attempts, 400 ms apart, then tells the user they have no
  access to Smart Vision. 3.19.7 made one.

**Channels and uid.**

- One channel per camera: `<SN>_<cam>_image`, with `<cam>` one of `middle`, `left`, `right`, `back`. **[observed]**
  by the recorder, which asks for four tokens, one per channel. An older note that the channel is just the serial
  (one token) is **[unconfirmed]** and treated as stale.
- `uid` must be non-zero. **The robot publishes as uid 1**, so a viewer must use another non-zero uid.
  **[observed]** The recorder uses a fixed base plus a camera index.
- The app picks a random uid below 9,999,999 when the screen opens, and a new one, with a new token, when it comes
  back from the background. **[static read]**
- Which camera is which on the robot depends on the head fitted: `middle` is the front camera and what it sees
  changes with the head module. **[unconfirmed]** beyond the recorder's mower and leaf-blower use.

**Joining and decrypting.** **[observed]** with the native Agora SDK; **[unconfirmed]** with the browser SDK.

- The stream is encrypted. The recorder uses AES-128-GCM2 (Agora mode 7), with `key` as received and `salt`
  **base64-decoded to bytes** (the response carries it as base64 text).
- The app's code does the same **[static read]**: mode 7, `key` as received (not hex-decoded), `salt`
  base64-decoded to 32 bytes. With either one empty, it joins without turning encryption on.
- **A viewer must join as a broadcaster (host) to get video; it need not publish anything.** **[observed]** with
  the browser SDK: joined as audience, the tile saw the robot in the channel but no video, as an audience member is
  invisible to the other users; joined as host with nothing published, video arrived within seconds with the app
  closed. The official app joins as a broadcaster too (it has a talk-back microphone), and so does the recorder.
- **The robot stops publishing when the last broadcaster leaves.** **[observed]** After the only viewer left one
  camera's channel, it sent no video on the next camera's channel until `{"state":1}` was sent again, and a
  `{"state":1}` sent straight after the leave was lost (the robot stops a moment later); about 3 s after the leave it
  worked. A viewer that changes camera or rejoins for a new token waits that long, then sends it again.
- Frames arrive as H.264. The recorder also maps a codec id for HEVC, which has **[unconfirmed]** never been seen.
- With no publisher (robot asleep or the view not switched on) the join still succeeds and no video arrives. The
  recorder allows a couple of seconds after `{"state":1}` before expecting frames.
- The browser Web SDK needs the salt as a `Uint8Array`. **[unconfirmed]**
- Agora bills received minutes per stream to the owner of the App ID (Yarbo), not to the household. A client should
  watch one camera at a time and leave the channel when nobody is looking. There is no LAN route: a viewer on the home
  network still pulls the video from Agora.

## Low-confidence config

`read_low_cfd_config` returns `area_max_low_cfd_dis` (50 m: how far the robot may dead-reckon inside an area),
`path_max_low_cfd_dis` (10 m on boundaries and pathways), `draw_path_max_low_cfd_dis` (5 m while recording),
`enable_advanced_fusion`, `use_global_low_cfd_dis`, and each area's size in m². The size the robot reports for an
area can be the drawn polygon shrunk by about 0.3 m all round.

**[static read]** (Yarbo app 3.19.7): the app's matching write is `save_low_cfd_config`, a whole-config save; its
payload and the per-area `save_area_params` are in `map-writes.md` (Dead-reckoning limits). It waits 15 s for the reply.

## Validation facts

- An area recorded by driving can have 252 points (the largest seen), small self-crossing kinks (~0.3 m) and repeated
  points a few millimetres apart; the robot tolerates all of these.
- `slope_degrees` and `push_snow_dir` of 9999 mean "not set". Some `slope_degrees` hold uninitialised doubles (e.g.
  2.7e-312): send them back as read.

## The robot's body from its serial

**[static read]** (Yarbo app 3.20.2, its device rules): the app works out the robot's body, which it calls its
`DeviceVersion`, from the serial number alone; nothing is asked of the robot or the cloud. Counting the serial's
characters from 1:

- A serial shorter than 8 characters, or none, gives `UniversalBody` (the app notes whether it was missing or short).
- Characters 5 to 8 are a model code, matched whole first: `1701` YarboMini, `1901` YarboMiniLadar (the app's
  spelling), `0101` UniversalBody, `0103` Y40, `0104` Y40Series, `0105` Y40X.
- Otherwise characters 7 and 8 alone, which the app calls the legacy segment: `02` or `03` EssentialCore; `04`, `05`
  or `06` Y40Series.
- Anything else gives `EssentialCore` (the app notes whether the code was all digits).
- The app's robot-info object then turns YarboMini into YarboMiniLadar when the robot's list of Mini machine types
  has an entry containing `LIDAR`. Its checks built on this: "is23" is UniversalBody, "is24" EssentialCore, "is26"
  either Mini, "isY40Series" any of Y40, Y40Series and Y40X.

For example the synthetic `YB000002DEMO01` has the code `0002`: no whole match, so `02` gives EssentialCore. The demo
serial `YB0000DEMO0001` has `00DE`, which only the fall-back covers.

The panel follows the two tables (`app/robotbody.py`) but takes both fall-backs (a short serial, a code in neither
table) as **not known** rather than as the app's default body, and it doesn't read the Mini machine types. The serial
is read on the server only: a page gets the body's name, never the serial. Map Studio's Snow tab uses it for the auger
speed table and the deflector's degrees (`map-writes.md`, "Snow blower area settings").

## RTK at the dock

A docked, idle robot often shows GGA quality 1 (no RTK fix), `rtcm_age = -1` and every RTCM counter at zero. In recorded runs
the fix and corrections arrive once it leaves the dock, so RTK is not a useful start gate (see `design.md` §10.3).
