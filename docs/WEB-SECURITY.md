# Web security settings

Status (2026-12-21): **installed on the box at 17:12 and verified live; HTTPS admin
enforced by the operator the same day and verified.** Installation is one operator
command (section 6); enforcement is a separate step of `setup_piratebox_admin_tls.sh`.

This document describes the protections themselves; it does not catalogue
weaknesses. The admin password and HTTPS admin are described in
`docs/SECURE-ADMIN-DESIGN.md`, Travel Mode in `docs/TRAVEL-MODE-DESIGN.md`.

## 1. What must keep working

Every rule below was checked against these, in tests and on a copy of the live
nginx tree:

- the public site over plain HTTP, with no certificate, on any device;
- the captive-portal answers phones and laptops use to open the welcome page
  (`/generate_204`, `/hotspot-detect.html`, `/.well-known/captive-portal`, ...);
- offline use: no rule loads anything from the internet;
- file sharing: every file can still be uploaded, listed and downloaded under
  its own name, and pictures, sound and video still open in the browser;
- administration, over HTTP and HTTPS, from a phone, laptop or SSH tunnel.

## 2. Shared files (`/uploads/`)

A file a visitor shares is content, never part of the PirateBox site:

| Rule | Effect |
|---|---|
| `location ^~ /uploads/` | Takes precedence over the PHP location: nothing in `uploads/` is ever executed |
| `Content-Disposition: attachment` for everything except pictures, sound and video | HTML, SVG, scripts, documents and archives are saved, not opened as pages. The list of extensions that open in the browser is the `map` in `etc/nginx/conf.d/piratebox-security.conf` |
| `Content-Security-Policy: sandbox` on every file | Even a file that opens in the browser runs no script and gets no access to the site, its cookies or its pages |
| `X-Content-Type-Options: nosniff` | The browser uses the declared type and does not guess |
| dotfiles refused | Upload staging files (`.incoming-*`) are never served |
| missing file → 404 | Instead of the home page |

Unchanged: file names, the upload page, the list on the home page, and the
`download` attribute it already used for most types.

## 3. Response headers

