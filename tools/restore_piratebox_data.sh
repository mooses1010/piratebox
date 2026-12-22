#!/bin/bash
#
# Stage 25 (backup/restore): restores a tar.gz created by
# backup_piratebox_data.sh back onto the live site's data/ and
# public/uploads/ directories.
#
# DELIBERATELY NOT part of the NOPASSWD sudo automation
# (etc/sudoers.d/piratebox-claude) and NOT installed to /usr/local/bin -
# restoring live data is rare, high-stakes, and irreversible (it
# overwrites whatever chat/logbook/bulletin/recovery-message history,
# device ID, and uploads currently exist), so this always requires the
# operator's own sudo password, on purpose, every single time, run
# directly from a checkout of this repo. It is also NOT exposed
# anywhere in the web UI (admin panel included) - unlike purge (which
# is confirm-gated but web-reachable), a restore path reachable over
# the network would be a much larger foothold for anyone who ever
# guessed/found the admin password, so this only ever runs from a local
# shell with sudo. See docs/OPERATIONAL-DECISIONS.md for the full
# rationale.
#
# Usage: sudo bash tools/restore_piratebox_data.sh <path-to-backup.tar.gz> [--yes]
#        sudo bash tools/restore_piratebox_data.sh <path-to-backup.tar.gz> --progression
#   --progression restores ONLY Progression (XP, achievements, history) and
#   nothing else. A normal restore never touches Progression: rolling the
#   community data back must not cost the device its history. The replaced
#   save is kept next to it.
#   --yes skips the interactive confirmation prompt (for a supervised,
#   scripted restore only - never pass this without having already
#   decided to proceed).

set -euo pipefail

SITE_ROOT="${PIRATEBOX_DATA_TEST_SITE_ROOT:-/var/www/html}"   # test override: tools/test_data_backup_restore.py

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ] || [ -z "${1:-}" ]; then
    echo "Usage: $0 <path-to-backup.tar.gz> [--yes]" >&2
    exit 1
fi

ARCHIVE="$1"
ASSUME_YES="${2:-}"

if [ "$(id -u)" -ne 0 ] && [ -z "${PIRATEBOX_DATA_TEST_SITE_ROOT:-}" ]; then
    echo "restore_piratebox_data.sh: must be run as root (sudo) - it needs to write files owned by www-data." >&2
    exit 1
fi

if [ ! -f "$ARCHIVE" ]; then
    echo "restore_piratebox_data.sh: $ARCHIVE not found." >&2
    exit 1
fi

# Sanity-check this actually looks like one of backup_piratebox_data.sh's
# own archives before extracting it anywhere - refuses an arbitrary or
# unrelated tarball rather than blindly trusting the filename/extension.
# (grep reads the whole listing: with pipefail, grep -q stopping early made
# tar fail on a broken pipe and refused good archives now and then.)
if ! tar -tzf "$ARCHIVE" 2>/dev/null | grep -E '^(data|uploads)/' > /dev/null; then
    echo "restore_piratebox_data.sh: $ARCHIVE doesn't look like a backup_piratebox_data.sh archive (expected top-level data/ and uploads/ entries) - refusing." >&2
    exit 1
fi

if [ "$ASSUME_YES" = "--progression" ]; then
    DIR="${PIRATEBOX_DATA_TEST_LIB:-/var/lib}/piratebox-oled"
    STAGING=$(mktemp -d)
    trap 'rm -rf "$STAGING"' EXIT
    tar -xzf "$ARCHIVE" -C "$STAGING" progression 2>/dev/null || {
        echo "This backup holds no Progression data (made before 2026-12-16?)." >&2; exit 1; }
    # Prefer the main copy, else the one before it; refuse anything invalid.
    SRC=$(python3 - "$STAGING/progression" <<'PYEOF'
import json, os, sys
sys.path.insert(0, "/usr/local/bin")
import piratebox_progression as p
for n in ("progression.json", "progression.json.previous"):
    f = os.path.join(sys.argv[1], n)
    try:
        s = json.load(open(f))
    except (OSError, ValueError):
        continue
    if p.valid_state(s):
        print(f"Backup: {s['device'].get('name')}, level {s['xp']['level']}, {s['xp']['total']} XP", file=sys.stderr)
        print(f)
        break
else:
    sys.exit("No valid Progression save in this backup - nothing changed.")
PYEOF
    )
    read -r -p "Replace the current Progression with this one? Type YES: " CONFIRM
    [ "$CONFIRM" = "YES" ] || { echo "Aborted - no changes made."; exit 1; }
    systemctl stop piratebox-oled
    if [ -e "$DIR/progression.json" ]; then
        cp -p "$DIR/progression.json" "$DIR/progression.json.before-restore-$(date +%Y%m%d-%H%M%S)"
    fi
    install -o piratebox-gpio -g gpio -m 0640 "$SRC" "$DIR/progression.json.restoring"
    mv "$DIR/progression.json.restoring" "$DIR/progression.json"
    systemctl start piratebox-oled
    echo "Progression restored from $ARCHIVE"
    exit 0
