# mumbai-events-watch

A Discord bot that tells you what is worth going to in Mumbai: concerts, comedy, food festivals, tech meetups, hackathons, expos, Comic Con, all in one feed. It pulls from five public sources, merges duplicates, keeps the head-count signals each site exposes, ranks events with one LLM call, and posts only new events as Discord embeds.

No logins, no paid APIs. Python plus one optional Node helper.

## What it does

| Job | Script | Default schedule |
|---|---|---|
| Pull every source, merge, rank, post new events | `events_watch.py` | daily, 10:15 and 19:15 IST |
| Find events no listing site carries (LLM web search + grok X search), verify each URL | `events_sweep.py` | Sunday 11:30 |
| Health check, find new sources, deep-dive the top 10 | `events_improve.py` | Sunday 13:00 |

### Sources

| Source | How | Signal it gives | Notes |
|---|---|---|---|
| Luma | public `discover/get-paginated-events` API, by lat/lng and by place id | going, spots left, sold out, needs approval, price | best signals of any source |
| BookMyShow | `/api/explore/v1/discover/events-<city>` per category, `ldSchema.eventsSchema` | none | needs a browser TLS fingerprint (`curl_cffi` impersonate) and an `x-bms-id` header; no prices in the listing |
| AllEvents.in | city category pages, ld+json plus the card HTML | "N+ Interested" | |
| District (Zomato) | `gw/web/get_discovery_results` | number booked | a logged-out visitor only gets ~9 home-page events; `load_more` returns the same page |
| Hackathons | [rithvikshettyy/radar](https://github.com/rithvikshettyy/radar) feeds (Devfolio, Devpost, MLH, HackerEarth, HackCulture, HackBriven, Sarvam) via `radar_export.js` | registration deadline | optional, set `RADAR_DIR` |

### Each card shows

Category, date, venue, price, signals (going / interested / booked / spots left / sold out), every source the event was found on, and a one-line fit reason from the LLM. 🔥 marks a big venue or festival with 100+ people interested.

## What we learned building it

1. **Code collects, the LLM judges.** Scrapers can't miss a listed event and cost nothing. An LLM-only cron misses most events (web search returns ~10 results, not 500) and invents dates. So code fetches everything, and one batch LLM call ranks only the top 80 after a keyword pre-rank. Same split as [luma-sf-scout](https://github.com/nishantdhongadi/luma-sf-scout).
2. **One LLM call per run, never one per event.** Rules are the fallback when the call fails, so a dead model never stops the digest.
3. **Verify anything an LLM proposes.** The weekly sweep opens each proposed URL and needs 2+ distinctive words of the event name on the page before it is posted.
4. **Signals beat categories.** "590+ interested" tells you more than "Concert". Keep every count a source exposes and union them across sources.
5. **The same event shows up on 2-3 sites with different names** ("Sunburn Festival 2026" vs "Sunburn Festival 2026 - Mumbai"). Merge on a normalised name with city and year words stripped, plus the date.
6. **Big ticketing APIs are open once the client looks like a browser.** Plain curl gets a 403 from BookMyShow; `curl_cffi` with `impersonate="chrome"` works from a datacenter IP. The endpoint and headers came from [blr-today/ingest](https://github.com/blr-today/ingest), the best city-events pipeline we found (Bengaluru, dozens of sources).
7. **`grok -p` prints its answer and then never exits.** Run it in its own process group, poll its output until it contains JSON and has been quiet for 30 s, then kill the group. It takes 7+ minutes per search, fine for a weekly job.
8. **Log source counts every run.** A source returning 0 is how you learn an API changed. `events_improve.py` flags any source at 0 or below half its recent median.
9. **Snowball for sources.** Start from one good scraper, then follow what it links, credits or forks. That is how blr-today, radar and luma-sf-scout were found, and the weekly pass keeps doing it.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in DISCORD_BOT_TOKEN, DISCORD_CHANNEL_ID, EVENTS_PROFILE
set -a; . ./.env; set +a
python3 events_watch.py --dry-run --no-llm   # first look, sends nothing
python3 events_watch.py                      # first real run seeds silently
```

Optional hackathon feeds: clone radar, copy `radar_export.js` to `<radar>/src/export.js`, run `npm install` there, set `RADAR_DIR`.

The LLM is any CLI that takes a prompt as its last argument and prints text (`LLM_CMD`). The sweep and improve passes need one with web search.

Systemd user units are in `systemd/`.

## Credits

- [blr-today/ingest](https://github.com/blr-today/ingest): BookMyShow and District endpoints and headers.
- [rithvikshettyy/radar](https://github.com/rithvikshettyy/radar): India hackathon sources.
- [nishantdhongadi/luma-sf-scout](https://github.com/nishantdhongadi/luma-sf-scout): the code-fetches / agent-judges split.

## License

GPL-3.0, because the BookMyShow and District logic follows blr-today/ingest (GPL-3.0).
