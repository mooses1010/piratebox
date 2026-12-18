#include "bh1750.h"
#include "i2c_bus.h"
#include <Wire.h>

static const uint8_t POWER_ON = 0x01;
static const uint8_t ONE_TIME_HIGH_RES_MODE = 0x20;
static const unsigned long MEASURE_MS = 200;   // datasheet: up to ~180 ms
static const unsigned long SAMPLE_INTERVAL_MS = 5000;

static Bh1750Reading reading = {false, false, 0.0f, "read_failed"};
static bool measuring = false;
static unsigned long startedAt = 0;
static int failures = 0;

static bool sendCommand(uint8_t command) {
    Wire.beginTransmission(PB_BH1750_ADDRESS);
    Wire.write(command);
    return Wire.endTransmission() == 0;
}

static bool start() {
    return sendCommand(POWER_ON) && sendCommand(ONE_TIME_HIGH_RES_MODE);
}

static bool missing() {
    return failures >= PB_SENSOR_FAILS_TO_MISSING;
}

static void fail() {
    if (!missing()) failures++;
    reading.ok = false;
    reading.err = missing() ? "disconnected" : "read_failed";
}

static void finish() {
    if (Wire.requestFrom((int)PB_BH1750_ADDRESS, 2) != 2) {
        fail();
        return;
    }
    uint8_t hi = Wire.read();
    uint8_t lo = Wire.read();
    reading.lux = (((uint16_t)hi << 8) | lo) / 1.2f;  // datasheet formula
    reading.ok = true;
    reading.everFound = true;
    failures = 0;
}

void pb_bh1750_init() {
    startedAt = millis();
    if (start()) {
        delay(MEASURE_MS);
        finish();
    } else {
        failures = PB_SENSOR_FAILS_TO_MISSING;  // nothing there: slow probing
        fail();
    }
}

void pb_bh1750_tick(unsigned long nowMs) {
    if (measuring) {
        if (nowMs - startedAt >= MEASURE_MS) {
            measuring = false;
            finish();
        }
        return;
    }
    if (nowMs - startedAt < (missing() ? PB_SENSOR_REDISCOVER_MS : SAMPLE_INTERVAL_MS)) {
        return;
    }
    if (missing()) pb_i2c_recover_if_stuck();
    startedAt = nowMs;
    if (start()) {
        measuring = true;
    } else {
        fail();
    }
}

const Bh1750Reading &pb_bh1750_reading() {
    return reading;
}
