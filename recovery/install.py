#!/usr/bin/env python3
"""Sets up PirateBox on a FRESH Raspberry Pi OS Lite (64-bit, Debian 13 "trixie").
Guide: docs/DISASTER-RECOVERY.md

  python3 recovery/install.py                   show what would be done (changes nothing)
  sudo python3 recovery/install.py install      do it; safe to run again after an interruption
  python3 recovery/install.py firmware-tools    ESP32 build tools in ~/.venvs (no sudo)

It is not an update tool: `install` refuses a computer where PirateBox already
exists. It starts no PirateBox service (the next boot does), never switches on
the battery's automatic shutdown, and never writes to an ESP32 or a radio.
"""
import argparse
import json
import os
import platform
import pwd
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import layout as L  # noqa: E402
from layout import REPO, STATE, Stop  # noqa: E402

PLATFORMIO = "6.2.0"


def say(*a):
    print(*a, flush=True)


class Target:
    """The system at `root`. Tests give a folder and a `run` that only records."""

    def __init__(self, root, run, chown=True):
        self.root, self.run, self.chown = root, run, chown
        self.before = os.path.join(root, STATE, "before")
        self.changed = []

    def path(self, rel):
        return os.path.join(self.root, rel)

    def read(self, rel):
        try:
            with open(self.path(rel), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def own(self, p, mode, user, group):
        if self.chown:
            shutil.chown(p, user, group)
        os.chmod(p, mode)

    def folder(self, rel, mode, user, group):
        os.makedirs(self.path(rel), exist_ok=True)
        self.own(self.path(rel), mode, user, group)

    def write(self, rel, data, mode=None, user="root", group="root", when=None):
        """Replaces a file in one step; the distribution's version is kept once in STATE/before."""
        p, old = self.path(rel), self.read(rel)
        if old != data:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            kept = os.path.join(self.before, rel)
            if old is not None and not os.path.exists(kept):
                os.makedirs(os.path.dirname(kept), exist_ok=True)
                shutil.copy2(p, kept)
            with open(os.open(p + ".piratebox-new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(p + ".piratebox-new", p)
            self.changed.append(rel)
        if mode is not None:      # the boot partition (FAT) has no owners or modes
            self.own(p, mode, user, group)
        if when is not None:
            os.utime(p, (when, when))


def existing(root="/"):
    """Why this computer must not be touched, or None."""
    if os.path.exists(os.path.join(root, STATE, "state.json")):
        return None      # an earlier or interrupted run of this installer
    for p in ("var/www/html/includes/VERSION", "usr/local/bin/piratebox_status_helper.sh", "var/lib/piratebox-oled/progression.json",
              "etc/systemd/system/piratebox-status.service", "var/www/html/data/device-id.json"):
        if os.path.exists(os.path.join(root, p)):
            return f"/{p} exists"
    return None


def preflight(c, t):
    """Read-only. Every refusal happens here, before the first change."""
    why = existing(t.root)
    if why:
        raise Stop(f"PirateBox is already installed here ({why}). This program only sets up a fresh system. Nothing was changed.")
    if b"VERSION_CODENAME=trixie" not in (t.read("etc/os-release") or b""):
        raise Stop("this needs Raspberry Pi OS Lite based on Debian 13 (trixie): PHP 8.4 and the package list depend on it.")
    if t.read("etc/rpi-issue") is None:
        raise Stop("this is not Raspberry Pi OS; plain Debian lacks packages PirateBox needs.")
    for rel, _ in L.BOOT:
        if t.read(rel) is None:
            raise Stop(f"/{rel} is missing; is this Raspberry Pi OS?")
    for n in L.web_files():
        if n.endswith(".pdf"):
            with open(os.path.join(REPO, n), "rb") as f:
                if f.read(7) == b"version":
                    raise Stop(f"{os.path.basename(n)} is only a Git LFS pointer. Run: git lfs install && git lfs pull")


def preflight_computer(c):
    """The rest of the read-only checks, which only make sense on a real computer."""
    if os.geteuid() != 0:
        raise Stop("run with sudo")
    if platform.machine() != "aarch64":
        raise Stop("this needs the 64-bit system (aarch64)")
    try:
        home = pwd.getpwnam(c.user).pw_dir
    except KeyError:
        raise Stop(f"the account '{c.user}' does not exist")
    if os.path.dirname(REPO) != home.rstrip("/"):
        raise Stop(f"the project must be directly in {home}, for example {home}/piratebox (it is {REPO})")
    if time.time() < 1797000000:
        raise Stop("the clock is wrong (before December 2026). Connect Ethernet and wait for the time.")
    if shutil.disk_usage("/").free < 4e9:
        raise Stop("less than 4 GB free")
    try:
        with open("/sys/class/net/eth0/carrier") as f:
            wired = f.read().strip() == "1"
    except OSError:
        wired = False
    if not wired:
        raise Stop("connect Ethernet (eth0): afterwards SSH is only accepted there, and Wi-Fi serves visitors.")


def validations(c):
    return [["nginx", "-t"], ["php-fpm8.4", "-t"], ["nft", "-c", "-f", "/etc/nftables.conf"],
            ["dnsmasq", "--test", "-C", "/etc/dnsmasq.conf"], ["chronyd", "-p", "-f", "/etc/chrony/chrony.conf"],
            ["visudo", "-cf", "/etc/sudoers.d/piratebox-claude"]] \
        + ([["visudo", "-cf", "/etc/sudoers.d/piratebox-button"]] if c.has("buttons") else [])


def install(c, t, account_exists, ask=input):
    preflight(c, t)
    say(f"This turns this computer into a PirateBox (account {c.user}, visitor network '{c.ssid}' on {c.iface}).\n"
        "Wi-Fi will serve visitors; SSH stays on Ethernet only.")
    if ask("Type yes to go on: ").strip() != "yes":
        raise Stop("nothing was changed")
    commit = subprocess.run(["git", "-c", "safe.directory=" + REPO, "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() or "unknown"
    state = {"started": int(time.time()), "finished": None, "commit": commit, "choices": vars(c)}
    t.folder(STATE, 0o755, "root", "root")
    t.write(STATE + "/state.json", json.dumps(state, indent=1).encode(), 0o644)

    say("== 1/7 Packages")
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    t.run("apt-get", "update", env=env)
    # Debian's own switch against starting services during an installation.
    # Otherwise a second DHCP client could cut the SSH session half-way.
    hold, mine = t.path("usr/sbin/policy-rc.d"), b"#!/bin/sh\n# recovery/install.py, temporary\nexit 101\n"
    if t.read("usr/sbin/policy-rc.d") in (None, mine):
        t.write("usr/sbin/policy-rc.d", mine, 0o755)
    try:
        t.run("apt-get", "install", "-y", "--no-install-recommends", "-o", "Dpkg::Options::=--force-confold", *c.packages(), env=env)
    finally:
        if t.read("usr/sbin/policy-rc.d") == mine:
            os.unlink(hold)

    say("== 2/7 Accounts")
    for a in L.ACCOUNTS:
        if not account_exists(a):
            t.run("useradd", "--system", "--no-create-home", "--home-dir", "/nonexistent", "--shell", "/usr/sbin/nologin", "--user-group", a)
    t.run("usermod", "-aG", "gpio", "piratebox-gpio")
    t.run("usermod", "-aG", "piratebox-mesh", "www-data")
    t.run("usermod", "-aG", "gpio,i2c,dialout", c.user)

    say("== 3/7 Programs and configuration")
    for rel, (data, mode, user, group) in L.expected(c).items():
        t.write(rel, data, mode, user, group)
    t.folder("var/www/piratebox-tmp", 0o700, "www-data", "www-data")
    t.folder("var/lib/piratebox-oled", 0o750, "piratebox-gpio", "gpio")

    say("== 4/7 Website")
    t.run("runuser", "-u", c.user, "--", "python3", os.path.join(REPO, "tools/build_export_bundles.py"))
    exports = os.path.join(REPO, "var/www/html/public/utility/exports")
    for n in L.web_files() + [os.path.relpath(os.path.join(d, f), REPO) for d, _, fs in os.walk(exports) for f in fs]:
        os.makedirs(os.path.dirname(t.path(n)), exist_ok=True)
        shutil.copyfile(os.path.join(REPO, n), t.path(n))
    for d in ("data", "data/fieldsync", "data/mesh", "public/uploads"):
        t.folder("var/www/html/" + d, 0o775, "www-data", "www-data")
    t.folder("var/www/html/data/mode-request", 0o700, "www-data", "www-data")   # admin mode requests (docs/EMERGENCY-MODE.md)
    for name, text in (("qr-wifi", f"WIFI:T:nopass;S:{c.ssid};;"), ("qr-url", "http://piratebox/")):
        t.run("qrencode", "-o", t.path(f"var/www/html/public/assets/{name}.png"), "-s", "6", "-m", "2", text)
    t.write("var/www/html/includes/VERSION", f"{commit}  (installed {time.strftime('%Y-%m-%d %H:%M:%S %Z')})\n".encode(), 0o644, "www-data", "www-data")
    t.run("chown", "-R", "www-data:www-data", t.path("var/www/html"))
    for rel, (data, mode, user, group) in L.if_absent(c).items():
        if t.read(rel) is None:
            t.write(rel, data, mode, user, group, when=None if rel.endswith("hardware.conf") else 946684800)      # dated 2000: any backup is newer than a default
    link = t.path("etc/nginx/sites-enabled/default")
    os.makedirs(os.path.dirname(link), exist_ok=True)
    if not os.path.lexists(link):
        os.symlink("/etc/nginx/sites-available/default", link)

    say("== 5/7 Start-up settings")
    for rel, fn in L.BOOT:
        t.write(rel, fn(t.read(rel).decode(), c).encode())

    say("== 6/7 Checking before anything is switched on")
    for cmd in validations(c):
        t.run(*cmd)

    say("== 7/7 Services (they start at the next boot)")
    t.run("systemctl", "daemon-reload")
    t.run("systemctl", "unmask", "hostapd")
    t.run("systemctl", "disable", "bluetooth.service")
    t.run("systemctl", "mask", "wpa_supplicant.service")
    t.run("systemctl", "enable", *[s for s, part in L.SERVICES if c.has(part)])
    state["finished"] = int(time.time())
    t.write(STATE + "/state.json", json.dumps(state, indent=1).encode(), 0o644)
    say("\nInstalled. Now:\n" + steps(c))


def steps(c):
    return "\n".join(f"  {i}. {s}" for i, s in enumerate(L.next_steps(c), 1))


def plan(c):
    say("Packages: " + " ".join(c.packages()))
    say("Accounts: " + " ".join(L.ACCOUNTS))
    say("Files:    " + "\n          ".join("/" + p for p in sorted(L.expected(c))))
    say(f"Website:  {len(L.web_files())} files to /var/www/html")
    say("Services: " + " ".join(s for s, part in L.SERVICES if c.has(part)))
    say("Afterwards:\n" + steps(c))
    why = existing()
    if why:
        say(f"\nOn THIS computer `install` would refuse: PirateBox is already installed ({why}).")


def firmware_tools():
    if os.geteuid() == 0:
        raise Stop("run this without sudo")
    if shutil.disk_usage(os.path.expanduser("~")).free < 4e9:
        raise Stop("the ESP32 tools need about 2 GB; keep 4 GB free")
    venv = os.path.expanduser("~/.venvs/esp32-toolchain")
    if not os.path.exists(venv + "/bin/pio"):
        subprocess.run([sys.executable, "-m", "venv", venv], check=True)
        subprocess.run([venv + "/bin/pip", "install", f"platformio=={PLATFORMIO}"], check=True)
    subprocess.run([venv + "/bin/pio", "run"], cwd=os.path.join(REPO, "esp32-firmware"), check=True)
    say("The firmware builds. To put it on the connected board: bash tools/flash_esp32_supervisor.sh")


def run(*cmd, **kw):
    say("  $ " + " ".join(cmd))
    subprocess.run(cmd, check=True, **kw)


def account_exists(name):
    try:
        return bool(pwd.getpwnam(name))
    except KeyError:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", choices=["plan", "install", "firmware-tools"], default="plan")
    ap.add_argument("--config", default=L.CONF)
    a = ap.parse_args(argv)
    try:
        if a.command == "firmware-tools":
            firmware_tools()
        elif a.command == "plan":
            plan(L.Choices(a.config))
        else:
            c, t = L.Choices(a.config), Target("/", run)
            preflight(c, t)
            preflight_computer(c)
            os.umask(0o022)
            install(c, t, account_exists)
    except (Stop, subprocess.CalledProcessError, OSError) as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
