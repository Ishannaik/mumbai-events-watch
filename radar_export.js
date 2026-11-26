// Prints radar's relevant, unexpired events as JSON (for journal/scripts/events_watch.py). No Telegram, no seen.json.
import { fetchDevpost } from "./sources/devpost.js";
import { fetchDevfolio } from "./sources/devfolio.js";
import { fetchMLH } from "./sources/mlh.js";
import { fetchHackerEarth } from "./sources/hackerearth.js";
import { fetchHackCulture } from "./sources/hackculture.js";
import { fetchHackBriven } from "./sources/hackbriven.js";
import { fetchSarvam } from "./sources/sarvam.js";
import { idFor, isRelevant, isExpired } from "./filter.js";
const rs = await Promise.allSettled([fetchDevpost(), fetchDevfolio(), fetchMLH(), fetchHackerEarth(), fetchHackCulture(), fetchHackBriven(), fetchSarvam()]);
const all = rs.flatMap((r) => (r.status === "fulfilled" ? r.value : []));
const seen = new Map();
for (const e of all) { if (!isRelevant(e) || isExpired(e)) continue; const id = idFor(e); if (!seen.has(id)) seen.set(id, { ...e, id }); }
process.stdout.write(JSON.stringify([...seen.values()]));
