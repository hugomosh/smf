# smf — Calendario de la Selección Mexicana Femenil 🇲🇽

Subscribable calendar for the Mexico women's senior national team.
Página con instrucciones: **https://hugomosh.github.io/smf/**

## Suscríbete (español)

```
https://hugomosh.github.io/smf/smf.ics
```

Copia esa liga y pégala en tu app de calendario:

- **iPhone / iPad**: Ajustes → Apps → Calendario → Cuentas → Añadir cuenta →
  Otra → **Añadir calendario suscrito** → pega la liga → Siguiente → Guardar.
- **Mac**: app Calendario → Archivo → **Nueva suscripción a calendario** →
  pega la liga → Actualizar: cada hora.
- **Google Calendar**: desde una computadora en calendar.google.com, junto a
  "Otros calendarios" haz clic en **+** → **Desde URL** → pega la liga.
  (No se puede desde la app del celular.)
- **Outlook web**: Calendario → Agregar calendario → **Suscribirse desde la web**.

Incluye solo partidos de la **selección mayor femenil** — no Sub-17, Sub-20,
Sub-23 ni la rama varonil. Los partidos sin horario confirmado aparecen como
evento de todo el día y se convierten solos en evento con hora. Los horarios se
publican en UTC y tu teléfono los convierte a tu zona. En iPhone/Mac se
actualiza cada hora; Google revisa los calendarios externos cuando quiere
(8–24 h), así que ahí los marcadores llegan tarde.

## Subscribe (English)

```
https://hugomosh.github.io/smf/smf.ics
```

- **Apple Calendar** (iOS): Settings → Calendar → Accounts → Add Account →
  Other → Add Subscribed Calendar → paste the URL. (macOS: File → New
  Calendar Subscription.) Apple honors the 1-hour refresh hint, so scores
  land in the event title shortly after full time.
- **Google Calendar**: Other calendars → `+` → From URL → paste the URL.
  Google refreshes external calendars on its own schedule (8–24 h), so
  scores show up late there. Fixtures themselves are fine.

## How it works

```
fetch.py  →  docs/fixtures.json  →  ics.py  →  docs/smf.ics
```

- `fetch.py` pulls from ESPN's unofficial API (team **2812** = senior
  women's team, slug `mex.w`), normalizes into `docs/fixtures.json`, and
  tracks per-match `seq`/`fingerprint`/`last_modified_utc` so calendar
  clients see updates (score changes, time confirmations) as replacements,
  never duplicates.
- `ics.py` renders `fixtures.json` to `docs/smf.ics`. No network. A future
  Google Calendar API writer can consume the same `fixtures.json`.
- `.github/workflows/update.yml` asks for a run every 15 min (plus manual
  `workflow_dispatch`, e.g. from the GitHub mobile app) and commits `docs/`
  only when content actually changed.

Matches with a confirmed kickoff are timed events in UTC; matches where
Concacaf has only announced the date are all-day events that flip to timed
(same UID) once the time confirms. Finished/live matches carry the score in
the title: `🇲🇽 México 2-0 Costa Rica (FT)`.

### Update cadence (what actually happens)

GitHub throttles scheduled workflows on free public repos. Measured over the
first four months: 937 runs in 127 days — about one run every 3.25 h, with
individual gaps of 5–11 h — against an hourly request. The cron therefore
asks for every 15 min, which is the only lever available, and two mechanisms
cover the cases where cadence actually matters:

- **Live watch loop.** When `fetch.py` sees a match in play (or kicking off
  within 15 min) it writes `true` to `$SMF_LIVE_FLAG`; the workflow then
  keeps that run alive, re-polling every 3 min for up to 30 min instead of
  waiting for the next trigger. Runs with nothing in flight skip the loop
  entirely.
- **Per-match backfill**, below.

### Tournament matches and the backfill

The results feed (`/teams/2812/schedule`) only ever returns friendlies, and
caps at 25 events. Tournament matches — Concacaf W Championship, qualifiers —
appear *only* in the `fixture=true` upcoming feed, and drop out of it the
moment they finish. They never arrive in the results feed at all.

This bit us on 2026-11-28: the QF against Haiti was last polled at minute 6
and froze at `🇲🇽 México 0-0 Haiti (6')` for every subscriber, while the real
result was 4-2.

