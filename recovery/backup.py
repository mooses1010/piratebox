#!/usr/bin/env python3
"""Portable PirateBox backups: create, check, inspect, restore. docs/DISASTER-RECOVERY.md

Separate from the installed 6-hourly backup (tools/backup_piratebox_data.sh),
which this neither uses nor changes. Nothing runs by itself; nothing here ever
stops or starts a service.

  backup.py init DEST                          prepare a folder (once)
  backup.py create DEST [...]                  add a backup set
  backup.py export NAME --config FILE          create at a configured destination
  backup.py list DEST
  backup.py verify DEST [SET]                  hashes; contents too with the passphrase
  backup.py restore DEST SET --target DIR      PREVIEW; add --apply to write
  backup.py extract DEST SET --to EMPTYDIR     everything, for reading by hand
  backup.py undo --target DIR --journal NAME   take back one restore
  backup.py prune DEST --keep N                PREVIEW; add --apply to delete

Layout (format 1; plain files, fine on exFAT/NTFS/SMB):
  DEST/.piratebox-backup            marker: an unmounted mountpoint has none
  DEST/README.txt                   how to recover without this program
  DEST/assets/ab/abcdef...          large static files, stored once, by SHA-256
  DEST/sets/ID/manifest.json        version, date, source, groups; no file names
              /state.tar.gz[.gpg]   changing data, with index.json (hashes, owners)
              /private.tar.gz.gpg   keys and credentials - only ever encrypted
              /assets.json          which assets belong to this set, under which path
              /SHA256SUMS           written last: a set without it is incomplete
"""
import argparse
import collections
import configparser
import contextlib
import fnmatch
import getpass
import gzip
import grp
import hashlib
import io
import json
import os
import platform
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

FORMAT = 1
MARKER = ".piratebox-backup"
SMALL = 16 * 1024 * 1024
MARGIN = 50 * 1024 * 1024
JOURNALS = "var/lib/piratebox-restore"
WEB = "var/www/html/"
MAPS = WEB + "public/utility/maps/library/"
DOCS = WEB + "public/utility/library/files/"
BATTERY = "etc/piratebox/ups-autoshutdown.conf"
HARDWARE = "etc/piratebox/hardware.conf"
PROGRESSION = "var/lib/piratebox-oled/progression.json"
SKIP = ("*.lock", "*.tmp", "*.partial", "*.restoring", ".*.swp")

# name, kind, what, paths (globs below the root; ** = any depth), services that
# write it and must be stopped before it is restored on a running PirateBox.
Group = collections.namedtuple("Group", "name kind what paths services")
GROUPS = [
    Group("community", "state", "chat, messages, bulletins, recovery messages, their ID counters, uploads (hidden ones too), device ID, mode log",
          [WEB + "data/" + f for f in ("chat.json", "messages.json", "bulletin.json", "recovery-messages.json",
                                       "chat.json.meta.json", "messages.json.meta.json", "bulletin.json.meta.json",
                                       "recovery-messages.json.meta.json", "*.corrupt-*",
                                       "device-id.json", "mode-transitions.log")] + [WEB + "public/uploads/**"], ["php8.4-fpm"]),
    Group("settings", "state", "temperature unit, travel mode, GNSS visibility, FieldSync and local information settings, saved Normal/Emergency mode",
          [WEB + "data/" + f for f in ("temp-unit.json", "travel-mode.json", "travel-units.json", "content-profile.json",
                                       "review-boundary.json", "gnss-policy.json", "lcd.json", "oled.json", "touch.json", "fieldsync/config.json",
                                       "utility/local/state/**", "travel-mode-quarantine/**")] + ["var/lib/piratebox-mode/state"],
          ["php8.4-fpm", "piratebox-fieldsync"]),
    Group("device-history", "state", "connection, device, power and clock history",
          [WEB + "data/connection-stats.json", WEB + "data/device-history.json", "var/lib/piratebox-power/journal.jsonl",
           "var/lib/piratebox-clock/state.json"], ["piratebox-status.timer", "piratebox-power-journal"]),
    Group("progression", "state", "XP, achievements, orders, voyages, personality, Silly Mode",
          ["var/lib/piratebox-oled/" + f for f in ("progression.json", "progression.json.previous",
                                                   "progression.json.daily", "silly-mode.json", "flair.json")], ["piratebox-oled"]),
    Group("trips", "state", "Voyage Computer trips, totals and records",
          ["var/lib/piratebox-esp32/trips.json", "var/lib/piratebox-esp32/trips.json.previous"], ["piratebox-esp32-supervisor"]),
    Group("sensor-setup", "state", "temperature probe names and known sensors",
          ["var/lib/piratebox-esp32/ds18b20-roles.json", "var/lib/piratebox-esp32/known-sensors.json"],
          ["piratebox-esp32-supervisor"]),
    Group("sensor-history", "state", "measurements over time", ["var/lib/piratebox-history/*.json"],
          ["piratebox-history-sample.timer"]),
    Group("mesh", "state", "mesh history, settings, approved radios",
          ["var/lib/piratebox-mesh/**", WEB + "data/mesh/policy.json", WEB + "data/mesh/selection.json"],
          ["piratebox-mesh", "php8.4-fpm"]),
    Group("fieldsync-cache", "state", "last downloaded news, weather and alerts", ["var/lib/piratebox-fieldsync/**"],
          ["piratebox-fieldsync"]),
    Group("hardware-setup", "state", "battery protection, battery calibration, hardware serial numbers",
          [BATTERY, "etc/piratebox/ups-calibration.conf", HARDWARE], ["piratebox-status.timer"]),
    Group("admin-tls", "private", "admin certificate authority and server key",
          ["etc/piratebox/admin-ca/**", "etc/piratebox/admin-tls/**", "etc/piratebox/admin-ca-public/**",
           WEB + "data/admin-tls-info.json"], ["nginx"]),
    Group("admin-password", "private", "admin page password (hashed)", ["etc/nginx/.piratebox_admin_htpasswd"], ["nginx"]),
    Group("radio-settings", "private", "OpenWebRX settings, users and bookmarks",
          ["var/lib/openwebrx/settings.json", "var/lib/openwebrx/users.json", "var/lib/openwebrx/bookmarks*.json"], ["openwebrx"]),
    # Kept for reading and comparing; restore never puts these in place.
    Group("network-profiles", "reference", "saved networks with passwords",
          ["etc/NetworkManager/system-connections/**", "etc/netplan/*.yaml"], []),
    Group("ssh-identity", "reference", "SSH host keys and the operator's SSH folder", ["etc/ssh/ssh_host_*", "@home/.ssh/**"], []),
    Group("system-config", "reference", "system configuration as it was",
          ["etc/hostapd/*.conf", "etc/dnsmasq.conf", "etc/dhcpcd.conf", "etc/nftables.conf", "etc/nginx/**", "etc/php/*/fpm/**",
           "etc/chrony/**", "etc/NetworkManager/conf.d/**", "etc/systemd/system/**", "etc/udev/rules.d/**",
           "etc/tmpfiles.d/**", "etc/piratebox/lcd.conf", "etc/piratebox/shutdown.conf", "etc/piratebox/touch.conf", "etc/modules-load.d/**", "etc/sudoers.d/**", "etc/openwebrx/**", "etc/hostname", "etc/hosts",
           "etc/fstab", "etc/adjtime", "etc/default/hostapd", "var/spool/cron/crontabs/**", "boot/firmware/config.txt", "boot/firmware/cmdline.txt",
           WEB + "includes/VERSION"], []),
]
ASSETS = {
    "maps": ("offline map library", [MAPS + "files/**", MAPS + "orig/**", MAPS + "thumbs/**"]),
    "documents": ("document library (also in Git / Git LFS)", [DOCS + "**"]),
    "firmware": ("ESP32 flash images kept by the operator", ["@home/piratebox-esp32-firmware-backups/**"]),
    "source": ("the project itself with its history, as a Git bundle", []),
}


