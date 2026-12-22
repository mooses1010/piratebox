<?php
declare(strict_types=1);

/**
 * Local Information regional packs (2026-12-06, docs/LOCAL-INFO-DESIGN.md).
 *
 * A *pack* is one JSON file describing a region (schema
 * "piratebox-local-pack" v2): categories plus a flat list of entries, each
 * with its own source, verification date and confidence. The PirateBox
 * shows one *active* pack at a time.
 *
 *   data/utility/local/packs/<id>.json        shipped packs (in git, deployed)
 *   data/utility/local/state/                  runtime, written by admin PHP
 *       selection.json                         {"active": "<pack id>"}
 *       imported/<id>.json                     packs imported by the operator
 *       edits/<id>.json                        operator edits to a pack:
 *           {"entries": {"<entry id>": {...changed fields} | {"_deleted": true}},
 *            "added":   [ {full entry}, ... ]}
 *
 * state/ is not in git and the deploy rsync has no --delete, so operator
 * edits and imports survive deploys; a shipped pack update never overwrites
 * an edit (edits are an overlay applied at read time, per entry and field).
 *
 * Privacy: packs describe a region (public facilities, a city-level map
 * centre). Nothing here reads PirateBox's own location, trusted networks or
 * FieldSync configuration, and the active pack is never chosen automatically
 * (no IP geolocation). Travel Mode hides everything except entries marked
 * "universal" (911, 988, Poison Control...).
 */

require_once __DIR__ . '/travel_mode.php';

const PIRATEBOX_LOCAL_SCHEMA = 'piratebox-local-pack';
const PIRATEBOX_LOCAL_MAX_BYTES = 2 * 1024 * 1024;
const PIRATEBOX_LOCAL_MAX_ENTRIES = 3000;
const PIRATEBOX_LOCAL_DEFAULT = 'us-or-portland-metro';

function piratebox_local_dir(): string
{
    return dirname(__DIR__) . '/data/utility/local';
}

function piratebox_local_state_dir(?string $base = null): string
{
    return ($base ?? piratebox_local_dir()) . '/state';
}

function piratebox_local_read_json(string $path): ?array
{
    if (!is_file($path) || filesize($path) > PIRATEBOX_LOCAL_MAX_BYTES) return null;
    $raw = @file_get_contents($path);
    if ($raw === false) return null;
    $d = json_decode($raw, true);
    return is_array($d) ? $d : null;
}

/** Atomic JSON write (temp file + rename) so a power cut never leaves half a file. */
function piratebox_local_write_json(string $path, array $data): bool
{
    $dir = dirname($path);
    if (!is_dir($dir) && !@mkdir($dir, 0775, true) && !is_dir($dir)) return false;
    $tmp = $path . '.tmp-' . getmypid();
    $json = json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    if ($json === false || @file_put_contents($tmp, $json . "\n", LOCK_EX) === false) return false;
    return @rename($tmp, $path);
}

function piratebox_local_valid_id(string $id): bool
{
    return (bool) preg_match('/^[a-z0-9][a-z0-9._-]{1,79}$/', $id);
}

/** All available packs: id => [name, region_label, origin (shipped|imported), path, entries, verified]. */
function piratebox_local_packs(?string $base = null): array
{
    $base = $base ?? piratebox_local_dir();
    $out = [];
    foreach (['shipped' => $base . '/packs', 'imported' => piratebox_local_state_dir($base) . '/imported'] as $origin => $dir) {
        foreach (glob($dir . '/*.json') ?: [] as $f) {
            $p = piratebox_local_read_json($f);
            if (!$p || ($p['schema'] ?? '') !== PIRATEBOX_LOCAL_SCHEMA) continue;
            $id = (string) ($p['id'] ?? '');
            if (!piratebox_local_valid_id($id) || basename($f, '.json') !== $id || isset($out[$id])) continue;
            $out[$id] = ['id' => $id, 'name' => (string) ($p['name'] ?? $id), 'region_label' => (string) ($p['region_label'] ?? ''),
                'origin' => $origin, 'path' => $f, 'entries' => is_array($p['entries'] ?? null) ? count($p['entries']) : 0,
                'verified' => (string) ($p['verified'] ?? '')];
        }
    }
    return $out;
}

function piratebox_local_active_id(?string $base = null): ?string
{
    $packs = piratebox_local_packs($base);
    $sel = piratebox_local_read_json(piratebox_local_state_dir($base) . '/selection.json');
    $id = is_array($sel) ? (string) ($sel['active'] ?? '') : '';
    if ($id !== '' && isset($packs[$id])) return $id;
    if (isset($packs[PIRATEBOX_LOCAL_DEFAULT])) return PIRATEBOX_LOCAL_DEFAULT;
    return $packs ? (string) array_key_first($packs) : null;
}

