#!/usr/bin/env python3
"""Fetch Mexico women's national team fixtures and write docs/fixtures.json.

Sources (verified 2026-11-29, see README):
  - ESPN unofficial API, team id 2812 == senior women's team (slug "mex.w").
      upcoming: site.web.api.espn.com .../soccer/all/teams/2812/schedule?fixture=true
      results:  site.api.espn.com  .../soccer/all/teams/2812/schedule
      one match: site.api.espn.com  .../soccer/all/summary?event={id}
  - miseleccion.mx/json/calendario.json is the official cross-check (not fetched here).

Why the per-match summary call exists: the results feed only ever returned
friendlies (and caps at 25 events). Tournament matches — Concacaf W
Championship, qualifiers — live exclusively in the upcoming feed and vanish
from it the moment they finish, so whatever state the last poll happened to
catch (e.g. "0-0, 6'") would otherwise stick forever. The summary endpoint
still serves those events by id, so any match that should have kicked off but
isn't final yet gets re-checked individually until it reaches a final state.

Request budget per run (ESPN is unofficial; stay polite):
  2 feed requests + at most MAX_SUMMARY_CALLS single-match requests,
  spaced by POLITE_DELAY. A normal run with nothing in flight makes 2.

This script only fetches + normalizes. ICS rendering lives in ics.py.
Never exits non-zero on fetch failure: the previous fixtures.json is kept so
the published calendar survives ESPN outages.

Stdlib only.
"""
import hashlib
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

TEAM_ID = "2812"  # ESPN id for Mexico women's SENIOR team ("mex.w")
FIXTURES_PATH = Path(__file__).parent / "docs" / "fixtures.json"

UPCOMING_URL = ("https://site.web.api.espn.com/apis/site/v2/sports/soccer/all/"
                f"teams/{TEAM_ID}/schedule?fixture=true")
RESULTS_URL = ("https://site.api.espn.com/apis/site/v2/sports/soccer/all/"
               f"teams/{TEAM_ID}/schedule")
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/summary?event={id}"

UA = {"User-Agent": "smf-calendar/1.0 (+https://github.com/hugomosh/smf)"}

MAX_SUMMARY_CALLS = 10       # hard ceiling on per-match requests in one run
POLITE_DELAY = 1.0           # seconds between per-match requests
# A match is worth re-checking from KICKOFF_GRACE before kickoff (ESPN can flip
# it live early) until it reports a final state.
KICKOFF_GRACE = timedelta(minutes=15)
# How long after kickoff a non-final match still counts as "in play" for the
# workflow's watch loop. Covers 90' + stoppage + halftime + extra time + pens.
LIVE_WINDOW = timedelta(hours=3, minutes=30)

