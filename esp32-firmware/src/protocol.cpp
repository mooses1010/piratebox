#include "protocol.h"
#include "i2c_bus.h"
#include <math.h>

static float round2(float v) {
    return roundf(v * 100.0f) / 100.0f;
}

String pb_build_hello(const String &mac, const String &resetReason, unsigned long uptimeMs,
                       bool bh1750EverFound, bool bme280EverFound, bool ds18b20EverFound,
                       bool gnssEverFound) {
    StaticJsonDocument<PIRATEBOX_JSON_DOC_SIZE> doc;
    doc["v"] = PIRATEBOX_PROTOCOL_VERSION;
    doc["t"] = "hello";
    doc["fw"] = PIRATEBOX_FW_VERSION;
    doc["board"] = PIRATEBOX_BOARD_ID;
    doc["mac"] = mac;
    doc["reset_reason"] = resetReason;
    doc["uptime_ms"] = uptimeMs;
    JsonArray caps = doc.createNestedArray("caps");
    // Only sensors that have really answered since boot belong here.
    // temp_internal is on-die (no wiring), so it's always listed.
    caps.add(CAP_TEMP_INTERNAL);
    if (bh1750EverFound) {
        caps.add(CAP_BH1750);
    }
    if (bme280EverFound) {
        caps.add(CAP_BME280);
    }
    if (ds18b20EverFound) {
        caps.add(CAP_DS18B20);
    }
    if (gnssEverFound) {
        caps.add(CAP_GNSS);
    }
    // BH1750 0x23/0x5C and BME280 0x76/0x77: the second of each pair means
    // the address strap is wired differently from what this build expects.
    JsonArray i2c = doc.createNestedArray("i2c");
    static const uint8_t known[] = {0x23, 0x5C, 0x76, 0x77};
    for (uint8_t address : known) {
        if (pb_i2c_present(address)) {
            char hex[5];
            snprintf(hex, sizeof(hex), "0x%02x", address);
            i2c.add(hex);
        }
    }

    String out;
    serializeJson(doc, out);
    return out;
}

String pb_build_heartbeat(unsigned long seq, unsigned long uptimeMs) {
    StaticJsonDocument<192> doc;
    doc["v"] = PIRATEBOX_PROTOCOL_VERSION;
    doc["t"] = "hb";
    doc["seq"] = seq;
    doc["uptime_ms"] = uptimeMs;
    String out;
    serializeJson(doc, out);
    return out;
}

