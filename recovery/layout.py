"""What an installed PirateBox consists of. Used by install.py (writes it on a
fresh system) and check.py (compares, read-only). This module changes nothing."""
import configparser
import glob
import json
import os
import re
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
STATE = "var/lib/piratebox-install"
CONF = os.path.join(REPO, "recovery/install.conf")
ORIGINAL_USER = "moose"

PACKAGES = {
    # web, network, tools the status helper and the pages call
    "core": "hostapd dnsmasq dhcpcd5 network-manager nginx php8.4-fpm php8.4-cli php8.4-mbstring nftables chrony "
            "util-linux-extra iw rfkill ethtool iproute2 qrencode git git-lfs curl rsync openssl gpg ca-certificates "
            "sudo raspi-utils python3 poppler-utils python3-pil fonts-dejavu-core "
            "python3-gpiozero python3-rpi-lgpio python3-smbus2 i2c-tools",
    "mt7612u": "firmware-mediatek",
    "oled": "python3-luma.oled",
    "serial": "python3-serial",
    "esp32": "python3-venv",
}
# Programs in /usr/local/bin: all are installed, services decide what runs. A
# missing optional module can then never break another one.
PROGRAMS = ["piratebox-silly", "piratebox_status_helper.sh", "piratebox_deploy.sh", "set_piratebox_mode.sh",
            "set_piratebox_ups_autoshutdown.sh", "setup_admin_password.sh", "purge_uploads.sh", "restart_hostapd.sh"]
NOT_PROGRAMS = {"piratebox_uplink.py"}      # optional Wi-Fi uplink: setup_piratebox_wifi_uplink.sh

