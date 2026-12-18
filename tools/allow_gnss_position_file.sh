#!/bin/bash
#
# Lets the web server's PHP open the supervisor's private GNSS file
# (docs/GNSS-DESIGN.md §3) by adding that one path to open_basedir, PHP's
# list of files it may read. File permissions are not changed: it stays 0640.
#
#   sudo bash tools/allow_gnss_position_file.sh
#
# Safe to run again. Backs up php.ini, checks the new one, and puts the old
# one back if PHP-FPM rejects it.
set -euo pipefail
FILE=/run/piratebox-esp32/gnss-private.json

add_path() {   # php.ini: exactly one active open_basedir line gains the path
    local ini="$1"
    [ "$(grep -c '^open_basedir *= *[^ ]' "$ini")" -eq 1 ] || { echo "Expected one open_basedir line in $ini. Nothing changed." >&2; return 1; }
    if grep '^open_basedir' "$ini" | sed 's/^[^=]*= *//; s/ *$//' | tr ':' '\n' | grep -qxF "$FILE"; then return 0; fi
    sed -i "/^open_basedir *=/s|[[:space:]]*\$|:$FILE|" "$ini"
}
if [ "${1:-}" = --edit-only ]; then add_path "$2"; exit; fi   # for the tests

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
VER="$(ls /etc/php/ | sort -V | tail -n 1)"
INI="/etc/php/$VER/fpm/php.ini"
KEEP="$INI.pre-gnss.$(date +%Y%m%d%H%M%S)"
cp -a "$INI" "$KEEP"
add_path "$INI"
if cmp -s "$INI" "$KEEP"; then
    rm "$KEEP"
    echo "Already allowed."
else
    "php-fpm$VER" -t 2>&1 || { cp -a "$KEEP" "$INI"; echo "PHP-FPM rejected the change; the old file is back." >&2; exit 1; }
    echo "Allowed. Previous file: $KEEP"
fi
systemctl restart "php$VER-fpm"
systemctl is-active "php$VER-fpm"

LIST="$(sed -n 's/^open_basedir *= *//p' "$INI")"
stat -c 'File: %A %U:%G' "$FILE"
# Reads it as the web server would; says only whether that worked.
runuser -u www-data -- php -d "open_basedir=$LIST" -r '
    $d = json_decode((string) @file_get_contents($argv[1]), true);
    echo is_array($d) ? "Web server can read it: yes\n" : "Web server can read it: NO\n"; exit(is_array($d) ? 0 : 1);' "$FILE"
if runuser -u nobody -- cat "$FILE" >/dev/null 2>&1; then echo "WARNING: other accounts can read it" >&2; exit 1; fi
echo "Other accounts can read it: no"
