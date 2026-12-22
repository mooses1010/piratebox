#!/usr/bin/env python3
"""HTTPS admin: certificates and the real nginx config, end to end, unprivileged.

    python3 tools/test_admin_tls.py

1. tools/admin_tls_certs.sh builds a CA and server certificate in a temp
   dir; checks permissions, SANs, EKU, validity <= 825 days, chain.
2. Name constraints: a certificate for example.com signed by the same CA
   key must FAIL verification (a stolen CA key cannot impersonate other
   sites to enrolled devices).
3. Runs a private nginx (high ports, temp prefix) with the repo's
   piratebox-admin-tls site and both port-80 admin snippets, rewritten
   only for ports and paths, and checks with curl:
   - https /admin/ -> 401 Basic challenge over TLS; verified with the CA;
     hostname piratebox / piratebox.local / 10.0.0.1 accepted, another
     name rejected;
   - https on any other path -> 302 back to http (public site stays HTTP),
     no HSTS header;
   - port 80 "open" snippet -> 401 (today's behaviour);
   - port 80 "redirect" snippet -> 302 to https with NO auth challenge.
Skips nginx parts (exit 0) if nginx or curl is missing.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CERTS = os.path.join(REPO, "tools", "admin_tls_certs.sh")
fails = []


def check(label, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + label + (("  [" + detail + "]") if detail and not cond else ""))
    if not cond:
        fails.append(label)


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, **kw)


def main():
    t = tempfile.mkdtemp(prefix="pbtls-")
    ca, pub, tls = (os.path.join(t, d) for d in ("ca", "pub", "tls"))
    r = sh(["bash", CERTS, "ca", ca, pub])
    check("CA created", r.returncode == 0, r.stderr)
    r = sh(["bash", CERTS, "ca", ca, pub])
    check("CA is never silently overwritten", r.returncode != 0 and "exists" in r.stderr)
    r = sh(["bash", CERTS, "server", ca, tls, "192.168.1.94"])
    check("server certificate issued", r.returncode == 0, r.stderr)
    r = sh(["bash", CERTS, "server", ca, tls, "8.8.8.8"])
    check("public IPs refused as SANs", r.returncode != 0)
    mode = lambda p: oct(os.stat(p).st_mode & 0o777)
    check("CA key 0600 in a 0700 dir", mode(os.path.join(ca, "ca.key")) == "0o600" and mode(ca) == "0o700")
    check("server key 0600 in a 0700 dir", mode(os.path.join(tls, "server.key")) == "0o600" and mode(tls) == "0o700")
    check("public dir holds no private key", not any(f.endswith(".key") for f in os.listdir(pub)))
    srv = os.path.join(tls, "server.crt")
    txt = sh(["openssl", "x509", "-in", srv, "-noout", "-text"]).stdout
    check("SANs: piratebox, piratebox.local, 10.0.0.1, LAN IP",
          all(x in txt for x in ("DNS:piratebox,", "DNS:piratebox.local", "IP Address:10.0.0.1", "IP Address:192.168.1.94")))
    check("EKU serverAuth, not a CA", "TLS Web Server Authentication" in txt and "CA:FALSE" in txt)
    d = sh(["openssl", "x509", "-in", srv, "-noout", "-startdate", "-enddate"]).stdout
    nb, na = (time.mktime(time.strptime(re.search(k + r"=(.*) GMT", d).group(1).replace("  ", " "), "%b %d %H:%M:%S %Y")) for k in ("notBefore", "notAfter"))
    check("validity <= 825 days (Apple limit)", (na - nb) / 86400 <= 825, str((na - nb) / 86400))
    check("notBefore backdated (clock skew tolerance)", nb < time.time() - 3600)
    check("chain verifies", sh(["openssl", "verify", "-CAfile", os.path.join(ca, "ca.crt"), srv]).returncode == 0)
    # Rogue certificate for a public name, signed by the real CA key.
    rk, rc = os.path.join(t, "rogue.key"), os.path.join(t, "rogue.crt")
    sh(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", rk])
    csr = sh(["openssl", "req", "-new", "-key", rk, "-subj", "/CN=example.com"]).stdout
    ext = os.path.join(t, "rogue.cnf")
    open(ext, "w").write("subjectAltName=DNS:example.com\nextendedKeyUsage=serverAuth\n")
    sh(["openssl", "x509", "-req", "-CA", os.path.join(ca, "ca.crt"), "-CAkey", os.path.join(ca, "ca.key"), "-days", "30",
        "-extfile", ext, "-out", rc], input=csr)
    v = sh(["openssl", "verify", "-CAfile", os.path.join(ca, "ca.crt"), rc])
    check("name constraints: CA cannot vouch for example.com", v.returncode != 0 and ("subtree" in (v.stdout + v.stderr).lower() or "constraint" in (v.stdout + v.stderr).lower()), v.stdout + v.stderr)
    info = sh(["bash", CERTS, "info", pub, tls]).stdout
    check("info JSON carries both fingerprints", '"ca_sha256":"' in info and '"server_sha256":"' in info)

    nginx = shutil.which("nginx") or ("/usr/sbin/nginx" if os.path.exists("/usr/sbin/nginx") else None)
    if not nginx or not shutil.which("curl"):
        print("skip: nginx/curl not available for the runtime part")
        return finish(t)
    # Private nginx with the repo's config files, ports/paths rewritten only.
    ng = os.path.join(t, "ng")
    os.makedirs(os.path.join(ng, "logs"))
    shutil.copy("/etc/nginx/fastcgi_params", os.path.join(ng, "fastcgi_params"))
    htp = os.path.join(t, "htpasswd")
    hashed = sh(["openssl", "passwd", "-apr1", "testpw"]).stdout.strip()
    open(htp, "w").write("tester:" + hashed + "\n")
    pubroot = os.path.join(t, "public")
    os.makedirs(os.path.join(pubroot, "admin"))
    open(os.path.join(pubroot, "admin", "ping.txt"), "w").write("pong\n")
    open(os.path.join(pubroot, "index.html"), "w").write("public\n")

    def adapt(path):
        s = open(os.path.join(REPO, path)).read()
        s = s.replace("/etc/piratebox/admin-tls", tls).replace("/etc/nginx/.piratebox_admin_htpasswd", htp)
        s = s.replace("/var/www/html/public", pubroot).replace("/etc/piratebox/admin-ca-public", pub)
        s = s.replace("listen 443 ssl;", "listen 127.0.0.1:18443 ssl;")
        s = s.replace("/etc/nginx/snippets/piratebox-security-headers.conf", os.path.join(ng, "headers.conf"))
        return s
    open(os.path.join(ng, "headers.conf"), "w").write(open(os.path.join(REPO, "etc/nginx/snippets/piratebox-security-headers.conf")).read())
    security = open(os.path.join(REPO, "etc/nginx/conf.d/piratebox-security.conf")).read()
    site = adapt("etc/nginx/sites-available/piratebox-admin-tls")
    openv = adapt("etc/nginx/snippets/piratebox-admin-http-open.conf")
    redir = adapt("etc/nginx/snippets/piratebox-admin-http-redirect.conf")
    conf = """worker_processes 1; pid %(ng)s/nginx.pid; error_log %(ng)s/logs/error.log;
