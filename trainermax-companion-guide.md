# TrainerMax companion analytics

## Ownership and paths

- Host: this Beelink, `192.168.10.217`; no remote SSH is needed.
- Repository: `/home/pi/trainer_max`.
- Companion: `/home/pi/trainer_max/companion/strava-proxy`.
- Compose service: `strava-proxy`; container: `trainermax-strava-proxy`.
- Web UI: `http://192.168.10.217:8093` (container port 8080).
- SQLite: `companion/strava-proxy/data/rides.db`, WAL mode.
- Credentials: companion `.env` and `data/tokens.json`; do not print their contents.
- Product/data-flow guide: `/home/pi/trainer_max/companion/WEB_COMPANION_PLAN.md`.
- Current implementation/runbook: `/home/pi/trainer_max/companion/strava-proxy/README.md`.

The same container owns Strava OAuth/uploads, Android ride sync, outdoor imports,
analytics and static web pages. Android owns locally recorded rides; Strava supplies
imported rides. Restarting this container briefly interrupts all those endpoints.

## Altitude comparison status

**Deployed 2026-09-14.** The companion image and additive SQLite metadata schema are live.
The follow-up UI revision is also live: the laps/intervals table has a compact **aNP**
column beside NP. Reference elevation/acclimatization controls are under **⚙ Settings**;
tapping an aNP value opens elevation, coverage and calculation details. The standalone
altitude section is removed. Phone and desktop browser checks passed, including the
live latest ride's Lap 2 value of 269 W. The subsequent NP/pause fix (method version 2)
is also deployed: NP and aNP share the original lap importer's partial-startup rolling
window method, recorded zero watts are retained, and supported recording gaps are
excluded from coverage. The table and detail popup use the same NP baseline. No
additional schema change or stored lap-metric rewrite was needed for this fix.
All 33 backend/API tests passed; the live phone UI, health endpoint and real ride
comparison passed without browser errors. Brad's explicit historical lap-timing
backfill was started and is processing in rate-limited batches. New rides continue
importing within that job's request budget; this avoids blocking normal syncing for
the duration of a long backfill.

Deployment recovery artifacts:

- Consistent SQLite backup and manifest: `/home/pi/backups/trainermax/20260914T190817Z/`.
- Backup `quick_check`: `ok`; 1,842 rides, 9,070,882 samples, 9,966 interval rows.
- Prior image tag: `trainermax-companion:pre-altitude-20260914t190817z`.
- Current image: `sha256:355bb438b70fd9c1e09336e9b1d5190a1c9eb67b858332ae569fa5decf2e4212`.
- NP/pause fix backup: `/home/pi/backups/trainermax/20260915T001422Z-np-pause/` (UTC timestamp; deployment was September 14 local time). SQLite quick check passed.
- NP/pause rollback tag: `trainermax-companion:pre-np-pause-20260915t001422z`.
- UI revision backup: `/home/pi/backups/trainermax/20260914T192746Z-anp-ui/` (SQLite quick check `ok`).
- UI rollback tag: `trainermax-companion:pre-anp-ui-20260914t192746z`.
- The historical timing job was explicitly resumed after the UI deployment; previously
  saved timing is retained and skipped on the next batch.
- Existing lap metrics compared with the backup: no differences.

Latest ride `strava-20175105632` synced during deployment. Lap 2 (45:08) has 100%
paired coverage and average elevation 6,601 ft: 259 W measured → 267 W equivalent
at 5,000 ft; NP 261 → 269 W under the acclimatized model. Under method 2 the three
laps show NP/aNP 211/212, 261/269 and 163/163 W. Lap 3 has 2,607 paired seconds and
622 inferred paused seconds (10:07 at the summit, plus 0:15 later); its coverage is
100%, and the whole ride's coverage is also 100%. Every recorded sample has altitude.

Pause inference requires both gap endpoints to have not-moving flags, zero power,
speed <=1 m/s, and elevation within 15 m. Only missing seconds are excluded; recorded
stopped samples remain in NP. Unknown gaps and actual missing channels still count
against coverage. The elapsed-time chart is unchanged. The privacy-minimized ride
fixture and synthetic contradictory-evidence tests cover these cases.

