# Secure administration and future Wi-Fi uplink credentials

Status (2026-12-04, late night): **phases 0-2 implemented and tested in
the repo; HTTPS admin is NOT yet installed on the box** (needs
`sudo ./setup_piratebox_admin_tls.sh install`, then operator enrolment,
then `enforce`). §6-§9 describe what was built.

## 1. The problem, as it is today (confirmed live)

- `/admin/` is protected by nginx HTTP Basic auth over **plain HTTP**.
  Basic auth is base64, not encryption, and the browser re-sends it on
  every request.
- The admin site answers on every interface, including the open visitor
  Wi-Fi: `http://10.0.0.1/admin/` returns `401` (password prompt), checked
  by `tools/network_isolation_check.sh`.
- **Consequence:** whenever the operator uses admin from a phone on the
  PirateBox Wi-Fi, anyone in radio range with a capture tool can read the
  admin password. At home the risk is small; at a campsite, shelter or
  event it is real.
- Mesh radio administration already refuses the visitor Wi-Fi for this
  reason (`piratebox_mesh_operator_net_ok`, Ethernet-only unless the
  operator overrides). The rest of admin did not.
- Future FieldSync Wireless Uplink needs the operator to type a *third
  party's* Wi-Fi password (a hotel's). That must never cross the open
  network in the clear.
- SSH is already safe: it is refused from every interface except eth0 and
  loopback (live `/etc/nftables.conf`).

## 2. Options considered

