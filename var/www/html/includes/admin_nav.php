<?php
// The one list of admin areas (docs/READABILITY.md section 4), shown in the
// page itself - never hidden behind a menu button - so every admin page can
// be reached from a phone without scripts. The admin home shows it as a
// list with a line on each area; every subpage offers the same list in an
// "All admin areas" disclosure next to its breadcrumb.

if (!function_exists('piratebox_admin_areas')) {
    /** [href, label, what it is for] in the order the admin home shows them. */
    function piratebox_admin_areas(): array
    {
        return [
            ['/admin/', 'Admin home', 'status, power, storage, maintenance'],
            ['/admin/mode.php', 'Normal / Emergency Mode', 'see and switch, saved across restarts'],
            ['/admin/community.php', 'Community moderation', 'hide, restore or delete single messages, posts and files'],
            ['/admin/fieldsync.php', 'FieldSync', 'news, weather and alerts downloads'],
            ['/admin/mesh.php', 'Mesh', 'radios, channels, visibility'],
            ['/admin/gnss.php', 'GNSS', 'position, privacy'],
            ['/admin/clock.php', 'Clock', 'time sources, RTC'],
            ['/admin/oled.php', 'OLED', 'presentation, preview, gallery'],
            ['/admin/lcd.php', 'LCD', 'optional 20x4 display, preview'],
            ['/admin/panel.php', 'Touch panel', 'keys and menus, lock, preview, labels'],
            ['/admin/local-info.php', 'Local Information', 'regional pack, edits, import/export'],
            ['/admin/uplink.php', 'Wi-Fi uplink', 'optional'],
        ];
    }

    /** The list itself; $current (a path from the list) is marked as the page you are on. */
    function piratebox_admin_areas_html(string $current = '', bool $withHome = true): string
    {
        $h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
        $out = '<ul class="admin-areas-list">';
        foreach (piratebox_admin_areas() as [$href, $label, $what]) {
            if (!$withHome && $href === '/admin/') {
                continue;
            }
            $cur = $href === $current ? ' aria-current="page"' : '';
            $out .= '<li><a href="' . $h($href) . '"' . $cur . '>' . $h($label) . '</a> <span class="admin-areas-what">' . $h($what) . '</span></li>';
        }
        return $out . '</ul>';
    }

    /** For subpages: a disclosure that opens the full list (works without scripts). */
    function piratebox_admin_jump(string $current): string
    {
        return '<details class="admin-jump"><summary>All admin areas</summary><nav aria-label="Admin areas">'
            . piratebox_admin_areas_html($current) . '</nav></details>';
    }
}
