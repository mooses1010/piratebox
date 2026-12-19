# Disaster recovery

How to get a working PirateBox back after losing the SD card or the whole
Raspberry Pi, and how to make the backups that this needs.

**Status (2026-12-18):** tools and guide are in the project; nothing of it is
active on the running PirateBox. A complete installation on a separate
Raspberry Pi and card has **not** been done yet. Part 9 says exactly what was
tested and how. Treat everything marked *untested* as a careful plan, not a promise.

## 1. What comes from where

| Needed | Source | Internet? |
|---|---|---|
| Programs, website, firmware source, configuration, catalogs | GitHub, or the backup part `source` | yes / no |
| American Practical Navigator (134 MB) | Git LFS, or the backup part `documents` | yes / no |
| Map images (1,454 files, 910 MB) | backup part `maps` (exact), or the publishers with `recovery/maps.py fetch` | no / yes |
| Chat, uploads, progression, trips, histories, settings, probe names, mesh history | **portable backup only** | no |
| Admin certificate authority and password, saved networks, SSH keys | **portable backup only, encrypted** | no |
| Operating system packages | Raspberry Pi OS and Debian servers | **yes** |
| ESP32 build tools (about 2 GB) | PlatformIO servers, pinned versions | **yes** |
| ESP32 program as a ready image | backup part `firmware`, if images were kept | no |
| Radio (OpenWebRX) | GitHub, pinned commits | **yes** |
| Settings inside a mesh radio (name, channels, keys) | the Meshtastic or MeshCore app's own export | no |

Only a **full card image** (part 7) brings everything back without the Internet.

Pinned versions: PlatformIO 6.2.0; espressif32 6.9.0, ArduinoJson 7.2.0,
OneWire 2.3.8, DallasTemperature 3.11.0 (`esp32-firmware/platformio.ini`); the
four OpenWebRX repositories by commit (`tools/install_openwebrx.sh`). Debian
packages are not pinned: the installer needs Debian 13 and PHP 8.4, and takes
the current security updates. If a publisher disappears, the ESP32 image and the
card image are the way out; keep both.

Licences: every catalogued map is recorded as public domain, with its source
and credit line in `var/www/html/data/utility/maps/library.json`. The images are
still not committed, because of their size.

## 2. Make a backup

`recovery/backup.py` needs only Python, GnuPG, and rsync for SSH. It reads
PirateBox and writes to the folder you give; it stops and changes nothing on the
box. The older 6-hourly backup (`tools/backup_piratebox_data.sh`) continues
unchanged; it stays on the same card and covers less.

    cd ~/piratebox
    sudo python3 recovery/backup.py init /mnt/usb/piratebox       # once per drive
    sudo python3 recovery/backup.py create /mnt/usb/piratebox --operator-home ~ --ask-passphrase
    sudo python3 recovery/backup.py verify /mnt/usb/piratebox --ask-passphrase

`sudo` is needed because keys, mesh data and some settings are readable by
nobody else. Without it the backup says `NOT COMPLETE` and names the groups.

- `python3 recovery/backup.py groups` lists everything that is saved.
- Add `--assets maps,documents,firmware,source` to include the project and
  firmware images; then the drive alone is enough, apart from system packages.
- Large files are stored once. Later backups only add what changed.
- Backups are encrypted (AES-256, GnuPG). **Keep the passphrase somewhere other
  than PirateBox. Without it nobody can open the backup.**
- `--unencrypted` is possible for ordinary data. Keys, passwords and system
  configuration are then left out; they are never written in the clear.
- A backup may be made while PirateBox runs. Each file is consistent in itself;
  files may be seconds apart.
- `backup.py prune DEST --keep 8` shows what would be removed; `--apply` does it.
- "NOT saved: …" in the output means a new kind of data that no group covers yet:
  add it to `GROUPS` in `recovery/backup.py`.

Keep at least one copy in another place than PirateBox. Uploads and chat are
other people's data: treat the drive accordingly.

**By hand, without this program:** `README.txt` in the backup folder gives the
commands (`gpg --decrypt … | tar -xz`).

## 3. Install on a new card

You need: 64-bit Raspberry Pi (developed on a 3B+), card of 32 GB or more,
**Ethernet cable with Internet**, the backup, its passphrase.

1. Raspberry Pi Imager: **Raspberry Pi OS Lite (64-bit)**, the version based on
   Debian 13 "trixie". In its settings: your account (the original is `moose`),
   host name `piratebox`, time zone, SSH on, **no Wi-Fi**.
