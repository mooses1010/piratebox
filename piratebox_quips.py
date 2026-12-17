#!/usr/bin/env python3
"""Restless Anchor's lines for the flourish beat on the OLED.

Data plus one chooser. Every line fits the 128 px display (23 characters,
tested). A context's lines are used only while daemon-known facts support it,
so nothing here is ever a guess. {curly} facts come from facts() and a line
whose fact is missing is simply not a candidate.
"""
from collections import deque

ANY = (
    "Radio go brrr.", "Oh hai, matey.", "LAN acquired.", "Offline. As intended.", "Channel six, ahoy.",
    "Few bars, big heart.", "Off-grid, lovin' it.", "Mast up, hope's low.", "Come aboard, matey.",
    "Anchored. Restless.", "I am the cloud now.", "No ads at sea.", "Cookies? Hardtack.",
    "Terms: be excellent.", "Swabbing the cache.", "404: land not found.", "Packets, ho!",
    "Barnacles defragged.", "My hull is plastic.", "Steady as she pings.", "Parrot not included.",
    "Walk the plank? DHCP.", "Yarr. That's the log.", "All hands on disk.", "Ship's cat: pending.",
    "Port 80, all ashore.", "Salt-resistant-ish.", "Knots? Cat5 or rope?", "Sextant says: here.",
    "The map ends here.", "Rum ration: 5 volts.", "I dream of antennas.", "Sea state: desk.",
    "Plot thickens. Grog?", "Kraken-free since boot", "Small box. Big ocean.", "Keeping the lamp lit.",
)
CONTEXT = {
    "voyage": ("Under way. Finally.", "Wind in my heatsink.", "No strings. No cables.", "Land is for chargers.",
               "Voyage {voyage}. Onward!", "{sea} at sea so far.", "Best run yet: {best}.", "Sails up, volts down.",
               "This beats the shelf.", "Where to, Captain?", "Every bump a wave."),
    "battery": ("On battery. Bold.", "Sipping electrons.", "Amps are provisions.", "{percent}% in the hold.",
                "Trim the sails a bit.", "Shore power? Pah."),
    "mesh": ("I hear {sails} sails.", "Voices on the wind.", "Mesh murmurs tonight.", "LoRa lore, overheard.",
             "Far ships, faint pings.", "{packets} pings heard.", "Hop, hop, hello.", "Listening. Always.",
             "Who goes ping there?"),
    "offline": ("No word from shore.", "{offline} without news.", "Shore's gone quiet.", "We have our own charts.",
                "News keeps. So do I."),
    "online": ("Shore line's fast.", "Fresh news aboard.", "Tied up. Reading mail.", "Tethered, not tamed."),
    "dawn": ("Dawn. Coffee? Grog?", "First light, Captain.", "Morning tide's in.", "Sun's up. So am I."),
    "day": ("Fair skies, I'm told.", "Noon sights, please.", "Busy doing nothing."),
    "evening": ("Lamps lit, Captain.", "Red sky tonight?", "Evening tide turning."),
    "night": ("Stars make fine maps.", "Midnight oil: 5 volts.", "Hush. Night watch.", "All's well. So far.",
              "The dark is just wide."),
    "guests": ("{guests} aboard. Ahoy!", "{guests} scallywag(s)!", "Wipe yer boots.", "Guests! Look lively.",
               "Mind the plank."),
    "alone": ("Just me and the fan.", "Crew of one. Me.", "Quiet decks today.", "Echo... echo..."),
    "warm": ("Warm in the engine rm.", "Is it hot in here?", "{cpu}C below decks.", "Fan me, sailor."),
    "dark": ("Who doused the lamp?", "Dark in here. Cozy."),
    "bright": ("Bright out! Squinting.", "Sunlight! My old foe."),
    "veteran": ("{days} days running.", "{voyages} voyages logged.", "{visitors} souls welcomed.", "{boots} landings. Still up.",
                "I've seen things. Logs.", "{title}, at yer service."),
    "anniversary": ("It's my birthday!", "Another year afloat.", "Cake? In the USB port."),
}


def facts(state, w, uptime_text, title, cpu_c, lux, now_hour, anniversary) -> tuple:
    """-> (contexts that are true right now, values for {curly} facts)."""
    r, s, on = state["rpg"], state["stats"], []
    v = r["voyage"]
    sailing = bool(v and v["n"] and w["source"] == "battery" and w["shore"] is not True)
    if sailing:
        on.append("voyage")
    if w["source"] == "battery":
        on.append("battery")
    sails = (w["mesh"] or {}).get("heard_1h", 0)
    if sails:
        on.append("mesh")
    if w["online"] is False and r["offline_s"] >= 3 * 3600:
        on.append("offline")
    elif w["online"]:
        on.append("online")
    if w["time_ok"]:
        on.append("night" if now_hour >= 22 or now_hour < 5 else "dawn" if now_hour < 9
                  else "day" if now_hour < 17 else "evening")
        if anniversary:
            on.append("anniversary")
    if w["clients"] is not None:
        on.append("guests" if w["clients"] else "alone")
    if cpu_c is not None and cpu_c >= 70:
        on.append("warm")
    if lux is not None:
        on.extend(["dark"] if lux < 2 else ["bright"] if lux > 5000 else [])
    on.append("veteran")
    best = r["records"].get("voyage")
    vals = {
        "voyage": v["n"] if sailing else None, "sea": uptime_text(v["sea"]) if sailing else None,
        "best": uptime_text(best["v"]) if best else None,
        "percent": round(w["percent"]) if w["percent"] is not None else None,
        "sails": sails or None, "packets": round(r["tally"].get("packets", 0)) or None,
        "offline": uptime_text(r["offline_s"]), "guests": w["clients"] or None,
        "cpu": round(cpu_c) if cpu_c is not None else None, "days": int(s["lifetime_uptime_seconds"] // 86400) or None,
        "voyages": len(r["voyages"]) and r["voyage_count"] or None, "visitors": s["total_client_encounters"] or None,
        "boots": s["boots_observed"] or None, "title": title,
    }
    return on, vals


class Quips:
    """Picks a line: usually one that fits the moment, never one of the last
    40 unless nothing else is left."""
    RECENT = 40

    def __init__(self, rng):
        self.rng, self.recent = rng, deque(maxlen=self.RECENT)

    def choose(self, contexts=(), values=None) -> str:
        values = {k: v for k, v in (values or {}).items() if v is not None}

        def usable(lines):
            out = []
            for line in lines:
                if line in self.recent:
                    continue
                try:
                    text = line.format(**values)
                except KeyError:
                    continue
                if len(text) <= 23:
                    out.append((line, text))
            return out

        pools = [p for p in (usable(CONTEXT[c]) for c in contexts) if p]
        plain = usable(ANY)
        if pools and (not plain or self.rng.random() < 0.6):
            line, text = self.rng.choice(self.rng.choice(pools))
        elif plain:
            line, text = self.rng.choice(plain)
        else:
            self.recent.clear()
            line = text = ANY[0]
        self.recent.append(line)
        return text
