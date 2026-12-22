<?php

declare(strict_types=1);

// PirateBox capability/self-awareness state model (docs/ARCHITECTURE.md
// §6/§10/§11 moved from principle to implementation).
//
// ONE tested, reusable function that answers "what is PirateBox, what
// does it have, what's working, what's degraded, what's absent" -
// consumed by /utility/about/ (public-safe summary) and admin/index.php
// (operator-level detail), so neither page re-derives this logic. This
// is the smallest durable model that represents current reality, per
// instruction - it does NOT invent a generic plugin/device-discovery
// framework, does NOT poll hardware directly (everything here reads
// through the exact same channels every other page in this app already
// uses - includes/metrics.php's piratebox_get_helper_status() for
// anything requiring root, includes/fieldtools_time.php for time-source
// state - never a new direct filesystem/hardware read, so this file
// inherits no new open_basedir exposure).
//
// STATE VOCABULARY (docs/ARCHITECTURE.md §10's "prefer honest UNKNOWN
// over a fabricated healthy state", applied consistently here):
//   NOT_INSTALLED - hardware/feature does not exist on this device.
//   AVAILABLE     - present and working normally.
//   DEGRADED      - present, but reporting a real problem.
//   UNAVAILABLE   - should be reporting but currently isn't (e.g. the
//                   status helper snapshot is stale or missing a field).
//   UNKNOWN       - not enough information to say anything else.
// A capability entry may also carry `stale` (bool) when its data source
// is time-bounded - distinguishing "no data" from "old data" per
// docs/ARCHITECTURE.md §10 ("TIME TRUSTED is not equivalent to NO RTC
// DETECTED" - the same discipline generalized here).
//
// LAYER: 'core' | 'operational' | 'optional' - docs/ARCHITECTURE.md §2.
// Every entry also carries `core_dependency` (bool) - whether Core
// actually depends on this capability (should be false for everything
// except the three real Core entries below - see §2's governing rule).

require_once __DIR__ . '/metrics.php';
require_once __DIR__ . '/fieldtools_time.php';
require_once __DIR__ . '/mode.php';
require_once __DIR__ . '/travel_mode.php';
require_once __DIR__ . '/device_id.php';
require_once __DIR__ . '/config.php';
require_once __DIR__ . '/esp32_supervisor.php';
require_once __DIR__ . '/ups.php';

if (!function_exists('piratebox_classify_service_pair')) {
    /**
     * Pure, directly testable classification - no filesystem/global
     * state - deliberately factored out of piratebox_get_capability_
     * state() so its decision logic can be unit-tested without faking
     * /run/piratebox/status.json. "Both services active" -> AVAILABLE,
     * "helper has no fresh data at all" -> UNKNOWN (never a guessed
     * healthy state), anything else observed -> DEGRADED.
     */
    function piratebox_classify_service_pair(bool $helperAvailable, ?bool $svc1, ?bool $svc2): string
    {
        if (!$helperAvailable) return 'UNKNOWN';
        if ($svc1 === true && $svc2 === true) return 'AVAILABLE';
        return 'DEGRADED';
    }
}

if (!function_exists('piratebox_classify_visitor_ap_provider')) {
    /**
     * Pure, directly testable - see piratebox_classify_service_pair().
     *
     * External AP Architecture Round (2026-09-03): PirateBox's visitor
     * AP may in the future be served by either the onboard radio
     * ("onboard", wlan0) or the external AWUS036ACM ("external", stable
     * name "pb-ap" - see etc/udev/rules.d/99-piratebox-external-ap.rules
     * and docs/EXTERNAL-AP-ARCHITECTURE-DESIGN.md). $interface/$provider
     * come from piratebox_status_helper.sh's own live `iw dev` detection
     * (status.json's "visitor_ap" block) - this function only classifies
     * what the helper already found, it does not itself touch hardware.
     *
     * Returns ['state' => ..., 'label' => ...] rather than a bare string
     * because, unlike the other classify_* functions here, the right
     * operator-facing label genuinely depends on which provider is
     * active - useful admin/OLED detail (docs/
     * EXTERNAL-AP-ARCHITECTURE-DESIGN.md "Status/OLED/admin"), not shown
     * to public/unauthenticated pages.
     */
    function piratebox_classify_visitor_ap_provider(bool $helperAvailable, ?string $interface, ?string $provider, ?bool $multipleWarning): array
    {
        if (!$helperAvailable) {
            return ['state' => 'UNKNOWN', 'label' => 'unknown'];
        }
        if ($multipleWarning === true) {
            return ['state' => 'DEGRADED', 'label' => 'multiple AP-mode interfaces detected - unsupported configuration'];
        }
        if ($provider === 'external' && $interface !== null) {
            return ['state' => 'AVAILABLE', 'label' => "external AWUS036ACM ($interface)"];
        }
        if ($provider === 'onboard' && $interface !== null) {
            return ['state' => 'AVAILABLE', 'label' => "onboard Wi-Fi ($interface)"];
        }
        return ['state' => 'DEGRADED', 'label' => 'no visitor AP interface active'];
    }
}

