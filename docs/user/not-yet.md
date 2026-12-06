# Not capable of yet
<!-- order: 95 -->

What the panel cannot do today, and what would unlock it. A line goes when the feature lands.

| Cannot yet | What would unlock it |
|---|---|
| Add or delete mowing areas | The app does this by driving the robot; a capture of that flow |
| Join an open Wi-Fi network | A capture of the app joining one: the robot accepts a join without a password, but the app's own message was not recorded (#56) |
| Change a no-vision zone's obstacle bypass | A capture of the app changing it (the panel shows its names, from the app's code) |
| Change fences, patrol lines or path memory (add, reshape, rename, delete) | Fences: only the app's delete-all has a sender, so nothing to copy yet. Patrol lines and path memory: written with the sidewalk's command but not replayed; change them in the Yarbo app. Until then those changes stay in the draft |
| Some area settings: mowing height, obstacle avoidance mode, boundary obstacle avoidance, perimeter direction, turning mode, module gap, route pattern, target height | Changing one at a time in the app with "Record an app edit" running, to match the robot's numbers |
| See a blower or Smart Cover area's settings (their tabs say they are set in the Yarbo app); change a snow pathway's Obstacle avoidance, a snow feature's turning mode or the chute angles (the Snow tab shows them read only) | Blower and Smart Cover: a capture of the app reading and saving them. Snow: a capture of the app changing that switch or mode, to match the robot's values (#131) |
| Pathway blade height and blade speed | Changing one pathway's blade height or speed in the app with the panel running |
| Change how far the robot drives without an RTK fix (50 m in an area, 10 m on pathways) | The commands are known from a static read of the app (`save_low_cfd_config`, and `save_area_params` per area); a build and a replay on the robot (#51). The panel already shows the values per area |
| Connect through the Yarbo app's newer cloud broker | A robot seen on it. Until then Robot → Health warns when the Yarbo app says the robot has moved there, since the panel may stop hearing it |
| Shut down the robot | Not planned: once it is off, nothing can switch it back on from afar. Restart is in Robot → Health |
| Map writes, backups and the safety switches from an AI assistant | Not planned: those stay in the panel, with you |
| Drive the robot by hand | Never: manual driving is blocked on purpose |
| Unlock the emergency stop | Never: that is for a person at the robot or in the Yarbo app; Live says how |
