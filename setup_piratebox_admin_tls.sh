#!/usr/bin/env bash
# HTTPS administration for PirateBox (docs/SECURE-ADMIN-DESIGN.md §6-8).
#
#   sudo ./setup_piratebox_admin_tls.sh install     CA + server cert + nginx :443 for /admin/
#                                                   (HTTP admin keeps working - nothing removed)
#   sudo ./setup_piratebox_admin_tls.sh enforce     only after you have used https admin
#                                                   successfully: HTTP /admin/ -> redirect
#   sudo ./setup_piratebox_admin_tls.sh unenforce   recovery: HTTP admin back as before
#   sudo ./setup_piratebox_admin_tls.sh renew       new server cert, same CA (no re-enrolment)
#   sudo ./setup_piratebox_admin_tls.sh replace-ca  new CA (lost/compromised key) - devices re-enrol
#        ./setup_piratebox_admin_tls.sh status      fingerprints, expiry, mode (no sudo needed)
#
# Every nginx change: back up -> write -> `nginx -t` -> reload (not restart:
# open connections, including visitors, are kept). If the test fails the
# previous files are restored and nginx is left untouched. The public site
# and captive portal stay plain HTTP in every mode.
#
# Files:
#   /etc/piratebox/admin-ca/ca.key            CA private key (0600, dir 0700) - nginx never reads it
#   /etc/piratebox/admin-ca/ca.crt
#   /etc/piratebox/admin-tls/server.key       server key (0600, dir 0700; read by nginx master as root)
#   /etc/piratebox/admin-tls/server-chain.crt
#   /etc/piratebox/admin-ca-public/           CA cert (.crt PEM, .cer DER) + info.json (root-owned;
#                                             served at /piratebox-admin-ca.crt; read by the OLED)
#   /var/www/html/data/admin-tls-info.json    convenience copy for web pages (not authoritative)
#   /etc/nginx/snippets/piratebox-admin-http.conf   which port-80 /admin/ variant is live
# Backups: /home/moose/piratebox-backups/admin-tls-<action>-<time>/ (nginx files only;
# private keys are never copied anywhere).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CERTS="$REPO_DIR/tools/admin_tls_certs.sh"
# T is empty in real use. tools/test_setup_admin_tls.py sets it to a temp
# root (with fake nginx/systemctl/curl on PATH) to exercise this script's
# own control flow, including the restore-on-failure path.
T=${PIRATEBOX_TLS_TEST_ROOT:-}
CA_DIR=$T/etc/piratebox/admin-ca
TLS_DIR=$T/etc/piratebox/admin-tls
PUB_DIR=$T/etc/piratebox/admin-ca-public
WEB_INFO=$T/var/www/html/data/admin-tls-info.json
SNIP=$T/etc/nginx/snippets/piratebox-admin-http.conf
SITE=$T/etc/nginx/sites-available/piratebox-admin-tls
SITE_LINK=$T/etc/nginx/sites-enabled/piratebox-admin-tls
DEFAULT=$T/etc/nginx/sites-available/default
# Shared web security settings these sites use (docs/WEB-SECURITY.md); kept in
# step with the repo on every action, so a site file never refers to a
# definition the live nginx lacks.
SECCONF=$T/etc/nginx/conf.d/piratebox-security.conf
SECHDRS=$T/etc/nginx/snippets/piratebox-security-headers.conf
OPERATOR=${PIRATEBOX_USER:-moose}   # the account that owns the project folder
BACKUP_ROOT=${T:+$T/backups}
BACKUP_ROOT=${BACKUP_ROOT:-/home/$OPERATOR/piratebox-backups}
action=${1:-}

need_root() { [ -n "$T" ] || [ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }; }
own() { [ -n "$T" ] || chown "$@"; }   # ownership only in real use

lan_ip() {   # the Ethernet address, only if private, for the certificate's SAN list
    ip -4 -o addr show dev eth0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1 \
        | grep -E '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' || true
}

write_info() {   # $1 = enforced true|false, $2 = oled_until epoch (0 = none)
    local tmp
    tmp=$(mktemp)
    bash "$CERTS" info "$PUB_DIR" "$TLS_DIR" | python3 -c '
import json, sys
d = json.load(sys.stdin); d["enforced"] = sys.argv[1] == "true"; d["oled_until"] = int(sys.argv[2])
print(json.dumps(d))' "$1" "$2" > "$tmp"
    install -m 0644 "$tmp" "$PUB_DIR/info.json"; own root:root "$PUB_DIR/info.json"
    mkdir -p "$(dirname "$WEB_INFO")"
    install -m 0644 "$tmp" "$WEB_INFO"; own www-data:www-data "$WEB_INFO"
    rm -f "$tmp"
}

