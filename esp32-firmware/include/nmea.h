// NMEA 0183 V4.10 parser for the GNSS receiver - pure C++, no Arduino
// dependency, so tools/test_gnss.py compiles and checks it on the Pi.
// Sentence formats: REYAX "RYS352x PAIR Command Guide" §2.
//
// Nothing is taken from a sentence unless its checksum matches AND every
// field used is well-formed and in range. A rejected sentence changes no
// data, only a counter. Fixed buffers, no allocation.
#pragma once

#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define NMEA_MAX_LEN 160     // NMEA says 82; this module's long decimals exceed it
#define NMEA_MAX_FIELDS 26
#define GNSS_MAX_SATS 64
#define GNSS_EPOCH_MS 3000UL // a fix must be confirmed at least this often

// Order is also the `sys` number on the wire (NMEA system id, 1-based).
enum GnssSystem : uint8_t { GNSS_GPS = 1, GNSS_GLONASS, GNSS_GALILEO, GNSS_BEIDOU, GNSS_QZSS, GNSS_SBAS, GNSS_SYSTEMS };

struct GnssSat {
    uint8_t sys, id;
    int8_t elev;      // degrees, -1 = unknown
    int16_t azim;     // degrees from true north, -1 = unknown
    uint8_t cn0;      // dB-Hz, 0 = in view but not tracked
    bool used;
    unsigned long at;
};

struct GnssData {
    // Receiver traffic
    uint32_t sentences = 0, badChecksum = 0, malformed = 0;
    unsigned long lastSentenceAt = 0;
    // Position, only ever from a GGA with a real fix
    bool ggaFix = false, rmcFix = false;
    uint8_t quality = 0, satsUsed = 0, fixMode = 1;   // fixMode: 1 none, 2 = 2D, 3 = 3D
    double lat = 0, lon = 0;
    float altM = NAN, speedKn = NAN, courseDeg = NAN;
    float pdop = NAN, hdop = NAN, vdop = NAN;
    float errH = NAN, errV = NAN;                     // GST 1-sigma, metres
    unsigned long ggaAt = 0, rmcAt = 0, gsaAt = 0, gstAt = 0, fixAt = 0;
    bool everFix = false;
    // UTC as reported, "YYYY-MM-DDThh:mm:ssZ"; empty until plausible
    char utc[21] = "";
    unsigned long utcAt = 0;
    GnssSat sats[GNSS_MAX_SATS];
    int satCount = 0;
};

class NmeaParser {
  public:
    GnssData d;
    // Last proprietary $PAIR... sentence, without '$' and checksum.
    char pair[NMEA_MAX_LEN] = "";

    // Feeds one byte. Returns 1 after a valid NMEA sentence, 2 after a valid
    // $PAIR sentence, 0 otherwise.
    int feed(char c, unsigned long now) {
        if (c == '$') { len_ = 0; in_ = true; return 0; }
        if (!in_) return 0;
        if (c == '\r' || c == '\n') {
            in_ = false;
            buf_[len_] = 0;
            return finish(now);
        }
        if (len_ >= NMEA_MAX_LEN - 1 || c < 0x20 || c > 0x7e) {   // runaway or line noise
            in_ = false;
            d.malformed++;
            return 0;
        }
        buf_[len_++] = c;
        return 0;
    }

    void expireSats(unsigned long now, unsigned long maxAgeMs) {
        int n = 0;
        for (int i = 0; i < d.satCount; i++)
            if (now - d.sats[i].at <= maxAgeMs) d.sats[n++] = d.sats[i];
        d.satCount = n;
    }

    // A confirmed fix: both sentences agree, recently, and the solution is real.
    bool fixNow(unsigned long now) const {
        return d.ggaFix && d.rmcFix && now - d.ggaAt <= GNSS_EPOCH_MS && now - d.rmcAt <= GNSS_EPOCH_MS;
    }

  private:
    char buf_[NMEA_MAX_LEN];
    int len_ = 0;
    bool in_ = false;
    char *f_[NMEA_MAX_FIELDS];
    int n_ = 0;

    static int hex(char c) {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        return -1;
    }
    // Strict number: optional '-', digits, at most one '.'. strtod() alone
    // would also take "1e9", "nan" and trailing rubbish.
    static bool num(const char *s, double lo, double hi, double &out) {
        const char *p = s;
        if (*p == '-') p++;
        int digits = 0, dots = 0;
        for (; *p; p++) {
            if (*p == '.') { if (++dots > 1) return false; }
            else if (*p >= '0' && *p <= '9') digits++;
            else return false;
        }
        if (!digits) return false;
        out = strtod(s, nullptr);
        return out >= lo && out <= hi;
    }
    // Empty = "not available" (allowed, NAN). False only for rubbish.
    static bool opt(const char *s, double lo, double hi, float &out) {
        out = NAN;
        if (!*s) return true;
        double v;
        if (!num(s, lo, hi, v)) return false;
        out = (float)v;
        return true;
    }
    static bool coord(const char *s, const char *hemi, bool isLat, double &out) {
        double v;
        if (!num(s, 0, isLat ? 9000 : 18000, v) || strlen(hemi) != 1) return false;
        double deg = floor(v / 100), min = v - deg * 100;
        if (min >= 60) return false;
        out = deg + min / 60;
        if (hemi[0] == (isLat ? 'S' : 'W')) out = -out;
        else if (hemi[0] != (isLat ? 'N' : 'E')) return false;
        return fabs(out) <= (isLat ? 90 : 180);
    }
    const char *field(int i) const { return i < n_ ? f_[i] : ""; }

