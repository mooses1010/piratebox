#!/bin/bash
# PirateBox Emergency Mode reliability (docs/EMERGENCY-MODE.md): installs or
# rolls back the saving mode program, its boot restore and the admin request
# route. Run as root, from the project folder:
#   sudo tools/install_emergency_mode.sh --dry-run   # check everything, change nothing
#   sudo tools/install_emergency_mode.sh             # install
#   sudo tools/install_emergency_mode.sh rollback    # put back what was there before the last install
#   sudo tools/install_emergency_mode.sh status
#
# What install does, in order:
#   1. Backs up every file it replaces to
#      /home/<operator>/piratebox-backups/emergency-mode-<time>/.
#   2. Installs set_piratebox_mode.sh (same three sudo lines keep working),
#      and two Phase 2 companions: piratebox_deploy.sh (it learned to leave
#      the new live files alone) and purge_uploads.sh (it also removes files
#      hidden by moderation),
#      piratebox-mode-restore.service, piratebox-mode-request.path/.service.
#   3. Creates the admin request inbox data/mode-request (www-data, 0700).
#   4. Saves the mode in force RIGHT NOW as the saved choice ("adopt") - it
#      never switches the box: Normal stays Normal, Emergency stays Emergency.
#   5. Enables the boot restore (runs at the next start; not run now) and
#      starts the request watcher.
#   6. Proves the admin route end to end with a request for the mode that is
#      already in force (changes nothing), and checks the mode is unchanged.
#      Any failure rolls back automatically.
# What it never does: reboot, restart nginx/PHP/OLED/LCD, enter Emergency
# Mode, read GPIO, touch hostapd, the network, power settings or any
# community data.
# Tests: tools/test_install_emergency_mode.py (fake root, fake systemctl).

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T=${PIRATEBOX_EMERGENCY_TEST_ROOT:-}
BIN=$T/usr/local/bin
UNITS=$T/etc/systemd/system
SITE=$T/var/www/html
INBOX=$SITE/data/mode-request
SAVE_FILE=$T/var/lib/piratebox-mode/state
MODE_FILE=$T/tmp/piratebox/mode
STATE_JSON=$T/tmp/piratebox/mode-state.json
OPERATOR=${PIRATEBOX_USER:-moose}
BACKUP_ROOT=${T:+$T/backups}
BACKUP_ROOT=${BACKUP_ROOT:-/home/$OPERATOR/piratebox-backups}
UNIT_NAMES=(piratebox-mode-restore.service piratebox-mode-request.path piratebox-mode-request.service)
FILES=("$BIN/set_piratebox_mode.sh" "$BIN/piratebox_deploy.sh" "$BIN/purge_uploads.sh")
for u in "${UNIT_NAMES[@]}"; do FILES+=("$UNITS/$u"); done

action=install
case "${1:-}" in
    ""|install) action=install ;;
    --dry-run|dry-run) action=dry-run ;;
    rollback|status) action=$1 ;;
    *) echo "Usage: sudo $0 [--dry-run|rollback|status]" >&2; exit 2 ;;
esac

# In tests every system command is a stand-in that only records the call.
sysctl_() { if [ -n "$T" ]; then echo "systemctl $*" >> "$T/systemctl.log"; else systemctl "$@"; fi; }
own() { if [ -z "$T" ]; then chown "$@"; fi; }
# The mode program, run the way the installed services run it. In tests
# PIRATEBOX_MODE_TEST_ROOT points it at the fake root.
mode_cmd() { PIRATEBOX_MODE_TEST_ROOT="$T" "$BIN/set_piratebox_mode.sh" "$@"; }

if [ -z "$T" ] && [ "$(id -u)" -ne 0 ] && [ "$action" != status ] && [ "$action" != dry-run ]; then
    echo "Run as root: sudo $0 ${1:-}" >&2
    exit 1
fi

current_mode() { local m=""; [ -r "$MODE_FILE" ] && m=$(head -c 32 "$MODE_FILE" | tr -d '[:space:]'); [ "$m" = emergency ] && echo emergency || echo normal; }

check_sources() {
    local ok=0
    bash -n "$REPO_DIR/set_piratebox_mode.sh" || ok=1
    bash -n "$REPO_DIR/piratebox_deploy.sh" || ok=1
    bash -n "$REPO_DIR/purge_uploads.sh" || ok=1
    for u in "${UNIT_NAMES[@]}"; do
        [ -f "$REPO_DIR/etc/systemd/system/$u" ] || { echo "  missing etc/systemd/system/$u" >&2; ok=1; }
    done
    if [ -z "$T" ] && command -v systemd-analyze >/dev/null; then
        # "not executable" for the not-yet-installed program is expected.
        systemd-analyze verify --man=no "${UNIT_NAMES[@]/#/$REPO_DIR/etc/systemd/system/}" 2>&1 \
            | grep -v 'set_piratebox_mode.sh\|piratebox-mode-re' | grep . && ok=1
    fi
    return $ok
}

