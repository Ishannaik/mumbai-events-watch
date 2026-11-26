#!/usr/bin/env python3
"""Mumbai events watcher, all categories.
Sources (no login): Luma discover, BookMyShow listing API, AllEvents.in, District home, and optional hackathon feeds
via rithvikshettyy/radar. Signals kept per event: going / interested / booked counts, sold out, spots left, price.
One batch LLM call tags category + a 1-10 fit score against your profile; keyword rules are the fallback.
New events go to Discord as embeds, best first. First run seeds silently.
Config comes from environment variables (see .env.example).
Usage: events_watch.py [--dry-run] [--no-llm] [--reset]
"""
import json, os, sys, re, html, time, uuid, random, datetime, pathlib, subprocess
import curl_cffi

STATE = pathlib.Path(os.environ.get('EVENTS_STATE_DIR', pathlib.Path.home() / '.local/state/events-watch')) / 'seen.json'
CH = os.environ.get('DISCORD_CHANNEL_ID', '')
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
LAT, LNG = float(os.environ.get('EVENTS_LAT', 19.076)), float(os.environ.get('EVENTS_LNG', 72.8777))
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36'}
SKIP_CITY = re.compile(r'\b(Pune|Lonavala|Hyderabad|Bengaluru|Bangalore|Delhi|Goa|Vasai|Nashik)\b', re.I)
BIG_VENUE = re.compile(r'Jio World|JWCC|NESCO Cent|Race ?Course|DY Patil|\bDOME\b|NSCI|MMRDA|CIDCO|Bombay Exhibition|Jamboree|Wankhede|Brabourne|World Trade Cent|IIT Bombay|NMACC', re.I)
BIG_NAME = re.compile(r'festival|\bfest\b|tour|comic ?con|expo|carnival|weekender|summit|conference|devfest|hackathon|gaming|esports|anime|food|wine|beer|coffee|flea|market|marathon|launch|demo day', re.I)
CAT_RULES = [('🎤 Concert', r'concert|live in|tour|festival|music|dj|gig|sunburn|lollapalooza'), ('😂 Comedy', r'comedy|stand ?up|open mic'),
             ('🍽️ Food & drink', r'food|wine|beer|coffee|brunch|dinner|tasting|whisky'), ('🦸 Comic/anime/gaming', r'comic|anime|cosplay|gaming|esports'),
             ('💻 Tech/AI', r'\bai\b|tech|hackathon|developer|devfest|startup|founder|claude|openai|summit|e-summit'),
             ('🖼️ Expo/market', r'expo|exhibition|flea|market|fair'), ('🏃 Sport/fitness', r'run\b|marathon|fitness|cycl|trek'),
             ('🎉 Party', r'party|nye|new year|club')]
COLOR = {'AI sweep': 0x00BCD4, 'Radar': 0xF5A623, 'Luma': 0x7C4DFF, 'BookMyShow': 0xE0457B, 'AllEvents': 0x1E88E5, 'District': 0x00A67E}

def log(*a): print(*a, file=sys.stderr)

def get(url, **kw):
    return curl_cffi.get(url, impersonate='chrome', timeout=30, **kw)

def ev(src, key, name, start, venue, url, img=None, price=None, cat_hint='', **sig):
    return {'src': src, 'key': f'{src}:{key}', 'name': html.unescape(html.unescape(name or '')).strip(), 'start': start, 'venue': (venue or '').strip(),
            'url': url, 'img': img, 'price': price, 'cat_hint': cat_hint, 'sig': {k: v for k, v in sig.items() if v not in (None, 0, '', False)}}

