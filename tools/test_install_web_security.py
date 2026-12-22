#!/usr/bin/env python3
"""Control flow of tools/install_web_security.sh in a temp root, with fake
nginx / systemctl / curl / php-fpm8.4 on PATH. Run:
    python3 tools/test_install_web_security.py

Covers: --dry-run changes nothing; install writes the files, keeps the HTTP
admin variant (open stays open, redirect stays redirect), backs up first and
reloads (never restarts); a configuration nginx rejects on the scratch copy
changes nothing; a configuration rejected on the live tree is restored; a
failed live check restores every nginx file and reloads again; a PHP part
that fails (syntax or missing cookie flags) removes only its own file;
rollback puts back exactly the files from before, including removing files
that did not exist.
"""
import hashlib, os, shutil, subprocess, sys, tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(REPO, "tools", "install_web_security.sh")
fails = []


def check(label, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + label + (("  [" + str(detail)[:400] + "]") if detail and not cond else ""))
    if not cond:
        fails.append(label)


FAKES = {
    # nginx -t: fails if $FAKE/nginx-fail-scratch (scratch copy) / nginx-fail-live exists, or a config holds BROKEN
    "nginx": r'''#!/bin/bash
dir="$PIRATEBOX_WEBSEC_TEST_ROOT/etc/nginx"; kind=live
while [ $# -gt 0 ]; do [ "$1" = -c ] && { dir=$(dirname "$2"); kind=scratch; }; shift; done
[ -e "$FAKE/nginx-fail-$kind" ] && { echo "emerg: fake $kind failure"; exit 1; }
grep -rq BROKEN "$dir" && { echo "emerg: BROKEN"; exit 1; }
# the scratch copy must not refer to the live tree any more
[ "$kind" = scratch ] && grep -rq "$PIRATEBOX_WEBSEC_TEST_ROOT/etc/nginx/" "$dir" && { echo "emerg: scratch refers to live"; exit 1; }
[ "$kind" = scratch ] && [ -n "$(find "$dir" -type l -lname "$PIRATEBOX_WEBSEC_TEST_ROOT/etc/nginx/*")" ] && { echo "emerg: scratch link points at live"; exit 1; }
# the scratch copy must contain the NEW default site
[ "$kind" = scratch ] && ! grep -q "location ^~ /uploads/" "$dir/sites-enabled/default" && { echo "emerg: scratch tested the old site"; exit 1; }
echo "syntax is ok"
''',
    "systemctl": '#!/bin/sh\necho "$@" >> "$FAKE/systemctl.log"\n',
    "php-fpm8.4": '#!/bin/sh\n[ -e "$FAKE/php-fail" ] && { echo "ERROR: bad ini"; exit 1; }\necho "test is successful"\n',
    # curl: answers like the real site; $FAKE/fail-url holds a URL part that answers 500
    "curl": r'''#!/bin/bash
url=""; cookie=""; dump=""; w=""
for a; do case "$a" in http://*|https://*) url="$a";; esac; done
prev=""; for a; do [ "$prev" = -b ] && cookie="$a"; [ "$prev" = -D ] && dump=1; [ "$prev" = -w ] && w=1; prev="$a"; done
code=200
case "$url" in
  https://*/admin/*) code=401;;
  */generate_204|*/hotspot-detect.html) code=302;;
  */uploads/*) code=404;;
  */admin/*) if grep -q 'return 302 https' "$PIRATEBOX_WEBSEC_TEST_ROOT/etc/nginx/snippets/piratebox-admin-http.conf"; then code=302
             elif [ -n "$cookie" ]; then code=401; else code=302; fi;;
esac
[ -f "$FAKE/fail-url" ] && [[ "$url" == *"$(cat "$FAKE/fail-url")"* ]] && code=500
if [ -n "$dump" ]; then
  printf 'HTTP/1.1 %s X\r\nX-Content-Type-Options: nosniff\r\nX-Frame-Options: SAMEORIGIN\r\n' "$code"
  [ -e "$PIRATEBOX_WEBSEC_TEST_ROOT/etc/php/8.4/fpm/conf.d/99-piratebox-session.ini" ] && [ ! -e "$FAKE/no-cookie-flags" ] \
    && printf 'Set-Cookie: PHPSESSID=abc; path=/; HttpOnly; SameSite=Lax\r\n' || printf 'Set-Cookie: PHPSESSID=abc; path=/\r\n'
  printf '\r\n'
fi
[ -n "$w" ] && printf '%s' "$code"
exit 0
''',
    "sleep": "#!/bin/sh\nexit 0\n",
}


def digest(root):
    out = {}
    for d, _, files in os.walk(os.path.join(root, "etc")):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root)] = hashlib.sha256(open(p, "rb").read()).hexdigest() if not os.path.islink(p) else "link"
    return out


