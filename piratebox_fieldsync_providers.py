#!/usr/bin/env python3
"""
FieldSync information providers (docs/FIELDSYNC-DESIGN.md §5).

Each provider is independent: it declares its priority tier, category,
what location data it needs, a default refresh interval and a byte cap,
and implements collect(ctx, http) -> payload | UNCHANGED. The engine
(piratebox_fieldsync.py) decides *when* to run it and stores the result
atomically; a provider never touches the cache itself.

Downloaded content is untrusted data: parsed with size caps, never executed,
never rendered as HTML (summaries are stripped to plain text here, and PHP
escapes everything again on output). Only https:// URLs are fetched, and a
redirect may never leave https.

Tiers (operator priority, 2026-12-04):
    1 official emergency alerts    2 weather/forecast     3 regional hazards
    4 state/national information   5 global events/news   6 reference updates
    7 bulk assets (disabled by default, never automatic)
"""
import datetime as dt
import email.utils
import gzip
import html
import json
import math
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib

USER_AGENT = "PirateBox-FieldSync/1.0 (offline community information appliance)"
UNCHANGED = object()


class FetchError(Exception):
    pass


class BudgetExceeded(FetchError):
    pass


# ------------------------------------------------------------------ HTTP
class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise FetchError(f"refused redirect away from https: {newurl[:80]}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Http:
    """
    Bounded HTTPS client for one sync session. Tracks bytes against the
    session budget, sends conditional headers from `validators` (url ->
    {etag, last_modified}) and records new ones. Thread-unsafe by design
    (the engine is sequential).
    """

    def __init__(self, budget_bytes, validators=None, timeout=20.0, opener=None, abort=None):
        self.budget = budget_bytes
        self.used = 0
        self.requests = 0
        self.validators = validators if validators is not None else {}
        self.timeout = timeout
        self.abort = abort or (lambda: False)
        self.server_dates = []
        ctx = ssl.create_default_context()
        self.opener = opener or urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ctx), _HttpsOnlyRedirect())

    def get(self, url, max_bytes, conditional=True, accept=None):
        if urllib.parse.urlsplit(url).scheme != "https":
            raise FetchError("only https:// sources are fetched")
        if self.abort():
            raise FetchError("uplink lost")
        if self.used >= self.budget:
            raise BudgetExceeded("session download budget reached")
        headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
        if accept:
            headers["Accept"] = accept
        v = self.validators.get(url) if conditional else None
        if v:
            if v.get("etag"):
                headers["If-None-Match"] = v["etag"]
            if v.get("last_modified"):
                headers["If-Modified-Since"] = v["last_modified"]
        req = urllib.request.Request(url, headers=headers)
        self.requests += 1
        try:
            r = self.opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code == 304:
                self._date(e.headers)
                return None  # not modified
            raise FetchError(f"HTTP {e.code}")
        except urllib.error.URLError as e:
            raise FetchError(f"network: {str(e.reason)[:80]}")
        except (OSError, ValueError) as e:
            raise FetchError(f"network: {str(e)[:80]}")
        with r:
            self._date(r.headers)
            declared = r.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError(f"too large ({int(declared) // 1024} KB > {max_bytes // 1024} KB cap)")
            chunks, n = [], 0
            while True:
                if self.abort():
                    raise FetchError("uplink lost mid-download")
                b = r.read(65536)
                if not b:
                    break
                n += len(b)
                self.used += len(b)
                if n > max_bytes:
                    raise FetchError(f"exceeded {max_bytes // 1024} KB cap")
                if self.used > self.budget:
                    raise BudgetExceeded("session download budget reached mid-download")
                chunks.append(b)
            raw = b"".join(chunks)
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw = gunzip_capped(raw, max_bytes * 8)
            et, lm = r.headers.get("ETag"), r.headers.get("Last-Modified")
            if et or lm:
                self.validators[url] = {"etag": et, "last_modified": lm}
            return raw

    def get_json(self, url, max_bytes, conditional=True):
        raw = self.get(url, max_bytes, conditional, accept="application/geo+json, application/json")
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            raise FetchError("response was not valid JSON")

    def _date(self, headers):
        d = headers.get("Date") if headers else None
        if d:
            self.server_dates.append(d)