class Stop(Exception):
    pass


def say(*a):
    print(*a, flush=True)


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError:      # some network filesystems cannot
        pass
    finally:
        os.close(fd)


def write_json(path, obj):
    tmp = path + ".partial"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def safe_rel(rel):
    """A path from a backup may only ever point below the target."""
    if not rel or rel.startswith("/") or "\\" in rel or "\0" in rel or any(p in ("", ".", "..") for p in rel.split("/")):
        raise Stop(f"unsafe path in the backup: {rel!r}")
    return rel


# --- finding and reading files ---------------------------------------------------

def find(root, home, patterns, problems):
    """[(archive path, real path)] of regular files; symlinks are never followed."""
    out = {}

    def walk(top, base):
        try:
            names = sorted(os.listdir(top))
        except PermissionError:
            problems.append("no permission: " + base)
            return
        except (FileNotFoundError, NotADirectoryError):
            return
        for n in names:
            yield from entry(os.path.join(top, n), base + "/" + n, True)

    def entry(real, rel, deep):
        try:
            st = os.lstat(real)
        except PermissionError:
            problems.append("no permission: " + rel)
            return
        except OSError:
            return
        if stat.S_ISDIR(st.st_mode) and deep:
            yield from walk(real, rel)
        elif stat.S_ISREG(st.st_mode) and not any(fnmatch.fnmatch(os.path.basename(rel), s) for s in SKIP):
            yield rel, real

    for pat in patterns:
        base = root
        rel = pat
        if pat.startswith("@home/"):
            base, rel = home, pat[6:]
        prefix = "operator-home/" if base is home and pat.startswith("@home/") else ""
        head, _, tail = rel.rpartition("/")
        if tail == "**":
            items = walk(os.path.join(base, head), prefix + head)
        elif "*" in head:      # one wildcard folder, e.g. etc/php/*/fpm/**
            items = ()
        elif "*" in tail:
            items = (x for x in walk(os.path.join(base, head), prefix + head)
                     if fnmatch.fnmatch(x[0][len(prefix + head) + 1:], tail) and "/" not in x[0][len(prefix + head) + 1:])
        else:
            items = entry(os.path.join(base, rel), prefix + rel, False)
        if "*" in head:
            first, _, rest = head.partition("/*")
            with contextlib.suppress(OSError):
                for d in sorted(os.listdir(os.path.join(base, first))):
                    for r, p in find(root, home, [f"{first}/{d}{rest}/{tail}"], problems):
                        out[r] = p
        for r, p in items:
            out[r] = p
    return sorted(out.items())


# Known and deliberately not saved: requests in flight, copies made by updates
# and restores (they stay on the card and in a card image), what Git provides.
TRANSIENT = ("*/requests.json", WEB + "data/trip-request.json", WEB + "data/flood.json", WEB + "data/mode-request/*", WEB + "data/mesh/queue*", "var/lib/piratebox-*/update-*",
             "var/lib/piratebox-restore/*", "var/lib/piratebox-install/*", "*.before-restore-*", "*.damaged-*", "*.rescued")


def uncovered(root, home, repo):
    """Persistent files that no group saves: new features must not be forgotten."""
    known = {rel for g in GROUPS for rel, _ in find(root, home, g.paths, [])}
    dirs = [WEB + "data/**"]
    with contextlib.suppress(OSError):
        dirs += [f"var/lib/{n}/**" for n in sorted(os.listdir(os.path.join(root, "var/lib"))) if n.startswith("piratebox-")]
    return [rel for rel, _ in find(root, home, dirs, [])
            if rel not in known and not any(fnmatch.fnmatch(rel, t) for t in TRANSIENT) and not os.path.exists(os.path.join(repo, rel))]


def owner_names(st):
    try:
        u = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        u = str(st.st_uid)
    try:
        g = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        g = str(st.st_gid)
    return u, g


def read_stable(real):
    """(stat, bytes) of one whole version of a small file that may be replaced
    or rewritten while we read."""
    for _ in range(5):
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            a = os.fstat(f.fileno())
            data = f.read()
            b = os.fstat(f.fileno())
        if (a.st_mtime_ns, a.st_size) == (b.st_mtime_ns, b.st_size) and len(data) == a.st_size:
            return a, data
        time.sleep(0.2)
    raise Stop(f"{real} keeps changing while it is read")


class HashingReader:
    def __init__(self, f):
        self.f, self.h, self.n = f, hashlib.sha256(), 0

    def read(self, n=-1):
        b = self.f.read(n)
        self.h.update(b)
        self.n += len(b)
        return b


# --- encryption: GnuPG, so a backup can be opened without this program ------------

class Crypto:
    def __init__(self, passphrase=None, recipient_file=None, gnupg_home=None):
        self.passphrase, self.recipient_file, self.gnupg_home = passphrase, recipient_file, gnupg_home

    def __bool__(self):
        return bool(self.passphrase or self.recipient_file)

    @contextlib.contextmanager
    def _gpg(self, args, **kw):
        home = None
        fds = ()
        try:
            cmd = ["gpg", "--batch", "--no-tty", "--quiet"]
            if self.gnupg_home:
                cmd += ["--homedir", self.gnupg_home]
            else:
                home = tempfile.mkdtemp(prefix="pbgpg")
                cmd += ["--homedir", home]
            if self.passphrase is not None:
                r, w = os.pipe()
                os.write(w, self.passphrase.encode() + b"\n")
                os.close(w)
                fds = (r,)
                cmd += ["--pinentry-mode", "loopback", "--passphrase-fd", str(r)]
            p = subprocess.Popen(cmd + args, pass_fds=fds, stderr=subprocess.PIPE, **kw)
            for f in fds:
                os.close(f)
            yield p
        finally:
            if home:
                subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                shutil.rmtree(home, ignore_errors=True)

    @contextlib.contextmanager
    def writer(self, path):
        common = ["--cipher-algo", "AES256", "--compress-algo", "none", "--output", path]
        if self.recipient_file:
            me, how = Crypto(None, self.recipient_file), ["--trust-model", "always", "--recipient-file", self.recipient_file, "--encrypt"]
        else:
            me, how = self, ["--s2k-digest-algo", "SHA512", "--s2k-count", "65011712", "--symmetric"]
        with me._gpg(common + how, stdin=subprocess.PIPE) as p:
            try:
                yield p.stdin
                p.stdin.close()
            except BrokenPipeError:
                pass
            err = p.stderr.read().decode(errors="replace")
            if p.wait():
                raise Stop("gpg could not encrypt: " + err.strip()[-300:])

    @contextlib.contextmanager
    def reader(self, path):
        with self._gpg(["--decrypt", path], stdout=subprocess.PIPE) as p:
            err = b""
            try:
                yield p.stdout
                while p.stdout.read(1 << 20):      # to the end: gpg reports tampering last
                    pass
            finally:
                p.stdout.close()
                err = p.stderr.read()
                code = p.wait()
            if code:
                raise Stop("gpg could not decrypt (wrong passphrase or key, or damaged file): "
                           + err.decode(errors="replace").strip()[-200:])


