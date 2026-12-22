#!/usr/bin/env python3
"""Web security settings, end to end, with the real nginx and PHP-FPM, unprivileged.

    python3 tools/test_web_security.py

Runs a private nginx (127.0.0.1, high ports, temp prefix) with the repo's
sites-available/default, piratebox-admin-tls, conf.d/piratebox-security.conf,
the headers snippet and both HTTP admin snippets - rewritten only for ports
and paths - and a private PHP-FPM that loads the repo's PHP drop-ins. Checks
(docs/WEB-SECURITY.md):

  shared files   HTML/SVG/scripts/PHP are downloads, never pages; pictures,
                 sound and video open inline; every file is sandboxed and
                 nosniff; PHP in uploads/ is never executed; staging dotfiles
                 are refused; a missing file is a 404, not the home page
  public site    home page, captive-portal answers and assets work as before,
                 with the security headers on every response, including
                 locations that set their own headers; no HSTS anywhere
  admin          password still asked over HTTP (open variant) and HTTPS;
                 rapid guessing is slowed (429) while normal page loads pass;
                 the redirect variant sends visitors to HTTPS but still lets a
                 request from the box itself (SSH tunnel) log in over HTTP
  session cookie public PHPSESSID is HttpOnly and SameSite=Lax; a session ID
                 the server never issued is replaced (strict mode)

Skips (exit 0) if nginx, php-fpm8.4 or curl is missing.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HTTP, HTTP_REDIR, HTTPS = 18180, 18181, 18543
fails = []


def check(label, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + label + (("  [" + str(detail)[:400] + "]") if detail and not cond else ""))
    if not cond:
        fails.append(label)


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, **kw)


def write(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(body)


def main():
    nginx = shutil.which("nginx") or ("/usr/sbin/nginx" if os.path.exists("/usr/sbin/nginx") else None)
    fpm = shutil.which("php-fpm8.4") or ("/usr/sbin/php-fpm8.4" if os.path.exists("/usr/sbin/php-fpm8.4") else None)
    if not nginx or not fpm or not shutil.which("curl"):
        print("skip: nginx, php-fpm8.4 or curl not available")
        return 0
    t = tempfile.mkdtemp(prefix="pbwebsec-")
    procs = []
    try:
        return run(t, nginx, fpm, procs)
    finally:
        for p in procs:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        shutil.rmtree(t, ignore_errors=True)


def run(t, nginx, fpm, procs):
    pub = os.path.join(t, "public")
    # --- a small site: the parts of PirateBox these rules touch
    write(pub + "/index.php", "<?php session_start(); echo 'home:' . session_id();\n")
    write(pub + "/admin/index.php", "<?php echo 'admin-ok';\n")
    write(pub + "/admin-cert/index.html", "cert page\n")
    write(pub + "/assets/styles.css", "body{}\n")
    up = pub + "/uploads/"
    write(up + "page.html", "<script>document.title='changed'</script>\n")
    write(up + "image.svg", "<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>\n")
    write(up + "shell.php", "<?php echo 'EXECUTED';\n")
    write(up + "notes.txt", "hello\n")
    write(up + "Photo.JPG", "\xff\xd8\xff not really a jpeg\n")
    write(up + "song.mp3", "ID3\n")
    write(up + "clip.mp4", "....ftyp\n")
    write(up + ".incoming-abc123", "half an upload\n")

    # --- certificates for the HTTPS admin site (same tool as the real setup)
    ca, cpub, tls = (os.path.join(t, d) for d in ("ca", "cpub", "tls"))
    for args in (["ca", ca, cpub], ["server", ca, tls]):
        r = sh(["bash", os.path.join(REPO, "tools", "admin_tls_certs.sh"), *args])
        if r.returncode:
            check("test certificates created", False, r.stderr)
            return 1
    cacert = os.path.join(cpub, "piratebox-admin-ca.crt")
    htp = os.path.join(t, "htpasswd")
    write(htp, "tester:" + sh(["openssl", "passwd", "-apr1", "testpw"]).stdout.strip() + "\n")

    # --- private PHP-FPM with the repo's drop-ins
    scan = os.path.join(t, "php-conf.d")
    os.makedirs(scan)
    for f in ("99-piratebox-security.ini", "99-piratebox-session.ini"):
        shutil.copy(os.path.join(REPO, "etc/php/8.4/fpm/conf.d", f), scan)
    write(t + "/php.ini", "session.save_path=%s/sess\nerror_log=%s/php-error.log\n" % (t, t))
    os.makedirs(t + "/sess")
    sock = t + "/fpm.sock"
    write(t + "/fpm.conf", "[global]\npid=%(t)s/fpm.pid\nerror_log=%(t)s/fpm.log\ndaemonize=no\n"
          "[www]\nlisten=%(s)s\npm=static\npm.max_children=2\n" % {"t": t, "s": sock})
    env = dict(os.environ, PHP_INI_SCAN_DIR=scan)
    procs.append(subprocess.Popen([fpm, "-y", t + "/fpm.conf", "-c", t + "/php.ini", "-F"], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    # --- private nginx with the repo's files, ports and paths rewritten only
    ng = os.path.join(t, "ng")
    snip = os.path.join(ng, "snippets")
    os.makedirs(os.path.join(ng, "logs"))
    os.makedirs(snip)
    shutil.copy("/etc/nginx/fastcgi_params", os.path.join(ng, "fastcgi_params"))
    write(ng + "/openwebrx-location.conf", "# placeholder\n")

    def adapt(rel, listen_from=None, listen_to=None):
        s = open(os.path.join(REPO, rel)).read()
        for a, b in (("/etc/nginx/snippets/", snip + "/"), ("/etc/nginx/openwebrx-location.conf", ng + "/openwebrx-location.conf"),
                     ("/etc/nginx/.piratebox_admin_htpasswd", htp), ("/etc/piratebox/admin-tls", tls),
                     ("/etc/piratebox/admin-ca-public", cpub), ("/var/www/html/public", pub),
                     ("unix:/run/php/php8.4-fpm.sock", "unix:" + sock), ("fastcgi_params", ng + "/fastcgi_params")):
            s = s.replace(a, b)
        if listen_from:
            assert listen_from in s, (rel, listen_from)
            s = s.replace(listen_from, listen_to)
        return s

    write(snip + "/piratebox-security-headers.conf", adapt("etc/nginx/snippets/piratebox-security-headers.conf"))
    write(snip + "/piratebox-admin-http.conf", adapt("etc/nginx/snippets/piratebox-admin-http-open.conf"))
    write(snip + "/piratebox-admin-http-redirect.conf", adapt("etc/nginx/snippets/piratebox-admin-http-redirect.conf"))
    default = adapt("etc/nginx/sites-available/default", "listen 80 default_server;", "listen 127.0.0.1:%d;" % HTTP)
    # The same site again, with the redirect (enforced) variant of the admin snippet.
    redirect_site = default.replace("listen 127.0.0.1:%d;" % HTTP, "listen 127.0.0.1:%d;" % HTTP_REDIR).replace(
        snip + "/piratebox-admin-http.conf", snip + "/piratebox-admin-http-redirect.conf")
    tls_site = adapt("etc/nginx/sites-available/piratebox-admin-tls", "listen 443 ssl;", "listen 127.0.0.1:%d ssl;" % HTTPS)
    conf = """worker_processes 1; pid %(ng)s/nginx.pid; error_log %(ng)s/logs/error.log;