if (!function_exists('piratebox_classify_power')) {
    /** Pure, directly testable - see piratebox_classify_service_pair(). */
    function piratebox_classify_power(bool $helperAvailable, ?bool $undervoltageNow): string
    {
        if (!$helperAvailable) return 'UNAVAILABLE';
        return $undervoltageNow === true ? 'DEGRADED' : 'AVAILABLE';
    }
}

if (!function_exists('piratebox_classify_admin_panel')) {
    /**
     * Pure, directly testable - see piratebox_classify_service_pair().
     * DEGRADED (not UNAVAILABLE) when unconfigured: an empty htpasswd
     * file is the intentional secure default (locked to everyone), not
     * a failure - see setup_admin_password.sh.
     */
    function piratebox_classify_admin_panel(bool $helperAvailable, ?bool $configured): string
    {
        if (!$helperAvailable) return 'UNKNOWN';
        return $configured === true ? 'AVAILABLE' : 'DEGRADED';
    }
}

if (!function_exists('piratebox_classify_oled')) {
    /**
     * "Active" here means the systemd unit (piratebox-oled.service) is
     * running - it does NOT confirm the physical display is present and
     * responding. The daemon's own design (piratebox_oled_daemon.py)
     * keeps the service "active" even while it's silently retrying an
     * unplugged/missing display (a graceful-degradation choice, not a
     * bug) - see that script's header. A false positive in the
     * optimistic direction here (service up, display actually
     * unplugged) is the honest limit of what this layer can observe
     * without the daemon writing its own extra status file, which was
     * deliberately not added (see docs/HARDWARE-INTEGRATION-DESIGN.md
     * §5's "never required for operation" / no-unnecessary-writes
     * goals). AVAILABLE therefore means "known installed and its
     * service is running," matching the exact honesty note already
     * used for the 'shutdown_button' capability just below.
     */
    function piratebox_classify_oled(bool $helperAvailable, ?bool $serviceActive): string
    {
        if (!$helperAvailable) return 'UNKNOWN';
        return $serviceActive === true ? 'AVAILABLE' : 'UNAVAILABLE';
    }
}

if (!function_exists('piratebox_classify_storage')) {
    /**
     * Pure, directly testable - see piratebox_classify_service_pair().
     * Found during an implementation-focused audit: the 'storage'
     * capability previously only ever reported AVAILABLE or UNKNOWN
     * (disk_free_space()/disk_total_space() failing) - it never reflected
     * genuinely low free space, even though this project already has a
     * real, established "low storage" concept elsewhere (upload.php's
     * hard reject threshold, PIRATEBOX_MIN_FREE_BYTES; the small-JSON-
     * write threshold, PIRATEBOX_MIN_FREE_BYTES_SMALL_WRITE; the home
     * page's own "within 2x the reserve" warning banner). This reuses
     * that exact same "2x the reserve" threshold - the same number the
     * home page already shows a warning at - rather than inventing a new
     * one, so a DEGRADED storage capability here means exactly what a
     * visitor might already be seeing on the home page, not a second,
     * differently-tuned opinion about the same disk.
     */
    function piratebox_classify_storage(?int $freeBytes, ?int $totalBytes): string
    {
        if ($freeBytes === null || $totalBytes === null) return 'UNKNOWN';
        if (!defined('PIRATEBOX_MIN_FREE_BYTES')) return 'AVAILABLE'; // defensive only; config.php always defines this
        return $freeBytes < (PIRATEBOX_MIN_FREE_BYTES * 2) ? 'DEGRADED' : 'AVAILABLE';
    }
}

if (!function_exists('piratebox_classify_rtc')) {
    /** Pure, directly testable - see piratebox_classify_service_pair(). */
    function piratebox_classify_rtc(bool $timeSourceAvailable, ?bool $rtcDetected): string
    {
        if (!$timeSourceAvailable) return 'UNKNOWN';
        return $rtcDetected === true ? 'AVAILABLE' : 'NOT_INSTALLED';
    }
}