# Belt and braces: team id 2812 is already the senior women's side, but if a
# youth or men's event ever sneaks into its schedule feed, drop it here.
# Inspect exclusions in the run log ("EXCLUDED:" lines).
JUNIOR_MARKERS = ("u-17", "u17", "sub-17", "u-20", "u20", "sub-20",
                  "u-23", "u23", "sub-23", "under-17", "under-20", "under-23")


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(s):
    """Parse the two timestamp shapes ESPN and fixtures.json use. None if unparseable."""
    for fmt in ("%Y-%m-%dT%H:%MZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            continue
    return None


def fetch_json(url, retries=3, timeout=20):
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            last_err = e
            wait = 2 ** attempt
            print(f"fetch failed ({e}), retry in {wait}s: {url}", file=sys.stderr)
            time.sleep(wait)
    print(f"giving up on {url}: {last_err}", file=sys.stderr)
    return None


def is_senior_femenil(event):
    """Return (ok, reason). The event must involve team 2812 and not look junior."""
    comp = (event.get("competitions") or [{}])[0]
    ids = {str((c.get("team") or {}).get("id")) for c in comp.get("competitors", [])}
    if TEAM_ID not in ids:
        return False, f"team {TEAM_ID} not in competitors {ids}"
    haystack = " ".join([
        (event.get("league") or {}).get("name") or "",
        event.get("name") or "",
        (event.get("seasonType") or {}).get("name") or "",
    ]).lower()
    for marker in JUNIOR_MARKERS:
        if marker in haystack:
            return False, f"junior marker {marker!r} in {haystack!r}"
    return True, ""


def normalize_event(event):
    """ESPN event -> normalized match dict (source-agnostic shape)."""
    comp = (event.get("competitions") or [{}])[0]
    status_type = ((comp.get("status") or {}).get("type") or {})
    sides = {}
    for c in comp.get("competitors", []):
        team = c.get("team") or {}
        score = c.get("score")
        if isinstance(score, dict):
            score = score.get("displayValue")
        sides[c.get("homeAway", "home")] = {
            "id": str(team.get("id")),
            "name": team.get("displayName") or team.get("name"),
            "score": None if score in (None, "") else str(score),
        }
    state = status_type.get("state", "pre")  # pre | in | post
    venue = comp.get("venue") or {}
    venue_name = venue.get("fullName")
    address = venue.get("address") or {}
    city = ", ".join(x for x in (address.get("city"), address.get("country")) if x)
    broadcasts = []
    for b in comp.get("broadcasts", []):
        names = b.get("media", {}).get("shortName") or ""
        if isinstance(b.get("names"), list):
            names = ", ".join(b["names"])
        if names:
            broadcasts.append(names)
    # date like "2026-11-28T20:00Z"
    date_raw = comp.get("date") or event.get("date") or ""
    return {
        "id": f"espn-{event.get('id')}",
        "source": "espn",
        "date_utc": date_raw,
        "time_valid": bool(comp.get("timeValid", event.get("timeValid", True))),
        "state": state,
        "status": status_type.get("name"),
        "status_detail": status_type.get("shortDetail") or status_type.get("detail"),
        "home": sides.get("home"),
        "away": sides.get("away"),
        "competition": (event.get("league") or {}).get("name"),
        "round": (event.get("seasonType") or {}).get("name"),
        "venue": venue_name,
        "venue_city": city or None,
        "broadcast": ", ".join(broadcasts) or None,
    }


def fingerprint(match):
    """Hash of every field that affects the rendered ICS event."""
    keys = ("date_utc", "time_valid", "state", "status", "status_detail",
            "home", "away", "competition", "round", "venue", "venue_city",
            "broadcast")
    canon = json.dumps({k: match.get(k) for k in keys}, sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


def load_previous():
    if FIXTURES_PATH.exists():
        try:
            return {m["id"]: m for m in json.loads(FIXTURES_PATH.read_text())["matches"]}
        except Exception as e:  # noqa: BLE001
            print(f"could not parse previous fixtures.json: {e}", file=sys.stderr)
    return {}


def record(merged, mid, candidate, label):
    """Store candidate under mid, bumping seq only when the rendered data changed.

    Returns 1 if the record changed, 0 if it was already current.
    """
    old = merged.get(mid)
    fp = fingerprint(candidate)
    if old is not None and old.get("fingerprint") == fp:
        return 0  # identical: leave the existing record (and its seq) alone
    candidate["seq"] = 0 if old is None else int(old.get("seq", 0)) + 1
    candidate["fingerprint"] = fp
    candidate["last_modified_utc"] = now_utc()
    merged[mid] = candidate
    where = f"{candidate['home']['name']} vs {candidate['away']['name']}"
    print(f"{label}: {mid} seq={candidate['seq']} {where} {candidate['date_utc']} "
          f"state={candidate['state']} detail={candidate.get('status_detail')!r}")
    return 1


def collect_from_feeds():
    """Returns (matches_by_id, any_source_ok)."""
    fetched = {}
    ok_any = False
    for url in (RESULTS_URL, UPCOMING_URL):  # upcoming last: fresher for 'pre' games
        data = fetch_json(url)
        if data is not None and url is UPCOMING_URL and not data.get("events"):
            # Observed 2026-11-29: the upcoming feed intermittently answers 200
            # with an empty event list while a fixture is definitely scheduled
            # (semifinal present at 04:56, gone at 05:06, back later). An empty
            # list is also legitimate between tournaments, so retry exactly once
            # rather than treating it as an outage.
            print("upcoming feed returned 0 events; retrying once")
            time.sleep(2)
            retry = fetch_json(url, retries=1)
            if retry is not None and retry.get("events"):
                data = retry
        if data is None:
            continue
        ok_any = True
        team = data.get("team", {})
        print(f"source ok: {url}\n  team={team.get('id')} {team.get('displayName')!r} "
              f"events={len(data.get('events', []))}")
        for event in data.get("events", []):
            ok, reason = is_senior_femenil(event)
            if not ok:
                print(f"EXCLUDED: event {event.get('id')} {event.get('name')!r}: {reason}")
                continue
            match = normalize_event(event)
            fetched[match["id"]] = match
    return fetched, ok_any


def needs_summary(match, now):
    """True if this match should have started but has no final state yet."""
    if match.get("state") == "post":
        return False
    kickoff = parse_utc(match.get("date_utc", ""))
    if kickoff is None:
        return False
    if not match.get("time_valid", True):
        # Kickoff time unconfirmed: the stored time is a placeholder, so only
        # chase it once the whole day is comfortably past.
        return now > kickoff + timedelta(days=1)
    return now >= kickoff - KICKOFF_GRACE


def refresh_from_summary(match):
    """Re-read one match from ESPN's per-event endpoint.

    Returns an updated copy, or None if the lookup failed. Only volatile fields
    (state, status, scores) are taken; team names and venue stay as the schedule
    feed reported them, so a differently-worded summary can't churn the ICS.
    """
    espn_id = match["id"].split("-", 1)[1]
    data = fetch_json(SUMMARY_URL.format(id=espn_id), retries=2)
    if not data:
        return None
    comp = ((data.get("header") or {}).get("competitions") or [{}])[0]
    status_type = ((comp.get("status") or {}).get("type") or {})
    state = status_type.get("state")
    if not state:
        return None

    scores = {}
    for cp in comp.get("competitors", []):
        score = cp.get("score")
        if isinstance(score, dict):
            score = score.get("displayValue")
        scores[cp.get("homeAway", "home")] = None if score in (None, "") else str(score)

    updated = json.loads(json.dumps(match))  # deep copy
    updated["state"] = state
    updated["status"] = status_type.get("name")
    updated["status_detail"] = status_type.get("shortDetail") or status_type.get("detail")
    for side in ("home", "away"):
        if updated.get(side) and side in scores:
            updated[side]["score"] = scores[side]
    return updated


def backfill(merged, now):
    """Chase matches that kicked off but have no final state. Returns changes made."""
    pending = [m for m in merged.values() if needs_summary(m, now)]
    pending.sort(key=lambda m: m["date_utc"], reverse=True)  # most recent first
    if not pending:
        return 0
    print(f"backfill: {len(pending)} match(es) past kickoff without a final state")
    changed = 0
    for i, match in enumerate(pending[:MAX_SUMMARY_CALLS]):
        if i:
            time.sleep(POLITE_DELAY)
        fresh = refresh_from_summary(match)
        if fresh is None:
            print(f"  summary lookup failed, keeping stored data: {match['id']}")
            continue
        changed += record(merged, match["id"], fresh, "BACKFILL")
    skipped = len(pending) - min(len(pending), MAX_SUMMARY_CALLS)
    if skipped:
        print(f"  {skipped} match(es) deferred to the next run (request budget)")
    return changed


def seconds_to_next_kickoff(merged, now):
    """Seconds until the next match that has not finished, or None.

    Drives the workflow's hand-off chain: a scheduled run that happens to land
    hours before kickoff uses this to keep a run alive up to the match, instead
    of exiting and leaving the next one to GitHub's throttle.
    """
    upcoming = []
    for m in merged.values():
        if m.get("state") == "post" or not m.get("time_valid", True):
            continue
        kickoff = parse_utc(m.get("date_utc", ""))
        if kickoff and kickoff > now:
            upcoming.append(kickoff)
    if not upcoming:
        return None
    return int((min(upcoming) - now).total_seconds())


def live_now(merged, now):
    """Matches currently in play, or about to be — drives the workflow watch loop."""
    live = []
    for m in merged.values():
        if m.get("state") == "post" or not m.get("time_valid", True):
            continue
        kickoff = parse_utc(m.get("date_utc", ""))
        if kickoff and kickoff - KICKOFF_GRACE <= now <= kickoff + LIVE_WINDOW:
            live.append(m)
    return live


def main():
    now = datetime.now(timezone.utc)
    fetched, ok_any = collect_from_feeds()
    if not ok_any:
        print("all sources failed; keeping previous fixtures.json untouched")
        return 0

    # Matches ESPN no longer returns (rolled out of its window) are kept as-is,
    # so calendar history never disappears.
    merged = dict(load_previous())
    changed = 0
    for mid, match in fetched.items():
        changed += record(merged, mid, match, "NEW" if mid not in merged else "UPDATED")

    changed += backfill(merged, now)

    out = {
        "team_id": TEAM_ID,
        "matches": sorted(merged.values(), key=lambda m: m["date_utc"]),
    }
    FIXTURES_PATH.parent.mkdir(parents=True, exist_ok=True)
    FIXTURES_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print(f"wrote {FIXTURES_PATH}: {len(merged)} matches, {changed} new/updated")

    live = live_now(merged, now)
    for m in live:
        print(f"LIVE: {m['id']} {m['home']['name']} vs {m['away']['name']} "
              f"({m.get('status_detail')})")
    # The workflow reads this to decide whether to keep polling through a match.
    flag_path = os.environ.get("SMF_LIVE_FLAG")
    if flag_path:
        Path(flag_path).write_text("true" if live else "false")

    nxt = seconds_to_next_kickoff(merged, now)
    print(f"NEXT KICKOFF: {'none' if nxt is None else str(nxt) + 's'}")
    next_path = os.environ.get("SMF_NEXT_FLAG")
    if next_path:
        Path(next_path).write_text("none" if nxt is None else str(nxt))
    return 0


if __name__ == "__main__":
    sys.exit(main())
