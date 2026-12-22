#!/bin/bash
#
# PirateBox web security settings (docs/WEB-SECURITY.md): installs or rolls
# back the nginx and PHP configuration for shared-file handling, response
# headers, the pace limit on admin password attempts and the public session
# cookie. Run as root, from the project folder:
#
#   sudo tools/install_web_security.sh --dry-run   # test on a scratch copy, change nothing
#   sudo tools/install_web_security.sh             # install
#   sudo tools/install_web_security.sh rollback    # put back the files from before the last install
#   sudo tools/install_web_security.sh status
#
# What it never does: enforce HTTPS admin (that stays a separate, deliberate
# step: setup_piratebox_admin_tls.sh enforce), restart a service (nginx and
# PHP are reloaded, which keeps connections), touch hostapd, dnsmasq, the
# firewall, uploads or any community data.
#
# Safety, in order:
#   1. The new nginx configuration is first checked (nginx -t) on a scratch
#      copy of the whole live /etc/nginx tree. A rejected configuration stops
#      here, before any live file changes.
#   2. Every file it will replace is backed up to
#      /home/<operator>/piratebox-backups/web-security-<time>/.
#   3. Live files are written, nginx -t runs on the real tree, nginx reloads.
#   4. The live site is checked over HTTP: home page, captive-portal answers,
#      assets, headers, the admin page (HTTP and, if installed, HTTPS).
#      Any failure restores the backup and reloads again - automatically.
#   5. Only then the PHP session settings: php-fpm8.4 -t, reload, and a real
#      request must show the new cookie flags; otherwise that one file is
#      removed again and PHP reloaded.
# The HTTP admin variant (open, or redirected to HTTPS) is kept exactly as it
# is: this script installs the same variant from the repo, never the other.
#
# Tests: tools/test_install_web_security.py (fake root) and
# tools/test_web_security.py (real nginx and PHP, unprivileged, high ports).

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T=${PIRATEBOX_WEBSEC_TEST_ROOT:-}
NGINX_DIR=$T/etc/nginx
DEFAULT=$NGINX_DIR/sites-available/default
SNIP=$NGINX_DIR/snippets/piratebox-admin-http.conf
SITE=$NGINX_DIR/sites-available/piratebox-admin-tls
SITE_LINK=$NGINX_DIR/sites-enabled/piratebox-admin-tls
SECCONF=$NGINX_DIR/conf.d/piratebox-security.conf
SECHDRS=$NGINX_DIR/snippets/piratebox-security-headers.conf
PHPINI=$T/etc/php/8.4/fpm/conf.d/99-piratebox-session.ini
CACERT=$T/etc/piratebox/admin-ca-public/piratebox-admin-ca.crt
OPERATOR=${PIRATEBOX_USER:-moose}
BACKUP_ROOT=${T:+$T/backups}
BACKUP_ROOT=${BACKUP_ROOT:-/home/$OPERATOR/piratebox-backups}
HOST=${PIRATEBOX_WEBSEC_HOST:-10.0.0.1}
NGINX_FILES=("$DEFAULT" "$SNIP" "$SITE" "$SECCONF" "$SECHDRS")

action=install
case "${1:-}" in
    ""|install) action=install ;;
    --dry-run|dry-run) action=dry-run ;;
    rollback|status) action=$1 ;;
    *) echo "usage: $0 [--dry-run|install|rollback [backup-dir]|status]" >&2; exit 2 ;;
esac

[ -n "$T" ] || [ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }
own() { [ -n "$T" ] || chown "$@"; }

variant() {   # which HTTP admin snippet is live: open | redirect | none
    if [ ! -f "$SNIP" ]; then echo none
    elif grep -q 'return 302 https' "$SNIP"; then echo redirect
    else echo open; fi
}
tls_installed() { [ -L "$SITE_LINK" ] && [ -f "$SITE" ]; }

# The repo file each live file comes from (empty: not ours to install now).
source_for() {
    case "$1" in
        "$DEFAULT") echo "$REPO_DIR/etc/nginx/sites-available/default" ;;
        "$SECCONF") echo "$REPO_DIR/etc/nginx/conf.d/piratebox-security.conf" ;;
        "$SECHDRS") echo "$REPO_DIR/etc/nginx/snippets/piratebox-security-headers.conf" ;;
        "$SNIP") case "$(variant)" in
                     redirect) echo "$REPO_DIR/etc/nginx/snippets/piratebox-admin-http-redirect.conf" ;;
                     *) echo "$REPO_DIR/etc/nginx/snippets/piratebox-admin-http-open.conf" ;;
                 esac ;;
        "$SITE") tls_installed && echo "$REPO_DIR/etc/nginx/sites-available/piratebox-admin-tls" || true ;;
    esac
}

