# Uplink & Hardware Roadmap

**Status (2026-12-04):** planning document. Only Ethernet uplink (FieldSync)
and USB bring-your-own-radio (Mesh) are implemented in software; nothing
here has been purchased or installed. Each hardware item needs operator
sign-off and a power-budget check before it becomes permanent.

## 1. Connectivity roadmap

Wi-Fi uplink design (onboard `wlan0` as station, ALFA stays the AP):
**docs/WIRELESS-UPLINK-DESIGN.md** (2026-12-04). HTTPS admin, which it
depends on for entering Wi-Fi passwords: docs/SECURE-ADMIN-DESIGN.md.

| Stage | Uplink | Approach | Guardrails |
|---|---|---|---|
| **1 (done, software)** | Ethernet (eth0) | FieldSync detects link → DHCP → gateway → DNS → captive portal → verified HTTPS; syncs prioritised providers | untrusted by default; outbound HTTPS to configured providers only; optional field firewall profile (FIELDSYNC-DESIGN §4) |
| 2 | Saved trusted Wi-Fi | Pi **internal** Wi-Fi (wlan0) as client, NetworkManager profiles created by the operator only; ALFA stays the AP | never touches pb-ap; no auto-join of unknown networks; same FieldSync probe chain (`uplink_interface` configurable) |
| 3 | Phone hotspot | a saved network as in 2, marked "hotspot"; FieldSync uses a smaller budget on metered links | per-network budget; bulk always off |
| 4 | Public Wi-Fi discovery | passive scan on operator request only, list shown on admin page | no aggressive scanning; no automatic association; captive portals detected and reported, **never bypassed** - the operator completes them on a phone if appropriate |
| 5 | Operator-approved unfamiliar Wi-Fi | one-shot connection the operator approves on the admin page | field firewall profile applies; admin/SSH closed on that interface |
| 6 | Cellular | USB LTE modem (or HAT) as a further uplink | data-cap aware budgets; power budget (§3); off unless enabled |
| — | GPS | USB/UART GPS fills FieldSync's *operating* location and the RTC/time readiness checks | location is never sent anywhere; Travel Mode decides which profile is active |
| — | Travel Mode | geographic operating profile (FIELDSYNC-DESIGN §8) on top of the existing Normal/Emergency switch | home config retained; switch manual until GPS proves reliable |
| — | LoRa mesh | USB bring-your-own-radio now (MESH-DESIGN); internal radio later (§2) | website TX off by default; trust levels; airtime limits |
| — | PirateBox ↔ PirateBox | explicit opt-in exchange of FieldSync summaries over LAN/Wi-Fi/mesh | signed bundles, loop protection, rate limits; no automatic bridging |

The Pi's internal Wi-Fi is the intended uplink radio; the ALFA AWUS036ACM
stays dedicated to the visitor access point in every stage.

**FieldSync Wireless Uplink (operator scenario, 2026-12-04):** hotel-style
"scan, pick, enter password, sync" from an authenticated admin page is
recorded with feasibility, security design and prerequisites in
`docs/PROJECT-REVIEW-2026-12.md` §3. Key finding: `wlan0` is currently
NetworkManager-*unmanaged* (left over from when it was the AP), and the
admin site's plain HTTP on an open AP means credential entry needs a
secure channel decision before anything is built.

## 2. Physical requirements

| Item | Requirement | Notes |
|---|---|---|
| **Internal LoRa radio** | 915 MHz (US) Meshtastic/MeshCore-capable module, e.g. RAK4631 (nRF52840 + SX1262) on a small carrier, or a Heltec/LilyGO ESP32-S3 board | nRF52 boards draw far less (~5-15 mA RX) than ESP32 (~50-100 mA). USB-connected so the existing bring-your-own-radio software works unchanged |
| **External 915 MHz antenna** | tuned 915 MHz antenna (2-5 dBi whip or fibreglass), 50 Ω coax (LMR-195/RG-316) as short as possible | never transmit without an antenna (can damage the PA) - the software cannot detect this |
| **Weatherproof antenna bulkhead** | N-type or RP-SMA bulkhead with O-ring, drip loop, IP67 cap when no antenna fitted | ground/lightning considerations if mast-mounted |
| **External USB data port** | IP67 panel-mount USB-C (or USB-A) extension with cap, data-capable, routed to a Pi USB port | for bring-your-own radios; label it so it isn't confused with the power input |
| **Independent radio power switching** | high-side load switch / MOSFET (e.g. TPS22918-class) or a USB power switch controlled by the ESP32 supervisor, with a physical override | lets the radio stay on (receive/relay) while the Pi is shut down, or be cut to save power. Needs its own power path from the UPS output (§3) |
| **GPS** | u-blox M8/M10 USB or UART module with external/active antenna | ~25-35 mA; PPS pin can later discipline time |
| **Cellular (later)** | USB LTE Cat-1/Cat-4 modem | 0.5-2 A peaks while transmitting - see §3 |

## 3. Power budget (Waveshare UPS HAT (D), 2.5 A rated output at 5 V)

| Load | Typical | Peak | Notes |
|---|---|---|---|
| Pi 3 B+ (idle → busy) | 0.45-0.6 A | ~1.0 A | measured history in POWER-UPS-DESIGN |
| ALFA AWUS036ACM (AP) | 0.3-0.4 A | ~0.5 A | transmit peaks |
| OLED + sensors + ESP32-S3 supervisor | ~0.1 A | ~0.2 A | |
| **Current subtotal** | **~0.9-1.1 A** | **~1.7 A** | |
| LoRa radio (nRF52) | 0.01-0.02 A | ~0.13 A at 22 dBm TX | ESP32-based: 0.1 A typ, ~0.25 A peak |
| GPS | 0.03 A | 0.05 A | |
| **With LoRa + GPS** | ~1.0-1.2 A | ~1.9-2.1 A | within 2.5 A, but headroom shrinks to ~0.4 A at simultaneous peaks |
| LTE modem | 0.1-0.3 A | 0.5-2.0 A | **would exceed 2.5 A at peak** with everything else - needs its own supply or strict scheduling (modem only while AP idle) |

Conclusions: LoRa (preferably nRF52) and GPS fit the UPS HAT budget; a
cellular modem does not, without a separate power path. Battery runtime
(38.5 Wh nominal pack; calibration still unverified) changes by roughly
-1 % per added 10 mA; an always-on ESP32 LoRa board costs ~0.5 W (~5 % of
a typical 10 W total). Validate every addition with the UPS telemetry
(`/run/piratebox/status.json`) before making it permanent - and only after
the pending supervised battery test, shunt verification (0.01 vs 0.05 Ω)
and output-cutoff/auto-restart questions are resolved.

## 4. Security items that travel with the roadmap

- Field firewall profile (FIELDSYNC-DESIGN §4) before routinely joining
  unfamiliar networks.
- HTTPS for `/admin/` (local CA or self-signed with pinned fingerprint)
  so operator credentials are not sniffable on the visitor Wi-Fi; then
  MESH-DESIGN §6's management-network restriction can be relaxed.
- ESP32 supervisor serial fallback hardening (MESH-DESIGN §5) before
  routinely plugging in WCH-bridge radios.