enforced_now() { [ -f "$SNIP" ] && grep -q 'return 302 https' "$SNIP" && echo true || echo false; }

BACKUP=""
backup_nginx() {
    BACKUP="$BACKUP_ROOT/admin-tls-$1-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$BACKUP"
    local f
    for f in "$DEFAULT" "$SNIP" "$SITE" "$SECCONF" "$SECHDRS"; do [ -e "$f" ] && cp -a "$f" "$BACKUP/"; done
    [ -L "$SITE_LINK" ] && echo yes > "$BACKUP/site-was-enabled"
    own -R "$OPERATOR:$OPERATOR" "$BACKUP"
    echo "  nginx files backed up to $BACKUP"
}
restore_nginx() {
    echo "  restoring previous nginx files" >&2
    cp -a "$BACKUP/default" "$DEFAULT"
    if [ -e "$BACKUP/piratebox-admin-http.conf" ]; then cp -a "$BACKUP/piratebox-admin-http.conf" "$SNIP"; else rm -f "$SNIP"; fi
    if [ -e "$BACKUP/piratebox-admin-tls" ]; then cp -a "$BACKUP/piratebox-admin-tls" "$SITE"; else rm -f "$SITE"; fi
    [ -e "$BACKUP/site-was-enabled" ] || rm -f "$SITE_LINK"
    if [ -e "$BACKUP/piratebox-security.conf" ]; then cp -a "$BACKUP/piratebox-security.conf" "$SECCONF"; else rm -f "$SECCONF"; fi
    if [ -e "$BACKUP/piratebox-security-headers.conf" ]; then cp -a "$BACKUP/piratebox-security-headers.conf" "$SECHDRS"; else rm -f "$SECHDRS"; fi
}
install_shared() {
    mkdir -p "$(dirname "$SECCONF")" "$(dirname "$SECHDRS")"
    install -m 0644 "$REPO_DIR/etc/nginx/conf.d/piratebox-security.conf" "$SECCONF"
    install -m 0644 "$REPO_DIR/etc/nginx/snippets/piratebox-security-headers.conf" "$SECHDRS"
}
test_and_reload() {
    local out
    if out=$(nginx -t 2>&1); then
        systemctl reload nginx
        echo "  nginx reloaded"
    else
        printf '%s\n' "$out" | sed 's/^/  nginx: /' >&2
        restore_nginx
        nginx -t >/dev/null 2>&1 && systemctl reload nginx
        echo "FAILED: nginx rejected the new configuration; previous configuration restored." >&2
        exit 1
    fi
}

https_selftest() {   # proves TLS + auth answer locally, with the CA as the only trust anchor
    local code
    code=$(curl -s -o /dev/null -w '%{http_code}' -m 8 --cacert "$PUB_DIR/piratebox-admin-ca.crt" \
        --resolve piratebox:443:10.0.0.1 https://piratebox/admin/ 2>/dev/null || true)
    echo "  https://piratebox/admin/ (verified against the PirateBox CA): HTTP $code"
    [ "$code" = 401 ]
}

case "$action" in
install)
    need_root
    for f in "$CERTS" "$REPO_DIR/etc/nginx/sites-available/default" "$REPO_DIR/etc/nginx/sites-available/piratebox-admin-tls" \
             "$REPO_DIR/etc/nginx/snippets/piratebox-admin-http-open.conf"; do
        [ -r "$f" ] || { echo "missing $f" >&2; exit 1; }
    done
    if [ -z "$T" ] && ss -ltnH 'sport = :443' | grep -q .; then
        [ -L "$SITE_LINK" ] || { echo "something else already listens on port 443 - not touching it" >&2; exit 1; }
    fi
    echo "== Certificates =="
    if [ -e "$CA_DIR/ca.key" ]; then echo "  CA exists - keeping it (devices stay enrolled)"; else bash "$CERTS" ca "$CA_DIR" "$PUB_DIR"; fi
    [ -e "$TLS_DIR/server.key" ] && echo "  server certificate exists - keeping it (use 'renew' to reissue)" \
        || bash "$CERTS" server "$CA_DIR" "$TLS_DIR" $(lan_ip)
    bash "$CERTS" publish "$CA_DIR" "$PUB_DIR"
    echo "== nginx =="
    backup_nginx install
    install_shared
    mode=$(enforced_now)
    mkdir -p "$(dirname "$SNIP")" "$(dirname "$DEFAULT")"
    [ "$mode" = true ] || install -m 0644 "$REPO_DIR/etc/nginx/snippets/piratebox-admin-http-open.conf" "$SNIP"
    install -m 0644 "$REPO_DIR/etc/nginx/sites-available/default" "$DEFAULT"
    install -m 0644 "$REPO_DIR/etc/nginx/sites-available/piratebox-admin-tls" "$SITE"
    mkdir -p "$(dirname "$SITE_LINK")"; ln -sfn "$SITE" "$SITE_LINK"
    test_and_reload
    write_info "$mode" 0
    https_selftest || echo "  WARNING: self-test did not get the expected 401 - HTTP admin is unchanged; investigate before enforcing."
    echo
    echo "Installed. HTTP admin still works: a first plain-HTTP visit lands on /admin-cert/ (HTTPS link + trust check, or one click to continue over HTTP)."
    bash "$0" status
    echo
    echo "Next: enrol a device (http://10.0.0.1/admin-cert/), compare the fingerprint with the"
    echo "OLED 'ADMIN CERT' page, open https://10.0.0.1/admin/. Only then: sudo $0 enforce"
    ;;