# --- creating ----------------------------------------------------------------------

README = """PirateBox backup (format 1)

Each folder in sets/ is one backup. Use recovery/backup.py from the PirateBox
project (https://github.com/mooses1010/piratebox) to check and restore it:

  python3 recovery/backup.py list THIS-FOLDER
  python3 recovery/backup.py verify THIS-FOLDER

Without that program:
  gpg --decrypt sets/ID/state.tar.gz.gpg | tar -xz      (asks for the passphrase)
  sets/ID/assets.json names each file in assets/ (stored under its SHA-256)
  assets of the group "source" include the whole project as a Git bundle:
  git clone piratebox.bundle piratebox
"""


def need_dest(dest):
    if not os.path.isfile(os.path.join(dest, MARKER)):
        raise Stop(f"{dest} is not a prepared backup folder (no {MARKER}). Is the drive mounted? "
                   f"For a new folder: backup.py init {dest}")
    with open(os.path.join(dest, MARKER)) as f:
        v = json.load(f).get("format")
    if v != FORMAT:
        raise Stop(f"{dest} has backup format {v}; this program reads format {FORMAT}.")


def init(dest):
    os.makedirs(dest, exist_ok=True)
    if os.path.exists(os.path.join(dest, MARKER)):
        need_dest(dest)
        return
    if os.listdir(dest):
        extra = [n for n in os.listdir(dest) if n not in ("lost+found", "System Volume Information")]
        if extra:
            raise Stop(f"{dest} is not empty ({extra[0]} ...). Use an empty folder.")
    os.makedirs(os.path.join(dest, "assets"))
    os.makedirs(os.path.join(dest, "sets"))
    with open(os.path.join(dest, "README.txt"), "w") as f:
        f.write(README)
    write_json(os.path.join(dest, MARKER), {"format": FORMAT})


def git(repo, *a):
    # safe.directory: with sudo the project belongs to someone else
    return subprocess.run(["git", "-c", "safe.directory=" + repo, "-C", repo, *a], capture_output=True, text=True, check=True).stdout.strip()


def source_info(root, repo):
    info = {"arch": platform.machine(), "os": "", "commit": "", "deployed": ""}
    with contextlib.suppress(OSError):
        for line in open(os.path.join(root, "etc/os-release")):
            if line.startswith("PRETTY_NAME="):
                info["os"] = line.split("=", 1)[1].strip().strip('"')
    with contextlib.suppress(OSError):
        info["deployed"] = open(os.path.join(root, WEB, "includes/VERSION")).read().strip()[:80]
    with contextlib.suppress(OSError, subprocess.CalledProcessError):
        info["commit"] = git(repo, "rev-parse", "HEAD")
    return info