UNIT = "etc/systemd/system/"
# (file in the project = path on the system, needed for)
CONFIG = [
    ("etc/NetworkManager/conf.d/98-piratebox-dns-ownership.conf", "core"),
    ("etc/NetworkManager/conf.d/99-piratebox.conf", "core"),
    ("etc/dhcpcd.conf", "core"), ("etc/dnsmasq.conf", "core"), ("etc/hostapd/hostapd.conf", "core"),
    (UNIT + "hostapd.service.d/override.conf", "core"),
    ("etc/nftables.conf", "core"),
    ("etc/nginx/conf.d/piratebox-gzip.conf", "core"), ("etc/nginx/sites-available/default", "core"),
    ("etc/nginx/conf.d/piratebox-security.conf", "core"), ("etc/nginx/snippets/piratebox-security-headers.conf", "core"),
    ("etc/php/8.4/fpm/php.ini", "core"), ("etc/php/8.4/fpm/conf.d/99-piratebox-security.ini", "core"),
    ("etc/php/8.4/fpm/conf.d/99-piratebox-session.ini", "core"),
    ("etc/php/8.4/fpm/pool.d/www.conf", "core"),
    ("etc/tmpfiles.d/piratebox-tmp.conf", "core"),
    ("etc/udev/rules.d/99-piratebox-external-ap.rules", "core"),
    ("etc/chrony/chrony.conf", "core"), (UNIT + "chrony.service.d/piratebox.conf", "core"),
    (UNIT + "piratebox-status.service", "core"), (UNIT + "piratebox-status.timer", "core"),
    (UNIT + "piratebox-backup.service", "core"), (UNIT + "piratebox-backup.timer", "core"),
    (UNIT + "piratebox-power-journal.service", "core"),
    # Emergency Mode saved across restarts + admin requests (docs/EMERGENCY-MODE.md).
    (UNIT + "piratebox-mode-restore.service", "core"),
    (UNIT + "piratebox-mode-request.path", "core"), (UNIT + "piratebox-mode-request.service", "core"),
    ("etc/sudoers.d/piratebox-claude", "core"),
    (UNIT + "piratebox-history-sample.service", "core"), (UNIT + "piratebox-history-sample.timer", "core"),
    (UNIT + "piratebox-oled.service", "oled"), (UNIT + "piratebox-oled-preview.socket", "oled"), (UNIT + "piratebox-oled-preview@.service", "oled"),
    ("etc/sudoers.d/piratebox-button", "buttons"), (UNIT + "piratebox-button.service", "buttons"),
    (UNIT + "piratebox-esp32-supervisor.service", "esp32"),
    (UNIT + "piratebox-fieldsync.service", "fieldsync"),
    ("etc/modules-load.d/piratebox-mesh.conf", "mesh"), (UNIT + "piratebox-mesh.service", "mesh"),
    (UNIT + "piratebox-lcd.service", "lcd"), (UNIT + "piratebox-lcd-preview.socket", "lcd"), (UNIT + "piratebox-lcd-preview@.service", "lcd"),
    (UNIT + "piratebox-touch.service", "touch"),
]
# In the project, but installed by something else or not in use:
ELSEWHERE = {
    "etc/nginx/openwebrx-location.conf": "tools/install_openwebrx.sh (a placeholder until then)",
    UNIT + "openwebrx.service": "tools/install_openwebrx.sh",
    "etc/openwebrx/": "tools/install_openwebrx.sh",
    "etc/nginx/sites-available/piratebox-admin-tls": "setup_piratebox_admin_tls.sh",
    "etc/nginx/snippets/piratebox-admin-http-open.conf": "installed as snippets/piratebox-admin-http.conf",
    "etc/nginx/snippets/piratebox-admin-http-redirect.conf": "setup_piratebox_admin_tls.sh enforce",
    "etc/piratebox/": "installed only if absent",
    "etc/systemd/system-shutdown/piratebox": "installed as /usr/lib/systemd/system-shutdown/piratebox with the LCD",
    "etc/nftables-fieldsync.conf": "tools/fieldsync_firewall_apply.sh (optional, not in use)",
    UNIT + "piratebox-fieldsync-firewall.": "tools/fieldsync_firewall_apply.sh (optional, not in use)",
    UNIT + "piratebox-uplink.": "setup_piratebox_wifi_uplink.sh (optional, not in use)",
    "etc/tmpfiles.d/piratebox-uplink.conf": "setup_piratebox_wifi_uplink.sh (optional, not in use)",
    UNIT + "piratebox-lcd": "tools/install_lcd.sh (optional 20x4 LCD)",
    UNIT + "piratebox-touch.service": "tools/install_touch.sh (optional touch panel)",
    UNIT + "piratebox-export.": "portable backups, switched on by hand (docs/DISASTER-RECOVERY.md)",
    "etc/system.d/": "old location, not used",
}
SERVICES = [
    ("dhcpcd", "core"), ("dnsmasq", "core"), ("hostapd", "core"), ("nginx", "core"), ("php8.4-fpm", "core"), ("nftables", "core"),
    ("chrony", "core"), ("piratebox-status.timer", "core"), ("piratebox-backup.timer", "core"), ("piratebox-power-journal", "core"),
    ("piratebox-mode-restore", "core"), ("piratebox-mode-request.path", "core"),
    ("piratebox-history-sample.timer", "core"), ("piratebox-oled", "oled"), ("piratebox-oled-preview.socket", "oled"), ("piratebox-button", "buttons"),
    ("piratebox-esp32-supervisor", "esp32"), ("piratebox-fieldsync", "fieldsync"), ("piratebox-mesh", "mesh"),
    # piratebox-touch.service is never switched on here either (docs/TOUCH-PANEL.md).
    # The preview only. piratebox-lcd.service, the display itself, is never
    # switched on by the installer: that needs the checklist in docs/LCD-20X4.md.
    ("piratebox-lcd-preview.socket", "lcd"),
]
ACCOUNTS = ["piratebox-gpio", "piratebox-fieldsync", "piratebox-mesh"]
# Same list as piratebox_deploy.sh: never copied over.
LIVE_DATA = ("data/chat.json", "data/messages.json", "data/recovery-messages.json", "data/mode-transitions.log", "data/bulletin.json",
             "data/content-profile.json", "data/connection-stats.json", "data/device-history.json", "data/review-boundary.json",
             "data/travel-mode.json", "data/travel-mode-quarantine/", "data/fieldsync/", "data/mesh/", "public/uploads/",
             "data/*.meta.json", "data/*.corrupt-*", "data/*.tmp.*", "data/flood.json", "data/flood.json.lock", "data/mode-request/")