# ---------- sources ----------
def luma():
    out = {}
    for base in ('https://api.lu.ma/discover/get-paginated-events?latitude=19.076&longitude=72.8777&pagination_limit=50',
                 'https://api.lu.ma/discover/get-paginated-events?discover_place_api_id=discplace-Q5hkYsjZs1ZDJcU&pagination_limit=50'):
        cur = None
        for _ in range(10):
            d = get(base + (f'&pagination_cursor={cur}' if cur else ''), headers=UA).json()
            for x in d.get('entries', []):
                e, t = x['event'], x.get('ticket_info') or {}
                if e.get('location_type') != 'offline': continue
                g = e.get('geo_address_info') or {}
                p = t.get('price')
                price = 'free' if t.get('is_free') else (f"₹{p['cents']//100}" if isinstance(p, dict) and p.get('cents') else 'paid')
                out[e['api_id']] = ev('Luma', e['api_id'], e['name'], e['start_at'], g.get('sublocality') or g.get('city') or '',
                    'https://luma.com/' + e['url'], e.get('cover_url'), price, '', going=x.get('guest_count'),
                    sold_out=t.get('is_sold_out'), spots_left=t.get('spots_remaining'), approval=t.get('require_approval'))
            if not d.get('has_more'): break
            cur = d.get('next_cursor')
    return list(out.values())

BMS_CATS = ('music-shows', 'comedy-shows', 'performances', 'meetups', 'talks', 'exhibitions', 'screening', 'conferences', 'award-shows', 'nye-parties')
def bookmyshow(pages=12):
    bid = f'1.{random.randrange(10**8)}.{int(time.time()*1000)}'
    out = {}
    for cat in BMS_CATS:
        sid = None
        for page in range(1, pages + 1):
            p = {'region': 'MUMBAI', 'embedded': 'true', 'sortBy': 'earliestEventFirst', 'categories': cat}
            if sid: p |= {'scrollId': sid, 'pageId': page}
            h = {'x-app-code': 'WEBV2', 'x-platform-code': 'MOBILE-WEB', 'x-region-code': 'MUMBAI', 'x-region-slug': 'mumbai', 'x-bms-id': bid,
                 'referer': 'https://in.bookmyshow.com/explore/events-mumbai'}
            try:
                d = get('https://in.bookmyshow.com/api/explore/v1/discover/events-mumbai', params=p, headers=h).json()
            except Exception as e:
                log('BMS', cat, page, e); break
            sc = (d.get('meta') or {}).get('ldSchema', {}).get('eventsSchema') or []
            for e in sc:
                u = e.get('url')
                if not u or u in out: continue
                img = e.get('image'); img = img[0] if isinstance(img, list) else img
                loc = e.get('location') or {}
                out[u] = ev('BookMyShow', u.rstrip('/').split('/')[-1], e.get('name'), e.get('startDate'), loc.get('name'), u, img, None, cat)
            sid = d.get('scrollId')
            if not sid or not sc: break
            time.sleep(1.0)
    return list(out.values())

AE_PAGES = ('all', 'concerts', 'parties', 'food-drinks', 'business', 'exhibitions', 'comedy', 'sports', 'art', 'workshops')
CARD = re.compile(r'data-eid="(\d+)"(.*?)(?=data-eid="\d+"|$)', re.S)
def allevents():
    out = {}
    for pg in AE_PAGES:
        try:
            t = get(f'https://allevents.in/mumbai/{pg}', headers=UA).text
        except Exception as e:
            log('AE', pg, e); continue
        cards = {}
        for eid, body in CARD.findall(t):
            m = re.search(r'(\d[\d,]*)\+?\s*Interested', body)
            pr = re.search(r'price-container[^>]*>(.*?)</div>', body, re.S)
            prs = re.sub(r'<[^>]+>|\s+', ' ', pr.group(1)).strip() if pr else ''
            c = cards.setdefault(eid, {})
            if m: c['interested'] = int(m.group(1).replace(',', ''))
            if prs and not c.get('price'): c['price'] = prs[:30]
        for blk in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S):
            try: data = json.loads(blk)
            except Exception: continue
            for e in (data if isinstance(data, list) else [data]):
                if not isinstance(e, dict) or 'Event' not in str(e.get('@type', '')): continue
                u = e.get('url') or ''
                eid = u.rstrip('/').split('/')[-1]
                if not eid or eid in out: continue
                loc = e.get('location') or {}
                if isinstance(loc, list): loc = loc[0] if loc else {}
                img = e.get('image'); img = img[0] if isinstance(img, list) else img
                c = cards.get(eid, {})
                out[eid] = ev('AllEvents', eid, e.get('name'), e.get('startDate'), loc.get('name'), u, img, c.get('price'),
                              pg if pg != 'all' else '', interested=c.get('interested'))
        time.sleep(1.0)
    return list(out.values())

