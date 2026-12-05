# 0018. The after-dark guard is not for a snow run

- **Status:** Accepted
- **Date:** 2026-12-05
- **Links:** #239, ADR 0005, ADR 0009, ADR 0016

## Context
The after-dark guard acts on one event: a plan that stopped to charge heads back out by itself between sunset and
sunrise at the yard, with no person's command around the departure. It then holds until sunrise, and its default is
Return to dock. It was written for the mower: blades turning on a lawn at an hour nobody chose. ADR 0009 kept it for
every head and said to revisit it for snow.

A snow blower runs when it snows, and that is often at night. In winter "after dark" also starts in the late
afternoon, so a clear that stops to charge and goes out again in the dark is the usual case, not the odd one. On the
robot, Return to dock ends the plan: the drive is left part cleared and the next window starts the plan from the
beginning. A notice instead would tell the owner, every snowy night, what they already expect. The only way round the
guard was to set it to ignore, which takes it off the mower too.

## Decision
- **For a snow run, the after-dark guard does not apply.** Nothing is sent and nothing is notified, whatever the
  guard is set to.
- **A snow run is an open run in which a message has named the snow blower** (head type 1), and no later message has
  named anything else. It is judged for the run, not by a fresh report: a head change ends a run, so the head cannot
  change inside one, and a dropout in the middle of a clear must not bring the guard back.
- **Every other run keeps the owner's setting** (fail closed): the mowers, the leaf blower, the Smart Cover, the
  Plower, no head, a run whose reports have not named a head since it began, and a plan with no run recorded.
- **ADR 0009's fresh-report rule is untouched** for Lawn dry and the rain guard, which act on what is attached now.
- **Fixed in code, not a setting,** as ADR 0009 requires: no setting decides which rule a head relaxes.
- **Nothing else is relaxed at night.** The person guard, the everyone-left guard, the yard-clear check, presence,
  the phone-app check and every start check apply to a snow run in the dark as they do by day. Resuming after a guard
  stays opt-in (ADR 0005).
- **This does not start anything.** Which snow windows may start the robot by themselves is ADR 0016's decision; this
  one is only about a plan that is already running.
- This replaces what ADR 0009 says about the after-dark guard, which it kept for every head. The rest of ADR 0009
  stands.

## Weighed and not taken
- **Notify instead of dock** (the rain guard's rule, and #239's suggestion). A notice on every night clear says
  nothing the owner does not know, and people stop reading a notice that always comes.
- **A setting of its own for the snow blower.** A second after-dark setting, and a setting that decides whether a
  head keeps a rule, which ADR 0009 rules out.
- **Dock unless the plan was started in the dark** (by a night window, or by a person after sunset). It would still
  send home an afternoon clear that runs into dusk, and the guard would have to know how each plan was started.

## Consequences
- A night clear finishes, charging breaks included, with no word from this guard.
- The mower keeps Return to dock while the same owner clears snow at night; nobody has to weaken the mower's guard
  to get a drive cleared.
- An owner who wants the snow blower home at night has no setting for it; they keep snow windows to the day.
- Two rules now read the head two ways. Through a long dropout the rain guard treats the head as unknown and acts,
  while this guard still knows the run is a snow run.
- After a panel restart in the middle of a snow run the full rule applies until the robot's first report names its
  head, usually a few seconds.
- The guard is not active for a snow run, so it holds back nothing else: where an owner has switched on resuming
  after a guard, a snow run that the person guard pauses at night is resumed once the yard is clear, as by day.
- The Plower is not relaxed: ADR 0009 lets only head type 1 relax a rule, and no Plower has been seen on a robot.
  Revisit when one is.
- A snow plan can include sidewalks, where people outside the household walk. At night the person guard and the
  yard-clear check are what watch for them, and they see only what the yard's cameras cover.

## Enforced by
`app/ops.py` (`_guard_tick`, `_snow_run`), `app/recorder.py` (`_head_swapped`: a head change ends the run),
`tests/test_runs.py` (the after-dark guard for each head and through a dropout), and the wording in
`docs/user/safety.md` and Settings → Run rules (`web/settings.js`).
