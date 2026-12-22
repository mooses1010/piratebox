<?php

declare(strict_types=1);

// Hiding, restoring and deleting single shared files (2026-12-21,
// docs/COMMUNITY-BOARDS.md "Moderation").
//
// Hiding moves the file into public/uploads/.hidden/ - same filesystem, so
// a rename, nothing is copied. nginx already refuses every path under
// /uploads/ that starts with a dot (etc/nginx/sites-available/default,
// "location ~ /\." inside /uploads/), and the file list skips dot entries,
// so a hidden file can be neither seen nor downloaded, yet it is restored
// exactly as it was (name and upload time kept). Deleting for good is only
// offered for a file that is already hidden.

if (!function_exists('piratebox_uploads_dir')) {
    function piratebox_uploads_dir(): string
    {
        $test = in_array(PHP_SAPI, ['cli', 'cli-server'], true) ? getenv('PIRATEBOX_TEST_UPLOADS_DIR') : false;
        return is_string($test) && $test !== '' ? rtrim($test, '/') : dirname(__DIR__) . '/public/uploads';
    }

    function piratebox_uploads_hidden_dir(): string
    {
        return piratebox_uploads_dir() . '/.hidden';
    }

    /** A plain file name as listed (no folders, no dot files); null if not. */
    function piratebox_uploads_clean_name($name): ?string
    {
        if (!is_string($name) || $name === '' || $name !== basename($name) || $name[0] === '.' || strlen($name) > 255 || str_contains($name, "\0")) {
            return null;
        }
        return $name;
    }

    /** Files in $dir: [['name', 'size', 'uploaded']], newest first. */
    function piratebox_uploads_list(string $dir): array
    {
        $out = [];
        foreach ((is_dir($dir) ? (scandir($dir) ?: []) : []) as $e) {
            if ($e[0] === '.' || !is_file("$dir/$e")) {
                continue;
            }
            $size = @filesize("$dir/$e");
            $mtime = @filemtime("$dir/$e");
            if ($size !== false && $mtime !== false) {
                $out[] = ['name' => $e, 'size' => $size, 'uploaded' => $mtime];
            }
        }
        usort($out, static fn($a, $b) => $b['uploaded'] <=> $a['uploaded']);
        return $out;
    }

    /**
     * Move $name from $from to $to without ever replacing a file already
     * there (link() fails on an existing name, as upload.php relies on).
     * Returns the name it got ("photo_1.jpg" if "photo.jpg" was taken), or null.
     */
    function piratebox_uploads_move(string $from, string $to, string $name): ?string
    {
        $src = "$from/$name";
        if (is_link($src) || !is_file($src)) {   // only real files: a link could point anywhere
            return null;
        }
        if (!is_dir($to) && !@mkdir($to, 0755) && !is_dir($to)) {
            return null;
        }
        $info = pathinfo($name);
        $ext = isset($info['extension']) && $info['extension'] !== '' ? '.' . $info['extension'] : '';
        for ($i = 0; $i <= 1000; $i++) {
            $candidate = $i === 0 ? $name : $info['filename'] . '_' . $i . $ext;
            if (@link($src, "$to/$candidate")) {
                @unlink($src);
                return $candidate;
            }
            if (!file_exists("$to/$candidate")) {
                return null; // not a name clash: permissions, disk
            }
        }
        return null;
    }

    function piratebox_uploads_hide($name): ?string
    {
        $name = piratebox_uploads_clean_name($name);
        return $name === null ? null : piratebox_uploads_move(piratebox_uploads_dir(), piratebox_uploads_hidden_dir(), $name);
    }

    function piratebox_uploads_restore($name): ?string
    {
        $name = piratebox_uploads_clean_name($name);
        return $name === null ? null : piratebox_uploads_move(piratebox_uploads_hidden_dir(), piratebox_uploads_dir(), $name);
    }

    /** Delete a hidden file for good. Visible files must be hidden first. */
    function piratebox_uploads_delete_hidden($name): bool
    {
        $name = piratebox_uploads_clean_name($name);
        $path = $name === null ? null : piratebox_uploads_hidden_dir() . '/' . $name;
        return $path !== null && is_file($path) && @unlink($path);
    }
}
