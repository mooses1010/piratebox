// BH1750 ambient light sensor driver (I2C 0x23, ADDR floating).
//
// Same opcodes and raw-to-lux formula as the original Pi-side module
// (piratebox_bh1750.py), so values stay comparable across the migration.
//
// NON-BLOCKING (0.3.0): the ~180 ms conversion is timed with millis()
// instead of delay(), so it can't starve a future UART (GNSS) receiver.
// RECOVERY (0.3.0): a sensor missing at boot, or unplugged later, is
// looked for again every PB_SENSOR_REDISCOVER_MS.
#pragma once

#include <Arduino.h>

#define PB_BH1750_ADDRESS 0x23

struct Bh1750Reading {
    bool everFound;   // answered at least once since boot -> capability exists
    bool ok;
    float lux;        // valid only if ok
    const char *err;  // valid only if !ok: "read_failed" or "disconnected"
};

// One blocking measurement at boot, so the first hello/sensors are complete.
void pb_bh1750_init();
void pb_bh1750_tick(unsigned long nowMs);
const Bh1750Reading &pb_bh1750_reading();
