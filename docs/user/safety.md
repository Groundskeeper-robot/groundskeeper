# Safety
<!-- order: 2 -->

The panel watches by default. It can act on the robot only through its switches, all **off** on a new install, all
in [Settings → Safety](#settings/safety).

## The switches

- **Control** lets the panel start, pause, resume, stop, send the robot home and restart it. Switching it on means
  typing ENABLE, and it is logged in Events.
- **Map writing** lets the panel change what the robot stores: Map Studio's map edits, plans, an area's,
  pathway's, sidewalk's or dead end's settings, deleting an area, robot backups, and on Robot → Health the
  driving-without-RTK limits, the snow blower's preferences and Wi-Fi. Also typed ENABLE, also logged.
- **Assistant commands** lets a connected AI assistant ([MCP](#help/mcp)) send the same commands as Control, when
  you ask it. Control must be on too, and an assistant can never override a check.

With control and map writing off, nothing the panel does can move the robot or change its map. Guards (below)
still notify.

## What every command passes

Eight commands act on the robot itself (changes to what it stores are under **Map writes**, below).
Five run commands: start a plan, pause, resume, stop, return to dock. Two serve only the Cameras tile, and only for a person at the panel: switching the robot's cameras on, and a
keep-awake (every 4 seconds while the tile is open, at most 15 minutes per **Open**). Both go through the Yarbo cloud
only, never on your network, and neither can switch anything off. The eighth is **Restart the robot**
([Health](#help/health)): a person only, with the robot on its charger, no plan open (not even a paused one), no
write or firmware update in progress and no start just sent. **Manual driving is blocked for good.**
Each one is checked, in order:

1. It is one of those commands.
2. Control is on.
3. The robot is online (data under 2 minutes old) and the panel can reach it through the Yarbo cloud.
4. For a start, also: the plan exists and is for the attached head, the robot reports its areas connected, no active
   error, enough battery, not already running, no firmware update in progress, the yard is clear on the cameras, the
   phone app is not driving it, the lawn is dry, and someone is home.
   A start part-way through the plan (**Start at** in the start confirmation) faces the same checks, plus one: the
   start point is a whole number from 0 to 99 (0 is the beginning), or the start is refused.
5. For a start or a resume: no map, settings or Wi-Fi change is being written to the robot (a Wi-Fi join can take
   a minute), the robot's emergency stop is off, its Sentry Mode is off, and no start or resume this panel sent, or
   tried to send, is still waiting to show in the robot's state (**No start just sent**: the robot can take a minute
   to show a plan running, so a second press in that time is refused, for everyone, until the robot reports the plan
   running and not paused or 3 minutes pass. A send that failed part-way holds too, since it may have gone out, and so
   does a start the robot refused. Once the plan has shown, a pause doesn't bring the hold back, so Resume goes). Pause, stop and return to dock never wait.

**Emergency stop off** is hard: pressed (the button on the robot) or locked (a software lock) refuses, for everyone.
The panel never unlocks it ([Live](#help/live) says how to clear it). When the robot has not reported it in the last
2 minutes, or sent a value the panel does not know, the check is not known: a person's start or resume goes ahead
with it listed; the scheduler's automatic start, an assistant, an API token and a resume after a guard pause are
refused. A window that asks first still sends its confirmation, with the check listed, and your confirmation starts
the plan as a person's start. If your robot never reports its emergency stop at all, only a person can start or
resume it: every automatic start and guard auto-resume is refused (Robot → Health shows it as unknown).

**Sentry Mode off** works the same way. Sentry Mode on refuses every start and resume, for everyone, with "Sentry
Mode is on: turn it off in Robot → Settings → Security or the Yarbo app". Unknown (not reported in the last 2
minutes, or a value the panel does not know) lets a person's start or resume go ahead with it listed and refuses the
scheduler, an assistant, an API token and a guard's auto-resume. If your robot never reports Sentry Mode, only a
person can start or resume it ([Robot → Settings → Security](#robot/settings/security) shows it as unknown).

Hard checks can never be overridden. A wet lawn is a soft check you can override by hand; the scheduler cannot.
**No firmware update in progress** is soft too: it fails while the robot has reported update progress between 0 and
100 % in the last 10 minutes (an update can restart the robot mid-run). The scheduler and an assistant cannot
override it.
**Areas connected** asks the robot, right before each start, whether it can reach every area of the plan, as the
Yarbo app does. Areas it reports not connected are named, and like the app the panel lets you start anyway: tick the
override in the start confirmation. The scheduler, an assistant and an API token are refused. Areas it reports not
valid on its map refuse every start, and the panel reads the map again. If the robot gives no clear answer (none in
15 seconds, a refusal, or the Yarbo app asking about other areas at the same moment) the check says it cannot tell:
your own start goes ahead, every other start is refused. If the robot's firmware never answers this check, every
scheduled, assistant and API token start is refused. Live's start checks reuse an answer (a refusal too) for up to a
minute and ask only while the robot is idle or on its charger with no plan; a start always asks again. An auto-start
window whose start got no clear answer tries again the next minute, until the window ends.
With the snow blower attached the lawn is not checked at all, for anyone: the list shows **Lawn dry** as "not for
the snow blower". That holds only while the robot has named the snow blower as its head within the last 2 minutes
(see Guards during a run). Every other check applies to every head.
With the snow blower or the Plower attached, or while the panel cannot tell which head is on, there is one more:
**Warm enough for snow**. Nothing starts below −25 °C, the lowest temperature Yarbo gives for the robot with the
Snow Blower, whoever asks. **Coldest snow start**
([Settings → Run rules](#settings/rules)) can set a warmer limit, never a colder one; below it the scheduler, an
assistant and an API token are refused and a person can override it. The temperature is Lawn conditions' newest
reading; with none taken in the last 30 minutes (a Home Assistant sensor that has stopped reporting counts as
none) those starts are refused too, and a person's start shows it as not known. A resume by a guard, an assistant
or a token checks it the same way; a person's resume does not.
**Plan is for the attached head** is hard. Each area carries labels saying which heads it is for, set in the Yarbo app
or in [Map Studio](#help/studio); a plan with an area labelled only for other heads than the one on the robot is
refused (a mow plan with the snow blower on, or a plan mixing lawn and snow areas with either head: split it in the
app). So is any start while the head isn't known (none reported in the last 2 minutes) or while an area's labels
can't be read. A start also checks the labels with the robot: if one was changed in the app since the panel last
read the map, that start is refused and the map is read again, so the next start judges the new labels.
Where the map itself can't say (a head with no label of its own such as the Plower, or no area of the plan
labelled) the check is listed as not known and doesn't block. A sidewalk in a plan counts as the snow blower's (a
Smart Cover patrol line as the Smart Cover's, a path memory as the trimmer's), and a plan with sidewalks needs their
head attached.
Every attempt, sent or refused, is in [Events](#events) with the checks it passed or failed.

## Guards during a run

Every 5 seconds during a run: a person or pet on a yard camera, rain starting, or everyone leaving home can pause
it, dock it, or just notify ([Settings → Run rules](#settings/rules)). With control off they only notify.

**Two people rules:** *Yard must be clear to start* (Before a run starts) only stops a start. The *person guard*
(During a run) acts on a run that is already going. Switching one off leaves the other as it is; Run rules says
so when only one is on, and a guard's alert and notice name the rule that acted.

**When the cameras can't be asked:** if Frigate is set up but stops answering during a run, the person guard can't
see the yard, so it can't notice anyone new; once that has lasted a minute you get one notification per run saying
so. The notice itself sends nothing to the robot: the cameras are a second opinion, and the robot's own person
detection still works. A hold the guard had already started for someone it saw stays as it is. The notice is only
sent while Frigate is set up, yard cameras are chosen and the person guard is on. An automatic start from a schedule
window also goes ahead without the cameras, as a start of yours would, and its notification says they couldn't be
asked.

**Your resume wins:** when you resume (from the panel or the app) while a guard is holding the robot for a person,
that guard leaves it alone until the detection ends; it applies again the next time someone appears.

**After dark:** a plan that stopped to charge heads back out by itself as soon as the battery is full, even at
night. When that happens between sunset and sunrise at your yard (worked out from the robot's map), the panel sends
it home again (Return to dock, the default) or just notifies you. Not when you sent it out yourself, and not when
it left before sunset. On the robot, Return to dock ends the plan; the next schedule window then starts it again
in the morning, once the run rules pass. If a plan stays open instead, every try to go out before sunrise is sent
home too.
Resuming after a guard is off unless you switch it on, because resuming starts the blades or the auger again.

**With the snow blower attached:** sleet and wet snow read as rain, and that is when it is needed. So the rain
guard only notifies, whatever it is set to (set to ignore, it stays silent), and stopping the run is your call.
The person guard and the everyone-left guard work as they do for mowing, by night as by day. This is fixed, not a
setting, and it applies only while the robot has named the snow blower as its head within the last 2 minutes: any
other head, no head, or no such report gets the mowing rules. With resume after a guard pause switched on, a pause
is not resumed while rain is still reported, unless the rain guard is set to ignore; at night it is resumed as it
would be by day.

Snow is also cleared when it falls, often at night, so the after-dark guard does not apply to a snow run at all: a
clear that stopped to charge goes back out and finishes, with no notice. That holds for the whole run once the robot
has named the snow blower during it, through a loss of contact too. Every other run keeps the guard as you set it.

## Map writes

The robot must be docked and idle: on its charger, with no plan running. That goes for every write: the map, plans,
an area's, pathway's, sidewalk's or dead end's settings, deleting an area, the driving-without-RTK limits, the snow
blower's preferences, restoring a backup and changing Wi-Fi. A robot standing idle out in the yard is refused, and
so is one whose charging state the panel doesn't know. Only saving, renaming and deleting a robot backup may go off
the charger or during a plan. Every write is read back and compared; on any mismatch everything sent is undone, with
these exceptions, so check the result the panel shows. A deleted area comes back only by restoring a whole robot
backup ([Map Studio](#help/studio)). A deleted sidewalk that is put back is a new sidewalk, without its links or snow
settings: add it to its plans again. A backup restore is not undone; what didn't match is listed, but the pathway
links are compared only when the mowing settings are restored too and the map can be read afterwards, so check them in
Map Studio. A Wi-Fi join or forget is not undone either (putting a network back needs its password): if the result
says the robot is on another network, or the network is still saved, check the robot's connection. A map edit from
Map Studio that can't be read back is undone, and the result says whether the undo worked. Any other write (settings,
plans, deleting an area, the driving-without-RTK limits, the snow preferences) that was sent but couldn't be read back
says so, and that write is not undone: reload and check it before trying again, since the robot may have kept the
change. A save of a pathway's or dead end's settings, of snow settings, of the driving-without-RTK limits or the snow
preferences, or of a plan, that the robot didn't take at all, so that it still has what it had, is reported as not
applied, and nothing is sent back.

A start and a write from this panel never overlap. A start or resume waits for a write in progress to finish, and
is refused if a write ran while its checks were being read (try it again). In the
other direction, after a start or resume goes out, writes wait until the robot shows the plan running (it can take a
few seconds), or for 3 minutes if it never does. Just before a write sends its first command, the panel also asks
again that no plan is running and the robot is still on its charger, since reading the map first can take a while.
A write refused this way says so and sends nothing. Once a write has started it is never cut short, and putting
things back after a failed write is never held back. Starts from the Yarbo app aren't covered: the panel only knows
about them once the robot reports the plan.