Fix: after merging the feeds, any match whose kickoff has passed without a
final state is re-read individually from
`soccer/all/summary?event={id}`, which still serves those events by id. Only
volatile fields (state, status, scores) are taken — names and venue stay as
the schedule feed reported them, so a differently-worded summary can't churn
the ICS. Budget is capped at `MAX_SUMMARY_CALLS` (10) per run, spaced by
`POLITE_DELAY`; overflow defers to the next run. A normal run with nothing
pending makes exactly 2 requests.

### Senior-team filter

The main correctness risk is youth/men's matches leaking in. Two explicit
guards in `fetch.py` (`is_senior_femenil`):

1. Every event must include team id **2812** among its competitors — ESPN
   gives the senior femenil its own id (the men are 203, youth teams have
   their own ids).
2. Any event whose league/name/round mentions U-17/U-20/U-23/Sub-* is
   dropped and logged with an `EXCLUDED:` line in the workflow log.

## Data sources (verified 2026-07-25)

Primary — ESPN unofficial API:

- Upcoming: `https://site.web.api.espn.com/apis/site/v2/sports/soccer/all/teams/2812/schedule?fixture=true`
- Results (with scores): `https://site.api.espn.com/apis/site/v2/sports/soccer/all/teams/2812/schedule`
- League-scoped codes (`concacaf.w_championship`, `concacaf.w_qualifiers`)
  return HTTP 400; the `all` pseudo-league works and spans every competition.

Fallback / cross-check — official FMF (server-rendered Angular app backed by
static JSON, no auth):

- `https://miseleccion.mx/json/calendario.json` (upcoming, all teams; filter
  `categoria == "Femenil Mayor"`)
- `https://miseleccion.mx/json/resultados-anio.json` (results by year, with
  scores)
- Caveat: times are venue-local (`hora`) / Mexico City (`hora_centro`)
  without UTC offsets, so it's the fallback, not the primary.

If ESPN fails, the workflow keeps the last good `fixtures.json` and exits
green — the published calendar never disappears on a bad fetch.

## Run locally

```sh
python3 fetch.py   # network: writes docs/fixtures.json
python3 ics.py     # offline: renders docs/smf.ics
```

Python 3 stdlib only, nothing to install.

## Repo settings (one-time)

- [x] **Pages** → Source: Deploy from a branch → `main` / `docs` folder —
  the feed is served by GitHub Pages.
- [x] **Actions → General → Workflow permissions**: "Read and write" — the
  workflow also declares `permissions: contents: write`, which is scoped per
  workflow and works even if the repo default stays read-only.

## Known gotchas

### Covering kickoff (optional PAT)

The watch loop only helps once a run exists, and the throttle decides that. On
2026-12-01 nothing ran between 04:15 and 22:58, so the first hour of a 22:00
kickoff was uncovered.

`workflow_dispatch` is not throttled. With a fine-grained PAT in the repo
secret `DISPATCH_PAT` (same repo, **Contents: read**, **Actions: read and
write**), a run that lands within 6 h of a kickoff holds up to 45 min, then
dispatches its successor; the chain carries coverage to the match, where the
watch loop takes over. A run that reaches the end of the watch window with the
match still live hands off the same way.

Without the secret the step is a no-op and the cron behaves exactly as before,
so a clone of this repo works unchanged. The same token also fixes the
auto-disable below, since PAT-authored commits count as repo activity.

Chain guards: it only engages inside the 6 h window, never sleeps less than
5 min before dispatching, and a dead link costs at most one 45 min hold.

- **Scheduled workflows auto-disable after 60 days without repo activity**,
  and commits by `github-actions[bot]` don't reset that timer. Workaround
  when it becomes a problem: create a fine-grained PAT (contents: write),
  add it as a repo secret, and have the workflow commit with it — those
  commits count as user activity. Not set up yet; a re-enable click in the
  Actions tab also works.
- ESPN's API is unofficial and can change shape without notice. `fetch.py`
  retries with backoff, never crashes the workflow, and the probe script
  used for source verification lives in git history
  (`git show 85160d9:probe.py`) if you need to re-inspect the feeds.