String pb_build_sensors(unsigned long seq, float internalTempC, bool tempOk,
                         const Bh1750Reading &bh1750, const Bme280Reading &bme280, unsigned long nowMs,
                         bool ds18b20EverFound, bool ds18b20BusOk,
                         int ds18b20ProbeCount, const Ds18b20Probe *ds18b20Probes) {
    StaticJsonDocument<PIRATEBOX_JSON_DOC_SIZE> doc;
    doc["v"] = PIRATEBOX_PROTOCOL_VERSION;
    doc["t"] = "sensors";
    doc["seq"] = seq;
    JsonObject readings = doc.createNestedObject("readings");
    JsonObject temp = readings.createNestedObject(CAP_TEMP_INTERNAL);
    temp["ok"] = tempOk;
    if (tempOk) {
        temp["value"] = internalTempC;
        temp["unit"] = "C";
    } else {
        temp["err"] = "read_failed";
    }
    // Only reported once the sensor has answered since boot - a never-
    // wired board must never appear to have a failing sensor.
    if (bh1750.everFound) {
        JsonObject o = readings.createNestedObject(CAP_BH1750);
        o["ok"] = bh1750.ok;
        if (bh1750.ok) {
            o["value"] = bh1750.lux;
            o["unit"] = "lux";
        } else {
            o["err"] = bh1750.err;
        }
    }
    // Units are in the field names: this block carries three quantities.
    // A wrong chip is also reported (it did answer), so a BMP280 sold as a
    // BME280 is diagnosable from the Pi; it never becomes a capability.
    if (bme280.everFound || (bme280.chipId != 0 && bme280.chipId != PB_BME280_CHIP_ID)) {
        JsonObject o = readings.createNestedObject(CAP_BME280);
        o["ok"] = bme280.ok;
        if (bme280.ok) {
            o["temp_c"] = round2(bme280.tempC);
            o["humidity_pct"] = round2(bme280.humidityPct);
            o["pressure_hpa"] = round2(bme280.pressureHpa);
            o["age_s"] = (nowMs - bme280.readAtMs) / 1000UL;
        } else {
            o["err"] = bme280.err;
        }
        char hex[5];
        snprintf(hex, sizeof(hex), "0x%02x", bme280.chipId);
        o["chip_id"] = hex;
    }
    // Only reported at all once the bus has EVER found a probe - see
    // CAP_DS18B20's own comment. Unlike temp_internal/bh1750, "0
    // probes currently found" is a real, valid state represented
    // inside this block (an empty "probes" object), not by omitting
    // the block entirely - that omission is reserved for "this
    // firmware build's bus has never found anything, ever."
    if (ds18b20EverFound) {
        JsonObject ds18b20 = readings.createNestedObject(CAP_DS18B20);
        ds18b20["bus_ok"] = ds18b20BusOk;
        JsonObject probesObj = ds18b20.createNestedObject("probes");
        for (int i = 0; i < ds18b20ProbeCount; i++) {
            const Ds18b20Probe &p = ds18b20Probes[i];
            JsonObject probe = probesObj.createNestedObject(p.romHex);
            probe["ok"] = p.ok;
            if (p.ok) {
                probe["value"] = p.value;
                probe["unit"] = "C";
            } else {
                probe["err"] = p.err;
            }
        }
    }
    String out;
    serializeJson(doc, out);
    return out;
}

String pb_build_pong(const String &nonce) {
    StaticJsonDocument<192> doc;
    doc["v"] = PIRATEBOX_PROTOCOL_VERSION;
    doc["t"] = "pong";
    doc["nonce"] = nonce;
    String out;
    serializeJson(doc, out);
    return out;
}

String pb_build_err(const String &reason) {
    StaticJsonDocument<192> doc;
    doc["v"] = PIRATEBOX_PROTOCOL_VERSION;
    doc["t"] = "err";
    doc["reason"] = reason;
    String out;
    serializeJson(doc, out);
    return out;
}

PbParsedCommand pb_parse_command(const String &line) {
    PbParsedCommand result;

    if (line.length() == 0 || line.length() > PIRATEBOX_MAX_LINE_LEN) {
        result.parseError = true;
        return result;
    }

    StaticJsonDocument<PIRATEBOX_JSON_DOC_SIZE> doc;
    DeserializationError err = deserializeJson(doc, line);
    if (err) {
        result.parseError = true;
        return result;
    }

    // Malformed-but-valid-JSON shapes (missing "t", wrong type, etc.)
    // degrade to Unknown rather than a second error class - the caller
    // replies with the same "err" either way. No structural difference
    // to the Pi between "not JSON" and "JSON but not a real command".
    const char *t = doc["t"];
    if (t == nullptr) {
        result.type = PbCommand::Unknown;
        return result;
    }

    if (strcmp(t, "ping") == 0) {
        result.type = PbCommand::Ping;
        const char *nonce = doc["nonce"];
        if (nonce != nullptr) {
            result.nonce = String(nonce);
        }
        return result;
    }
    if (strcmp(t, "get_info") == 0) {
        result.type = PbCommand::GetInfo;
        return result;
    }

    // Any other "t" (including a genuinely future/unknown one from a
    // newer Pi) is Unknown, not an error - see the header's
    // extensibility contract.
    result.type = PbCommand::Unknown;
    return result;
}
