#include "bme280.h"
#include "bme280_math.h"
#include "i2c_bus.h"
#include <Wire.h>

static const uint8_t REG_CALIB_TP = 0x88, REG_CHIP_ID = 0xD0, REG_RESET = 0xE0, REG_CALIB_H = 0xE1;
static const uint8_t REG_CTRL_HUM = 0xF2, REG_STATUS = 0xF3, REG_CTRL_MEAS = 0xF4, REG_CONFIG = 0xF5, REG_DATA = 0xF7;

static const uint8_t HUM_X1 = 0x01;
static const uint8_t FORCED_T2_P4 = (0x02 << 5) | (0x03 << 2) | 0x01;
static const unsigned long MEASURE_MS = 25;  // datasheet maximum for these settings: 18.5 ms
static const unsigned long SAMPLE_INTERVAL_MS = 10000;

static Bme280Reading reading = {false, false, 0, 0, 0, 0, 0, "disconnected"};
static Bme280Calib calib;
static bool configured = false;  // id and calibration verified since last loss
static bool measuring = false;
static unsigned long startedAt = 0;
static int failures = 0;

static bool writeReg(uint8_t reg, uint8_t value) {
    Wire.beginTransmission(PB_BME280_ADDRESS);
    Wire.write(reg);
    Wire.write(value);
    return Wire.endTransmission() == 0;
}

static bool readRegs(uint8_t reg, uint8_t *out, uint8_t count) {
    Wire.beginTransmission(PB_BME280_ADDRESS);
    Wire.write(reg);
    if (Wire.endTransmission() != 0) return false;
    if (Wire.requestFrom((int)PB_BME280_ADDRESS, (int)count) != count) return false;
    for (uint8_t i = 0; i < count; i++) out[i] = Wire.read();
    return true;
}

static bool missing() {
    return failures >= PB_SENSOR_FAILS_TO_MISSING;
}

static void fail(const char *err) {
    if (!missing()) failures++;
    reading.ok = false;
    if (missing()) {
        configured = false;  // whatever comes back is identified from scratch
        if (strcmp(err, "read_failed") == 0) err = "disconnected";
    }
    reading.err = err;
}

// Identify the chip and load its calibration. Runs at boot and whenever a
// lost sensor is looked for again.
static bool configure() {
    uint8_t id = 0;
    if (!readRegs(REG_CHIP_ID, &id, 1)) {
        fail("read_failed");
        return false;
    }
    reading.chipId = id;
    if (id != PB_BME280_CHIP_ID) {
        failures = PB_SENSOR_FAILS_TO_MISSING;  // will not change by retrying fast
        fail("wrong_chip");
        return false;
    }
    uint8_t status = 1, tp[26], h[7];
    if (!writeReg(REG_RESET, 0xB6)) {
        fail("read_failed");
        return false;
    }
    delay(5);  // datasheet start-up time: 2 ms
    if (!readRegs(REG_STATUS, &status, 1) || (status & 0x01) ||
        !readRegs(REG_CALIB_TP, tp, sizeof(tp)) || !readRegs(REG_CALIB_H, h, sizeof(h)) ||
        !writeReg(REG_CONFIG, 0x00)) {
        fail("read_failed");
        return false;
    }
    bme280_parse_calib(tp, h, calib);
    if (!bme280_calib_plausible(calib)) {
        fail("invalid_data");
        return false;
    }
    configured = true;
    return true;
}

static bool start() {
    // ctrl_hum only takes effect on the following ctrl_meas write.
    if (writeReg(REG_CTRL_HUM, HUM_X1) && writeReg(REG_CTRL_MEAS, FORCED_T2_P4)) return true;
    fail("read_failed");
    return false;
}

static void finish(unsigned long nowMs) {
    uint8_t status = 0, d[8];
    if (!readRegs(REG_STATUS, &status, 1) || (status & 0x08) || !readRegs(REG_DATA, d, sizeof(d))) {
        fail("read_failed");
        return;
    }
    int32_t adcP = ((int32_t)d[0] << 12) | ((int32_t)d[1] << 4) | (d[2] >> 4);
    int32_t adcT = ((int32_t)d[3] << 12) | ((int32_t)d[4] << 4) | (d[5] >> 4);
    int32_t adcH = ((int32_t)d[6] << 8) | d[7];
    // Reset values = "this channel was not measured"; all-ones = floating bus.
    if (adcP == 0x80000 || adcT == 0x80000 || adcH == 0x8000 ||
        adcP == 0xFFFFF || adcT == 0xFFFFF || adcH == 0xFFFF) {
        fail("invalid_data");
        return;
    }
    int32_t tFine = 0;
    float t = bme280_temp_centi(adcT, calib, tFine) / 100.0f;
    float p = bme280_press_q8(adcP, tFine, calib) / 25600.0f;
    float h = bme280_hum_q10(adcH, tFine, calib) / 1024.0f;
    if (t < -40.0f || t > 85.0f || p < 300.0f || p > 1100.0f) {
        fail("invalid_data");
        return;
    }
    reading.tempC = t;
    reading.pressureHpa = p;
    reading.humidityPct = h;
    reading.readAtMs = nowMs;
    reading.ok = true;
    reading.everFound = true;
    failures = 0;
}

void pb_bme280_init() {
    startedAt = millis();
    if (!configure()) {
        // Absent at boot: say so and probe slowly from the start.
        while (!missing()) fail(reading.err);
        return;
    }
    if (start()) {
        delay(MEASURE_MS);
        finish(millis());
    }
}

void pb_bme280_tick(unsigned long nowMs) {
    if (measuring) {
        if (nowMs - startedAt >= MEASURE_MS) {
            measuring = false;
            finish(nowMs);
        }
        return;
    }
    if (nowMs - startedAt < (missing() ? PB_SENSOR_REDISCOVER_MS : SAMPLE_INTERVAL_MS)) {
        return;
    }
    if (missing()) pb_i2c_recover_if_stuck();
    startedAt = nowMs;
    if (!configured && !configure()) return;
    measuring = start();
}

const Bme280Reading &pb_bme280_reading() {
    return reading;
}
