#!/usr/bin/env bash
# PirateBox admin TLS: a device-local certificate authority and the HTTPS
# server certificate it signs (docs/SECURE-ADMIN-DESIGN.md §6).
#
#   tools/admin_tls_certs.sh ca     CA_DIR PUB_DIR           new CA (refuses to overwrite)
#   tools/admin_tls_certs.sh server CA_DIR TLS_DIR [IP...]   new server cert + key
#   tools/admin_tls_certs.sh info   PUB_DIR TLS_DIR          fingerprints / expiry (JSON)
#
# Called as root by setup_piratebox_admin_tls.sh with the real paths; runs
# unprivileged in tests with temp dirs. Pure OpenSSL, no network.
#
# Design:
#  - ECDSA P-256 everywhere (fast on a Pi 3, accepted by Windows, macOS,
#    iOS, Android, Linux).
#  - CA: 10 years, pathlen 0, keyCertSign/cRLSign only, and CRITICAL name
#    constraints - it can only ever vouch for "piratebox", "piratebox.local"
#    (and their subdomains) and private IPv4 addresses. A stolen CA key
#    therefore cannot impersonate any public site to the operator's devices.
#  - Server cert: 800 days (under Apple's 825-day limit for TLS server
#    certificates), serverAuth, SANs piratebox / piratebox.local / 10.0.0.1
#    plus any private IPv4 given (e.g. the home-LAN Ethernet address).
#    Renewal re-signs with the same CA: devices do not re-enrol.
#  - notBefore backdated one day so a client clock slightly behind still
#    accepts it. Refuses to run when the system clock is implausible
#    (before 2026), because a certificate dated 1970 would be unusable.
#  - Private keys: 0600 in 0700 directories; the CA key never leaves CA_DIR
#    and nginx is never pointed at it.
set -euo pipefail
umask 077

die() { echo "admin_tls_certs: $*" >&2; exit 1; }
need_clock() {
    local y; y=$(date -u +%Y)
    [ "$y" -ge 2026 ] || [ "${PIRATEBOX_TLS_CLOCK_OK:-}" = 1 ] || die "system clock says $y - set the time (NTP/RTC) first, or PIRATEBOX_TLS_CLOCK_OK=1"
}
nb() { date -u -d '-1 day' +%Y%m%d%H%M%SZ; }
fp() { openssl x509 -in "$1" -noout -fingerprint -sha256 | cut -d= -f2; }

ca() {
    local ca_dir=$1 pub_dir=$2
    [ ! -e "$ca_dir/ca.key" ] || die "$ca_dir/ca.key exists - use replace-ca in the setup script to make a new CA"
    need_clock
    mkdir -p "$ca_dir" "$pub_dir"; chmod 0700 "$ca_dir"; chmod 0755 "$pub_dir"
    openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$ca_dir/ca.key" 2>/dev/null
    chmod 0600 "$ca_dir/ca.key"
    local cn; cn="PirateBox Admin CA $(hostname -s 2>/dev/null || echo piratebox) $(date -u +%Y-%m-%d)"
    openssl req -x509 -new -key "$ca_dir/ca.key" -sha256 -subj "/O=PirateBox (this device only)/CN=$cn" \
        -not_before "$(nb)" -days 3650 \
        -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
        -addext "keyUsage=critical,keyCertSign,cRLSign" \
        -addext "subjectKeyIdentifier=hash" \
        -addext "nameConstraints=critical,permitted;DNS:piratebox,permitted;DNS:piratebox.local,permitted;IP:10.0.0.0/255.0.0.0,permitted;IP:172.16.0.0/255.240.0.0,permitted;IP:192.168.0.0/255.255.0.0" \
        -out "$ca_dir/ca.crt"
    chmod 0644 "$ca_dir/ca.crt"
    publish "$ca_dir" "$pub_dir"
    echo "CA created. SHA-256 fingerprint: $(fp "$ca_dir/ca.crt")"
}

