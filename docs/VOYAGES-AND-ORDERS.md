# Voyages, standing orders and personality (2026-12-16)

Code: `piratebox_rpg.py` (voyages, orders, records, anniversaries), `piratebox_quips.py` (OLED lines), both used by
`piratebox_progression.py`, which stays the only writer. State is `rpg` in the same save, so saving, recovery copies and
backups are unchanged (`PROGRESSION-RELIABILITY.md`). Schema is still 1: the previous daemon can load a newer save.

**Spoilers:** secret achievements, sealed orders and rare encounters are described only in the code and tests. Keep them
out of docs, web pages and reports.

## Voyages
- **Under way** means running on battery with no Ethernet cable. On battery *with* a cable is a power cut at the desk.
- It becomes a voyage, with a number, after **30 minutes**. Shorter outings leave no trace.
- It ends after **15 minutes** on external power or 3 hours tied up by cable. A shorter top-up does not split it.
- A daemon restart changes nothing. A shutdown pauses it: switched on again within 12 hours it continues, otherwise it is
  closed as of the last moment at sea. The log says whether that shutdown was orderly, on a low battery, or a sudden loss.
- Without power readings the clock stops; after 2 hours of that the record is closed as incomplete. Nothing is guessed.
- XP is 5 + 2 per full hour, at most 15, for **one voyage a day**. Orders and achievements also count one a day. Every
  voyage is still logged. The last 60 are kept.
- Recorded: duration, how it ended, battery start/end, Wh used, visitor and mesh counts, resupply, achievements earned.

**Satellite receiver (2026-12-17):** `world()` takes the running distance and climb totals from `piratebox_gnss.Odometer`. A
voyage keeps `m` and `climb` (metres; empty when there was no fix at all, which is not the same as zero), and two orders need a
receiver with a fix. Poor fixes and drift count nothing (`GNSS-DESIGN.md` §5). Coordinates never enter `rpg`: `public()` is an
allow-list, but the backup is not.

## Standing orders
One each of *watch* (about a day), *passage* (about a week) and *charter* (months), and now and then a *sealed* one.
They measure counters that ordinary use moves. None can fail; a stale one is quietly replaced with no entry and no loss.
Only orders this box can currently do are drawn (no mesh order without a mesh radio, and so on). None asks for a
transmission, a drained battery or an emergency exercise, and a test enforces the list of things they may measure.
XP: 8 / 25 / 100 / 40.

## Balance
| | Before | Now |
|---|---|---|
| SSH | 5 XP for every connected hour | 5 XP per visit, two a day; 30 minutes away starts a new visit |
| Warning tier | any warning halved hourly XP | only a real power warning (low battery, undervoltage) does |
| Resilience | moved only by Emergency exercises | also by healthy running and by coming back from power loss |
| Ranks | gaps of up to 25 levels | six new titles in between; no old one moved |

Two traits were added, Wanderlust and Attunement. Nothing was recalculated or taken back. Simulated year from zero: about
21,300 XP always at home, 27,000 sailing four hours every day (17,520 is the hourly XP alone).

## Data and privacy
The mesh daemon's directory is closed to the OLED user. The root export that already runs every 30 s copies a few
anonymous counts from its visitor-safe `public.json` into `progression-public.json`. No names, messages, places or
visitor identities enter Progression.

Tests: `tools/test_rpg.py`, `tools/test_rpg_web.py`.