def write_archive(stream, groups, files, counts, warnings):
    """tar.gz to `stream`; index.json is the last member."""
    index = []
    with gzip.GzipFile(fileobj=stream, mode="wb", compresslevel=6, mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as tar:
        def add(name, data_len, fileobj, mtime=0.0):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mtime, ti.mode = data_len, mtime, 0o600
            tar.addfile(ti, fileobj)
        for g in groups:
            for rel, real in files[g.name]:
                safe_rel(rel)
                try:
                    size = os.lstat(real).st_size
                    if size <= SMALL:
                        st, data = read_stable(real)
                        digest, size = hashlib.sha256(data).hexdigest(), len(data)
                        if rel.endswith(".json"):
                            try:
                                json.loads(data)
                            except ValueError:
                                warnings.append(f"{rel} is not valid JSON; saved as it is")
                        add(f"{g.name}/{rel}", size, io.BytesIO(data), st.st_mtime)
                    else:
                        with open(real, "rb") as f:
                            st = os.fstat(f.fileno())
                            h = HashingReader(f)
                            size = st.st_size
                            add(f"{g.name}/{rel}", size, h, st.st_mtime)
                            if h.n != size or os.fstat(f.fileno()).st_mtime_ns != st.st_mtime_ns:
                                raise Stop(f"{real} changed while it was copied; try again")
                            digest = h.h.hexdigest()
                except FileNotFoundError:
                    warnings.append(f"{rel} disappeared while the backup ran")
                    continue
                u, gname = owner_names(st)
                index.append({"group": g.name, "path": rel, "size": size, "sha256": digest, "mtime": st.st_mtime,
                              "mode": stat.S_IMODE(st.st_mode), "user": u, "owner_group": gname})
                counts[g.name] = counts.get(g.name, 0) + 1
        data = json.dumps({"format": FORMAT, "files": index}).encode()
        add("index.json", len(data), io.BytesIO(data), time.time())
    return index


def asset_list(names, root, home, problems):
    out = []
    for n in names:
        if n == "source":
            continue
        for rel, real in find(root, home, ASSETS[n][1], problems):
            out.append((n, rel, real))
    return out


def put_asset(dest, digest, real, link):
    final = os.path.join(dest, "assets", digest[:2], digest)
    if os.path.lexists(final):
        return 0
    os.makedirs(os.path.dirname(final), exist_ok=True)
    if link:
        os.symlink(os.path.abspath(real), final)
        return os.path.getsize(real)
    tmp = final + ".partial"
    h = hashlib.sha256()
    n = 0
    with open(real, "rb") as src, open(tmp, "wb") as dst:
        for b in iter(lambda: src.read(1 << 20), b""):
            h.update(b)
            dst.write(b)
            n += len(b)
        dst.flush()
        os.fsync(dst.fileno())
    if h.hexdigest() != digest:
        os.unlink(tmp)
        raise Stop(f"{real} changed while it was copied; try again")
    os.replace(tmp, final)
    return n


def create(dest, root="/", home=None, repo=None, crypto=None, allow_unencrypted=False, skip_private=False, groups=None,
           assets=("maps", "documents"), link_assets=False, rehash=False, scratch=None):
    """Adds one set. Returns (set id, manifest). Never changes anything under `root`."""
    need_dest(dest)
    crypto = Crypto() if crypto is None else crypto
    home = home or os.path.expanduser("~")
    repo = repo or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    if not crypto and not allow_unencrypted:
        raise Stop("This backup holds messages, uploads and history, so it is encrypted by default: give "
                   "--ask-passphrase, --passphrase-file or --recipient-file. (--unencrypted leaves it readable and "
                   "always leaves out keys and passwords.)")
    for g in groups or []:
        if g not in [x.name for x in GROUPS]:
            raise Stop(f"unknown group {g}")
    for a in assets:
        if a not in ASSETS:
            raise Stop(f"unknown asset group {a}")
    chosen = [g for g in GROUPS if not groups or g.name in groups]
    state = [g for g in chosen if g.kind == "state"]
    private = [g for g in chosen if g.kind != "state"] if crypto and not skip_private else []
    problems, warnings, counts, files = {}, [], {}, {}
    for g in state + private:
        p = []
        files[g.name] = find(root, home, g.paths, p)
        for rel, real in list(files[g.name]):
            if not os.access(real, os.R_OK):
                p.append("no permission: " + rel)
                files[g.name].remove((rel, real))
        if p:
            problems[g.name] = len(p)

    # Assets: hash (remembered by size and time), then copy only what is new.
    p = []
    alist = asset_list(assets, root, home, p)
    if p:
        problems["assets"] = len(p)
    cache_path = os.path.join(dest, "asset-hashes.json")
    cache = {}
    if not rehash:
        with contextlib.suppress(OSError, ValueError):
            cache = json.load(open(cache_path))
    fresh, entries = {}, []
    for n, rel, real in alist:
        st = os.stat(real)
        key = f"{rel}|{st.st_size}|{st.st_mtime_ns}"
        fresh[key] = cache.get(key) or sha_file(real)
        entries.append({"group": n, "path": rel, "size": st.st_size, "sha256": fresh[key], "mtime": st.st_mtime, "_real": real})
    with tempfile.TemporaryDirectory(prefix="pbsource", dir=scratch) as td:
        if "source" in assets:
            head = git(repo, "rev-parse", "HEAD")
            b = os.path.join(td, "piratebox.bundle")
            key = "bundle|" + head
            known = cache.get(key)
            if known and os.path.exists(os.path.join(dest, "assets", known[0][:2], known[0])):
                fresh[key] = known
                entries.append({"group": "source", "path": "source/piratebox.bundle", "size": known[1], "sha256": known[0], "mtime": 0, "_real": None})
            else:
                subprocess.run(["git", "-c", "safe.directory=" + repo, "-C", repo, "bundle", "create", "-q", b, "HEAD", "--branches", "--tags"], check=True)
                fresh[key] = [sha_file(b), os.path.getsize(b)]
                entries.append({"group": "source", "path": "source/piratebox.bundle", "size": fresh[key][1], "sha256": fresh[key][0], "mtime": 0, "_real": b})
            lfs = os.path.join(repo, ".git/lfs/objects")
            for d, _, fs in os.walk(lfs):
                for f in fs:
                    real = os.path.join(d, f)
                    entries.append({"group": "source", "path": "source/lfs/" + os.path.relpath(real, lfs), "size": os.path.getsize(real),
                                    "sha256": f, "mtime": 0, "_real": real})
        new = {e["sha256"]: e["size"] for e in entries
               if not os.path.lexists(os.path.join(dest, "assets", e["sha256"][:2], e["sha256"]))}
        need = (0 if link_assets else sum(new.values())) + sum(os.path.getsize(r) for g in state + private for _, r in files[g.name]) + MARGIN
        free = shutil.disk_usage(dest).free
        if free < need:
            raise Stop(f"not enough room at {dest}: {need / 1e6:.0f} MB needed, {free / 1e6:.0f} MB free")

        set_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        final = os.path.join(dest, "sets", set_id)
        while os.path.exists(final):
            time.sleep(1)
            set_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            final = os.path.join(dest, "sets", set_id)
        tmp = os.path.join(dest, "sets", ".partial-" + set_id)
        os.mkdir(tmp, 0o700)
        try:
            copied = 0
            for e in entries:
                if e["_real"]:
                    copied += put_asset(dest, e["sha256"], e["_real"], link_assets)
                del e["_real"]
            parts = {}
            if state:
                name = "state.tar.gz" + (".gpg" if crypto else "")
                with (crypto.writer(os.path.join(tmp, name)) if crypto else open(os.path.join(tmp, name), "wb")) as f:
                    write_archive(f, state, files, counts, warnings)
                parts["state"] = name
            if private:
                name = "private.tar.gz.gpg"
                with crypto.writer(os.path.join(tmp, name)) as f:
                    write_archive(f, private, files, counts, warnings)
                parts["private"] = name
            write_json(os.path.join(tmp, "assets.json"), {"format": FORMAT, "files": entries})
            manifest = {
                "format": FORMAT, "id": set_id, "created_unix": int(time.time()), "source": source_info(root, repo),
                "encrypted": bool(crypto), "parts": parts,
                "groups": {g.name: {"kind": g.kind, "files": counts.get(g.name, 0), "what": g.what} for g in state + private},
                "left_out": sorted(g.name for g in GROUPS if g not in state + private),
                "unreadable": problems, "warnings": len(warnings),
                "assets": {n: {"files": sum(e["group"] == n for e in entries), "bytes": sum(e["size"] for e in entries if e["group"] == n)} for n in assets},
                "complete": not problems and len(state) + len(private) == len(GROUPS),
                "needs": {"progression_schema": 1, "php": "8.4"},
            }
            write_json(os.path.join(tmp, "manifest.json"), manifest)
            sums = "".join(f"{sha_file(os.path.join(tmp, n))}  {n}\n" for n in sorted(os.listdir(tmp)))
            with open(os.path.join(tmp, "SHA256SUMS"), "w") as f:
                f.write(sums)
                f.flush()
                os.fsync(f.fileno())
            for n in os.listdir(tmp):
                fd = os.open(os.path.join(tmp, n), os.O_RDONLY)
                os.fsync(fd)
                os.close(fd)
            os.rename(tmp, final)
            fsync_dir(os.path.dirname(final))
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    write_json(cache_path, fresh)
    say(f"Backup {set_id}: {sum(counts.values())} files, {copied / 1e6:.0f} MB of new large files.")
    for g, n in problems.items():
        say(f"  NOT COMPLETE: {n} item(s) of '{g}' could not be read (run with sudo).")
    if not private:
        say("  Keys, passwords and system configuration are NOT in this backup" + ("." if skip_private else " (it is not encrypted)."))
    for rel in uncovered(root, home, repo):
        warnings.append(f"not part of any group, NOT saved: {rel}")
    for w in warnings:
        say("  Note: " + w)
    return set_id, manifest


# --- checking -----------------------------------------------------------------------

def sets(dest):
    need_dest(dest)
    return sorted(n for n in os.listdir(os.path.join(dest, "sets")) if not n.startswith("."))


def set_dir(dest, set_id):
    all_sets = sets(dest)
    if set_id == "latest" and all_sets:
        set_id = all_sets[-1]
    if set_id not in all_sets:
        raise Stop(f"no backup set {set_id} in {dest}")
    d = os.path.join(dest, "sets", set_id)
    if not os.path.isfile(os.path.join(d, "SHA256SUMS")):
        raise Stop(f"{set_id} is incomplete (it was interrupted)")
    return d


def check_outer(d):
    listed = {}
    for line in open(os.path.join(d, "SHA256SUMS")):
        h, _, n = line.rstrip("\n").partition("  ")
        if "/" in n or n.startswith("."):
            raise Stop("unsafe name in SHA256SUMS")
        listed[n] = h
    for n in ("manifest.json", "assets.json"):
        if n not in listed:
            raise Stop(f"{n} is missing from SHA256SUMS")
    for n, h in listed.items():
        if not os.path.isfile(os.path.join(d, n)):
            raise Stop(f"{n} is missing")
        if sha_file(os.path.join(d, n)) != h:
            raise Stop(f"{n} is damaged (checksum differs)")
    m = json.load(open(os.path.join(d, "manifest.json")))
    if m.get("format") != FORMAT:
        raise Stop(f"backup format {m.get('format')}; this program reads format {FORMAT}. Use a newer version of the project.")
    for n in m["parts"].values():
        if n not in listed:
            raise Stop(f"{n} is not covered by SHA256SUMS")
    return m


def members(d, manifest, part, crypto):
    """Yields (index-less name, tar file object) then returns; opened fresh each time."""
    name = manifest["parts"][part]
    path = os.path.join(d, name)
    if name.endswith(".gpg"):
        if not crypto.passphrase and not crypto.gnupg_home:
            raise Stop("this backup is encrypted: give --ask-passphrase, --passphrase-file or --gnupg-home")
        cm = crypto.reader(path)
    else:
        cm = open(path, "rb")
    with cm as f:
        try:
            with gzip.GzipFile(fileobj=f, mode="rb") as gz, tarfile.open(fileobj=gz, mode="r|") as tar:
                for ti in tar:
                    if not ti.isreg():
                        raise Stop(f"unexpected entry in the archive: {ti.name!r}")
                    yield ti, tar.extractfile(ti)
        except (tarfile.TarError, EOFError, gzip.BadGzipFile, OSError) as e:
            if name.endswith(".gpg"):
                return      # gpg's own message follows when the reader closes
            raise Stop(f"{name} is damaged: {e}")


def check_part(d, manifest, part, crypto, keep=()):
    """Full content check. Returns (index entries, {path: bytes} for `keep`)."""
    seen, kept, index = {}, {}, None
    for ti, f in members(d, manifest, part, crypto):
        if ti.name == "index.json":
            index = json.loads(f.read())
            continue
        safe_rel(ti.name)
        h = HashingReader(f)
        data = h.read() if ti.size <= SMALL else None
        while data is None and h.read(1 << 20):
            pass
        if ti.name in seen:
            raise Stop(f"{ti.name} appears twice")
        seen[ti.name] = h.h.hexdigest()
        rel = ti.name.partition("/")[2]
        if rel in keep:
            kept[rel] = data
    if index is None:
        raise Stop(f"the {part} archive has no index; it is cut short or damaged")
    if index.get("format") != FORMAT:
        raise Stop("unknown index format")
    want = {}
    for e in index["files"]:
        safe_rel(e["path"])
        if "/" in e["group"] or e["group"] not in manifest["groups"]:
            raise Stop("unknown group in the index")
        want[e["group"] + "/" + e["path"]] = e["sha256"]
    if want != seen:
        bad = sorted(k for k in set(want) | set(seen) if want.get(k) != seen.get(k))
        raise Stop(f"{len(bad)} file(s) do not match the index, e.g. {bad[0]}")
    return index["files"], kept


def check_assets(dest, d, rehash=True):
    total = 0
    for e in json.load(open(os.path.join(d, "assets.json")))["files"]:
        safe_rel(e["path"])
        if not re.fullmatch(r"[0-9a-f]{64}", e["sha256"]):
            raise Stop("bad checksum in assets.json")
        p = os.path.join(dest, "assets", e["sha256"][:2], e["sha256"])
        if not os.path.isfile(p) or os.path.getsize(p) != e["size"]:
            raise Stop(f"asset missing or cut short: {e['path']}")
        if rehash and sha_file(p) != e["sha256"]:
            raise Stop(f"asset damaged: {e['path']}")
        total += 1
    return total


def verify(dest, set_id, crypto, quick=False):
    d = set_dir(dest, set_id)
    m = check_outer(d)
    n = check_assets(dest, d, not quick)
    say(f"{m['id']}: files undamaged, {n} large files " + ("present." if quick else "undamaged."))
    if not m["encrypted"] or crypto.passphrase or crypto.gnupg_home:
        for part in m["parts"]:
            idx, _ = check_part(d, m, part, crypto)
            say(f"  {part}: {len(idx)} files readable and correct.")
    else:
        say("  Contents not opened (encrypted; give the passphrase to check them too).")
    if not m["complete"]:
        say(f"  This set is NOT complete: left out {', '.join(m['left_out']) or 'nothing'}; unreadable {m['unreadable'] or 'nothing'}.")
    return m


# --- restoring ------------------------------------------------------------------------

def real_target(target, rel):
    """Absolute path below target; refuses to pass through a symlink."""
    p = target
    for part in safe_rel(rel).split("/")[:-1]:
        p = os.path.join(p, part)
        if os.path.islink(p):
            raise Stop(f"{p} is a symbolic link; not writing through it")
    p = os.path.join(target, rel)
    if os.path.islink(p) or (os.path.exists(p) and not os.path.isfile(p)):
        raise Stop(f"{p} is not a plain file; not replacing it")
    return p


def fresh_progression(saved, present):
    """True if `present` is a just-started device that the saved one replaces."""
    try:
        s, t = json.loads(saved), json.loads(present)
        return t["device"].get("born_at", 0) > s["device"].get("born_at", 0) and t["xp"]["total"] < s["xp"]["total"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def newer_progression(saved, present):
    try:
        return json.loads(present)["xp"]["total"] > json.loads(saved)["xp"]["total"]
    except (ValueError, KeyError, TypeError):
        return False


def restore(dest, set_id, target, groups=None, assets=(), crypto=None, apply=False, replace_newer=(), live=False,
            keep_battery_mode=False, running=None):
    """Preview (default) or write. Returns the plan as {path: action}."""
    crypto = Crypto() if crypto is None else crypto
    if not os.path.isdir(target):
        raise Stop(f"{target} does not exist")
    target = os.path.realpath(target)
    is_live = target == "/"
    d = set_dir(dest, set_id)
    m = check_outer(d)
    known = {g.name: g for g in GROUPS}
    default = [g for g in m["groups"] if known.get(g) and known[g].kind != "reference"]
    chosen = list(groups or default)
    for g in chosen:
        if g not in m["groups"]:
            raise Stop(f"this backup has no group '{g}' (it has: {', '.join(m['groups'])})")
        if g not in known:
            raise Stop(f"this program does not know the group '{g}'; use a newer version of the project")
        if known[g].kind == "reference":
            raise Stop(f"'{g}' is kept for reading only; use: backup.py extract")
    for g in replace_newer:
        if g not in chosen and g not in assets:
            raise Stop(f"--replace-newer {g}: not being restored")
    if apply and is_live:
        if not live:
            raise Stop("target / is the running system: add --live as well")
        if os.geteuid() != 0:
            raise Stop("restoring the running system needs sudo")
        need = sorted({s for g in chosen for s in known[g].services})
        check = running or (lambda s: subprocess.run(["systemctl", "is-active", "--quiet", s]).returncode == 0)
        busy = [s for s in need if check(s)]
        if busy:
            raise Stop("these services would overwrite or miss the restored data. Stop them first, and start them afterwards:\n"
                       f"  sudo systemctl stop {' '.join(busy)}\n  sudo systemctl start {' '.join(busy)}")

    # 1. The whole backup is checked before anything is written.
    index, kept = [], {}
    parts = [p for p in m["parts"] if any((known[g].kind == "state") == (p == "state") for g in chosen)]
    for part in parts:
        i, k = check_part(d, m, part, crypto, keep=(PROGRESSION, BATTERY))
        index += [e for e in i if e["group"] in chosen]
        kept.update(k)
    if PROGRESSION in kept and "progression" in chosen:
        try:
            v = json.loads(kept[PROGRESSION]).get("schema_version")
        except ValueError:
            raise Stop("the progression save in this backup is damaged")
        if v != 1:
            raise Stop(f"progression schema {v} is not supported by this version")
    alist = [e for e in json.load(open(os.path.join(d, "assets.json")))["files"] if e["group"] in assets]
    for a in assets:
        if a not in ("maps", "documents"):
            raise Stop(f"assets '{a}' are not installed by restore; use: backup.py extract --assets {a}")
        if not any(e["group"] == a for e in alist):
            raise Stop(f"this backup has no '{a}'")

    # 2. Plan.
    battery = None
    if BATTERY in kept and "hardware-setup" in chosen and not keep_battery_mode:
        battery = re.sub(rb"(?m)^[ \t]*mode[ \t]*=[ \t]*enabled[ \t]*$", b"mode=dry-run", kept[BATTERY])
        if battery == kept[BATTERY]:
            battery = None
    plan, notes, conflicts, accounts = {}, [], [], set()
    fresh = False
    tp = real_target(target, PROGRESSION)
    if PROGRESSION in kept and "progression" in chosen and os.path.exists(tp):
        cur = open(tp, "rb").read()
        fresh = fresh_progression(kept[PROGRESSION], cur)
        if fresh:
            notes.append("The progression there belongs to a new device with less XP; the saved one replaces it.")
        elif newer_progression(kept[PROGRESSION], cur):
            notes.append("The progression there has MORE XP than this backup.")
    for e in index + alist:
        p = real_target(target, e["path"])
        want = hashlib.sha256(battery).hexdigest() if battery is not None and e["path"] == BATTERY else e["sha256"]
        if not os.path.exists(p):
            act = "new"
        elif sha_file(p) == want:
            act = "same"
        elif e["path"] == HARDWARE:
            act = "kept"
            notes.append("hardware.conf there names that computer's own board and is kept.")
        elif os.stat(p).st_mtime > e["mtime"] + 2 and e["group"] not in replace_newer and not (fresh and e["group"] == "progression"):
            act = "NEWER THERE"
            conflicts.append(e)
        else:
            act = "replace"
        plan[e["path"]] = act
        if "user" in e and act in ("new", "replace"):
            accounts |= {("user", e["user"], e["group"]), ("group", e["owner_group"], e["group"])}
    src = m["source"]
    say(f"Backup {m['id']} from {src.get('os') or 'unknown system'}, project {src.get('commit', '')[:10] or 'unknown'}.")
    here = source_info(target, "/nonexistent")["os"]
    if here and src.get("os") and here != src["os"]:
        say(f"  Note: the target runs {here}.")
    for g in chosen + list(assets):
        acts = collections.Counter(plan[e["path"]] for e in index + alist if e["group"] == g)
        say(f"  {g}: " + (", ".join(f"{n} {a}" for a, n in sorted(acts.items())) or "nothing saved"))
    for n in notes:
        say("  Note: " + n)
    if battery is not None:
        say("  BATTERY PROTECTION: it was enabled, and is restored as 'dry-run' (watches and logs, never powers off).\n"
            "    Check the battery readings, then: sudo set_piratebox_ups_autoshutdown.sh enabled")
    if is_live:
        missing, without = [], set()
        for kind, name, g in sorted(accounts):
            try:
                (pwd.getpwnam if kind == "user" else grp.getgrnam)(name)
            except KeyError:
                missing.append(f"{kind} {name}")
                without.add(g)
        if missing:
            raise Stop(f"accounts missing here: {', '.join(sorted(set(missing)))}. Install what belongs to them first, or leave that part out:\n"
                       f"  --groups {','.join(g for g in chosen if g not in without)}")
    if conflicts:
        gs = sorted({e["group"] for e in conflicts})
        text = (f"{len(conflicts)} file(s) there are newer than the backup (groups: {', '.join(gs)}). "
                f"To replace them anyway (a copy is kept): --replace-newer {','.join(gs)}")
        if apply:
            raise Stop(text + "\nNothing was changed.")
        say("  " + text)
    if not apply:
        say("PREVIEW only; nothing was changed. Add --apply to write.")
        return plan
    todo = {e["path"]: e for e in index + alist if plan[e["path"]] in ("new", "replace")}
    need = sum(e["size"] for e in todo.values()) + MARGIN
    if shutil.disk_usage(target).free < need:
        raise Stop(f"not enough room at {target}: {need / 1e6:.0f} MB needed. Nothing was changed.")

    # 3. Write: every replaced file is kept first; the journal exists before the first write.
    stamp = time.strftime("%Y%m%d-%H%M%S")
    jdir = os.path.join(target, JOURNALS, stamp)
    os.makedirs(jdir, mode=0o700)
    os.chmod(os.path.join(target, JOURNALS), 0o700)
    journal = {"set": m["id"], "files": []}
    for rel, e in todo.items():
        rec = {"path": rel, "action": plan[rel], "restored_sha256": e["sha256"]}
        if battery is not None and rel == BATTERY:
            rec["restored_sha256"] = hashlib.sha256(battery).hexdigest()
        if plan[rel] == "replace":
            k = os.path.join(jdir, "replaced", rel)
            os.makedirs(os.path.dirname(k), exist_ok=True)
            shutil.copy2(os.path.join(target, rel), k)
            st = os.stat(os.path.join(target, rel))
            if os.geteuid() == 0:
                os.chown(k, st.st_uid, st.st_gid)
        journal["files"].append(rec)
    write_json(os.path.join(jdir, "journal.json"), journal)
    unowned = []

    def put(e, stream):
        p = real_target(target, e["path"])
        made = []
        parent = os.path.dirname(p)
        while not os.path.isdir(parent):
            made.append(parent)
            parent = os.path.dirname(parent)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.geteuid() == 0:
            uid = gid = None
            if "user" in e:
                with contextlib.suppress(KeyError):
                    uid, gid = pwd.getpwnam(e["user"]).pw_uid, grp.getgrnam(e["owner_group"]).gr_gid
            else:
                with contextlib.suppress(KeyError):
                    uid, gid = pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid
            for x in made:
                if uid is not None:
                    os.chown(x, uid, gid)
                if e["group"] == "admin-tls" and "public" not in x:
                    os.chmod(x, 0o700)
        else:
            uid = gid = None
        tmp = p + ".restoring"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "wb") as out:
            shutil.copyfileobj(stream, out, 1 << 20)
            out.flush()
            os.fsync(out.fileno())
        if uid is not None:
            os.chown(tmp, uid, gid)
        elif "user" in e:
            unowned.append(f"{e['user']}:{e['owner_group']} {e['mode']:04o} {e['path']}")
        os.chmod(tmp, e.get("mode", 0o644) & 0o777)
        os.utime(tmp, (e["mtime"], e["mtime"]))
        os.replace(tmp, p)

    try:
        for part in parts:
            for ti, f in members(d, m, part, crypto):
                g, _, rel = ti.name.partition("/")
                e = todo.get(rel)
                if ti.name != "index.json" and e and e["group"] == g:
                    put(e, io.BytesIO(battery) if battery is not None and rel == BATTERY else f)
        for e in alist:
            if e["path"] in todo:
                with open(os.path.join(dest, "assets", e["sha256"][:2], e["sha256"]), "rb") as f:
                    put(e, f)
        for rec in journal["files"]:
            if sha_file(os.path.join(target, rec["path"])) != rec["restored_sha256"]:
                raise Stop(f"{rec['path']} is not what was written")
    except BaseException:
        say("RESTORE FAILED - taking it back.")
        undo(target, stamp, force=True)
        raise
    if unowned:
        with open(os.path.join(jdir, "ownership-not-applied.txt"), "w") as f:
            f.write("\n".join(unowned) + "\n")
    say(f"Restored {len(todo)} files and checked them. Take back with: backup.py undo --target {target} --journal {stamp}")
    return plan


def undo(target, stamp, force=False):
    target = os.path.realpath(target)
    if not re.fullmatch(r"\d{8}-\d{6}", stamp):
        raise Stop("a journal name looks like 20261218-120000")
    jdir = os.path.join(target, JOURNALS, stamp)
    j = json.load(open(os.path.join(jdir, "journal.json")))
    left = 0
    for rec in j["files"]:
        p = real_target(target, rec["path"])
        kept = os.path.join(jdir, "replaced", rec["path"])
        now = sha_file(p) if os.path.exists(p) else None
        if now is not None and now != rec["restored_sha256"] and not force:
            say(f"  left alone, changed since the restore: {rec['path']}")
            left += 1
        elif rec["action"] == "replace":
            st = os.stat(kept)
            shutil.copy2(kept, p + ".restoring")
            if os.geteuid() == 0:
                os.chown(p + ".restoring", st.st_uid, st.st_gid)
            os.replace(p + ".restoring", p)
        elif now is not None and now == rec["restored_sha256"]:
            os.unlink(p)
        with contextlib.suppress(OSError):
            os.unlink(p + ".restoring")
    say(f"Taken back, {left} file(s) left alone. The kept copies stay in {jdir}.")
    return left


def extract(dest, set_id, to, crypto, assets=()):
    os.makedirs(to, mode=0o700, exist_ok=True)
    if os.listdir(to):
        raise Stop(f"{to} is not empty")
    d = set_dir(dest, set_id)
    m = check_outer(d)
    for part in m["parts"]:
        check_part(d, m, part, crypto)
        for ti, f in members(d, m, part, crypto):
            p = os.path.join(to, safe_rel(ti.name) if ti.name != "index.json" else f"{part}-index.json")
            os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
            with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                shutil.copyfileobj(f, out)
    for e in json.load(open(os.path.join(d, "assets.json")))["files"]:
        if e["group"] in assets:
            p = os.path.join(to, "assets", safe_rel(e["path"]))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            src = os.path.join(dest, "assets", e["sha256"][:2], e["sha256"])
            if sha_file(src) != e["sha256"]:
                raise Stop(f"asset damaged: {e['path']}")
            shutil.copyfile(src, p)
    say(f"Extracted to {to}. It holds private data: delete it when done.")


# --- upkeep and destinations --------------------------------------------------------------

def prune(dest, keep, apply=False):
    if keep < 1:
        raise Stop("--keep must be at least 1")
    complete = [s for s in sets(dest) if os.path.isfile(os.path.join(dest, "sets", s, "SHA256SUMS"))]
    stay, go = complete[-keep:], complete[:-keep]
    if not stay:
        raise Stop("no complete set here; nothing removed")
    for s in stay[-1:]:
        check_outer(os.path.join(dest, "sets", s))
        check_assets(dest, os.path.join(dest, "sets", s), rehash=False)
    used = set()
    for s in sets(dest):
        if s not in go:
            used |= {e["sha256"] for e in json.load(open(os.path.join(dest, "sets", s, "assets.json")))["files"]}
    orphans = [os.path.join(b, f) for b, _, fs in os.walk(os.path.join(dest, "assets")) for f in fs if f not in used]
    say(f"{len(go)} old set(s) and {len(orphans)} unused large file(s) " + ("removed." if apply else "would be removed. Add --apply."))
    for s in go:
        say("  " + s)
    if apply:
        for s in go:
            shutil.rmtree(os.path.join(dest, "sets", s))
        for p in orphans:
            os.unlink(p)
    return go, orphans


def load_destination(path, name):
    c = configparser.ConfigParser(interpolation=None)
    if not c.read(path):
        raise Stop(f"cannot read {path}")
    if name not in c:
        raise Stop(f"no destination [{name}] in {path}")
    s = c[name]
    for k in s:
        if k not in ("type", "path", "host", "port", "assets", "passphrase_file", "recipient_file", "identity_file"):
            raise Stop(f"[{name}] unknown setting '{k}' (passwords never belong in this file)")
    if s.get("type") not in ("folder", "ssh") or not s.get("path", "").startswith("/"):
        raise Stop(f"[{name}] needs type = folder or ssh, and an absolute path")
    if s["type"] == "ssh" and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._@:-]*", s.get("host", "")):
        raise Stop(f"[{name}] needs host = user@computer")
    if not re.fullmatch(r"/[A-Za-z0-9._/ -]+", s["path"]):
        raise Stop(f"[{name}] unsupported characters in path")
    return s


