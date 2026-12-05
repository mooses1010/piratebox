#!/usr/bin/env bash
# Development (pre-deploy) backups of the live web tree, and their retention.
# docs/OPERATIONAL-DECISIONS.md "Dev backup retention" (2026-12-04).
#
#   tools/dev_backup.sh snapshot LABEL      code-only copy of /var/www/html
#   tools/dev_backup.sh retention           dry run: classify, list candidates
#   tools/dev_backup.sh retention --apply   remove only the listed candidates
#
# What a snapshot contains: everything under /var/www/html EXCEPT the bulk
# offline assets that ordinary code deploys never change and that are far
# larger than the code itself:
#   public/utility/maps/library/   (map images, ~870 MB)
#   public/utility/library/files/  (library documents, ~280 MB)
#   public/uploads/                (visitor files - user content)
# Their file counts and total sizes go into MANIFEST.txt so a restore knows
# what to expect. Community data under data/ (small JSON) is included, but
# its real backup is the separate piratebox-backup.timer archive
# (~/piratebox-data-backups); this is not a substitute for it.
# Snapshots hard-link unchanged files to the previous snapshot (rsync
# --link-dest), so a routine snapshot costs only what changed.
#
# Retention categories (never deleted by this tool unless noted):
#   system      names of hardware / OS / security work (php-cve, ups-hat,
#               visitor-ap, alfa, esp32, firmware ...)          - kept
#   checkpoint  named in docs/CHECKPOINTS.md, or containing a KEEP file - kept
#   full-site   contains a copy of the map/library assets - kept; listed so
#               the operator can decide to slim it (not done here)
#   empty       contains no files at all                  - candidate
#   routine     everything else: the newest $KEEP_ROUTINE and anything
#               younger than $KEEP_DAYS days are kept; older ones are candidates
#
# Only "empty" and old "routine" entries are ever removed, and only with
# --apply. Paths are validated against a strict name pattern first.
set -euo pipefail

SRC=${PIRATEBOX_WEB_ROOT:-/var/www/html}
ROOT=${PIRATEBOX_DEV_BACKUPS:-$HOME/piratebox-backups}
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
KEEP_ROUTINE=${KEEP_ROUTINE:-10}
KEEP_DAYS=${KEEP_DAYS:-14}
EXCLUDES=(public/utility/maps/library/ public/utility/library/files/ public/uploads/)
SYSTEM_RE='(php-cve|ups-|visitor-ap|alfa|esp32|firmware|rtc|power|network|firewall|sudoers|nginx|hostapd|dnsmasq)'
NAME_RE='^[A-Za-z0-9][A-Za-z0-9._-]*$'

die() { echo "dev_backup: $*" >&2; exit 1; }

snapshot() {
    local label=${1:-}
    [[ $label =~ ^[a-z0-9][a-z0-9-]{0,40}$ ]] || die "label must be lowercase letters, digits and dashes"
    [ -d "$SRC" ] || die "no web root at $SRC"
    mkdir -p "$ROOT"
    local dest="$ROOT/$label-pre-$(date +%Y%m%d-%H%M%S)"
    [ ! -e "$dest" ] || die "$dest already exists"
    local prev
    prev=$(find "$ROOT" -mindepth 2 -maxdepth 2 -name MANIFEST.txt -printf '%T@ %h\n' 2>/dev/null | sort -n | tail -1 | cut -d' ' -f2- || true)
    local args=(-a --delete-excluded)
    for e in "${EXCLUDES[@]}"; do args+=(--exclude "/$e"); done
    [ -n "$prev" ] && args+=(--link-dest "$prev")
    rsync "${args[@]}" "$SRC/" "$dest/"
    {
        echo "PirateBox dev snapshot (code-only)"
        echo "taken:  $(date -Is)"
        echo "source: $SRC"
        echo "repo HEAD: $(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)"
        echo "live VERSION: $(cat "$SRC/includes/VERSION" 2>/dev/null || echo unknown)"
        [ -n "$prev" ] && echo "hard-linked against: $(basename "$prev")"
        echo "excluded (not in this snapshot):"
        for e in "${EXCLUDES[@]}"; do
            if [ -d "$SRC/$e" ]; then
                echo "  $e  $(find "$SRC/$e" -type f | wc -l) files, $(du -sb "$SRC/$e" | cut -f1) bytes"
            else
                echo "  $e  (absent)"
            fi
        done
    } > "$dest/MANIFEST.txt"
    local files
    files=$(find "$dest" -type f | wc -l)
    [ "$files" -gt 1 ] || die "snapshot $dest is empty - refusing to report success"
    echo "$dest ($files files, $(du -sh "$dest" | cut -f1) on disk incl. hard links)"
}

