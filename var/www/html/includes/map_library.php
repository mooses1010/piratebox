<?php

declare(strict_types=1);

// Map Library (2026-12-04, docs/MAP-LIBRARY-DESIGN.md): an offline
// collection of existing map images - browse by region/place, search,
// view with zoom/pan, download. The catalog is data/utility/maps/
// library.json, written by tools/maplib/fetch.py; the images live under
// public/utility/maps/library/ (not in git - see the design doc for how
// they are rebuilt). Universal reference: not gated by Travel Mode.

const PIRATEBOX_MAPLIB_WEB = '/utility/maps/library';
// Where the image files live on disk (the web path's filesystem twin).
const PIRATEBOX_MAPLIB_DIR = __DIR__ . '/../public/utility/maps/library';

if (!function_exists('piratebox_maplib_catalog')) {
    function piratebox_maplib_catalog(?string $path = null): array
    {
        static $cache = [];
        $path = $path ?? __DIR__ . '/../data/utility/maps/library.json';
        if (isset($cache[$path])) {
            return $cache[$path];
        }
        $raw = @file_get_contents($path);
        $data = $raw === false ? null : json_decode($raw, true);
        if (!is_array($data) || !isset($data['maps']) || !is_array($data['maps'])) {
            $data = ['maps' => [], 'count' => 0, 'bytes' => 0];
        }
        $byId = [];
        foreach ($data['maps'] as $m) {
            if (is_array($m) && isset($m['id'], $m['file'], $m['title'])) {
                $byId[(string) $m['id']] = $m;
            }
        }
        $data['by_id'] = $byId;
        $data['maps'] = array_values($byId);
        return $cache[$path] = $data;
    }

    /** A query-string parameter as a string; arrays (?q[]=) and absence give ''. */
    function piratebox_maplib_param(string $name): string
    {
        $v = $_GET[$name] ?? '';
        return is_string($v) ? $v : '';
    }

    /** Browsing order of the top-level groups; unknown groups sort after, A-Z. */
    function piratebox_maplib_group_order(): array
    {
        return ['World', 'Historical', 'Oceans & Seas', 'Mountains, Rivers & Lakes',
            'Africa', 'Asia', 'Europe', 'Middle East', 'North America',
            'Central America & Caribbean', 'South America', 'Oceania', 'Polar Regions',
            'United States', 'Canada', 'Pacific Northwest'];
    }

    /** Places a group page should also point to (they live in another group). */
    function piratebox_maplib_related_places(string $group): array
    {
        $related = [
            'Pacific Northwest' => [['United States', 'Oregon'], ['United States', 'Washington'],
                ['United States', 'Idaho'], ['Canada', 'British Columbia']],
            'United States' => [['Pacific Northwest', 'Pacific Northwest']],
            'Canada' => [['Pacific Northwest', 'Pacific Northwest']],
        ];
        return $related[$group] ?? [];
    }

    function piratebox_maplib_kind_labels(): array
    {
        return [
            'political' => 'Political', 'physical' => 'Physical / relief', 'administrative' => 'Administrative',
            'regional' => 'Regional', 'city' => 'City', 'thematic' => 'Thematic', 'historical' => 'Historical',
            'reference' => 'Reference', 'time-zones' => 'Time zones', 'ocean' => 'Ocean', 'satellite' => 'Satellite',
            'rivers' => 'Rivers', 'lakes' => 'Lakes', 'mountains' => 'Mountains',
        ];
    }

    function piratebox_maplib_kind_label(string $kind): string
    {
        return piratebox_maplib_kind_labels()[$kind] ?? ucfirst(str_replace('-', ' ', $kind));
    }

    /** @return array<string, array{count:int, places:array<string,int>, thumb:?string}> */
    function piratebox_maplib_groups(array $maps): array
    {
        $groups = [];
        foreach ($maps as $m) {
            $g = (string) ($m['group'] ?? 'Other');
            $p = (string) ($m['place'] ?? $g);
            $groups[$g] ??= ['count' => 0, 'places' => [], 'thumb' => null, 'thumb_rank' => -1];
            $groups[$g]['count']++;
            $groups[$g]['places'][$p] = ($groups[$g]['places'][$p] ?? 0) + 1;
            // Cover image: prefer a political/physical map of the group itself.
            $rank = (($m['place'] ?? '') === $g || ($m['place_type'] ?? '') === 'world' ? 2 : 0)
                + (in_array($m['kind'] ?? '', ['political', 'physical', 'satellite'], true) ? 1 : 0);
            if ($rank > $groups[$g]['thumb_rank'] && !empty($m['thumb'])) {
                $groups[$g]['thumb'] = $m['thumb'];
                $groups[$g]['thumb_rank'] = $rank;
            }
        }
        $order = array_flip(piratebox_maplib_group_order());
        uksort($groups, static function ($a, $b) use ($order) {
            $oa = $order[$a] ?? 999;
            $ob = $order[$b] ?? 999;
            return $oa === $ob ? strcasecmp($a, $b) : $oa <=> $ob;
        });
        foreach ($groups as &$g) {
            ksort($g['places'], SORT_NATURAL | SORT_FLAG_CASE);
        }
        return $groups;
    }

    function piratebox_maplib_fold(string $s): string
    {
        $s = mb_strtolower($s, 'UTF-8');
        $t = @iconv('UTF-8', 'ASCII//TRANSLIT//IGNORE', $s);
        return $t === false ? $s : $t;
    }

    /**
     * Every word of the query must appear somewhere in the map's text.
     * Title/place hits rank above description-only hits.
     */
    function piratebox_maplib_search(array $maps, string $q, ?string $kind = null): array
    {
        $words = preg_split('/\s+/', trim(piratebox_maplib_fold($q))) ?: [];
        $words = array_values(array_filter($words, static fn($w) => $w !== ''));
        $hits = [];
        foreach ($maps as $m) {
            if ($kind !== null && $kind !== '' && ($m['kind'] ?? '') !== $kind) {
                continue;
            }
            if (!$words) {
                $hits[] = [0, $m];
                continue;
            }
            // search_head/search_body are pre-folded by tools/maplib/fetch.py;
            // fold here only for catalogs written without them.
            $head = $m['search_head'] ?? piratebox_maplib_fold(implode(' ', [$m['title'] ?? '', $m['place'] ?? '', $m['country'] ?? '',
                $m['group'] ?? '', piratebox_maplib_kind_label((string) ($m['kind'] ?? '')), (string) ($m['year'] ?? '')]));
            $body = $m['search_body'] ?? piratebox_maplib_fold(implode(' ', [$m['description'] ?? '', $m['section'] ?? '', $m['author'] ?? '']));
            $score = 0;
            foreach ($words as $w) {
                if (str_contains($head, $w)) {
                    $score += 3;
                } elseif (str_contains($body, $w)) {
                    $score += 1;
                } else {
                    continue 2;
                }
            }
            if (piratebox_maplib_fold((string) ($m['place'] ?? '')) === implode(' ', $words)) {
                $score += 5;
            }
            $hits[] = [$score, $m];
        }
        usort($hits, static fn($a, $b) => $b[0] <=> $a[0]
            ?: strcasecmp((string) $a[1]['place'], (string) $b[1]['place'])
            ?: strcasecmp((string) $a[1]['title'], (string) $b[1]['title']));
        return array_map(static fn($h) => $h[1], $hits);
    }

    function piratebox_maplib_url(string $rel): string
    {
        // Catalog paths are relative ("files/x.jpg"); refuse anything else.
        if (!preg_match('#^(files|orig|thumbs)/[A-Za-z0-9_-][A-Za-z0-9._-]*\z#', $rel)) {
            return '';
        }
        return PIRATEBOX_MAPLIB_WEB . '/' . $rel;
    }

    /**
     * Is a catalog file actually on this box? Images are not in git and
     * a copy can be partial (interrupted rebuild, card swap), so pages
     * check before linking rather than showing a broken image.
     */
    function piratebox_maplib_has(string $rel, ?string $dir = null): bool
    {
        if (piratebox_maplib_url($rel) === '') {
            return false;
        }
        $path = ($dir ?? PIRATEBOX_MAPLIB_DIR) . '/' . $rel;
        return is_file($path) && filesize($path) > 0;
    }

    function piratebox_maplib_bytes(int $b): string
    {
        if ($b >= 1073741824) return number_format($b / 1073741824, 1) . ' GB';
        if ($b >= 1048576) return number_format($b / 1048576, 1) . ' MB';
        return max(1, (int) round($b / 1024)) . ' KB';
    }

    function piratebox_maplib_download_name(array $m, string $rel): string
    {
        $ext = strtolower(pathinfo($rel, PATHINFO_EXTENSION));
        $base = preg_replace('/[^A-Za-z0-9]+/', '-', ($m['place'] ?? '') . ' ' . ($m['title'] ?? 'map'));
        return trim(substr((string) $base, 0, 90), '-') . '.' . $ext;
    }

    function piratebox_maplib_card(array $m, ?string $dir = null): string
    {
        $h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
        $thumbRel = (string) ($m['thumb'] ?? '');
        $thumb = piratebox_maplib_has($thumbRel, $dir) ? piratebox_maplib_url($thumbRel) : '';
        $meta = $h(piratebox_maplib_kind_label((string) ($m['kind'] ?? '')));
        if (!empty($m['year'])) $meta .= ' &middot; ' . (int) $m['year'];
        $o = '<li class="maplib-card"><a href="' . PIRATEBOX_MAPLIB_WEB . '/view.php?id=' . rawurlencode((string) $m['id']) . '">';
        $o .= '<span class="maplib-thumb">' . ($thumb !== ''
            ? '<img src="' . $h($thumb) . '" alt="" loading="lazy" decoding="async">'
            : '<span class="maplib-thumb-missing">No preview</span>') . '</span>';
        $o .= '<span class="maplib-card-title">' . $h($m['title']) . '</span>';
        $o .= '<span class="maplib-card-meta">' . $h($m['place'] ?? '') . ' &middot; ' . $meta . '</span>';
        // ($meta is already escaped above.)
        $o .= '</a></li>';
        return $o;
    }
}