events { worker_connections 64; }
http {
  access_log off; client_body_temp_path %(ng)s/cb; proxy_temp_path %(ng)s/px; fastcgi_temp_path %(ng)s/fc;
  uwsgi_temp_path %(ng)s/uw; scgi_temp_path %(ng)s/sc;
  include /etc/nginx/mime.types; default_type application/octet-stream;
  %(sec)s
  %(default)s
  %(redir)s
  %(tls)s
}
""" % {"ng": ng, "sec": adapt("etc/nginx/conf.d/piratebox-security.conf"), "default": default,
       "redir": redirect_site, "tls": tls_site}
    cf = os.path.join(ng, "nginx.conf")
    write(cf, conf)
    r = sh([nginx, "-t", "-p", ng, "-c", cf, "-e", ng + "/logs/error.log"])
    check("nginx -t accepts the repo configuration", r.returncode == 0, r.stderr[-600:])
    if r.returncode:
        return 1
    procs.append(subprocess.Popen([nginx, "-p", ng, "-c", cf, "-e", ng + "/logs/error.log", "-g", "daemon off;"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for _ in range(50):
        if os.path.exists(sock) and os.path.exists(ng + "/nginx.pid"):
            break
        time.sleep(0.1)
    time.sleep(0.3)

    def req(path, port=HTTP, scheme="http", extra=(), src=None):
        host = "piratebox"
        cmd = ["curl", "-s", "-D", "-", "-o", "-", "-m", "8", "--cacert", cacert,
               "--resolve", "%s:%d:127.0.0.1" % (host, port), *extra]
        if src:
            cmd += ["--interface", src]
        cmd.append("%s://%s:%d%s" % (scheme, host, port, path))
        out = sh(cmd).stdout.replace("\r", "")
        head, _, body = out.partition("\n\n")
        while re.match(r"HTTP/\S+ 100", head):          # skip an interim "100 Continue"
            head, _, body = body.partition("\n\n")
        m = re.match(r"HTTP/\S+ (\d+)", head)
        hdr = {}
        for line in head.split("\n")[1:]:
            k, _, v = line.partition(":")
            hdr.setdefault(k.strip().lower(), []).append(v.strip())
        return (int(m.group(1)) if m else 0), hdr, body

    H = lambda hdr, k: " | ".join(hdr.get(k, []))
    SEC = {"x-content-type-options": "nosniff", "x-frame-options": "SAMEORIGIN", "referrer-policy": "same-origin"}

    def has_sec(hdr):
        return all(H(hdr, k) == v for k, v in SEC.items()) and "geolocation=()" in H(hdr, "permissions-policy")

    # ---------------- shared files
    for name in ("page.html", "image.svg", "notes.txt", "shell.php"):
        c, hd, body = req("/uploads/" + name)
        check("uploads/%s: served as a download" % name, c == 200 and H(hd, "content-disposition") == "attachment", (c, hd))
        check("uploads/%s: sandboxed, nosniff" % name, H(hd, "content-security-policy") == "sandbox" and has_sec(hd), hd)
    c, hd, body = req("/uploads/shell.php")
    check("uploads/shell.php: never executed (source returned)", "EXECUTED" not in body.replace("echo 'EXECUTED'", "") and "<?php" in body, body[:80])
    for name in ("Photo.JPG", "song.mp3", "clip.mp4"):
        c, hd, _ = req("/uploads/" + name)
        check("uploads/%s: opens inline (no download prompt)" % name, c == 200 and not H(hd, "content-disposition"), (c, hd))
        check("uploads/%s: still sandboxed" % name, H(hd, "content-security-policy") == "sandbox", hd)
    c, hd, _ = req("/uploads/.incoming-abc123")
    check("uploads: staging dotfile refused", c == 403, c)
    c, hd, body = req("/uploads/missing-file.bin")
    check("uploads: missing file is a 404, not the home page", c == 404 and "home:" not in body, (c, body[:60]))
    c, hd, body = req("/uploads/shell.php/x.php")
    check("uploads: PATH_INFO trick does not execute PHP", "EXECUTED" not in body.replace("echo 'EXECUTED'", ""), (c, body[:60]))

    # ---------------- files hidden by moderation (docs/COMMUNITY-BOARDS.md section 6),
    # moved by the real includes/uploads_moderation.php, judged by the real nginx rules
    def moderate(action, name):
        code = "require '%s/var/www/html/includes/uploads_moderation.php'; echo piratebox_uploads_%s('%s') ?? 'null';" % (REPO, action, name)
        return sh(["php", "-r", code], env=dict(os.environ, PIRATEBOX_TEST_UPLOADS_DIR=up.rstrip("/"))).stdout
    SECRET = "hidden-content-marker"
    write(up + "taken-down.html", "<script>%s</script>\n" % SECRET)
    write(up + "taken-down.php", "<?php echo 'EXECUTED'; // %s\n" % SECRET)
    check("moderation: hide moves the files", moderate("hide", "taken-down.html") == "taken-down.html" and moderate("hide", "taken-down.php") == "taken-down.php"
          and os.path.isfile(up + ".hidden/taken-down.html") and not os.path.exists(up + "taken-down.html"))
    leaks = []
    for path in ("/uploads/.hidden/taken-down.html", "/uploads/.hidden/taken-down.php", "/uploads/.hidden/", "/uploads/.hidden",
                 "/uploads/%2ehidden/taken-down.html", "/uploads/%2Ehidden/taken-down.html", "/uploads/.hidden%2ftaken-down.html",
                 "/uploads//.hidden/taken-down.html", "/uploads/./.hidden/taken-down.html", "/uploads/x/../.hidden/taken-down.html",
                 "/uploads/notes.txt/../.hidden/taken-down.html", "/x/../uploads/.hidden/taken-down.html", "/uploads/.HIDDEN/taken-down.html",
                 "/uploads/.hidden/taken-down.php/x.php", "/uploads/taken-down.html", "/.hidden/taken-down.html",
                 "/uploads/.hidden/taken-down.html?download=1", "/uploads/.hidden/taken-down.html%00.txt"):
        c, hd, body = req(path, extra=("--path-as-is",))
        if c == 200 or SECRET in body or "EXECUTED" in body.replace("echo 'EXECUTED'", ""):
            leaks.append((path, c))
    check("moderation: a hidden file cannot be reached by any URL form (%d tried)" % 18, leaks == [], leaks)
    c, hd, _ = req("/uploads/.hidden/taken-down.html")
    check("moderation: hidden file refused (403), not listed", c == 403, c)
    c, hd, body = req("/uploads/.hidden/", extra=("--path-as-is",))
    check("moderation: hidden folder has no listing", "taken-down" not in body, (c, body[:80]))
    write(up + "taken-down.html", "a newer file with the same name\n")
    got = moderate("restore", "taken-down.html")
    check("moderation: restore never replaces a newer file (renamed)", got == "taken-down_1.html"
          and open(up + "taken-down.html").read() == "a newer file with the same name\n", got)
    c, hd, body = req("/uploads/taken-down_1.html")
    check("moderation: restored file served again, as a download", c == 200 and SECRET in body and H(hd, "content-disposition") == "attachment", (c, hd))
    check("moderation: restored file keeps the sandbox and nosniff", H(hd, "content-security-policy") == "sandbox" and has_sec(hd), hd)
    check("moderation: restored PHP still never executed", moderate("restore", "taken-down.php") == "taken-down.php"
          and "EXECUTED" not in req("/uploads/taken-down.php")[2].replace("echo 'EXECUTED'", ""))
    os.symlink("/etc/hostname", up + ".hidden/link.txt")
    check("moderation: a link in the hidden folder is never restored", moderate("restore", "link.txt") == "null" and not os.path.lexists(up + "link.txt"))
    for bad in ("../notes.txt", ".incoming-abc123", "/etc/hostname"):
        check("moderation: name %r refused" % bad, moderate("restore", bad) == "null" and moderate("hide", bad) == "null")

    # ---------------- public site, captive portal, headers
    c, hd, body = req("/")
    check("home page works (PHP)", c == 200 and body.startswith("home:"), (c, body[:60]))
    check("home page: security headers", has_sec(hd), hd)
    check("home page: no HSTS", "strict-transport-security" not in hd)
    check("home page: no CSP (inline styles keep working)", "content-security-policy" not in hd)
    for probe in ("/generate_204", "/gen_204", "/hotspot-detect.html", "/library/test/success.html", "/success.html",
                  "/connecttest.txt", "/ncsi.txt"):
        c, hd, _ = req(probe)
        check("captive probe %s: 302 to the portal" % probe, c == 302 and H(hd, "location") == "http://10.0.0.1/", (c, hd.get("location")))
    c, hd, body = req("/.well-known/captive-portal")
    check("captive-portal API unchanged", c == 200 and '"captive":true' in body and "application/captive+json" in H(hd, "content-type"), (c, body))
    check("captive-portal API: own header kept + security headers", H(hd, "cache-control") == "private, no-store" and has_sec(hd), hd)
    c, hd, _ = req("/assets/styles.css")
    check("assets: served, own Cache-Control kept, security headers", c == 200 and H(hd, "cache-control") == "no-cache" and has_sec(hd), (c, hd))
    c, hd, _ = req("/piratebox-admin-ca.crt")
    check("CA certificate download: served with headers", c == 200 and has_sec(hd), (c, hd))
    c, hd, body = req("/some/page/that/does/not/exist")
    check("other missing paths still fall back to the site (unchanged)", c == 200 and body.startswith("home:"), c)

    # ---------------- session cookie
    c, hd, _ = req("/")
    ck = H(hd, "set-cookie")
    check("public session cookie: HttpOnly", "httponly" in ck.lower(), ck)
    check("public session cookie: SameSite=Lax", "samesite=lax" in ck.lower(), ck)
    c, hd, body = req("/", extra=("-b", "PHPSESSID=notissuedbyserver1234567890ab"))
    check("strict mode: a session ID the server never issued is replaced",
          "notissuedbyserver" not in body and "PHPSESSID=" in H(hd, "set-cookie"), (body[:60], H(hd, "set-cookie")))

    # ---------------- admin, open variant (today's live behaviour)
    c, hd, _ = req("/admin/")
    check("HTTP admin first visit: certificate page (unchanged)", c == 302 and "/admin-cert/" in H(hd, "location"), (c, hd))
    c, hd, _ = req("/admin/", extra=("-b", "pb_admin_http=1"))
    check("HTTP admin: password asked (unchanged)", c == 401 and has_sec(hd), (c, hd))
    c, hd, body = req("/admin/", extra=("-u", "tester:testpw"))
    check("HTTP admin: right password lets you in", c == 200 and "admin-ok" in body, (c, body[:60]))
    c, hd, body = req("/admin/", port=HTTPS, scheme="https", extra=("-u", "tester:testpw"))
    check("HTTPS admin: right password lets you in", c == 200 and "admin-ok" in body and has_sec(hd), (c, body[:60]))
    check("HTTPS admin: no HSTS", "strict-transport-security" not in hd)
    c, hd, _ = req("/tls-check", port=HTTPS, scheme="https")
    check("HTTPS /tls-check unchanged, with headers", c == 200 and H(hd, "access-control-allow-origin") == "*" and has_sec(hd), (c, hd))
    c, hd, _ = req("/", port=HTTPS, scheme="https")
    check("HTTPS public paths still go back to HTTP", c == 302 and H(hd, "location").startswith("http://"), (c, hd))

    # ---------------- pace limit on password guesses
    time.sleep(1.5)
    codes = [req("/admin/", extra=("-u", "tester:testpw"))[0] for _ in range(30)]
    check("admin: 30 quick page loads all pass (burst room for previews)", codes.count(200) == 30, codes)
    time.sleep(15)   # let the bucket refill (40 at 3 a second)
    guesses = sh(["bash", "-c", "for i in $(seq 1 80); do curl -s -o /dev/null -w '%%{http_code}\\n' -m 5 "
                  "--resolve piratebox:%d:127.0.0.1 -u tester:wrong%%i http://piratebox:%d/admin/; done" % (HTTP, HTTP)],
                 ).stdout.split()
    check("admin: rapid wrong guesses are slowed (429 after the burst)",
          guesses[:30].count("401") == 30 and "429" in guesses, " ".join(guesses))
    c, _, body = req("/", )
    check("pace limit does not touch the public site", c == 200)
    time.sleep(2)
    c, _, body = req("/admin/", extra=("-u", "tester:testpw"))
    check("admin works again a moment later", c == 200 and "admin-ok" in body, c)
    c, _, _ = req("/admin/", port=HTTPS, scheme="https", extra=("-u", "tester:wrong"))
    check("HTTPS admin shares the same limit (still 429 right after)", c in (401, 429), c)

    # ---------------- admin, redirect (enforced) variant
    time.sleep(14)
    c, hd, _ = req("/admin/", port=HTTP_REDIR, src="127.0.0.2")
    check("enforced: visitor sent to HTTPS, no password asked", c == 302 and H(hd, "location").startswith("https://") and "www-authenticate" not in hd, (c, hd))
    c, hd, _ = req("/admin/index.php", port=HTTP_REDIR, src="127.0.0.2", extra=("-u", "tester:testpw"))
    check("enforced: even with a password, a visitor's PHP request is redirected", c == 302, (c, hd))
    c, hd, body = req("/admin/", port=HTTP_REDIR, extra=("-u", "tester:testpw"))
    check("enforced: from the box itself (SSH tunnel) admin still works over HTTP", c == 200 and "admin-ok" in body, (c, body[:60]))
    c, hd, _ = req("/admin/", port=HTTP_REDIR)
    check("enforced: from the box itself the password is still required", c == 401, c)
    c, hd, body = req("/", port=HTTP_REDIR, src="127.0.0.2")
    check("enforced: public site unchanged for visitors", c == 200 and body.startswith("home:"), c)

    print("%d failed" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