// ------------------------------------------------------------------ validation

const PIRATEBOX_LOCAL_STATUSES = ['static', 'event-activated', 'seasonal'];
const PIRATEBOX_LOCAL_CONFIDENCE = ['high', 'medium', 'low'];
const PIRATEBOX_LOCAL_PHONE_TYPES = ['emergency', 'non-emergency', '24h', 'info'];

function piratebox_local_str($v, int $max): ?string
{
    if (!is_string($v) && !is_int($v) && !is_float($v)) return null;
    $s = trim(preg_replace('/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/u', '', (string) $v) ?? '');
    if ($s === '') return null;
    return mb_substr($s, 0, $max);
}

/** http(s) links, or site-relative links ("/utility/radio/#frs"). Nothing else (no javascript:, data:, tel: here). */
function piratebox_local_url($v): ?string
{
    $s = piratebox_local_str($v, 500);
    if ($s === null) return null;
    if (preg_match('~^https?://[^\s"<>]+$~i', $s)) return $s;
    if (preg_match('~^/(?!/)[^\s"<>]*$~', $s)) return $s;
    return null;
}

function piratebox_local_phone_number($v): ?string
{
    $s = piratebox_local_str($v, 30);
    return ($s !== null && preg_match('/^\+?\(?[0-9][0-9 ().\-]{1,28}$/', $s)) ? $s : null;
}

function piratebox_local_num($v, float $min, float $max): ?float
{
    if (!is_int($v) && !is_float($v) && !(is_string($v) && is_numeric($v))) return null;
    $f = (float) $v;
    return ($f >= $min && $f <= $max) ? $f : null;
}

/**
 * Normalise one entry: keep only known fields with safe types and bounded
 * sizes. Returns [entry|null, errors[]]. Unknown fields are dropped (not an
 * error) so a newer pack still imports.
 */