classify() {   # prints: CATEGORY<TAB>AGE_DAYS<TAB>SIZE<TAB>NAME, newest first
    local now name path age cat
    now=$(date +%s)
    local checkpoints=""
    [ -f "$REPO/docs/CHECKPOINTS.md" ] && checkpoints=$(cat "$REPO/docs/CHECKPOINTS.md")
    find "$ROOT" -mindepth 1 -maxdepth 1 -printf '%T@\t%f\n' | sort -rn | while IFS=$'\t' read -r mt name; do
        path="$ROOT/$name"
        age=$(( (now - ${mt%.*}) / 86400 ))
        if [[ ! $name =~ $NAME_RE ]]; then cat=unknown
        elif [[ $name =~ $SYSTEM_RE ]]; then cat=system
        elif [ -e "$path/KEEP" ] || grep -qF -- "$name" <<<"$checkpoints"; then cat=checkpoint
        elif [ -d "$path/public/utility/maps/library" ] || [ -d "$path/public/utility/library/files" ]; then cat=full-site
        elif [ -d "$path" ] && [ -z "$(find "$path" -type f -print -quit)" ]; then cat=empty
        else cat=routine
        fi
        printf '%s\t%s\t%s\t%s\n' "$cat" "$age" "$(du -sh "$path" | cut -f1)" "$name"
    done
}

retention() {
    local apply=0
    [ "${1:-}" = "--apply" ] && apply=1
    [ -d "$ROOT" ] || die "no backup directory at $ROOT"
    local list routine_seen=0 cands=()
    list=$(classify)
    echo "Dev backups in $ROOT (keep newest $KEEP_ROUTINE routine and anything < $KEEP_DAYS days):"
    while IFS=$'\t' read -r cat age size name; do
        local verdict=keep
        case $cat in
            empty) verdict=REMOVE ;;
            routine)
                routine_seen=$((routine_seen + 1))
                if [ "$routine_seen" -gt "$KEEP_ROUTINE" ] && [ "$age" -ge "$KEEP_DAYS" ]; then verdict=REMOVE; fi ;;
            full-site) verdict="keep (operator: could be slimmed)" ;;
        esac
        printf '  %-10s %4sd %7s  %-8s %s\n' "$cat" "$age" "$size" "${verdict%% *}" "$name"
        [ "$verdict" = REMOVE ] && cands+=("$name")
    done <<<"$list"
    echo
    echo "Total: $(du -sh "$ROOT" | cut -f1). Removal candidates: ${#cands[@]}."
    if [ "$apply" -eq 0 ]; then
        echo "Dry run - nothing removed. Re-run with --apply to remove the candidates above."
        return 0
    fi
    local n
    for n in "${cands[@]}"; do
        [[ $n =~ $NAME_RE ]] || die "refusing odd name: $n"
        rm -r -- "${ROOT:?}/${n:?}"
        echo "removed $n"
    done
}

case "${1:-}" in
    snapshot) shift; snapshot "$@" ;;
    retention) shift; retention "$@" ;;
    *) sed -n '2,8p' "$0"; exit 2 ;;
esac
