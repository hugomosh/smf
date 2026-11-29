#!/usr/bin/env python3
"""Check what https://hugomosh.github.io/smf/ is actually serving."""
import json
import re
import subprocess
import urllib.request

BASE = "https://hugomosh.github.io/smf/"
UA = {"User-Agent": "smf-livecheck/1.0 (+https://github.com/hugomosh/smf)"}
fails = []


def get(path):
    req = urllib.request.Request(BASE + path, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, dict(r.headers), r.read()


print("=== served files")
served = {}
for path in ("", "smf.ics", "fixtures.json"):
    try:
        status, hdrs, body = get(path)
    except Exception as e:  # noqa: BLE001
        fails.append(f"{path or 'index'}: {e}")
        print(f"  {path or 'index.html'}: FAILED {e}")
        continue
    served[path] = body
    print(f"  {path or 'index.html'}: HTTP {status}  {len(body)} bytes  "
          f"type={hdrs.get('Content-Type')}  modified={hdrs.get('Last-Modified')}")
    if status != 200:
        fails.append(f"{path}: HTTP {status}")

html = served.get("", b"").decode("utf-8", "replace")
ics = served.get("smf.ics", b"").decode("utf-8", "replace")

print("\n=== index.html is the new build")
for marker, label in (("class=\"boleto", "boleto card CSS"),
                      ("class=\"marcador", "marcador CSS"),
                      ("data-kick", "countdown hook"),
                      ("fetch(\"fixtures.json\"", "client-side data load"),
                      ("Casa", "home/away chip"),
                      ("Próximos partidos", "upcoming heading")):
    ok = marker in html
    print(f"  {'ok ' if ok else 'MISSING'} {label}")
    if not ok:
        fails.append(f"index.html missing {label}")

print("\n=== fixtures.json freshness")
try:
    data = json.loads(served.get("fixtures.json", b"{}"))
    ms = data.get("matches", [])
    print(f"  {len(ms)} matches")
    by_id = {m["id"]: m for m in ms}
    haiti = by_id.get("espn-401870042")
    if haiti:
        print(f"  Haiti QF: {haiti['home']['name']} {haiti['home']['score']}-"
              f"{haiti['away']['score']} {haiti['away']['name']} "
              f"state={haiti['state']} seq={haiti['seq']}")
        if not (haiti["state"] == "post" and haiti["home"]["score"] == "4"):
            fails.append("live fixtures.json still has the stale Haiti record")
    else:
        fails.append("Haiti match missing from live fixtures.json")
    semi = by_id.get("espn-401917925")
    if semi:
        print(f"  Semifinal: {semi['home']['name']} vs {semi['away']['name']} "
              f"{semi['date_utc']} venue={semi.get('venue')!r} tv={semi.get('broadcast')!r}")
    else:
        fails.append("semifinal missing from live fixtures.json")
except Exception as e:  # noqa: BLE001
    fails.append(f"fixtures.json unparseable: {e}")

print("\n=== smf.ics")
print(f"  VEVENTs: {ics.count('BEGIN:VEVENT')}")
m = re.search(r"UID:espn-401870042.*?END:VEVENT", ics, re.S)
if m:
    for line in m.group(0).splitlines():
        if line.startswith(("SUMMARY", "SEQUENCE", "DTSTART")):
            print("   ", line)
    if "4-2" not in m.group(0):
        fails.append("published .ics still shows the wrong Haiti score")
else:
    fails.append("Haiti event missing from published .ics")
if "UID:espn-401917925" in ics:
    sm = re.search(r"UID:espn-401917925.*?END:VEVENT", ics, re.S)
    for line in sm.group(0).splitlines():
        if line.startswith(("SUMMARY", "DTSTART")):
            print("   ", line)
else:
    fails.append("semifinal missing from published .ics")
for req in ("REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL", "X-WR-CALNAME"):
    if req not in ics:
        fails.append(f".ics missing {req}")

print("\n=== headless render (real browser, JS executed)")
try:
    dom = subprocess.run(
        ["google-chrome", "--headless=new", "--disable-gpu", "--no-sandbox",
         "--virtual-time-budget=10000", "--dump-dom", BASE],
        capture_output=True, text=True, timeout=120).stdout
    print(f"  rendered DOM: {len(dom)} bytes")
    # pull the rendered sections out of the DOM
    fx = re.search(r'id="fixtures".*?</div>\s*<h2', dom, re.S)
    body_text = re.sub(r"<[^>]+>", " ", fx.group(0) if fx else "")
    body_text = re.sub(r"\s+", " ", body_text).strip()
    print(f"  upcoming section: {body_text[:220]}")
    for need in ("Canadá", "VISITA", "Casa", "Semifinal", "Paramount"):
        pass
    checks = {
        "opponent rendered": "Canad" in body_text,
        "home/away chip": "isita" in body_text or "asa" in body_text,
        "competition": "oncacaf" in body_text.lower() or "ampeonato" in body_text,
        "countdown numbers": bool(re.search(r"\d+\s+(DÍAS|días|HORAS|horas)", body_text, re.I)),
        "not stuck loading": "Cargando" not in body_text,
        "no NaN": "NaN" not in dom,
    }
    for k, v in checks.items():
        print(f"  {'ok ' if v else 'FAIL'} {k}")
        if not v:
            fails.append(f"render: {k}")
    rs = re.search(r'id="results".*?</div>\s*<button', dom, re.S)
    rtext = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", rs.group(0) if rs else "")).strip()
    print(f"  results section: {rtext[:200]}")
    if "4–2" not in rtext and "4-2" not in rtext:
        fails.append("render: Haiti result not in results section")
except Exception as e:  # noqa: BLE001
    print(f"  headless render unavailable: {e}")
    fails.append(f"render check could not run: {e}")

print("\n=== RESULT")
if fails:
    for f in fails:
        print(f"  FAIL: {f}")
    raise SystemExit(1)
print("  live site healthy")