| Option | Protects credentials on open Wi-Fi | Cost / risk on this box | Verdict |
|---|---|---|---|
| A. Ethernet/SSH-only administration | Yes (never on Wi-Fi) | None; already true for SSH and mesh | **Baseline - keep** |
| B. Local HTTPS admin endpoint (self-signed, on-box CA) | Yes, once the device trusts the certificate | One nginx `server` on 443 for `/admin` only; `openssl` already installed; one browser warning per device unless the cert is installed | **Recommended** |
| C. Second, WPA2-protected operator SSID on the ALFA | Yes (link-layer encryption) | hostapd multi-BSS on mt76x2u, more DHCP scope, touches the AP that visitors depend on; WPA2-PSK shared key | Later, only if B proves awkward |
| D. Public CA certificate (Let's Encrypt etc.) | Yes, no warnings | Needs a real domain and internet to issue/renew; breaks the offline-first rule | Rejected |
| E. Rely on Basic auth + "be careful" | No | - | Rejected (this is today) |

Captive-portal compatibility: B and C leave the visitor portal exactly as
it is (plain HTTP on port 80; captive-portal mini-browsers never see
HTTPS). Only the operator's admin URL changes.

## 3. Recommendation

1. **Ethernet and SSH stay the primary management path** (A). Wi-Fi uplink
   profiles are prepared in advance over Ethernet/SSH whenever possible;
   in the field the admin page then only *selects* a saved profile, which
   reveals nothing.
2. **Add a local HTTPS admin endpoint** (B) for the cases where Wi-Fi admin
   is genuinely needed (hotel password entered on the spot, mesh radio
   admin from a phone):
   - certificate generated **on the box** at install time (`openssl`, 10-year
     self-signed, private key `0600 root`), SANs `10.0.0.1`, `piratebox`,
     `piratebox.local`;
   - its SHA-256 fingerprint shown on the OLED status page and in admin over
     Ethernet, so the operator can check it once when accepting the warning
     (trust-on-first-use, verified out of band);
   - nginx serves `/admin` and `/mesh/` operator actions **only** on 443;
     on port 80 they redirect to HTTPS (visitor pages untouched);
   - Basic auth stays as the password mechanism, but now only inside TLS.
     A later step can switch to a session cookie marked `Secure`.
3. **Credential storage for Wi-Fi uplinks:** NetworkManager system
   connections (`/etc/NetworkManager/system-connections/*.nmconnection`,
   `0600 root`). The web layer passes a passphrase exactly once, over
   HTTPS, to a narrow root helper (fixed argv, validated SSID/PSK length,
   never logged, never echoed back, never written by PHP). FieldSync only
   learns "uplink up/down".
4. **Separation of services:** public pages on 80 (all interfaces), admin
   on 443 (pb-ap and eth0), SSH on eth0 only; with the field firewall
   profile, eth0 management (22/80/443) closes on untrusted networks.
5. **Onboard Wi-Fi as uplink** (`wlan0`, today unmanaged in NetworkManager)
   is enabled only after 1-4, in its own supervised change with rollback.
   The ALFA stays the dedicated access point. No forwarding/NAT between
   them, ever by default.

## 4. Implementation sequence

| Phase | What | Disruptive? | Status |
|---|---|---|---|
| 0 | `includes/admin_channel.php`: classify each admin request (encrypted / local / visitor_wifi / ethernet); every admin page warns on the open Wi-Fi and on untrusted Ethernet | No | **Done 2026-12-04** (tests: `tools/test_admin_channel.php`) |
| 1 | Supervised field-firewall test (docs/NETWORK-ISOLATION-VALIDATION.md) | Yes - operator present | Firewall redesigned + real-packet tested in repo; supervised test pending |
| 2 | HTTPS endpoint: `setup_piratebox_admin_tls.sh install` (local CA, nginx 443 for admin, fingerprint on OLED/admin, enrolment page), port 80 unchanged | nginx reload only | **Built + tested in repo 2026-12-04**; install pending (operator sudo) |
| 3 | `setup_piratebox_admin_tls.sh enforce`: port-80 admin redirects before auth; password change; mesh operator gate accepts `encrypted` from Wi-Fi (built) | Changes how admin is reached | Built; run only after the operator has used HTTPS admin successfully |
| 4 | Wi-Fi uplink: `wlan0` ownership change, scan-on-request page, NM profiles via root helper, FieldSync uplink selection | Networking change; supervised | Planned (PROJECT-REVIEW-2026-12.md §3) |
| 5 | Optional operator SSID (option C) | AP change | Only if needed |

## 5. What was deliberately not done in phase 0

- No certificate, no nginx change, no firewall change, no `wlan0` change in
  this pass.
- Admin over the visitor Wi-Fi is **warned about, not blocked**: blocking it
  today would lock out the operator's phone with no secure alternative yet.
  Phase 3 offers the block once HTTPS exists.
- Real credentials are never written, logged or shown by any of this.

## 6. Phase 2 as built: local CA versus pinned self-signed certificate

| | Pinned self-signed server cert | **Device-local CA + server cert (chosen)** |
|---|---|---|
| Enrolment | Accept a warning per device, or install the server cert as trusted (not possible as a "root" on iOS/Android for a leaf) | Install one CA certificate per device, once |
| Renewal / new LAN IP | New cert = every device re-trusts | Re-sign with the same CA: **no re-enrolment** |
| iOS / Android | Repeated warnings; Chrome on Android cannot pin a leaf | Standard "install CA certificate" flows on both |
| Risk if a key leaks | Leaf key: impersonate PirateBox | CA key: limited by **name constraints** to `piratebox`, `piratebox.local`, private IPv4 - cannot impersonate any public site |
| Moving parts | One key | Two keys (CA key never read by nginx) |

Chosen because renewal and IP changes stay invisible to enrolled devices
and the name-constraint makes the main objection to "install a root CA"
moot. Verified: a certificate for `example.com` signed with the real CA key
fails verification ("permitted subtree violation") - `tools/test_admin_tls.py`.

**Parameters.** ECDSA P-256 for both (fast on the Pi 3, supported by
Windows, macOS, iOS, Android, Linux). CA: 10 years, `pathlen:0`, key usage
certSign/CRLsign only. Server: 800 days (Apple rejects TLS server
certificates over 825 days), `serverAuth`, SANs `piratebox`,
`piratebox.local`, `10.0.0.1` and the current private Ethernet address.
notBefore is backdated one day for client clock skew.

**Offline clock.** Certificates are checked by the *client's* clock, so
PirateBox's own clock only matters when issuing. `tools/admin_tls_certs.sh`
refuses to issue when the system year is before 2026 (an RTC reset would
otherwise produce certificates dated 1970). NTP was synchronised when this
was built; the RTC keeps it across offline boots.

**Keys and files.**

| Path | Mode | Who reads it |
|---|---|---|
| `/etc/piratebox/admin-ca/ca.key` | 0600, dir 0700 root | only the setup script (issuing) |
| `/etc/piratebox/admin-tls/server.key` | 0600, dir 0700 root | nginx master (root) at start/reload |
| `/etc/piratebox/admin-ca-public/{piratebox-admin-ca.crt,.cer,info.json}` | 0644 root | nginx (download), OLED |
| `/var/www/html/data/admin-tls-info.json` | 0644 www-data | web pages (display only) |

No key is ever in Git, in a backup made by the setup script, or readable
by www-data. The OLED reads the root-owned copy because `data/` is
writable by the web server - a compromised web process must not be able
to change the fingerprint the operator compares against.

**nginx.** A separate `:443` server serves `/admin/` only, behind the same
Basic Auth; every other path 302s back to HTTP, so the public site and the
captive portal are never HTTPS and no visitor ever meets a certificate.
**No HSTS** (it would force HTTPS for the whole hostname). Port 80's
`/admin/` block now lives in `/etc/nginx/snippets/piratebox-admin-http.conf`
- the *open* variant is byte-identical to the old inline block; the
*redirect* variant returns 302 in nginx's rewrite phase, before the auth
phase, so no password challenge is ever issued over HTTP.

**Resource cost.** One extra server block; TLS handshakes only when the
operator uses admin; `ssl_session_cache` 1 MB. No new process.

## 7. Enrolment and verification

1. Over SSH: `sudo ./setup_piratebox_admin_tls.sh install`. It prints the CA
   fingerprint and self-tests `https://piratebox/admin/` against the new CA
   (expects 401).
2. While HTTPS admin is not enforced, the OLED rotation includes **ADMIN
   CERT** with the full 64-character SHA-256 fingerprint (4 rows × 4 groups).
3. On each operator device: `http://10.0.0.1/admin-cert/` → download →
   compare the fingerprint the *device* shows with the OLED (or SSH
   `./setup_piratebox_admin_tls.sh status`) → install (per-platform steps on
   that page; iOS needs the extra "Certificate Trust Settings" switch).
4. Open `https://10.0.0.1/admin/` (Wi-Fi) or `https://piratebox.local/admin/`
   (home LAN): no warning, password prompt, admin page shows "This page:
   HTTPS".
5. When every device you use works: `sudo ./setup_piratebox_admin_tls.sh enforce`
   (refuses unless the HTTPS self-test passes), then change the admin
   password over SSH (`sudo ./setup_admin_password.sh`) - the old one has
   crossed plain HTTP many times.

The page's own copy of the fingerprint is marked as unverified: it came
over plain HTTP and an attacker on the network could replace both the file
and the page. The OLED and SSH are channels they cannot touch.

## 8. Renewal, replacement, recovery

- **Renew** (before the server certificate's expiry, ~800 days; or when the
  home LAN address changes): `sudo ./setup_piratebox_admin_tls.sh renew`.
  Same CA, no device changes. Previous pair kept as `*.prev`. The admin page
  shows the expiry date.
- **Replace the CA** (key suspected compromised, or devices lost):
  `sudo ./setup_piratebox_admin_tls.sh replace-ca`. Old CA moved to
  `/root/piratebox-admin-ca-retired-*` (kept, root-only); new CA + server
  cert; OLED shows the new fingerprint for 7 days. Remove the old
  "PirateBox Admin CA" from every device and enrol the new one. There is no
  CRL/OCSP: offline devices could not fetch one anyway; replacement plus
  removal from devices is the revocation mechanism, and name constraints
  bound the damage meanwhile.
- **Recovery** if HTTPS admin misbehaves after enforcement:
  `sudo ./setup_piratebox_admin_tls.sh unenforce` (over SSH or the HDMI
  console) restores HTTP admin. Ethernet + SSH remain the primary path
  throughout; nothing in this work touches SSH.
- Every nginx change by the script: backup → write → `nginx -t` → reload;
  a rejected configuration is restored automatically
  (`tools/test_setup_admin_tls.py` exercises that path).

## 9. Review of the admin surface (2026-12-04)

| Item | Finding / change |
|---|---|
| Authentication | nginx Basic Auth on `/admin/` (both ports); unchanged. Credentials now inside TLS on 443; never requested on 80 once enforced |
| Sessions | **Changed:** admin pages used PHP's default `PHPSESSID` (path `/`, shared with public pages, sent over HTTP). Now `PBADMIN` (HTTP) / `PBADMINS` (HTTPS), path `/admin/`, HttpOnly, SameSite=Strict, Secure on HTTPS, strict mode |
| CSRF | Every admin POST (index, FieldSync, mesh) already checks a per-session token with `hash_equals`; unchanged |
| Framing / caching | **Added:** `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `nosniff` on admin pages |
| Mesh operator actions | Ethernet-only before; now also allowed over HTTPS from Wi-Fi (the reason for the restriction was the plain-HTTP login) |
| Exposure on unfamiliar networks | Port 443 is in the field firewall's management chain: closed on untrusted Ethernet exactly like 80 and 22. Encryption does not open it |
| Cached Basic credentials | A browser that authenticated over HTTP before enforcement may resend them once on its next HTTP request; hence the password change at enforcement |
| Mesh guest/trusted tokens (`/mesh/`) | Public mesh page sessions still run over HTTP by design (guests are visitors); they grant no admin capability and are rate-limited server-side. Moving trusted-user sign-in to HTTPS is a later option |

**Limitations.** Trust-on-first-use relies on the operator actually
comparing the fingerprint. Basic Auth has no lockout (nginx); brute force
over Wi-Fi is bounded only by password strength - use a long one. The CA
is per device: a second PirateBox has its own CA.

## 10. Enrolment usability and HTTP guard (2026-12-05)

Desktop (Brave) enrolment confirmed by the operator; phone and laptop
pending. Changes, all inert for visitors (no public page changed):

- **HTTP guard (not enforcement).** On port 80, a request for `/admin/`
  that carries no `Authorization` header and no `pb_admin_http` cookie is
  redirected (rewrite phase, before `auth_basic`) to
  `/admin-cert/?from=http-admin`. That page offers **Open HTTPS admin** and
  a deliberate **Continue over HTTP (unencrypted)**, which sets
  `pb_admin_http=1` (path `/admin/`, HttpOnly, SameSite=Lax, 12 h, no
  secret) and goes to `/admin/` as before. So a password is never
  requested over HTTP by accident, while HTTP admin keeps working until
  `enforce`. Applied to the nested `.php` location too (rewrite directives
  are not inherited). A browser already holding cached Basic credentials
  goes straight through (it sends `Authorization`).
- **Password-free trust check.** `https://<host>/tls-check` (no auth,
  `Access-Control-Allow-Origin: *`, no-store) returns a fixed string. The
  enrolment page `fetch()`es it: a browser cannot click through a
  certificate warning from script, so success = "this device trusts the
  PirateBox CA". Shown on the guard landing and in step 4.
