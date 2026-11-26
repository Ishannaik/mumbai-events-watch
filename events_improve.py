#!/usr/bin/env python3
"""Weekly self-improvement pass for the events watcher.
1. Source health: compares each source's count over recent runs (runs.jsonl written by events_watch.py).
2. Snowball for new sources: an LLM with web search looks for event sites, APIs and GitHub scrapers not pulled yet;
   code checks each GitHub repo's stars and last push with gh, and that each site URL loads.
3. Deep-dive: the 10 best upcoming events get researched for real price, free food, sponsors, how to get in.
Reports to Discord. It never edits the watcher's code.
"""
import json, re, sys, subprocess, pathlib, datetime, statistics
import curl_cffi
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import events_watch as W

D = W.STATE.parent
CURRENT = ['Luma discover API', 'BookMyShow explore API', 'AllEvents.in city pages', 'District discovery API',
           'Devfolio, Devpost, MLH, HackerEarth, HackCulture, HackBriven, Sarvam (via rithvikshettyy/radar)', 'omp web sweep', 'grok X sweep']

def omp(prompt, timeout=1500):
    r = subprocess.run(W.LLM_CMD + [prompt], capture_output=True, text=True, timeout=timeout, cwd='/tmp')
    out = []
    for ln in r.stdout.splitlines():
        m = re.search(r'\{.*\}', ln)
        if m:
            try: out.append(json.loads(m.group(0)))
            except Exception: pass
    return out

def health():
    runs = [json.loads(l) for l in open(D / 'runs.jsonl')][-14:] if (D / 'runs.jsonl').exists() else []
    if not runs: return ['no runs logged yet']
    last = runs[-1]['counts']; lines = []
    for src in sorted({k for r in runs for k in r['counts']}):
        hist = [r['counts'].get(src, 0) for r in runs[:-1]]
        med = statistics.median(hist) if hist else None
        now = last.get(src, 0)
        if now == 0: lines.append(f'🔴 {src}: 0 events last run (median {med}). Broken or blocked.')
        elif med and now < 0.5 * med: lines.append(f'🟠 {src}: {now}, down from median {med:.0f}.')
        else: lines.append(f'🟢 {src}: {now}' + (f' (median {med:.0f})' if med else ''))
    return lines

def gh_stats(url):
    m = re.match(r'https?://github\.com/([^/\s]+/[^/\s#?]+)', url or '')
    if not m: return None
    r = subprocess.run(['gh', 'api', f'repos/{m.group(1)}', '--jq', r'"\(.stargazers_count)★ pushed \(.pushed_at[:10])"'], capture_output=True, text=True)
    return r.stdout.strip() or 'repo not found'

def loads(url):
    try: return curl_cffi.get(url, impersonate='chrome', timeout=20).status_code == 200
    except Exception: return False

def new_sources():
    props = omp(f"""Use web_search and GitHub search many times (snowball: when you find one good source or scraper, follow what it links,
credits or is forked from, and search for similar ones). Goal: NEW places to pull upcoming Mumbai events from (any category: concerts, comedy,
food festivals, tech meetups, hackathons, expos, college fests, Comic Con, gaming) that are NOT in this list: {CURRENT}.
Good answers: ticketing or listing sites with public JSON or ld+json (Insider/Paytm Insider, Skillboxes, HighApe, Meetup groups, Eventbrite,
Townscript, KonfHub, Unstop, Commudle, college fest sites), community calendars, Telegram/Discord event channels, and GitHub repos that scrape them.
Return at most 12, ONLY JSON lines: {{"name":"...","url":"...","kind":"site|api|github|calendar","covers":"<what events>","how":"<how to pull it, <=15 words>"}}""")
    out = []
    for p in props:
        u = p.get('url', '')
        if not u.startswith('http'): continue
        st = gh_stats(u)
        if st is None and not loads(u): continue
        out.append(f"• **{p.get('name','?')[:50]}** ({p.get('kind','?')}{', ' + st if st else ''}): {p.get('covers','')[:70]}. How: {p.get('how','')[:90]} <{u}>")
    return out

def deep_dive():
    up = json.loads((D / 'upcoming.json').read_text()) if (D / 'upcoming.json').exists() else []
    now = datetime.datetime.now(W.IST).isoformat()
    soon = [u for u in up if now <= u['when'] <= (datetime.datetime.now(W.IST) + datetime.timedelta(days=30)).isoformat()]
    def heat(u): return max([v for k, v in (u['sig'] or {}).items() if isinstance(v, int)] or [0]) + (500 if W.BIG_VENUE.search(u['venue']) else 0)
    top = sorted(soon, key=heat, reverse=True)[:10]
    if not top: return []
    items = '\n'.join(json.dumps({'i': i, 'name': u['name'], 'date': u['when'][:10], 'venue': u['venue'], 'url': u['url']}, ensure_ascii=False) for i, u in enumerate(top))
    res = omp(f"""Use web_search. For each Mumbai event below, find from official pages or credible recent posts: cheapest ticket price in INR, whether
entry is free, whether food is included or free, main sponsors, and the best way to get in (lottery, early bird, student pass, volunteer, RSVP).
Say "unknown" when you cannot find it. Never guess. ONLY JSON lines: {{"i":N,"price":"...","free":true|false|null,"food":"...","sponsors":"...","get_in":"<=15 words","source":"<url you used>"}}
{items}""")
    out = []
    for r in res:
        i = r.get('i')
        if not isinstance(i, int) or i >= len(top): continue
        u = top[i]
        out.append(f"• **{u['name'][:55]}** ({u['when'][:10]}): {r.get('price','?')}{' · FREE' if r.get('free') else ''} · food: {r.get('food','?')} · "
                   f"sponsors: {str(r.get('sponsors','?'))[:50]} · get in: {r.get('get_in','?')} <{r.get('source', u['url'])}>")
    return out

def chunks(title, lines):
    msgs, buf = [], title
    for l in lines:
        if len(buf) + len(l) > 1900: msgs.append(buf); buf = ''
        buf += '\n' + l
    msgs.append(buf); return msgs

def main():
    dry = '--dry-run' in sys.argv
    parts = [('🩺 **Events watcher health (last run vs recent median)**', health())]
    parts.append(('🔎 **New sources worth adding (snowball pass, each link checked)**', new_sources() or ['nothing new and verified this week']))
    parts.append(('🎯 **Deep-dive: top 10 upcoming events in the next 30 days**', deep_dive() or ['no upcoming events cached yet']))
    for title, lines in parts:
        for m in chunks(title, lines):
            print(m) if dry else W.send({'content': m})

if __name__ == '__main__':
    main()
