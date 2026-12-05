# Secure administration and future Wi-Fi uplink credentials

Status (2026-12-04): **recommendation + phase 0 implemented**. Nothing in
the network configuration has changed.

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
| 1 | Supervised field-firewall test (docs/NETWORK-ISOLATION-VALIDATION.md) | Yes - operator present | Pending |
| 2 | HTTPS endpoint: `setup_piratebox_admin_tls.sh` (generate cert, nginx 443 server for admin, fingerprint on OLED/admin), tested first with port 80 unchanged | nginx reload; operator present | Planned |
| 3 | Redirect admin on port 80 to HTTPS; mesh operator gate accepts `encrypted` from Wi-Fi; optional "refuse admin over plain Wi-Fi" switch | Changes how admin is reached | Planned, operator decision |
| 4 | Wi-Fi uplink: `wlan0` ownership change, scan-on-request page, NM profiles via root helper, FieldSync uplink selection | Networking change; supervised | Planned (PROJECT-REVIEW-2026-12.md §3) |
| 5 | Optional operator SSID (option C) | AP change | Only if needed |

## 5. What is deliberately not done

- No certificate, no nginx change, no firewall change, no `wlan0` change in
  this pass.
- Admin over the visitor Wi-Fi is **warned about, not blocked**: blocking it
  today would lock out the operator's phone with no secure alternative yet.
  Phase 3 offers the block once HTTPS exists.
- Real credentials are never written, logged or shown by any of this.
