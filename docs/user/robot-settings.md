# Robot settings
<!-- order: 75 -->

Under **Robot → Settings**: the robot's own settings, the ones the Yarbo app changes on the robot itself. Pick a
section from the list on the left (on a phone, from the **Sections** fold at the top). Each section has its own
address, so a link such as [Driving without RTK](#robot/settings/rtk) opens it directly. The panel's own settings
(sign-in, safety, notifications and so on) stay under [Settings](#settings).

## How a section works

Every section is the same card:

- **Read from the robot just now** (or *N min ago*) says when the values were read. They are read again each time
  you open the section; **Refresh** reads them now. After 10 minutes the line turns amber, as the values may be
  out of date. In Security and Sound, when the robot does not answer (asleep, say), the line says **The robot did not
  answer: last reported N min ago** and shows what it last reported; a value it last reported more than two minutes
  before the section was opened or refreshed shows as unknown (it is not re-judged while the card stays open).
- Each row has its name, a line of help and its control. A row you have changed is marked **changed** and says what
  the robot has ("The robot has 10 m.").
- Changes wait in the card until you press **Save N changes to the robot**. Nothing is sent when you change a row
  or open another section, and the list on the left says how many changes wait ("2 changes not saved"). **Reset**
  drops them.
- Save lists the changes ("Auger in work plan: on → off") and asks first. A change that needs care asks with a
  warning. The robot gets its whole set of settings back as the Yarbo app sends it, with only your changes
  different; the panel reads it back, and if the robot kept something else it puts the old values back.
- What happened stays in the card and is read out by a screen reader. Whether the robot has your values, or its old ones
  back, is decided by reading the robot back, not by its reply. **saved**: the robot has them. **Not saved: the robot
  did not apply it** (or "did not take the change"): the robot kept its values and nothing was sent back; your changes
  wait, so Save again. **The robot did not keep the change**: it kept something else, and the old values were put back;
  **Try again** keeps your changes. **The old settings could not be put back**: check them in the Yarbo app; the card
  reads the robot again to show what it has now. **Saved, but not checked**: it was sent, but the robot did not answer
  the read-back, and it may have the change: **Refresh** to see what it has before you try again. **No answer from the
  panel**: whether it was saved is not known; the card reads the robot again and, once it has, clears the changes that
  were waiting, so check the values it shows before you change anything again. **Not saved** with another reason:
  "Nothing was sent" means the panel refused before sending anything.
- **Read-only**, with the reason, when saving cannot happen now. Saving needs map writing on
  ([Settings → Safety](#settings/safety)) and the robot on its charger with no plan. A single row can be read-only
  too, with its own reason: the panel only reads it, or it depends on another row. A change waiting on a row that
  is read-only after the robot is read again (dock snow throw direction, say, once the robot no longer allows it)
  is dropped.
- **The robot is offline** when the panel's link to it is down, or nothing has come from it for two minutes: the
  last values stay, read-only, until it is back.

## Snow preferences

Shown while the snow blower is on the robot; with another head, or none, the section says so. These are the six
snow blower settings from the Yarbo app's Work Preference page:

- **Auger in work plan:** off means the robot does not run the auger during a plan. Yarbo recommends that only when
  there is no snow.
- **Turn off auger at battery:** the battery level (10 to 15%) at which the robot stops the auger, to be sure it
  gets back to its charger.
- **Snow intake effect:** the app's slider from Performance (30) to Efficiency (55), in steps of 5. Read-only on a
  robot that does not offer it.
- **Auger anti-freeze:** on means the auger turns by itself for 2 seconds every 30 minutes so it does not freeze.
  Nobody starts those turns, so keep people and pets clear of the auger while it is on. Switching it on asks with a
  warning.
- **Dock clearing passes:** how many times the robot clears the snow around its charger (0, 1 or 2).
- **Dock snow throw direction:** where that snow goes: left, front or right, front being the lower side of the
  slope. Read-only while dock clearing passes is 0.

Saving these also needs the snow blower on the robot. Changes you made stay in the card while it is off, and the
section reads the robot again when it is back.

**Proof save** is a card of its own under the preferences. **Replay** saves the robot's settings back exactly as the
panel reads them, then reads them back and says whether they matched: a first check that the robot takes the panel's
save of these settings, with nothing changed. It asks with a red confirm, needs the same as a save (map writing on,
the robot on its charger with no plan, the snow blower on), and only a person at the panel can press it. The card
says **matched** when the robot confirmed the save and read back what it had; **Not proved** when the read-back
differed (the panel then puts the settings back as they were read) or the robot refused it; **Not proved yet** when
it could not be read back. Until a replay has been checked on a real robot the card says **untested on a robot**.

## Leaf blower and Trimmer

These two sections are for heads nobody working on the panel has: they are built from the Yarbo app's code and have
never been tried on a robot. Every row and every confirm says **untested on a robot**, every save asks with a red
confirm, and only a person at the panel can save them. As for the snow preferences, a save needs map writing on and
the robot on its charger, and it is refused while a plan or a recharge is under way (the Yarbo app would pause the
robot first; the panel does not). If the robot keeps something other than what was sent, the old settings are put
back, as for every section.

**Leaf blower** shows while the Leaf Blower is the head on the robot. **Obstacle avoidance mode** is the Yarbo app's
switch of that name (General settings). It changes how the robot handles obstacles on its later blower runs; what it
does differently is not known yet.

**Trimmer** shows while a Mower, Mower Pro or Smart Cover is the head on the robot; its settings can be saved only
when the robot reports a trimmer fitted (the section says so otherwise). The app's Trimmer head type has no settings
here.

- **Trimmer:** on, later plans trim along the edges with the trimmer's line spinning. This is the robot-wide switch;
  an area's own trimmer switch is in Map Studio.
- **Trimming moving speed:** 0.1, 0.2 or 0.3 m/s, how fast the robot drives while it trims. **not set** when the
  robot holds none of them yet. A robot that holds another value shows it read-only.
- **Line feed frequency:** how often the trimmer feeds out more line, in the app's minutes. The panel offers 1 to
  30; a value outside that, which the app allows, is shown read-only. What 0 means is not known yet.
- **Trimming blade speed** is shown only: the Yarbo app has no control for it. The panel sends back what the robot
  has (the app always sends 6500).

The Leaf Blower's speeds and battery limit, leaf piles, the blowing direction, the blower's area settings and the
trimmer's path memory, edges and calibration stay in the Yarbo app.

## Security

**Protections** shows the robot's own protections as the robot reports them, each **on**, **off** or **unknown**
(the robot had not reported it in the two minutes before the section was read, or sent a value the panel does not
know). Each saves as every section does, needs map writing on ([Settings → Safety](#settings/safety)) and the robot
online, but not the charger, and only a person at the panel can change them: not the scheduler, an assistant or an
API token.

Security, the geo-fence alert, Sound and Find my Yarbo are built from the Yarbo app's code and have not yet been
proved on a robot: each says **untested on a robot** in its row and in its confirm until its first send has been
checked on a real robot.

- **Sentry Mode:** the robot stays locked, connected and monitored while using little power. You can switch it on
  and off here; both ask with a red confirm that says what the robot will and won't do. It is switched on only with
  no plan open (running or paused), since what the robot does with it on mid-plan is not known yet; off goes any
  time. **While it is on, the panel refuses runs and resumes**, from you, the scheduler, an assistant, an API token
  and a guard's auto-resume alike, and the card says so. Stop, Pause and Return to dock still work. When the panel
  does not know whether it is on, it treats it as it treats an unknown emergency stop ([Safety](#help/safety)).
- **Child lock:** the robot's own lock of its controls. Only a Yarbo Mini takes it: on any other robot the row says
  why it is only shown (there the app's child lock is a lock in the phone). On a Mini it switches both ways as Sentry
  Mode does. It is **untested on a robot**.
- **Person detection:** the robot's own person detection. The panel only switches it **on**, with the plain confirm;
  switching it off stays in the Yarbo app. So it is never put back: if a save with it fails after person detection
  went on, the others are put back and person detection stays on, as the confirm and the result say. (If the save
  stops before person detection is sent, it stays as it was.)

**Geo-fence alert** is a card of its own: on, you get a notification if the robot leaves its geo-fence (the fence is
drawn in the Yarbo app). The panel only switches it **on**, with the plain confirm, and only with the robot on its
charger and no plan, as for the other settings kept in the robot's settings record. Off stays in the Yarbo app.

**Find my Yarbo** is its own card in this section. **Play sound** has the robot play its locating sound, as the
Yarbo app's Find my Yarbo does; **Stop sound** stops it. Neither moves the robot. The robot does not say whether it
played, so the card says only when the panel sent it ("Play sent 10:42"). It needs map writing on and the robot
online, but not the charger; otherwise the card says why and the buttons are off. The buttons stay off until the
section has read the robot and found nothing in the way: while it reads they say **Loading…**, and if the read fails
they say so, with **Try again**. Only a person at the panel can use it.

## Sound

The robot's voice and alerts, as in the Yarbo app: **Sound** on or off, **Volume** (a slider, 0 to 100%; the arrow keys
move it by 1%) and **Voice**
(English, English (Amanda) or Japanese). It saves as every section does, needs map writing on, and can be saved
with the robot anywhere, not only on its charger. The panel reads the robot back after a save and puts the old
values back if it did not keep the change. A value the robot reports in a form the panel can't read counts as not
reported, as for the protections: **Saved, but not checked**, and that value alone puts nothing back; a value the
robot did report differently (a changed volume, say) is still put back. Sound and volume save together,
so both are read-only while the robot has not reported one of them. Only a person at the panel can change these.

## Charging

**No-charging periods**, as the robot has them: each a daily time range in which it does not charge on its charger,
with whether it is on. A period that ends before it starts runs into the next day. The time is shown with its UTC
offset when that differs from your browser's. With a mower, Mower Pro, Lawn Mini or plower head on, the robot
on its charger and no plan open, they can be changed here as in the app (Work Preference), one period at a time:
**Add a period** (starts, ends, switched on or off), **Edit**, the switch, and **Delete**, each after a confirm.
Every change reads the list back: a change that didn't take is put back, an added period that reads back wrong is
deleted, and a period still listed after a delete is reported and not sent again. A new period takes your
panel's time zone, and a change keeps the period's own; with no `TZ` set the panel runs on UTC and adds none until
you set it. These writes are built from the Yarbo app's code and are **untested on a robot**: the card,
each confirm and each event say so. Only a person at the panel can change them, with map writing on. The section
shows the periods the robot reports; whether the robot keeps them when the head changes is
not known yet (the app only hides them with the snow blower on), so a period made for mowing may still hold charging
with the snow blower on. A run the panel starts still checks the battery first.

## Driving without RTK

How far the robot may drive on its own reckoning after it loses its RTK fix, before it stops: inside an area, along
a boundary or pathway, and while a map is drawn (whole metres, 0 to 100 m each). These are the Yarbo app's PPVS (Beta) settings
under Yarbo Lab. A longer distance asks with a warning, since the robot can drift off its path the further it
drives without RTK. The PPVS and Global apply switches are shown read-only, and the robot's own limits per area
(Map Studio shows them) are set in the Yarbo app; whether an area's own limits win over these is not known yet.