# --- 1. scratch test: the whole live tree, new files on top, paths rewritten
scratch_test() {
    local tmp f src rel out
    tmp=$(mktemp -d /tmp/pb-websec-XXXXXX)
    cp -a "$NGINX_DIR" "$tmp/nginx"
    for f in "${NGINX_FILES[@]}"; do
        src=$(source_for "$f"); [ -n "$src" ] || continue
        rel=${f#"$NGINX_DIR"/}
        mkdir -p "$(dirname "$tmp/nginx/$rel")"
        cp "$src" "$tmp/nginx/$rel"
    done
    # Every absolute /etc/nginx/ reference now points into the copy: links
    # first (sites-enabled/* point at the live sites-available files), then
    # the text of every regular file.
    local l target
    while IFS= read -r -d '' l; do
        target=$(readlink "$l")
        case "$target" in "$NGINX_DIR"/*) ln -sfn "$tmp/nginx/${target#"$NGINX_DIR"/}" "$l" ;; esac
    done < <(find "$tmp/nginx" -type l -print0)
    find "$tmp/nginx" -type f -print0 | xargs -0 -r sed -i "s#$NGINX_DIR/#$tmp/nginx/#g"
    if out=$(nginx -t -c "$tmp/nginx/nginx.conf" 2>&1); then
        echo "  scratch copy: nginx accepts the new configuration"
        rm -rf -- "$tmp"; return 0
    fi
    printf '%s\n' "$out" | sed 's/^/  nginx: /' >&2
    rm -rf -- "$tmp"; return 1
}

# --- 2/3. backup, write, reload; restore on any failure
BACKUP=""
backup() {
    BACKUP="$BACKUP_ROOT/web-security-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$BACKUP"
    local f
    for f in "${NGINX_FILES[@]}" "$PHPINI"; do
        if [ -e "$f" ]; then cp -a "$f" "$BACKUP/"; else echo "$(basename "$f")" >> "$BACKUP/absent"; fi
    done
    variant > "$BACKUP/admin-variant"
    own -R "$OPERATOR:$OPERATOR" "$BACKUP"
    echo "  backup: $BACKUP"
}
restore() {   # $1 = backup dir; restores nginx files and the PHP ini exactly
    local b=$1 f name
    for f in "${NGINX_FILES[@]}" "$PHPINI"; do
        name=$(basename "$f")
        if [ -e "$b/$name" ]; then cp -a "$b/$name" "$f"
        elif grep -qx "$name" "$b/absent" 2>/dev/null; then rm -f "$f"; fi
    done
}
reload() { systemctl reload "$1"; }

# --- 4. live checks (from the box, over the visitor-network address)
code() { curl -s -o /dev/null -m 8 -w '%{http_code}' "$@" 2>/dev/null || echo 000; }
hdrs() { curl -s -o /dev/null -D - -m 8 "$@" 2>/dev/null | tr -d '\r' || true; }
CHECK_FAILS=0
expect() {   # label, expected, actual
    if [ "$2" = "$3" ]; then echo "  ok    $1"; else echo "  FAIL  $1 (expected $2, got $3)" >&2; CHECK_FAILS=$((CHECK_FAILS + 1)); fi
}
live_checks() {
    CHECK_FAILS=0
    local h
    expect "home page" 200 "$(code "http://$HOST/")"
    h=$(hdrs "http://$HOST/")
    expect "home page: nosniff header" yes "$(grep -qi '^x-content-type-options: nosniff' <<<"$h" && echo yes || echo no)"
    expect "home page: framing header" yes "$(grep -qi '^x-frame-options: sameorigin' <<<"$h" && echo yes || echo no)"
    expect "home page: no HSTS" no "$(grep -qi '^strict-transport-security' <<<"$h" && echo yes || echo no)"
    expect "captive probe /generate_204" 302 "$(code "http://$HOST/generate_204")"
    expect "captive probe /hotspot-detect.html" 302 "$(code "http://$HOST/hotspot-detect.html")"
    expect "captive portal API" 200 "$(code "http://$HOST/.well-known/captive-portal")"
    expect "stylesheet" 200 "$(code "http://$HOST/assets/styles.css")"
    h=$(hdrs "http://$HOST/assets/styles.css")
    expect "stylesheet: nosniff header" yes "$(grep -qi '^x-content-type-options: nosniff' <<<"$h" && echo yes || echo no)"
    expect "missing shared file is a 404" 404 "$(code "http://$HOST/uploads/pb-websec-check-does-not-exist")"
    case "$(variant)" in
        open)
            expect "HTTP admin, first visit: certificate page" 302 "$(code "http://$HOST/admin/")"
            expect "HTTP admin, after the certificate page: password asked" 401 "$(code -b pb_admin_http=1 "http://$HOST/admin/")" ;;
        redirect)
            expect "HTTP admin: sent to HTTPS" 302 "$(code "http://$HOST/admin/")" ;;
    esac
    if tls_installed; then
        expect "HTTPS admin: password asked, certificate valid" 401 \
            "$(code --cacert "$CACERT" --resolve "piratebox:443:$HOST" https://piratebox/admin/)"
    fi
    [ "$CHECK_FAILS" -eq 0 ]
}

install_nginx() {
    local f src
    for f in "${NGINX_FILES[@]}"; do
        src=$(source_for "$f"); [ -n "$src" ] || continue
        mkdir -p "$(dirname "$f")"
        install -m 0644 "$src" "$f"
    done
}

install_php() {
    mkdir -p "$(dirname "$PHPINI")"
    install -m 0644 "$REPO_DIR/etc/php/8.4/fpm/conf.d/99-piratebox-session.ini" "$PHPINI"
    local out
    if ! out=$(php-fpm8.4 -t 2>&1); then
        printf '%s\n' "$out" | sed 's/^/  php-fpm: /' >&2
        rm -f "$PHPINI"; echo "FAILED: PHP rejected the session settings; file removed, PHP not reloaded." >&2
        return 1
    fi
    reload php8.4-fpm
    sleep 1
    local c
    c=$(hdrs "http://$HOST/" | grep -i '^set-cookie: PHPSESSID' | head -n1 || true)
    if grep -qi 'httponly' <<<"$c" && grep -qi 'samesite=lax' <<<"$c"; then
        echo "  ok    public session cookie: HttpOnly, SameSite=Lax"
        return 0
    fi
    echo "  FAIL  public session cookie flags not seen (${c:-no cookie}); removing the file again" >&2
    rm -f "$PHPINI"; reload php8.4-fpm
    return 1
}

case "$action" in
dry-run)
    echo "HTTP admin is: $(variant) (kept as it is); HTTPS admin site: $(tls_installed && echo installed || echo 'not installed')"
    for f in "${NGINX_FILES[@]}"; do
        src=$(source_for "$f"); [ -n "$src" ] || continue
        if [ -e "$f" ] && cmp -s "$src" "$f"; then echo "  unchanged  $f"; else echo "  would write $f"; fi
    done
    if [ -e "$PHPINI" ] && cmp -s "$REPO_DIR/etc/php/8.4/fpm/conf.d/99-piratebox-session.ini" "$PHPINI"; then
        echo "  unchanged  $PHPINI"; else echo "  would write $PHPINI"; fi
    scratch_test || { echo "DRY RUN: nginx would reject this configuration. Nothing was changed." >&2; exit 1; }
    echo "DRY RUN: nothing was changed."
    ;;
install)
    echo "HTTP admin is: $(variant) (kept as it is); HTTPS admin site: $(tls_installed && echo installed || echo 'not installed')"
    scratch_test || { echo "FAILED before any change: nginx rejects the new configuration. Nothing was changed." >&2; exit 1; }
    backup
    install_nginx
    if ! out=$(nginx -t 2>&1); then
        printf '%s\n' "$out" | sed 's/^/  nginx: /' >&2
        restore "$BACKUP"
        echo "FAILED: nginx rejected the live configuration; previous files restored, nginx not reloaded." >&2
        exit 1
    fi
    reload nginx
    sleep 1
    echo "  nginx reloaded; checking the live site:"
    if ! live_checks; then
        restore "$BACKUP"
        nginx -t >/dev/null 2>&1 && reload nginx
        echo "FAILED: live checks did not pass; previous nginx files restored and nginx reloaded." >&2
        exit 1
    fi
    install_php || { echo "nginx part installed and checked; PHP session part NOT installed (see above)." >&2; exit 1; }
    echo
    echo "Installed. Backup and undo: sudo $0 rollback   (uses $BACKUP)"
    echo "HTTPS admin is NOT enforced by this script."
    ;;
rollback)
    b=${2:-$(ls -1d "$BACKUP_ROOT"/web-security-* 2>/dev/null | sort | tail -n1 || true)}
    [ -n "$b" ] && [ -d "$b" ] || { echo "no web-security backup found in $BACKUP_ROOT" >&2; exit 1; }
    echo "  restoring from $b"
    restore "$b"
    if ! out=$(nginx -t 2>&1); then
        printf '%s\n' "$out" | sed 's/^/  nginx: /' >&2
        echo "FAILED: nginx rejects the restored files; nothing reloaded. Files are in $b." >&2
        exit 1
    fi
    reload nginx
    reload php8.4-fpm
    echo "Rolled back and reloaded (nginx, PHP)."
    ;;
status)
    echo "HTTP admin: $(variant); HTTPS admin site: $(tls_installed && echo installed || echo 'not installed')"
    for f in "$SECCONF" "$SECHDRS" "$PHPINI"; do
        [ -e "$f" ] && echo "  present  $f" || echo "  absent   $f"
    done
    grep -q 'location \^~ /uploads/' "$DEFAULT" 2>/dev/null && echo "  shared-file rules: installed" || echo "  shared-file rules: not installed"
    ;;
esac