The new comparison uses time-weighted altitude and sample-level power adjustment
relative to 5,000 ft by default, with selectable acclimatization assumptions. Both
measured and estimated average/NP use matched valid time. Missing data is flagged;
indoor/virtual rides use physical trainer elevation. Exact lap offsets and environment
metadata are saved on new imports. Existing laps need the explicit
metadata backfill described in the companion README.

## Running mirror (runs.db) — race-predictor groundwork

**Deployed 2026-09-26.** Separate SQLite `companion/strava-proxy/data/runs.db` (never
touches rides.db) fed by `run_import.py` / `runstore.py` inside the same container —
it must live there because only a Strava refresh token is stored and Strava rotates it
on every refresh; a second refresher would break the live proxy.

- Imports Run / TrailRun / VirtualRun: detailed activity JSON (best_efforts, splits,
  laps, gear, device, workout_type) + streams time, distance, latlng, altitude,
  grade_smooth, velocity_smooth, heartrate, cadence, watts, temp, moving. Two requests
  per run, budget 70 per 15-min window (leaves room for the hourly ride sync), own
  job/lock, resumable. Gear (shoes) fetched once per id.
- Labels (`run_labels`): race, stroller, treadmill, carbon, exclude, shoe, note. Seeded
  from Strava name/trainer/workout_type; a manual label always beats a re-seed.
- UI: `http://192.168.10.217:8093/runs`, `/fitness` and `/plan`, all in the main nav on every page (phone-checked); Homepage tile renamed "Trainer Max" 2026-09-27. API: `GET /api/runs?athlete=`,
  `GET /api/runs/{id}`, `PUT /api/runs/{id}/labels`, `POST /import/strava/runs?athlete=`
  (explicit backfill; never auto-started), `GET /import/strava/runs/status`. The hourly
  loop only runs a quick run sync once `meta.full_walk_done:<athlete>` exists.
- Tests: `test_runs.py` (copy into the container with fixtures, run with throwaway
  `RUNS_DB`/`RIDES_DB`). Rollback image `trainermax-companion:pre-runs-20260926t191305z`,
  rides.db backup `/home/pi/backups/trainermax/20260926T191305Z-runs-import/`.