if (!function_exists('piratebox_default_provider')) {
    /**
     * CAPABILITY and PROVIDER are distinct concepts (see docs/
     * ARCHITECTURE.md's expanded self-awareness section): a capability
     * is "what can be done," a provider is "what currently provides
     * it." Today every real capability on this device has exactly one
     * possible provider - PirateBox's own integrated hardware/software -
     * so this is deliberately a single default, not a list. It exists
     * so a future companion-device provider (docs/ARCHITECTURE.md §3's
     * Integrated/Attachable/Network Companion/Operator Device classes)
     * has a field to occupy without restructuring this array later -
     * the smallest change that keeps that door open, not a multi-
     * provider registry built ahead of an actual second provider.
     *
     * Pure, directly testable - see piratebox_classify_service_pair().
     *
     * @return array{0: ?string, 1: ?string} [provider label, provider class]
     */
    function piratebox_default_provider(string $state): array
    {
        if (in_array($state, ['NOT_INSTALLED', 'UNKNOWN'], true)) {
            return [null, null]; // nothing is providing this right now - say so, don't guess
        }
        return ['PirateBox (this device)', 'integrated'];
    }
}

if (!function_exists('piratebox_get_capability_state')) {
    /**
     * @return array<string, array{
     *   layer: string, state: string, label: string,
     *   core_dependency: bool, stale?: bool, detail?: array,
     *   provider: ?string, provider_class: ?string
     * }>
     */
    function piratebox_get_capability_state(): array
    {
        $helper = piratebox_get_helper_status();
        $status = $helper['status'];
        $helperStale = $helper['stale'];
        $helperAvailable = $status !== null && !$helperStale;

        $capabilities = [];

        // --- Core ---------------------------------------------------------

        // 'state' stays exactly what it always was (hostapd+dnsmasq
        // active) - the visitor AP capability itself doesn't become any
        // less "Core" depending on which physical radio serves it.
        // 'detail.provider' is additional, optional detail about WHICH
        // radio - see piratebox_classify_visitor_ap_provider() above and
        // docs/EXTERNAL-AP-ARCHITECTURE-DESIGN.md "Status/OLED/admin".
        // Today this always classifies to onboard/wlan0 - no behavior
        // change yet, since production hasn't migrated.
        $visitorAp = $helperAvailable ? ($status['visitor_ap'] ?? null) : null;
        $capabilities['ap_network'] = [
            'layer' => 'core',
            'core_dependency' => true,
            'label' => 'Wi-Fi access point',
            'state' => piratebox_classify_service_pair($helperAvailable, $status['services']['hostapd'] ?? null, $status['services']['dnsmasq'] ?? null),
            'stale' => $helperStale,
            'detail' => [
                'wifi_clients' => $helperAvailable ? ($status['wifi_clients'] ?? null) : null,
                'provider' => piratebox_classify_visitor_ap_provider(
                    $helperAvailable,
                    $visitorAp['interface'] ?? null,
                    $visitorAp['provider'] ?? null,
                    $visitorAp['multiple_ap_interfaces_warning'] ?? null
                ),
            ],
        ];

        $capabilities['web_app'] = [
            'layer' => 'core',
            'core_dependency' => true,
            'label' => 'Web application (files/chat/community)',
            'state' => piratebox_classify_service_pair($helperAvailable, $status['services']['nginx'] ?? null, $status['services']['php8.4-fpm'] ?? null),
            'stale' => $helperStale,
        ];

        // NOTE: this file lives in includes/ (one level below var/www/html/),
        // not public/admin/ or public/utility/status/ (two/three levels
        // below) - only one '..' is needed to reach the webroot, which is
        // the actual open_basedir boundary (etc/php/8.4/fpm/php.ini). An
        // extra '..' here would resolve one directory too high and be
        // silently blocked - found live, not assumed; see docs/
        // OPERATIONAL-DECISIONS.md for the class of bug this matches.
        $diskTotal = @disk_total_space(__DIR__ . '/..');
        $diskFree = @disk_free_space(__DIR__ . '/..');
        $capabilities['storage'] = [
            'layer' => 'core',
            'core_dependency' => true,
            'label' => 'Storage',
            'state' => piratebox_classify_storage(
                $diskFree !== false ? (int) $diskFree : null,
                $diskTotal !== false ? (int) $diskTotal : null
            ),
            'detail' => [
                'free_bytes' => $diskFree !== false ? (int) $diskFree : null,
                'total_bytes' => $diskTotal !== false ? (int) $diskTotal : null,
            ],
        ];

        // --- Operational ----------------------------------------------------

        $capabilities['status_helper'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Status helper (health/power telemetry source)',
            'state' => $helperAvailable ? 'AVAILABLE' : 'UNAVAILABLE',
            'stale' => $helperStale,
        ];

        // Power/undervoltage: only meaningful if the helper itself is
        // fresh - a stale/missing helper means this is UNAVAILABLE, not
        // a guessed "good."
        $undervoltNow = ($helperAvailable && isset($status['power']['undervoltage_now']))
            ? (bool) $status['power']['undervoltage_now'] : null;
        $capabilities['power_monitoring'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Power-quality monitoring',
            'state' => piratebox_classify_power($helperAvailable, $undervoltNow),
            'stale' => $helperStale,
            'detail' => $helperAvailable ? [
                'undervoltage_now' => $undervoltNow,
                'undervoltage_since_boot' => (bool) ($status['power']['undervoltage_since_boot'] ?? false),
                'throttled_hex' => $status['power']['throttled_hex'] ?? null,
            ] : null,
        ];

        // UPS HAT (D) battery (2026-12-03) - see includes/ups.php. Kept
        // separate from power_monitoring above: that row is the Pi's
        // own supply-quality flag, this one is the battery behind it.
        $ups = piratebox_parse_ups_block($helperAvailable ? ($status['ups'] ?? null) : null, $helperAvailable);
        $capabilities['ups_battery'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'UPS battery (Waveshare UPS HAT (D), 2x 21700)',
            'state' => $ups['state'],
            'stale' => $helperStale,
            'detail' => [
                'battery_voltage_v (measured)' => $ups['voltage_v'],
                'percent (estimate)' => $ups['percent_estimate'],
                'power source (inferred)' => $ups['power_source'],
                'battery_current_a (derived' . ($ups['calibration_verified'] ? ')' : ', calibration unverified)') => $ups['current_a'],
                'alert' => $ups['alert'],
                'reason' => $ups['reason'],
            ],
        ];

        $timeSource = piratebox_get_time_source_status();
        $capabilities['time_confidence'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Time confidence',
            'state' => !$timeSource['available'] ? 'UNKNOWN'
                : ((is_array($timeSource['clock']) ? $timeSource['clock']['source'] !== 'unsynchronized' : $timeSource['rtc_detected']) ? 'AVAILABLE' : 'DEGRADED'),
            'stale' => $timeSource['stale'],
            'detail' => ['kept_by' => $timeSource['clock']['source'] ?? null] + array_diff_key($timeSource, ['clock' => 1]),
        ];

        $capabilities['rtc'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Hardware real-time clock (RTC)',
            // Distinct from time_confidence above: this specifically
            // answers "is the hardware there," not "how much should I
            // trust the clock right now" - see docs/ARCHITECTURE.md §11
            // (observed fact vs. derived confidence are different facts).
            'state' => in_array($timeSource['clock']['rtc']['health'] ?? null, ['wrong', 'poor'], true) ? 'DEGRADED'
                : piratebox_classify_rtc($timeSource['available'], $timeSource['rtc_detected']),
            'stale' => $timeSource['stale'],
        ];

        $capabilities['connection_stats'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Connection statistics (aggregate, privacy-preserving)',
            'state' => $helperAvailable ? 'AVAILABLE' : 'UNAVAILABLE',
            'stale' => $helperStale,
        ];

        // Admin panel auth readiness - 2026-09-02, added alongside a
        // documented setup-discoverability pass (see docs/OPERATIONAL-
        // DECISIONS.md "Admin Panel Auth Readiness"). The underlying
        // htpasswd file is deliberately outside PHP-FPM's open_basedir
        // (same boundary as time_source below), so this reads
        // piratebox_status_helper.sh's own root-run check instead of
        // touching the file directly - see that script's own comment.
        // Only ever a boolean; never a username, hash, or file path.
        $adminAuth = $helperAvailable ? ($status['admin_auth'] ?? null) : null;
        $adminConfigured = is_array($adminAuth) ? (bool) ($adminAuth['configured'] ?? false) : null;
        $capabilities['admin_panel'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Admin panel authentication',
            'state' => piratebox_classify_admin_panel($helperAvailable, $adminConfigured),
            'stale' => $helperStale,
            'detail' => $helperAvailable ? ['configured' => $adminConfigured] : null,
        ];

        $capabilities['shutdown_button'] = [
            'layer' => 'core', // safety primitive - docs/ARCHITECTURE.md §2
            'core_dependency' => true,
            'label' => 'Physical shutdown button (GPIO25)',
            // No live health channel exists yet for this daemon (see
            // docs/CAPABILITY-REGISTRY.md's own note) - reporting
            // "installed" as a documented architectural fact is honest;
            // reporting "active" would require a status_helper.sh change
            // not made here. AVAILABLE here means "known installed,"
            // not "confirmed running this instant."
            'state' => 'AVAILABLE',
            'detail' => ['live_health_check' => 'not yet implemented - see docs/CAPABILITY-REGISTRY.md'],
        ];

        // Physically wired and verified 2026-09-03 (I2C bus enabled,
        // OLED responds at 0x3C, a real frame written and visually
        // confirmed) - see docs/HARDWARE-INTEGRATION-DESIGN.md §5 and
        // docs/CHECKPOINTS.md for the bring-up record. No longer a
        // hardcoded NOT_INSTALLED: reads the same status.json snapshot
        // as every other live capability below.
        $oledServiceActive = $helperAvailable ? ($status['hardware']['oled_service_active'] ?? null) : null;
        $capabilities['oled'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'OLED display',
            'state' => piratebox_classify_oled($helperAvailable, $oledServiceActive),
            'stale' => $helperStale,
            'detail' => ['live_health_check' => 'systemd service state only - does not confirm the physical display is responding, see piratebox_classify_oled()'],
        ];

        $capabilities['toggle_switch'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Normal/Emergency toggle switch',
            'state' => 'NOT_INSTALLED',
            'detail' => ['fallback' => 'not wired - the operator switches modes on the admin page (admin/mode.php) or over SSH (set_piratebox_mode.sh); the choice is saved across restarts once tools/install_emergency_mode.sh has run'],
        ];

        // Transport lock (docs/PHYSICAL-CONTROL-UX-DESIGN.md §4.2) -
        // design-only, no lock hardware/mechanism exists. Honest
        // NOT_INSTALLED, not a fabricated ENABLED/LOCKED state - see
        // that section's own state vocabulary (this module reuses its
        // existing NOT_INSTALLED rather than adding LOCKED/DEGRADED/
        // INPUT_FAULT states with no real data source behind them yet).
        $capabilities['transport_lock'] = [
            'layer' => 'operational',
            'core_dependency' => false,
            'label' => 'Physical transport lock',
            'state' => 'NOT_INSTALLED',
            'detail' => ['note' => 'design-only concept - see docs/PHYSICAL-CONTROL-UX-DESIGN.md §4.2'],
        ];

        // --- Optional / Field -------------------------------------------

        // ESP32-S3 hardware/sensor supervisor + its owned sensors
        // (2026-09-08, hardware-awareness phase) - previously entirely
        // absent from this table despite being the established single
        // source of truth for "what's installed and healthy" admin-side
        // (found during the whole-project hardware-awareness audit).
        // Reads the exact same cached export every other consumer reads
        // (includes/esp32_supervisor.php) - no new hardware access, no
        // new open_basedir exposure (that file's path was already
        // allowlisted for the Environment page).
        $esp32Export = piratebox_get_esp32_public();
        $esp32Status = piratebox_get_esp32_supervisor_status($esp32Export);
        $esp32Decoded = $esp32Export['data'];

        $capabilities['esp32_supervisor'] = [
            'layer' => 'optional',
            'core_dependency' => false,
            'label' => 'ESP32-S3 hardware/sensor supervisor',
            'state' => piratebox_classify_esp32_link($esp32Status),
            'detail' => [
                'fw_version' => $esp32Status['fw_version'],
                'board' => $esp32Status['board'],
                'uptime_seconds' => $esp32Status['uptime_seconds'],
                'reboot_count' => $esp32Status['reboot_count'],
            ] + ($esp32Status['usb_unusable'] ? ['usb_unusable' => true] : []),
        ];

        $capabilities['ambient_light'] = [
            'layer' => 'optional',
            'core_dependency' => false,
            'label' => 'Ambient light sensor (BH1750)',
            'state' => piratebox_classify_simple_sensor($esp32Status, $esp32Decoded, 'bh1750'),
            'detail' => ['owner' => 'esp32_supervisor', 'see_also' => '/utility/environment/'],
        ];

        $bme280 = is_array($esp32Decoded['sensors']['bme280'] ?? null) ? $esp32Decoded['sensors']['bme280'] : [];
        $capabilities['enclosure_climate'] = [
            'layer' => 'optional',
            'core_dependency' => false,
            'label' => 'Enclosure climate sensor (BME280: temperature, humidity, pressure)',
            'state' => piratebox_classify_simple_sensor($esp32Status, $esp32Decoded, 'bme280'),
            'detail' => [
                'temp_c' => $bme280['temp_c'] ?? null,
                'humidity_pct' => $bme280['humidity_pct'] ?? null,
                'dew_point_c' => $bme280['dew_point_c'] ?? null,
                'station_pressure_hpa' => $bme280['pressure_hpa'] ?? null,
                'chip_id' => $bme280['chip_id'] ?? null,
                'error' => $bme280['err'] ?? null,
                'see_also' => '/utility/environment/',
            ],
        ];

        $gnss = is_array($esp32Decoded['sensors']['gnss'] ?? null) ? $esp32Decoded['sensors']['gnss'] : [];
        // Receiver health only. Position is never in this export or table.
        $capabilities['gnss_receiver'] = [
            'layer' => 'optional',
            'core_dependency' => false,
            'label' => 'GNSS receiver (REYAX RYS352A)',
            'state' => piratebox_classify_simple_sensor($esp32Status, $esp32Decoded, 'gnss'),
            'detail' => [
                'fix_state' => $gnss['state'] ?? null,
                'satellites' => isset($gnss['in_view']) ? ($gnss['used'] ?? 0) . ' used, ' . ($gnss['tracked'] ?? 0) . ' tracked, ' . $gnss['in_view'] . ' in view' : null,
                'pps' => $gnss['pps']['state'] ?? null,
                'configuration' => isset($gnss['link']['config_failed']) ? $gnss['link']['config'] . ' (' . $gnss['link']['config_failed'] . ')' : ($gnss['link']['config'] ?? null),
                'bad_sentences' => isset($gnss['link']['bad_checksum']) ? $gnss['link']['bad_checksum'] + (int) ($gnss['link']['malformed'] ?? 0) : null,
                'see_also' => '/admin/gnss.php',
            ],
        ];

        $ds18b20Bus = piratebox_classify_ds18b20_bus($esp32Status, $esp32Decoded);
        $capabilities['ds18b20_probes'] = [
            'layer' => 'optional',
            'core_dependency' => false,
            'label' => 'DS18B20 temperature probes (1-Wire)',
            'state' => $ds18b20Bus['state'],
            'detail' => [
                'bus_ok' => $ds18b20Bus['bus_ok'],
                'probes_ok' => $ds18b20Bus['probes_ok'],
                'probes_commissioned' => $ds18b20Bus['probes_expected'],
                'missing' => $ds18b20Bus['missing_commissioned'] !== [] ? count($ds18b20Bus['missing_commissioned']) : null,
                'failing' => $ds18b20Bus['failing_commissioned'] !== [] ? count($ds18b20Bus['failing_commissioned']) : null,
            ],
        ];

        // Everything else in docs/CAPABILITY-REGISTRY.md's Optional/
        // Field list remains genuinely not installed - INA226,
        // GNSS, SDR-as-companion, additional DS18B20 placement, etc.
        // Deliberately not enumerated one by one here (that list
        // belongs in the registry, not duplicated in code) - a single
        // honest summary entry instead, now correctly scoped to exclude
        // what the rows above already cover.
        $capabilities['optional_field_capabilities'] = [
            'layer' => 'optional',
            'core_dependency' => false,
            'label' => 'Other optional/field capabilities (GNSS, INA226, additional companions, ...)',
            'state' => 'NOT_INSTALLED',
            'detail' => ['note' => 'see docs/CAPABILITY-REGISTRY.md for candidates - none installed'],
        ];

        // Attach provider/provider_class uniformly (see
        // piratebox_default_provider()'s own header) rather than
        // repeating the same two fields in all 13 entries above.
        foreach ($capabilities as $id => $c) {
            [$provider, $providerClass] = piratebox_default_provider($c['state']);
            $capabilities[$id]['provider'] = $provider;
            $capabilities[$id]['provider_class'] = $providerClass;
        }

        return $capabilities;
    }
}

