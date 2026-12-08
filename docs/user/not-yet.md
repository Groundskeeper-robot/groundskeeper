# Not capable of yet
<!-- order: 95 -->

What the panel cannot do today, and what would unlock it. A line goes when the feature lands.

| Cannot yet | What would unlock it |
|---|---|
| Add mowing areas | The app does this by driving the robot; the research is #310. Deleting one is in Map Studio |
| Change a no-vision zone's obstacle bypass | A capture of the app changing it (the panel shows its names, from the app's code) |
| Change fences, patrol lines or path memory (add, reshape, rename, delete) | Fences: the app adds and reshapes one fence and deletes them all at once, with no single delete or rename (#307). Patrol lines and path memory: written with the sidewalk's command but not replayed; change them in the Yarbo app. Until then those changes stay in the draft |
| See a blower area's settings (its tab says they are set in the Yarbo app); change a Smart Cover feature's settings (shown read only); change a snow pathway's Obstacle avoidance, a snow feature's turning mode or the chute angles (the Snow tab shows them read only) | Blower: a capture of the app reading and saving them. Smart Cover: a head here to prove a save on (ADR 0025). Snow: a capture of the app changing that switch or mode, to match the robot's values (#131) |
| Change a pathway's blade speed | Not planned while the Yarbo app has no control for it: the robot keeps a value, which the panel shows with Fine control |
| Change an area's own limit for driving without an RTK fix (Health changes the robot-wide ones) | The app saves it with a partial snow-settings save; whether the robot merges or replaces that is not known, so a replay on a test area first (#51) |
| Connect through the Yarbo app's newer cloud broker | A robot seen on it. Until then Robot → Health warns when the Yarbo app says the robot has moved there, since the panel may stop hearing it |
| Shut down the robot | Not planned: once it is off, nothing can switch it back on from afar. Restart is in Robot → Health |
| Map writes, backups and the safety switches from an AI assistant | Not planned: those stay in the panel, with you |
| Drive the robot by hand | Never: manual driving is blocked on purpose |
| Unlock the emergency stop | Never: that is for a person at the robot or in the Yarbo app; Live says how |