def git_show(rev_path):
    return subprocess.run(["git", "-C", REPO, "show", rev_path], capture_output=True, text=True).stdout


def make_root(t, variant="open", tls=True):
    root = os.path.join(t, "root")
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(os.path.join(t, "fake"), ignore_errors=True)
    os.makedirs(os.path.join(t, "fake"))
    ng = os.path.join(root, "etc/nginx")
    for d in ("sites-available", "sites-enabled", "snippets", "conf.d"):
        os.makedirs(os.path.join(ng, d))
    os.symlink(os.path.join(ng, "sites-available/default"), os.path.join(ng, "sites-enabled/default"))
    open(os.path.join(ng, "nginx.conf"), "w").write("http { include /etc/nginx/conf.d/*.conf; include /etc/nginx/sites-enabled/*; }\n")
    # "Before": the configuration as it was before the web security change (the
    # commit before d180c6c), so the test sees real differences. It used HEAD,
    # which stopped being "before" once the change itself was committed.
    old = lambda rel: git_show("d180c6c^:" + rel) or open(os.path.join(REPO, rel)).read()
    open(os.path.join(ng, "sites-available/default"), "w").write(old("etc/nginx/sites-available/default") + "\n# x-old\n")
    snipsrc = "etc/nginx/snippets/piratebox-admin-http-%s.conf" % variant
    open(os.path.join(ng, "snippets/piratebox-admin-http.conf"), "w").write(old(snipsrc) + "\n# old\n")
    if tls:
        open(os.path.join(ng, "sites-available/piratebox-admin-tls"), "w").write("# old tls site\n")
        os.symlink(os.path.join(ng, "sites-available/piratebox-admin-tls"), os.path.join(ng, "sites-enabled/piratebox-admin-tls"))
    os.makedirs(os.path.join(root, "etc/php/8.4/fpm/conf.d"))
    open(os.path.join(root, "etc/php/8.4/fpm/conf.d/99-piratebox-security.ini"), "w").write("session.upload_progress.enabled = 0\n")
    return root