events { worker_connections 32; }
http {
  access_log off; client_body_temp_path %(ng)s/cb; proxy_temp_path %(ng)s/px; fastcgi_temp_path %(ng)s/fc;
  uwsgi_temp_path %(ng)s/uw; scgi_temp_path %(ng)s/sc;
  include /etc/nginx/mime.types;
  %(security)s
  %(site)s
  server { listen 127.0.0.1:18080; server_name _; root %(pub)s; %(openv)s location / { try_files $uri =404; } }
  server { listen 127.0.0.1:18081; server_name _; root %(pub)s; %(redir)s location / { try_files $uri =404; } }
}
""" % {"ng": ng, "security": security, "site": site, "openv": openv, "redir": redir, "pub": pubroot}
    cf = os.path.join(ng, "nginx.conf")
    open(cf, "w").write(conf)
    r = sh([nginx, "-t", "-p", ng, "-c", cf, "-e", os.path.join(ng, "logs", "error.log")])
    check("nginx -t accepts the repo config", r.returncode == 0, r.stderr[-400:])
    if r.returncode:
        return finish(t)
    proc = subprocess.Popen([nginx, "-p", ng, "-c", cf, "-e", os.path.join(ng, "logs", "error.log"), "-g", "daemon off;"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    cacert = os.path.join(pub, "piratebox-admin-ca.crt")
    try:
        def curl(host, path, port=18443, scheme="https", user=None, cookie=None, body=False, src=None):
            cmd = ["curl", "-s", "-D", "-", "-o", "-" if body else "/dev/null", "-m", "8", "--cacert", cacert,
                   "--resolve", "%s:%d:127.0.0.1" % (host, port), "%s://%s:%d%s" % (scheme, host, port, path)]
            if user:
                cmd[1:1] = ["-u", user]
            if cookie:
                cmd[1:1] = ["-b", cookie]
            if src:   # a visitor, not the box itself (127.0.0.1 keeps HTTP admin when enforced)
                cmd[1:1] = ["--interface", src]
            r = sh(cmd)
            return r.returncode, r.stdout
        rc, h = curl("piratebox", "/admin/ping.txt")
        check("https://piratebox/admin/ -> 401 Basic over verified TLS", rc == 0 and " 401" in h.split("\n")[0] and "WWW-Authenticate: Basic" in h, h[:200])
        rc, h = curl("piratebox", "/admin/ping.txt", user="tester:testpw")
        check("correct password over TLS -> 200", rc == 0 and " 200" in h.split("\n")[0], h[:200])
        rc, h = curl("piratebox", "/admin/ping.txt", user="tester:wrong")
        check("wrong password -> 401", " 401" in h.split("\n")[0])
        for name in ("piratebox.local", "10.0.0.1"):
            rc, h = curl(name, "/admin/ping.txt")
            check("hostname %s verifies" % name, rc == 0, "curl rc %d" % rc)
        rc, h = curl("evil.example", "/admin/ping.txt")
        check("other hostname rejected by the client", rc != 0)
        rc, h = curl("piratebox", "/chat.php")
        check("public paths on 443 go back to http", " 302" in h.split("\n")[0] and "Location: http://piratebox/chat.php" in h, h[:300])
        check("no HSTS header", "strict-transport-security" not in h.lower())
        rc, h = curl("piratebox", "/piratebox-admin-ca.crt")
        check("CA certificate downloadable", " 200" in h.split("\n")[0])
        rc, h = curl("piratebox", "/admin/ping.txt", port=18080, scheme="http")
        check("port 80 OPEN snippet: first visit goes to the enrolment page, no password prompt",
              " 302" in h.split("\n")[0] and "Location: http://piratebox:18080/admin-cert/?from=http-admin" in h
              and "www-authenticate" not in h.lower(), h[:300])
        rc, h = curl("piratebox", "/admin/x.php", port=18080, scheme="http")
        check("guard also covers .php under /admin/ (nested location)", " 302" in h.split("\n")[0] and "admin-cert" in h, h[:300])
        rc, h = curl("piratebox", "/admin/ping.txt", port=18080, scheme="http", cookie="pb_admin_http=1")
        check("OPEN snippet after choosing HTTP: 401 as before", " 401" in h.split("\n")[0], h[:200])
        rc, h = curl("piratebox", "/admin/ping.txt", port=18080, scheme="http", user="tester:testpw")
        check("OPEN snippet with credentials already sent: 200, no detour", " 200" in h.split("\n")[0], h[:200])
        rc, h = curl("piratebox", "/tls-check", body=True)
        check("https /tls-check: 200 without a password, CORS *, no-store",
              " 200" in h.split("\n")[0] and "piratebox-admin-tls-ok" in h and "Access-Control-Allow-Origin: *" in h
              and "no-store" in h and "www-authenticate" not in h.lower(), h[:300])
        r = sh(["curl", "-s", "-o", "/dev/null", "-m", "5", "--resolve", "piratebox:18443:127.0.0.1", "https://piratebox:18443/tls-check"])
        check("/tls-check fails for a client that does not trust the CA", r.returncode != 0)
        rc, h = curl("piratebox", "/admin/ping.txt?a=1", port=18081, scheme="http", src="127.0.0.2")
        check("port 80 REDIRECT snippet: 302 to https", " 302" in h.split("\n")[0] and "Location: https://piratebox/admin/ping.txt?a=1" in h, h[:300])
        check("REDIRECT never asks for a password over HTTP", "www-authenticate" not in h.lower())
        rc, h = curl("piratebox", "/index.html", port=18081, scheme="http")
        check("public page on port 80 untouched", " 200" in h.split("\n")[0])
        rc, h = curl("piratebox", "/admin/ping.txt", port=18081, scheme="http", user="tester:testpw")
        check("REDIRECT: from the box itself (SSH tunnel) HTTP admin still works", " 200" in h.split("\n")[0], h[:200])
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=10)
    return finish(t)


def finish(t):
    shutil.rmtree(t, ignore_errors=True)
    print("%d failed" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