if (!function_exists('piratebox_get_operational_state')) {
    /**
     * The complementary "what am I doing / what am I exposing" facts -
     * docs/ARCHITECTURE.md §10's distinct question from "what do I
     * have" (piratebox_get_capability_state() above). Kept separate on
     * purpose: mode/Travel Mode/device identity are current-operation
     * facts, not hardware/software capability facts.
     *
     * @return array{mode:string, travel_mode:bool, device_id:?string,
     *   uptime_seconds:?float}
     */
    function piratebox_get_operational_state(): array
    {
        return [
            'mode' => piratebox_get_mode(),
            'travel_mode' => piratebox_get_travel_mode(),
            'device_id' => piratebox_get_device_id(),
            'uptime_seconds' => piratebox_get_uptime_seconds(),
        ];
    }
}

if (!function_exists('piratebox_capability_summary_counts')) {
    /** Small rollup used by the public About page - counts only, no detail. */
    function piratebox_capability_summary_counts(array $capabilities): array
    {
        $counts = ['AVAILABLE' => 0, 'DEGRADED' => 0, 'UNAVAILABLE' => 0, 'NOT_INSTALLED' => 0, 'UNKNOWN' => 0];
        foreach ($capabilities as $c) {
            $counts[$c['state']] = ($counts[$c['state']] ?? 0) + 1;
        }
        return $counts;
    }
}