def district():
    h = {'content-type': 'application/json', 'x-guest-token': '1212', 'x-device-id': str(uuid.uuid4()), 'x-app-type': 'ed_web',
         'x-available-tabs': 'events', 'x-user-lat': str(LAT), 'x-user-lng': str(LNG)}
    loc = {'user_lat': LAT, 'user_lng': LNG, 'gps_lat': LAT, 'gps_lng': LNG}
    r = curl_cffi.post('https://www.district.in/gw/web/get_discovery_results', headers=h, json={'location': loc, 'layout_type': 'events_home_v2'},
                       impersonate='chrome', timeout=30).json()['EDSResponse']
    out = []
    def walk(n):
        if isinstance(n, dict):
            if 'EventData' in n:
                e = n['EventData']
                if e.get('event_slug'):
                    st = datetime.datetime.fromtimestamp(e['start_time_epoch'], IST).isoformat() if e.get('start_time_epoch') else None
                    out.append(ev('District', e['event_slug'], e.get('name'), st, f"{e.get('venue_name','')}, {e.get('locality','')}",
                                  f"https://www.district.in/events/{e['event_slug']}", e.get('horizontal_image') or e.get('image'),
                                  e.get('price_string'), '', attended=e.get('number_attended')))
            for v in n.values(): walk(v)
        elif isinstance(n, list):
            for v in n: walk(v)
    walk(r)
    return out

def radar():
    """Hackathon feeds from rithvikshettyy/radar (Devfolio, Devpost, MLH, HackerEarth, HackCulture, HackBriven, Sarvam).
    Keeps Mumbai ones and India (Devfolio/HackCulture/HackBriven) online ones. 'start' is the registration deadline."""
    if not RADAR_DIR: return []
    r = subprocess.run(['node', 'src/export.js'], cwd=RADAR_DIR, capture_output=True, text=True, timeout=240)
    out = []
    for e in json.loads(r.stdout or '[]'):
        loc = e.get('location') or ''
        mum = re.search(r'mumbai|thane|powai', loc, re.I)
        india_online = e.get('source') in ('devfolio', 'hackculture', 'hackbriven', 'sarvam') and re.fullmatch(r'\s*(online|remote)\s*', loc, re.I)
        if not (mum or india_online) or not e.get('deadline'): continue
        out.append(ev('Radar', e['id'], e.get('title'), e['deadline'], loc or 'online', e.get('url'), None,
                      'register by ' + e['deadline'][:10], 'hackathon'))
    return out

# ---------- merge / rank ----------
def day(e):
    try: return datetime.datetime.fromisoformat(str(e['start']).replace('Z', '+00:00')[:25]).astimezone(IST) if 'T' in str(e['start']) else datetime.datetime.fromisoformat(str(e['start'])[:10]).replace(tzinfo=IST)
    except Exception: return None

def norm(n):
    n = re.sub(r'\b(mumbai|in|live|the|20\d\d|india tour)\b', ' ', n.lower())
    return re.sub(r'[^a-z0-9]', '', n)[:20]

def merge(lists):
    """Same event on two sites -> one row; signals and price are unioned, first source wins the link."""
    rows = {}
    for e in (x for l in lists for x in l):
        d = day(e)
        if not d or d.date() < datetime.datetime.now(IST).date(): continue
        if SKIP_CITY.search(e['venue']) or SKIP_CITY.search(e['name'] or ''): continue
        k = norm(e['name']) + d.strftime('%m%d')
        if k in rows:
            r = rows[k]; r['also'].append(e['src']); r['sig'] |= {a: b for a, b in e['sig'].items() if a not in r['sig']}
            r['price'] = r['price'] or e['price']; r['img'] = r['img'] or e['img']; r['keys'].append(e['key'])
        else:
            rows[k] = e | {'also': [], 'keys': [e['key']], 'when': d}
    return list(rows.values())