function piratebox_local_clean_entry($e, array $categories): array
{
    $err = [];
    if (!is_array($e)) return [null, ['entry is not an object']];
    $id = piratebox_local_str($e['id'] ?? null, 80);
    if ($id === null || !preg_match('/^[a-z0-9][a-z0-9._-]{0,79}$/', $id)) return [null, ['entry has a missing or invalid id']];
    $cat = (string) ($e['category'] ?? '');
    if (!in_array($cat, $categories, true)) $err[] = "$id: unknown category '" . mb_substr($cat, 0, 40) . "'";
    $title = piratebox_local_str($e['title'] ?? null, 200);
    if ($title === null) $err[] = "$id: missing title";
    if ($err) return [null, $err];
    $o = ['id' => $id, 'category' => $cat, 'title' => $title];
    foreach (['summary' => 600, 'details' => 4000, 'address' => 300, 'area' => 300, 'hours' => 300, 'source' => 300,
              'verified' => 20, 'coord_source' => 300, 'email' => 120, 'kind' => 30] as $k => $max) {
        $v = piratebox_local_str($e[$k] ?? null, $max);
        if ($v !== null) $o[$k] = $v;
    }
    if (isset($o['verified']) && !preg_match('/^\d{4}-\d{2}(-\d{2})?$/', $o['verified'])) { $err[] = "$id: verified must be YYYY-MM-DD"; unset($o['verified']); }
    if (isset($o['email']) && !filter_var($o['email'], FILTER_VALIDATE_EMAIL)) unset($o['email']);
    $su = piratebox_local_url($e['source_url'] ?? null);
    if ($su !== null) $o['source_url'] = $su;
    $o['status'] = in_array($e['status'] ?? 'static', PIRATEBOX_LOCAL_STATUSES, true) ? ($e['status'] ?? 'static') : 'static';
    $o['confidence'] = in_array($e['confidence'] ?? 'medium', PIRATEBOX_LOCAL_CONFIDENCE, true) ? ($e['confidence'] ?? 'medium') : 'medium';
    foreach (['essential', 'universal'] as $k) if (!empty($e[$k])) $o[$k] = true;
    $phones = [];
    foreach (array_slice(is_array($e['phones'] ?? null) ? $e['phones'] : [], 0, 12) as $p) {
        if (!is_array($p)) continue;
        $n = piratebox_local_phone_number($p['number'] ?? null);
        if ($n === null) { $err[] = "$id: skipped an invalid phone number"; continue; }
        $q = ['label' => piratebox_local_str($p['label'] ?? null, 120) ?? 'Phone', 'number' => $n,
              'type' => in_array($p['type'] ?? 'info', PIRATEBOX_LOCAL_PHONE_TYPES, true) ? ($p['type'] ?? 'info') : 'info'];
        $note = piratebox_local_str($p['note'] ?? null, 120);
        if ($note !== null) $q['note'] = $note;
        $phones[] = $q;
    }
    if ($phones) $o['phones'] = $phones;
    $links = [];
    foreach (array_slice(is_array($e['links'] ?? null) ? $e['links'] : [], 0, 8) as $l) {
        if (!is_array($l)) continue;
        $u = piratebox_local_url($l['url'] ?? null);
        if ($u === null) continue;
        $links[] = ['label' => piratebox_local_str($l['label'] ?? null, 120) ?? $u, 'url' => $u];
    }
    if ($links) $o['links'] = $links;
    $lat = piratebox_local_num($e['lat'] ?? null, -90, 90);
    $lon = piratebox_local_num($e['lon'] ?? null, -180, 180);
    if ($lat !== null && $lon !== null) { $o['lat'] = round($lat, 5); $o['lon'] = round($lon, 5); }
    $tags = [];
    foreach (array_slice(is_array($e['tags'] ?? null) ? $e['tags'] : [], 0, 20) as $t) {
        $t = piratebox_local_str($t, 40);
        if ($t !== null) $tags[] = $t;
    }
    if ($tags) $o['tags'] = $tags;
    if (is_array($e['guide'] ?? null)) {
        $g = [];
        foreach (['before', 'during', 'after'] as $k) {
            $items = [];
            foreach (array_slice(is_array($e['guide'][$k] ?? null) ? $e['guide'][$k] : [], 0, 15) as $it) {
                $it = piratebox_local_str($it, 600);
                if ($it !== null) $items[] = $it;
            }
            if ($items) $g[$k] = $items;
        }
        if ($g) $o['guide'] = $g;
    }
    if (is_array($e['radio'] ?? null)) {
        $r = $e['radio']; $rr = [];
        foreach (['service' => 60, 'mode' => 40, 'callsign' => 20, 'transmitter' => 120, 'sponsor' => 60, 'nearest_city' => 80,
                  'arrl_code' => 60, 'licence' => 160, 'tone' => 80, 'offset' => 20] as $k => $max) {
            $v = piratebox_local_str($r[$k] ?? null, $max);
            if ($v !== null) $rr[$k] = $v;
        }
        foreach (['listen_mhz', 'transmit_mhz'] as $k) {
            $v = piratebox_local_num($r[$k] ?? null, 0.001, 300000);
            if ($v !== null) $rr[$k] = $v;
        }
        $pw = piratebox_local_num($r['power_w'] ?? null, 0, 10000000);
        if ($pw !== null) $rr['power_w'] = (int) $pw;
        $rr['receive_only'] = !empty($r['receive_only']);
        $o['radio'] = $rr;
    }
    if (!empty($e['local_edit'])) $o['local_edit'] = true;
    return [$o, $err];
}

/**
 * Validate a whole pack. Returns ['ok' => bool, 'errors' => [...], 'warnings' => [...], 'pack' => normalised|null].
 * Fatal problems (wrong schema, bad id, no categories, too big) make ok=false;
 * individual bad entries are dropped with a warning.
 */
