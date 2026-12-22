#!/bin/bash
#
# Set the PirateBox presentation mode (Normal / Emergency) - the ONE program
# that changes it (docs/EMERGENCY-MODE.md).
#
#   sudo set_piratebox_mode.sh emergency      # operator over SSH
#   sudo set_piratebox_mode.sh normal
#   sudo set_piratebox_mode.sh status
#
# Used without arguments beyond these by people (and by the sudoers grant in
# etc/sudoers.d/piratebox-claude, which names exactly these three lines), and
# by services as root:
#
#   set_piratebox_mode.sh restore             # at boot: piratebox-mode-restore.service
#   set_piratebox_mode.sh adopt               # installer: save what is in force now
#                                             # if nothing is saved yet (changes nothing)
#   set_piratebox_mode.sh apply-requests      # admin page: piratebox-mode-request.path
#   set_piratebox_mode.sh <mode> switch       # the future GPIO17 switch daemon
#
# State, all written atomically (temp file + rename):
#   /tmp/piratebox/mode            what is in force now ("normal"/"emergency").
#                                  Every reader uses only this file: the website
#                                  (includes/mode.php), the OLED and the LCD. A
#                                  missing or unreadable file means Normal.
#   /var/lib/piratebox-mode/state  the saved choice (SD card, flushed to disk
#                                  before this script reports success), put
#                                  back at every start - so the mode survives
#                                  restarts and power loss.
#   /tmp/piratebox/mode-state.json what the admin page shows: mode, who chose
#                                  it, when, whether it is saved, and the
#                                  outcome of the last admin request.
#   /var/www/html/data/mode-transitions.log
#                                  "<unix time> <mode>" per change, unchanged
#                                  format (the Stats page parses it).
#
# Conflicting inputs (decided 2026-12-21, docs/EMERGENCY-MODE.md section 4):
# the most recent deliberate change wins - an operator command, an admin
# request, or (once wired and enabled) a flip of the physical switch. At
# start-up the saved choice is restored; a wired, enabled switch then reads
# its position and, if it differs, that position wins, as
# docs/HARDWARE-INTEGRATION-DESIGN.md section 3 requires ("switched to
# EMERGENCY before powering on, it boots into Emergency Mode"). Today the
# switch is NOT wired and nothing reads GPIO17.
#
# Tests: run as an ordinary user with PIRATEBOX_MODE_TEST_ROOT set and every
# path above moves under that folder (tools/test_emergency_mode.py). As root
# the variable is ignored.

set -euo pipefail
umask 022

ROOT=""
if [ "$(id -u)" -ne 0 ] && [ -n "${PIRATEBOX_MODE_TEST_ROOT:-}" ]; then
    ROOT="$PIRATEBOX_MODE_TEST_ROOT"
fi
STATE_DIR="$ROOT/tmp/piratebox"
STATE_FILE="$STATE_DIR/mode"
STATE_JSON="$STATE_DIR/mode-state.json"
SAVE_DIR="$ROOT/var/lib/piratebox-mode"
SAVE_FILE="$SAVE_DIR/state"
DATA_DIR="$ROOT/var/www/html/data"
TRANSITIONS_LOG="$DATA_DIR/mode-transitions.log"
INBOX="$DATA_DIR/mode-request"
REQUEST_MAX_AGE=120

usage() {
    echo "Usage: sudo $0 {normal|emergency|status}" >&2
    exit 1
}

need_root() {
    if [ "$(id -u)" -ne 0 ] && [ -z "$ROOT" ]; then
        echo "This changes trusted PirateBox state and must be run as root - re-run with sudo." >&2
        exit 1
    fi
}

# write_atomic <path> <content> <mode> [sync]: temp file in the same folder,
# then rename - a reader sees the old content or the new, never half.
write_atomic() {
    local path="$1" content="$2" perm="$3" tmp
    tmp=$(mktemp "$(dirname "$path")/.$(basename "$path").tmp.XXXXXX")
    printf '%s' "$content" > "$tmp"
    chmod "$perm" "$tmp"
    if [ "${4:-}" = sync ]; then
        sync "$tmp"
    fi
    mv -f "$tmp" "$path"
    if [ "${4:-}" = sync ]; then
        sync "$(dirname "$path")" 2>/dev/null || sync
    fi
}

current_mode() {
    local m=""
    [ -r "$STATE_FILE" ] && m=$(head -c 32 "$STATE_FILE" | tr -d '[:space:]')
    [ "$m" = emergency ] && echo emergency || echo normal
}

# saved_value <key>: from the saved state (key=value lines); empty if none.
saved_value() {
    [ -r "$SAVE_FILE" ] || return 0
    sed -n "s/^$1=\([a-z0-9]*\)\$/\1/p" "$SAVE_FILE" | head -n 1
}

# write_state_json <saved yes|no> [request id] [request result]
write_state_json() {
    local saved="$1" rid="${2:-}" rres="${3:-}" mode source at req=""
    mode=$(current_mode)
    source=$(saved_value source); at=$(saved_value at)
    [ -n "$source" ] || source=unknown
    [ -n "$at" ] || at=0
    mkdir -p "$STATE_DIR"
    if [ -n "$rid" ]; then
        req=$(printf ',"request":{"id":"%s","result":"%s","at":%s}' "$rid" "$rres" "$(date +%s)")
    fi
    write_atomic "$STATE_JSON" "$(printf '{"mode":"%s","source":"%s","changed_at":%s,"saved":%s%s}\n' \
        "$mode" "$source" "$at" "$([ "$saved" = yes ] && echo true || echo false)" "$req")" 0644
}