if [ "$action" = status ]; then
    echo "Mode in force: $(current_mode)"
    if [ -r "$SAVE_FILE" ]; then echo "Saved choice:  $(sed -n 's/^mode=//p' "$SAVE_FILE")"; else echo "Saved choice:  none (not installed, or never set)"; fi
    for u in "${UNIT_NAMES[@]}"; do printf '%-36s %s\n' "$u" "$( [ -e "$UNITS/$u" ] && echo installed || echo absent)"; done
    printf '%-36s %s\n' "admin inbox" "$( [ -d "$INBOX" ] && echo present || echo absent)"
    exit 0
fi

if [ "$action" = dry-run ]; then
    echo "Dry run - nothing is changed."
    check_sources && echo "  sources: syntax and units OK" || { echo "  sources: PROBLEM (see above)"; exit 1; }
    echo "  mode in force now: $(current_mode) (install keeps it)"
    for f in "${FILES[@]}"; do
        src="$REPO_DIR/${f#"$T"/}"
        case "$f" in
            "$BIN"/*) src="$REPO_DIR/$(basename "$f")" ;;
            "$UNITS"/*) src="$REPO_DIR/etc/systemd/system/$(basename "$f")" ;;
        esac
        if [ ! -e "$f" ]; then echo "  would add      $f"
        elif cmp -s "$src" "$f"; then echo "  unchanged      $f"
        else echo "  would replace  $f"; fi
    done
    [ -d "$INBOX" ] && echo "  inbox exists   $INBOX" || echo "  would create   $INBOX (www-data, 0700)"
    [ -r "$SAVE_FILE" ] && echo "  saved choice exists - kept" || echo "  would save the mode in force now: $(current_mode)"
    exit 0
fi

if [ "$action" = rollback ]; then
    last=$(ls -1d "$BACKUP_ROOT"/emergency-mode-* 2>/dev/null | tail -n 1 || true)
    if [ -z "$last" ]; then echo "No backup found in $BACKUP_ROOT - nothing to roll back." >&2; exit 1; fi
    echo "Rolling back from $last (the mode in force is not changed)"
    sysctl_ disable --now piratebox-mode-request.path || true
    sysctl_ disable piratebox-mode-restore.service || true
    for f in "${FILES[@]}"; do
        b="$last/$(basename "$f")"
        if [ -e "$b" ]; then cp -a "$b" "$f"; echo "  restored $f"
        elif grep -qx "$(basename "$f")" "$last/absent" 2>/dev/null; then rm -f "$f"; echo "  removed  $f"; fi
    done
    sysctl_ daemon-reload
    rmdir "$INBOX" 2>/dev/null && echo "  removed empty $INBOX" || true
    echo "Rollback done. The saved choice in ${SAVE_FILE%/state} is left in place (unused by the old version)."
    exit 0
fi

# ---- install ----
check_sources || { echo "Source check failed - nothing was changed." >&2; exit 1; }
before=$(current_mode)
BACKUP="$BACKUP_ROOT/emergency-mode-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP"
for f in "${FILES[@]}"; do
    if [ -e "$f" ]; then cp -a "$f" "$BACKUP/"; else basename "$f" >> "$BACKUP/absent"; fi
done
own -R "$OPERATOR:$OPERATOR" "$BACKUP"
echo "  backup: $BACKUP"

fail() {
    echo "INSTALL FAILED: $1 - rolling back." >&2
    "$0" rollback || true
    exit 1
}

mkdir -p "$BIN" "$UNITS"
install -m 0755 "$REPO_DIR/set_piratebox_mode.sh" "$BIN/set_piratebox_mode.sh"
install -m 0755 "$REPO_DIR/piratebox_deploy.sh" "$BIN/piratebox_deploy.sh"
install -m 0755 "$REPO_DIR/purge_uploads.sh" "$BIN/purge_uploads.sh"
for u in "${UNIT_NAMES[@]}"; do install -m 0644 "$REPO_DIR/etc/systemd/system/$u" "$UNITS/$u"; done
if [ -z "$T" ]; then chown root:root "${FILES[@]}"; fi
install -d -m 0700 "$INBOX"
own www-data:www-data "$INBOX"
echo "  installed mode program, deploy and purge scripts, units; inbox $INBOX"

mode_cmd adopt || fail "could not save the mode in force"
[ "$(current_mode)" = "$before" ] || fail "the mode changed during adopt"

sysctl_ daemon-reload
sysctl_ enable piratebox-mode-restore.service || fail "enable restore"
sysctl_ enable --now piratebox-mode-request.path || fail "start request watcher"

# End-to-end proof with the mode already in force: nothing changes.
rid=$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')
printf '%s %s %s\n' "$before" "$(date +%s)" "$rid" > "$INBOX/.$rid.tmp"
own www-data:www-data "$INBOX/.$rid.tmp"
mv "$INBOX/.$rid.tmp" "$INBOX/$rid"
if [ -n "$T" ]; then mode_cmd apply-requests >/dev/null; fi   # tests: no real path unit
for _ in $(seq 1 30); do
    grep -q "\"id\":\"$rid\",\"result\":\"applied\"" "$STATE_JSON" 2>/dev/null && break
    sleep 0.2
done
grep -q "\"id\":\"$rid\",\"result\":\"applied\"" "$STATE_JSON" 2>/dev/null || fail "the admin route did not answer"
[ "$(current_mode)" = "$before" ] || fail "the mode changed during the route check"
echo "  admin route answers; mode unchanged: $before"
echo "Installed. The saved mode ($before) comes back at every start."