enforce)
    need_root
    [ -L "$SITE_LINK" ] && [ -r "$TLS_DIR/server.key" ] || { echo "not installed - run install first" >&2; exit 1; }
    https_selftest || { echo "HTTPS admin is not answering correctly - refusing to enforce." >&2; exit 1; }
    backup_nginx enforce
    install_shared
    install -m 0644 "$REPO_DIR/etc/nginx/snippets/piratebox-admin-http-redirect.conf" "$SNIP"
    test_and_reload
    write_info true 0
    code=$(curl -s -o /dev/null -w '%{http_code}' -m 5 http://10.0.0.1/admin/ 2>/dev/null || true)
    echo "  http://10.0.0.1/admin/ now answers $code (expect 302 to https)"
    echo
    echo "Enforced: the admin password is no longer requested over HTTP."
    echo "Because it was sent over plain HTTP before today, change it now over SSH:"
    echo "  sudo ./setup_admin_password.sh"
    echo "Undo at any time (e.g. if a device can't use HTTPS): sudo $0 unenforce"
    ;;
unenforce)
    need_root
    backup_nginx unenforce
    install_shared
    install -m 0644 "$REPO_DIR/etc/nginx/snippets/piratebox-admin-http-open.conf" "$SNIP"
    test_and_reload
    [ -r "$PUB_DIR/piratebox-admin-ca.crt" ] && write_info false 0
    echo "HTTP admin restored (password over plain HTTP again - prefer Ethernet)."
    ;;
renew)
    need_root
    bash "$CERTS" server "$CA_DIR" "$TLS_DIR" $(lan_ip)
    backup_nginx renew
    install_shared
    test_and_reload
    write_info "$(enforced_now)" 0
    https_selftest || echo "  WARNING: self-test failed - previous key/cert are kept as *.prev in $TLS_DIR"
    ;;
replace-ca)
    need_root
    old="$T/root/piratebox-admin-ca-retired-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$(dirname "$old")"
    [ -d "$CA_DIR" ] && mv "$CA_DIR" "$old" && chmod 0700 "$old" && echo "  old CA moved to $old (root only) - remove it from enrolled devices"
    bash "$CERTS" ca "$CA_DIR" "$PUB_DIR"
    bash "$CERTS" server "$CA_DIR" "$TLS_DIR" $(lan_ip)
    backup_nginx replace-ca
    install_shared
    test_and_reload
    # Re-enrolment needed: show the new fingerprint on the OLED for 7 days.
    write_info "$(enforced_now)" "$(( $(date +%s) + 7 * 86400 ))"
    https_selftest || true
    echo "New CA. Every device must remove the old 'PirateBox Admin CA' and install the new one."
    ;;
status)
    if [ -r "$PUB_DIR/info.json" ]; then
        python3 - "$PUB_DIR/info.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print("HTTPS admin: installed; HTTP admin:", "redirected to HTTPS (enforced)" if d.get("enforced") else "still open (not enforced)")
print("CA SHA-256:     ", d.get("ca_sha256"))
print("CA expires:     ", d.get("ca_not_after"))
print("Server SHA-256: ", d.get("server_sha256"))
print("Server expires: ", d.get("server_not_after"), " (renew before then: sudo ./setup_piratebox_admin_tls.sh renew)")
print("Server names:   ", d.get("server_san"))
PY
    else
        echo "HTTPS admin: not installed"
    fi
    ;;
*)
    sed -n '2,11p' "$0"; exit 2 ;;
esac