function piratebox_local_validate($pack): array
{
    $errors = []; $warn = [];
    if (!is_array($pack)) return ['ok' => false, 'errors' => ['Not a JSON object.'], 'warnings' => [], 'pack' => null];
    if (($pack['schema'] ?? '') !== PIRATEBOX_LOCAL_SCHEMA) $errors[] = 'schema must be "' . PIRATEBOX_LOCAL_SCHEMA . '".';
    if ((int) ($pack['schema_version'] ?? 0) !== 2) $errors[] = 'schema_version must be 2.';
    $id = (string) ($pack['id'] ?? '');
    if (!piratebox_local_valid_id($id)) $errors[] = 'id must be 2-80 characters: lowercase letters, digits, dot, dash, underscore.';
    $name = piratebox_local_str($pack['name'] ?? null, 160);
    if ($name === null) $errors[] = 'name is required.';
    $cats = [];
    foreach (is_array($pack['categories'] ?? null) ? array_slice($pack['categories'], 0, 30) : [] as $c) {
        $cid = is_array($c) ? (string) ($c['id'] ?? '') : '';
        if (!preg_match('/^[a-z][a-z0-9-]{1,30}$/', $cid) || isset($cats[$cid])) { $warn[] = 'skipped an invalid or duplicate category'; continue; }
        $cats[$cid] = ['id' => $cid, 'title' => piratebox_local_str($c['title'] ?? null, 80) ?? $cid, 'summary' => piratebox_local_str($c['summary'] ?? null, 300) ?? ''];
    }
    if (!$cats) $errors[] = 'at least one category is required.';
    $rawEntries = is_array($pack['entries'] ?? null) ? $pack['entries'] : [];
    if (count($rawEntries) > PIRATEBOX_LOCAL_MAX_ENTRIES) $errors[] = 'too many entries (max ' . PIRATEBOX_LOCAL_MAX_ENTRIES . ').';
    if ($errors) return ['ok' => false, 'errors' => $errors, 'warnings' => $warn, 'pack' => null];
    $entries = []; $seen = [];
    foreach ($rawEntries as $e) {
        [$c, $err] = piratebox_local_clean_entry($e, array_keys($cats));
        foreach ($err as $x) $warn[] = $x;
        if (!$c) continue;
        if (isset($seen[$c['id']])) { $warn[] = $c['id'] . ': duplicate id skipped'; continue; }
        $seen[$c['id']] = true;
        $entries[] = $c;
    }
    $out = ['schema' => PIRATEBOX_LOCAL_SCHEMA, 'schema_version' => 2, 'id' => $id, 'name' => $name,
        'region_label' => piratebox_local_str($pack['region_label'] ?? null, 200) ?? $name,
        'coverage' => array_values(array_filter(array_map(static fn($v) => piratebox_local_str($v, 120), is_array($pack['coverage'] ?? null) ? array_slice($pack['coverage'], 0, 20) : []))),
        'timezone' => piratebox_local_str($pack['timezone'] ?? null, 60) ?? '',
        'verified' => piratebox_local_str($pack['verified'] ?? null, 20) ?? '',
        'version' => (int) ($pack['version'] ?? 1),
        'notes' => piratebox_local_str($pack['notes'] ?? null, 2000) ?? '',
        'licence' => piratebox_local_str($pack['licence'] ?? null, 1000) ?? '',
        'categories' => array_values($cats), 'entries' => $entries];
    $m = is_array($pack['map'] ?? null) ? $pack['map'] : [];
    $mlat = piratebox_local_num($m['center']['lat'] ?? null, -90, 90);
    $mlon = piratebox_local_num($m['center']['lon'] ?? null, -180, 180);
    if ($mlat !== null && $mlon !== null) {
        $out['map'] = ['center' => ['lat' => $mlat, 'lon' => $mlon], 'span_deg' => piratebox_local_num($m['span_deg'] ?? 1.5, 0.05, 60) ?? 1.5,
            'note' => piratebox_local_str($m['note'] ?? null, 200) ?? ''];
    }
    return ['ok' => true, 'errors' => [], 'warnings' => array_slice($warn, 0, 50), 'pack' => $out];
}

// ------------------------------------------------------------------ edits overlay

function piratebox_local_edits_path(string $id, ?string $base = null): string
{
    return piratebox_local_state_dir($base) . '/edits/' . $id . '.json';
}

function piratebox_local_edits(string $id, ?string $base = null): array
{
    $d = piratebox_local_read_json(piratebox_local_edits_path($id, $base)) ?? [];
    return ['entries' => is_array($d['entries'] ?? null) ? $d['entries'] : [], 'added' => is_array($d['added'] ?? null) ? $d['added'] : []];
}

/** Apply the operator's edits to a validated pack. Edited/added entries get local_edit=true. */
function piratebox_local_apply_edits(array $pack, array $edits): array
{
    $cats = array_column($pack['categories'], 'id');
    $out = [];
    foreach ($pack['entries'] as $e) {
        $ch = $edits['entries'][$e['id']] ?? null;
        if (is_array($ch) && !empty($ch['_deleted'])) continue;
        if (is_array($ch) && $ch) {
            [$c] = piratebox_local_clean_entry(array_merge($e, $ch, ['id' => $e['id'], 'local_edit' => true]), $cats);
            if ($c) $e = $c;
        }
        $out[] = $e;
    }
    $ids = array_flip(array_column($out, 'id'));
    foreach ($edits['added'] as $a) {
        [$c] = piratebox_local_clean_entry(is_array($a) ? $a + ['local_edit' => true] : null, $cats);
        if ($c && !isset($ids[$c['id']])) { $c['local_edit'] = true; $out[] = $c; $ids[$c['id']] = true; }
    }
    $pack['entries'] = $out;
    return $pack;
}

