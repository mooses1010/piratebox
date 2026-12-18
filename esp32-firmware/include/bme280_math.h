// BME280 calibration parsing and compensation - pure arithmetic, no
// Arduino dependency, so tools/test_bme280_math.py can compile and check
// it on the Pi. Formulas are Bosch's own integer versions (BME280
// datasheet BST-BME280-DS002, section 4.2.3), not re-derived.
#pragma once

#include <stdint.h>

struct Bme280Calib {
    uint16_t T1; int16_t T2, T3;
    uint16_t P1; int16_t P2, P3, P4, P5, P6, P7, P8, P9;
    uint8_t H1; int16_t H2; uint8_t H3; int16_t H4, H5; int8_t H6;
};

// `tp` = registers 0x88..0xA1 (26 bytes), `h` = 0xE1..0xE7 (7 bytes).
inline void bme280_parse_calib(const uint8_t *tp, const uint8_t *h, Bme280Calib &c) {
    auto u16 = [tp](int i) { return (uint16_t)(tp[i] | (tp[i + 1] << 8)); };
    auto s16 = [u16](int i) { return (int16_t)u16(i); };
    c.T1 = u16(0); c.T2 = s16(2); c.T3 = s16(4);
    c.P1 = u16(6); c.P2 = s16(8); c.P3 = s16(10); c.P4 = s16(12); c.P5 = s16(14);
    c.P6 = s16(16); c.P7 = s16(18); c.P8 = s16(20); c.P9 = s16(22);
    c.H1 = tp[25];
    c.H2 = (int16_t)(h[0] | (h[1] << 8));
    c.H3 = h[2];
    // H4/H5 are signed 12-bit values sharing register 0xE5.
    c.H4 = (int16_t)((int16_t)(int8_t)h[3] * 16 | (h[4] & 0x0F));
    c.H5 = (int16_t)((int16_t)(int8_t)h[5] * 16 | (h[4] >> 4));
    c.H6 = (int8_t)h[6];
}

// Erased or unread calibration would give plausible-looking nonsense.
inline bool bme280_calib_plausible(const Bme280Calib &c) {
    return c.T1 != 0 && c.T1 != 0xFFFF && c.P1 != 0 && c.P1 != 0xFFFF && c.T2 != 0 && c.H2 != 0;
}

// Returns 0.01 degC; also yields t_fine, which the other two need.
inline int32_t bme280_temp_centi(int32_t adc, const Bme280Calib &c, int32_t &tFine) {
    int32_t v1 = ((((adc >> 3) - ((int32_t)c.T1 << 1))) * (int32_t)c.T2) >> 11;
    int32_t d = (adc >> 4) - (int32_t)c.T1;
    int32_t v2 = (((d * d) >> 12) * (int32_t)c.T3) >> 14;
    tFine = v1 + v2;
    return (tFine * 5 + 128) >> 8;
}

// Returns Pa * 256, or 0 if it cannot be computed.
inline uint32_t bme280_press_q8(int32_t adc, int32_t tFine, const Bme280Calib &c) {
    int64_t v1 = (int64_t)tFine - 128000;
    int64_t v2 = v1 * v1 * (int64_t)c.P6;
    v2 += (v1 * (int64_t)c.P5) * 131072;
    v2 += (int64_t)c.P4 * 34359738368LL;
    v1 = ((v1 * v1 * (int64_t)c.P3) >> 8) + (v1 * (int64_t)c.P2) * 4096;
    v1 = ((140737488355328LL + v1) * (int64_t)c.P1) >> 33;
    if (v1 == 0) return 0;
    int64_t p = 1048576 - adc;
    p = ((p * 2147483648LL - v2) * 3125) / v1;
    v1 = ((int64_t)c.P9 * (p >> 13) * (p >> 13)) >> 25;
    v2 = ((int64_t)c.P8 * p) >> 19;
    return (uint32_t)(((p + v1 + v2) >> 8) + (int64_t)c.P7 * 16);
}

// Returns %RH * 1024, clamped to 0..100% by Bosch's own formula.
inline uint32_t bme280_hum_q10(int32_t adc, int32_t tFine, const Bme280Calib &c) {
    int32_t v = tFine - 76800;
    v = ((((adc << 14) - ((int32_t)c.H4 * 1048576) - ((int32_t)c.H5 * v)) + 16384) >> 15) *
        (((((((v * (int32_t)c.H6) >> 10) * (((v * (int32_t)c.H3) >> 11) + 32768)) >> 10) + 2097152) *
              (int32_t)c.H2 + 8192) >> 14);
    v -= ((((v >> 15) * (v >> 15)) >> 7) * (int32_t)c.H1) >> 4;
    if (v < 0) v = 0;
    if (v > 419430400) v = 419430400;
    return (uint32_t)(v >> 12);
}