class Stop(Exception):
    pass


class Choices:
    def __init__(self, path=None, text=None):
        c = configparser.ConfigParser(interpolation=None)
        if text is not None:
            c.read_string(text)
        elif not c.read(path):
            raise Stop(f"{path} not found. Copy recovery/install.conf.example to recovery/install.conf and fill it in.")
        s = c["piratebox"] if "piratebox" in c else {}
        yn = "yes|no"
        allowed = {"user": r"[a-z_][a-z0-9_-]{0,31}", "wifi_adapter": "mt7612u|builtin", "ssid": r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,31}",
                   "channel": "[1-9]|1[0-3]", "country": "[A-Z]{2}", "battery": "waveshare-hat-d|none", "rtc": "ds3231|none",
                   "oled": yn, "buttons": yn, "esp32": yn, "mesh": yn, "fieldsync": yn, "lcd": yn, "touch": yn, "esp32_serial": "[A-Za-z0-9_-]*"}
        for k in s:
            if k not in allowed:
                raise Stop(f"install.conf: unknown setting '{k}'")
        for k, rx in allowed.items():
            v = (s.get(k) or "").strip()
            if k in ("lcd", "touch") and not v:
                v = "no"                        # newer than some install.conf files
            if k == "battery" and not v:
                raise Stop("install.conf: 'battery' is not answered. Write waveshare-hat-d or none, so that battery protection "
                           "is never left out by accident.")
            if not re.fullmatch(rx, v):
                raise Stop(f"install.conf: '{k} = {v}' is not valid (expected {rx})")
            setattr(self, k, v)
        if self.user in ACCOUNTS + ["root", "www-data", "openwebrx"]:
            raise Stop("install.conf: 'user' must be your own login account")
        self.iface = "pb-ap" if self.wifi_adapter == "mt7612u" else "wlan0"

    def has(self, part):
        return part == "core" or getattr(self, part) == "yes"

    def packages(self):
        names = ["core"] + (["mt7612u"] if self.wifi_adapter == "mt7612u" else []) + [p for p in ("oled", "esp32") if self.has(p)]
        if self.has("esp32") or self.has("mesh"):
            names.append("serial")
        return [p for n in names for p in PACKAGES[n].split()]


def render(rel, text, c, repo=REPO):
    """Project file -> installed file. With the original account and folder only
    the visitor interface name differs from the project."""
    home = os.path.dirname(repo)
    text = re.sub(rf"/home/{ORIGINAL_USER}/piratebox(?![\w-])", "\0R", text).replace(f"/home/{ORIGINAL_USER}/", "\0H/")
    text = re.sub(rf"(?<![\w./-]){ORIGINAL_USER}(?![\w-])", c.user, text)
    text = text.replace("\0R", repo).replace("\0H", home)
    if rel == "etc/hostapd/hostapd.conf":
        for k, v in (("interface", c.iface), ("ssid", c.ssid), ("channel", c.channel), ("country_code", c.country)):
            text = re.sub(rf"(?m)^{k}=.*$", f"{k}={v}", text)
        if c.wifi_adapter == "builtin":      # these abilities belong to the external adapter
            text = re.sub(r"(?m)^(ht_capab=.*)$", r"#\1", text)
    elif rel == "etc/dnsmasq.conf":
        text = re.sub(r"(?m)^interface=.*$", f"interface={c.iface}", text)
    elif rel == "etc/dhcpcd.conf":
        text = re.sub(r"(?m)^interface pb-ap$", f"interface {c.iface}", text)
    elif rel.endswith("hostapd.service.d/override.conf") and c.wifi_adapter == "builtin":
        text = re.sub(r"(?m)^(BindsTo|After|ConditionPathExists)=(.*)$",
                      lambda m: f"{m[1]}=" + m[2].replace(r"pb\x2dap", "wlan0").replace("pb-ap", "wlan0"), text)
    elif rel == "piratebox_ap_health.py":      # the health page watches the interface that serves visitors
        text = text.replace('IFACE = "pb-ap"', f'IFACE = "{c.iface}"')
    return text