    int finish(unsigned long now) {
        if (len_ < 6) { d.malformed++; return 0; }
        if (buf_[len_ - 3] != '*') { d.malformed++; return 0; }
        int hi = hex(buf_[len_ - 2]), lo = hex(buf_[len_ - 1]);
        uint8_t sum = 0;
        for (int i = 0; i < len_ - 3; i++) sum ^= (uint8_t)buf_[i];
        if (hi < 0 || lo < 0 || sum != hi * 16 + lo) { d.badChecksum++; return 0; }
        buf_[len_ - 3] = 0;
        if (!strncmp(buf_, "PAIR", 4)) {
            strcpy(pair, buf_);
            d.lastSentenceAt = now;
            d.sentences++;
            return 2;
        }
        n_ = 0;
        f_[n_++] = buf_;
        for (char *p = buf_; *p && n_ < NMEA_MAX_FIELDS; p++)
            if (*p == ',') { *p = 0; f_[n_++] = p + 1; }
        if (strlen(f_[0]) != 5 || f_[0][0] != 'G') return note(now);   // other talkers: alive, unused
        const char *type = f_[0] + 2;
        bool good = true;
        if (!strcmp(type, "GGA")) good = gga(now);
        else if (!strcmp(type, "RMC")) good = rmc(now);
        else if (!strcmp(type, "GSA")) good = gsa(now);
        else if (!strcmp(type, "GSV")) good = gsv(now);
        else if (!strcmp(type, "GST")) good = gst(now);
        if (!good) { d.malformed++; return 0; }
        return note(now);
    }
    int note(unsigned long now) { d.lastSentenceAt = now; d.sentences++; return 1; }

    void confirm(unsigned long now) {
        if (fixNow(now)) { d.fixAt = now; d.everFix = true; }
    }

    bool gga(unsigned long now) {
        if (n_ < 12) return false;
        double q, used, lat, lon;
        float hdop, alt;
        if (!num(field(6), 0, 8, q)) return false;
        if (!*field(7)) used = 0;
        else if (!num(field(7), 0, 99, used)) return false;
        if (!opt(field(8), 0, 100, hdop) || !opt(field(9), -1000, 100000, alt)) return false;
        // 6 = dead reckoning, 7 = manual, 8 = simulator: none is a measured position.
        bool fix = q >= 1 && q <= 5;
        if (fix && (!coord(field(2), field(3), true, lat) || !coord(field(4), field(5), false, lon))) return false;
        if (fix && lat == 0 && lon == 0) return false;
        d.quality = (uint8_t)q; d.satsUsed = (uint8_t)used; d.hdop = hdop;
        d.ggaFix = fix; d.ggaAt = now;
        if (fix) { d.lat = lat; d.lon = lon; d.altM = alt; }
        confirm(now);
        return true;
    }