/**
 * The pack visitors see: active pack + operator edits, filtered for Travel
 * Mode. Returns null when no valid pack exists.
 */
function piratebox_local_load(?string $id = null, ?string $base = null, ?bool $travel = null, bool $withEdits = true): ?array
{
    $packs = piratebox_local_packs($base);
    $id = $id ?? piratebox_local_active_id($base);
    if ($id === null || !isset($packs[$id])) return null;
    $v = piratebox_local_validate(piratebox_local_read_json($packs[$id]['path']));
    if (!$v['ok']) return null;
    $pack = $v['pack'];
    $pack['origin'] = $packs[$id]['origin'];
    if ($withEdits) $pack = piratebox_local_apply_edits($pack, piratebox_local_edits($id, $base));
    $travel = $travel ?? piratebox_get_travel_mode();
    if ($travel) {
        // Nationwide entries only, and nothing that names the home area
        // (2026-12-21, docs/TRAVEL-MODE-DESIGN.md): not the pack's own name,
        // region or coverage, nor an entry's address, area, coordinates or
        // the local office it was sourced from.
        // Place names come from the pack itself (its region label and
        // coverage, split at separators), longest first, so a nationwide
        // entry titled "<State> Poison Center" shows as "Poison Center".
        $places = [];
        foreach (array_merge([(string) ($pack['region_label'] ?? '')], (array) ($pack['coverage'] ?? [])) as $line) {
            foreach (preg_split('/\s*[·,;\/&()]\s*|\s+-\s+/u', (string) $line) as $part) {
                $part = trim($part);
                if (mb_strlen($part) >= 4) $places[$part] = true;
            }
        }
        $places = array_keys($places);
        usort($places, static fn($a, $b) => mb_strlen($b) <=> mb_strlen($a));
        $scrub = static function (string $t) use ($places): string {
            foreach ($places as $pl) {
                $t = preg_replace('/\b' . preg_quote($pl, '/') . '\b\s*/iu', '', $t);
            }
            return trim(preg_replace('/\s{2,}/', ' ', $t));
        };
        $pack['entries'] = array_values(array_map(static function (array $e) use ($scrub): array {
            unset($e['address'], $e['area'], $e['lat'], $e['lon'], $e['coord_source'], $e['source'], $e['source_url'], $e['note'], $e['details']);
            foreach (['title', 'summary'] as $k) {
                if (is_string($e[$k] ?? null)) $e[$k] = $scrub($e[$k]);
            }
            foreach (($e['phones'] ?? []) as $i => $ph) {
                if (is_string($ph['label'] ?? null)) $e['phones'][$i]['label'] = $scrub($ph['label']);
            }
            if (is_array($e['tags'] ?? null)) $e['tags'] = array_values(array_filter(array_map($scrub, $e['tags']), 'strlen'));
            return $e;
        }, array_filter($pack['entries'], static fn($e) => !empty($e['universal']))));
        $pack['travel_mode'] = true;
        $pack['name'] = 'Nationwide numbers';
        $pack['id'] = 'travel';
        $pack['region_label'] = 'Travel Mode: regional information hidden';
        $pack['coverage'] = [];
        $pack['notes'] = 'Travel Mode is on, so only nationwide numbers are shown.';
        unset($pack['map'], $pack['center'], $pack['lat'], $pack['lon'], $pack['span_deg']);
    }
    return $pack;
}

// ------------------------------------------------------------------ helpers for pages and exports

function piratebox_local_tel(string $number): string
{
    return 'tel:' . preg_replace('/[^0-9+]/', '', $number);
}

function piratebox_local_freq(float $mhz): string
{
    return rtrim(rtrim(number_format($mhz, 4, '.', ''), '0'), '.');
}

/** Entries grouped by category id, in pack category order; repeaters sorted by frequency. */
function piratebox_local_grouped(array $pack): array
{
    $g = [];
    foreach ($pack['categories'] as $c) $g[$c['id']] = [];
    foreach ($pack['entries'] as $e) $g[$e['category']][] = $e;
    return $g;
}