def rule_cat(e):
    s = f"{e['name']} {e['cat_hint']}"
    for c, rx in CAT_RULES:
        if re.search(rx, s, re.I): return c
    return '✨ Other'

def heat(e):
    s = e['sig']; n = max(s.get('going', 0) or 0, s.get('interested', 0) or 0, s.get('attended', 0) or 0)
    big = bool(BIG_VENUE.search(e['venue']) or BIG_NAME.search(e['name']))
    return n, big

PROFILE = os.environ.get('EVENTS_PROFILE') or (open(os.environ['EVENTS_PROFILE_FILE']).read().strip() if os.environ.get('EVENTS_PROFILE_FILE') else
    "Likes big sponsor-paid events (free entry, food, swag), AI and developer meetups, hackathons, big concerts and festivals, "
    "Comic Con, anime, gaming, food festivals, expos. Paid events are fine. Dislikes kids events, small craft workshops.")
LLM_CMD = os.environ.get('LLM_CMD', 'omp -p --model openai-codex/gpt-6.1-terra --no-session').split()
RADAR_DIR = os.environ.get('RADAR_DIR', '')

def llm_tag(rows):
    """One batch call. Returns {idx: (category, score, why)}; empty dict on any failure (rules then decide)."""
    items = [{'i': i, 'name': r['name'][:90], 'venue': r['venue'][:50], 'date': r['when'].strftime('%d %b'), 'hint': r['cat_hint'], 'signals': r['sig']}
             for i, r in enumerate(rows)]
    prompt = (f"{PROFILE}\nFor each event return JSON lines only, one per event: "
              '{"i":N,"cat":"<one of Concert, Comedy, Food & drink, Comic/anime/gaming, Tech/AI, Expo/market, Sport/fitness, Party, Theatre/arts, Other>",'
              '"score":1-10 fit for this profile,"why":"<=8 words"}. Use only the given fields, do not invent facts.\n'
              + '\n'.join(json.dumps(x, ensure_ascii=False) for x in items))
    try:
        r = subprocess.run(LLM_CMD + [prompt], capture_output=True, text=True,
                           timeout=600, cwd='/tmp')
        out = {}
        for ln in r.stdout.splitlines():
            m = re.search(r'\{.*\}', ln)
            if not m: continue
            try: o = json.loads(m.group(0))
            except Exception: continue
            if isinstance(o.get('i'), int) and 0 <= o['i'] < len(rows):
                out[o['i']] = (str(o.get('cat', 'Other')), int(o.get('score', 0) or 0), str(o.get('why', ''))[:60])
        log(f'llm tagged {len(out)}/{len(rows)}')
        return out
    except Exception as e:
        log('llm failed', e); return {}

EMO = {c.split(' ', 1)[1]: c for c, _ in CAT_RULES} | {'Theatre/arts': '🎭 Theatre/arts', 'Other': '✨ Other'}

def embed(r):
    n, big = heat(r)
    s = r['sig']; sig = []
    if s.get('going'): sig.append(f"{s['going']} going")
    if s.get('interested'): sig.append(f"{s['interested']}+ interested")
    if s.get('attended'): sig.append(f"{s['attended']} booked")
    if s.get('spots_left'): sig.append(f"{s['spots_left']} spots left")
    if s.get('sold_out'): sig.append('SOLD OUT')
    if s.get('approval'): sig.append('needs approval')
    f = [{'name': '🏷️ Category', 'value': r['cat'], 'inline': True},
         {'name': '📅 When', 'value': r['when'].strftime('%a %d %b, %H:%M') if r['when'].hour or r['when'].minute else r['when'].strftime('%a %d %b'), 'inline': True},
         {'name': '📍 Where', 'value': (r['venue'] or '?')[:60], 'inline': True},
         {'name': '💸 Price', 'value': (r['price'] or 'not listed')[:30], 'inline': True},
         {'name': '📊 Signals', 'value': ', '.join(sig) or 'none listed', 'inline': True},
         {'name': '🎟️ Source', 'value': ' + '.join([r['src']] + sorted(set(r['also']) - {r['src']})), 'inline': True}]
    if r.get('why'): f.append({'name': f"🧠 Fit {r['score']}/10", 'value': r['why'], 'inline': False})
    e = {'title': (('🔥 ' if big and n >= 100 else '') + r['name'])[:250], 'url': r['url'], 'color': COLOR.get(r['src'], 0x888888), 'fields': f}
    if r.get('img') and str(r['img']).startswith('http'): e['thumbnail'] = {'url': r['img']}
    return e

