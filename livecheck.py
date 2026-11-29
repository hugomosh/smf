#!/usr/bin/env python3
"""End-to-end check of the published site and the fetch pipeline. Temporary."""
import json
import re
import subprocess
import sys
import urllib.request

BASE = "https://hugomosh.github.io/smf/"
UA = {"User-Agent": "smf-livecheck/1.0 (+https://github.com/hugomosh/smf)"}
fails = []


def get(path):
    req = urllib.request.Request(BASE + path, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, dict(r.headers), r.read()


print("=== 1. files served")
served = {}
for path in ("", "smf.ics", "fixtures.json", "teams.json"):
    try:
        status, hdrs, body = get(path)
        served[path] = body
        print(f"  {path or 'index.html':14} HTTP {status}  {len(body):>6} B  "
              f"{hdrs.get('Content-Type','?'):35} {hdrs.get('Last-Modified')}")
        if status != 200:
            fails.append(f"{path}: HTTP {status}")
    except Exception as e:  # noqa: BLE001
        fails.append(f"{path or 'index'}: {e}")
        print(f"  {path or 'index.html'}: FAILED {e}")

html = served.get("", b"").decode("utf-8", "replace")
ics = served.get("smf.ics", b"").decode("utf-8", "replace")

print("\n=== 2. published .ics")
print(f"  VEVENTs: {ics.count('BEGIN:VEVENT')}")
for name, pat in (("Haiti QF", r"UID:espn-401870042.*?END:VEVENT"),
                  ("Semifinal", r"UID:espn-401917925.*?END:VEVENT")):
    m = re.search(pat, ics, re.S)
    if not m:
        fails.append(f"{name} missing from published .ics")
        continue
    for line in m.group(0).splitlines():
        if line.startswith(("SUMMARY", "SEQUENCE", "DTSTART")):
            print(f"  {name}: {line}")
flagged = len(re.findall(r"SUMMARY:\s*\S*\U0001F1F2\U0001F1FD", ics))
total = ics.count("SUMMARY:")
print(f"  titles with flags: {flagged}/{total}")
if flagged != total:
    fails.append(f"only {flagged}/{total} titles carry flags")
if "4-2" not in ics:
    fails.append("Haiti score not corrected in published .ics")
for req in ("X-WR-CALNAME", "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL"):
    if req not in ics:
        fails.append(f".ics missing {req}")

print("\n=== 3. teams.json shared by both renderers")
try:
    teams = json.loads(served.get("teams.json", b"{}"))["teams"]
    print(f"  {len(teams)} teams; Mexico -> {teams['Mexico']}")
    names = set()
    for m in json.loads(served["fixtures.json"])["matches"]:
        names.add(m["home"]["name"]); names.add(m["away"]["name"])
    missing = sorted(n for n in names if n not in teams)
    print(f"  teams appearing in fixtures but absent from teams.json: {missing or 'none'}")
    if missing:
        fails.append(f"unmapped teams (would render flagless): {missing}")
except Exception as e:  # noqa: BLE001
    fails.append(f"teams.json unusable: {e}")

print("\n=== 4. index.html features present")
for marker, label in (('id="webcal"', "webcal button"),
                      ('class="spin"', "button spinner"),
                      ("state loading", "loading spinner"),
                      ('details class="disc"', "collapsible explainers"),
                      ('class="btn-alt" href="smf.ics" download', "download button"),
                      ('getJSON("teams.json")', "shared team map"),
                      ("webcal://hugomosh.github.io/smf/smf.ics", "webcal href")):
    if marker in html:
        print(f"  ok  {label}")
    else:
        print(f"  MISSING {label}")
        fails.append(f"index.html missing {label}")

print("\n=== 5. headless render, Apple UA (webcal path)")
APPLE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
         "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1")
try:
    dom = subprocess.run(
        ["google-chrome", "--headless=new", "--disable-gpu", "--no-sandbox",
         f"--user-agent={APPLE}", "--lang=es-MX",
         "--virtual-time-budget=12000", "--dump-dom", BASE],
        capture_output=True, text=True, timeout=120).stdout
    def section(id_, stop):
        # the rendered cards contain nested <div>s, so stop at the next landmark
        m = re.search(r'id="%s".*?(?=%s)' % (id_, stop), dom, re.S)
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(0) if m else "")).strip()
    up, res = section("fixtures", "<h2"), section("results", "<button")
    print(f"  upcoming: {up[:170]}")
    print(f"  results : {res[:170]}")
    webcal_hidden = re.search(r'id="webcal"[^>]*\shidden', dom)
    print(f"  webcal button revealed for Apple UA: {not webcal_hidden}")
    checks = {
        "fixtures rendered": "Canad" in up,
        "countdown running": bool(re.search(r"\d+\s*(d[íi]as|horas|min)", up, re.I)),
        "not stuck loading": "Cargando" not in up,
        "results rendered": "4" in res and "MEX" in res,
        "webcal shown on Apple": not webcal_hidden,
        "no NaN": "NaN" not in dom,
        "no undefined": "undefined" not in res,
    }
    for k, v in checks.items():
        print(f"  {'ok ' if v else 'FAIL'} {k}")
        if not v:
            fails.append(f"render: {k}")
except Exception as e:  # noqa: BLE001
    fails.append(f"render check failed: {e}")

print("\n=== 6. fetch pipeline is a no-op against current data")
r = subprocess.run([sys.executable, "fetch.py"], capture_output=True, text=True)
print("  " + "\n  ".join(r.stdout.strip().splitlines()[-6:]))
r2 = subprocess.run([sys.executable, "ics.py"], capture_output=True, text=True)
print("  " + r2.stdout.strip())
diff = subprocess.run(["git", "diff", "--stat", "--", "docs/"], capture_output=True, text=True).stdout.strip()
print(f"  regenerated diff: {diff or '(none — committed output is current)'}")
if r.returncode or r2.returncode:
    fails.append("fetch.py/ics.py exited non-zero")

print("\n=== RESULT")
if fails:
    for f in fails:
        print(f"  FAIL: {f}")
    raise SystemExit(1)
print("  everything synced and working")
