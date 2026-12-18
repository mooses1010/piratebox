#!/usr/bin/env python3
"""Compares a computer with this project, or lists its hardware. READ-ONLY:
this program has no code that writes, installs, starts or stops anything.

  python3 recovery/check.py [--config FILE]     differences (sudo shows a little more)
  python3 recovery/check.py hardware            connected hardware

Works on a new installation and on one that was set up by other means; for the
latter give a file with your choices (recovery/install.conf.example)."""
import argparse
import glob
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import layout as L  # noqa: E402


def read(root, rel):
    try:
        with open(os.path.join(root, rel), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def ask_system(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout.strip()


def compare(c, root="/", services=True, run=ask_system, project=L.REPO):
    """(problems, notes)"""
    bad, notes = [], []
    want, own = L.expected(c, project), L.if_absent(c)
    for rel, (data, *_) in want.items():
        try:
            have = read(root, rel)
        except PermissionError:
            notes.append(f"/{rel} cannot be read without sudo")
            continue
        if have is None:
            bad.append(f"/{rel} is missing")
        elif have != data and not (rel == "etc/default/hostapd" and b'\nDAEMON_CONF="/etc/hostapd/hostapd.conf"' in b"\n" + have):
            bad.append(f"/{rel} differs from the project")
    bad += [f"/{rel} is missing" for rel in own if not os.path.lexists(os.path.join(root, rel))]
    for pat in ("usr/local/bin/piratebox*", "usr/local/bin/set_piratebox*", L.UNIT + "piratebox*"):
        for p in glob.glob(os.path.join(root, pat)):
            rel = os.path.relpath(p, root)
            if rel not in want and not any(rel.startswith(e) for e in L.ELSEWHERE) and os.path.basename(rel) not in L.NOT_PROGRAMS:
                notes.append(f"/{rel} is not part of these choices")
    lost = [n for n in L.web_files() if not os.path.exists(os.path.join(root, n))]
    if lost:
        bad.append(f"{len(lost)} website files are missing, e.g. /{lost[0]}")
    for rel, fn in L.BOOT:
        have = (read(root, rel) or b"").decode()
        if fn(have, c) != have:
            bad.append(f"/{rel} lacks a needed setting")
    if not glob.glob(os.path.join(root, "var/www/html/public/utility/maps/library/files/*")):
        notes.append("the map library is not there (docs/DISASTER-RECOVERY.md, part 5)")
    mode = re.search(r"(?m)^\s*mode\s*=\s*(\S+)", (read(root, "etc/piratebox/ups-autoshutdown.conf") or b"").decode())
    if c.battery != "none" and (not mode or mode[1] != "enabled"):
        bad.append(f"BATTERY PROTECTION IS NOT ON (mode: {mode[1] if mode else 'not configured'})")
    if services:
        for s, part in L.SERVICES:
            if c.has(part):
                a, e = run("systemctl", "is-active", s), run("systemctl", "is-enabled", s)
                if (a, e) != ("active", "enabled"):
                    bad.append(f"service {s}: {a}, {e}")
        failed = run("systemctl", "--failed", "--no-legend", "--plain")
        if failed:
            bad.append("failed units: " + ", ".join(x.split()[0] for x in failed.splitlines()))
        lack = [p for p in c.packages() if run("dpkg-query", "-W", "-f=${db:Status-Status}", p) != "installed"]
        if lack:
            bad.append("packages not installed: " + " ".join(lack))
        if not set(run("id", "-nG", c.user).split()) >= {"gpio", "i2c", "dialout"}:
            bad.append(f"{c.user} is not in the groups gpio, i2c and dialout")
        if c.has("mesh") and "piratebox-mesh" not in run("id", "-nG", "www-data").split():
            bad.append("www-data is not in the group piratebox-mesh")
    return bad, notes


def hardware(sysfs="/sys", dev="/dev"):
    """Opens no device."""
    def get(*p):
        try:
            with open(os.path.join(*p)) as f:
                return f.read().strip("\0\n ")
        except OSError:
            return ""
    print("Computer:  " + (get("/proc/device-tree/model") or "unknown"))
    print("USB:")
    names = {"0e8d:7612": "visitor Wi-Fi adapter (MT7612U): wifi_adapter = mt7612u",
             "0bda:2838": "RTL-SDR radio receiver", "0bda:2832": "RTL-SDR radio receiver"}
    for d in sorted(glob.glob(os.path.join(sysfs, "bus/usb/devices/*"))):
        vid, pid = get(d, "idVendor"), get(d, "idProduct")
        if not vid or vid == "1d6b":
            continue
        what = names.get(f"{vid}:{pid}", "")
        tty = glob.glob(d + "/*/tty/*") + glob.glob(d + "/*/ttyUSB*")
        if tty and not what:
            what = f"serial device {os.path.basename(tty[0])}; " + (
                f"if this is the ESP32's COM connector: esp32_serial = {get(d, 'serial')}" if vid == "1a86"
                else "mesh radios are chosen on /admin/mesh.php")
        print(f"  {vid}:{pid} {get(d, 'product') or '?'}  {what}")
    drv = [f"{os.path.basename(p)} {get(p, 'name')}" for p in sorted(glob.glob(os.path.join(sysfs, "bus/i2c/devices/*-*")))]
    print("I2C devices with a driver: " + (", ".join(drv) or "none"))
    print("I2C bus for OLED and battery board: " + ("ready" if os.path.exists(os.path.join(dev, "i2c-1")) else "off (comes with the installer and a reboot)"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="?", choices=["system", "hardware"], default="system")
    ap.add_argument("--config", default=L.CONF)
    ap.add_argument("--project", default=L.REPO, help="where the project lives on this computer, when comparing from another copy of it")
    a = ap.parse_args()
    if a.what == "hardware":
        return hardware()
    try:
        bad, notes = compare(L.Choices(a.config), project=a.project)
    except L.Stop as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 2
    print("\n".join(["PROBLEM  " + x for x in bad] + ["note     " + x for x in notes] + [f"{len(bad)} problem(s), {len(notes)} note(s)."]))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