2. Start it with Ethernet connected and log in by SSH.
3. Get the project (LFS first, or the large document is only a pointer):

       sudo apt update && sudo apt install -y git git-lfs tmux
       git lfs install
       git clone https://github.com/mooses1010/piratebox.git ~/piratebox
       cd ~/piratebox && tmux

   Without GitHub: `backup.py extract … --assets source` on another computer,
   then, in its folder `assets/source`, `git clone piratebox.bundle ~/piratebox`;
   copy the folder `lfs` to `~/piratebox/.git/lfs/objects` and run `git lfs checkout` there.
4. `python3 recovery/check.py hardware` lists what is plugged in.
5. `cp recovery/install.conf.example recovery/install.conf` and answer it. The
   battery question has no default on purpose.
6. `python3 recovery/install.py` shows the plan; then
   `sudo python3 recovery/install.py install`.

The installer refuses a computer where PirateBox already exists, a different
system, a missing Ethernet cable, and missing LFS content, all before the first
change. It replaces files in one step, keeps the distribution's version in
`/var/lib/piratebox-install/before/`, checks the nginx, PHP, firewall, DNS, clock
and sudo files with their own programs, and only then switches services on for
the next start. After an interruption, run it again.

**7. Restore your data now (part 5), before the restart.** Nothing runs yet, so
nothing can conflict. Then `sudo reboot`.

**After the restart SSH works only through Ethernet.** The Wi-Fi is the visitor network.

8. `sudo python3 recovery/check.py` compares the result with the project.
9. `sudo ./setup_piratebox_admin_tls.sh install` starts HTTPS for the admin
   pages with the restored certificates; new ones are only made if there are none.
   Afterwards `… enforce`, as described in that script.
10. Optional: `sudo bash tools/install_openwebrx.sh` (radio; long build), then
    restore the group `radio-settings`.

Another account or folder: set `user`, and put the project directly in that
home. Scripts in the project then need `PIRATEBOX_USER=name` in front. Some
older update scripts copy project files unchanged, so after any of them run the
installer again. Using `moose` and `~/piratebox` avoids all of this.

The old `installer_pi_zero_trixie.sh` is kept for reference. It is incomplete
for the current PirateBox.

## 4. Hardware

Put back what exists, then replace what is missing. Nothing here is needed for
the website itself.

- **Visitor Wi-Fi:** an adapter with the MT7612U chip is named `pb-ap` by rule
  and needs nothing. Any other adapter: choose `wifi_adapter = builtin`.
- **Original ESP32:** carries its program in its own memory. Plug in the COM connector.
- **New ESP32-S3 (N16R8):** its serial number differs. Put `esp32_serial` from
  `check.py hardware` in `install.conf` before installing, or later
  `esp32_bridge_serial=NUMBER` in `/etc/piratebox/hardware.conf` and restart the
  supervisor. Only that board is ever opened. Then
  `python3 recovery/install.py firmware-tools` and, with the supervisor stopped,
  `bash tools/flash_esp32_supervisor.sh`. Boards with another USB chip than WCH are not recognised.
- **Temperature probes:** the group `sensor-setup` brings the names back for the
  same probes. A new probe has a new number:
  `python3 tools/ds18b20_commission.py watch`, warm it with your fingers, then `name`.
- **Wiring:** `docs/HARDWARE-INTEGRATION-DESIGN.md` §2; GNSS supply and pins: `docs/GNSS-DESIGN.md`.
- **Mesh radio:** choose it on `/admin/mesh.php`. Another radio has another
  identity and must be approved again. Its own name, channels and keys are
  restored with the manufacturer's app.
- **Hardware clock:** set it once with network time: `sudo hwclock -w`.

### Battery protection

**It is off after every new installation**, and a restored "enabled" comes back
as `dry-run`: a wrong reading on new hardware must not be able to switch
PirateBox off, and silence must not look like protection. `check.py` reports a
problem until it is on. Until then, do not leave PirateBox alone on battery.

1. `sudo set_piratebox_ups_autoshutdown.sh status`: the voltage must match a
   meter to within 0.05 V, and charging/discharging must be right when you pull the plug.
2. New battery board or pack: new calibration, `docs/POWER-UPS-DESIGN.md`.
3. `… dry-run`, then run on battery until the log shows the trigger.
4. `… enabled`.

## 5. Restore data

    sudo python3 recovery/backup.py restore /mnt/usb/piratebox latest --target / --ask-passphrase

