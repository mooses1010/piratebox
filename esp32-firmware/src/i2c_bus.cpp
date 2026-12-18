#include "i2c_bus.h"
#include <Wire.h>

void pb_i2c_begin() {
    Wire.begin(PB_I2C_SDA_PIN, PB_I2C_SCL_PIN, 100000U);
}

bool pb_i2c_present(uint8_t address) {
    Wire.beginTransmission(address);
    return Wire.endTransmission() == 0;
}

void pb_i2c_recover_if_stuck() {
    if (digitalRead(PB_I2C_SDA_PIN) == HIGH) {
        return;
    }
    Wire.end();
    pinMode(PB_I2C_SDA_PIN, INPUT_PULLUP);
    pinMode(PB_I2C_SCL_PIN, OUTPUT_OPEN_DRAIN | PULLUP);
    for (int i = 0; i < 9 && digitalRead(PB_I2C_SDA_PIN) == LOW; i++) {
        digitalWrite(PB_I2C_SCL_PIN, LOW);
        delayMicroseconds(5);
        digitalWrite(PB_I2C_SCL_PIN, HIGH);
        delayMicroseconds(5);
    }
    // STOP: SDA rises while SCL is high.
    pinMode(PB_I2C_SDA_PIN, OUTPUT_OPEN_DRAIN | PULLUP);
    digitalWrite(PB_I2C_SDA_PIN, LOW);
    delayMicroseconds(5);
    digitalWrite(PB_I2C_SDA_PIN, HIGH);
    delayMicroseconds(5);
    pb_i2c_begin();
}