/** A plain-text search blob for one entry (lowercase). */
function piratebox_local_search_blob(array $e): string
{
    $parts = [$e['title'], $e['summary'] ?? '', $e['details'] ?? '', $e['address'] ?? '', $e['area'] ?? '', implode(' ', $e['tags'] ?? [])];
    foreach ($e['phones'] ?? [] as $p) { $parts[] = $p['label']; $parts[] = $p['number']; $parts[] = preg_replace('/\D/', '', $p['number']); }
    if (!empty($e['radio'])) {
        foreach (['callsign', 'service', 'nearest_city', 'transmitter'] as $k) $parts[] = $e['radio'][$k] ?? '';
        if (isset($e['radio']['listen_mhz'])) $parts[] = piratebox_local_freq((float) $e['radio']['listen_mhz']);
    }
    foreach ($e['guide'] ?? [] as $items) $parts[] = implode(' ', $items);
    return mb_strtolower(implode(' ', $parts));
}

/** Pick entries for an export/sheet selector. */
function piratebox_local_select(array $pack, string $sheet, string $arg = ''): array
{
    $E = $pack['entries'];
    switch ($sheet) {
        case 'essential': return array_values(array_filter($E, static fn($e) => !empty($e['essential']) || !empty($e['universal']) && !empty($e['phones'])));
        case 'radio': return array_values(array_filter($E, static fn($e) => $e['category'] === 'radio'));
        case 'category': return array_values(array_filter($E, static fn($e) => $e['category'] === $arg));
        case 'entry': return array_values(array_filter($E, static fn($e) => $e['id'] === $arg));
        default: return $E;
    }
}

/** Flatten entries to CSV rows (header first). */
function piratebox_local_csv_rows(array $entries): array
{
    $rows = [['id', 'category', 'title', 'summary', 'phones', 'address', 'lat', 'lon', 'area', 'status',
        'listen_mhz', 'transmit_mhz', 'offset', 'tone', 'callsign', 'source', 'source_url', 'verified', 'confidence']];
    foreach ($entries as $e) {
        $r = $e['radio'] ?? [];
        $rows[] = [$e['id'], $e['category'], $e['title'], $e['summary'] ?? '',
            implode('; ', array_map(static fn($p) => $p['label'] . ': ' . $p['number'], $e['phones'] ?? [])),
            $e['address'] ?? '', $e['lat'] ?? '', $e['lon'] ?? '', $e['area'] ?? '', $e['status'] ?? '',
            isset($r['listen_mhz']) ? piratebox_local_freq((float) $r['listen_mhz']) : '', isset($r['transmit_mhz']) ? piratebox_local_freq((float) $r['transmit_mhz']) : '',
            $r['offset'] ?? '', $r['tone'] ?? '', $r['callsign'] ?? '', $e['source'] ?? '', $e['source_url'] ?? '', $e['verified'] ?? '', $e['confidence'] ?? ''];
    }
    return $rows;
}

/** Amateur/other band name for a listen frequency (MHz), or ''. */
function piratebox_local_band(?float $mhz): string
{
    if ($mhz === null) return '';
    foreach ([[28, 29.7, '10 m'], [50, 54, '6 m'], [144, 148, '2 m'], [162.4, 162.55, 'NOAA WX'], [156, 162.1, 'Marine VHF'],
              [219, 225, '1.25 m'], [420, 450, '70 cm'], [462.5, 467.8, 'GMRS/FRS'], [902, 928, '33 cm'], [1240, 1300, '23 cm']] as [$lo, $hi, $n]) {
        if ($mhz >= $lo && $mhz <= $hi) return $n;
    }
    return '';
}

/**
 * Radio-programming CSV (2026-12-06): one row per entry with a frequency.
 * Unknown values are spelled out ("not listed") rather than left blank, so
 * an empty tone cell is never mistaken for "no tone needed".
 */
function piratebox_local_radio_csv_rows(array $entries): array
{
    $rows = [['band', 'listen_mhz', 'transmit_mhz', 'offset_mhz', 'tone', 'mode', 'callsign', 'name', 'nearest_city',
        'code_as_published', 'receive_only', 'licence', 'source', 'verified', 'confidence', 'id']];
    foreach ($entries as $e) {
        $r = $e['radio'] ?? [];
        if (!isset($r['listen_mhz'])) continue;
        $nl = 'not listed';
        $rows[] = [piratebox_local_band((float) $r['listen_mhz']) ?: 'other', piratebox_local_freq((float) $r['listen_mhz']),
            isset($r['transmit_mhz']) ? piratebox_local_freq((float) $r['transmit_mhz']) : (!empty($r['receive_only']) ? 'receive only' : $nl),
            ($r['offset'] ?? '') !== '' ? $r['offset'] : (!empty($r['receive_only']) ? 'n/a' : $nl),
            ($r['tone'] ?? '') !== '' ? $r['tone'] : (!empty($r['receive_only']) ? 'n/a' : $nl),
            ($r['mode'] ?? '') !== '' ? $r['mode'] : $nl, $r['callsign'] ?? '', $e['title'], $r['nearest_city'] ?? ($e['area'] ?? ''),
            $r['arrl_code'] ?? '', !empty($r['receive_only']) ? 'yes' : 'no', $r['licence'] ?? '',
            $e['source'] ?? '', $e['verified'] ?? '', $e['confidence'] ?? '', $e['id']];
    }
    return $rows;
}

