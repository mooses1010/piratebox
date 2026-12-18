#include "gnss.h"
#include "protocol.h"
#include <esp_timer.h>
#include <stdarg.h>

static NmeaParser parser;
static const uint32_t BAUDS[] = {115200, 9600, 38400, 57600, 230400, 460800};
static int baudIndex = 0;
static bool found = false;
static unsigned long startedAt = 0;
static uint32_t bytesTotal = 0;
static unsigned long lastByteAt = 0;

// --- Baud detection --------------------------------------------------------
static unsigned long windowAt = 0;
static uint32_t windowBytes = 0, windowSentences = 0;

static void checkBaud(unsigned long now) {
    if (now - windowAt < 4000) return;
    bool garbage = bytesTotal - windowBytes > 100 && parser.d.sentences == windowSentences;
    windowAt = now;
    windowBytes = bytesTotal;
    windowSentences = parser.d.sentences;
    if (garbage) {
        baudIndex = (baudIndex + 1) % (int)(sizeof(BAUDS) / sizeof(BAUDS[0]));
        Serial1.updateBaudRate(BAUDS[baudIndex]);
    }
}

// --- Configuration ---------------------------------------------------------
// Types in $PAIR062: 0 GGA, 1 GLL, 2 GSA, 3 GSV, 4 RMC, 5 VTG, 6 ZDA, 7 GRS,
// 8 GST, 9 GNS. $PAIR752,3: PPS only while there is a 2D/3D fix.
static const char *const CONFIG[] = {
    "PAIR062,0,1", "PAIR062,4,1", "PAIR062,2,1", "PAIR062,3,2", "PAIR062,8,1", "PAIR062,1,0",
    "PAIR062,5,0", "PAIR062,6,0", "PAIR062,7,0", "PAIR062,9,0", "PAIR752,3,100", "PAIR067",
};
static const int CONFIG_N = sizeof(CONFIG) / sizeof(CONFIG[0]);
static int cfgStep = -1, cfgTry = 0, cfgOk = 0, cfgRefused = 0, cfgSilent = 0, cfgBusy = 0;   // -1 = idle
static bool cfgDone = false;
static unsigned long cfgSentAt = 0, cfgStartedAt = 0;
static int cfgRun = 0;               // passes since the receiver appeared
static char cfgBad[8] = "";          // first failure of this pass: "752:3", "752:-" = no answer
static char search[16] = "";   // which systems it searches for, e.g. "11111"

static void sendCommand(const char *body) {
    uint8_t sum = 0;
    for (const char *p = body; *p; p++) sum ^= (uint8_t)*p;
    char line[48];
    snprintf(line, sizeof(line), "$%s*%02X\r\n", body, sum);
    Serial1.print(line);
}

static void startConfig(unsigned long now) {
    cfgStep = 0; cfgTry = cfgBusy = 0; cfgOk = cfgRefused = cfgSilent = 0;
    cfgDone = false;
    cfgBad[0] = 0;
    cfgStartedAt = now;
    cfgSentAt = 0;
}

static void noteBad(char why) {
    if (!cfgBad[0]) snprintf(cfgBad, sizeof(cfgBad), "%.3s:%c", CONFIG[cfgStep] + 4, why);
}

static void nextConfig() {
    cfgTry = cfgBusy = 0; cfgSentAt = 0;
    if (++cfgStep >= CONFIG_N) { cfgStep = -1; cfgDone = true; }
}

static void configTick(unsigned long now) {
    if (cfgStep < 0) {
        // A receiver that has only just started can be busy or miss commands:
        // try the whole list again, a limited number of times.
        if (cfgDone && (cfgRefused || cfgSilent) && cfgRun < 4 && now - cfgStartedAt > 30000UL) { cfgRun++; startConfig(now); }
        return;
    }
    if (cfgSentAt != 0 && now - cfgSentAt < 700) return;
    if (cfgTry >= 3) { noteBad('-'); cfgSilent++; nextConfig(); return; }
    sendCommand(CONFIG[cfgStep]);
    cfgTry++;
    cfgSentAt = now ? now : 1;
}

static void onPair(unsigned long now) {
    const char *p = parser.pair;
    if (!strncmp(p, "PAIR001,", 8) && cfgStep >= 0) {
        // $PAIR001,<command>,<result>: 0 done, 1 still processing, 5 busy (sent
        // again by configTick), else refused
        bool mine = strncmp(p + 8, CONFIG[cfgStep] + 4, 3) == 0 && p[11] == ',';
        if (mine && p[12] == '5') {
            if (cfgBusy < 10) { cfgBusy++; cfgTry = 0; }   // not a failed attempt
        } else if (mine && p[12] != '1') {
            if (p[12] == '0') cfgOk++; else { noteBad(p[12]); cfgRefused++; }
            nextConfig();
        }
    } else if (!strncmp(p, "PAIR067,", 8)) {
        int n = 0;
        for (const char *q = p + 8; *q && n < 5; q++)
            if (*q == '0' || *q == '1') search[n++] = *q;
        search[n] = 0;
    } else if (!strncmp(p, "PAIR010,", 8) && cfgStep < 0 && now - cfgStartedAt > 60000UL) {
        startConfig(now);      // sent at power-up: it may have forgotten everything
    }
}