def gunzip_capped(raw, limit):
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = d.decompress(raw, limit)
    if d.unconsumed_tail:
        raise FetchError("decompressed size over cap")
    return out


# ------------------------------------------------------------------ parsing helpers
_TAG = re.compile(r"<[^>]{0,2000}>")
_WS = re.compile(r"\s+")


def plain(s, limit=400):
    """HTML/markup -> short plain text (never rendered as HTML anywhere)."""
    if not s:
        return ""
    s = html.unescape(_TAG.sub(" ", str(s)))
    s = _WS.sub(" ", s).strip()
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def text_block(s, limit=4000):
    """Official alert text: keep paragraphs, cap length."""
    if not s:
        return ""
    s = str(s).replace("\r", "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def safe_url(u):
    if not u:
        return None
    u = str(u).strip()
    return u if urllib.parse.urlsplit(u).scheme in ("http", "https") and len(u) < 600 else None


def _utc_if_naive(d):
    # Feeds that omit a UTC offset (GDACS "2026-12-04T19:35:57", RFC 822
    # "-0000") mean UTC. A naive datetime's .timestamp() would use the Pi's
    # own zone and shift every event by the local offset (8 h in PST, so
    # GDACS events looked like they happened "just now").
    return d.replace(tzinfo=dt.timezone.utc) if d.tzinfo is None else d


def ts_iso(s):
    if not s:
        return None
    try:
        return int(_utc_if_naive(dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))).timestamp())
    except ValueError:
        return None


def ts_rfc822(s):
    if not s:
        return None
    try:
        return int(_utc_if_naive(email.utils.parsedate_to_datetime(str(s))).timestamp())
    except (TypeError, ValueError, IndexError):
        return ts_iso(s)


def ts_ms(v):
    try:
        return int(int(v) / 1000)
    except (TypeError, ValueError):
        return None