def export(name, config, opts, rsh=None):
    s = load_destination(config, name)
    assets = [a for a in s.get("assets", "maps,documents").replace(" ", "").split(",") if a and a != "none"]
    crypto = Crypto(read_secret(s["passphrase_file"]) if s.get("passphrase_file") else opts.pop("passphrase", None), s.get("recipient_file"))
    if s["type"] == "folder":
        return create(s["path"], crypto=crypto, assets=assets, **opts)
    # SSH: built in a temporary folder where large files are only links, then copied.
    rsh = rsh or " ".join(["ssh", "-p", str(int(s.get("port", "22"))), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes"]
                          + (["-i", s["identity_file"]] if s.get("identity_file") else []))
    remote = f"{s['host']}:{s['path']}/"
    with tempfile.TemporaryDirectory(prefix="pbexport", dir="/var/tmp") as td:
        d = os.path.join(td, "b")
        r = subprocess.run(["rsync", "-e", rsh, remote + MARKER, td + "/marker"], capture_output=True, text=True)
        if r.returncode:
            raise Stop(f"{name}: no prepared backup folder at the other end (or no connection): {r.stderr.strip()[-200:]}")
        init(d)
        set_id, m = create(d, crypto=crypto, assets=assets, link_assets=True, scratch=td, **opts)

        def copy(*args):
            subprocess.run(["rsync", "-rtL", "-e", rsh, *args], check=True)
        copy("--ignore-existing", d + "/assets/", remote + "assets/")
        copy("--exclude=SHA256SUMS", f"{d}/sets/{set_id}", remote + "sets/")
        copy(f"{d}/sets/{set_id}/SHA256SUMS", remote + f"sets/{set_id}/")
        diff = subprocess.run(["rsync", "-rLcn", "--out-format=%n", "-e", rsh, f"{d}/sets/{set_id}", remote + "sets/"],
                              check=True, capture_output=True, text=True).stdout
        if any(not x.endswith("/") for x in diff.split("\n") if x):
            raise Stop("the copy at the other end differs: " + diff.strip()[:200])
        say(f"Copied to {name} and compared.")
        return set_id, m


def read_secret(path):
    st = os.stat(path)
    if st.st_mode & 0o077:
        raise Stop(f"{path} can be read by others: chmod 600 {path}")
    v = open(path).read().rstrip("\n")
    if len(v) < 12:
        raise Stop("the passphrase needs at least 12 characters")
    return v


def ask(confirm):
    v = getpass.getpass("Backup passphrase: ")
    if confirm:
        if len(v) < 12:
            raise Stop("use at least 12 characters (for example five random words)")
        if getpass.getpass("Again: ") != v:
            raise Stop("the two did not match")
    return v


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    csv = lambda v: [x for x in v.replace(" ", "").split(",") if x and x != "none"]

    def secret(p, reading):
        p.add_argument("--ask-passphrase", action="store_true")
        p.add_argument("--passphrase-file")
        if reading:
            p.add_argument("--gnupg-home", help="GnuPG folder with the private key")
        else:
            p.add_argument("--recipient-file", help="public key: the box itself then cannot open its backups")

    def making(p):
        p.add_argument("--groups", type=csv)
        p.add_argument("--operator-home", help="home folder for 'firmware' and 'ssh-identity' (needed with sudo)")
        p.add_argument("--project", help="the project folder, when this program was copied elsewhere")
        p.add_argument("--without-private", action="store_true", help="leave out keys, passwords and system configuration")
        p.add_argument("--unencrypted", action="store_true")
        p.add_argument("--rehash", action="store_true", help="read every large file again")
    sub.add_parser("groups")
    for n in ("init", "list"):
        sub.add_parser(n).add_argument("dest")
    p = sub.add_parser("create"); p.add_argument("dest"); secret(p, False); making(p)
    p.add_argument("--assets", type=csv, default=["maps", "documents"], help="maps,documents,firmware,source or none")
    p = sub.add_parser("export"); p.add_argument("name"); p.add_argument("--config", required=True); making(p)
    p.add_argument("--ask-passphrase", action="store_true")
    p = sub.add_parser("verify"); p.add_argument("dest"); p.add_argument("set", nargs="?", default="latest"); secret(p, True)
    p.add_argument("--quick", action="store_true", help="large files: size only")
    p = sub.add_parser("restore"); p.add_argument("dest"); p.add_argument("set"); secret(p, True)
    p.add_argument("--target", required=True, help="/ for the running system, or a folder")
    p.add_argument("--groups", type=csv); p.add_argument("--assets", type=csv, default=[])
    p.add_argument("--replace-newer", type=csv, default=[]); p.add_argument("--apply", action="store_true")
    p.add_argument("--live", action="store_true"); p.add_argument("--keep-battery-mode", action="store_true")
    p = sub.add_parser("extract"); p.add_argument("dest"); p.add_argument("set"); p.add_argument("--to", required=True)
    p.add_argument("--assets", type=csv, default=[]); secret(p, True)
    p = sub.add_parser("undo"); p.add_argument("--target", required=True); p.add_argument("--journal", required=True)
    p = sub.add_parser("prune"); p.add_argument("dest"); p.add_argument("--keep", type=int, required=True); p.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    os.umask(0o077)
    try:
        def crypto(confirm=False):
            pw = ask(confirm) if a.ask_passphrase else read_secret(a.passphrase_file) if getattr(a, "passphrase_file", None) else None
            return Crypto(pw, getattr(a, "recipient_file", None), getattr(a, "gnupg_home", None))
        if a.cmd in ("create", "export"):
            if os.geteuid() == 0 and not a.operator_home:
                raise Stop("with sudo, also give --operator-home /home/YOURNAME")
            opts = {"groups": a.groups, "home": a.operator_home, "repo": a.project, "allow_unencrypted": a.unencrypted,
                    "skip_private": a.without_private, "rehash": a.rehash}
            if a.cmd == "create":
                if os.path.isdir(a.dest) and os.stat(a.dest).st_dev == os.stat("/").st_dev:
                    say("WARNING: this folder is on PirateBox's own card. It does not protect against losing the card.")
                _, m = create(a.dest, crypto=crypto(True), assets=a.assets, **opts)
            else:
                if a.ask_passphrase:
                    opts["passphrase"] = ask(True)
                _, m = export(a.name, a.config, opts)
            return 3 if m["unreadable"] else 0
        if a.cmd == "groups":
            for g in GROUPS:
                say(f"{g.name:17} {g.kind:10} {g.what}")
            for n, (what, _) in ASSETS.items():
                say(f"{n:17} {'asset':10} {what}")
        elif a.cmd == "init":
            init(a.dest); say(f"{a.dest} is ready.")
        elif a.cmd == "list":
            for s in sets(a.dest):
                try:
                    m = check_outer(set_dir(a.dest, s))
                    say(f"{s}  {'complete' if m['complete'] else 'PARTIAL '}  {'encrypted' if m['encrypted'] else 'readable '}  "
                        f"{sum(g['files'] for g in m['groups'].values())} files, project {m['source'].get('commit', '')[:10]}")
                except Stop as e:
                    say(f"{s}  UNUSABLE: {e}")
        elif a.cmd == "verify":
            verify(a.dest, a.set, crypto(), a.quick)
        elif a.cmd == "restore":
            restore(a.dest, a.set, a.target, a.groups, a.assets, crypto(), a.apply, a.replace_newer, a.live, a.keep_battery_mode)
        elif a.cmd == "extract":
            extract(a.dest, a.set, a.to, crypto(), a.assets)
        elif a.cmd == "undo":
            return 1 if undo(a.target, a.journal) else 0
        elif a.cmd == "prune":
            prune(a.dest, a.keep, a.apply)
    except (Stop, subprocess.CalledProcessError, OSError) as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