- Model (2026-09-27): `runmodel.py` computes per-run metrics into `run_metrics` (version-stamped;
  bump `METRICS_VERSION` to force a recompute) with Open-Meteo weather cached in `run_weather`.
  Coefficients are FROZEN from the offline fits (companion/runmodel/*.py via the ev-planner venv);
  refit offline and paste. `GET /api/runs/review` = state, 7-vs-28 delta, last long-run drift,
  flags, predictions (SLC + Boise), current plan week; `POST /api/runs/metrics/recompute`.
  The review route must stay ABOVE `/api/runs/{run_id}`. Metrics recompute runs in a background
  thread 90 s after start and after every import batch. Plan page `/plan` (in every page nav with Runs; old `/static/plan.html` still works) +
  `static/plan.json` (regenerate by hand; no route needed). Rollback image
  `trainermax-companion:pre-runmodel-20260927t135509z`. Tests: `test_runmodel.py` (run modules
  separately — they share one RUNS_DB per process). Image now includes numpy.
- Plan and modelling design: `run-race-predictor-plan.md`.

- Coach (2026-09-27): `coachfacts.py` in the container (facts + `coach_messages`/`coach_run_class` tables), host generator `trainer_max/companion/coach/coach.py` using the machine `claude` login; grading page `/coach`. Replay: `coach/coach.py replay --athlete brad --start 2025-01-01 --end 2025-05-10 --batch <tag>`. Rollback tag `strava-proxy-strava-proxy:pre-coach-20260928t013446z`. Tests: `test_coach.py` (run alone, temp RUNS_DB).

- Run sheet charts (`runtrace.py`, 2026-12-20, trainer_max 901e38e): the portal day sheet draws pace (+ hill-adjusted),
  heart rate (zone bands, hrcheck misreads hatched), elevation and cadence with one scrub cursor, a Distance/Time
  toggle, and tapping a mile/lap row lights up its stretch. Data: `GET /api/portal/{a}/run/{id}?trace=1` (~5 s
  buckets, 6-40 KB); the `?trace=1` form reuses the run path the gate already forwards for teammates, so no gate
  change. Treadmill = no elevation and a "rough pace" note; phone-indoors runs (no speed) = HR only on a time axis.
  Adrienne's vívoactive 3 smart-records (~7 s), so her lines are smoother than Brad's/Rachel's 1 Hz. Tests:
  `test_runtrace.py`.
- Race check (`racecheck.py`, table `race_checks`, 2026-12-03): every imported run is looked at once. Candidates:
  a race on the athlete's calendar that day (every run of the day is asked about), or no calendar race but the whole
  run within 5 % of predicted race pace. notifyd asks Claude yes/no (`coach/prompts/race_check_v1.md`,
  `GET /api/coach/racecheck/pending`, `POST /api/coach/racecheck/{run}`) before the run's coach note is written. A yes
  sets `race=1` + `official_mi` with source `auto`; hand labels are never overwritten, one run per calendar race, and a
  run is never re-asked (removing the label by hand sticks). Claude unreachable 3×: a calendar candidate takes the
  code's proposal (distance 93–110 % of the race, pace within 12 % of predicted), an effort candidate stays unlabelled.
  Carbon shoes and a short/long course (`course_mi`) remain hand labels. Why: Rachel's 2026-11-26 Turkey Trot PR had
  no Strava Race tag, so fitness (42-day race hold), Best and Recent races ignored it for a week.
- Credited distance (`distcredit.py`, table `dist_checks`, label `credit_mi`, 2026-12-03): a run of 10+ min that arrives
  with under 0.1 mi (phone indoors, no GPS/footpod) gets miles once: what the athlete wrote on it (Claude reads title +
  description, `coach/prompts/dist_check_v1.md`, source `stated`), else time × their usual speed at that heart rate over
  the last 90 days outdoors (`est`, about ±10 %), else nothing. Chat coach can set/correct it (`runDistance` proposal,
  chat prompt v12, source `coach`, Undo works). Stored as `runs.distance_m` (Strava's value kept in `raw_distance_m`), so
  weekly miles and the Monday check count it; no speed samples, so fitness/paces/bests never see it. A real distance
  from a later re-import replaces the credit. Runs with a measured distance can't be changed. Note gate is now
  2 mi, or 20+ min with no recorded distance. Why: Adrienne's 2026-12-03 treadmill hour came in as 0 miles.
  **GPS drift indoors (2026-12-18):** a 10+ min recording with under 0.25 mi and at most 10 % of it "moving" is drift,
  not a distance. `distcredit.without_drift` (called by `runstore.upsert_run`) stores it like a run with no GPS: 0 mi,
  full recording time, treadmill label, no places/speeds/splits; Strava's numbers stay in `detail_json.gps_drift`.
  With no stated miles, drift runs are estimated only at a heart rate they really run at (a watch left on isn't a run).
- Race messages (`raceeve.py`, table `race_messages`, column `kind`): **race-week note** (`kind='week'`, prompt
  `coach/prompts/race_week_v1.md`) on the Monday of a race week for races Tue–Sun, sent in the Monday push hours;
  once pushed it replaces that Monday's plan push. **Race-eve plan** (`kind='eve'`, `race_eve_v2.md`) 18:00–22:00
  the evening before. Both need the athlete's coach push on. Both get `recentRacesSay` (each clean race of the
  last year moved to this race by the athlete's curve) and rep paces from watch laps on recent runs.
  Preview without sending: `coach.py race-eve --athlete A --race-id N --kind week|eve --batch <test>` against a
  scratch companion on a DB copy at 127.0.0.1:8199 (`docker run --rm -e TZ=America/Denver --env-file ~/cecret_lake/trainer_max/chat_worker.env
  -e ATHLETES=... --network strava-proxy_default -v <copy dir>:/data -p 127.0.0.1:8199:8080 <image>`, no `.env`, so no
  Strava sync; the worker endpoints need coach.py's token and the compose network; `TRAINERMAX_URL=http://127.0.0.1:8199` for coach.py).

- Coach behaviour (2026-11-21, trainer_max 20f7657): chat prompt `chat_v11.md`; every coach proposal applies at once
  (Undo; no Apply button), and one the app couldn't apply is told to the coach next turn (`yourLastChangeNotApplied`).
  The coach can edit the athlete's About list (`about` proposal, 25 lines max). `coach/prompts/app_reference.md`
  (how the fitness model, race anchor, illness pause, paces and Monday check work) is filled into the chat, race and
  Monday prompts via `{app_reference}`: update it when the model or the Monday check changes.
- Watch numbers stay in the background (2026-12-24, Brad): the coach never raises resting heart rate, HRV or sleep unless
  asked (or the athlete says they feel run down), or a run came out clearly harder than usual and the number explains it. No session is ever
  conditional on a watch number; conditions are how they feel. Prompts then: notes `system_v12`, `monday_v2`, `race_week_v2`,
  `race_eve_v3`, `chat_v14`. The flag (`wellness.RHR_HIGH_BPM`, also the amber calendar badge) is 5 over the 30-night normal,
  was 3; `stats.compare` still splits at 3. The live note prompt is set by the drop-in
  `~/.config/systemd/user/trainermax-notifyd.service.d/note-prompt.conf`. Rollback image `trainermax-companion:pre-rhr-20261224`.
- Flat runs get plain pace (2026-12-27, trainer_max 7b81e52, Rachel's feedback): a run climbing at most 30 ft/mi (`coachfacts.flat_run`)
  reaches the coach without hill-adjusted pace, climb or feet up/down, because on flat ground those are mostly altimeter
  wander (10-25 s/mi on a one-minute rep). A split or lap with a real climb or drop (`real_climb`: 15+ ft and 35+ ft/mi)
  keeps them. Same rule in the chat tools (`stats.py`). Judged per run, not per athlete. The run page still shows
  everything (`run_facts(all_climbs=True)`); fitness, zones and race course predictions are unchanged. Prompts: notes
  `system_v13`, chat `chat_v15`. Rollback: image `strava-proxy-strava-proxy:pre-flathills-20261227`, `COACH_NOTE_PROMPT=v12`
  in the drop-in, `COACH_CHAT_PROMPT=chat_v14.md` for chatd.
- Monday check (`portal.adapt_week`): routine decisions keep the workouts already on the next `STABLE_WEEKS` (3)
  weeks (type and day; paces refreshed); sick/hurt/missed/break/recovery/travel/rundown reshape. Paces move at most
  2 % a week either way (slower only after 3 Mondays). Week mark `hrhigh` holds paces the next Monday.
  The Monday push is written by the coach (`monday_v1.md`, `coach.monday`), which may hold slowed paces or change
  this week's days (`/api/coach/monday/{a}/review`); if that fails, the check's own text goes out.

- Strava allowance + Garmin copies (2026-11-24, trainer_max 2b02d0a, d884d20): Strava's limit is one pot for every
  athlete (200 reads / 15 min, 2,000 / day, reset 00:00 UTC = 5 pm MST). `stravalimit.py` tracks usage; history
  backfills stop at half of either window, quick syncs and webhook fetches don't. Runs can also come from Garmin:
  `coach/garmin.py import --athlete A [--dry]` reads the original watch file (keys in `cecret_lake/garmin/`, host only:
  brad = `personal-api`, others by name; Adrienne has none yet) and posts a "Garmin copy" stored as `g<activity id>`
  (`garminrun.py`). When Strava's copy of the same run arrives (start within 120 s) it takes over the note, notify
  state and labels, and the copy is deleted. A Garmin copy's note waits 20 min for Strava's title. Sync requests come
  from "Sync now" on the portal (`POST /api/portal/{a}/sync`) or from the webhook handler when Strava can't be
  fetched; `notifyd.garmin_requests()` answers them (log: `garmin sync (button|strava)`).

- Local altitude map (2026-11-29, trainer_max d6d74b2, `elevmap.py`): ~22 m cells with the median altitude from
  reference watches (fenix / Forerunner 9xx / epix / enduro; 3+ runs per cell), table `elev_cells`, rebuilt in the
  background when a new reference run arrives. Runs from weak altimeters (vivoactive, Strava phone app) that are 30 %+
  on the map get the map's altitude drift removed and grade recomputed in `runmodel._load`; the coach's climb for
  them comes from the corrected altitude with Strava's figure in `elevationNote`. Nothing leaves the house.

- Training together (2026-11-30, trainer_max 82c8e88): meta `team_rhythm_anchor` = `rachel`. Anyone whose main race
  matches hers (date + distance) gets her easier-week rhythm (`planner.team_cut`: 2 to 4 normal weeks between easier
  weeks while joining). Workout type alternates by weeks before race day, so team-mates match and rebuilds don't flip
  it. A rebuild other than the Monday check keeps the current week. Build weeks keep an optional easy run / cross-training
  unless pref `flexDay` is false. Plan-tab "build setup" card (`/api/portal/{a}/build-setup`, meta `build_setup:{a}`)
  asks runs a week, days, long-run day and the optional day until answered.

- Marathon build shape (2026-12-19, trainer_max 92138cb): long runs follow `planner.MARATHON_LADDER`, counted back
  from the taper in normal (not easier) weeks: 16, 18, 14, 18, 14, then the longest three weeks out. Limits: 3:00
  per run (3:15 for the one longest), 52 % of the week on the 16+ weeks (45 % otherwise), and at most 2 mi past the
  longest run already built, so low weekly miles shorten the ladder. Marathon-pace miles finish two medium long runs
  (4, then 8); from nine weeks out the midweek 5K-pace reps become a marathon-pace run (`MARATHON_MIDWEEK_MP`).
  A tune-up race over 25 km gets a lighter race week, a long run of at most 65 % of it the week before, the day after
  off and an easy-only week after. Races have a `trail` flag ("On trail" in the race form, `trail` in the coach's
  raceEdit): before a long trail race every second long run in the ten weeks before is on trail or hills, by time.
  The weekly peak is per athlete (profile `maxWeeklyMi`): Brad 38, Adrienne 32, Rachel the default 42.
  Rollback: image `strava-proxy-strava-proxy:pre-ladder-20261219`; stored plans, profiles and races from before
  the change are in `/home/pi/trainer_max-backups/plan-backup-20261219-pre-ladder.json`.

## Who rides, who runs (per-athlete setting)

**Deployed 2026-11-20** (trainer_max b1c6deb). Each athlete has cycling and running on or off:
`sports.py`, stored in runs.db `meta` as `sports:<athlete>`, set on the LAN page
`http://192.168.10.217:8093/athletes` (nav: People) or `PUT /api/sports/<athlete>` with
`{"bike": bool, "run": bool}`; `GET /api/sports` lists everyone. Not reachable through the portal gate.

- Running off: no coach notes, Monday or race-eve messages, no Monday check-in, no run import,
  not on the Team page; `/a/<athlete>` goes to the bike dashboard. Turning it back on catches up
  the run import and only notes runs from then on.
- Cycling off: no hourly ride import, no Strava upload scope, not in the group-ride invite list.
  A runner's ride that arrives by Strava webhook is still mirrored (the running plan uses it).
- The gate (`portal-gate`, a compose service) re-reads `/api/sports` every 30 s and forwards only
  the side that is on. If the companion can't answer, the last answer stands.
- `RIDE_ATHLETES` / `WRITE_ATHLETES` in `.env` are now only the default for athletes never set.
- Nothing is deleted when a sport is turned off.
- Adding a cycling-only rider: add the key to `ATHLETES` in `.env` and recreate `strava-proxy`,
  set Cycling on / Running off on the People page BEFORE sending the Strava connect link (the
  link's upload scope and the run backfill follow the setting), then add them to
  `cecret_lake/trainer_max/portal_gate_users.json` and verify their SES address if they sign in by email.
- State 2026-11-20: brad, adrienne = both; rachel = running only; corbin = cycling only.
- 2026-11-22: matt (Brad's cousin, mattandelin@gmail.com, email codes) added cycling only; SES identity created 2026-11-22 (temp root key deleted), Matt verified it 2026-11-22.
- Rollback images: `strava-proxy-strava-proxy:pre-sports-20261121t021014z`,
  `strava-proxy-portal-gate:pre-sports-20261121t021014z`.
- Tests: `test_sports.py` (companion; run in the image with `--tmpfs /data`), `portal-gate/test_gate.py`.

## Cycling Team page

**Deployed 2026-11-21.** `/a/<athlete>/bike/team` (bike nav "Team"; LAN nav "Team" opens it for
the last-picked athlete). API `GET /api/portal/<athlete>/bike/team` (`ridestore.team_card`):
every rider with cycling on, the viewer first, with FTP, W/kg (from the player state's weight;
raw weight is not sent), idle-decayed levels, this week vs last, 12 weeks of TSS and the last 5
rides of at least 2 min (summary numbers only).
**2026-12-22:** one compact row per rider (latest ride), tap to expand (open rider kept in the URL
hash). Every listed ride opens in the ride page: `/api/portal/<me>/bike/rides/<id>` (+ `/altitude`)
serves your own ride or, when both of you have cycling on, a teammate's (`app._team_ride`), heart
rate included; lists/dashboard/trends stay your own. No gate change needed. On boxes under 640 px
the profile chart draws at real width with a readout line above it instead of the tooltip (`tm.js`).
Rollback tag `strava-proxy-strava-proxy:pre-teamrides-20261222`. The companion takes ~25 s to
answer after a restart (startup work on the big DBs).
Running-only athletes get 404. Rollback tags `pre-team-20261121t145150z` (companion + gate).
Android app 1.6.0 (published 2026-11-21) shows the page in a Ride-mode **Team** tab (WebView,
UA tag `TrainerMaxApp`; `tm.js` adds `.inapp`, which hides the web header).

## Team workouts + builder

**Deployed 2026-11-23** (trainer_max 4207979, 5c168a4). `workouts.py`, own SQLite `data/workouts.db`.
Routes under `/api/portal/<athlete>/player/workouts` (riders only): GET list (every rider's), POST
create, PUT/DELETE `/{id}` (owner only; delete is soft), POST `/{id}/copy`, POST `/generate`
(`{text, current?}` → a workout, not saved). Generate relays to the GX10 LLM
(`WORKOUT_LLM_URL`, default `http://192.168.10.187:8095`, model `qwen3-next`), prompt and
duration fit ported from the app's GenerationClient; 30/day per rider in the companion AND the gate
(gate timeout 150 s for that path). Ride page: Team + Build tabs (`static/player-workouts.js`; the
gate's STATIC list must include it). Android 1.7.0 `TeamWorkoutSync` uploads the phone's own
custom/described workouts keeping their `custom_<ms>`/`gen_<ms>` id, pulls everyone's (Room v4
owner/ownerName), drops ones deleted on the web. The app has no edit/delete; the web does that.
Rollback tags `pre-workouts-20261123t145801z` (companion + gate).

## Read-only troubleshooting

```bash
docker ps --filter name=trainermax --format '{{.Names}} {{.Status}} {{.Ports}}'
curl -fsS http://127.0.0.1:8093/health
curl -fsS http://127.0.0.1:8093/import/strava/status
docker logs --tail 80 trainermax-strava-proxy
```

For direct SQLite inspection use a `file:…?mode=ro` URI and `PRAGMA query_only=ON`.
Do not import `app.py` against the live database for inspection: module import runs
schema initialization and starts the auto-sync thread. Frontend dashboard/history
pages POST a sync nudge; use API GETs for strictly read-only inspection.

## Rollout procedure

This rollout and Brad's backfill were explicitly approved and performed on
2026-09-14. For future disruptive operations, follow the user's current approval rules.

1. Take a consistent SQLite backup with the SQLite backup API (include live WAL
   contents; copying only the main `.db` file is insufficient). Retain the old image
   ID for rollback. Avoid backing up or exposing tokens in review artifacts.
2. Build the companion image; recreate only the `strava-proxy` Compose service.
   Startup adds nullable metadata columns. No Android build or APK publication is needed.
3. Verify health, schema, a real ride comparison and logs. Regular auto-sync resumes
   under its existing schedule; it does not opt into historical lap timing backfill.
4. If separately included in approval, explicitly start
   `POST /import/strava/altitude-backfill?athlete=brad`, verify the returned job has
   `altitudeBackfill: true`, and monitor completion/error state. It may wait through
   Strava rate-limit windows. Existing lap power metrics remain intact.

Rollback can use the prior image with the additive schema left in place; the old code
ignores the new columns. If restoring a database backup becomes necessary, stop the
writer first and assess rides imported since the backup before replacing data.