def send(payload):
    tok = os.environ.get('DISCORD_BOT_TOKEN')
    if not tok or not CH:
        log('DISCORD_BOT_TOKEN / DISCORD_CHANNEL_ID not set, printing instead'); print(json.dumps(payload, ensure_ascii=False)); return
    r = subprocess.run(['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}', '-X', 'POST', '-H', f'Authorization: Bot {tok}', '-H', 'Content-Type: application/json',
                        '-H', 'User-Agent: DiscordBot (https://github.com/mumbai-events-watch, 1.0)', '--data-binary', '@-',
                        f'https://discord.com/api/v10/channels/{CH}/messages'], input=json.dumps(payload), capture_output=True, text=True)
    if r.stdout != '200': log('discord', r.stdout)
    time.sleep(1.2)

def main():
    dry, no_llm = '--dry-run' in sys.argv, '--no-llm' in sys.argv
    if '--reset' in sys.argv and STATE.exists(): STATE.unlink()
    got, counts = [], {}
    for name, fn in (('Luma', luma), ('BookMyShow', bookmyshow), ('AllEvents', allevents), ('District', district), ('Radar', radar)):
        try: l = fn()
        except Exception as e: log(name, 'FAILED', e); l = []
        counts[name] = len(l); got.append(l)
    rows = merge(got)
    hist = STATE.parent / 'runs.jsonl'; hist.parent.mkdir(parents=True, exist_ok=True)
    with open(hist, 'a') as h:
        h.write(json.dumps({'ts': datetime.datetime.now(IST).isoformat(timespec='minutes'), 'counts': counts, 'merged': len(rows)}) + '\n')
    (STATE.parent / 'upcoming.json').write_text(json.dumps(
        [{k: r[k] for k in ('src', 'name', 'venue', 'url', 'price', 'sig', 'cat_hint')} | {'when': r['when'].isoformat(), 'also': r['also']} for r in rows], ensure_ascii=False))
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else None
    new = [r for r in rows if seen is not None and not set(r['keys']) & seen]
    log('sources', counts, 'merged', len(rows), 'new', len(new))
    # Rules pre-rank; only the top 80 go to the LLM so one call stays small.
    for r in new:
        n, big = heat(r); r['pre'] = (2 if big else 0) + (2 if n >= 200 else 1 if n >= 50 else 0)
    new.sort(key=lambda r: -r['pre'])
    tags = llm_tag(new[:80]) if new and not no_llm else {}
    for i, r in enumerate(new):
        c, sc, why = tags.get(i, (None, 0, ''))
        r['cat'] = EMO.get(c, rule_cat(r)) if c else rule_cat(r)
        n, big = heat(r)
        r['score'] = sc or (5 + (2 if big else 0) + (2 if n >= 200 else 1 if n >= 50 else 0))
        r['why'] = why
    pick = sorted((r for r in new if r['score'] >= 6), key=lambda r: (-r['score'], -heat(r)[0], r['when']))[:20]
    if seen is None: print(f'seeded {len(rows)} events silently')
    elif pick:
        head = {'content': f"📅 **{len(pick)} new Mumbai events worth a look** (of {len(new)} new, {len(rows)} upcoming · {', '.join(f'{k} {v}' for k, v in counts.items())})"}
        batches = [pick[i:i + 10] for i in range(0, len(pick), 10)]
        for j, b in enumerate(batches):
            p = (head if j == 0 else {}) | {'embeds': [embed(r) for r in b]}
            print(json.dumps(p, ensure_ascii=False)[:3000]) if dry else send(p)
    if not dry:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(sorted((seen or set()) | {k for r in rows for k in r['keys']})))
    print(f"{len(rows)} upcoming, {len(new)} new, {len(pick)} sent")

if __name__ == '__main__':
    main()