/** CSV cell that cannot be interpreted as a spreadsheet formula. */
function piratebox_local_csv_cell($v): string
{
    $s = (string) $v;
    if ($s !== '' && strpbrk($s[0], "=+-@\t\r") !== false && !preg_match('/^-?[0-9.]+$/', $s)) $s = "'" . $s;
    return '"' . str_replace('"', '""', $s) . '"';
}

function piratebox_local_csv(array $entries, bool $radio = false): string
{
    $out = '';
    foreach (($radio ? piratebox_local_radio_csv_rows($entries) : piratebox_local_csv_rows($entries)) as $row) $out .= implode(',', array_map('piratebox_local_csv_cell', $row)) . "\r\n";
    return $out;
}

/**
 * Render entries as HTML (shared by the live page and the self-contained
 * export). $opts: offline (bool) - no links back into PirateBox pages,
 * map (bool) - show "on map" links.
 */
function piratebox_local_entry_html(array $e, array $opts = []): string
{
    $h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
    $offline = !empty($opts['offline']);
    $badges = '';
    if (($e['status'] ?? 'static') === 'event-activated') $badges .= '<span class="li-badge li-badge-event">Only when activated</span>';
    if (($e['status'] ?? 'static') === 'seasonal') $badges .= '<span class="li-badge li-badge-season">Seasonal</span>';
    if (!empty($e['local_edit'])) $badges .= '<span class="li-badge li-badge-edit">Edited on this PirateBox</span>';
    if (($e['confidence'] ?? '') === 'low') $badges .= '<span class="li-badge li-badge-low">Unconfirmed</span>';
    $o = '<article class="li-entry li-cat-' . $h($e['category']) . '" id="e-' . $h($e['id']) . '" data-cat="' . $h($e['category']) . '" data-search="' . $h(piratebox_local_search_blob($e)) . '"' . (!empty($e['essential']) ? ' data-essential=""' : '') . '>';
    $o .= '<h3 class="li-entry-title">' . $h($e['title']) . '</h3>' . ($badges ? '<p class="li-badges">' . $badges . '</p>' : '');
    if (!empty($e['summary'])) $o .= '<p class="li-summary">' . $h($e['summary']) . '</p>';
    if (!empty($e['phones'])) {
        $o .= '<ul class="li-phones">';
        foreach ($e['phones'] as $p) {
            $cls = 'li-phone li-phone-' . $h($p['type']);
            $tag = ['emergency' => 'Emergency', 'non-emergency' => 'Non-emergency', '24h' => '24 h'][$p['type']] ?? '';
            $o .= '<li><a class="' . $cls . '" href="' . $h(piratebox_local_tel($p['number'])) . '"><span class="li-phone-num">' . $h($p['number']) . '</span>'
                . '<span class="li-phone-label">' . $h($p['label']) . (isset($p['note']) ? ' (' . $h($p['note']) . ')' : '') . '</span>'
                . ($tag ? '<span class="li-phone-tag">' . $tag . '</span>' : '') . '</a></li>';
        }
        $o .= '</ul>';
    }
    $r = $e['radio'] ?? null;
    if ($r && isset($r['listen_mhz'])) {
        $f = piratebox_local_freq((float) $r['listen_mhz']);
        $o .= '<p class="li-radio"><span class="li-freq" data-copy="' . $h($f) . '">' . $h($f) . ' MHz</span>';
        if (!empty($r['offset'])) $o .= ' <span class="li-radio-fact">offset ' . $h($r['offset']) . ' MHz</span>';
        if (isset($r['transmit_mhz'])) $o .= ' <span class="li-radio-fact">input ' . $h(piratebox_local_freq((float) $r['transmit_mhz'])) . '</span>';
        $o .= ' <span class="li-radio-fact">tone ' . $h($r['tone'] ?? 'not listed') . '</span>';
        if (!empty($r['mode'])) $o .= ' <span class="li-radio-fact">' . $h($r['mode']) . '</span>';
        $o .= ' <span class="li-badge ' . (!empty($r['receive_only']) ? 'li-badge-rx">Receive only' : 'li-badge-tx">Licence needed to transmit') . '</span></p>';
    }
    $more = '';
    if (!empty($e['address'])) {
        $more .= '<p class="li-address"><span data-copy="' . $h($e['address']) . '">' . $h($e['address']) . '</span>';
        if (isset($e['lat'], $e['lon'])) {
            $more .= ' <a class="li-geo" href="geo:' . $e['lat'] . ',' . $e['lon'] . '?q=' . $e['lat'] . ',' . $e['lon'] . '(' . rawurlencode($e['title']) . ')">open in a map app</a>';
            if (!empty($opts['map'])) $more .= ' &middot; <a class="li-onmap" href="#map" data-focus="' . $h($e['id']) . '">show on map</a>';
        }
        $more .= '</p>';
    } elseif (isset($e['lat'], $e['lon']) && !empty($opts['map'])) {
        $more .= '<p class="li-address">' . $h(number_format((float) $e['lat'], 4) . ', ' . number_format((float) $e['lon'], 4)) . ' &middot; <a class="li-onmap" href="#map" data-focus="' . $h($e['id']) . '">show on map</a></p>';
    }
    if (!empty($e['email'])) $more .= '<p>Email: <span data-copy="' . $h($e['email']) . '">' . $h($e['email']) . '</span></p>';
    if (!empty($e['area'])) $more .= '<p class="li-area"><strong>Serves:</strong> ' . $h($e['area']) . '</p>';
    if (!empty($e['hours'])) $more .= '<p><strong>Hours:</strong> ' . $h($e['hours']) . '</p>';
    if (!empty($e['details'])) $more .= '<p>' . $h($e['details']) . '</p>';
    if ($r) {
        $facts = [];
        foreach (['callsign' => 'Callsign', 'transmitter' => 'Transmitter', 'sponsor' => 'Sponsor', 'nearest_city' => 'Nearest city', 'arrl_code' => 'ARRL code', 'licence' => 'Licence'] as $k => $lbl)
            if (!empty($r[$k])) $facts[] = '<dt>' . $lbl . '</dt><dd>' . $h($r[$k]) . '</dd>';
        if (isset($r['power_w'])) $facts[] = '<dt>Power</dt><dd>' . (int) $r['power_w'] . ' W</dd>';
        if ($facts) $more .= '<dl class="li-facts">' . implode('', $facts) . '</dl>';
    }
    foreach (['before' => 'Before', 'during' => 'During', 'after' => 'After'] as $k => $lbl) {
        if (empty($e['guide'][$k])) continue;
        $more .= '<h4>' . $lbl . '</h4><ul>' . implode('', array_map(static fn($i) => '<li>' . $h($i) . '</li>', $e['guide'][$k])) . '</ul>';
    }
    $links = [];
    foreach ($e['links'] ?? [] as $l) {
        if ($offline && str_starts_with($l['url'], '/')) continue;
        $ext = str_starts_with($l['url'], 'http');
        $links[] = '<a href="' . $h($l['url']) . '"' . ($ext ? ' rel="noopener noreferrer"' : '') . '>' . $h($l['label']) . '</a>' . ($ext ? ' <span class="muted">(needs internet)</span>' : '');
    }
    if ($links) $more .= '<p class="li-links">' . implode(' &middot; ', $links) . '</p>';
    $prov = [];
    if (!empty($e['source'])) {
        $prov[] = 'Source: ' . (!empty($e['source_url']) && str_starts_with($e['source_url'], 'http') ? '<a href="' . $h($e['source_url']) . '" rel="noopener noreferrer">' . $h($e['source']) . '</a>' : $h($e['source']));
    }
    if (!empty($e['verified'])) $prov[] = 'verified ' . $h($e['verified']);
    if (!empty($e['confidence'])) $prov[] = 'confidence ' . $h($e['confidence']);
    if (!empty($e['coord_source'])) $prov[] = 'map position: ' . $h($e['coord_source']);
    if ($prov) $more .= '<p class="li-prov">' . implode(' &middot; ', $prov) . '</p>';
    if (!$offline) $more .= '<p class="li-entry-tools"><a href="/utility/local/export.php?sheet=entry&amp;id=' . $h(rawurlencode($e['id'])) . '&amp;format=html">Save this entry</a></p>';
    if ($more !== '') $o .= '<details class="li-more"><summary>Details, source and verification</summary>' . $more . '</details>';
    return $o . '</article>';
}