    bool rmc(unsigned long now) {
        if (n_ < 10) return false;
        const char *st = field(2), *t = field(1), *dt = field(9), *mode = field(12);
        if (strlen(st) != 1 || (st[0] != 'A' && st[0] != 'V')) return false;
        float kn, cog;
        if (!opt(field(7), 0, 2000, kn) || !opt(field(8), 0, 360, cog)) return false;
        double tv, dv;
        if (*t && *dt) {
            if (!num(t, 0, 235961, tv) || !num(dt, 0, 311299, dv) || strlen(dt) != 6 || strlen(t) < 6) return false;
            int h = two(t), mi = two(t + 2), s = two(t + 4), day = two(dt), mo = two(dt + 2), y = two(dt + 4);
            static const uint8_t dim[] = {31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
            if (h > 23 || mi > 59 || s > 60 || mo < 1 || mo > 12 || day < 1 || day > dim[mo - 1]) return false;
            // Before its first fix a cold receiver counts from its own epoch
            // (1980); that is not a time. This firmware dates from 2026.
            if (y >= 26 && y < 80) {
                char *u = d.utc;
                *u++ = '2'; *u++ = '0'; put2(u, y); *u++ = '-'; put2(u, mo); *u++ = '-'; put2(u, day); *u++ = 'T';
                put2(u, h); *u++ = ':'; put2(u, mi); *u++ = ':'; put2(u, s); *u++ = 'Z'; *u = 0;
                d.utcAt = now;
            }
        }
        // Mode A/D/F/R/P are measured solutions; E, M, N and S are not.
        bool fix = st[0] == 'A' && (!*mode || strchr("ADFRP", mode[0]) != nullptr);
        d.rmcFix = fix; d.rmcAt = now;
        d.speedKn = fix ? kn : NAN;
        d.courseDeg = fix ? cog : NAN;
        confirm(now);
        return true;
    }
    static int two(const char *s) { return (s[0] - '0') * 10 + (s[1] - '0'); }
    static void put2(char *&u, int v) { *u++ = (char)('0' + v / 10); *u++ = (char)('0' + v % 10); }

    bool gsa(unsigned long now) {
        if (n_ < 18) return false;
        double mode, v;
        float p, h, vd;
        if (!num(field(2), 1, 3, mode) || !opt(field(15), 0, 100, p) || !opt(field(16), 0, 100, h) || !opt(field(17), 0, 100, vd)) return false;
        int sys = 0;
        if (*field(18)) { if (!num(field(18), 1, 15, v)) return false; sys = (int)v; }
        uint8_t ids[12]; int n = 0;
        for (int i = 3; i <= 14; i++) {
            if (!*field(i)) continue;
            if (!num(field(i), 1, 255, v)) return false;
            ids[n++] = (uint8_t)v;
        }
        // One epoch carries several GSA sentences (one per system, two if more
        // than 12 are used); used-flags are cleared when a new burst begins.
        if (now - d.gsaAt > 500 || d.gsaAt == 0)
            for (int i = 0; i < d.satCount; i++) d.sats[i].used = false;
        d.gsaAt = now;
        d.fixMode = (uint8_t)mode; d.pdop = p; d.vdop = vd;
        for (int k = 0; k < n; k++)
            for (int i = 0; i < d.satCount; i++)
                if (d.sats[i].id == ids[k] && family(d.sats[i].sys) == family(sys ? sys : systemOf('N', ids[k]))) d.sats[i].used = true;
        return true;
    }
    // QZSS and SBAS are reported under GPS's talker and system id.
    static int family(int sys) { return sys == GNSS_QZSS || sys == GNSS_SBAS ? GNSS_GPS : sys; }
    static uint8_t systemOf(char talker, int id) {
        switch (talker) {
            case 'L': return GNSS_GLONASS;
            case 'A': return GNSS_GALILEO;
            case 'B': return GNSS_BEIDOU;
            case 'Q': return GNSS_QZSS;
            default:
                if (id >= 65 && id <= 96) return GNSS_GLONASS;
                if (id >= 193 && id <= 202) return GNSS_QZSS;
                if (id >= 33 && id <= 64) return GNSS_SBAS;
                return GNSS_GPS;
        }
    }

    bool gsv(unsigned long now) {
        if (n_ < 4) return false;
        char talker = f_[0][1];
        double v;
        if (!num(field(1), 1, 9, v) || !num(field(2), 1, 9, v) || !num(field(3), 0, 99, v)) return false;
        GnssSat in[4]; int n = 0;
        for (int i = 4; i + 3 < n_ && n < 4; i += 4) {
            if (!*field(i)) continue;
            double id, el = -1, az = -1, cn = 0;
            if (!num(field(i), 1, 255, id)) return false;
            if (*field(i + 1) && !num(field(i + 1), -90, 90, el)) return false;
            if (*field(i + 2) && !num(field(i + 2), 0, 360, az)) return false;
            if (*field(i + 3) && !num(field(i + 3), 0, 99, cn)) return false;
            in[n].sys = systemOf(talker, (int)id); in[n].id = (uint8_t)id;
            in[n].elev = (int8_t)(el < 0 ? -1 : el); in[n].azim = (int16_t)(az >= 360 ? 0 : az); in[n].cn0 = (uint8_t)cn;
            n++;
        }
        for (int k = 0; k < n; k++) {
            GnssSat *s = nullptr;
            for (int i = 0; i < d.satCount && !s; i++)
                if (d.sats[i].sys == in[k].sys && d.sats[i].id == in[k].id) s = &d.sats[i];
            if (!s) {
                if (d.satCount >= GNSS_MAX_SATS) continue;
                s = &d.sats[d.satCount++];
                *s = in[k];
                s->used = false;
            } else {
                // The same satellite on a second signal within one burst: keep the stronger.
                bool same = now - s->at < 500;
                uint8_t cn = same && s->cn0 > in[k].cn0 ? s->cn0 : in[k].cn0;
                bool used = s->used;
                *s = in[k];
                s->cn0 = cn; s->used = used;
            }
            s->at = now;
        }
        return true;
    }

    bool gst(unsigned long now) {
        if (n_ < 9) return false;
        float la, lo, al;
        if (!opt(field(6), 0, 1e7, la) || !opt(field(7), 0, 1e7, lo) || !opt(field(8), 0, 1e7, al)) return false;
        d.errH = isnan(la) || isnan(lo) ? NAN : sqrtf(la * la + lo * lo);
        d.errV = al;
        d.gstAt = now;
        return true;
    }
};