publish() {   # public copies: PEM (.crt) for most systems, DER (.cer) for Windows/Android pickers
    local ca_dir=$1 pub_dir=$2
    mkdir -p "$pub_dir"; chmod 0755 "$pub_dir"
    install -m 0644 "$ca_dir/ca.crt" "$pub_dir/piratebox-admin-ca.crt"
    openssl x509 -in "$ca_dir/ca.crt" -outform DER -out "$pub_dir/piratebox-admin-ca.cer"
    chmod 0644 "$pub_dir/piratebox-admin-ca.cer"
}

server() {
    local ca_dir=$1 tls_dir=$2; shift 2
    [ -r "$ca_dir/ca.key" ] && [ -r "$ca_dir/ca.crt" ] || die "no CA in $ca_dir"
    need_clock
    local san="DNS:piratebox,DNS:piratebox.local,IP:10.0.0.1" ip
    for ip in "$@"; do
        [[ $ip =~ ^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)[0-9.]+$ ]] || die "not a private IPv4 address: $ip"
        [ "$ip" = 10.0.0.1 ] || san="$san,IP:$ip"
    done
    mkdir -p "$tls_dir"; chmod 0700 "$tls_dir"
    local tmp; tmp=$(mktemp -d "$tls_dir/.new.XXXXXX")
    openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$tmp/server.key" 2>/dev/null
    openssl req -new -key "$tmp/server.key" -subj "/O=PirateBox/CN=piratebox" -out "$tmp/server.csr"
    printf '%s\n' "basicConstraints=critical,CA:FALSE" "keyUsage=critical,digitalSignature" \
        "extendedKeyUsage=serverAuth" "subjectAltName=$san" \
        "subjectKeyIdentifier=hash" "authorityKeyIdentifier=keyid" > "$tmp/ext.cnf"
    openssl x509 -req -in "$tmp/server.csr" -CA "$ca_dir/ca.crt" -CAkey "$ca_dir/ca.key" \
        -set_serial "0x$(openssl rand -hex 16)" -not_before "$(nb)" -days 800 -sha256 \
        -extfile "$tmp/ext.cnf" -out "$tmp/server.crt" 2>/dev/null
    openssl verify -CAfile "$ca_dir/ca.crt" "$tmp/server.crt" >/dev/null || die "new certificate does not verify"
    cat "$tmp/server.crt" "$ca_dir/ca.crt" > "$tmp/server-chain.crt"
    chmod 0600 "$tmp/server.key"; chmod 0644 "$tmp/server.crt" "$tmp/server-chain.crt"
    # Swap in as a set; the previous files are kept as *.prev for rollback.
    local f
    for f in server.key server.crt server-chain.crt; do
        [ -e "$tls_dir/$f" ] && mv -f "$tls_dir/$f" "$tls_dir/$f.prev"
        mv "$tmp/$f" "$tls_dir/$f"
    done
    rm -f "$tmp/server.csr" "$tmp/ext.cnf"; rmdir "$tmp"
    echo "Server certificate issued for $san, valid until $(openssl x509 -in "$tls_dir/server.crt" -noout -enddate | cut -d= -f2)"
}

info() {
    local pub_dir=$1 tls_dir=$2 ca=$1/piratebox-admin-ca.crt
    [ -r "$ca" ] || { echo '{"installed":false}'; return; }
    local srv=$tls_dir/server.crt
    printf '{"installed":true,"ca_sha256":"%s","ca_not_after":"%s"' "$(fp "$ca")" "$(openssl x509 -in "$ca" -noout -enddate | cut -d= -f2)"
    if [ -r "$srv" ]; then
        printf ',"server_sha256":"%s","server_not_after":"%s","server_san":"%s"' "$(fp "$srv")" \
            "$(openssl x509 -in "$srv" -noout -enddate | cut -d= -f2)" \
            "$(openssl x509 -in "$srv" -noout -ext subjectAltName | tail -n +2 | tr -d ' ')"
    fi
    printf ',"generated_at":%s}\n' "$(date +%s)"
}

case "${1:-}" in
    ca) [ $# -eq 3 ] || die "usage: ca CA_DIR PUB_DIR"; ca "$2" "$3" ;;
    server) [ $# -ge 3 ] || die "usage: server CA_DIR TLS_DIR [IP...]"; shift; server "$@" ;;
    publish) publish "$2" "$3" ;;
    info) info "$2" "$3" ;;
    *) sed -n '2,8p' "$0"; exit 2 ;;
esac