def source(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        return f.read()


def programs(c=None):
    top = [os.path.basename(p) for p in glob.glob(os.path.join(REPO, "piratebox_*.py"))]
    if c is not None and not c.has("lcd") and not c.has("oled"):       # the OLED reads its reports with the LCD's modules
        top = [n for n in top if not n.startswith("piratebox_lcd")]
    return sorted(set(top) - NOT_PROGRAMS) + PROGRAMS


def expected(c, project=REPO):
    """{path on the system: (bytes, mode, user, group)} for all program and configuration files."""
    out = {"usr/local/bin/" + n: (render(n, source(n), c, project).encode(), 0o755, "root", "root") for n in programs(c)}
    for rel, part in CONFIG:
        if c.has(part):
            out[rel] = (render(rel, source(rel), c, project).encode(), 0o440 if "sudoers.d" in rel else 0o644, "root", "root")
    if c.has("lcd"):                        # the last word of a shutdown, docs/SAFE-SHUTDOWN.md
        out["usr/lib/systemd/system-shutdown/piratebox"] = (source("etc/systemd/system-shutdown/piratebox").encode(), 0o755, "root", "root")
    out["etc/default/hostapd"] = (b'DAEMON_CONF="/etc/hostapd/hostapd.conf"\n\nDAEMON_OPTS=""\n', 0o644, "root", "root")
    out["etc/modules-load.d/i2c.conf"] = (b"i2c-dev\n", 0o644, "root", "root")
    return out


def if_absent(c):
    """Files that belong to the operator once they exist."""
    out = {
        "etc/nginx/.piratebox_admin_htpasswd": ("", 0o640, "root", "www-data"),      # empty: nobody can log in yet
        "etc/nginx/snippets/piratebox-admin-http.conf": (source("etc/nginx/snippets/piratebox-admin-http-open.conf"), 0o644, "root", "root"),
        "etc/nginx/openwebrx-location.conf": ("# Radio (OpenWebRX) is not installed. tools/install_openwebrx.sh replaces this file.\n", 0o644, "root", "root"),
        "var/www/html/data/travel-mode.json": ('{"travel_mode": false}\n', 0o644, "www-data", "www-data"),
    }
    if c.battery != "none":
        conf = source("etc/piratebox/ups-autoshutdown.conf")
        if not re.search(r"(?m)^mode=disabled$", conf):
            raise Stop("etc/piratebox/ups-autoshutdown.conf in the project must start with mode=disabled")
        out["etc/piratebox/ups-autoshutdown.conf"] = (conf, 0o644, "root", "root")
    if c.esp32_serial:
        out["etc/piratebox/hardware.conf"] = (f"# from recovery/install.conf\nesp32_bridge_serial={c.esp32_serial}\n", 0o644, "root", "root")
    if c.has("lcd"):
        conf = source("etc/piratebox/lcd.conf")
        if not re.search(r"(?m)^approved=no$", conf):
            raise Stop("etc/piratebox/lcd.conf in the project must start with approved=no")
        out["etc/piratebox/lcd.conf"] = (conf, 0o644, "root", "root")
        out["etc/piratebox/shutdown.conf"] = (source("etc/piratebox/shutdown.conf"), 0o644, "root", "root")
    if c.has("touch"):
        conf = source("etc/piratebox/touch.conf")
        if not re.search(r"(?m)^approved=no$", conf):
            raise Stop("etc/piratebox/touch.conf in the project must start with approved=no")
        out["etc/piratebox/touch.conf"] = (conf, 0o644, "root", "root")
    if c.has("fieldsync"):
        out["var/www/html/data/fieldsync/config.json"] = (source("etc/piratebox/fieldsync-initial-config.json"), 0o644, "www-data", "www-data")
    if c.has("mesh"):
        if REPO not in sys.path:
            sys.path.insert(0, REPO)
        import piratebox_mesh_policy
        out["var/www/html/data/mesh/policy.json"] = (json.dumps(piratebox_mesh_policy.DEFAULT_POLICY) + "\n", 0o644, "www-data", "www-data")
    return {k: (v[0].encode(), *v[1:]) for k, v in out.items()}


def boot_config(text, c):
    """config.txt with I2C and the hardware clock (if chosen) switched on for every Pi model."""
    want = ["dtparam=i2c_arm=on"] + (["dtoverlay=i2c-rtc,ds3231"] if c.rtc == "ds3231" else [])
    active, section = set(), "all"
    for line in text.splitlines():
        m = re.match(r"\s*\[(.+)\]\s*$", line)
        if m:
            section = m[1].strip().lower()
        elif section == "all":
            active.add(line.strip())
    missing = [w for w in want if w not in active]
    if not missing:
        return text
    return text.rstrip("\n") + "\n\n[all]\n# PirateBox\n" + "\n".join(missing) + "\n"


def boot_cmdline(text, c):
    """One line, always: a second line would be ignored by the firmware."""
    want = f"cfg80211.ieee80211_regdom={c.country}"
    if want in text.split():
        return text
    return " ".join([w for w in text.split() if not w.startswith("cfg80211.ieee80211_regdom=")] + [want]) + "\n"


BOOT = (("boot/firmware/config.txt", boot_config), ("boot/firmware/cmdline.txt", boot_cmdline))


def web_files():
    """Tracked website files, without anything visitors or services write."""
    names = subprocess.run(["git", "-c", "safe.directory=" + REPO, "-C", REPO, "ls-files", "-z", "var/www/html"], capture_output=True, check=True).stdout.decode().split("\0")
    return [n for n in names if n and not n[len("var/www/html/"):].startswith(LIVE_DATA)]


def next_steps(c):
    out = ["restore your backup NOW, before the first start (docs/DISASTER-RECOVERY.md, part 5)",
           "sudo setup_admin_password.sh      (only without a backup that contains it; the admin page is locked until then)",
           "sudo reboot", "sudo python3 recovery/check.py",
           f"sudo PIRATEBOX_USER={c.user} ./setup_piratebox_admin_tls.sh install      (keeps restored certificates)"]
    if c.has("esp32"):
        out.append("ESP32: a board that already carries the firmware just works; for a new one see docs/DISASTER-RECOVERY.md, part 4")
    if c.has("lcd"):
        out.append("The 20x4 LCD stays OFF. With the display in hand follow docs/LCD-20X4.md; until then /admin/lcd.php shows a preview")
    if c.has("touch"):
        out.append("The touch panel stays OFF. With the panel in hand follow docs/TOUCH-PANEL.md; until then /admin/panel.php shows a preview")
    if c.battery != "none":
        out.append("BATTERY PROTECTION IS OFF until you check the readings and switch it on yourself:\n"
                   "       sudo set_piratebox_ups_autoshutdown.sh status      (the voltage must match a meter)\n"
                   "       sudo set_piratebox_ups_autoshutdown.sh dry-run     (then run on battery once)\n"
                   "       sudo set_piratebox_ups_autoshutdown.sh enabled")
    return out