This is a **preview**. It checks the whole backup first: checksums, format,
progression version, accounts, room. Then the same line with
`--assets maps,documents --apply --live`.

- `--groups a,b` takes only a part. Account missing (for example radio)? The
  message gives the line without it.
- Files there that are **newer** than the backup stop the restore, and so does a
  progression with more XP. `--replace-newer GROUP` overrides this for one group.
- On a box that already runs, it names the services to stop first, and stops nothing itself.
- Each replaced file is kept. `sudo python3 recovery/backup.py undo --target / --journal NAME`
  takes a restore back; files changed since then are left alone.
- `network-profiles`, `ssh-identity` and `system-config` are never put in place.
  `sudo python3 recovery/backup.py extract DEST SET --to /root/old --ask-passphrase`
  lays them out for comparison. Copy single files by hand; delete the folder afterwards.

**Certificates and password:** the groups `admin-tls` and `admin-password` are
restored with the rest. The admin certificate authority stays the same, so
devices that trust it keep working. If the old card was **stolen**, do not
restore them: make new ones, change the password, and remove the old authority
from your devices.

**Maps without a backup:** `python3 recovery/maps.py fetch ~/maps` (Internet,
hours; can be repeated), then copy the three folders to
`/var/www/html/public/utility/maps/library/` and
`sudo chown -R www-data:www-data` them. A changed source is refused. Check with
`python3 recovery/maps.py verify`.

## 6. When only a part is lost

| What happened | What to do |
|---|---|
| A service does not start | `systemctl --failed`, `journalctl -u NAME -b`, `sudo python3 recovery/check.py` |
| One kind of data lost | stop what the message names, `restore … --groups NAME`, start it again |
| Progression lost | `docs/PROGRESSION-RELIABILITY.md` first: it recovers by itself from its own copies |
| Wrong restore | `backup.py undo` |
| Installer stopped half-way | read the message, fix it, run it again |
| No visitor Wi-Fi | Ethernet still works; `systemctl status hostapd`, `iw dev`, adapter plugged in? |
| SSH refused | it is only open on Ethernet; otherwise screen and keyboard |
| Does not boot after a settings change | put the card in another computer; the originals of `config.txt` and `cmdline.txt` are in `/var/lib/piratebox-install/before/boot/firmware/` |
| Card shows read errors | stop using it; make an image at once (part 7), then a new card |
| Backup says `interrupted` or damaged | use an older set; `backup.py list` shows them |
| Pi broken, card fine | put the card in a Pi of the same kind; battery check as in part 4 |

## 7. Full card image

The quickest and only offline way back. It contains **everything, unencrypted,
including all keys**: store it like a key, or on an encrypted drive.

1. Shut PirateBox down and take the card out. Never image a running system.
2. On another Linux computer, find the card with `lsblk`, and read it:

       sudo dd if=/dev/sdX of=piratebox.img bs=4M status=progress conv=fsync
       sha256sum piratebox.img > piratebox.img.sha256
       xz -T0 -k piratebox.img

   Windows: Win32 Disk Imager, "Read". **The wrong device name destroys a disk when writing.**
3. Back: Raspberry Pi Imager, "Use custom", the image, a card **at least as
   large**; no settings changes.
4. First start with the old card removed. Set the battery check (part 4) if the board is another one.

The image is as large as the whole card; compressed, roughly what is used on it.
Make a new one after large updates; the portable backup covers the days between.

## 8. Switch on regular backups (later, by hand)

Nothing of this is active. Choose the place first: a drive in another place than
PirateBox is best; a permanently plugged-in drive does not help against theft,
fire or a power surge.

1. Update the project folder on PirateBox (`git pull --ff-only` in
   `~/piratebox`). This changes no service and no web page, but the existing
   6-hourly backup runs from this folder: check with `git status` first.
2. Make one backup by hand (part 2), verify it, and **restore it into an empty
   folder**: `… restore DEST latest --target /some/empty/folder --apply`.
3. A passphrase file, or better a public key made on another computer:

       sudo install -d -m 0755 /etc/piratebox
       sudo install -m 0600 /dev/null /etc/piratebox/backup-passphrase
       sudoedit /etc/piratebox/backup-passphrase

   A passphrase on the box protects the drive, not the box. Keep a second copy elsewhere.