- **Maintenance notes on the admin page:** server certificate expired or
  expiring within 60 days → renew instruction; admin reached on a private
  address not in the certificate (home LAN address changed) → renew or
  use `piratebox.local`. Renewal keeps the CA: **no device re-enrols**.
- Tests: `tools/test_admin_tls.py` runs the real nginx files in a private
  nginx (guard: first visit 302 with no password challenge, `.php` covered,
  cookie → 401 as before, credentials → 200; `/tls-check` 200 with the CA,
  fails without it); `tools/test_admin_channel.php` (notes, cookie scope,
  Host validation).

**Needs** `sudo ./setup_piratebox_admin_tls.sh install` (re-run is safe:
keeps CA, server cert and enforcement state; only nginx files change).

**Platform notes reviewed.** Android (Chrome honours user CAs), iOS (two
steps: profile + Certificate Trust Settings), Windows (Current User →
Trusted Root; Firefox separate), macOS (login keychain, Always Trust),
Linux (Chrome/Firefox stores or `update-ca-certificates`) - all on the
enrolment page. Name-constrained CAs are honoured by current versions of
all of these.

**CA key backup - deliberately none.** If the SD card dies, the CA key is
lost with it and every device re-enrols once (`install` on a fresh card
creates a new CA). Copying the key off the box would create a second,
long-lived place to steal it from; re-enrolling a handful of operator
devices is cheaper than protecting that copy. The public CA certificate
and fingerprint are not secret.