def km_between(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return round(12742 * math.asin(math.sqrt(a)), 1)


def parse_xml(raw, max_bytes):
    if len(raw) > max_bytes:
        raise FetchError("XML over cap")
    if b"<!ENTITY" in raw:
        raise FetchError("refused XML with entity declarations")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as e:
        raise FetchError(f"invalid XML: {str(e)[:60]}")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_feed(raw, max_items=30, max_bytes=3_000_000):
    """RSS 2.0 / Atom -> [{title, url, published, summary}] (headlines only)."""
    root = parse_xml(raw, max_bytes)
    items = []
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("item", "entry"):
            continue
        f = {"title": "", "url": None, "published": None, "summary": ""}
        for ch in el:
            n = _local(ch.tag)
            if n == "title":
                f["title"] = plain(ch.text, 200)
            elif n == "link":
                f["url"] = safe_url(ch.get("href") or ch.text)
            elif n in ("pubDate", "published", "updated", "date") and not f["published"]:
                f["published"] = ts_rfc822(ch.text)
            elif n in ("description", "summary") and not f["summary"]:
                f["summary"] = plain(ch.text, 300)
        if f["title"]:
            f["id"] = f["url"] or f["title"]
            items.append(f)
        if len(items) >= max_items:
            break
    return items


# ------------------------------------------------------------------ providers
class Provider:
    id = ""
    name = ""
    source = ""          # who publishes it (shown with every item)
    tier = 5
    category = "news"    # official | weather | hazard | space | global | news | reference | bulk
    official = False     # official emergency information vs. general news
    interval_min = 60
    max_bytes = 1_000_000
    needs = ()           # subset of {"latlon", "us_state", "us"}
    bulk = False
    license_note = ""

    def available(self, loc):
        if "latlon" in self.needs and (loc.get("lat") is None or loc.get("lon") is None):
            return "needs coordinates (set them on the admin FieldSync page)"
        if "us" in self.needs and (loc.get("country") or "").upper() != "US":
            return "United States only"
        if "us_state" in self.needs and not re.fullmatch(r"[A-Z]{2}", (loc.get("subdivision") or "").upper()):
            return "needs a US state code"
        return None

    def collect(self, loc, http, prev):
        raise NotImplementedError

    def describe(self):
        return {k: getattr(self, k) for k in ("id", "name", "source", "tier", "category", "official",
                                              "interval_min", "max_bytes", "bulk", "license_note")} | {
            "needs": list(self.needs)}


def _nws_alert_items(data, scope, loc):
    items = []
    for f in (data or {}).get("features", [])[:200]:
        p = f.get("properties") or {}
        if p.get("status") not in (None, "Actual"):
            continue  # skip Test/Exercise/System messages
        items.append({
            "id": p.get("id") or f.get("id"),
            "title": plain(p.get("headline") or p.get("event"), 300),
            "event": plain(p.get("event"), 80),
            "area": plain(p.get("areaDesc"), 400),
            "severity": p.get("severity"), "urgency": p.get("urgency"), "certainty": p.get("certainty"),
            "msg_type": p.get("messageType"),
            "sender": plain(p.get("senderName"), 120),
            "published": ts_iso(p.get("sent")), "effective": ts_iso(p.get("effective")),
            "onset": ts_iso(p.get("onset")), "expires": ts_iso(p.get("expires")), "ends": ts_iso(p.get("ends")),
            "description": text_block(p.get("description"), 4000),
            "instruction": text_block(p.get("instruction"), 2000),
            "url": safe_url(p.get("@id") or p.get("id")),
            "scope": scope, "official": True,
        })
    return items


class NwsAlertsLocal(Provider):
    id, name, source = "nws_alerts_local", "Local weather alerts", "National Weather Service"
    tier, category, official, interval_min, max_bytes = 1, "official", True, 10, 1_500_000
    needs = ("latlon", "us")
    license_note = "U.S. Government work (public domain)"

    def collect(self, loc, http, prev):
        url = f"https://api.weather.gov/alerts/active?point={loc['lat']:.4f},{loc['lon']:.4f}"
        data = http.get_json(url, self.max_bytes)
        if data is None:
            return UNCHANGED
        return {"items": _nws_alert_items(data, "local", loc), "query": "point"}


class NwsAlertsState(Provider):
    id, name, source = "nws_alerts_state", "Statewide weather alerts", "National Weather Service"
    tier, category, official, interval_min, max_bytes = 1, "official", True, 15, 3_000_000
    needs = ("us_state",)
    license_note = "U.S. Government work (public domain)"

    def collect(self, loc, http, prev):
        url = f"https://api.weather.gov/alerts/active?area={loc['subdivision'].upper()}"
        data = http.get_json(url, self.max_bytes)
        if data is None:
            return UNCHANGED
        return {"items": _nws_alert_items(data, "state", loc), "query": "area"}


class NwsForecast(Provider):
    id, name, source = "nws_forecast", "Forecast and current conditions", "National Weather Service"
    tier, category, official, interval_min, max_bytes = 2, "weather", True, 60, 1_500_000
    needs = ("latlon", "us")
    license_note = "U.S. Government work (public domain)"

    @staticmethod
    def _observation(http, station, station_name):
        """One station's latest report, measurements as NWS gives them (None = not reported)."""
        try:
            ob = http.get_json(f"https://api.weather.gov/stations/{urllib.parse.quote(station)}/observations/latest",
                               200_000, conditional=False)
        except FetchError:
            return None
        op = (ob or {}).get("properties") or {}
        val = lambda k: ((op.get(k) or {}).get("value"))
        if not op.get("timestamp"):
            return None
        return {"at": ts_iso(op.get("timestamp")), "text": plain(op.get("textDescription"), 80),
                "temp_c": val("temperature"), "dewpoint_c": val("dewpoint"),
                "wind_kmh": val("windSpeed"), "wind_dir": val("windDirection"),
                "gust_kmh": val("windGust"), "humidity": val("relativeHumidity"),
                "pressure_pa": val("barometricPressure"), "visibility_m": val("visibility"),
                "station": station, "station_name": station_name}

    def collect(self, loc, http, prev):
        key = f"{loc['lat']:.4f},{loc['lon']:.4f}"
        meta = (prev or {}).get("meta") or {}
        if meta.get("point") != key or not meta.get("forecast") or (http_now() - meta.get("meta_at", 0)) > 30 * 86400:
            pts = http.get_json(f"https://api.weather.gov/points/{key}", 200_000, conditional=False)
            p = (pts or {}).get("properties") or {}
            rel = ((p.get("relativeLocation") or {}).get("properties") or {})
            meta = {"point": key, "meta_at": http_now(),
                    "forecast": p.get("forecast"), "hourly": p.get("forecastHourly"),
                    "stations": p.get("observationStations"), "office": p.get("gridId"),
                    "near": ", ".join(x for x in (rel.get("city"), rel.get("state")) if x),
                    "timezone": p.get("timeZone"), "station": None}
            if not meta["forecast"]:
                raise FetchError("NWS has no forecast grid for these coordinates")
        out = {"meta": meta, "periods": [], "hourly": [], "observation": None}
        fc = http.get_json(meta["forecast"], self.max_bytes, conditional=False)
        for per in ((fc or {}).get("properties") or {}).get("periods", [])[:14]:
            out["periods"].append({
                "name": plain(per.get("name"), 40), "start": ts_iso(per.get("startTime")), "end": ts_iso(per.get("endTime")),
                "day": bool(per.get("isDaytime")), "temp": per.get("temperature"), "unit": per.get("temperatureUnit"),
                "pop": ((per.get("probabilityOfPrecipitation") or {}).get("value")),
                "wind": plain(f"{per.get('windSpeed') or ''} {per.get('windDirection') or ''}", 40),
                "short": plain(per.get("shortForecast"), 120), "detail": plain(per.get("detailedForecast"), 600)})
        out["updated"] = ts_iso(((fc or {}).get("properties") or {}).get("updateTime") or
                                ((fc or {}).get("properties") or {}).get("generatedAt"))
        if meta.get("hourly"):
            try:
                hr = http.get_json(meta["hourly"], self.max_bytes, conditional=False)
                # 48 h so the cache still covers the next day after several
                # hours offline; wind/humidity/dew point are already in this
                # response (no extra request).
                for per in ((hr or {}).get("properties") or {}).get("periods", [])[:48]:
                    dp = per.get("dewpoint") or {}
                    out["hourly"].append({"start": ts_iso(per.get("startTime")), "temp": per.get("temperature"),
                                          "unit": per.get("temperatureUnit"),
                                          "pop": ((per.get("probabilityOfPrecipitation") or {}).get("value")),
                                          "wind": plain(per.get("windSpeed"), 20),
                                          "wind_dir": plain(per.get("windDirection"), 4),
                                          "humidity": ((per.get("relativeHumidity") or {}).get("value")),
                                          "dewpoint_c": dp.get("value") if str(dp.get("unitCode", "")).endswith("degC") else None,
                                          "short": plain(per.get("shortForecast"), 60)})
            except FetchError:
                pass  # hourly is a bonus; the daily forecast already succeeded
        try:   # the station list: its own try, so a failure here costs no observation
            if meta.get("stations") and (not meta.get("station") or "alt_stations" not in meta):
                # Nearest first; the next two airports are kept as stand-ins
                # for a report that arrives without its measurements.
                st = http.get_json(meta["stations"] + "?limit=8", 300_000, conditional=False)
                feats = [(f.get("properties") or {}) for f in ((st or {}).get("features") or [])]
                if feats and not meta.get("station"):
                    meta["station"] = feats[0].get("stationIdentifier")
                    meta["station_name"] = plain(feats[0].get("name"), 80)
                meta["alt_stations"] = [[sp.get("stationIdentifier"), plain(sp.get("name"), 80)] for sp in feats
                                        if AIRPORT_STATION.match(str(sp.get("stationIdentifier") or ""))
                                        and sp.get("stationIdentifier") != meta.get("station")][:2]
        except FetchError:
            pass
        try:
            if meta.get("station"):
                latest = self._observation(http, meta["station"], meta.get("station_name"))
                # a stored report counts only for the same place (a new location starts afresh)
                same_place = ((prev or {}).get("meta") or {}).get("point") == key
                out["observation"] = choose_observation(latest, (prev or {}).get("observation") if same_place else None,
                                                        lambda: [self._observation(http, sid, name)
                                                                 for sid, name in meta.get("alt_stations") or []],
                                                        http_now())
        except FetchError:
            pass  # observations are a bonus too
        if not out["periods"]:
            raise FetchError("forecast response had no periods")
        return out


AIRPORT_STATION = re.compile(r"^K[A-Z0-9]{3}$")   # staffed/ASOS airport stations, not mesonet sites
OBSERVATION_MAX_AGE = 3 * 3600   # an older report is no stand-in for "now"


def observation_complete(o):
    """A report counts as complete when it carries a measured temperature.
    NWS sometimes publishes a station's latest report with only visibility
    filled in; it must not replace a good one."""
    return isinstance(o, dict) and o.get("temp_c") is not None and o.get("at")


def choose_observation(latest, previous, nearby, now):
    """Pick what "current conditions" shows (docs/FIELDSYNC-DESIGN.md).

    The station's latest report when it is complete. Otherwise the newest
    complete report not older than OBSERVATION_MAX_AGE: the one already
    stored for the same station (its own time kept) or the latest from one
    of the two nearest other airports (its own station and time). If the
    station does not answer, a complete stored report is kept while recent.
    Nothing is filled in from the forecast and nothing is merged; if no
    complete report is recent enough, the incomplete latest one is kept as
    it is. Every substitute names the incomplete report it stands in for
    ("skipped").
    `nearby` is called only when needed (it costs requests).
    """
    if latest is None:
        # no answer this time: a complete stored report still counts while recent
        if observation_complete(previous) and now - previous["at"] <= OBSERVATION_MAX_AGE:
            return previous
        return None
    if observation_complete(latest):
        return dict(latest, basis="latest")
    skipped = {"station": latest.get("station"), "station_name": latest.get("station_name"), "at": latest.get("at")}
    cands = []
    if observation_complete(previous) and previous.get("station") == latest.get("station") \
            and (previous.get("at") or 0) < (latest.get("at") or 0):
        # the stored report may itself be a stand-in: take only its own measurements
        prev = {k: v for k, v in previous.items() if k not in ("basis", "skipped")}
        cands.append(dict(prev, basis="earlier"))
    cands += [dict(o, basis="nearby") for o in (nearby() or []) if observation_complete(o)]
    fresh = [c for c in cands if now - c["at"] <= OBSERVATION_MAX_AGE]
    if not fresh:
        return dict(latest, basis="latest")
    best = max(fresh, key=lambda c: (c["at"], c["basis"] == "earlier"))   # a tie keeps the home station
    return dict(best, skipped=skipped)


def http_now():
    import time
    return int(time.time())


class UsgsQuakes(Provider):
    id, name, source = "usgs_quakes", "Earthquakes (past day, M2.5+)", "U.S. Geological Survey"
    tier, category, official, interval_min, max_bytes = 3, "hazard", True, 30, 2_000_000
    license_note = "U.S. Government work (public domain)"

    def collect(self, loc, http, prev):
        data = http.get_json("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson", self.max_bytes)
        if data is None:
            return UNCHANGED
        items = []
        for f in data.get("features", []):
            p = f.get("properties") or {}
            c = (f.get("geometry") or {}).get("coordinates") or [None, None, None]
            lon, lat = c[0], c[1]
            d = km_between(loc.get("lat"), loc.get("lon"), lat, lon)
            mag = p.get("mag")
            if d is not None and d <= 150:
                scope = "local"
            elif d is not None and d <= 600:
                scope = "regional"
            else:
                scope = "global"
            if scope == "global" and (mag or 0) < 4.5:
                continue
            items.append({"id": f.get("id"), "title": plain(p.get("title"), 160), "mag": mag,
                          "place": plain(p.get("place"), 120), "published": ts_ms(p.get("time")),
                          "updated": ts_ms(p.get("updated")), "lat": lat, "lon": lon,
                          "depth_km": c[2] if len(c) > 2 else None, "dist_km": d,
                          "tsunami": bool(p.get("tsunami")), "alert": p.get("alert"),
                          "felt": p.get("felt"), "url": safe_url(p.get("url")), "scope": scope, "official": True})
        items.sort(key=lambda i: (-(i["mag"] or 0)))
        return {"items": items[:150], "generated": ts_ms((data.get("metadata") or {}).get("generated"))}


class NifcFires(Provider):
    id, name, source = "nifc_fires", "Active wildfire incidents (state)", "National Interagency Fire Center (WFIGS)"
    tier, category, official, interval_min, max_bytes = 3, "hazard", True, 120, 1_500_000
    needs = ("us_state",)
    license_note = "U.S. Government data (public domain)"

    def collect(self, loc, http, prev):
        st = loc["subdivision"].upper()
        q = urllib.parse.urlencode({
            "where": f"POOState='US-{st}'",
            "outFields": "IncidentName,IncidentSize,PercentContained,FireDiscoveryDateTime,ModifiedOnDateTime_dt,POOCounty,IncidentTypeCategory",
            "f": "geojson", "resultRecordCount": "200"})
        data = http.get_json("https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services/"
                             "WFIGS_Incident_Locations_Current/FeatureServer/0/query?" + q, self.max_bytes)
        if data is None:
            return UNCHANGED
        items = []
        for f in data.get("features", []):
            p = f.get("properties") or {}
            if (p.get("IncidentTypeCategory") or "WF") != "WF":
                continue  # prescribed burns (RX) and others are not wildfire incidents
            c = (f.get("geometry") or {}).get("coordinates") or [None, None]
            d = km_between(loc.get("lat"), loc.get("lon"), c[1], c[0])
            name = re.sub(r"^\d+\s+", "", plain(p.get("IncidentName"), 80)).title()
            items.append({"id": plain(p.get("IncidentName"), 80) + "|" + str(p.get("FireDiscoveryDateTime")),
                          "title": (name or "Unnamed") + " Fire",
                          "acres": p.get("IncidentSize"), "contained": p.get("PercentContained"),
                          "county": plain(p.get("POOCounty"), 60), "type": p.get("IncidentTypeCategory"),
                          "published": ts_ms(p.get("FireDiscoveryDateTime")), "updated": ts_ms(p.get("ModifiedOnDateTime_dt")),
                          "lat": c[1], "lon": c[0], "dist_km": d,
                          "scope": "local" if (d is not None and d <= 100) else "state", "official": True})
        items.sort(key=lambda i: -(i["acres"] or 0))
        return {"items": items[:150]}


class NhcStorms(Provider):
    id, name, source = "nhc_storms", "Active tropical storms", "NOAA National Hurricane Center"
    tier, category, official, interval_min, max_bytes = 3, "hazard", True, 120, 500_000
    license_note = "U.S. Government work (public domain)"

    def collect(self, loc, http, prev):
        data = http.get_json("https://www.nhc.noaa.gov/CurrentStorms.json", self.max_bytes)
        if data is None:
            return UNCHANGED
        items = []
        for s in data.get("activeStorms", [])[:30]:
            adv = (s.get("publicAdvisory") or {})
            items.append({"id": s.get("id"), "title": plain(f"{s.get('classification') or ''} {s.get('name') or ''}", 80),
                          "classification": s.get("classification"), "intensity_kt": s.get("intensity"),
                          "pressure_mb": s.get("pressure"), "lat": s.get("latitudeNumeric"), "lon": s.get("longitudeNumeric"),
                          "movement": plain(f"{s.get('movementDir') or ''}° at {s.get('movementSpeed') or '?'} mph", 40),
                          "updated": ts_iso(s.get("lastUpdate")), "url": safe_url(adv.get("url")),
                          "scope": "global", "official": True})
        return {"items": items}


class SwpcSpaceWeather(Provider):
    id, name, source = "swpc", "Space weather", "NOAA Space Weather Prediction Center"
    tier, category, official, interval_min, max_bytes = 4, "space", True, 180, 600_000
    license_note = "U.S. Government work (public domain)"

    def collect(self, loc, http, prev):
        scales = http.get_json("https://services.swpc.noaa.gov/products/noaa-scales.json", 100_000, conditional=False)
        out = {"current": None, "items": []}
        cur = (scales or {}).get("0") or {}
        if cur:
            g = lambda k: {"scale": (cur.get(k) or {}).get("Scale"), "text": (cur.get(k) or {}).get("Text")}
            out["current"] = {"R": g("R"), "S": g("S"), "G": g("G"),
                              "at": ts_iso(f"{cur.get('DateStamp')}T{cur.get('TimeStamp')}Z") if cur.get("DateStamp") else None}
        alerts = http.get_json("https://services.swpc.noaa.gov/products/alerts.json", self.max_bytes, conditional=False)
        for a in (alerts or [])[:8]:
            msg = text_block(a.get("message"), 1500)
            first = next((ln for ln in msg.splitlines() if ln.upper().startswith(("ALERT", "WARNING", "WATCH", "SUMMARY"))), "")
            out["items"].append({"id": a.get("product_id", "") + str(a.get("issue_datetime")), "title": plain(first or a.get("product_id"), 160),
                                 "published": ts_iso(str(a.get("issue_datetime", "")).replace(" ", "T") + "Z"),
                                 "description": msg, "scope": "global", "official": True})
        return out


class GdacsEvents(Provider):
    id, name, source = "gdacs", "Global disaster alerts", "GDACS (UN / European Commission)"
    tier, category, official, interval_min, max_bytes = 5, "global", True, 120, 2_000_000
    license_note = "GDACS public alerts; summaries with links to the source"

    def collect(self, loc, http, prev):
        data = http.get_json("https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP", self.max_bytes)
        if data is None:
            return UNCHANGED
        kinds = {"EQ": "Earthquake", "TC": "Tropical cyclone", "FL": "Flood", "VO": "Volcano", "DR": "Drought", "WF": "Wildfire", "TS": "Tsunami"}
        rank = {"Red": 0, "Orange": 1, "Green": 2}
        items = []
        for f in data.get("features", [])[:400]:
            p = f.get("properties") or {}
            c = (f.get("geometry") or {}).get("coordinates") or [None, None]
            url = (p.get("url") or {}).get("report") if isinstance(p.get("url"), dict) else None
            items.append({"id": f"{p.get('eventtype')}{p.get('eventid')}-{p.get('episodeid')}",
                          "title": plain(p.get("name") or p.get("eventname") or kinds.get(p.get("eventtype"), "Event"), 160),
                          "kind": kinds.get(p.get("eventtype"), p.get("eventtype")), "level": p.get("alertlevel"),
                          "country": plain(p.get("country"), 120),
                          "severity_text": plain(((p.get("severitydata") or {}).get("severitytext")), 160),
                          "published": ts_iso(p.get("fromdate")), "ends": ts_iso(p.get("todate")),
                          "current": p.get("iscurrent") in (True, "true", "True"),
                          "lat": c[1] if len(c) > 1 else None, "lon": c[0] if c else None,
                          "url": safe_url(url), "scope": "global", "official": True})
        items.sort(key=lambda i: (rank.get(i["level"], 3), -(i["published"] or 0)))
        return {"items": items[:120]}


class RssFeed(Provider):
    category, official, tier, interval_min, max_bytes = "news", False, 5, 120, 1_200_000
    license_note = "Headlines, short summaries and links only; full articles are not redistributed"

    def __init__(self, pid, name, source, url, scope):
        self.id, self.name, self.source, self.url, self.scope = pid, name, source, url, scope

    def collect(self, loc, http, prev):
        raw = http.get(self.url, self.max_bytes, accept="application/rss+xml, application/atom+xml, application/xml, text/xml")
        if raw is None:
            return UNCHANGED
        items = parse_feed(raw, max_items=25, max_bytes=self.max_bytes * 6)
        for i in items:
            i["scope"] = self.scope
            i["official"] = False
        return {"items": items}

    def describe(self):
        return super().describe() | {"url": self.url, "scope": self.scope}


class BulkPlaceholder(Provider):
    """Tier 7 extension point: large offline assets (map packs, library
    updates). Never runs automatically; disabled unless the operator turns
    bulk updates on, and even then only via a manual sync request."""
    id, name, source = "bulk_assets", "Large offline assets (map/library packs)", "operator-configured"
    tier, category, bulk, interval_min, max_bytes = 7, "bulk", True, 10080, 0

    def available(self, loc):
        return "no bulk packs are configured yet"

    def collect(self, loc, http, prev):
        raise FetchError("no bulk packs configured")


DEFAULT_NEWS = [
    ("news_npr", "NPR top stories", "NPR", "https://feeds.npr.org/1001/rss.xml", "national"),
    ("news_bbc_world", "BBC World", "BBC News", "https://feeds.bbci.co.uk/news/world/rss.xml", "global"),
]


def registry(news=None):
    provs = [NwsAlertsLocal(), NwsAlertsState(), NwsForecast(), UsgsQuakes(), NifcFires(), NhcStorms(),
             SwpcSpaceWeather(), GdacsEvents()]
    for row in (news if news is not None else DEFAULT_NEWS):
        pid, name, source, url, scope = row
        if re.fullmatch(r"news_[a-z0-9_]{1,30}", pid) and url.startswith("https://"):
            provs.append(RssFeed(pid, name, source, url, scope))
    provs.append(BulkPlaceholder())
    return provs