static const char *configState() {
    if (cfgStep >= 0 || !cfgDone) return "pending";
    if (cfgOk == 0 && cfgRefused == 0) return "no_reply";   // hears nothing from us: check the white wire
    return cfgRefused || cfgSilent ? "partial" : "ok";
}

// --- PPS ---------------------------------------------------------------------
static volatile uint32_t ppsCount = 0;
static volatile int64_t ppsLastUs = 0, ppsPrevUs = 0;
static bool ppsAttached = false, ppsNoisy = false;
static unsigned long ppsCheckedAt = 0, ppsOffAt = 0;
static uint32_t ppsCheckedCount = 0;
static portMUX_TYPE ppsMux = portMUX_INITIALIZER_UNLOCKED;

static void IRAM_ATTR onPps() {
    int64_t t = esp_timer_get_time();
    portENTER_CRITICAL_ISR(&ppsMux);
    ppsPrevUs = ppsLastUs;
    ppsLastUs = t;
    ppsCount = ppsCount + 1;
    portEXIT_CRITICAL_ISR(&ppsMux);
}

static void ppsAttach() {
    attachInterrupt(digitalPinToInterrupt(PB_GNSS_PPS_PIN), onPps, RISING);
    ppsAttached = true;
}

// One pulse a second is expected. A loose wire picking up noise must not be
// able to load the CPU with interrupts: switch off, look again after 30 s.
static void ppsTick(unsigned long now) {
    if (!ppsAttached) {
        if (now - ppsOffAt >= 30000UL) { ppsCheckedAt = now; ppsCheckedCount = ppsCount; ppsAttach(); }
        return;
    }
    if (ppsCount - ppsCheckedCount > 50) {
        detachInterrupt(digitalPinToInterrupt(PB_GNSS_PPS_PIN));
        ppsAttached = false; ppsNoisy = true; ppsOffAt = now;
        return;
    }
    if (now - ppsCheckedAt >= 2000) {
        if (ppsCount - ppsCheckedCount <= 4) ppsNoisy = false;
        ppsCheckedAt = now; ppsCheckedCount = ppsCount;
    }
}

// --- Public ------------------------------------------------------------------
void pb_gnss_begin() {
    Serial1.setRxBufferSize(4096);
    Serial1.begin(BAUDS[baudIndex], SERIAL_8N1, PB_GNSS_RX_PIN, PB_GNSS_TX_PIN);
    pinMode(PB_GNSS_PPS_PIN, INPUT_PULLDOWN);   // quiet when nothing is connected
    ppsAttach();
    startedAt = windowAt = millis();
}

void pb_gnss_tick(unsigned long now) {
    for (int budget = 1024; budget > 0 && Serial1.available() > 0; budget--) {
        int c = Serial1.read();
        if (c < 0) break;
        bytesTotal++;
        lastByteAt = now;
        unsigned long before = parser.d.lastSentenceAt;
        int got = parser.feed((char)c, now);
        if (got == 0) continue;
        if (!found || now - before > PB_GNSS_SILENT_MS) {   // new, or back after an absence
            found = true;
            cfgRun = 1;
            startConfig(now);
        }
        if (got == 2) onPair(now);
    }
    checkBaud(now);
    configTick(now);
    ppsTick(now);
    parser.expireSats(now, 15000);
}

bool pb_gnss_ever_found() { return found; }

const char *pb_gnss_state(unsigned long now) {
    const GnssData &d = parser.d;
    bool talking = found && now - d.lastSentenceAt <= PB_GNSS_SILENT_MS;
    if (!talking) {
        bool bytes = bytesTotal > 0 && now - lastByteAt <= PB_GNSS_SILENT_MS;
        return bytes && now - startedAt > PB_GNSS_SILENT_MS ? "invalid" : "disconnected";
    }
    if (parser.fixNow(now)) return "fix";
    return d.everFix && now - d.fixAt <= PB_GNSS_STALE_MS ? "stale" : "acquiring";
}

static char out[2048];
static int outLen = 0;
static void put(const char *fmt, ...) {
    if (outLen >= (int)sizeof(out) - 1) return;
    va_list a;
    va_start(a, fmt);
    int n = vsnprintf(out + outLen, sizeof(out) - outLen, fmt, a);
    va_end(a);
    if (n > 0) outLen = min(outLen + n, (int)sizeof(out) - 1);
}
static void putNum(const char *key, float v, int dp) {
    if (isnan(v)) put(",\"%s\":null", key);
    else put(",\"%s\":%.*f", key, dp, (double)v);
}