if (!function_exists('piratebox_diagnose_capability')) {
    /**
     * Graceful self-diagnosis (docs/ARCHITECTURE.md §13) - a first real
     * slice, not the full "explain any deterministic problem" goal.
     * Pure and directly testable: given one capability's id and its
     * current entry (as returned by piratebox_get_capability_state()),
     * returns a short, deterministic explanation for a real problem, or
     * null when there's nothing to explain (AVAILABLE/NOT_INSTALLED
     * aren't problems). Deliberately NOT "AI diagnoses everything" - a
     * fixed lookup keyed on exactly what this module already knows,
     * matching §13's own worked examples. Capabilities not listed here
     * simply return null for a bad state too - an unrecognized id/state
     * combination is honestly "nothing to say," not a guess.
     */
    function piratebox_diagnose_capability(string $id, array $capability): ?string
    {
        $state = $capability['state'] ?? 'UNKNOWN';
        if (!in_array($state, ['DEGRADED', 'UNAVAILABLE', 'UNKNOWN'], true)) {
            return null; // AVAILABLE / NOT_INSTALLED - nothing wrong to explain
        }

        if ($id === 'esp32_supervisor' && ($capability['detail']['usb_unusable'] ?? false) === true) {
            return piratebox_esp32_usb_hint();
        }

        static $messages = [
            'ap_network' => [
                'DEGRADED' => 'One or both of hostapd/dnsmasq are not active. The AP or DHCP/DNS may be down for connecting clients. Suggested check: systemctl status hostapd dnsmasq.',
                'UNKNOWN' => 'Status helper snapshot unavailable - AP health cannot currently be confirmed, though the AP itself may still be fine.',
            ],
            'web_app' => [
                'DEGRADED' => 'One or both of nginx/php8.4-fpm are not active. The web app may be partly or fully unreachable. Suggested check: systemctl status nginx php8.4-fpm.',
                'UNKNOWN' => 'Status helper snapshot unavailable - web app health cannot currently be confirmed.',
            ],
            'status_helper' => [
                'UNAVAILABLE' => 'The root status helper has not reported recently (stale or missing snapshot). Everything that depends on it (power, connection stats) is temporarily unknown, not necessarily unhealthy. Suggested check: systemctl status piratebox-status.timer.',
            ],
            'power_monitoring' => [
                'DEGRADED' => 'Undervoltage detected right now - a known power-supply-quality issue on this hardware, not something software can fix. Suggested check: power supply/cable, per README.',
                'UNAVAILABLE' => 'Status helper snapshot unavailable - power quality cannot currently be confirmed.',
            ],
            'ups_battery' => [
                'DEGRADED' => 'Battery low/critical (debounced voltage warning), or the battery monitor returned an implausible reading - see the detail column. Warning only: nothing shuts down automatically. Connect external power to the UPS HAT\'s USB-C input.',
                'UNAVAILABLE' => 'The UPS HAT\'s battery monitor (INA219, I2C 0x43) is not answering. The UPS may still be powering the Pi normally - this is the monitoring path, not necessarily the power path. Suggested check: python3 /usr/local/bin/piratebox_ups.py, then docs/POWER-UPS-DESIGN.md §10.',
                'UNKNOWN' => 'No UPS data published - piratebox_ups.py is not installed into /usr/local/bin yet, or failed this cycle.',
            ],
            'time_confidence' => [
                'DEGRADED' => 'No hardware RTC and no confirmed recent time sync - displayed timestamps may be inaccurate after a cold boot with no network. Messages/logs still work correctly relative to each other within one boot.',
                'UNKNOWN' => 'Time-source status unavailable - see /utility/fieldtools/time/ for detail.',
            ],
            'rtc' => [
                'UNKNOWN' => 'Time-source status unavailable - RTC presence cannot currently be confirmed.',
            ],
            'connection_stats' => [
                'UNAVAILABLE' => 'Status helper snapshot unavailable - connection statistics are temporarily not updating.',
            ],
            'storage' => [
                'DEGRADED' => 'Free storage space is low (within 2x the reserved minimum - the same threshold the home page\'s own storage warning already uses). New uploads/messages/posts may soon be rejected to protect the device from filling completely. Suggested check: free up space, or see the admin maintenance page.',
                'UNKNOWN' => 'Free/total space could not be read - storage health cannot currently be confirmed.',
            ],
            'admin_panel' => [
                'DEGRADED' => 'No admin password has been set yet - this is the secure default, not a fault (/admin/ rejects every login attempt until one exists). To set one: sudo /usr/local/bin/setup_admin_password.sh (see README.md). Re-run the same command any time to change it.',
                'UNKNOWN' => 'Status helper snapshot unavailable - admin panel readiness cannot currently be confirmed (this does not affect whether /admin/ itself is reachable).',
            ],
            'oled' => [
                'UNAVAILABLE' => 'piratebox-oled.service is not running - the physical status display (if connected) is dark. This never affects Core (AP/site keep working normally). Suggested check: systemctl status piratebox-oled.',
                'UNKNOWN' => 'Status helper snapshot unavailable - OLED service state cannot currently be confirmed.',
            ],
            'esp32_supervisor' => [
                'DEGRADED' => 'The ESP32 supervisor is connected but its heartbeat has gone stale - it may be about to disconnect. Suggested check: journalctl -u piratebox-esp32-supervisor.',
                'UNAVAILABLE' => 'The ESP32 supervisor is not connected. All sensors behind it (ambient light, enclosure climate, DS18B20 probes) are unavailable until it reconnects - this never affects Core. Suggested check: systemctl status piratebox-esp32-supervisor, and that the board is powered/plugged in.',
                'UNKNOWN' => 'No supervisor export has been read yet - see tools/diagnose_esp32_supervisor.py for a full picture.',
            ],
            'ambient_light' => [
                'DEGRADED' => 'The BH1750 sensor is reachable but its last reading was not ok (see /utility/environment/ for detail).',
                'UNAVAILABLE' => 'Unavailable because the ESP32 supervisor itself is unavailable - see that row above, not a separate fault.',
                'UNKNOWN' => 'Sensor reading not present in the current export cycle - see /utility/environment/.',
            ],
            'enclosure_climate' => [
                'DEGRADED' => 'A chip answers at the BME280 address but its reading is not usable - see the error in the detail column ("wrong_chip" means the module is really a BMP280, which has no humidity sensor).',
                'UNAVAILABLE' => 'This device has a BME280, but it has not answered since the ESP32 started, or the ESP32 supervisor itself is unavailable. It is looked for again every 30 seconds. Suggested check: its I2C wiring (SDO to GND, CSB to 3.3V) - see docs/ESP32-SUPERVISOR-DESIGN.md.',
                'UNKNOWN' => 'Sensor reading not present in the current export cycle.',
            ],
            'gnss_receiver' => [
                'DEGRADED' => 'The receiver has stopped talking, or sends data that cannot be read. (Searching without a fix is not a fault and shows as AVAILABLE.) Suggested check: its power and the green wire to GPIO1 - see docs/GNSS-DESIGN.md.',
                'UNAVAILABLE' => 'This device has a GNSS receiver, but it has not been heard since the ESP32 started, or the ESP32 supervisor itself is unavailable.',
                'UNKNOWN' => 'Receiver status not present in the current export cycle.',
            ],
            'ds18b20_probes' => [
                'DEGRADED' => 'One or more commissioned probes are missing or failing this cycle (see the detail column) - this is a sensor-health signal only, no physical role is assigned to any probe yet.',
                'UNAVAILABLE' => 'None of the commissioned probes is connected (expected while they are unplugged on purpose), or the ESP32 supervisor itself is unavailable - see tools/ds18b20_commission.py for detail.',
                'UNKNOWN' => 'Sensor reading not present in the current export cycle.',
            ],
        ];

        return $messages[$id][$state] ?? null;
    }
}