def main():
    t = tempfile.mkdtemp(prefix="pbwsinst-")
    binp = os.path.join(t, "bin")
    os.makedirs(binp)
    for n, body in FAKES.items():
        p = os.path.join(binp, n)
        open(p, "w").write(body)
        os.chmod(p, 0o755)
    fake = os.path.join(t, "fake")

    def run(root, *a):
        env = dict(os.environ, PATH=binp + ":" + os.environ["PATH"], PIRATEBOX_WEBSEC_TEST_ROOT=root, FAKE=fake)
        return subprocess.run(["bash", SCRIPT, *a], env=env, capture_output=True, text=True, timeout=120)

    syslog = lambda: open(os.path.join(fake, "systemctl.log")).read() if os.path.exists(os.path.join(fake, "systemctl.log")) else ""
    P = lambda root, *x: os.path.join(root, *x)
    repo = lambda rel: open(os.path.join(REPO, rel)).read()
    ini = "etc/php/8.4/fpm/conf.d/99-piratebox-session.ini"

    # 1. dry run
    root = make_root(t)
    before = digest(root)
    r = run(root, "--dry-run")
    check("dry run succeeds", r.returncode == 0, r.stderr + r.stdout)
    check("dry run changes nothing", digest(root) == before)
    check("dry run reloads nothing", syslog() == "")
    check("dry run lists what it would write", "would write" in r.stdout and "nothing was changed" in r.stdout.lower(), r.stdout)
    check("dry run states the HTTP admin variant is kept", "HTTP admin is: open (kept" in r.stdout, r.stdout)

    # 2. install, open variant, HTTPS site installed
    r = run(root, "install")
    check("install succeeds", r.returncode == 0, r.stderr + r.stdout[-500:])
    check("default site installed", open(P(root, "etc/nginx/sites-available/default")).read() == repo("etc/nginx/sites-available/default"))
    check("shared definitions installed", os.path.exists(P(root, "etc/nginx/conf.d/piratebox-security.conf"))
          and os.path.exists(P(root, "etc/nginx/snippets/piratebox-security-headers.conf")))
    check("HTTP admin stays OPEN (not enforced)",
          open(P(root, "etc/nginx/snippets/piratebox-admin-http.conf")).read() == repo("etc/nginx/snippets/piratebox-admin-http-open.conf"))
    check("HTTPS site updated", open(P(root, "etc/nginx/sites-available/piratebox-admin-tls")).read() == repo("etc/nginx/sites-available/piratebox-admin-tls"))
    check("PHP session settings installed", open(P(root, ini)).read() == repo(ini))
    check("nginx and PHP reloaded, nothing restarted",
          "reload nginx" in syslog() and "reload php8.4-fpm" in syslog() and "restart" not in syslog(), syslog())
    backups = sorted(os.listdir(P(root, "backups")))
    check("backup taken", len(backups) == 1 and backups[0].startswith("web-security-"), backups)
    b = P(root, "backups", backups[0])
    check("backup holds the old default site and notes absent files",
          "x-old" in open(os.path.join(b, "default")).read() and "piratebox-security.conf" in open(os.path.join(b, "absent")).read())
    check("install says HTTPS is not enforced", "NOT enforced" in r.stdout)

    # 3. rollback restores exactly
    r = run(root, "rollback")
    check("rollback succeeds", r.returncode == 0, r.stderr + r.stdout)
    after = digest(root)
    check("rollback restores the original nginx and PHP files exactly",
          {k: v for k, v in after.items() if not k.startswith("backups")} == before,
          sorted(set(after.items()) ^ set(before.items())))

    # 4. redirect variant stays redirect, no TLS site -> not created
    root = make_root(t, variant="redirect", tls=False)
    r = run(root, "install")
    check("install with enforced HTTPS admin succeeds", r.returncode == 0, r.stderr + r.stdout[-400:])
    check("redirect variant kept (still enforced)",
          open(P(root, "etc/nginx/snippets/piratebox-admin-http.conf")).read() == repo("etc/nginx/snippets/piratebox-admin-http-redirect.conf"))
    check("no HTTPS site created where none was installed", not os.path.exists(P(root, "etc/nginx/sites-available/piratebox-admin-tls")))

    # 5. scratch copy rejected -> nothing changes at all
    root = make_root(t)
    before = digest(root)
    open(os.path.join(fake, "nginx-fail-scratch"), "w").close()
    r = run(root, "install")
    check("scratch rejection: install fails", r.returncode != 0)
    check("scratch rejection: no file changed, no backup, no reload",
          digest(root) == before and not os.path.exists(P(root, "backups")) and syslog() == "", syslog())
    os.remove(os.path.join(fake, "nginx-fail-scratch"))

    # 6. live tree rejected -> restored, not reloaded
    root = make_root(t)
    before = digest(root)
    open(os.path.join(fake, "nginx-fail-live"), "w").close()
    r = run(root, "install")
    check("live rejection: install fails", r.returncode != 0)
    check("live rejection: files restored, nginx not reloaded",
          {k: v for k, v in digest(root).items() if not k.startswith("backups")} == before and "reload" not in syslog(), syslog())
    os.remove(os.path.join(fake, "nginx-fail-live"))

    # 7. a live check fails (captive portal) -> everything restored and reloaded again
    for part in ("generate_204", "/admin/", "https://piratebox/admin/", "/assets/styles.css"):
        root = make_root(t)
        before = digest(root)
        open(os.path.join(fake, "fail-url"), "w").write(part)
        r = run(root, "install")
        check("failed live check (%s): install fails" % part, r.returncode != 0)
        check("failed live check (%s): files restored, nginx reloaded twice, PHP untouched" % part,
              {k: v for k, v in digest(root).items() if not k.startswith("backups")} == before
              and syslog().count("reload nginx") == 2 and "php8.4-fpm" not in syslog(), syslog())
        os.remove(os.path.join(fake, "fail-url"))

    # 8. PHP rejects the ini -> only that file removed, PHP not reloaded
    root = make_root(t)
    open(os.path.join(fake, "php-fail"), "w").close()
    r = run(root, "install")
    check("PHP rejection: install reports failure", r.returncode != 0)
    check("PHP rejection: ini removed, PHP not reloaded, nginx part kept",
          not os.path.exists(P(root, ini)) and "php8.4-fpm" not in syslog()
          and os.path.exists(P(root, "etc/nginx/conf.d/piratebox-security.conf")), syslog())
    os.remove(os.path.join(fake, "php-fail"))

    # 9. cookie flags not seen -> ini removed and PHP reloaded back
    root = make_root(t)
    open(os.path.join(fake, "no-cookie-flags"), "w").close()
    r = run(root, "install")
    check("cookie check failure: install reports failure", r.returncode != 0)
    check("cookie check failure: ini removed, PHP reloaded back", not os.path.exists(P(root, ini))
          and syslog().count("reload php8.4-fpm") == 2, syslog())
    os.remove(os.path.join(fake, "no-cookie-flags"))

    # 10. status, rollback without backup
    root = make_root(t)
    r = run(root, "status")
    check("status works before install", r.returncode == 0 and "shared-file rules: not installed" in r.stdout, r.stdout)
    r = run(root, "rollback")
    check("rollback with no backup refuses cleanly", r.returncode != 0 and "no web-security backup" in r.stderr, r.stderr)
    r = run(root, "bogus")
    check("unknown action refused", r.returncode == 2)

    shutil.rmtree(t, ignore_errors=True)
    print("%d failed" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
