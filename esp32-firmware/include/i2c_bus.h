// The shared sensor I2C bus (SDA GPIO8 / SCL GPIO9, 100 kHz).
#pragma once

#include <Arduino.h>

// GPIO8/9 are this board definition's default I2C pins and not strapping
// pins (those are GPIO0/3/45/46).
#define PB_I2C_SDA_PIN 8
#define PB_I2C_SCL_PIN 9

// How a driver behaves once its sensor stops answering: after this many
// consecutive failures it is treated as disconnected and only probed at
// the slow interval, so an unplugged sensor costs one short transaction
// every 30 s.
#define PB_SENSOR_FAILS_TO_MISSING 3
#define PB_SENSOR_REDISCOVER_MS 30000UL

void pb_i2c_begin();

// True if a device acknowledges this address.
bool pb_i2c_present(uint8_t address);

// Frees a bus held low by a sensor interrupted mid-byte (9 clocks + STOP).
// Does nothing unless SDA really is stuck. Call before a rediscovery probe.
void pb_i2c_recover_if_stuck();
