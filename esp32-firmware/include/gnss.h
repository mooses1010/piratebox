// REYAX RYS352A GNSS receiver on UART1, with its PPS line.
//
//   module TXD (green) -> GPIO1  = our RX
//   module RXD (white) <- GPIO2  = our TX
//   module PPS (blue)  -> GPIO42
//   RESET_N            not connected
//
// - NON-BLOCKING: bytes arrive through the UART driver's own 4 KB buffer;
//   pb_gnss_tick() only drains what is there.
// - BAUD: starts at 115200 (REYAX default for this family). If bytes arrive
//   but none parse, the other usual rates are tried in turn.
// - CONFIGURATION is sent each time the receiver (re)appears and is never
//   saved into it ($PAIR513 is not used): unplugged, it is as it was bought.
//   The receiver works without it, so a missing answer is reported ("cfg"),
//   not fatal.
// - PPS is observed only: counted and its interval measured against this
//   chip's own crystal. Nothing is clocked from it.
// - Never sets any clock, never stores a position.
#pragma once

#include <Arduino.h>
#include "nmea.h"

#define PB_GNSS_RX_PIN 1
#define PB_GNSS_TX_PIN 2
#define PB_GNSS_PPS_PIN 42

#define PB_GNSS_SILENT_MS 10000UL        // no valid sentence this long: gone or garbled
#define PB_GNSS_STALE_MS 300000UL        // a lost fix is "stale" this long, then "acquiring"

void pb_gnss_begin();
void pb_gnss_tick(unsigned long nowMs);

// "disconnected", "invalid", "acquiring", "fix" or "stale".
const char *pb_gnss_state(unsigned long nowMs);
bool pb_gnss_ever_found();               // a valid sentence since boot -> capability

// One NDJSON line each, built in a static buffer (valid until the next call).
const char *pb_build_gnss(unsigned long seq, unsigned long nowMs);
const char *pb_build_gnss_sky(unsigned long nowMs);
