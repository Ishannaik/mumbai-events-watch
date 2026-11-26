#!/usr/bin/env python3
"""Weekly AI web sweep for events that no listing site carries.
An LLM with web search proposes events, plus grok's X search; code then VERIFIES each one:
the URL must load and the page must contain the event's main words. Unverified ones are dropped, not sent.
Usage: events_sweep.py [--dry-run] [--no-grok]
"""
import json, re, sys, os, subprocess, pathlib, datetime, html
import curl_cffi
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import events_watch as W

STATE = W.STATE.parent / 'sweep_seen.json'
PROMPT = """Use web_search many times. Today is {today}. Find upcoming IN-PERSON events in Mumbai / Navi Mumbai / Thane between {today} and {end}
that a listing site like BookMyShow or Luma would likely MISS: tech-company-hosted or sponsored events with free entry (developer days, AI meetups by
Google, Microsoft, AWS, OpenAI, Anthropic, MongoDB, Cursor, startups), college tech and cultural fests (IIT Bombay, VJTI, SPIT, NMIMS),
big expos and trade shows (Jio World Centre, NESCO, Bombay Exhibition Centre), brand launch parties, food festivals, Comic Con / gaming / esports events.
Profile: """ + W.PROFILE + """
Return at most 25 events, ONLY JSON lines, one per event, nothing else:
{{"name":"...","date":"YYYY-MM-DD","venue":"...","url":"<official event page, not a news article>","host":"...","free":true|false|null,"food":true|false|null,"category":"...","why":"<=10 words"}}
Only include an event if you saw its official page in search results. Never guess a date."""

GROK_PROMPT = """Use X/Twitter search. Today is {today}. Find posts from the last 3 weeks announcing upcoming IN-PERSON events in Mumbai between {today} and {end}:
tech/AI meetups, developer days, hackathons, startup mixers, sponsor-paid events with free entry or free food, launch parties, gaming / Comic Con events.
For each, give the official registration page (luma.com, lu.ma, devfolio, a company site), NOT the tweet. At most 15. ONLY JSON lines, nothing else:
{{"name":"...","date":"YYYY-MM-DD","venue":"...","url":"<official page>","host":"...","free":true|false|null,"food":true|false|null,"category":"...","why":"<=10 words"}}
Never guess a date or URL."""

def grok_props(today, end):
    """grok -p prints its answer then never exits, so poll the log and kill it (see CLAUDE.md)."""
    import tempfile, time, signal
    logf = tempfile.NamedTemporaryFile('w+', suffix='.log', delete=False)
    p = subprocess.Popen([os.environ.get('GROK_BIN', 'grok'), '-p', GROK_PROMPT.format(today=today, end=end)], stdout=logf, stderr=subprocess.STDOUT,
                         cwd='/tmp', start_new_session=True)
    last, stable, t0 = -1, 0, time.time()
    while time.time() - t0 < 1200:
        time.sleep(10)
        n = len(open(logf.name).read())
        if p.poll() is not None: break
        has_json = '"url"' in open(logf.name).read()
        if n == last and has_json: stable += 1
        else: stable = 0
        last = n
        if stable >= 3: break  # answer written and quiet for 30 s
    try: os.killpg(p.pid, signal.SIGTERM)
    except Exception: pass
    txt = open(logf.name).read(); os.unlink(logf.name)
    return txt

def verify(e):
    """The page must load and mention 2+ distinctive words of the name. Returns page title or None."""
    try:
        r = curl_cffi.get(e['url'], impersonate='chrome', timeout=25)
    except Exception:
        return None
    if r.status_code != 200: return None
    t = html.unescape(re.sub(r'<[^>]+>', ' ', r.text)).lower()
    words = [w for w in re.findall(r'[a-z0-9]{4,}', e['name'].lower()) if w not in ('mumbai', '2026', '2027', 'india', 'event', 'with')]
    hits = sum(1 for w in words if w in t)
    return hits >= min(2, len(words)) and len(words) > 0

def main():
    dry = '--dry-run' in sys.argv
    today = datetime.date.today(); end = today + datetime.timedelta(days=75)
    r = subprocess.run(W.LLM_CMD + [PROMPT.format(today=today, end=end)],
                       capture_output=True, text=True, timeout=1200, cwd='/tmp')
    text = r.stdout
    if '--no-grok' not in sys.argv:
        g = grok_props(today, end); print(f'grok returned {len(g)} chars', file=sys.stderr); text += '\n' + g
    props, urls = [], set()
    for ln in text.splitlines():
        m = re.search(r'\{.*\}', ln)
        if not m: continue
        try: o = json.loads(m.group(0))
        except Exception: continue
        if o.get('name') and o.get('url', '').startswith('http') and re.match(r'\d{4}-\d{2}-\d{2}', str(o.get('date', ''))) and str(o['date']) >= str(today) and o['url'] not in urls:
            urls.add(o['url']); props.append(o)
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    ok = [o for o in props if o['url'] not in seen and verify(o)]
    print(f'proposed {len(props)}, verified new {len(ok)}', file=sys.stderr)
    rows = []
    for o in ok:
        price = 'free' if o.get('free') else ('paid' if o.get('free') is False else None)
        e = W.ev('AI sweep', o['url'], o['name'], o['date'], o.get('venue', ''), o['url'], None, price, o.get('category', ''))
        d = W.day(e)
        if not d: continue
        e |= {'also': [], 'keys': [e['key']], 'when': d, 'cat': W.rule_cat(e), 'score': 7,
              'why': ' · '.join(x for x in [o.get('why', ''), ('🍕 food' if o.get('food') else ''), (f"host: {o['host']}" if o.get('host') else '')] if x)}
        rows.append(e)
    rows.sort(key=lambda r: r['when'])
    for i in range(0, len(rows), 10):
        p = ({'content': f'🛰️ **Weekly AI sweep: {len(rows)} verified events no listing site had**'} if i == 0 else {}) | {'embeds': [W.embed(x) for x in rows[i:i+10]]}
        print(json.dumps(p, ensure_ascii=False)[:2500]) if dry else W.send(p)
    if not dry:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(sorted(seen | {o['url'] for o in props})))
    print(f'{len(rows)} sent')

if __name__ == '__main__':
    main()
