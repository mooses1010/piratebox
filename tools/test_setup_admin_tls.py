#!/usr/bin/env python3
"""Control flow of setup_piratebox_admin_tls.sh in a temp root, with fake
nginx / systemctl / curl on PATH (real openssl). Run: python3 tools/test_setup_admin_tls.py

Covers: install keeps HTTP admin open and enables :443; a second install
keeps the CA (devices stay enrolled); enforce refuses when the HTTPS
self-test fails; enforce swaps in the redirect; unenforce restores; a
config nginx rejects is rolled back to the previous files; renew changes
the server key but not the CA; replace-ca changes the CA and opens the
OLED re-enrolment window; private keys never land in the backups.
"""
import json, os, shutil, stat, subprocess, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SETUP = os.path.join(REPO, "setup_piratebox_admin_tls.sh")
fails = []


def check(label, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + label + (("  [" + str(detail)[:300] + "]") if detail and not cond else ""))
    if not cond:
        fails.append(label)


def main():
    t = tempfile.mkdtemp(prefix="pbsetup-")
    root, binp = os.path.join(t, "root"), os.path.join(t, "bin")
    os.makedirs(binp)
    os.makedirs(os.path.join(root, "etc/nginx/sites-available"))
    shutil.copy(os.path.join(REPO, "etc/nginx/sites-available/default"), os.path.join(root, "etc/nginx/sites-available/default"))
    fakes = {
        # nginx -t fails when the marker file exists or a config contains BROKEN
        "nginx": '#!/bin/sh\n[ -e "$FAKE/nginx-fail" ] && { echo "emerg: bad"; exit 1; }\ngrep -rq BROKEN "$PIRATEBOX_TLS_TEST_ROOT/etc/nginx" && { echo "emerg: BROKEN"; exit 1; }\necho "syntax is ok"\n',
        "systemctl": '#!/bin/sh\necho "$@" >> "$FAKE/systemctl.log"\n',
        "curl": '#!/bin/sh\nfor a; do case "$a" in https://*) cat "$FAKE/https-code" 2>/dev/null || echo 000; exit 0;; http://*) echo 302; exit 0;; esac; done\n',
        "ip": '#!/bin/sh\necho "2: eth0    inet 192.168.1.94/24 brd 192.168.1.255 scope global"\n',
    }
    for n, body in fakes.items():
        p = os.path.join(binp, n)
        open(p, "w").write(body)
        os.chmod(p, 0o755)
    env = dict(os.environ, PATH=binp + ":" + os.environ["PATH"], PIRATEBOX_TLS_TEST_ROOT=root, FAKE=t)

    def run(*a):
        return subprocess.run(["bash", SETUP, *a], env=env, capture_output=True, text=True, timeout=120)
    P = lambda *x: os.path.join(root, *x)
    snip = P("etc/nginx/snippets/piratebox-admin-http.conf")
    info = lambda: json.load(open(P("etc/piratebox/admin-ca-public/info.json")))
    fp = lambda f: subprocess.run(["openssl", "x509", "-in", f, "-noout", "-fingerprint", "-sha256"], capture_output=True, text=True).stdout

    open(os.path.join(t, "https-code"), "w").write("401")
    r = run("install")
    check("install succeeds", r.returncode == 0, r.stderr + r.stdout[-300:])
    check("HTTP admin left open after install", "auth_basic" in open(snip).read())
    check(":443 site enabled", os.path.islink(P("etc/nginx/sites-enabled/piratebox-admin-tls")))
    check("default site now includes the snippet", "include /etc/nginx/snippets/piratebox-admin-http.conf;" in open(P("etc/nginx/sites-available/default")).read())
    check("info: installed, not enforced", info()["installed"] and info()["enforced"] is False)
    check("LAN address in certificate", "192.168.1.94" in info().get("server_san", ""))
    check("web copy of info written", os.path.exists(P("var/www/html/data/admin-tls-info.json")))
    ca1 = fp(P("etc/piratebox/admin-ca/ca.crt"))
    r = run("install")
    check("re-install keeps the CA", r.returncode == 0 and fp(P("etc/piratebox/admin-ca/ca.crt")) == ca1, r.stderr)

    open(os.path.join(t, "https-code"), "w").write("000")
    r = run("enforce")
    check("enforce refused while HTTPS self-test fails", r.returncode != 0 and "auth_basic" in open(snip).read())
    open(os.path.join(t, "https-code"), "w").write("401")
    r = run("enforce")
    check("enforce: port 80 /admin/ redirects", r.returncode == 0 and "return 302 https" in open(snip).read(), r.stderr)
    check("info: enforced", info()["enforced"] is True)
    check("password change advised", "setup_admin_password.sh" in r.stdout)
    r = run("unenforce")
    check("unenforce restores HTTP admin", r.returncode == 0 and "auth_basic" in open(snip).read())

    before = open(snip).read()
    open(os.path.join(t, "nginx-fail"), "w").write("1")
    r = run("enforce")
    os.remove(os.path.join(t, "nginx-fail"))
    check("nginx rejection -> previous files restored", r.returncode != 0 and open(snip).read() == before, r.stderr)

    srv1 = fp(P("etc/piratebox/admin-tls/server.crt"))
    r = run("renew")
    check("renew: new server cert, same CA", r.returncode == 0 and fp(P("etc/piratebox/admin-tls/server.crt")) != srv1 and fp(P("etc/piratebox/admin-ca/ca.crt")) == ca1, r.stderr)
    check("renew keeps the old pair as .prev", os.path.exists(P("etc/piratebox/admin-tls/server.key.prev")))
    r = run("replace-ca")
    check("replace-ca: new CA", r.returncode == 0 and fp(P("etc/piratebox/admin-ca/ca.crt")) != ca1, r.stderr)
    check("replace-ca opens the OLED re-enrolment window", info().get("oled_until", 0) > 0)
    check("old CA retired, not deleted", any(n.startswith("piratebox-admin-ca-retired-") for n in os.listdir(P("root"))))
    keys = [os.path.join(dp, f) for dp, _, fs in os.walk(P("backups")) for f in fs if f.endswith(".key")]
    check("no private key in any backup", not keys, keys)
    r = run("status")
    check("status prints fingerprints", "CA SHA-256:" in r.stdout and "Server expires:" in r.stdout)
    shutil.rmtree(t, ignore_errors=True)
    print("%d failed" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