const char *pb_build_gnss(unsigned long seq, unsigned long now) {
    const GnssData &d = parser.d;
    const char *state = pb_gnss_state(now);
    bool fix = !strcmp(state, "fix"), talking = fix || !strcmp(state, "stale") || !strcmp(state, "acquiring");
    outLen = 0;
    put("{\"v\":%d,\"t\":\"gnss\",\"seq\":%lu,\"state\":\"%s\",\"baud\":%lu,\"bytes\":%lu,\"ok\":%lu,\"bad_sum\":%lu,\"bad_fmt\":%lu,\"cfg\":\"%s\"",
        PIRATEBOX_PROTOCOL_VERSION, seq, state, (unsigned long)BAUDS[baudIndex], (unsigned long)bytesTotal,
        (unsigned long)d.sentences, (unsigned long)d.badChecksum, (unsigned long)d.malformed, configState());
    if (cfgBad[0]) put(",\"cfg_bad\":\"%s\"", cfgBad);
    if (search[0]) put(",\"search\":\"%s\"", search);
    if (talking) {
        // Counted over satellites in view, per system: [in view, tracked, used, mean C/N0, best C/N0]
        put(",\"sys\":{");
        bool first = true;
        for (int s = 1; s < GNSS_SYSTEMS; s++) {
            int view = 0, tracked = 0, used = 0, sum = 0, best = 0;
            for (int i = 0; i < d.satCount; i++) {
                if (d.sats[i].sys != s) continue;
                view++;
                used += d.sats[i].used && now - d.gsaAt <= GNSS_EPOCH_MS ? 1 : 0;
                if (d.sats[i].cn0) { tracked++; sum += d.sats[i].cn0; best = max(best, (int)d.sats[i].cn0); }
            }
            if (!view) continue;
            put("%s\"%d\":[%d,%d,%d,%d,%d]", first ? "" : ",", s, view, tracked, used, tracked ? (sum + tracked / 2) / tracked : 0, best);
            first = false;
        }
        put("}");
        if (d.utc[0] && now - d.utcAt <= GNSS_EPOCH_MS) put(",\"utc\":\"%s\",\"utc_age_ms\":%lu,\"utc_ok\":%s", d.utc, now - d.utcAt, d.everFix ? "true" : "false");
        put(",\"used\":%d", now - d.ggaAt <= GNSS_EPOCH_MS ? d.satsUsed : 0);
    }
    if (fix) {
        put(",\"fix\":{\"q\":%d,\"dim\":%d,\"lat\":%.6f,\"lon\":%.6f", d.quality, d.fixMode >= 2 && now - d.gsaAt <= GNSS_EPOCH_MS ? d.fixMode : 2, d.lat, d.lon);
        putNum("alt_m", d.altM, 1);
        putNum("kn", d.speedKn, 2);
        putNum("cog", d.courseDeg, 1);
        putNum("pdop", d.pdop, 2);
        putNum("hdop", d.hdop, 2);
        putNum("vdop", d.vdop, 2);
        bool gst = d.gstAt && now - d.gstAt <= GNSS_EPOCH_MS;
        putNum("err_h", gst ? d.errH : NAN, 1);
        putNum("err_v", gst ? d.errV : NAN, 1);
        put(",\"age_ms\":%lu}", now - d.fixAt);
    } else if (d.everFix) {
        put(",\"lost_s\":%lu", (now - d.fixAt) / 1000UL);
    }
    portENTER_CRITICAL(&ppsMux);
    uint32_t n = ppsCount;
    int64_t last = ppsLastUs, prev = ppsPrevUs;
    portEXIT_CRITICAL(&ppsMux);
    put(",\"pps\":{\"n\":%lu", (unsigned long)n);
    if (n) put(",\"age_ms\":%lu", (unsigned long)((esp_timer_get_time() - last) / 1000));
    if (n > 1) put(",\"int_us\":%lu", (unsigned long)min(last - prev, (int64_t)4000000000LL));
    if (ppsNoisy) put(",\"noisy\":true");
    put("}}");
    return out;
}

const char *pb_build_gnss_sky(unsigned long now) {
    const GnssData &d = parser.d;
    bool usedFresh = now - d.gsaAt <= GNSS_EPOCH_MS;
    outLen = 0;
    put("{\"v\":%d,\"t\":\"gnss_sky\",\"sats\":[", PIRATEBOX_PROTOCOL_VERSION);
    for (int i = 0; i < d.satCount; i++) {
        const GnssSat &s = d.sats[i];
        put("%s[%d,%d,%d,%d,%d,%d]", i ? "," : "", s.sys, s.id, s.elev, s.azim, s.cn0, s.used && usedFresh ? 1 : 0);
    }
    put("]}");
    return out;
}