4. Place and programs (root's own copy, so the project folder cannot change what root runs):

       sudo install -m 0600 recovery/activate/export.conf.example /etc/piratebox/export.conf
       sudoedit /etc/piratebox/export.conf
       sudo install -m 0755 recovery/backup.py /usr/local/sbin/piratebox-backup
       sudo install -m 0644 recovery/activate/piratebox-export.{service,timer} /etc/systemd/system/
       sudoedit /etc/systemd/system/piratebox-export.service      # destination and folders
       sudo systemctl daemon-reload

5. Once by hand, at a quiet time: `sudo systemctl start piratebox-export.service`,
   then `journalctl -u piratebox-export.service` and `verify`.
6. `sudo systemctl enable --now piratebox-export.timer` (Sundays 04:30).
7. Once a month: is there a new set, and does `verify` with the passphrase
   succeed? Nothing reports a failed export yet except `systemctl --failed`.

To switch it off: `sudo systemctl disable --now piratebox-export.timer`. The old
backup is independent. Keep it until a real restore has succeeded.

The changed service files in this version (a replacement ESP32's serial number)
need no update: without `/etc/piratebox/hardware.conf` they behave as before.

## 9. What was tested

| | How |
|---|---|
| Backup, verify, preview, restore, undo, prune | automatic, invented data, temporary folders |
| Damaged, interrupted, newer-format and wrongly keyed backups; newer data; more XP; full disk; failed write; hostile paths | same |
| Public-key encryption; opening a backup with only `gpg` and `tar` | same |
| SSH destination | same, with a stand-in for `ssh` on one computer. **No real NAS or second computer** |
| Installer: files, order, refusals, repeat, failure | written to a temporary folder; system commands were **recorded, not run** |
| Its nginx, PHP, DNS, clock, firewall, sudo and unit files | accepted by the real programs in a private namespace |
| Package list | dependency resolution simulated on an empty Debian 13 arm64 |
| The installer's tables are complete | compared read-only with the running PirateBox: no difference. Two sudo files were unreadable without root |
| Map list | checksums of the live files; download logic with an invented picture |
| ESP32 program builds from a fresh clone | built (earlier audit); **not** flashed |

**Never done yet:** a real installation from an empty card; package installation
and service start in this order; restoring real data; a first start; a
replacement ESP32, radio, probe, adapter or battery board; the built-in Wi-Fi
choice; another account name; writing a card image back; a real `sudo` export;
a full map download.

## 10. Acceptance test on a separate Raspberry Pi and card

Write down date, commit, Pi model, duration and every deviation from this guide.
Keep the original PirateBox switched off or away: both use the same network name
and, after a restore, the same identity.

- [ ] Parts 3 and 5 followed as written, without any other step
- [ ] `sudo python3 recovery/check.py`: only the battery line is left
- [ ] Two restarts in a row: no failed services
- [ ] **Website:** home, chat, upload and download a file, library, large PDF, maps
- [ ] **Captive portal:** iPhone and Android open it by themselves; `http://piratebox/` works
- [ ] **Wi-Fi:** name, two devices at once, after unplugging the adapter
- [ ] **Ethernet:** SSH works there and is refused from the visitor Wi-Fi; the Pi itself can reach the Internet
- [ ] **Admin:** old password, HTTPS without a new certificate on a known device
- [ ] **Sensors:** every probe with its right name, BME280, light; histories continue
- [ ] **OLED:** all pages, button (short, double, hold = shutdown)
- [ ] **20x4 LCD** (if there is one): `lcd = yes` installs software and preview only; switch it on with `docs/LCD-20X4.md`, section 8
- [ ] **Touch panel** (if there is one): `touch = yes` installs software only; switch it on with `docs/TOUCH-PANEL.md`, section 4
- [ ] **ESP32:** connected, unplug and plug; on a spare board: flash from empty
- [ ] **UPS:** voltage against a meter, charging and discharging
- [ ] **Battery protection:** off after installing; `dry-run` trigger on battery; then enabled; real shutdown once, watched
- [ ] **RTC:** start without network, the time is right
- [ ] **GNSS:** fix outdoors; position not on public pages
- [ ] **Chrony:** `chronyc sources`; takes satellites when the network is unplugged
- [ ] **Mesh:** radio found and approved, receiving, history there; transmit switch as before
- [ ] **FieldSync:** a sync over Ethernet
- [ ] **Progression:** name, level, XP, achievements and orders as before
- [ ] **Voyages and trips:** totals and records as before; a new trip counts
- [ ] **Restore twice:** the second preview says "same" for everything untouched
- [ ] **Undo** one restore
- [ ] Radio (if used): installs, settings restored
- [ ] A new backup from the new box verifies
- [ ] Card image written to a third card starts

Afterwards correct this guide and move the proven lines in part 9.
