# Not capable of yet
<!-- order: 95 -->

What the panel cannot do today, and what would unlock it. A line goes when the feature lands.

| Cannot yet | What would unlock it |
|---|---|
| Add or delete mowing areas | The app does this by driving the robot; a capture of that flow |
| Join an open Wi-Fi network | A capture of the app joining one: the robot accepts a join without a password, but the app's own message was not recorded (#56) |
| Change a no-vision zone's obstacle bypass | A capture of the app changing it (the panel shows its names, from the app's code) |
| Change fences, patrol lines or path memory (add, reshape, rename, delete) | Fences: only the app's delete-all has a sender, so nothing to copy yet. Patrol lines and path memory: written with the sidewalk's command but not replayed; change them in the Yarbo app. Until then those changes stay in the draft |
| An area's route pattern and boundary obstacle avoidance | Route pattern: building it (it lives on the area's own record, with two of its settings). Boundary obstacle avoidance: matching the app's switch to the robot's field (the sensor bits disagree with it on one area) |
| See a blower or Smart Cover area's settings (their tabs say they are set in the Yarbo app); change a snow pathway's Obstacle avoidance, a snow feature's turning mode or the chute angles (the Snow tab shows them read only) | Blower and Smart Cover: a capture of the app reading and saving them. Snow: a capture of the app changing that switch or mode, to match the robot's values (#131) |
| Change a pathway's blade speed | Not planned while the Yarbo app has no control for it: the robot keeps a value, which the panel shows with Fine control |
| Change an area's own limit for driving without an RTK fix (Health changes the robot-wide ones) | The app saves it with a partial snow-settings save; whether the robot merges or replaces that is not known, so a replay on a test area first (#51) |
| Connect through the Yarbo app's newer cloud broker | A robot seen on it. Until then Robot → Health warns when the Yarbo app says the robot has moved there, since the panel may stop hearing it |
| Shut down the robot | Not planned: once it is off, nothing can switch it back on from afar. Restart is in Robot → Health |
| Map writes, backups and the safety switches from an AI assistant | Not planned: those stay in the panel, with you |
| Drive the robot by hand | Never: manual driving is blocked on purpose |
| Unlock the emergency stop | Never: that is for a person at the robot or in the Yarbo app; Live says how |
