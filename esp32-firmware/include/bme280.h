// BME280 temperature / humidity / pressure driver (I2C 0x76: SDO to GND,
// CSB to 3.3V). Measures the air INSIDE the enclosure.
//
// - Verifies the chip id. A BMP280 (0x56-0x58) looks identical on many
//   modules but has no humidity sensor; it is reported as "wrong_chip",
//   never as a BME280 with invented humidity.
// - Forced mode, one ~20 ms measurement every 10 s (T x2, H x1, P x4, no
//   IIR filter): the chip sleeps in between, so self-heating is negligible.
// - ctrl_hum is rewritten for every measurement, so a sensor that silently
//   lost power cannot come back with humidity disabled unnoticed.
// - Skipped-measurement codes and values outside the sensor's operating
//   range are rejected ("invalid_data"), never published.
// - Pressure is the actual (station) pressure. No altitude and no
//   sea-level correction is ever derived here.
#pragma once

#include <Arduino.h>

#define PB_BME280_ADDRESS 0x76
#define PB_BME280_CHIP_ID 0x60

struct Bme280Reading {
    bool everFound;          // a genuine BME280 answered since boot
    bool ok;
    float tempC, humidityPct, pressureHpa;  // valid only if ok
    uint8_t chipId;          // last id read at 0x76, 0 = nothing ever answered
    unsigned long readAtMs;  // millis() of the last good measurement
    const char *err;  // "read_failed", "disconnected", "invalid_data", "wrong_chip"
};

void pb_bme280_init();   // one blocking (~30 ms) measurement at boot
void pb_bme280_tick(unsigned long nowMs);
const Bme280Reading &pb_bme280_reading();