# set_mode <mode> <source> [request id]
set_mode() {
    local mode="$1" source="$2" rid="${3:-}" before saved=yes now
    before=$(current_mode)
    now=$(date +%s)
    mkdir -p "$STATE_DIR"
    chmod 0755 "$STATE_DIR"
    write_atomic "$STATE_FILE" "$mode"$'\n' 0644

    # Saved choice: failure here must not undo the change itself, but it is
    # reported (the admin page then says "not saved - lost at restart").
    if ! { mkdir -p "$SAVE_DIR" && chmod 0755 "$SAVE_DIR" \
            && write_atomic "$SAVE_FILE" "$(printf 'mode=%s\nsource=%s\nat=%s\n' "$mode" "$source" "$now")" 0644 sync; } 2>/dev/null; then
        saved=no
        echo "WARNING: the mode is in force but could not be saved to $SAVE_FILE - it will not survive a restart." >&2
    fi

    # Transition log for Stats: only real changes, unchanged format.
    if [ "$mode" != "$before" ] && [ -d "$DATA_DIR" ]; then
        echo "$now $mode" >> "$TRANSITIONS_LOG" 2>/dev/null || true
        chmod 0644 "$TRANSITIONS_LOG" 2>/dev/null || true
    fi

    write_state_json "$saved" "$rid" "${rid:+applied}"
    echo "$(date '+%Y-%m-%d %H:%M:%S') - PirateBox mode set to: $mode (by $source)"
}

# restore: put the saved choice back at start-up. No saved choice, or one that
# is damaged, means Normal (the safe default it always was). Not logged as a
# transition: the log already ends with this mode from before the restart.
restore() {
    local mode
    mode=$(saved_value mode)
    mkdir -p "$STATE_DIR"
    chmod 0755 "$STATE_DIR"
    if [ "$mode" != emergency ] && [ "$mode" != normal ]; then
        [ -e "$SAVE_FILE" ] && echo "Saved mode in $SAVE_FILE is unreadable - starting in Normal." >&2
        mode=normal
    fi
    write_atomic "$STATE_FILE" "$mode"$'\n' 0644
    write_state_json "$([ -r "$SAVE_FILE" ] && echo yes || echo no)"
    echo "PirateBox mode restored at start-up: $mode"
}

# adopt: used once by tools/install_emergency_mode.sh. If nothing is saved
# yet, save the mode that is in force right now - so installing never
# switches a running box out of the mode it is in.
adopt() {
    if [ -r "$SAVE_FILE" ]; then
        echo "A saved choice already exists: $(saved_value mode) - unchanged."
    else
        mkdir -p "$SAVE_DIR"
        chmod 0755 "$SAVE_DIR"
        write_atomic "$SAVE_FILE" "$(printf 'mode=%s\nsource=%s\nat=%s\n' "$(current_mode)" install "$(date +%s)")" 0644 sync
        echo "Saved the mode in force now: $(current_mode)"
    fi
    mkdir -p "$STATE_DIR"
    write_state_json yes
}

# apply-requests: requests the admin page leaves in $INBOX, one per file,
# exactly "<normal|emergency> <unix time> <16 hex id>". Each file is removed
# BEFORE it is acted on; anything else (old, from the future, too big, a
# link, a folder, junk) is removed and refused.
apply_requests() {
    local f line mode at rid nowt
    [ -d "$INBOX" ] && [ ! -L "$INBOX" ] || return 0
    for f in "$INBOX"/*; do
        [ -e "$f" ] || [ -L "$f" ] || continue
        case "$f" in "$INBOX"/?*) ;; *) continue ;; esac
        if [ -L "$f" ] || [ ! -f "$f" ] || [ "$(stat -c %s "$f")" -gt 64 ]; then
            rm -rf -- "${f:?}"
            echo "Refused a request that was not a small plain file." >&2
            continue
        fi
        line=$(head -c 64 -- "$f" | head -n 1)
        rm -f -- "$f"
        nowt=$(date +%s)
        if [[ "$line" =~ ^(normal|emergency)\ ([0-9]{9,11})\ ([0-9a-f]{16})$ ]]; then
            mode="${BASH_REMATCH[1]}"; at="${BASH_REMATCH[2]}"; rid="${BASH_REMATCH[3]}"
            if [ "$at" -lt $((nowt - REQUEST_MAX_AGE)) ] || [ "$at" -gt $((nowt + 60)) ]; then
                write_state_json "$([ -r "$SAVE_FILE" ] && echo yes || echo no)" "$rid" "expired"
                echo "Refused request $rid: too old or from the future." >&2
                continue
            fi
            set_mode "$mode" admin "$rid"
        else
            echo "Refused a malformed request." >&2
        fi
    done
}

ACTION="${1:-}"
case "$#:$ACTION" in
    1:normal|1:emergency)
        need_root
        set_mode "$ACTION" operator
        ;;
    2:normal|2:emergency)
        need_root
        case "$2" in
            switch|operator) set_mode "$ACTION" "$2" ;;
            *) usage ;;
        esac
        ;;
    1:restore)
        need_root
        restore
        ;;
    1:adopt)
        need_root
        adopt
        ;;
    1:apply-requests)
        need_root
        apply_requests
        ;;
    1:status)
        echo "In force now: $(current_mode)$([ -r "$STATE_FILE" ] || echo ' (no state file - Normal by default)')"
        if [ -r "$SAVE_FILE" ]; then
            echo "Saved choice: $(saved_value mode), by $(saved_value source) at $(date -d "@$(saved_value at)" '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null || echo '?')"
        else
            echo "Saved choice: none - PirateBox starts in Normal."
        fi
        ;;
    *)
        usage
        ;;
esac
