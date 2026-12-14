<?php

declare(strict_types=1);

// Homepage entry point for Mesh Communications (2026-12-13,
// docs/MESH-DESIGN.md §22). A compact, fully clickable card beside the Live
// Display card - discoverability, not a dashboard. Rendered once per page
// load from the daemon's already policy-filtered public status; no polling,
// no private.json, no node names, IDs, positions or message text.
//
// Shown: a connection line (listening / connecting / radio offline / not
// available) and, only when the operator allows public statistics, one
// anonymous count: different nodes heard in the last hour (the same figure
// /mesh/ shows visitors). "Receive-only" is stated while website
// transmission is off, so nothing implies visitors can send.

require_once __DIR__ . '/i18n.php';

if (!function_exists('piratebox_mesh_home_summary')) {
    /**
     * Reduce public status + policy to what the card may show. Pure, so it
     * is tested without a daemon. Returns null when the mesh feature is not
     * installed at all (no card).
     */
    function piratebox_mesh_home_summary(array $st, array $policy): ?array
    {
        if (empty($st['installed'])) {
            return null;
        }
        $conn = empty($st['running']) ? 'not_running' : (string) ($st['connection']['state'] ?? 'not_running');
        $state = match ($conn) {
            'connected' => 'listening',
            'connecting', 'identifying' => 'connecting',
            'disconnected', 'no_radio' => 'offline',
            default => 'unavailable',
        };
        $heard = null;
        if ($state === 'listening' && !empty($policy['show_stats_public'])) {
            $c = $st['combined']['heard_1h'] ?? ($st['activity']['heard_1h'] ?? null);
            if (is_int($c) && $c >= 0) {
                $heard = $c;
            }
        }
        return [
            'state' => $state,
            'heard_1h' => $heard,
            // Fail safe: only an explicit true from the daemon drops "Receive-only".
            'receive_only' => ($st['web_tx_enabled'] ?? false) !== true,
        ];
    }

    function piratebox_render_mesh_card(array $sum): string
    {
        $state = in_array($sum['state'] ?? null, ['listening', 'connecting', 'offline', 'unavailable'], true)
            ? $sum['state'] : 'unavailable';
        $status = piratebox_t('home.mesh.state.' . $state);
        if ($state === 'listening' && isset($sum['heard_1h']) && is_int($sum['heard_1h'])) {
            $status .= ' · ' . sprintf(piratebox_t($sum['heard_1h'] === 1 ? 'home.mesh.heard_one' : 'home.mesh.heard'), $sum['heard_1h']);
        }
        $meta = piratebox_t(($sum['receive_only'] ?? true) ? 'home.mesh.meta_rx' : 'home.mesh.meta');
        $tone = ['listening' => 'ok', 'connecting' => 'warn', 'offline' => 'muted', 'unavailable' => 'muted'][$state];
        // Antenna with radiating arcs; decorative.
        $icon = '<svg class="home-display-icon" viewBox="0 0 48 40" aria-hidden="true" focusable="false">'
            . '<path d="M24 16v22M18 38h12" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/>'
            . '<circle cx="24" cy="13" r="3" fill="currentColor"/>'
            . '<path d="M16.5 20.5a10.5 10.5 0 0 1 0-15M31.5 5.5a10.5 10.5 0 0 1 0 15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>'
            . '<path d="M10.5 26a18 18 0 0 1 0-26M37.5 0a18 18 0 0 1 0 26" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" opacity=".6"/>'
            . '</svg>';
        return '<a class="home-display-card home-mesh-card" href="/mesh/">' . $icon
            . '<span class="home-display-text">'
            . '<span class="home-display-title">' . htmlspecialchars(piratebox_t('home.mesh.title')) . '</span>'
            . '<span class="home-display-desc">' . htmlspecialchars(piratebox_t('home.mesh.desc')) . '</span>'
            . '<span class="home-mesh-status home-mesh-' . $tone . '"><span class="home-mesh-dot" aria-hidden="true"></span>'
            . htmlspecialchars($status) . '</span>'
            . '<span class="home-display-meta">' . htmlspecialchars($meta) . '</span>'
            . '</span>'
            . '<span class="home-display-go">' . htmlspecialchars(piratebox_t('home.display.open')) . '</span>'
            . '</a>';
    }
}