`etc/nginx/snippets/piratebox-security-headers.conf`, on every response of
both sites:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN` (other sites cannot frame PirateBox pages; the
  radio page's own frame of `/radio/` still works)
- `Referrer-Policy: same-origin`
- `Permissions-Policy: geolocation=(), camera=(), microphone=(), payment=(), usb=()`
  (no page uses these; fullscreen and clipboard are not restricted)

nginx drops inherited `add_header` lines in any location that sets its own, so
the snippet is included at server level **and** in each such location
(assets, captive-portal API, CA certificate, `/tls-check`, uploads).
`tools/test_web_security.py` checks each of them.

Deliberately **not** sent:

- **Strict-Transport-Security.** HSTS applies to a whole host name, every
  port: a browser would then refuse the public HTTP site and the captive
  portal, which visitors cannot reach over HTTPS. It would also make a
  certificate problem a lockout instead of a warning.
- **A full Content-Security-Policy for pages.** Pages still use inline styles
  and scripts; a strict policy needs that cleaned up first (development
  roadmap). Admin pages already send their own framing and caching headers.

## 4. Pace limit on admin password attempts

`limit_req zone=pbadmin` on `/admin/` on both ports: 3 requests a second per
address, with room for bursts of 40 (page loads, the OLED and LCD previews,
which poll every one and five seconds). Beyond that the answer is `429` until
the pace drops; a correct password works again a moment later. It applies to
the admin area only; the public site is untouched.

nginx Basic Auth cannot tell a wrong password from a right one before the
attempt, so this limits the pace of all admin requests rather than counting
failures; a lockout would need software that is not installed (no new
packages). The pace limit turns guessing from thousands of attempts a second
into a few; a long password does the rest. Change it at enforcement, as
`docs/SECURE-ADMIN-DESIGN.md` already says.

## 5. Public session cookie

`etc/php/8.4/fpm/conf.d/99-piratebox-session.ini` (separate from
`99-piratebox-security.ini`, which keeps its single purpose):

- `session.cookie_httponly = 1` - page scripts cannot read it (none do);
- `session.cookie_samesite = Lax` - other sites cannot make a visitor's
  browser send it with a form post; links and same-site requests unaffected;
- `session.use_strict_mode = 1` - PHP replaces session IDs it did not issue.

The admin (`PBADMIN`/`PBADMINS`) and mesh (`PBMESH`) sessions already set
these in code and are unchanged.

## 6. Installing, checking, undoing

```bash
cd ~/piratebox
sudo tools/install_web_security.sh --dry-run   # changes nothing
sudo tools/install_web_security.sh             # install
sudo tools/install_web_security.sh rollback    # undo the last install
sudo tools/install_web_security.sh status
```

What `install` does, in order (header of the script for detail):

1. Tests the new nginx configuration on a **scratch copy of the whole live
   `/etc/nginx` tree** (links re-pointed into the copy). Rejected: stop,
   nothing changed.
2. Backs up every file it will replace to
   `~/piratebox-backups/web-security-<time>/`, and notes which did not exist.
3. Writes the files, runs `nginx -t` on the real tree, **reloads** nginx
   (connections, SSH and the Wi-Fi are not interrupted).
4. Checks the live site from the box: home page and headers, two captive
   probes, the captive-portal API, the stylesheet, a missing shared file,
   the HTTP admin behaviour, and HTTPS admin with the CA. **Any failure:
   the backup is restored and nginx reloaded again, automatically.**
5. Installs the PHP session settings: `php-fpm8.4 -t`, reload, then a real
   request must show `HttpOnly` and `SameSite=Lax`; otherwise only that file
   is removed and PHP reloaded.

The HTTP admin variant stays exactly what it was: open stays open, redirected
stays redirected. `rollback` restores the newest backup (or the folder given)
exactly, removing files that did not exist before, then reloads both.

The web pages (Travel Mode, upload page) are deployed separately, with the
usual `sudo ./piratebox_deploy.sh`; the two parts do not depend on each other.

## 7. Never locked out of admin

| If... | Then |
|---|---|
| a check fails during install | automatic restore (section 6) |
| anything looks wrong afterwards | `sudo tools/install_web_security.sh rollback` |
| HTTPS admin fails after enforcement | `sudo ./setup_piratebox_admin_tls.sh unenforce` restores HTTP admin |
| no device trusts the certificate, or it expired | over SSH: `ssh -L 8080:127.0.0.1:80 moose@<box>`, then `http://localhost:8080/admin/` (write `127.0.0.1`, not `localhost`, in the `-L` part: nginx listens on IPv4 only) - even when HTTPS is enforced, a request from the box itself may use HTTP admin (password still required, carried inside SSH) |
| the Ethernet address changed (DHCP) | `https://piratebox.local/admin/` or `https://10.0.0.1/admin/` from the PirateBox Wi-Fi are always in the certificate; then `sudo ./setup_piratebox_admin_tls.sh renew` adds the new address |
| SSH itself is unavailable | HDMI keyboard and screen, then the same commands |

The local exception is safe because the kernel drops packets from outside
that claim a 127.x source (`route_localnet=0`) and no firewall rule rewrites
visitors' addresses to loopback (checked 2026-12-21).

## 8. Tests

| Test | What it runs |
|---|---|
| `tools/test_web_security.py` | real nginx + PHP-FPM, unprivileged, high ports, the repo's own files: 55 checks (sections 2-5, captive portal, both admin variants, SSH-tunnel route) |
| `tools/test_install_web_security.py` | installer control flow in a fake root: dry run changes nothing, variant kept, every failure path restores, rollback exact |
| `tools/test_admin_tls.py`, `tools/test_setup_admin_tls.py` | HTTPS admin, updated for the shared definitions and the local exception |
| `tools/test_travel_mode_web.php` | Travel Mode (see `docs/TRAVEL-MODE-DESIGN.md` section 8) |

Not tested: a real browser (none on the box); behaviour of the 429 page in
the admin previews under heavy use (the burst is sized for them).