**Offline:** nothing in this path needs the internet; clients check
certificates with their own clocks; PirateBox's clock matters only when
issuing (guarded against a reset clock).

**Unchanged:** enforcement and the password change wait for the
operator's approval after phone and laptop enrolment.


## 11. Pace limit, shared headers and the SSH-tunnel route (2026-12-21)

Part of `docs/WEB-SECURITY.md` (installed by `tools/install_web_security.sh`,
not yet on the box at the time of writing). For the admin area:

- **Pace limit on `/admin/`**, both ports and both port-80 variants: 3
  requests a second per address, bursts of 40, then `429`. This replaces
  "no limit at all" in the section 9 limitations; it is still not a lockout
  (Basic Auth gives nginx no failure signal without extra software), so a
  long password and the password change at enforcement remain essential.
- **Shared definitions.** The TLS site and both admin snippets now refer to
  `conf.d/piratebox-security.conf` (rate zone, local-address map) and the
  headers snippet. `setup_piratebox_admin_tls.sh` installs both from the repo
  on every action and backs them up and restores them with the rest, so
  `install`, `enforce`, `unenforce`, `renew` and `replace-ca` can never leave
  a site referring to a missing definition.
- **The SSH-tunnel route.** In the redirect (enforced) variant, a request from
  the box itself (127.0.0.1 or ::1) is not redirected: `ssh -L
  8080:127.0.0.1:80 moose@<box>` then `http://localhost:8080/admin/` still
  reaches admin over HTTP, password required, carried inside SSH. This is the
  way back in that needs no certificate. Visitors' addresses can never be
  127.x (kernel `route_localnet=0`, no NAT to loopback). The `enforce`
  self-check still expects `302` from `http://10.0.0.1/admin/`, since that
  request does not come from loopback.
- Enforcement itself is unchanged and still separate: confirm HTTPS admin
  works on your devices, then `sudo ./setup_piratebox_admin_tls.sh enforce`,
  then `sudo ./setup_admin_password.sh`.