fi

echo "This will OVERWRITE the live chat/logbook/bulletin/recovery-message"
echo "history, device ID, Emergency Mode runtime log, and uploaded files at"
echo "$SITE_ROOT with the contents of:"
echo "  $ARCHIVE"
echo "This cannot be undone except by restoring a different backup."
echo

if [ "$ASSUME_YES" != "--yes" ]; then
    read -r -p "Type YES to continue: " CONFIRM
    if [ "$CONFIRM" != "YES" ]; then
        echo "Aborted - no changes made."
        exit 1
    fi
fi

STAGING=$(mktemp -d)
trap 'rm -rf "$STAGING"' EXIT
tar -xzf "$ARCHIVE" -C "$STAGING"

if [ -d "$STAGING/data" ]; then
    for f in "$STAGING"/data/*; do
        [ -f "$f" ] || continue
        name=$(basename "$f")
        # Message ID counters (docs/COMMUNITY-BOARDS.md section 1) only go
        # up: restoring an older backup keeps the live counter when it is
        # higher, so no number is ever handed out twice. A backup without
        # counters (older than 2026-12-21) leaves the live ones alone.
        case "$name" in
            *.meta.json)
                new_id=$(grep -o '[0-9][0-9]*' "$f" | head -n 1 || true)
                live_id=$(grep -o '[0-9][0-9]*' "$SITE_ROOT/data/$name" 2>/dev/null | head -n 1 || true)
                if [ -n "$live_id" ] && [ "${#live_id}" -le 15 ] && [ "${#new_id}" -le 15 ] && [ "$live_id" -ge "${new_id:-0}" ]; then
                    echo "  kept the live ID counter for ${name%.meta.json} ($live_id, backup had ${new_id:-none})"
                    continue
                fi
                ;;
        esac
        # Copy beside the live file, then rename over it: a visitor posting
        # during the restore sees the old file or the restored one, never
        # half of one (which the board would set aside as damaged).
        cp "$f" "$SITE_ROOT/data/.$name.restoring"
        chown www-data:www-data "$SITE_ROOT/data/.$name.restoring"
        mv -f "$SITE_ROOT/data/.$name.restoring" "$SITE_ROOT/data/$name"
    done
fi

if [ -d "$STAGING/uploads" ]; then
    for f in "$STAGING"/uploads/*; do
        [ -e "$f" ] || continue
        [ -f "$f" ] || continue
        cp -p "$f" "$SITE_ROOT/public/uploads/"
        chown www-data:www-data "$SITE_ROOT/public/uploads/$(basename "$f")"
    done
    # Files the operator had hidden come back hidden (2026-12-21).
    if [ -d "$STAGING/uploads/.hidden" ]; then
        install -d -o www-data -g www-data -m 0755 "$SITE_ROOT/public/uploads/.hidden"
        for f in "$STAGING"/uploads/.hidden/*; do
            [ -f "$f" ] || continue
            cp -p "$f" "$SITE_ROOT/public/uploads/.hidden/"
            chown www-data:www-data "$SITE_ROOT/public/uploads/.hidden/$(basename "$f")"
        done
    fi
fi

echo "$(date '+%Y-%m-%d %H:%M:%S') - restore_piratebox_data.sh: restored from $ARCHIVE"
