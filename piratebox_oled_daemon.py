#!/usr/bin/env python3
#
# PirateBox OLED status display daemon - Stage 29 (Physical Control UX)
# / Stage 11 (Hardware Integration) implementation.
#
# Drives a 0.96" SSD1306 128x64 I2C OLED (bus 1, address 0x3C - GPIO2/
# SDA and GPIO3/SCL, physical pins 3/5) with a rotating glanceable-status
# display, following docs/PHYSICAL-CONTROL-UX-DESIGN.md's four-page
# design (Status -> Time -> Network -> Health) and docs/HARDWARE-
# INTEGRATION-DESIGN.md §5/§7's "never required for operation" contract.
#
# WHAT THIS DOES:
#   Reads only data that already exists and is already world-readable -
#   nothing here computes new PirateBox state or duplicates a privileged
#   read:
#     - /tmp/piratebox/mode           (same file every mode-aware page
#                                       reads; missing/invalid -> Normal,
#                                       identical fallback to
#                                       includes/mode.php's own logic)
#     - /run/piratebox/status.json    (written every 30s by the existing
#                                       root-run piratebox_status_helper.sh
#                                       - wifi_clients, per-service health,
#                                       power/undervoltage, time-source)
#     - /var/www/html/data/mode-transitions.log
#                                     (cumulative Emergency Mode runtime -
#                                       same append-only log
#                                       includes/metrics.php's
#                                       piratebox_get_emergency_runtime_
#                                       seconds() reads; the arithmetic
#                                       below is a direct port of that
#                                       function so both readers agree)
#     - /etc/hostapd/hostapd.conf    (SSID - parsed once per redraw,
#                                       cheap, avoids hardcoding a value
#                                       that could drift from real config)
#     - /proc/uptime, os.statvfs("/") (uptime, disk free/total - plain,
#                                       unprivileged, same facts the admin
#                                       page already computes)
#   The Wi-Fi AP's IP address (10.0.0.1) is NOT looked up - it is fixed
#   by this project's network design (static dhcpcd config), the same
#   assumption docs/HARDWARE-INTEGRATION-DESIGN.md's own content plan
#   makes explicit ("already known/fixed... no lookup needed").
#
# NEVER REQUIRED FOR OPERATION (hard requirement, not a goal):
#   This process holds no lock, writes no PirateBox data file, and is
#   never imported or shelled out to by anything else. If this daemon
#   is stopped, crashes, or the display is unplugged, Core (the AP and
#   site) and every other PirateBox service continue exactly as they do
#   today - see docs/ARCHITECTURE.md §2.
#
# DEGRADE, DON'T CRASH, WHEN THE DISPLAY ISN'T THERE:
#   If the OLED can't be initialized at startup (unplugged, wrong
#   address, I2C not enabled), this process logs once and waits, retrying
#   at a fixed interval - it does NOT busy-loop and does NOT exit/crash
#   (which would otherwise trip systemd's restart-count limit and leave
#   the service permanently dead until manually restarted). If the
#   display disappears mid-run (a real I2C write failure), the same
#   retry-until-found loop resumes automatically - "recovers when
#   hardware becomes available," per instruction, without needing an
#   external restart. Any *unexpected* exception outside that recovery
#   path still propagates and exits non-zero, so systemd's own
#   Restart=on-failure remains the backstop, not a substitute for this
#   daemon's own graceful path.
#
# NOT BUSY-POLLING, NO UNNECESSARY SD CARD WRITES:
#   Every data source above is read, never written, by this process.
#   The main loop sleeps (time.sleep) between redraws - no tight poll,
#   no per-event file, no JSON store of its own.
#
# DISPLAY POWER BEHAVIOR:
#   docs/PHYSICAL-CONTROL-UX-DESIGN.md §5 specifies dim-after-60s-idle,
#   waking on a button press (GPIO23, "wake display"). That button is
#   NOT physically wired yet (this bring-up is OLED-only) - dimming
#   with no way to wake it back up would defeat the display's entire
#   glanceable-status purpose (worse than staying bright, not better),
#   so auto-dim is deliberately NOT enabled by default here. The
#   set_contrast() plumbing below exists and is ready to be driven by a
#   future button callback the moment GPIO23 is wired - no redesign
#   needed, just wiring a call to it.
#
# PAGE ROTATION WITHOUT A CYCLE BUTTON:
#   §1's four-page cycle is specified as button-driven (GPIO22, also not
#   wired yet). Absent that input, this daemon auto-advances through the
#   same four pages on a fixed timer, so all four categories of status
#   stay visible over time rather than freezing on whichever page
#   happened to be current at boot. PAGE_ORDER/PAGE_SECONDS below are
#   the only two things a future button-driven implementation needs to
#   replace (swap the timer-driven advance for a button callback calling
#   the exact same render_<page>() functions) - the render functions
#   themselves don't change.
#
# PRIVILEGE BOUNDARY:
#   Runs as the existing dedicated, unprivileged piratebox-gpio system
#   user (already used by piratebox-button.service), with an added
#   SupplementaryGroups=i2c for /dev/i2c-1 access - never root, never
#   www-data, requests no sudo grant of any kind (this daemon has no
#   action to escalate to, unlike the shutdown button).
#
# PERSONALITY MODE (added round 7, 2026-09-03) - a small, bounded fun
# layer while the OLED sits exposed on the desk with no enclosure yet:
#   - A tiny procedurally-drawn skull-and-crossbones plus a rotating
#     one-line quip, shown as a fifth page inserted sparingly into the
#     rotation (every PERSONALITY_EVERY_N_CYCLES full cycles of the
#     four serious pages - roughly every several minutes, not every
#     few seconds). It replaces one "status" page slot for one
#     PAGE_SECONDS interval, then rotation continues exactly as before.
#   - A one-shot "a client joined" quip when status.json's wifi_clients
#     count goes up since the last redraw - reusing the exact same
#     aggregate counter the Status page already reads, not a new signal
#     or any per-client tracking.
#   - A one-shot uptime-milestone quip (1 day, 1 week) the first time
#     this process observes /proc/uptime crossing that threshold.
#   - ALL personality frames are gated by personality_allowed() below:
#     suppressed entirely in Emergency Mode, whenever status.json is
#     stale/missing, whenever any of the four Core services
#     (hostapd/dnsmasq/nginx/php8.4-fpm) is down, or whenever
#     power.undervoltage_now is true. A serious health/degraded
#     condition always wins - the display falls straight through to
#     the Health page instead of ever showing a quip while something
#     is actually wrong.
#   - Zero new state files: the "have I shown this milestone/
#     celebration yet" bookkeeping lives in plain Python variables in
#     main()'s own loop, not written to disk anywhere - it resets on
#     every service restart, which is fine for a cosmetic feature and
#     keeps the "no unnecessary SD card writes" contract intact.
#   - No animation loop, no external image/font asset, no new
#     dependency: the skull is drawn with a handful of Pillow
#     primitives (ellipses/lines) already used by every other page.
#
# SILLY MODE (added 2026-09-04) - REPLACES the "PERSONALITY MODE" block
# above with a single, user-toggleable, substantially more expressive
# personality layer. The old always-on sparse quip/celebration/milestone
# frames described above are GONE, folded into this - per instruction,
# this project doesn't keep two unrelated personality systems side by
# side. If Silly Mode is off (the default, every boot), the OLED is
# exactly the four serious pages, nothing else - no quips, no
# celebrations, no milestones. This is a deliberate behavior change from
# the old always-on-when-healthy quip, not an oversight.
#
#   - Explicit, instant, user-controlled toggle: `piratebox-silly
#     {on,off,status}` (unprivileged - this is a cosmetic desk toy, not
#     trusted operational state like Normal/Emergency Mode, so it does
#     NOT go through set_piratebox_mode.sh's root-only path). State
#     lives in one plain-text file, /tmp/piratebox/silly, containing
#     "on" or anything else (missing/garbage/"off" -> off, same
#     fail-safe-default discipline as MODE_FILE). The file is tmpfs, but
#     since 2026-12-16 the last choice, from the CLI or the button, is
#     remembered and put back after a reboot - see SillyPreference.
#
#   - REAL, PREVIOUSLY-LATENT BUG FIXED as a prerequisite: this service
#     has always run with PrivateTmp=yes (originally added so Pillow's
#     font cache and gpiozero's notification pipe get a writable /tmp -
#     see the WorkingDirectory note above), which gives it its OWN
#     private /tmp mount namespace - it could never actually see the
#     real /tmp/piratebox/mode the operator's set_piratebox_mode.sh
#     writes, or (until now) any new /tmp/piratebox/silly toggle
#     either. `read_mode()` has silently always returned "normal" here,
#     regardless of the real state - meaning the existing mode-
#     transition banner and personality gating have never actually
#     reacted to a real Emergency Mode toggle on this hardware. Fixed
#     by pre-creating /tmp/piratebox (root:root 0755, matching
#     set_piratebox_mode.sh's own mkdir/chmod) via etc/tmpfiles.d/
#     piratebox-tmp.conf at boot - BEFORE this service starts, so it's
#     guaranteed to exist - and adding `BindReadOnlyPaths=/tmp/
#     piratebox:/tmp/piratebox` to piratebox-oled.service, which bind-
#     mounts that real host directory (read-only) into this service's
#     private /tmp namespace. Because it's a live bind of the
#     directory (not a one-time copy), files created inside it later -
#     including the very first `sudo ./set_piratebox_mode.sh emergency`
#     or the very first `piratebox-silly on` after a fresh boot -
#     become visible immediately, no service restart needed. This is a
#     correctness fix for the exact safety property Silly Mode depends
#     on (Emergency Mode must actually be observable to take priority),
#     not new Silly Mode behavior itself.
#
#   - PRIORITY MODEL (mandatory, checked fresh every tick, never
#     cached): compute_display_tier() below returns exactly one of:
#       "emergency" - Emergency Mode is active (MODE_FILE == "emergency").
#                      Always wins. Silly Mode never runs; the existing
#                      serious rotation + mode-transition banner are the
#                      entire display, unchanged from before this round.
#       "fault"     - status.json missing/stale, or any Core service
#                      (hostapd/dnsmasq/nginx/php8.4-fpm) is down. A
#                      real, actionable, currently-unknown-duration
#                      problem - Silly Mode never runs; falls straight
#                      to the serious rotation, same as "emergency"
#                      (this is the old personality_allowed()'s
#                      strictest gate, preserved exactly).
#       "warning"   - otherwise healthy, but power.undervoltage_now is
#                      true (this Pi's known, chronic, already-
#                      documented condition - see docs/POWER-INTEGRITY-
#                      DIAGNOSIS.md - not a new/actionable event).
#                      Silly Mode MAY run if enabled, but every Silly
#                      frame carries a small, fixed, always-drawn
#                      warning badge (top-left corner) so the condition
#                      stays unmistakable without blocking the display's
#                      fun purpose over an already-known, non-worsening
#                      condition - per instruction, "a persistent
#                      warning indicator may be better than permanently
#                      suppressing all personality."
#       "ok"        - fully healthy. Silly Mode may run with no badge.
#     Silly Mode itself is only ever considered at all when the tier is
#     "warning" or "ok" AND the operator has it toggled on - "emergency"
#     and "fault" both fall straight through to the exact same serious-
#     page code path that ran before this round, untouched.
#
#   - EXPRESSIONS: a face (two eyes, optional brows, a mouth, optional
#     decoration) drawn with the same plain Pillow primitives every
#     other page already uses - no image asset, no icon font, no new
#     dependency. See EXPRESSIONS below for the full set: idle/blink/
#     look-left/look-right (ambient), sleeping/waking (idle-triggered),
#     happy/excited/surprised (activity-triggered), confused (a client
#     leaving, or ambient while idle), smug (ambient, ordinary healthy
#     activity), ssh_watch (someone's SSHed in right now - see below),
#     and pirate_flourish (the evolved skull-and-crossbones + a short
#     original quip, replacing the old standalone "personality" page).
#
#   - REACTS TO REAL STATE, CHEAPLY, WITH NO NEW POLLING:
#       - wifi_clients rising/falling: the exact same status.json field
#         every other page already reads every tick - a rise from zero
#         triggers "excited," a further rise triggers "surprised," a
#         drop to zero triggers "confused," matching this project's
#         "no per-client tracking, aggregate count only" privacy
#         discipline exactly.
#       - idle duration: in-memory only (a timestamp updated whenever
#         the client count changes, compared against time.time() every
#         tick) - no new file, no new read. Past SILLY_SLEEP_AFTER_
#         SECONDS with zero clients, the face goes to "sleeping" until
#         a client reappears ("waking", one-shot) or SSH activity is
#         observed.
#       - SSH/admin activity: read_ssh_established() below reads
#         /proc/net/tcp(6) - already-exposed, unprivileged, whole-
#         system socket state Linux always maintains, checked for
#         local port 22 in state ESTABLISHED. This is ONE cheap file
#         read (no subprocess, no `ss`/`netstat` spawn), reused at the
#         same REFRESH_SECONDS cadence as everything else, and reports
#         only a live yes/no for "is anyone connected right now" - no
#         session content, no source IP/duration logged or persisted
#         anywhere, satisfying the "clean, lightweight, privacy-
#         preserving, no invasive session logging" instruction exactly.
#       - service health / the tier itself: same status.json read as
#         above, nothing new.
#
#   - NO NEW POLLING, NO FASTER REDRAW LOOP: Silly Mode redraws on the
#     exact same REFRESH_SECONDS=3.0s cadence as every other page - it
#     does not add a second loop, a thread, or a shorter sleep.
#     "Animation" (blinking, looking around) is simply which expression
#     gets chosen this tick, driven by a plain tick-counter modulo - see
#     compute_silly_expression() - so it looks alive without writing to
#     the display any more often than before. A periodic status
#     interlude (SILLY_CADENCE_STATUS_SECONDS of the real serious
#     rotation, alternating with SILLY_CADENCE_PERSONALITY_SECONDS of
#     ambient personality - see "PERSONALITY-VS-STATUS CADENCE" below)
#     keeps glanceable status genuinely reachable without needing to
#     turn Silly Mode off - real airtime, not a one-tick glance.
#
#   - FUTURE RGB COMPATIBILITY (not implemented now, per instruction):
#     compute_display_tier() and compute_silly_expression() are pure
#     functions of already-available state, deliberately kept separate
#     from any OLED-specific drawing code. A future addressable-RGB
#     status light can import/re-derive the same tier + expression
#     values and just skip the drawing step - this file does not import
#     or reference any lighting library, so no new dependency exists
#     yet, but the *shape* of "one personality/activity signal, one
#     priority order with Emergency/Fault always on top" is already
#     right here for that to plug into later without a redesign.
#
#   - Zero new state files beyond the one plain toggle: everything else
#     (idle timers, one-shot hold counters, last-seen client count) is
#     the same kind of plain in-memory bookkeeping main() already used
#     for the old personality/pulse features - resets on restart, never
#     written to disk, per this file's existing "no unnecessary SD card
#     writes" contract.
#
# PERSONALITY-VS-STATUS CADENCE (added 2026-09-04, "OLED cadence
# rebalance" round; extended 2026-09-04, "Distance/Glance Display"
# round) - makes Silly Mode read as "a useful status display with a
# personality," not "a face display with occasional stats." While
# Silly Mode is on and healthy (tier "ok"/"warning", no override active
# - see below), the display cycles through three phases:
#   - "personality": SILLY_CADENCE_PERSONALITY_SECONDS (~30s) of the
#     ambient/event/flourish behavior described above, unchanged.
#   - "glance": SILLY_CADENCE_GLANCE_SECONDS (~8s) of ONE large-format,
#     at-a-distance page (CPU/RAM/disk/clients/uptime/time/power - see
#     piratebox_glance.py) - added this round, trimming personality's
#     own share slightly to make room rather than lengthening the
#     overall cycle, per instruction not to let glance take over.
#   - "status": SILLY_CADENCE_STATUS_SECONDS (~15s) of the exact same
#     serious Status/Time/Network/Health rotation this daemon always
#     had - not a special "silly-mode status page," the real one,
#     including its own undervoltage-warning box on the Health page.
#     Deliberately UNCHANGED duration/share from before this round -
#     the detailed-status baseline this file's own instructions
#     protect is the "status" phase, not "glance," which is new,
#     additive airtime alongside it, not a replacement for any of it.
# The phase clock only advances while this cadence is actually driving
# the display - a sleep/one-shot-event-hold/pending-achievement-reveal/
# short-press-override interruption (all of which already took priority
# over ambient cycling before this round) PAUSES it rather than losing
# time, so "important events may interrupt this cadence" (per
# instruction) falls out of the existing precedence order for free,
# with no special-casing needed against the cadence itself. A SEPARATE,
# simpler two-phase cadence (advance_offline_glance_cadence() below)
# gives glance pages the same kind of occasional airtime when Silly
# Mode is OFF, alternating with the plain serious rotation instead of
# with personality - see that function's own comment for why a second,
# smaller cadence was the cleaner choice here rather than forcing one
# mechanism to serve two genuinely different contexts (the Silly-on
# cadence also has to respect sleep/hold/reveal states that simply
# don't exist when Silly is off at all).
#
# SHORT-PRESS STATUS-CHECK OVERRIDE (added 2026-09-04, same round) -
# reuses the existing physical shutdown button's ALREADY-tested
# short-press/long-hold distinction (piratebox_button_daemon.py) rather
# than adding a second button or a new debounce/hold state machine.
# That daemon's on_released() writes a plain Unix timestamp to
# STATUS_CHECK_REQUEST_FILE on a genuine short press (never on the
# release that follows a triggered long-press/shutdown - see that
# file's own `_hold_just_fired` guard) - this daemon reads it fresh
# every tick via read_status_check_active() and treats it as "active"
# for STATUS_CHECK_WINDOW_SECONDS (~15s) purely by recency, no request/
# acknowledge protocol needed. A repeated press naturally re-extends the
# window (a newer timestamp overwrites the old one). Ranks above Silly
# Mode/personality but below Emergency/fault in the priority order (see
# main()'s own branch chain) - a button tap can get you a quick real-
# status glance, it can never hide an actual problem. Deliberately a
# generic file-based signal, not a direct call from the button daemon
# into this one: per instruction, ANY future trigger (another button, a
# CLI command, an admin-UI action) could produce the identical signal
# with zero change needed here.
#
# INSTRUMENT-PANEL POLISH (round 8, 2026-09-03) - improves how the four
# serious pages themselves present, without changing what they're
# allowed to show or when. Philosophy: mostly static information plus
# brief, meaningful motion - animation communicates a real state
# change, it doesn't run just because it can.
#   - Every serious page now has a small header bar (inverted, like an
#     instrument label) with a tiny procedural icon and a heartbeat dot
#     that flips every redraw tick - proof the loop is alive, not
#     frozen, distinguishable from a genuinely stuck display.
#   - Status page gains a small Wi-Fi bars glyph (filled = clients
#     present, outline = none) and a brief inverted "pulse" on the
#     client count for the couple of redraws right after it increases -
#     this pulse is NOT personality-gated (it's plain operational
#     information, so it still fires in Emergency Mode or a degraded
#     state, unlike the separate, gated "celebration" quip page).
#   - Network page gains a small filled/hollow dot per Core service
#     instead of only a text count.
#   - Health page gains a compact horizontal storage-used bar, and its
#     undervoltage warning is now boxed for higher visual salience -
#     still one line, still conditional, still never hidden by
#     anything cosmetic.
#   - A brief (~150ms, four-frame) horizontal wipe plays when the
#     display auto-advances from one serious page to the next in the
#     normal rotation - it does NOT play for one-shot frames
#     (personality/celebration/milestone/mode-transition), keeping
#     those as instant, simple swaps. This is the only recurring
#     motion in the whole daemon, and it is tied to an actual page
#     change (once per PAGE_SECONDS), not a constant/ambient effect.
#   - A new one-shot mode-transition frame (brief, inverted, NOT
#     personality-gated - shows in Emergency Mode and under a degraded
#     condition, since "which mode is active" is exactly the kind of
#     thing that matters most when something else is already wrong)
#     appears the moment this daemon observes MODE_FILE's value
#     actually change, in either direction.
#   - None of this adds a new data source, a new file write, or a new
#     dependency - same Pillow primitives, same read-only inputs.

import atexit
import json
import logging
import math
import os
import random
import re
import signal
import sys
import threading
import time

from luma.core.interface.serial import i2c
from luma.oled.device import ssd1306
from PIL import Image, ImageDraw, ImageFont

# Expression Engine v2 (2026-09-04) - see that module's own header, and
# the "Silly Mode face rendering" comment further down this file, for
# why every drawing primitive/data table lives there now, not here.
from piratebox_expressions import (
    EXPRESSIONS, ANIMATIONS, SCENES, FACE_CX, FACE_CY, EYE_DX, EYE_R,
    draw_face, draw_zzz, draw_pirate_flourish, draw_scene,
    draw_skull_and_crossbones, resolve_animation_frames, bias_ambient_expression,
)

# Distance / Glance Display (2026-09-04) - large-format, at-a-distance
# pages. Same separation as the Expression Engine v2 import above: this
# daemon owns state acquisition (reading /proc, status.json) and
# scheduling integration; piratebox_glance.py owns eligibility/
# weighting selection and pixel-level rendering, and touches no I/O of
# its own - see that module's own header for the full rationale.
try:
    import piratebox_trip as trip_module
except Exception:  # noqa: BLE001 - optional, like the sensor modules
    trip_module = None
from piratebox_glance import (
    GLANCE_PAGES, GLANCE_PREVIEW_ORDER, LABEL_FONT_SIZES, render_glance_page, select_glance_page,
)

# Shared sensor-health classification (2026-09-08, hardware-awareness
# phase) - pure, dependency-free (no hardware/file I/O of its own), so
# unlike piratebox_esp32_client/piratebox_esp32_bh1750 below this is
# imported unconditionally at module load, the same way piratebox_
# glance/piratebox_expressions already are.
import piratebox_hardware_health
from piratebox_quips import Quips, facts as quip_facts

# Temperature display-unit preference (2026-09-08) - pure,
# dependency-free, same reason as piratebox_hardware_health above.
# Reads /var/www/html/data/temp-unit.json, the SAME file the admin
# page's settings form writes - see that module's own header.
import piratebox_temp_unit
try:
    import piratebox_oled_panel       # answers the touch panel; docs/TOUCH-PANEL.md
    import piratebox_touch
except Exception:  # noqa: BLE001 - optional, like the panel itself
    piratebox_oled_panel = None
try:
    import piratebox_shutdown         # was it a person who asked for the shutdown? docs/SAFE-SHUTDOWN.md
except Exception:  # noqa: BLE001 - then there is no goodbye picture
    piratebox_shutdown = None
try:
    import piratebox_oled_flair       # animated presentation, off by default; docs/OLED-FLAIR.md
except Exception:  # noqa: BLE001 - optional: without it the display is Normal
    piratebox_oled_flair = None
# FieldSync view (2026-12-04, docs/FIELDSYNC-DESIGN.md §11). Optional: if the
# module is missing or broken the display behaves exactly as before.
try:
    import piratebox_fieldsync_oled
except Exception:  # noqa: BLE001
    piratebox_fieldsync_oled = None
# Admin certificate fingerprint page during HTTPS enrollment (2026-12-04,
# docs/SECURE-ADMIN-DESIGN.md). Optional in the same way.
try:
    import piratebox_admin_tls_oled
except Exception:  # noqa: BLE001
    piratebox_admin_tls_oled = None

I2C_PORT = 1
I2C_ADDRESS = 0x3C
RETRY_SECONDS = 20.0          # how long to wait between init attempts
                               # while the display is missing/unreachable
REFRESH_SECONDS = 3.0         # how often data is re-read and redrawn
PAGE_SECONDS = 8.0            # how long each page stays up before
                               # auto-advancing (see header note above)
STALE_AFTER_SECONDS = 300     # matches includes/metrics.php's own
                               # piratebox_get_helper_status() staleness
                               # window exactly, so both readers agree

MODE_FILE = "/tmp/piratebox/mode"
SILLY_FILE = "/tmp/piratebox/silly"   # see "SILLY MODE" header note - same
                                       # directory as MODE_FILE, now
                                       # reliably bind-mounted into this
                                       # service's private /tmp (see
                                       # piratebox-oled.service)
SILLY_PREFERENCE_FILE = "/var/lib/piratebox-oled/silly-mode.json"  # see SillyPreference
STATUS_CHECK_REQUEST_FILE = "/tmp/piratebox/status-check-request"  # short-
                                       # press signal from piratebox_button_
                                       # daemon.py - see read_status_check_
                                       # active() below and that file's own
                                       # STATUS_CHECK_REQUEST_FILE comment
STATUS_CHECK_WINDOW_SECONDS = 15.0    # how long a press keeps the override active
SILLY_TOGGLE_REQUEST_FILE = "/tmp/piratebox/silly-toggle-request"  # double-
                                       # tap confirmation signal from
                                       # piratebox_button_daemon.py's
                                       # toggle_silly_mode() - see
                                       # read_silly_toggle_edge() below.
                                       # Purely cosmetic: the actual new
                                       # state is read fresh from SILLY_FILE
                                       # itself, never duplicated into this
                                       # file's own content.
PREVIEW_REQUEST_FILE = "/tmp/piratebox/silly-preview-request"  # operator-
                                       # only "show me common expressions"
                                       # request from `piratebox-silly
                                       # preview` - see read_preview_active()
                                       # and PREVIEW_PLAYLIST below. Same
                                       # recency-based, no-acknowledge
                                       # pattern as STATUS_CHECK_REQUEST_FILE.
PREVIEW_WINDOW_SECONDS = 45.0         # long enough to see the whole
                                       # PREVIEW_PLAYLIST once at a
                                       # relaxed pace, short enough that
                                       # a forgotten preview can't run
                                       # for long unattended
GLANCE_PREVIEW_REQUEST_FILE = "/tmp/piratebox/glance-preview-request"  # operator-
                                       # only "show me the ordinary glance
                                       # pages" request from `piratebox-silly
                                       # glance-preview` - independent of
                                       # PREVIEW_REQUEST_FILE above (that one
                                       # demos Silly content and requires
                                       # Silly Mode on; glance pages work
                                       # regardless of Silly on/off, so this
                                       # gets its own signal file rather
                                       # than reusing that one's gate).
GLANCE_PREVIEW_WINDOW_SECONDS = 45.0
STATUS_FILE = "/run/piratebox/status.json"
PROGRESSION_PUBLIC_FILE = "/run/piratebox/progression-public.json"
# Environment web UI round (2026-09-07): a small, narrowly-scoped
# public export for hardware sensor readings - deliberately NOT
# progression-public.json (that file is Progression/Captain's Log's
# own spoiler-safe export; sensors are a different, non-secret concern
# and get their own file rather than broadening that one). Written by
# THIS process only, since it's the one place a registered sensor
# reader's own internal rate-limiting/caching actually lives in memory
# - see publish_sensors_export() below for why that matters. The
# directory is created fresh on every start by systemd itself
# (piratebox-oled.service's own `RuntimeDirectory=piratebox-sensors`),
# owned by this daemon's account, mode 0755 (world-traversable, same
# pattern as /run/piratebox itself) so PHP (www-data) can read the
# 0644 file this daemon writes inside, via its open_basedir allowlist -
# no manual mkdir, no etc/tmpfiles.d rule needed for this one.
SENSORS_PUBLIC_DIR = "/run/piratebox-sensors"
SENSORS_PUBLIC_FILE = SENSORS_PUBLIC_DIR + "/sensors-public.json"
SENSORS_PUBLISH_INTERVAL_S = 20.0  # independent of any single sensor's
                                     # own internal read rate-limit -
                                     # this just serializes whatever the
                                     # currently-cached reading is
TRANSITIONS_LOG = "/var/www/html/data/mode-transitions.log"
HOSTAPD_CONF = "/etc/hostapd/hostapd.conf"
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
SSH_TCP_TABLES = ("/proc/net/tcp", "/proc/net/tcp6")
SSH_PORT = 22

# Fixed by this project's network design (static dhcpcd config) - not
# looked up, per docs/HARDWARE-INTEGRATION-DESIGN.md §5's own content
# plan ("already known/fixed... no lookup needed").
AP_IP_ADDRESS = "10.0.0.1"

# Silly Mode tuning (see header note above). All cadences are expressed
# in ticks - one tick = one REFRESH_SECONDS redraw (3s) - so Silly Mode
# never redraws any faster than the rest of this daemon already does.
SILLY_SLEEP_AFTER_SECONDS = 600.0     # 10 idle minutes (zero clients) -> sleeping
SILLY_ONE_SHOT_HOLD_TICKS = 3         # how long an event reaction (excited/
                                       # surprised/confused/waking) stays up
                                       # before falling back to ambient (~9s)
SILLY_FLOURISH_EVERY_TICKS = 45       # ~135s between pirate-flourish/quip beats
SILLY_SSH_WATCH_EVERY_TICKS = 14      # ~42s - only actually shown if SSH is active

# Personality-vs-status cadence (2026-09-04, "OLED cadence rebalance"
# round): Silly Mode alternates between an ambient/personality phase and
# a status-interlude phase, so the OLED reads as "a useful status
# display with a personality," not "a face display with occasional
# stats." Both are expressed in seconds (not ticks, unlike the other
# SILLY_* constants above) because the phase clock only advances while
# this cadence is actually the active display mode - see main()'s own
# comment on why an event hold/sleep/pending-reveal effectively PAUSES
# it rather than losing time. Replaces the old single-tick-every-60s
# "peek" mechanic entirely - a five-tick status interlude reads as
# genuinely useful, a one-tick glance didn't.
SILLY_CADENCE_PERSONALITY_SECONDS = 30.0   # trimmed slightly from 36s
                                             # (2026-09-04) to make room
                                             # for the new glance phase
                                             # below, without lengthening
                                             # the overall cycle
SILLY_CADENCE_GLANCE_SECONDS = 8.0          # NEW (2026-09-04) - one
                                             # large-format at-a-distance
                                             # page, see piratebox_glance.py
SILLY_CADENCE_STATUS_SECONDS = 15.0        # ~12-15s of the real Status/Time/
                                             # Network/Health rotation -
                                             # UNCHANGED by the glance round

# Offline (Silly Mode OFF) glance cadence - see advance_offline_
# glance_cadence() below. Deliberately a much larger rotation share
# than glance's share of the Silly-on cadence above: when Silly is off,
# the plain serious rotation IS the primary display, not a competing
# phase alongside personality - glance is a genuinely occasional guest
# here, not a co-equal partner.
OFFLINE_GLANCE_ROTATION_SECONDS = 40.0
OFFLINE_GLANCE_SECONDS = 8.0

# Ambient (no event happening) expression cycles - one entry picked per
# tick via tick % len(cycle), so the face is never static for long but
# never redraws faster than the existing loop already does. Two
# separate cycles (idle vs. active) so the "vibe" matches whether anyone
# is actually connected right now.
AMBIENT_NO_CLIENTS = [
    "idle", "idle", "blink", "look_left", "idle",
    "confused", "idle", "look_right", "idle", "blink",
]
AMBIENT_WITH_CLIENTS = [
    "happy", "idle", "blink", "look_right", "happy",
    "smug", "idle", "look_left", "happy", "blink",
]

# Original PirateBox-flavored one-liners for the occasional pirate-
# flourish beat - deliberately short (fits font_small at 128px), and
# deliberately NOT a copy of any other project's persona/phrasing.
# {n} is substituted with the current client count where present.
# The lines themselves live in piratebox_quips.py since 2026-12-16.

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s piratebox-oled: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
log = logging.getLogger("piratebox-oled")


# --- Data readers -----------------------------------------------------
# Every function below is a plain, unprivileged, read-only file access.
# Each fails toward a safe/honest default on any error rather than
# raising - a missing or malformed data source degrades one field, never
# the whole display.

def read_mode() -> str:
    """Mirrors includes/mode.php's piratebox_get_mode() exactly: missing
    file, or anything other than the literal string 'emergency', is
    Normal. There is no third state exposed anywhere in this project."""
    try:
        with open(MODE_FILE, "r") as f:
            value = f.read().strip().lower()
        return "emergency" if value == "emergency" else "normal"
    except OSError:
        return "normal"


def read_status_json():
    """Returns (status_dict_or_None, stale_bool). 'stale' mirrors
    piratebox_get_helper_status()'s exact rule: missing/unparseable, or
    older than STALE_AFTER_SECONDS, is stale. A stale/missing snapshot
    means every field derived from it is reported as unknown, never as
    a fabricated healthy-looking value."""
    try:
        with open(STATUS_FILE, "r") as f:
            raw = f.read()
        status = json.loads(raw)
        if not isinstance(status, dict):
            return None, True
        age = time.time() - float(status.get("generated_at", 0))
        return status, age > STALE_AFTER_SECONDS
    except (OSError, ValueError):
        return None, True


def publish_sensors_export(bh1750_module, last_publish: float, now: float) -> float:
    """Coalesced write (same pattern as piratebox_progression.py's own
    maybe_save_and_report()): writes at most once every
    SENSORS_PUBLISH_INTERVAL_S. Returns the new last-publish time
    (unchanged if this call didn't write). Reads no hardware itself -
    `bh1750_module` is either None (never imported - see this file's
    startup section) or the already-imported module
    (`piratebox_esp32_bh1750` as of the 2026-09-07 ESP32 migration),
    whose get_diagnostics() just returns its own already-cached state
    (no new I2C/serial transaction is triggered by publishing).

    A sensor only ever appears in the output dict if its module
    actually imported successfully - hardware that was never wired
    must never show up as a permanent "unavailable" entry (see this
    project's own "do not show fake/permanent-empty cards" rule for
    the web UI this feeds)."""
    if now - last_publish < SENSORS_PUBLISH_INTERVAL_S:
        return last_publish

    sensors = {}
    if bh1750_module is not None:
        try:
            diag = bh1750_module.get_diagnostics()
            sensors["ambient_light"] = {
                "detected": bool(diag.get("detected")),
                "lux": diag.get("lux"),
                "stale": bool(diag.get("stale")),
                "last_success_seconds_ago": diag.get("last_success_seconds_ago"),
            }
        except Exception:  # noqa: BLE001 - a broken diagnostics call must
            pass            # never stop publishing (or crash the daemon)

    try:
        os.makedirs(SENSORS_PUBLIC_DIR, exist_ok=True)
        tmp_path = f"{SENSORS_PUBLIC_FILE}.tmp.{os.getpid()}"
        with open(tmp_path, "w") as f:
            json.dump({"generated_at": int(now), "sensors": sensors}, f)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, SENSORS_PUBLIC_FILE)
    except OSError:
        pass  # optional export - never worth crashing the daemon over

    return now


def read_emergency_runtime_seconds() -> float:
    """Direct port of includes/metrics.php's
    piratebox_get_emergency_runtime_seconds() arithmetic, reading the
    exact same log file, so both readers always agree. Missing file or
    unparseable lines degrade to 0 / skipped, never an error."""
    try:
        with open(TRANSITIONS_LOG, "r") as f:
            raw = f.read()
    except OSError:
        return 0.0

    total = 0.0
    emergency_started_at = None
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(\d+)\s+(normal|emergency)$", line)
        if not m:
            continue
        ts, mode = int(m.group(1)), m.group(2)
        if mode == "emergency":
            if emergency_started_at is None:
                emergency_started_at = ts
        else:
            if emergency_started_at is not None:
                total += max(0, ts - emergency_started_at)
                emergency_started_at = None
    if emergency_started_at is not None:
        total += max(0, time.time() - emergency_started_at)
    return total


def read_boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or None
    except OSError:
        return None


def read_silly_enabled() -> bool:
    """Mirrors read_mode()'s exact fail-safe shape: missing file,
    unreadable file, or any content other than the literal string 'on'
    resolves to False (off) - the only safe default, and what a
    boot starts from until SillyPreference has run. Written by
    the unprivileged `piratebox-silly` CLI, not by set_piratebox_mode.sh -
    this is a cosmetic toggle, not trusted operational state."""
    try:
        with open(SILLY_FILE, "r") as f:
            return f.read().strip().lower() == "on"
    except OSError:
        return False


class SillyPreference:
    """Remembers the Silly Mode choice across reboots (2026-12-16).

    SILLY_FILE stays the one live switch, written by `piratebox-silly` and by
    the button's double tap. This only copies it to disk when it changes, and
    on the first start after a boot writes a remembered "on" back into it.
    Within one boot the live file always wins, so restarting this daemon can
    never undo a choice."""

    def __init__(self, boot_id):
        path = SILLY_PREFERENCE_FILE
        self.boot_id, self.path = boot_id, path
        self.saved = None            # what the file on disk says: True/False/None
        self.unrestored = False      # could not write the switch: keep the memory
        self.recorded_this_boot = False
        try:
            with open(path) as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("enabled"), bool):
                self.saved = d["enabled"]
                if self.saved and d.get("boot_id") != boot_id and self._live() is not True:
                    self._restore()
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("Silly Mode preference unreadable (%s) - using the live switch.", exc)

    @staticmethod
    def _live():
        """True/False, or None while the file is missing or mid-write."""
        try:
            with open(SILLY_FILE) as f:
                return {"on": True, "off": False}.get(f.read().strip().lower())
        except OSError:
            return None

    def _restore(self):
        try:
            with open(SILLY_FILE, "r+") as f:
                f.write("on\n")
                f.truncate()
            log.info("Silly Mode: restored to ON, as it was before the reboot.")
        except OSError as exc:
            self.unrestored = True
            log.warning("Could not restore Silly Mode (%s) - preference kept for next time.", exc)

    def observe(self):
        live = self._live()
        if live is None or (self.unrestored and not live):
            return
        self.unrestored = False
        if live == self.saved and self.recorded_this_boot:
            return
        tmp = f"{self.path}.tmp-{os.getpid()}"
        try:
            with open(tmp, "w") as f:
                json.dump({"enabled": live, "boot_id": self.boot_id}, f)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o640)
            os.replace(tmp, self.path)
        except OSError as exc:
            if self.saved != live:
                log.warning("Could not remember Silly Mode (%s).", exc)
        self.saved, self.recorded_this_boot = live, True


_mesh_cache = [None, {}]


def read_mesh_counts(now: float) -> dict:
    """Anonymous mesh counts, published by the root-run progression export
    (see piratebox_progression.py's __main__). Parsed only when the file
    changed; None when there is no recent report."""
    try:
        key = os.stat(PROGRESSION_PUBLIC_FILE).st_mtime_ns
        if key != _mesh_cache[0]:
            with open(PROGRESSION_PUBLIC_FILE, "rb") as f:
                d = json.loads(f.read(1024 * 1024))
            _mesh_cache[:] = key, (d.get("mesh_counts"), d.get("mesh_counts_at") or 0)
        counts, at = _mesh_cache[1]
        return counts if isinstance(counts, dict) and abs(now - at) < STALE_AFTER_SECONDS else None
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def read_odometer(esp32_client_module):
    """The GNSS file for progression.rpg.world(), which takes only the two
    odometer totals and the fix state from it. {} without a receiver."""
    if esp32_client_module is None:
        return {}
    try:
        return esp32_client_module.read_gnss_private()
    except Exception:  # noqa: BLE001 - e.g. an older client module
        return {}


VOYAGE_FILE = "/run/piratebox-sensors/voyage.json"
_voyage_written = [None]


def publish_voyage(state) -> None:
    """Tells the Voyage Computer (piratebox_trip.py) which voyage is in
    progress, if any. Written only when something changes; 0640."""
    v = state["rpg"]["voyage"]
    note = {"at": v and int(v["at"]), "n": v and v["n"], "sailing": bool(v and v["port"] == v["moored"] == v["dark"] == 0)}
    if note == _voyage_written[0]:
        return
    tmp = f"{VOYAGE_FILE}.tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640), "w") as f:
        json.dump(note, f)
    os.replace(tmp, VOYAGE_FILE)
    _voyage_written[0] = note


def read_ssh_established() -> bool:
    """Whole-system 'is anyone SSHed in right now' - a single cheap read
    of the kernel's own already-exposed, unprivileged TCP socket table
    (no subprocess, no `ss`/`netstat`), checked for local port 22 in
    state 01 (ESTABLISHED). Reports only a live yes/no for this instant;
    nothing about who, when, or for how long is read, kept, or written
    anywhere - satisfies the "no invasive session logging" instruction
    by construction, not by omission. Missing/unreadable table(s)
    (e.g. IPv6 disabled) degrade to "not found" for that table only,
    never an error."""
    port_hex = f"{SSH_PORT:04X}"
    for path in SSH_TCP_TABLES:
        try:
            with open(path, "r") as f:
                lines = f.readlines()[1:]  # skip the header row
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) < 4:
                continue
            local_addr, state = fields[1], fields[3]
            if state == "01" and local_addr.rsplit(":", 1)[-1].upper() == port_hex:
                return True
    return False


def read_status_check_active(now: float) -> bool:
    """A short press on the physical shutdown button (piratebox_button_
    daemon.py's on_released()) writes a plain Unix timestamp here - this
    is "active" for exactly as long as that timestamp is recent, no
    consume/acknowledge step needed (a repeated press naturally re-
    extends the window just by writing a newer timestamp - see that
    file's own comment). Missing file, unreadable, non-numeric content,
    or a nonsensical future timestamp (clock skew, a corrupt write) all
    degrade to "not active," never a crash and never a stuck-forever
    override - this daemon has no way to distinguish "malformed" from
    "absent" and doesn't need to; both mean the same thing here."""
    try:
        with open(STATUS_CHECK_REQUEST_FILE, "r") as f:
            ts = float(f.read().strip())
    except (OSError, ValueError):
        return False
    age = now - ts
    return 0.0 <= age < STATUS_CHECK_WINDOW_SECONDS


def read_preview_active(now: float) -> bool:
    """`piratebox-silly preview` (operator-only, see that script) writes
    a plain Unix timestamp here - identical recency-based pattern to
    read_status_check_active() above (same fail-safe degradation:
    missing/malformed/future-timestamped all mean "not active"). No
    daily cap, no cooldown - this is a deliberately simple, always-
    available developer/operator tool, not a rarity-gated Silly
    behavior; see PREVIEW_PLAYLIST below for why it can never show
    secret/rare content regardless of how often it's run."""
    try:
        with open(PREVIEW_REQUEST_FILE, "r") as f:
            ts = float(f.read().strip())
    except (OSError, ValueError):
        return False
    age = now - ts
    return 0.0 <= age < PREVIEW_WINDOW_SECONDS


def read_glance_preview_active(now: float) -> bool:
    """`piratebox-silly glance-preview` (operator-only, see that
    script) - identical recency-based pattern to read_preview_active()
    just above, its own independent request file (see GLANCE_PREVIEW_
    REQUEST_FILE's own comment for why). Distance/Glance Display
    (2026-09-04)."""
    try:
        with open(GLANCE_PREVIEW_REQUEST_FILE, "r") as f:
            ts = float(f.read().strip())
    except (OSError, ValueError):
        return False
    age = now - ts
    return 0.0 <= age < GLANCE_PREVIEW_WINDOW_SECONDS


# A fixed, hand-picked, deterministic sampler of ordinary/common Silly
# Mode content for `piratebox-silly preview` (see read_preview_active()
# above) - built ENTIRELY from plain render-spec dicts, never by
# calling piratebox_progression.roll_event(), so it is structurally
# impossible for a preview to surface an uncommon/rare/legendary/secret
# variant, no matter how many times an operator runs it or what the
# device's real level/history/personality happens to be. This is the
# "representative selection of the non-secret/common visual
# improvements" the feature's own physical-validation step asked for -
# deliberately not exhaustive (it doesn't enumerate the full EXPRESSIONS/
# ANIMATIONS/SCENES tables), just enough of a sampler to judge whether
# faces stay readable, timing feels right, and the personality/
# information balance still feels right.
PREVIEW_PLAYLIST = [
    {"expression": "idle"},
    {"expression": "happy"},
    {"expression": "excited"},
    {"expression": "curious"},
    {"expression": "confused"},
    {"expression": "content"},
    {"anim": "quick_blink_pair"},
    {"anim": "look_around_curious"},
    {"expression": "pirate_flourish", "quip": "Preview mode, matey."},
]
PREVIEW_SECONDS_PER_ITEM = 5.0   # long enough to actually look at each one


def read_silly_toggle_edge(markers: dict) -> bool:
    """A double tap on the physical button touches SILLY_TOGGLE_
    REQUEST_FILE purely as a cosmetic cue - this returns True exactly
    once per fresh write (edge-detected via mtime, the same pattern
    Progression's own reset/import request checks use), never based on
    the file's content (it's a bare timestamp - the actual new Silly
    Mode state is read fresh from SILLY_FILE by the caller, never
    duplicated here). `markers` is a small dict the caller keeps across
    ticks, never persisted - a toggle confirmation is a one-shot
    cosmetic cue, not history worth remembering (Progression's own
    Captain's Log is a different, deliberate mechanism for anything
    that IS worth remembering)."""
    try:
        mtime = os.path.getmtime(SILLY_TOGGLE_REQUEST_FILE)
    except OSError:
        return False
    if mtime <= markers.get("silly_toggle_mtime", 0.0):
        return False
    markers["silly_toggle_mtime"] = mtime
    return True


def read_ssid() -> str:
    try:
        with open(HOSTAPD_CONF, "r") as f:
            for line in f:
                m = re.match(r"^\s*ssid\s*=\s*(.+?)\s*$", line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return "PirateBox"


def read_uptime_seconds() -> float:
    try:
        with open("/proc/uptime", "r") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def read_disk_free_total():
    """Bytes (free, total) for the root filesystem - same facts the
    admin page's own storage figure is built from, read directly rather
    than through PHP."""
    try:
        st = os.statvfs("/")
        free = st.f_bavail * st.f_frsize
        total = st.f_blocks * st.f_frsize
        return free, total
    except OSError:
        return 0, 0


def read_cpu_temp_c():
    try:
        with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
            return int(f.read().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def read_meminfo_kb():
    """(total_kb, available_kb) for RAM - same two `/proc/meminfo`
    fields (and the same plain-file-read approach, no subprocess) the
    admin page's own `piratebox_get_meminfo_kb()` already uses
    (includes/metrics.php) - read directly here rather than through
    PHP, matching read_disk_free_total()'s own precedent just above.
    Distance/Glance Display (2026-09-04)."""
    try:
        with open("/proc/meminfo", "r") as f:
            raw = f.read()
    except OSError:
        return None, None
    total = available = None
    for line in raw.splitlines():
        if line.startswith("MemTotal:"):
            total = int(line.split()[1])
        elif line.startswith("MemAvailable:"):
            available = int(line.split()[1])
    return total, available


def read_cpu_jiffies():
    """(total_jiffies, idle_jiffies) from the first line of `/proc/
    stat` - a single cheap file read, no subprocess. A single sample is
    meaningless on its own; CPU utilization needs a DELTA between two
    samples taken some time apart - see compute_cpu_percent() just
    below, which takes two of these tuples. Distance/Glance Display
    (2026-09-04)."""
    try:
        with open("/proc/stat", "r") as f:
            fields = f.readline().split()[1:]
        values = [int(x) for x in fields]
        idle = values[3] + (values[4] if len(values) > 4 else 0)  # idle + iowait
        return sum(values), idle
    except (OSError, ValueError, IndexError):
        return None


def compute_cpu_percent(prev, curr):
    """Pure - no I/O, unlike read_cpu_jiffies() above. Kept in this
    file (not piratebox_glance.py) deliberately: it's a transform
    specific to /proc/stat's own jiffie-counter format, the same reason
    read_cpu_jiffies() itself lives here - piratebox_glance.py never
    needs to know what a "jiffy" is, it only ever sees the resulting
    plain percentage in the metrics dict. Returns None if either sample
    is missing/unreadable, or if no time has actually elapsed between
    them (a zero-length interval can't produce a rate) - both degrade
    to "unavailable," never a crash or a nonsensical value."""
    if prev is None or curr is None:
        return None
    prev_total, prev_idle = prev
    curr_total, curr_idle = curr
    total_delta = curr_total - prev_total
    idle_delta = curr_idle - prev_idle
    if total_delta <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * (1.0 - idle_delta / total_delta)))


def format_bytes_gb(n: int) -> str:
    return f"{n / (1024 ** 3):.0f}G"


def format_duration(seconds: float) -> str:
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours:02d}h"
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def read_current_ambient_lux(bh1750_module):
    """The one shared "is there a genuinely current ambient-light
    reading right now" check - used by both build_glance_metrics()
    (the AMBIENT glance page) and the auto-brightness logic in main()'s
    own tick loop below, so the exact same "detected, not stale, a real
    number" rule governs both instead of two copies silently drifting.
    Reads ONLY bh1750_module.get_diagnostics() (that module's own
    already-cached state) - never a second I2C-triggering call. Returns
    a float or None; None covers "never wired," "never yet read," and
    "last reading has gone stale" alike - callers that need to
    distinguish those already have get_diagnostics() available directly."""
    if bh1750_module is None:
        return None
    try:
        diag = bh1750_module.get_diagnostics()
        if diag.get("detected") and not diag.get("stale") and isinstance(diag.get("lux"), (int, float)):
            return float(diag["lux"])
    except Exception:  # noqa: BLE001 - a broken diagnostics call must never propagate
        pass
    return None


# --- OLED auto-brightness (2026-09-07) ----------------------------------
# Ambient-light-driven contrast control - the "set_contrast() plumbing"
# this file's own header has referenced since round 8 finally gets a
# real driver. That earlier note deferred auto-DIM specifically because
# there was no way to WAKE the display back up (GPIO23 not wired) -
# this is a different mechanism entirely: it never turns the display
# off or fully dark, it only ever slides contrast between a readable
# floor and full brightness, continuously, with no "asleep" state to
# need waking from - so that earlier blocker simply doesn't apply here.
OLED_MIN_CONTRAST = 10   # readable floor in a dark room - never fully off
OLED_MAX_CONTRAST = 255  # luma.oled's ssd1306 contrast() range is 0-255
# One full min<->max transition takes OLED_CONTRAST_MAX_STEP_PER_TICK
# steps of REFRESH_SECONDS each - ~4 minutes at the current 3s tick
# cadence with a step of 3. Deliberately gradual: this is the actual
# anti-pumping mechanism (a hand briefly waved over the sensor nudges
# brightness only a little before the reading returns to normal),
# not a separate debounce/timer.
OLED_CONTRAST_MAX_STEP_PER_TICK = 3


def compute_target_contrast(ambient_lux) -> int:
    """Maps a current ambient-light reading to a TARGET contrast
    (0-255) - the actual smoothing/hysteresis toward this target is
    slew_contrast()'s job below, not this function's. FAILURE-SAFE BY
    DESIGN: `None` (BH1750 never wired, never read yet, or its last
    reading has gone stale) always maps to OLED_MAX_CONTRAST - erring
    toward "too bright" costs a little contrast; erring toward "too
    dim" risks an unreadable display exactly when Emergency/fault
    information most needs to be seen. Roughly logarithmic (perceived
    brightness itself is roughly logarithmic, not linear, in lux) -
    an ordinary lit room (tens to a few hundred lux) already reaches
    full contrast; only genuinely dim/dark conditions pull it down."""
    if ambient_lux is None:
        return OLED_MAX_CONTRAST
    lux = max(0.0, ambient_lux)
    fraction = max(0.0, min(1.0, math.log10(max(lux, 1.0)) / 3.0))  # log10(1)->0, log10(1000)->1
    return round(OLED_MIN_CONTRAST + (OLED_MAX_CONTRAST - OLED_MIN_CONTRAST) * fraction)


def slew_contrast(current: int, target: int, max_step: int = OLED_CONTRAST_MAX_STEP_PER_TICK) -> int:
    """Moves `current` at most `max_step` units toward `target` - the
    actual "no rapid brightness pumping" mechanism: even an instant lux
    jump (a hand waved over the sensor) only ever nudges displayed
    contrast a little per call, never snaps straight to the new
    target. Pure and independently testable from the I2C/hardware side
    entirely."""
    if current == target:
        return current
    step = max(-max_step, min(max_step, target - current))
    return current + step


def build_glance_metrics(status, stale: bool, prev_cpu_jiffies, clients_recently_changed: bool,
                          bh1750_module=None, esp32_client_module=None):
    """Assembles the one-shot `metrics` dict piratebox_glance.py's
    scheduler/renderers consume (see that module's own documented
    contract) - the ONE place in this daemon where raw reads (several
    already used by render_health() above, plus the two new ones added
    for this feature) get combined into that shape. Called once per
    glance-phase-ENTRY, not every tick - see main()'s own comment - a
    glance page holds the SAME metrics for its whole ~8-10s slot,
    exactly like every other held render in this daemon already does,
    so this does at most one read of each source per slot, not per
    tick. Returns (metrics, new_cpu_jiffies) - the caller threads
    new_cpu_jiffies back in as next time's prev_cpu_jiffies, the same
    explicit-state-threading pattern main() already uses for
    silly_hold_render/silly_last_clients/etc. `clients_recently_
    changed` is passed in rather than computed here because main()
    already has it for free (the existing client-count "pulse" used by
    render_status()'s own inverted-box cue) - reused, not duplicated.

    `bh1750_module` (2026-09-07, ambient light glance page; ESP32-owned
    since the same-day migration): the SAME already-imported module
    reference (`piratebox_esp32_bh1750`) main() already keeps for the
    HARDWARE_SIGNALS registration - passed in, never imported again
    here. Deliberately calls ONLY get_diagnostics() (a read of that
    module's own already-cached state), never read_ambient_lux()
    directly - this must never be a second, parallel trigger of a real
    I2C/serial transaction alongside the one HARDWARE_SIGNALS's own
    registered reader already causes; rate limiting now lives on the
    ESP32 firmware's own sensor-publish cadence (piratebox_esp32_
    supervisor.py's cached export) and is completely unaffected by how
    many times get_diagnostics() itself
    is called. Defaults to None (matching every existing caller in
    tools/test_silly_mode.py, which predates this parameter) so this
    stays fully backward compatible - omitting it simply means
    ambient_lux is always None, the same honest "not available" value
    a Pi with no BH1750 wired would produce anyway.

    `esp32_client_module` (2026-09-07, DS18B20 probe glance page): the
    SAME already-imported `piratebox_esp32_client` reference main()
    keeps for the esp32_temp_internal HARDWARE_SIGNALS registration -
    reused here too, never a second import or a second reader. Also
    defaults to None for the same backward-compatibility reason."""
    curr_cpu_jiffies = read_cpu_jiffies()
    cpu_percent = compute_cpu_percent(prev_cpu_jiffies, curr_cpu_jiffies)

    total_kb, available_kb = read_meminfo_kb()
    ram_percent = None
    if total_kb and available_kb is not None and total_kb > 0:
        ram_percent = max(0.0, min(100.0, 100.0 * (1.0 - available_kb / total_kb)))

    free, total = read_disk_free_total()
    disk_percent = (1.0 - free / total) * 100.0 if total > 0 else None

    clients = None
    undervoltage_now = False
    time_confident = False
    if not stale and isinstance(status, dict):
        wc = status.get("wifi_clients")
        if isinstance(wc, int):
            clients = wc
        undervoltage_now = status.get("power", {}).get("undervoltage_now") is True
        ts = status.get("time_source", {})
        # Deliberately conservative: only claim confidence when NTP is
        # actually synced or a real RTC is detected - matching the
        # instruction "if time confidence permits." A device that has
        # neither still shows every other glance page; it just never
        # shows a large clock it can't vouch for.
        time_confident = (ts["clock"].get("source") not in (None, "unsynchronized") if isinstance(ts.get("clock"), dict)
                          else bool(ts.get("ntp_synchronized")) or bool(ts.get("rtc_detected")))

    # Same "None means don't claim it" discipline as time_confident
    # above - see read_current_ambient_lux()'s own docstring (shared
    # with the auto-brightness logic in main()'s tick loop, 2026-09-07).
    ambient_lux = read_current_ambient_lux(bh1750_module)

    # DS18B20 probe glance page (2026-09-07; extended 2026-09-08 to
    # also cover COMMISSIONED-but-unnamed probes) - same discipline as
    # ambient_lux above: reuses esp32_client_module's already-cached
    # get_diagnostics() (never a second serial/hardware trigger), and
    # only ever shows a currently-ok probe with a KNOWN physical
    # identity (either a real name, or a commissioned physical_index -
    # both merged into the export server-side by piratebox_esp32_
    # supervisor.py's _enrich_ds18b20_with_names()). A probe never
    # commissioned at all, or one currently failing to read, simply
    # isn't glance-worthy (matches "do not dump engineering detail onto
    # the normal OLED" and "do not turn the OLED into an endless
    # temperature slideshow" - this page's own selection WEIGHT in
    # piratebox_glance.py is unchanged regardless of how many probes are
    # eligible, so five commissioned probes get exactly the same total
    # OLED airtime one named probe used to). With more than one eligible
    # probe, which one shows rotates by wall-clock minute (stateless -
    # no new persistent counter needs threading through main()'s own
    # tick loop for this). Named probes sort first alphabetically, then
    # unnamed-but-commissioned probes by physical_index - matching the
    # exact same order the Environment web page uses, so the same probe
    # never appears to have two different identities across surfaces.
    probe_name = None
    probe_temp_c = None
    if esp32_client_module is not None:
        try:
            diag = esp32_client_module.get_diagnostics()
            ds18b20 = diag.get("sensors", {}).get("ds18b20") if diag.get("connected") and not diag.get("stale") else None
            probes = ds18b20.get("probes") if isinstance(ds18b20, dict) else None
            if isinstance(probes, dict):
                labeled = []
                for p in probes.values():
                    if not (isinstance(p, dict) and p.get("ok") and isinstance(p.get("value"), (int, float))):
                        continue
                    name = p.get("name") if isinstance(p.get("name"), str) and p.get("name") else None
                    physical_index = p.get("physical_index") if isinstance(p.get("physical_index"), int) else None
                    if name is not None:
                        label, sort_key = name, (0, name)
                    elif physical_index is not None:
                        label, sort_key = f"Probe {physical_index}", (1, physical_index)
                    else:
                        continue  # never commissioned - not glance-worthy
                    labeled.append((sort_key, label, float(p["value"])))
                labeled.sort(key=lambda item: item[0])
                if labeled:
                    _, probe_name, probe_temp_c = labeled[int(time.time() // 60) % len(labeled)]
        except Exception:  # noqa: BLE001 - a broken diagnostics call must
            probe_name = None  # never break this glance-phase-entry
            probe_temp_c = None

    # Separate from the probe block: neither may take the other down.
    climate = {}
    if esp32_client_module is not None:
        try:
            climate = esp32_client_module.current_climate(esp32_client_module.get_diagnostics()) or {}
        except Exception:  # noqa: BLE001 - same reason as above
            climate = {}

    gnss, nav = {}, {}
    if esp32_client_module is not None:
        try:
            gnss = esp32_client_module.current_gnss(esp32_client_module.get_diagnostics()) or {}
            nav = (esp32_client_module.read_gnss_private().get("fix") or {}) if gnss.get("state") == "fix" else {}
        except Exception:  # noqa: BLE001 - same reason as above
            gnss, nav = {}, {}

    trip, units = None, "metric"
    if esp32_client_module is not None and trip_module is not None:
        try:
            trip = trip_module.current(esp32_client_module.read_trips())
            units = trip_module.units(piratebox_temp_unit.read_temp_unit())
        except Exception:  # noqa: BLE001 - same reason as above
            trip = None

    metrics = {
        "trip": None if trip is None else {
            "voyage": trip["kind"] == "voyage", "paused": trip["paused"], "dist": trip["dist"],
            "distance": trip_module.distance_text(trip["dist"], units), "time": trip_module.clock_text(trip["elapsed"])},
        "gnss_state": gnss.get("state"), "gnss_dim": gnss.get("dim"), "gnss_used": gnss.get("used"),
        "gnss_in_view": gnss.get("in_view"), "gnss_lost_s": gnss.get("lost_fix_s"),
        "gnss_speed_ms": nav.get("speed_ms"), "gnss_course_deg": nav.get("course_deg"), "gnss_alt_m": nav.get("alt_m"),
        "cpu_percent": cpu_percent,
        "cpu_temp_c": read_cpu_temp_c(),
        "ram_percent": ram_percent,
        "disk_percent": disk_percent,
        "clients": clients,
        "clients_recently_changed": clients_recently_changed,
        "uptime_str": format_duration(read_uptime_seconds()),
        "time_str": time.strftime("%H:%M") if time_confident else None,
        "undervoltage_now": undervoltage_now,
        "ambient_lux": ambient_lux,
        "temp_unit": piratebox_temp_unit.read_temp_unit(),
        "probe_name": probe_name,
        "probe_temp_c": probe_temp_c,
        "climate_temp_c": climate.get("temp_c"),
        "climate_humidity_pct": climate.get("humidity_pct"),
        "climate_pressure_hpa": climate.get("pressure_hpa"),
    }
    metrics.update(ups_glance_metrics(status, stale))
    return metrics, curr_cpu_jiffies


# --- Tiny procedural icons + instrument-panel chrome (round 8) --------
# All plain Pillow primitives (ellipse/line/polygon/rectangle/arc) at
# ~10x10px - no image asset, no icon font, nothing beyond what
# draw_skull_and_crossbones already established as this project's
# pattern for "small bitmap, drawn, not loaded."

def icon_status(draw, x: int, y: int, color: str) -> None:
    """Small diamond-with-center-dot - a generic "device/at a glance"
    glyph for the Status page header."""
    draw.polygon([(x + 5, y), (x + 10, y + 5), (x + 5, y + 10), (x, y + 5)], outline=color)
    draw.ellipse((x + 4, y + 4, x + 6, y + 6), fill=color)


def icon_clock(draw, x: int, y: int, color: str) -> None:
    draw.ellipse((x, y, x + 10, y + 10), outline=color)
    cx, cy = x + 5, y + 5
    draw.line((cx, cy, cx, y + 1), fill=color)
    draw.line((cx, cy, x + 8, cy + 2), fill=color)


def icon_network(draw, x: int, y: int, color: str) -> None:
    """Small antenna/mast glyph for the Network page header."""
    draw.line((x + 4, y + 2, x + 4, y + 10), fill=color)
    draw.line((x, y + 10, x + 8, y + 10), fill=color)
    draw.arc((x - 2, y - 3, x + 10, y + 5), start=200, end=340, fill=color)


def icon_health(draw, x: int, y: int, color: str) -> None:
    """Small heartbeat/EKG zigzag for the Health page header."""
    draw.line(
        [(x, y + 6), (x + 2, y + 6), (x + 4, y), (x + 6, y + 10), (x + 8, y + 6), (x + 10, y + 6)],
        fill=color,
    )


def icon_wifi_bars(draw, x: int, y: int, active: bool) -> None:
    """Three ascending bars - filled when the AP has at least one
    associated client right now, outline (present but idle) when it
    doesn't. Binary rather than tiered by exact count: at this size a
    3-level indicator reads as noise, "someone's connected or not"
    is the one fact worth a glance."""
    for i, h in enumerate((3, 6, 9)):
        bx = x + i * 4
        top = y + (9 - h)
        if active:
            draw.rectangle((bx, top, bx + 2, y + 9), fill="white")
        else:
            draw.rectangle((bx, top, bx + 2, y + 9), outline="white")


def draw_bar(draw, x: int, y: int, w: int, h: int, frac: float) -> None:
    """A compact horizontal progress/level bar - outline box, filled
    left-to-right by frac (0..1, clamped)."""
    frac = max(0.0, min(1.0, frac))
    draw.rectangle((x, y, x + w, y + h), outline="white")
    fill_w = int((w - 2) * frac)
    if fill_w > 0:
        draw.rectangle((x + 1, y + 1, x + 1 + fill_w, y + h - 1), fill="white")


def header_bar(draw, title: str, font_small, icon_fn, alive_on: bool) -> None:
    """The shared instrument-panel title bar every serious page now
    opens with: inverted (white bar, black text/icon) for a clear
    visual break between "page identity" and "page content" below it,
    a small procedural icon, and a heartbeat dot in the top-right that
    flips every redraw tick - the "is this actually alive" indicator,
    always in the same place regardless of which page is showing."""
    draw.rectangle((0, 0, 127, 11), fill="white")
    icon_fn(draw, 2, 0, "black")
    draw.text((14, 0), title, font=font_small, fill="black")
    if alive_on:
        draw.ellipse((120, 3, 125, 8), fill="black")
    else:
        draw.ellipse((120, 3, 125, 8), outline="black")


# --- Page renderers -----------------------------------------------------
# Each function draws exactly one page into the given ImageDraw context.
# None of these touch the network, sudo, or any writable PirateBox state
# - pure read-and-render.

def render_status(draw, font, font_small, mode: str, status, stale: bool, alive_on: bool, pulse: bool) -> None:
    header_bar(draw, "PIRATEBOX", font_small, icon_status, alive_on)
    mode_label = "EMERGENCY" if mode == "emergency" else "NORMAL"
    draw.text((0, 15), f"Mode: {mode_label}", font=font, fill="white")
    draw.text((0, 27), f"SSID: {read_ssid()}", font=font, fill="white")
    has_clients = not stale and isinstance(status, dict) and (status.get("wifi_clients") or 0) > 0
    icon_wifi_bars(draw, 0, 40, has_clients)
    label = "Clients: unknown" if (stale or status is None) else f"Clients: {status.get('wifi_clients', '?')}"
    if pulse:
        # Brief inverted "pulse" the couple of redraws right after the
        # client count increases - plain operational information, NOT
        # personality-gated (unlike the separate, gated "celebration"
        # page), so it still fires in Emergency Mode or a degraded
        # state. textbbox-measured so the box fits any digit count.
        bbox = draw.textbbox((16, 40), label, font=font)
        draw.rectangle((bbox[0] - 2, bbox[1] - 1, bbox[2] + 2, bbox[3] + 1), fill="white")
        draw.text((16, 40), label, font=font, fill="black")
    else:
        draw.text((16, 40), label, font=font, fill="white")


def time_source_text(ts) -> str:
    """What keeps the clock, in at most 21 characters (docs/TIMEKEEPING.md)."""
    clock = ts.get("clock")
    if not isinstance(clock, dict):                    # older status helper
        return f"{'RTC' if ts.get('rtc_detected') else 'no-RTC'}, {'NTP-synced' if ts.get('ntp_synchronized') else 'not synced'}"
    source, since = clock.get("source"), clock.get("since_verified_s")
    rtc = clock.get("rtc") if isinstance(clock.get("rtc"), dict) else {}
    tail = " RTC bad" if rtc.get("health") in ("wrong", "poor") else ""
    if source == "holdover" and isinstance(since, (int, float)):
        m = int(since // 60)
        return "Holdover " + (f"{m}m" if m < 90 else f"{m // 60}h" if m < 2880 else f"{m // 1440}d") + (tail or ", no source")
    return {"network": "Net time", "satellite": "GNSS time", "holdover": "Holdover", "rtc": "RTC, unconfirmed"}.get(source, "TIME UNCONFIRMED") + (
        tail if source in ("network", "satellite", "rtc") and tail else ", synced" if source in ("network", "satellite") else "")


def render_time(draw, font, font_small, status, stale: bool, alive_on: bool) -> None:
    header_bar(draw, "TIME", font_small, icon_clock, alive_on)
    now = time.localtime()
    utc = time.gmtime()
    draw.text((0, 14), f"Local {time.strftime('%I:%M:%S %p', now)}", font=font, fill="white")
    draw.text((0, 26), f"UTC   {time.strftime('%H:%M:%S', utc)}", font=font, fill="white")
    draw.text((0, 38), f"Date  {time.strftime('%Y-%m-%d', now)}", font=font, fill="white")
    ts = (status or {}).get("time_source") if not stale and status else None
    if ts is None:
        draw.text((0, 51), "Source: unknown", font=font_small, fill="white")
    else:
        draw.text((0, 51), time_source_text(ts), font=font_small, fill="white")


def render_network(draw, font, font_small, status, stale: bool, alive_on: bool) -> None:
    header_bar(draw, "NETWORK", font_small, icon_network, alive_on)
    draw.text((0, 14), f"SSID: {read_ssid()}", font=font, fill="white")
    draw.text((0, 26), f"IP:   {AP_IP_ADDRESS}", font=font, fill="white")
    if stale or status is None:
        draw.text((0, 40), "Services: unknown", font=font, fill="white")
        return
    services = status.get("services", {})
    # Small filled/hollow dot per service plus its (truncated) name,
    # laid out in a fixed-width row - a glance shows which ones, not
    # just how many, are up.
    dx = 1
    for name, ok in services.items():
        if ok is True:
            draw.ellipse((dx, 41, dx + 6, 47), fill="white")
        else:
            draw.ellipse((dx, 41, dx + 6, 47), outline="white")
        draw.text((dx + 9, 38), name[:4], font=font_small, fill="white")
        dx += 32


def render_health(draw, font, font_small, status, stale: bool, alive_on: bool,
                   hardware_warning_text: str = None, temp_unit: str = "C") -> None:
    header_bar(draw, "HEALTH", font_small, icon_health, alive_on)
    draw.text((0, 14), f"Uptime: {format_duration(read_uptime_seconds())}", font=font, fill="white")
    draw.text((0, 26), "Storage:", font=font, fill="white")
    free, total = read_disk_free_total()
    used_frac = 1.0 - (free / total) if total > 0 else 0.0
    draw_bar(draw, 60, 27, 66, 8, used_frac)
    # Always genuine Celsius from read_cpu_temp_c() - converted here,
    # at the one place this value is actually rendered, exactly once.
    temp = read_cpu_temp_c()
    temp_display = piratebox_temp_unit.convert_c(temp, temp_unit)
    temp_str = f"{temp_display:.0f}{temp_unit}" if temp_display is not None else "unknown"
    emergency_s = read_emergency_runtime_seconds()
    draw.text((0, 38), f"CPU: {temp_str}  Emerg: {format_duration(emergency_s)}", font=font, fill="white")
    # Warning box - conditional, one line, only when there's something
    # to say. Only ONE line fits this space, so priority order matters
    # when more than one condition is active at once: the chronic,
    # long-established Pi undervoltage condition keeps its exact
    # existing precedent (drawn first, unchanged wording/position) -
    # a newer hardware-supervisor/sensor condition (2026-09-08) never
    # visually displaces it, only fills the box when undervoltage isn't
    # also happening right now. Boxed (round 8) for higher visual
    # salience than plain text - a warning should look different from
    # routine information, not just say so in words.
    undervoltage = not stale and isinstance(status, dict) and status.get("power", {}).get("undervoltage_now") is True
    if undervoltage:
        draw.rectangle((0, 50, 127, 62), outline="white")
        draw.text((3, 52), "! POWER: UNDERVOLTAGE", font=font_small, fill="white")
    elif hardware_warning_text is not None:
        draw.rectangle((0, 50, 127, 62), outline="white")
        draw.text((3, 52), f"! {hardware_warning_text}", font=font_small, fill="white")
    else:
        # UPS HAT (D) (2026-12-03): the otherwise-empty warning slot
        # carries a plain, unboxed battery line - information, so it
        # never looks like a warning, and any real warning (including
        # a debounced battery LOW/CRITICAL via the same hardware-
        # warning channel above) always takes the slot instead.
        ups_line = format_ups_line(status, stale)
        if ups_line is not None:
            draw.text((3, 52), ups_line, font=font_small, fill="white")


def render_mode_transition(draw, font_big, new_mode: str) -> None:
    """A brief, full-screen, inverted banner shown exactly once at the
    moment this daemon observes the mode actually change - NOT
    personality-gated (mode is serious operational information, so this
    shows in Emergency Mode and under a degraded condition too, unlike
    the gated "celebration"/"personality" frames)."""
    draw.rectangle((0, 0, 127, 63), fill="white")
    label = "EMERGENCY MODE" if new_mode == "emergency" else "NORMAL MODE"
    sub = "ACTIVATED" if new_mode == "emergency" else "RESTORED"
    draw.text((6, 16), label, font=font_big, fill="black")
    draw.text((6, 36), sub, font=font_big, fill="black")


def render_status_check_banner(draw, font_big) -> None:
    """A brief, one-shot, full-frame banner shown exactly once, the
    tick a short-press status-check request is first noticed - not on
    every tick it stays active (see main()'s own edge-detection). This
    is the one visual acknowledgment reserved for the deliberate, on-
    demand button press specifically - the same phase change happening
    automatically as part of the ordinary personality/status cadence
    (see SILLY_CADENCE_* above) does NOT get this banner, so it doesn't
    become repetitive noise every 30-45 seconds forever."""
    draw.rectangle((0, 0, 127, 63), fill="white")
    draw.text((6, 24), "STATUS CHECK", font=font_big, fill="black")


def render_silly_toggle_banner(draw, font, font_big, new_state: bool) -> None:
    """A brief, one-shot confirmation shown exactly once, the tick a
    double tap is first noticed (see main()'s own edge-detection via
    read_silly_toggle_edge()) - never based on this function's own
    guess at state; the caller reads the real current value from
    SILLY_FILE and passes it in. Reuses the existing skull-and-
    crossbones flourish icon (draw_skull_and_crossbones) for a little
    charm rather than a plain text-only banner, per instruction -
    still just the one existing drawing primitive, no new asset."""
    draw.rectangle((0, 0, 127, 63), fill="white")
    draw_skull_and_crossbones(draw, 4, 18, color="black", bg="white")
    draw.text((44, 16), "SILLY MODE", font=font, fill="black")
    draw.text((44, 34), "ON" if new_state else "OFF", font=font_big, fill="black")


def compute_hardware_warning_text(esp32_diag: dict, commissioned_roms=()) -> str:
    """Pure classification, reusing piratebox_hardware_health.py's
    shared vocabulary (2026-09-08, hardware-awareness phase) - the OLED
    equivalent of the admin capability table's ESP32/DS18B20 rows.
    Returns a short (<=20 char, fits the existing warning-box width)
    all-caps message when the ESP32 supervisor link or the DS18B20 bus
    is DEGRADED/UNAVAILABLE, or None when everything is fine, not
    enough information exists yet (UNKNOWN), or the capability was
    never installed (NOT_INSTALLED - never a fault). Deliberately never
    fires for a single missed heartbeat that resolves before this
    daemon's next glance-phase read - `esp32_diag` is only re-read once
    per glance-phase-entry, same cadence as every other reading
    build_glance_metrics() already uses, so this can't flap faster than
    that.

    KNOWN MINOR EDGE CASE: right after this daemon starts (e.g. at Pi
    boot, before the ESP32 supervisor completes its first handshake),
    a fresh-but-not-yet-connected export can briefly classify as
    UNAVAILABLE rather than UNKNOWN, showing this warning for a few
    seconds until the link comes up. Self-correcting, and judged not
    worth a second persistent "have we ever connected this run" flag
    threaded through main() just to suppress a few seconds of an
    honest (if slightly premature) warning at boot."""
    esp32_state = piratebox_hardware_health.classify_esp32_supervisor(esp32_diag)
    if esp32_state in ("DEGRADED", "UNAVAILABLE"):
        return "ESP32 SUPERVISOR"
    if esp32_state != "AVAILABLE":
        return None  # UNKNOWN/NOT_INSTALLED - nothing to warn about
    bus = piratebox_hardware_health.classify_ds18b20_bus(esp32_diag, commissioned_roms)
    if bus["state"] == "UNAVAILABLE" and not bus["seen_since_boot"]:
        # No probe has answered since the ESP32 started: the harness was
        # already unplugged, normally on purpose. The web pages list every
        # probe as disconnected; a standing alarm here would only hide
        # everything else. Losing probes while running still warns.
        return None
    if bus["state"] in ("DEGRADED", "UNAVAILABLE"):
        return "SENSOR BUS"
    return None


def _ups_block(status, stale: bool):
    """status.json's "ups" block (piratebox_ups.py, 2026-12-03), or None
    if stale/absent - absent means the helper isn't installed, which
    must leave every page exactly as it was before UPS support."""
    if stale or not isinstance(status, dict):
        return None
    ups = status.get("ups")
    return ups if isinstance(ups, dict) else None


def compute_ups_warning_text(status, stale: bool) -> str:
    """<=20-char warning for the existing hardware-warning channel, or
    None. Only piratebox_ups.py's DEBOUNCED alert level ever produces
    one, so a momentary voltage sag can't flash a battery warning.
    Running on battery by itself is information, not a warning - it's
    shown on the Health page line and the glance page instead."""
    ups = _ups_block(status, stale)
    # Low-battery graceful shutdown (2026-12-03, POWER-UPS-DESIGN.md
    # §13) outranks the battery warnings: it's what's about to happen.
    # Dry-run states never show here - nothing is really shutting down.
    auto = (ups.get("autoshutdown") or {}) if ups else {}
    if isinstance(auto, dict) and not auto.get("dry_run") and auto.get("mode") == "enabled":
        if auto.get("state") == "triggered":
            return "SHUTTING DOWN"
        if auto.get("state") == "pending":
            return "LOW BATT: SHUTDOWN"
    if isinstance(auto, dict) and auto.get("state") == "triggered" and auto.get("trigger_kind") == "test":
        return "SHUTTING DOWN"
    level = (ups.get("alert") or {}).get("level") if ups else None
    if level == "critical":
        return "BATTERY CRITICAL"
    if level == "low":
        return "BATTERY LOW"
    return None


def format_ups_line(status, stale: bool) -> str:
    """One <=21-char Health-page line, e.g. "UPS 3.91V ~78% ON BAT".
    "~" marks the percentage as an estimate. None when no UPS block
    exists at all (page unchanged); "UPS: NO DATA" when the helper is
    installed but the battery monitor isn't answering - honest, never
    a stale or invented number."""
    ups = _ups_block(status, stale)
    if ups is None:
        return None
    voltage = (ups.get("measured") or {}).get("battery_voltage_v")
    if ups.get("monitor") not in ("AVAILABLE", "DEGRADED") or not isinstance(voltage, (int, float)):
        return "UPS: NO DATA"
    pct = (ups.get("estimated") or {}).get("percent")
    tag = {"charging": "CHG", "idle": "EXT", "discharging": "ON BAT"}.get((ups.get("inferred") or {}).get("flow"))
    text = f"UPS {voltage:.2f}V"
    if isinstance(pct, int):
        text += f" ~{pct}%"
    if tag:
        text += f" {tag}"
    return text


def ups_glance_metrics(status, stale: bool) -> dict:
    """The three ups_* keys piratebox_glance.py's "battery" page reads."""
    ups = _ups_block(status, stale)
    pct = (ups.get("estimated") or {}).get("percent") if ups else None
    voltage = (ups.get("measured") or {}).get("battery_voltage_v") if ups else None
    if not isinstance(pct, int) or not isinstance(voltage, (int, float)):
        return {"ups_percent": None, "ups_on_battery": False, "ups_alert": None, "ups_runtime_short": None}
    return {
        "ups_percent": pct,
        "ups_on_battery": (ups.get("inferred") or {}).get("power_source") == "battery",
        "ups_alert": (ups.get("alert") or {}).get("level"),
        "ups_runtime_short": ups_runtime_short(ups),
    }


def ups_runtime_short(ups) -> str:
    """'3-4.5H' / '<1H' from the published runtime RANGE (2026-12-05), or
    None. Never a single number - the estimate is from one discharge."""
    rr = (ups.get("estimated") or {}).get("runtime_range_hours") if isinstance(ups, dict) else None
    if not (isinstance(rr, list) and len(rr) == 2 and all(isinstance(x, (int, float)) for x in rr) and 0 <= rr[0] < rr[1] <= 48):
        return None
    if rr[1] <= 1.0:
        return "<1H"
    f = lambda x: ("%.1f" % x).rstrip("0").rstrip(".")
    return f"{f(rr[0])}-{f(rr[1])}H"


def compute_display_tier(mode: str, status, stale: bool, hardware_warning_text: str = None) -> str:
    """The mandatory priority gate: Emergency > required operational
    warning > Silly Mode > normal cosmetic personality (see the "SILLY
    MODE" header note for the full rationale). Returns exactly one of
    "emergency" / "fault" / "warning" / "ok". Checked fresh every tick,
    never cached, so a condition that appears while Silly Mode is
    showing takes effect on the very next redraw - the same discipline
    the old personality_allowed() already used, now with an explicit,
    named middle tier instead of one all-or-nothing boolean.

    "emergency" and "fault" both mean Silly Mode must not run at all
    this tick (checked identically by callers) - kept as two distinct
    names rather than collapsing them because they're diagnostically
    different (a real Emergency Mode toggle vs. a data/service
    problem), even though today's display behavior for both is the
    same fall-through to the serious rotation."""
    if mode == "emergency":
        return "emergency"
    if stale or not isinstance(status, dict):
        return "fault"
    services = status.get("services", {})
    if any(v is not True for v in services.values()):
        return "fault"
    if status.get("power", {}).get("undervoltage_now") is True:
        return "warning"
    if hardware_warning_text is not None:
        return "warning"
    return "ok"


def compute_silly_expression(tick: int, has_clients: bool, ssh_active: bool, forced: str = None) -> str:
    """Pure, deterministic "what face shows this tick" function - the
    only inputs are already-computed booleans/counters, no I/O, so this
    is directly unit-testable without a display or real status data.
    `forced` (an event-driven one-shot: excited/surprised/confused/
    waking/sleeping, decided by main()'s own stateful bookkeeping)
    always wins when set. Otherwise: the occasional pirate-flourish beat
    wins next (rarest), then the SSH-watch beat (only when someone's
    actually connected), then plain ambient cycling keyed off whether
    anyone's associated right now."""
    if forced is not None:
        return forced
    if tick % SILLY_FLOURISH_EVERY_TICKS == 0:
        return "pirate_flourish"
    if ssh_active and tick % SILLY_SSH_WATCH_EVERY_TICKS == 0:
        return "ssh_watch"
    cycle = AMBIENT_WITH_CLIENTS if has_clients else AMBIENT_NO_CLIENTS
    return cycle[tick % len(cycle)]


_SILLY_CADENCE_ORDER = ("personality", "glance", "status")
_SILLY_CADENCE_DURATIONS = {
    "personality": SILLY_CADENCE_PERSONALITY_SECONDS,
    "glance": SILLY_CADENCE_GLANCE_SECONDS,
    "status": SILLY_CADENCE_STATUS_SECONDS,
}


def advance_silly_cadence(phase: str, seconds_remaining: float, refresh_seconds: float):
    """Pure state-machine step for the personality-vs-glance-vs-status
    cadence (see the "PERSONALITY-VS-STATUS CADENCE" header note) -
    decrements the phase clock by one tick's worth of real time and
    advances to the NEXT phase in `_SILLY_CADENCE_ORDER` exactly when
    it elapses, resetting to that phase's own duration. Extended
    2026-09-04 (Distance/Glance Display) from a 2-phase toggle
    (personality<->status) to this 3-phase rotation - existing callers
    are unaffected (same signature, same return shape), but the actual
    SEQUENCE changed: a phase now always advances to the next entry in
    `_SILLY_CADENCE_ORDER`, wrapping around, rather than simply
    flipping between two names. No I/O, no reference to `main()`'s
    other state - directly unit-testable by calling it in a loop and
    asserting the resulting phase sequence/timing. Callers are
    responsible for only calling this once per tick, and only while
    this cadence is actually driving the display (see main()'s own
    "pauses rather than drifts" comment)."""
    seconds_remaining -= refresh_seconds
    if seconds_remaining <= 0:
        idx = _SILLY_CADENCE_ORDER.index(phase)
        phase = _SILLY_CADENCE_ORDER[(idx + 1) % len(_SILLY_CADENCE_ORDER)]
        seconds_remaining = _SILLY_CADENCE_DURATIONS[phase]
    return phase, seconds_remaining


# While asleep (2026-12-16) the face still turns over a useful page now and
# then: clock, battery, status, one every ~80 s, about a tenth of the time.
SLEEP_CYCLE = (("sleep", 72.0), ("time", 8.0), ("sleep", 72.0), ("battery", 8.0), ("sleep", 72.0), ("status", 8.0))


def advance_sleep_cadence(index: int, seconds_remaining: float, refresh_seconds: float):
    """Pure step through SLEEP_CYCLE, same contract as advance_silly_cadence()."""
    seconds_remaining -= refresh_seconds
    if seconds_remaining <= 0:
        index = (index + 1) % len(SLEEP_CYCLE)
        seconds_remaining = SLEEP_CYCLE[index][1]
    return index, seconds_remaining


REUNION_IDLE_SECONDS = 48 * 3600.0


def choose_silly_event(previous_clients, current_clients, woke: bool, idle_ended: float):
    """Which one-shot reaction this tick deserves, or None. Waking wins over
    a same-tick arrival, except that a visitor after two silent days is
    greeted as a visitor (that arrival always also wakes the face, so the
    greeting could otherwise never happen)."""
    event = None
    if current_clients is not None and previous_clients is not None:
        if current_clients > previous_clients:
            event = "excited" if previous_clients == 0 else "surprised"
        elif current_clients == 0 and previous_clients > 0:
            event = "confused"
    if woke and not (event == "excited" and idle_ended >= REUNION_IDLE_SECONDS):
        return "waking"
    return event


_OFFLINE_GLANCE_ORDER = ("rotation", "glance")
_OFFLINE_GLANCE_DURATIONS = {
    "rotation": OFFLINE_GLANCE_ROTATION_SECONDS,
    "glance": OFFLINE_GLANCE_SECONDS,
}


def advance_offline_glance_cadence(phase: str, seconds_remaining: float, refresh_seconds: float):
    """The Silly-Mode-OFF counterpart to advance_silly_cadence() above -
    a separate, simpler two-phase cycle (plain serious rotation
    <-> one glance page) rather than reusing the 3-phase Silly cadence
    with "personality" simply skipped: the Silly-on cadence also has to
    respect sleep/one-shot-hold/pending-reveal interruptions that don't
    exist at all when Silly is off, so forcing one mechanism to serve
    both contexts would mean either a false shared dependency or extra
    conditionals here just to ignore state that's irrelevant in this
    context - a second small, independently-testable pure function was
    the cleaner choice. Same shape/contract as advance_silly_cadence()
    otherwise: pure, decrements by one tick's worth of real time,
    advances to the next phase and resets its duration when the clock
    elapses. Callers only advance this while Silly Mode is actually
    off AND no higher-priority override (Emergency/fault/mode-
    transition/status-check/preview) is active - see main()'s own
    `not silly_enabled` branch."""
    seconds_remaining -= refresh_seconds
    if seconds_remaining <= 0:
        idx = _OFFLINE_GLANCE_ORDER.index(phase)
        phase = _OFFLINE_GLANCE_ORDER[(idx + 1) % len(_OFFLINE_GLANCE_ORDER)]
        seconds_remaining = _OFFLINE_GLANCE_DURATIONS[phase]
    return phase, seconds_remaining


# --- Silly Mode face rendering ------------------------------------------
# The actual drawing primitives and data tables (EXPRESSIONS, ANIMATIONS,
# SCENES, draw_face/draw_scene/draw_zzz/draw_pirate_flourish/draw_skull_
# and_crossbones, plus the personality-mannerism bias_ambient_expression())
# moved out to piratebox_expressions.py in the "Expression Engine v2"
# round (2026-09-04) - imported at the top of this file, see that
# module's own header for the full rationale ("do not let this file
# become an enormous pile of expression-specific conditionals"). This
# daemon now only ever decides WHEN to show something (main()'s
# priority chain, unchanged in shape) and hands off a render-spec dict
# to render_silly() below, which is now a thin dispatcher over
# piratebox_expressions's own functions - it no longer contains any
# per-expression drawing logic itself. Every imported name (EXPRESSIONS,
# draw_skull_and_crossbones, etc.) stays reachable as `piratebox_oled_
# daemon.<name>` exactly as before, so no existing test needed to
# change for this move alone.


def render_silly(draw, font, font_small, render: dict, tier: str, alive_on: bool) -> None:
    """Renders exactly one Silly Mode frame from a render-spec dict:
    `{"expression": <EXPRESSIONS key>}` for a face (optionally
    overriding its default decoration or adding a quip line), or
    `{"scene": <name>}` for a legendary/secret set-piece (see
    draw_scene()). `tier` is "ok" or "warning" only (callers never reach
    this with "emergency"/"fault" - see compute_display_tier()) -
    "warning" draws the small persistent badge unconditionally,
    regardless of what else is showing, per the mandatory priority
    design (the warning must stay unmistakable, not just possible to
    stumble across)."""
    expression = render.get("expression")
    scene = render.get("scene")
    quip = render.get("quip")

    if expression == "pirate_flourish":
        draw_pirate_flourish(draw, font, font_small, quip or "")
    elif scene is not None:
        draw_scene(draw, font, font_small, scene)
        if quip:
            draw.text((0, 54), quip, font=font_small, fill="white")
    elif expression is not None:
        eyes, brows, mouth, default_decoration = EXPRESSIONS[expression]
        draw_face(draw, eyes, brows, mouth, render.get("decoration", default_decoration))
        if expression == "sleeping":
            draw_zzz(draw, font_small, 0 if alive_on else 1)
        if quip:
            draw.text((0, 54), quip, font=font_small, fill="white")

    # Small always-on heartbeat dot, top-right - same "proof the loop is
    # alive" convention every serious page's header_bar already uses.
    if alive_on:
        draw.ellipse((120, 2, 125, 7), fill="white")
    else:
        draw.ellipse((120, 2, 125, 7), outline="white")

    # The mandatory persistent warning badge - drawn last so nothing
    # else can ever cover it, small and fixed in the top-left corner,
    # every single Silly frame, whenever tier == "warning".
    if tier == "warning":
        draw.rectangle((1, 1, 11, 11), outline="white")
        draw.text((4, 1), "!", font=font_small, fill="white")


def render_level_up(draw, font, font_small, font_big, level: int, title: str) -> None:
    """A brief, one-shot, full-frame celebration - not personality-
    gated any differently than the rest of Silly Mode (callers only
    reach this from the same ok/warning-tier, Silly-enabled branch), but
    visually distinct (inverted, like the existing mode-transition
    banner) since a level-up is a bigger deal than an ambient face. The
    title is drawn at font_small (verified by tools/test_progression.py
    to fit every real title) - level-up is rare enough that legibility
    matters more than a bigger font here."""
    draw.rectangle((0, 0, 127, 63), fill="white")
    draw_skull_and_crossbones(draw, 4, 4)
    draw.text((40, 10), "LEVEL UP!", font=font_big, fill="black")
    draw.text((40, 30), f"Level {level}", font=font, fill="black")
    draw.text((0, 48), title, font=font_small, fill="black")


def render_achievement(draw, font, font_small, name: str, heading: str = "ACHIEVEMENT") -> None:
    """A brief one-shot achievement banner - boxed, not inverted (kept
    visually distinct from the rarer/bigger level-up banner above). The
    name is drawn full-width at font_small so even the longest
    achievement title (verified by tools/test_progression.py) fits
    without clipping."""
    draw.rectangle((2, 2, 125, 61), outline="white")
    draw.text((8, 6), heading, font=font_small, fill="white")
    draw_skull_and_crossbones(draw, 6, 18)
    draw.text((2, 48), name, font=font_small, fill="white")


PAGE_ORDER = ["status", "time", "network", "health"]


def page_rotation(fs_view, cert_view=None) -> list:
    """The serious rotation, plus a FieldSync page whenever FieldSync is
    installed and running (it is information, not a warning, so it rotates
    in every tier, including Emergency), plus the admin-certificate
    fingerprint page only while HTTPS admin enrollment is open."""
    pages = PAGE_ORDER + ["fieldsync"] if fs_view else list(PAGE_ORDER)
    return pages + ["admin_cert"] if cert_view else pages


def render_admin_cert(draw, font, font_small, v: dict, alive_on: bool) -> None:
    header_bar(draw, "ADMIN CERT", font_small, icon_network, alive_on)
    if not v:
        draw.text((0, 20), "Not installed", font=font, fill="white")
        return
    draw.text((0, 13), "CA SHA-256:", font=font_small, fill="white")
    for i, line in enumerate(v.get("lines", [])[:4]):
        draw.text((0, 22 + 10 * i), str(line)[:21], font=font_small, fill="white")


def render_fieldsync(draw, font, font_small, v: dict, alive_on: bool) -> None:
    header_bar(draw, "FIELDSYNC", font_small, icon_network, alive_on)
    if not v:
        draw.text((0, 20), "FieldSync not running", font=font, fill="white")
        return
    draw.text((0, 14), str(v.get("title", ""))[:21], font=font, fill="white")
    draw.text((0, 26), str(v.get("line1", ""))[:21], font=font, fill="white")
    if v.get("progress") is not None:
        draw_bar(draw, 0, 40, 127, 8, float(v["progress"]))
    line2 = str(v.get("line2", ""))[:21]
    if v.get("busy"):
        # Inverted so "keep plugged in" can't be missed at a glance.
        bbox = draw.textbbox((0, 52), line2, font=font_small)
        draw.rectangle((bbox[0], bbox[1] - 1, bbox[2] + 2, bbox[3] + 1), fill="white")
        draw.text((1, 52), line2, font=font_small, fill="black")
    else:
        draw.text((0, 52 if v.get("progress") is not None else 40), line2, font=font_small if v.get("progress") is not None else font, fill="white")


def build_frame(
    device, page: str, font, font_small, font_big, status, stale: bool, mode: str,
    alive_on: bool = True, pulse: bool = False, extra=None, hardware_warning_text: str = None,
    temp_unit: str = "C",
):
    """Renders exactly one page into a standalone PIL Image (device's
    own mode/size) and returns it, WITHOUT writing it to the display.
    Separated from actually displaying (see display_frame() below) so
    main() can hold onto the previous frame and the newly-built one at
    the same time - needed for the brief slide transition between
    pages, which needs both images to composite intermediate frames
    from. Building the image is pure/side-effect-free (safe to unit
    test, and safe to call even when device is only used for its
    .mode/.size, never actually written to)."""
    img = Image.new(device.mode, device.size)
    draw = ImageDraw.Draw(img)
    if page == "status":
        render_status(draw, font, font_small, mode, status, stale, alive_on, pulse)
    elif page == "time":
        render_time(draw, font, font_small, status, stale, alive_on)
    elif page == "network":
        render_network(draw, font, font_small, status, stale, alive_on)
    elif page == "health":
        render_health(draw, font, font_small, status, stale, alive_on, hardware_warning_text, temp_unit)
    elif page == "fieldsync":
        render_fieldsync(draw, font, font_small, (extra or {}).get("view"), alive_on)
    elif page == "admin_cert":
        render_admin_cert(draw, font, font_small, (extra or {}).get("view"), alive_on)
    elif page == "silly":
        render_silly(draw, font, font_small, extra["render"], extra["tier"], alive_on)
    elif page == "level_up":
        render_level_up(draw, font, font_small, font_big, extra["level"], extra["title"])
    elif page == "achievement":
        render_achievement(draw, font, font_small, extra["name"], extra.get("heading", "ACHIEVEMENT"))
    elif page == "mode_transition":
        render_mode_transition(draw, font_big, extra["new_mode"])
    elif page == "status_check_banner":
        render_status_check_banner(draw, font_big)
    elif page == "panel":
        piratebox_oled_panel.render(draw, font, font_small, extra)
    elif page == "silly_toggle_banner":
        render_silly_toggle_banner(draw, font, font_big, extra["new_state"])
    elif page == "glance":
        render_glance_page(
            draw, extra["label_fonts"], extra["font_cpu_label"],
            extra["font_medium"], extra["font_big"],
            extra["page_id"], extra["metrics"],
        )
    return img


def write_silly_switch(on: bool) -> bool:
    """The touch panel's Silly Mode entry: the same one switch the button and
    `piratebox-silly` use."""
    try:
        with open(SILLY_FILE, "r+") as f:
            f.write("on\n" if on else "off\n")
            f.truncate()
        return True
    except OSError as exc:
        log.warning("Could not switch Silly Mode (%s).", exc)
        return False


def open_panel(stopping):
    """The touch panel's socket, or None: everything below works without it."""
    if piratebox_oled_panel is None:
        return None
    try:
        panel = piratebox_oled_panel.Panel(piratebox_touch.Inbox(piratebox_oled_panel.SOCKET))
    except OSError as exc:
        log.warning("No touch panel replies on the OLED (%s).", exc)
        return None
    for sig in (signal.SIGTERM, signal.SIGINT):      # a signal ends the panel's wait too
        before = signal.getsignal(sig)
        signal.signal(sig, lambda n, f, before=before: (before(n, f), panel.inbox.wake()))
    return panel


def display_frame(device, new_img, old_img=None, transition: bool = False) -> None:
    """Writes new_img to the real display. If transition is True and a
    previous frame (old_img) exists, plays a brief (~150ms, four extra
    device.display() writes) horizontal wipe first - the only recurring
    motion this daemon has, reserved for an actual page change in the
    normal rotation (see main()'s own transition_wipe flag). Every
    other call path (one-shot frames, same-page refreshes, the very
    first frame after startup/reconnect) just writes new_img directly,
    identical to how this daemon always displayed a frame before round
    8's transition was added."""
    if transition and old_img is not None:
        w, h = device.size
        steps = 4
        for i in range(1, steps + 1):
            offset = int(w * i / steps)
            frame = Image.new(device.mode, (w, h))
            frame.paste(old_img.crop((offset, 0, w, h)), (0, 0))
            frame.paste(new_img.crop((0, 0, offset, h)), (w - offset, 0))
            device.display(frame)
            time.sleep(0.04)
    device.display(new_img)


def play_animation_burst(device, anim_id: str, tier: str, quip, font, font_small, font_big, mode: str):
    """Multi-frame animation, Expression Engine v2 (2026-09-04). Flashes
    a short (well under 1 second - each ANIMATIONS entry's own
    frame_gap_s times its own frame count, see piratebox_expressions.py)
    sequence of already-resolved single-frame Silly renders directly to
    the display, bypassing the normal 3s-per-tick redraw pacing - the
    SAME technique display_frame()'s own transition wipe already uses
    (a handful of extra device.display() calls with a short time.sleep()
    between), just repurposed for a snappy reaction instead of a page-
    to-page wipe, and reusing ONE proven pattern rather than inventing a
    second animation mechanism. This is a deliberately conservative way
    to get real sub-3s animation without changing this daemon's overall
    REFRESH_SECONDS or turning main() into a high-frequency redraw loop
    (see piratebox_expressions.py's own ANIMATIONS docstring) - only
    ever called from the ok/warning-tier, Silly-Mode-on branch of
    main()'s priority chain, which Emergency/fault/mode-transition
    already always pre-empt, so a burst can never delay a serious page.

    Returns (final_render_dict, hold_ticks) so the caller can fold the
    animation's own settle frame into the exact same hold/countdown
    bookkeeping (`silly_hold_render`/`silly_hold_remaining`) a plain,
    non-animated one-shot reaction already used before this round -
    callers never need their own separate "an animation is playing"
    state. Returns (None, None) for an unknown anim id (fail-safe,
    matching every other unknown-key lookup in this daemon) - the
    caller falls back to its own default render in that case."""
    frame_specs, frame_gap_s, hold_ticks = resolve_animation_frames(anim_id, tier, quip=quip)
    if frame_specs is None:
        return None, None
    for spec in frame_specs:
        try:
            img = build_frame(device, "silly", font, font_small, font_big, None, False, mode, extra=spec)
            device.display(img)
        except Exception:
            # A real display failure mid-burst - let the caller's own
            # end-of-tick try/except (which still runs right after this
            # returns) discover and handle "lost contact with the OLED"
            # exactly as it always does; this just stops flashing more
            # frames into a display that's no longer responding.
            break
        time.sleep(frame_gap_s)
    return frame_specs[-1]["render"], hold_ticks


def flair_view(status, stale, mode, pulse, warning, temp_unit, facts):
    """What the pictured pages (piratebox_oled_pages.py) may show: the figures
    of the plain pages above, from the same functions. Read once per tick; only
    the clock is read for every picture. -> view(page, extra)"""
    base = {}

    def view(page, extra=None):
        if not base:
            fresh = not stale and isinstance(status, dict)
            free, total = read_disk_free_total()
            temp = piratebox_temp_unit.convert_c(read_cpu_temp_c(), temp_unit)
            ts = status.get("time_source") if fresh else None
            low = fresh and (status.get("power") or {}).get("undervoltage_now") is True
            base.update(
                mode=mode, ssid=read_ssid(), clients=status.get("wifi_clients") if fresh else None, pulse=pulse,
                clock_source="Source: unknown" if ts is None else time_source_text(ts), ip=AP_IP_ADDRESS,
                services=(status.get("services") or {}) if fresh else None, uptime=format_duration(read_uptime_seconds()),
                disk_used=1.0 - free / total if total > 0 else 0.0, cpu_text="unknown" if temp is None else f"{temp:.0f}{temp_unit}",
                emergency=format_duration(read_emergency_runtime_seconds()), warning="POWER: UNDERVOLTAGE" if low else warning,
                ups_line=format_ups_line(status, stale), moon=facts.get("moon"), flow=facts.get("flow"),
                sun={k: facts.get(k) for k in ("sunrise", "sunset")})
        now = time.time()
        return base | {"now": now, "local": time.localtime(now), "utc": time.gmtime(now)} | ((extra or {}).get("metrics") or {})
    return view


def load_fonts():
    """Three sizes of the same face - not a new dependency, just three
    ImageFont objects from the font already used everywhere. 11pt for
    normal body text (unchanged from before round 8), 9pt for one-line
    secondary detail (the time-source line, service-name labels), 14pt
    for the rare, brief mode-transition banner where bigger is the
    point. All three fail together to PIL's built-in bitmap font if the
    TTF is missing, so a missing font file degrades the display, it
    never crashes the daemon."""
    try:
        return (
            ImageFont.truetype(FONT_PATH, 11),
            ImageFont.truetype(FONT_PATH, 9),
            ImageFont.truetype(FONT_PATH, 14),
        )
    except OSError:
        log.warning("Could not load %s, falling back to PIL default bitmap font.", FONT_PATH)
        default = ImageFont.load_default()
        return default, default, default


def load_glance_fonts():
    """Fonts for the Distance/Glance Display (2026-09-04) - kept as a
    SEPARATE function rather than widening load_fonts()'s own return
    tuple, since that tuple's exact 3-item shape (`font, font_small,
    font_big = load_fonts()`) is already unpacked positionally in a
    couple dozen places across this file and every test that loads it
    - changing its arity would be a needless, wide-blast-radius risk
    for what is really an unrelated, additive need.

    Returns (label_fonts, font_cpu_label, font_medium, font_big):
      - `label_fonts`: a 3-tuple of pre-loaded sizes matching
        piratebox_glance.LABEL_FONT_SIZES (biggest first) - that
        module picks the largest of these that actually fits a given
        label's measured width (see its own _fit_label_font()), fixing
        a real physical-validation finding (2026-09-04): the original
        single small (9pt) label size was unreadable at the same
        distance the big numeric value below it read fine at.
      - `font_cpu_label`: the CPU page's own dedicated, smaller label
        size - that page stacks two values instead of one, so it has
        less vertical room than the single-value pages label_fonts
        serves; see piratebox_glance.py's own render_glance_page() note.
      - `font_medium` (22pt): a page with two stacked values (CPU's
        percent-and-temperature) or a longer single value (uptime).
      - `font_big` (32pt): a page with exactly one short value, filling
        as much of the 128x64 canvas as legibly possible.
    Value sizes/positions are UNCHANGED from before the label-size fix,
    per instruction to leave already-validated numeric readability
    alone - only the label side of load_glance_fonts() grew. Same
    fail-safe fallback as load_fonts() - a missing TTF degrades to
    PIL's bitmap default for every size, never a crash."""
    try:
        label_fonts = tuple(ImageFont.truetype(FONT_PATH, size) for size in LABEL_FONT_SIZES)
        return (
            label_fonts,
            ImageFont.truetype(FONT_PATH, 20),
            ImageFont.truetype(FONT_PATH, 22),
            ImageFont.truetype(FONT_PATH, 32),
        )
    except OSError:
        log.warning("Could not load %s for glance fonts, falling back to PIL default bitmap font.", FONT_PATH)
        default = ImageFont.load_default()
        return (default, default, default), default, default, default


def init_device():
    """One attempt to bring up the display. Returns the device on
    success, None on any failure - callers loop on this, they never
    treat a None here as fatal."""
    try:
        serial = i2c(port=I2C_PORT, address=I2C_ADDRESS)
        return ssd1306(serial, width=128, height=64)
    except Exception as exc:
        log.warning("OLED not available (%s) - will keep retrying every %.0fs.", exc, RETRY_SECONDS)
        return None


def main() -> int:
    stopping = threading.Event()     # wait() on it returns at once on a signal

    def handle_term(signum, frame):
        log.info("Stopping (signal %d).", signum)
        stopping.set()

    signal.signal(signal.SIGTERM, handle_term)
    signal.signal(signal.SIGINT, handle_term)

    font, font_small, font_big = load_fonts()
    log.info(
        "Started. I2C bus %d address 0x%02X, %.0fs refresh, %.0fs/page "
        "(auto-rotating - no cycle button wired yet), %d-page cycle. "
        "Silly Mode: user-toggled via %s, remembered across reboots, always "
        "suppressed in Emergency Mode or any fault (missing/stale "
        "status, any Core service down) - see compute_display_tier(). "
        "Cadence: ~%.0fs personality / ~%.0fs glance / ~%.0fs status "
        "interlude (Silly on); ~%.0fs rotation / ~%.0fs glance (Silly off). "
        "Short-press status-check override: %s, ~%.0fs window. "
        "%d glance page(s) registered.",
        I2C_PORT, I2C_ADDRESS, REFRESH_SECONDS, PAGE_SECONDS, len(PAGE_ORDER),
        SILLY_FILE, SILLY_CADENCE_PERSONALITY_SECONDS, SILLY_CADENCE_GLANCE_SECONDS,
        SILLY_CADENCE_STATUS_SECONDS, OFFLINE_GLANCE_ROTATION_SECONDS, OFFLINE_GLANCE_SECONDS,
        STATUS_CHECK_REQUEST_FILE, STATUS_CHECK_WINDOW_SECONDS, len(GLANCE_PAGES),
    )

    page_index = 0
    fs_tracker = piratebox_fieldsync_oled.EventTracker() if piratebox_fieldsync_oled is not None else None
    seconds_on_current_page = 0.0
    device = None
    last_image = None  # previous displayed frame, for the slide transition
    tick = 0            # increments every redraw; drives the heartbeat dot
    # Auto-brightness (2026-09-07) - starts at full brightness (the same
    # safe default compute_target_contrast(None) itself would pick), so
    # a fresh daemon start is never dim before its first real ambient
    # reading arrives.
    oled_contrast = OLED_MAX_CONTRAST

    # Always-on, never Silly-gated - a client-count pulse and a mode-
    # change banner are both plain operational information, not
    # personality, so they must keep working under any tier.
    last_seen_clients_for_pulse = None
    pulse_ticks_remaining = 0
    last_mode_seen = None

    # Silly Mode bookkeeping - plain in-memory state, never written to
    # disk (see the header note above); resets on every restart. Idle/
    # sleep tracking is computed every tick regardless of Silly Mode's
    # own on/off toggle now, because Progression (below) needs it too -
    # "is the device idle" is a fact about the device, not about
    # whether its cosmetic display happens to be switched on.
    silly_last_clients = None    # previous tick's wifi_clients, for event detection
    silly_zero_since = None      # time.monotonic() clients last became 0
    silly_sleeping = False
    silly_hold_render = None     # a held one-shot render-spec (excited/surprised/
                                   # confused/waking), shown for a few ticks
    silly_hold_remaining = 0
    wake_count_today = 0
    wake_count_day = None

    # Personality-vs-status cadence (see SILLY_CADENCE_* above) - starts
    # in the personality phase so a freshly-enabled Silly Mode opens
    # with faces, not an immediate status interlude. The clock only
    # advances while this cadence is actually driving the display (see
    # its own decrement below), so it naturally pauses - not drifts -
    # during a sleep/event-hold/pending-reveal/status-check-override
    # interruption and picks up exactly where it left off after.
    silly_cadence_phase = "personality"
    silly_cadence_seconds_remaining = SILLY_CADENCE_PERSONALITY_SECONDS

    # Short-press "show me real stats" override - see
    # read_status_check_active()'s own docstring. Edge-detected (like
    # mode_transition above) so the STATUS CHECK banner shows exactly
    # once per press, not on every tick the window stays open.
    status_check_was_active = False

    # Double-tap Silly toggle confirmation - same edge-detected, "in-
    # memory last seen mtime" pattern Progression's own reset/import
    # request checks use (see read_silly_toggle_edge() and that
    # function's own docstring). No "was_active" companion flag is
    # needed here (unlike status_check_was_active above) because the
    # signal is a one-shot edge, not a held-open window - it is true for
    # exactly one tick no matter what.
    silly_toggle_markers = {}

    # Operator-only "preview common expressions" request (Expression
    # Engine v2, 2026-09-04) - same edge-detected-banner-once, then-
    # held-open-window shape as status_check_was_active above.
    preview_was_active = False
    preview_started_at = None
    preview_last_index = -1
    preview_current_render = None

    # Distance/Glance Display (2026-09-04). The existing `silly_
    # cadence_phase`/`silly_cadence_seconds_remaining` above now drive
    # a 3-phase cycle including "glance" (see SILLY_CADENCE_* above);
    # `offline_glance_phase` drives the separate, simpler Silly-OFF
    # cadence (see OFFLINE_GLANCE_* above).
    # `glance_page_id`/`glance_metrics`/`prev_cpu_jiffies`/`glance_
    # cooldowns` are SHARED between both contexts on purpose - only one
    # of the two cadences is ever actually advancing on a given tick
    # (Silly is either on or off), so there's no real "which one owns
    # this" conflict, and sharing means a page's cooldown/last-shown
    # bookkeeping stays continuous across a Silly Mode toggle rather
    # than silently resetting. Nothing here is persisted to disk -
    # display-scheduling trivia, not history worth remembering, same
    # discipline as every other in-memory Silly Mode bookkeeping var.
    offline_glance_phase = "rotation"
    offline_glance_seconds_remaining = OFFLINE_GLANCE_ROTATION_SECONDS
    # Separate edge-detection flags for the two cadences (even though
    # the page/metrics/cooldown state above is shared) - keeps a Silly
    # Mode toggle that happens to land mid-glance-phase from confusing
    # one context's "did I already pick a page for this slot" with the
    # other's, since silly_enabled being flipped can switch which
    # branch is even reached from one tick to the next.
    silly_glance_was_active = False
    offline_glance_was_active = False
    glance_page_id = None
    glance_metrics = None
    glance_cooldowns = {}
    prev_cpu_jiffies = None
    glance_rng = random.Random()

    # Operator-only "preview the ordinary glance pages" request - same
    # shape as the Silly preview state above, but its own independent
    # signal file/state, since it must work regardless of whether Silly
    # Mode is on or off (glance pages are not Silly content).
    glance_preview_was_active = False
    glance_preview_started_at = None
    glance_preview_last_index = -1

    glance_label_fonts, font_glance_cpu_label, font_glance_medium, font_glance_big = load_glance_fonts()

    # Progression (piratebox_progression.py) - a separate, persistent,
    # always-on subsystem underneath Silly Mode. Loaded once at startup;
    # see that module's own header for the full design. A load/import
    # failure here degrades to Silly Mode continuing exactly as it did
    # before Progression existed - it must never take the ordinary OLED
    # display down with it.
    progression = None
    progression_state = None
    progression_rng = random.Random()
    progression_saver = None
    progression_lock = None   # held open for the life of the process
    progression_lost = False  # saves exist but none is usable - see below
    progression_request_markers = {}   # reset/import request de-dup - see check_*_request()
    pending_reveals = []   # queue of ("level_up", {...}) / ("achievement", {...})
    try:
        import piratebox_progression as progression
        progression_lock = progression.lock_for_writing()
        if progression_lock is None:
            raise RuntimeError("another process is already keeping Progression")
        progression_state, source = progression.load_with_source(log=log)
        progression_saver = progression.Saver(progression_state, log=log)
        if source == "lost":
            # Never start a new life over a damaged one: nothing is earned or
            # written until the operator restores a backup or asks for a reset.
            progression_lost = True
            log.error("Progression saves are damaged and were left untouched. Restore one with "
                      "tools/restore_piratebox_data.sh --progression, or `piratebox-silly import`.")
        else:
            progression.ensure_identity(progression_state, progression_rng)
            progression.observe_boot(progression_state, read_boot_id(),
                                     time.time() - read_uptime_seconds())
            progression.observe_start(progression_state, read_boot_id(), time.time())
        log.info(
            "Progression loaded: %s, level %d, %d achievement(s).",
            progression_state["device"]["name"], progression_state["xp"]["level"],
            len(progression_state["achievements"]),
        )
    except Exception as exc:  # noqa: BLE001 - Progression is fully optional to Silly Mode
        log.warning("Progression subsystem unavailable (%s) - Silly Mode continues without it.", exc)
        progression = None

    # BH1750 ambient light sensor - MIGRATED 2026-09-07 from the Pi's
    # own I2C1 bus to the ESP32-S3 supervisor's I2C bus (GPIO8/GPIO9) -
    # see docs/OPERATIONAL-DECISIONS.md for the full migration record.
    # piratebox_esp32_bh1750.py is a drop-in replacement for the
    # retired piratebox_bh1750.py registration: same two-function
    # interface, same get_diagnostics() shape, so nothing below this
    # block (publish_sensors_export(), build_glance_metrics()) needed
    # to change at all - only which module gets imported/registered
    # here changed. piratebox_bh1750.py itself is unchanged and still
    # in the repo for historical/rollback reference, but nothing
    # imports it anymore. A missing/failed sensor or module must never
    # affect Progression (already independently optional above) or the
    # OLED display - this is its own separate try/except specifically
    # so a BH1750-only failure can never undo a successful Progression
    # load, and vice versa.
    #
    # bh1750_module is kept (not just the bare reader function) so the
    # sensors-public.json export below (2026-09-07, Environment web UI
    # round) can call its get_diagnostics() too - stays None, and the
    # export below simply omits "ambient_light" entirely, if this
    # import ever fails; a module that was never wired/imported must
    # never appear in the public export at all (never a permanent
    # "unavailable" placeholder for hardware that isn't there).
    bh1750_module = None
    esp32_client_module = None
    if progression is not None:
        try:
            import piratebox_esp32_bh1750
            progression.register_hardware_signal("ambient_lux", piratebox_esp32_bh1750.read_ambient_lux)
            bh1750_module = piratebox_esp32_bh1750
            log.info("BH1750 ambient light sensor signal registered (ESP32-owned, migrated 2026-09-07).")
        except Exception as exc:  # noqa: BLE001 - optional hardware, never fatal
            log.warning("BH1750 module unavailable (%s) - ambient_lux signal stays unregistered.", exc)

        # ESP32-S3 hardware/sensor supervisor (commissioned 2026-09-07,
        # firmware+daemon built the same day - see docs/ESP32-SUPERVISOR-
        # DESIGN.md). piratebox_esp32_client.py ONLY reads the separate
        # piratebox_esp32_supervisor.py daemon's own cached export - it
        # never opens the serial port itself, so importing it into THIS
        # process is safe (no port contention with that daemon, which
        # remains the sole owner of the actual hardware link - see its
        # own header for why). A missing/failed import must never affect
        # Progression, BH1750, or the OLED display - its own separate
        # try/except, same pattern as the BH1750 block just above.
        # esp32_client_module is kept (2026-09-07, DS18B20 phase) so the
        # "probes" glance page below can reuse this SAME cached export -
        # never a second hardware reader, never a second serial client.
        try:
            import piratebox_esp32_client
            progression.register_hardware_signal("esp32_temp_internal", piratebox_esp32_client.read_temp_internal)
            # DS18B20 signals (2026-09-08, hardware-awareness phase) -
            # paired counts (currently-ok vs. ever-commissioned), never
            # a single hardcoded probe count, so piratebox_progression.py's
            # "all commissioned probes healthy at once" achievement stays
            # correct regardless of how many probes this device ever has.
            progression.register_hardware_signal("ds18b20_probes_ok", piratebox_esp32_client.read_ds18b20_probes_ok)
            progression.register_hardware_signal(
                "ds18b20_probes_commissioned", piratebox_esp32_client.read_ds18b20_probes_commissioned
            )
            esp32_client_module = piratebox_esp32_client
            log.info("ESP32 supervisor temp_internal/ds18b20 signals registered.")
        except Exception as exc:  # noqa: BLE001 - optional hardware, never fatal
            log.warning("ESP32 client module unavailable (%s) - esp32/ds18b20 signals stay unregistered.", exc)

    sensors_last_publish = 0.0
    boot_id = read_boot_id()
    silly_preference = SillyPreference(boot_id)
    quips = Quips(progression_rng)
    sleep_index, sleep_seconds_remaining = 0, SLEEP_CYCLE[0][1]
    sleep_page = None      # (kind, extra) chosen on entry to a page slot
    next_oled_attempt = 0.0
    last_tick_mono = time.monotonic()

    kept = None            # None: not yet saved on stop; then whether it was

    def finish():
        nonlocal kept
        if kept is not None:
            return
        kept = False
        silly_preference.observe()
        if progression is not None and not progression_lost:
            last_status, _ = read_status_json()
            ups = (last_status or {}).get("ups") or {}
            progression.rpg.mark_stop(progression_state, (ups.get("autoshutdown") or {}).get("state")
                                      in ("pending", "triggered"))
            saved = progression.save_state(progression_state, log=log)
            kept = bool(saved)
            log.info("Progression %s on stop: %s XP.", "saved" if saved else "NOT SAVED",
                     progression_state["xp"]["total"])

    panel = open_panel(stopping)
    # Flair (docs/OLED-FLAIR.md): only how things look. While its level is
    # "normal" (the default) everything below is drawn as it always was.
    stage, stage_on, roll_bank = None, False, 0.0
    if piratebox_oled_flair is not None:
        try:
            stage = piratebox_oled_flair.Stage()
            atexit.register(stage.keep, True)
            if panel is not None:
                panel.other = stage.hear
        except Exception as exc:  # noqa: BLE001 - cosmetic
            log.warning("OLED Flair unavailable (%s).", exc)

    def may_roll():
        """Flair gives the character more time, not more chances: the dice of
        the progression keep the rate they have in Normal."""
        nonlocal roll_bank
        if not stage_on:
            return True
        turn = REFRESH_SECONDS * 1.08       # in Normal, sending the picture comes on top of each tick
        if roll_bank < turn:
            return False
        roll_bank -= turn
        return True

    def burst(render):
        """The quick series of faces of Normal, or its end for Flair to animate."""
        if not stage_on:
            return play_animation_burst(device, render["anim"], tier, render.get("quip"), font, font_small, font_big, mode)
        specs, _, hold = resolve_animation_frames(render["anim"], tier, quip=render.get("quip"))
        return (None, None) if specs is None else (specs[-1]["render"] | {"anim": render["anim"]}, hold)

    def special(render):
        """Tells a one-time moment from the everyday cycle of faces."""
        return render | {"special": True} if stage_on else render
    panel_silly_changed = False

    atexit.register(finish)       # an orderly stop or an unhandled error alike

    while not stopping.is_set():
        # Measured, not assumed: a tick is REFRESH_SECONDS plus drawing time.
        mono = time.monotonic()
        tick_dt, last_tick_mono = mono - last_tick_mono, mono
        if device is None and mono >= next_oled_attempt:
            next_oled_attempt = mono + RETRY_SECONDS
            device = init_device()
            # With no display everything below still runs up to the point of
            # choosing a page: Progression, sensor export, preference.
            if device is not None:
                log.info("OLED initialized successfully.")
            last_image = None  # nothing to transition from after a reconnect
            if stage is not None:
                stage.attach(device)
            # A freshly (re)connected physical display starts at its own
            # hardware power-on contrast (SSD1306 default, not
            # necessarily OLED_MAX_CONTRAST) - reset our tracked value
            # so the very next tick's slew starts from a known state
            # rather than assuming whatever contrast was in effect
            # before a disconnect.
            oled_contrast = OLED_MAX_CONTRAST

        status, stale = read_status_json()
        mode = read_mode()
        tick += 1
        alive_on = (tick % 2 == 0)
        now = time.time()

        # Always-on, never Silly-gated: a mode change is serious
        # operational information that must still show in Emergency
        # Mode or under a degraded condition.
        prev_mode = last_mode_seen
        mode_transition = mode if (prev_mode is not None and mode != prev_mode) else None
        last_mode_seen = mode
        emergency_exercised = (mode_transition == "normal" and prev_mode == "emergency")

        current_clients = None
        if not stale and isinstance(status, dict):
            cc = status.get("wifi_clients")
            if isinstance(cc, int):
                current_clients = cc

        # Always-on, never Silly-gated: the client-count pulse. Shown
        # for a couple of redraw ticks (not just one) so it's actually
        # visible at REFRESH_SECONDS=3s, not a single blink.
        if current_clients is not None:
            if last_seen_clients_for_pulse is not None and current_clients > last_seen_clients_for_pulse:
                pulse_ticks_remaining = 2
            last_seen_clients_for_pulse = current_clients
        pulse_now = pulse_ticks_remaining > 0
        if pulse_ticks_remaining > 0:
            pulse_ticks_remaining -= 1

        # Hardware-supervisor/sensor-bus health (2026-09-08,
        # hardware-awareness phase) - reuses the SAME cached export
        # esp32_client_module already reads (a cheap tmpfs file read,
        # same cost tier as read_status_json() just above, called every
        # tick already) - never a new hardware poll. commissioned_roms
        # comes straight from the export's own "commissioned" map
        # (piratebox_esp32_supervisor.py's _enrich_ds18b20_with_names())
        # rather than reading the roles file separately - one source of
        # truth, always as fresh as the daemon that actually owns it.
        hardware_warning_text = None
        if esp32_client_module is not None:
            try:
                esp32_diag = esp32_client_module.get_diagnostics()
                ds18b20_block = esp32_diag.get("sensors", {}).get("ds18b20")
                commissioned = ds18b20_block.get("commissioned") if isinstance(ds18b20_block, dict) else None
                commissioned_roms = set(commissioned.keys()) if isinstance(commissioned, dict) else set()
                hardware_warning_text = compute_hardware_warning_text(esp32_diag, commissioned_roms)
            except Exception:  # noqa: BLE001 - a broken diagnostics call must never crash the display loop
                hardware_warning_text = None

        # A debounced battery alert outranks an ESP32/sensor-bus
        # warning for the single warning slot - a draining battery is
        # the more time-critical fact. Both are the same "warning" tier.
        ups_warning_text = compute_ups_warning_text(status, stale)
        hardware_warning_text = ups_warning_text or hardware_warning_text

        tier = compute_display_tier(mode, status, stale, hardware_warning_text)

        # Temperature display-unit preference (2026-09-08) - one cheap
        # file read per tick, the same cost tier as read_status_json()/
        # read_mode() just above (already every tick) - no new polling
        # cadence introduced. Purely presentational: read_cpu_temp_c()
        # and every other Celsius reading this daemon has stay exactly
        # as they are; only render_health()'s own display line converts.
        current_temp_unit = piratebox_temp_unit.read_temp_unit()

        # Ambient-light auto-brightness (2026-09-07) - every tick, not
        # just during the AMBIENT glance page, so brightness tracks
        # actual room light continuously. Emergency ALWAYS forces full
        # brightness regardless of ambient light or the BH1750's own
        # state - fault/emergency visibility must never be dimmed by
        # this feature (per instruction). Reuses the SAME cached BH1750
        # diagnostics read_current_ambient_lux() already uses for the
        # glance page - never a second I2C-triggering call, and cheap
        # enough (no I2C at all - it's already-cached state) to call
        # every tick without meaningfully adding to bus traffic.
        if tier == "emergency":
            target_contrast = OLED_MAX_CONTRAST
        else:
            target_contrast = compute_target_contrast(read_current_ambient_lux(bh1750_module))
            if stage is not None:
                target_contrast = stage.contrast(target_contrast, tier)
        new_contrast = slew_contrast(oled_contrast, target_contrast)
        if new_contrast != oled_contrast and device is not None:
            try:
                device.contrast(new_contrast)
            except Exception:  # noqa: BLE001 - a brightness-control failure must
                pass            # never break the display itself
            oled_contrast = new_contrast

        silly_preference.observe()
        if panel is not None and panel.silly is not None:     # came while the OLED was away
            panel_silly_changed |= panel.silly != read_silly_enabled() and write_silly_switch(panel.silly)
            panel.silly = None
        silly_enabled = read_silly_enabled()
        p_hardware = {}
        world, fs_st = None, None
        fs_view, fs_takeover, fs_ctx = None, False, {}
        if piratebox_fieldsync_oled is not None:
            try:
                fs_st = piratebox_fieldsync_oled.read_status(now=now)
                fs_ctx = piratebox_fieldsync_oled.progression_context(fs_st) if fs_st else {}
                fs_view = piratebox_fieldsync_oled.view(fs_st, now)
                fs_takeover = fs_tracker.update(fs_view, now)
            except Exception as exc:  # noqa: BLE001 - optional page, never fatal
                log.warning("FieldSync view failed (%s) - continuing without it.", exc)
                fs_view, fs_takeover = None, False
        cert_view = None
        if piratebox_admin_tls_oled is not None:
            try:
                cert_view = piratebox_admin_tls_oled.view()
            except Exception as exc:  # noqa: BLE001 - optional page, never fatal
                log.warning("Admin certificate view failed (%s) - continuing without it.", exc)
        fs_rotation = page_rotation(fs_view, cert_view)
        ssh_active = read_ssh_established()
        status_check_active = read_status_check_active(now) or (panel is not None and panel.status_active())
        status_check_just_started = status_check_active and not status_check_was_active
        status_check_was_active = status_check_active
        preview_active = read_preview_active(now)
        preview_just_started = preview_active and not preview_was_active
        if preview_just_started:
            preview_started_at = now
            preview_last_index = -1
            preview_current_render = None
        preview_was_active = preview_active
        glance_preview_active = read_glance_preview_active(now)
        glance_preview_just_started = glance_preview_active and not glance_preview_was_active
        if glance_preview_just_started:
            glance_preview_started_at = now
            glance_preview_last_index = -1
        glance_preview_was_active = glance_preview_active
        # Double-tap Silly toggle confirmation - edge is consumed every
        # single tick, even during Emergency/fault (see the branch below
        # for why): a toggle that happens mid-Emergency must never queue
        # up a delayed, surprising banner once Emergency later clears.
        silly_toggle_just_happened = read_silly_toggle_edge(silly_toggle_markers) or panel_silly_changed
        panel_silly_changed = False
        transition_wipe = False

        # Idle/sleep tracking - always computed now (not just when
        # Silly Mode is on), because Progression needs "how long has it
        # been idle" and "did it just wake up" regardless of whether the
        # cosmetic display is currently switched on.
        # Monotonic, so a clock correction is never mistaken for a long watch.
        idle_ended = 0.0         # how long the quiet lasted, on the tick it ends
        if current_clients is not None and current_clients > 0:
            if silly_zero_since is not None:
                idle_ended = mono - silly_zero_since
            silly_zero_since = None
        elif silly_zero_since is None:
            silly_zero_since = mono
        idle_seconds = (mono - silly_zero_since) if silly_zero_since is not None else 0.0

        was_sleeping = silly_sleeping
        if idle_seconds >= SILLY_SLEEP_AFTER_SECONDS and not ssh_active:
            silly_sleeping = True
        elif (current_clients or 0) > 0 or ssh_active:
            silly_sleeping = False
        woke_this_tick = was_sleeping and not silly_sleeping
        if woke_this_tick:
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            if wake_count_day != today:
                wake_count_day, wake_count_today = today, 0
            wake_count_today += 1

        # --- Progression: always runs, regardless of Silly Mode's own
        # toggle or the current tier - see piratebox_progression.py's
        # header for why. A missing/broken subsystem here must never
        # affect the display below it.
        if progression is not None:
            try:
                if (progression.check_reset_request(progression_state, progression_request_markers, log=log)
                        or progression.check_import_request(progression_state, progression_request_markers, log=log)):
                    pending_reveals.clear()
                    progression_lost = False
                    progression.ensure_identity(progression_state, progression_rng)
                external_radio = (
                    isinstance(status, dict)
                    and status.get("visitor_ap", {}).get("provider") == "external"
                )
                p_hardware = progression.read_hardware_signals()
                power_warning = ups_warning_text is not None or (
                    isinstance(status, dict) and (status.get("power") or {}).get("undervoltage_now") is True)
                world = progression.rpg.world(
                    status, stale, fs_st, read_mesh_counts(now), p_hardware,
                    tier in ("ok", "warning") and not power_warning, boot_id, read_uptime_seconds(),
                    read_odometer(esp32_client_module))
                p_ctx = {
                    "now": now, "dt": tick_dt, "tier": tier,
                    "current_clients": current_clients, "ssh_active": ssh_active,
                    "idle_seconds": idle_seconds, "emergency_exercised": emergency_exercised,
                    "silly_enabled": silly_enabled, "external_radio": external_radio,
                    "wake_count_today": wake_count_today,
                    "hardware": p_hardware,
                    "fieldsync": fs_ctx, "world": world,
                    "power_warning": power_warning, "idle_ended": idle_ended,
                }
                p_result = (progression.observe_tick(progression_state, p_ctx) if not progression_lost
                            else {"leveled_up": False, "new_achievements": [], "banners": []})
                if p_result["leveled_up"]:
                    pending_reveals.append((
                        "level_up",
                        {"level": p_result["new_level"], "title": progression.title_for_level(p_result["new_level"])},
                    ))
                for aid in p_result["new_achievements"]:
                    spec = progression.ACHIEVEMENTS.get(aid)
                    if spec is not None:
                        pending_reveals.append(("achievement", {"name": spec["name"]}))
                pending_reveals.extend(("achievement", {"heading": h, "name": t}) for h, t in p_result["banners"])
                del pending_reveals[:-8]     # they wait while asleep; keep the latest
                if not progression_lost:
                    progression_saver.tick(mono)
                    try:
                        publish_voyage(progression_state)
                    except OSError:
                        pass                      # the Voyage Computer waits
            except Exception as exc:  # noqa: BLE001 - Progression must never break the display
                log.warning("Progression tick failed (%s) - continuing without it this tick.", exc)

        # Environment web UI round (2026-09-07): independent of whether
        # Progression's own tick above succeeded this cycle - a broken
        # Progression tick must not also stop sensor readings from
        # reaching the public export, and vice versa. Cheap: the
        # function's own throttle makes this a no-op most ticks.
        try:
            sensors_last_publish = publish_sensors_export(bh1750_module, sensors_last_publish, now)
        except Exception as exc:  # noqa: BLE001 - optional export, never fatal
            log.warning("Sensor export publish failed (%s) - continuing without it.", exc)

        stage_was_on, stage_on = stage_on, False
        if stage is not None and device is not None:
            try:
                stage_on = stage.tick(
                    tier, silly_enabled, silly_sleeping, alert=ups_warning_text is not None,
                    level=progression_state["xp"]["level"] if progression_state is not None else None,
                    traits=progression_state.get("weights") if progression_state is not None else None,
                    lux=read_current_ambient_lux(bh1750_module), guests=current_clients)
            except Exception as exc:  # noqa: BLE001 - then this tick is Normal
                log.warning("OLED Flair failed (%s) - showing Normal.", exc)
            if stage_was_on and not stage_on:
                stage.clear()
        cadence = (lambda phase: stage.pace(REFRESH_SECONDS, phase)) if stage_on else (lambda phase: REFRESH_SECONDS)

        if device is None:
            if panel is None:
                stopping.wait(REFRESH_SECONDS)
            else:
                panel.wait(stopping, REFRESH_SECONDS, lambda: None)
            continue

        if mode_transition is not None:
            # A real mode flip always wins outright - never gated,
            # never mixed with Silly Mode or the status-check override.
            page, extra = "mode_transition", {"new_mode": mode_transition}
        elif tier in ("emergency", "fault"):
            # The mandatory priority floor: Emergency/fault always fall
            # straight through to the plain serious rotation, exactly
            # as this daemon behaved before Silly Mode existed - ahead
            # of Silly Mode AND ahead of a short-press override (a
            # button tap cannot hide an actual fault). Note: pending
            # level-up/achievement reveals are simply left queued - they
            # surface the next time this branch isn't taken, never
            # interrupting a fault/emergency.
            page, extra = fs_rotation[page_index % len(fs_rotation)], None
            transition_wipe = seconds_on_current_page == 0.0 and last_image is not None
        elif silly_toggle_just_happened:
            # Explicit temporary control confirmation - a double tap
            # just flipped /tmp/piratebox/silly (see
            # piratebox_button_daemon.py's toggle_silly_mode()).
            # Deliberately placed ABOVE the "not silly_enabled" branch
            # below, not below it: `silly_enabled` above was already
            # read AFTER the toggle took effect, so if the double tap
            # just turned Silly OFF, that branch would otherwise swallow
            # this tick before the confirmation ever got a chance to
            # show - and the user must see "OFF" too, not just "ON".
            # Ranked below Emergency/fault (the elif above already
            # excluded those) per the required priority: a toggle that
            # happens to land mid-Emergency still silently updates the
            # underlying state (read fresh next tick, no extra code
            # needed for that), but its visible confirmation is skipped
            # this tick rather than covering the Emergency screen - it
            # simply resumes as an ordinary, un-announced state change
            # once Emergency clears. This one tick briefly does not draw
            # the tier=="warning" badge either, the same accepted
            # trade-off the status-check banner immediately above it
            # already makes for its own one-shot tick.
            page, extra = "silly_toggle_banner", {"new_state": silly_enabled}
        elif fs_takeover and tier == "ok":
            # FieldSync event (2026-12-04): a sync in progress, or for
            # EVENT_HOLD_SECONDS after the cable/internet/completion state
            # changes - so the operator can tell when to unplug without
            # the website. Only in tier "ok": never above Emergency, a
            # fault, or a battery/hardware warning (those tiers keep the
            # FieldSync page in the ordinary rotation instead).
            page, extra = "fieldsync", None
        elif glance_preview_active:
            # Operator-only "show me the ordinary glance pages" demo
            # (Distance/Glance Display physical-validation aid, see
            # `piratebox-silly glance-preview` and GLANCE_PREVIEW_ORDER).
            # Deliberately placed ABOVE `not silly_enabled` below (unlike
            # the Silly preview, which sits below it) - glance pages are
            # not Silly content, so this must work whether Silly Mode is
            # on or off; ranked below Emergency/fault/toggle-confirmation
            # per the same mandatory priority every override here
            # respects. Cycles the fixed, always-eligible page list once
            # every PREVIEW_SECONDS_PER_ITEM, reusing that same pacing
            # constant the Silly preview already uses - no separate
            # timing constant needed for an equivalent purpose.
            elapsed = now - (glance_preview_started_at or now)
            glance_preview_index = int(elapsed // PREVIEW_SECONDS_PER_ITEM) % len(GLANCE_PREVIEW_ORDER)
            if glance_preview_index != glance_preview_last_index or glance_metrics is None:
                glance_preview_last_index = glance_preview_index
                glance_page_id = GLANCE_PREVIEW_ORDER[glance_preview_index]
                glance_metrics, prev_cpu_jiffies = build_glance_metrics(
                    status, stale, prev_cpu_jiffies, pulse_now, bh1750_module, esp32_client_module)
            page, extra = "glance", {
                "page_id": glance_page_id, "metrics": glance_metrics,
                "label_fonts": glance_label_fonts, "font_cpu_label": font_glance_cpu_label,
                "font_medium": font_glance_medium, "font_big": font_glance_big,
            }
        elif not silly_enabled:
            # Silly Mode is off - exactly today's plain serious rotation,
            # matching the "default off = exactly today's display"
            # requirement, EXCEPT for one addition (2026-09-04, Distance/
            # Glance Display): a separate, simpler cadence (see
            # advance_offline_glance_cadence()) occasionally interleaves
            # one large-format glance page into this rotation too, per
            # instruction that glance pages must not require Silly Mode
            # to be on. (A status-check press here would still be a
            # visual no-op the rest of the time anyway, since this
            # already IS the real status rotation - so it's deliberately
            # not specially detected in this branch; see status_check_
            # active below for where it actually changes anything.)
            phase_before, character = offline_glance_phase, stage_on and stage.interlude(False)
            if not character:
                offline_glance_phase, offline_glance_seconds_remaining = advance_offline_glance_cadence(
                    offline_glance_phase, offline_glance_seconds_remaining, cadence(offline_glance_phase),
                )
                character = stage_on and phase_before == "glance" and offline_glance_phase == "rotation" and stage.interlude(True)
            if character:
                # Flair only: the character has a turn too, without jokes and
                # without the progression's dice. Never in Normal.
                offline_glance_was_active = False
                page, extra = "silly", {"render": {"expression": "sleeping" if silly_sleeping else "idle"}, "tier": tier}
            elif offline_glance_phase == "glance":
                if not offline_glance_was_active:
                    # Fresh entry into this glance slot - pick a page and
                    # read its metrics ONCE, then hold both for the whole
                    # slot (exactly like every other held render in this
                    # daemon), not re-picked/re-read every tick.
                    glance_metrics, prev_cpu_jiffies = build_glance_metrics(
                        status, stale, prev_cpu_jiffies, pulse_now, bh1750_module, esp32_client_module,
                    )
                    glance_page_id = select_glance_page(
                        glance_metrics, glance_rng, glance_page_id, glance_cooldowns, now,
                    )
                    offline_glance_was_active = True
                page, extra = "glance", {
                    "page_id": glance_page_id, "metrics": glance_metrics,
                    "label_fonts": glance_label_fonts, "font_cpu_label": font_glance_cpu_label,
                "font_medium": font_glance_medium, "font_big": font_glance_big,
                }
            else:
                offline_glance_was_active = False
                page, extra = fs_rotation[page_index % len(fs_rotation)], None
                transition_wipe = seconds_on_current_page == 0.0 and last_image is not None
        elif status_check_active:
            # Explicit temporary override (a short press on the physical
            # button, or any future trigger of the same signal file) -
            # ranks above Silly Mode/personality, below Emergency/fault
            # (already excluded by the elif chain above). Shows the same
            # serious rotation "not silly_enabled" does, so the known
            # chronic undervoltage warning is represented exactly the
            # way it already is there (the Health page's own boxed
            # notice) - no separate badge logic needed for this branch.
            if status_check_just_started:
                page, extra = "status_check_banner", {}
            else:
                page, extra = fs_rotation[page_index % len(fs_rotation)], None
                transition_wipe = seconds_on_current_page == 0.0 and last_image is not None
        elif preview_active:
            # Operator-only "show me common expressions" demo
            # (Expression Engine v2 physical-validation aid, see
            # `piratebox-silly preview` and PREVIEW_PLAYLIST above) -
            # same priority tier as status_check_active immediately
            # above (an explicit, deliberate operator action), and,
            # like every branch here, can never run during Emergency/
            # fault or while Silly Mode is off - both are already
            # excluded higher in this chain, so this branch is only
            # ever reached when neither applies. Cycles the fixed
            # playlist once every PREVIEW_SECONDS_PER_ITEM for as long
            # as the request stays fresh - no rarity engine call
            # anywhere in this branch, so nothing shown here can ever
            # be an uncommon/rare/legendary/secret variant, regardless
            # of the device's real level/history. The CLI itself prints
            # what's about to happen and for how long, so no dedicated
            # opening banner page is needed here - the first playlist
            # item just appears on the very next redraw.
            elapsed = now - (preview_started_at or now)
            preview_index = int(elapsed // PREVIEW_SECONDS_PER_ITEM) % len(PREVIEW_PLAYLIST)
            if preview_index != preview_last_index or preview_current_render is None:
                preview_last_index = preview_index
                item = PREVIEW_PLAYLIST[preview_index]
                if item.get("anim") is not None:
                    final_render, _ = play_animation_burst(
                        device, item["anim"], tier, item.get("quip"),
                        font, font_small, font_big, mode,
                    )
                    preview_current_render = final_render or {"expression": "idle"}
                else:
                    preview_current_render = item
            page, extra = "silly", {"render": preview_current_render, "tier": tier}
        else:
            # tier is "ok" or "warning," Silly Mode is on, and no
            # override is active.
            event = choose_silly_event(silly_last_clients, current_clients, woke_this_tick, idle_ended)
            if current_clients is not None:
                silly_last_clients = current_clients
            if not silly_sleeping:
                sleep_index, sleep_seconds_remaining, sleep_page = 0, SLEEP_CYCLE[0][1], None

            had_hold_before = silly_hold_remaining > 0
            in_special_state = (event is not None) or silly_sleeping or had_hold_before

            # Personality-vs-status cadence clock - only advances here,
            # i.e. only while this branch is actually the one deciding
            # the display, so a sleep/hold/pending-reveal/status-check
            # interruption pauses it rather than losing time (see the
            # state's own initialization comment above).
            silly_cadence_phase, silly_cadence_seconds_remaining = advance_silly_cadence(
                silly_cadence_phase, silly_cadence_seconds_remaining, cadence(silly_cadence_phase),
            )
            roll_bank = min(8 * REFRESH_SECONDS, roll_bank + tick_dt * SILLY_CADENCE_PERSONALITY_SECONDS / sum(_SILLY_CADENCE_DURATIONS.values()))

            if event is not None:
                # The rarity engine gets first say on how a freshly-
                # detected event actually looks - most of the time this
                # is indistinguishable from the plain reaction (the
                # family's own "common" variant), occasionally it isn't.
                family = {"excited": "client_arrival", "surprised": "client_arrival", "waking": "wake"}.get(event)
                render = None
                if progression is not None and family is not None:
                    try:
                        variant = progression.roll_event(family, progression_state, {
                            "now": now, "idle_seconds": idle_ended or idle_seconds, "ssh_active": ssh_active,
                            "current_clients": current_clients,
                        }, progression_rng)
                        if variant is not None:
                            render = dict(variant["render"])
                    except Exception:  # noqa: BLE001
                        render = None
                if render is None:
                    render = {"expression": event}
                if render.get("anim") is not None:
                    # Expression Engine v2: the rarity engine picked an
                    # animated variant for this event (e.g. an uncommon/
                    # rare reaction upgraded from a plain static face) -
                    # flash it now, then hold its settle frame exactly
                    # like a plain one-shot reaction already would.
                    final_render, anim_hold_ticks = burst(render)
                    if final_render is not None:
                        render, hold_ticks = final_render, anim_hold_ticks
                    else:
                        render, hold_ticks = {"expression": event}, SILLY_ONE_SHOT_HOLD_TICKS
                else:
                    hold_ticks = SILLY_ONE_SHOT_HOLD_TICKS
                silly_hold_render, silly_hold_remaining = special(render), hold_ticks

            if pending_reveals and not in_special_state:
                kind, payload = pending_reveals.pop(0)
                page, extra = kind, payload
            elif silly_sleeping and event is None and not had_hold_before:
                page, extra = "silly", {"render": {"expression": "sleeping"}, "tier": tier}
                slot_before = sleep_index
                sleep_index, sleep_seconds_remaining = advance_sleep_cadence(
                    sleep_index, sleep_seconds_remaining, cadence("sleep"))
                slot = SLEEP_CYCLE[sleep_index][0]
                if slot == "sleep":
                    sleep_page = None
                    variant = None
                    if progression is not None:
                        try:
                            variant = progression.roll_event("ambient", progression_state, {
                                "now": now, "dt": tick_dt, "idle_seconds": idle_seconds, "asleep": True,
                                "ssh_active": ssh_active, "current_clients": current_clients,
                                "hardware": p_hardware,
                            }, progression_rng)
                        except Exception:  # noqa: BLE001
                            variant = None
                    if variant is not None:
                        silly_hold_render = special(dict(variant["render"]))
                        silly_hold_remaining = SILLY_ONE_SHOT_HOLD_TICKS - 1
                        page, extra = "silly", {"render": silly_hold_render, "tier": tier}
                elif slot_before != sleep_index:
                    if slot == "status":
                        sleep_page = ("status", None)
                    else:
                        glance_metrics, prev_cpu_jiffies = build_glance_metrics(
                            status, stale, prev_cpu_jiffies, pulse_now, bh1750_module, esp32_client_module)
                        sleep_page = ("glance", {
                            "page_id": slot, "metrics": glance_metrics,
                            "label_fonts": glance_label_fonts, "font_cpu_label": font_glance_cpu_label,
                            "font_medium": font_glance_medium, "font_big": font_glance_big,
                        }) if GLANCE_PAGES[slot]["eligible"](glance_metrics) else None
                if sleep_page is not None:    # nothing trustworthy to show -> stay asleep
                    page, extra = sleep_page
            elif silly_hold_remaining > 0:
                render = silly_hold_render
                silly_hold_remaining -= 1
                if silly_cadence_phase == "personality":
                    may_roll()              # a reaction takes the turn of a roll, as in Normal
                page, extra = "silly", {"render": render, "tier": tier}
            elif silly_cadence_phase == "glance":
                # One large-format, at-a-distance page (Distance/Glance
                # Display, 2026-09-04) - see piratebox_glance.py. Picked
                # and read ONCE on fresh entry into this slot, then held
                # for the whole ~8s, exactly like the "status" phase
                # right below holds the same serious page for its own
                # duration rather than re-rendering a fresh decision
                # every tick.
                if not silly_glance_was_active:
                    glance_metrics, prev_cpu_jiffies = build_glance_metrics(
                        status, stale, prev_cpu_jiffies, pulse_now, bh1750_module, esp32_client_module,
                    )
                    glance_page_id = select_glance_page(
                        glance_metrics, glance_rng, glance_page_id, glance_cooldowns, now,
                    )
                    silly_glance_was_active = True
                page, extra = "glance", {
                    "page_id": glance_page_id, "metrics": glance_metrics,
                    "label_fonts": glance_label_fonts, "font_cpu_label": font_glance_cpu_label,
                "font_medium": font_glance_medium, "font_big": font_glance_big,
                }
            elif silly_cadence_phase == "status":
                silly_glance_was_active = False
                # The regular, automatic status interlude (see
                # SILLY_CADENCE_* above) - the ordinary serious rotation,
                # for real airtime (~12-15s), not a one-tick glance.
                # Deliberately NO special transition banner here (unlike
                # the button-triggered status_check_active branch above)
                # - this happens every ~30-45s forever as part of normal
                # operation, and a banner every cycle would become noise
                # rather than a helpful cue.
                page, extra = fs_rotation[page_index % len(fs_rotation)], None
                transition_wipe = seconds_on_current_page == 0.0 and last_image is not None
            else:
                expression = compute_silly_expression(
                    tick, has_clients=(current_clients or 0) > 0, ssh_active=ssh_active,
                )
                if progression is not None:
                    # Personality-mannerism layer (Expression Engine v2,
                    # 2026-09-04) - a no-op unless `expression` happens
                    # to be one of the small handful bias_ambient_
                    # expression() knows how to reshape (currently just
                    # "idle"/"blink") AND the relevant weight has
                    # drifted from neutral AND a modest probability roll
                    # hits - see that function's own docstring. Never
                    # touches "pirate_flourish"/"ssh_watch" (neither is
                    # ever a substitution target), so this is safe to
                    # call unconditionally right here rather than
                    # special-casing which expressions are eligible.
                    expression = bias_ambient_expression(
                        expression, progression_state.get("weights", {}), progression_rng,
                    )
                render = {"expression": expression}
                if expression == "pirate_flourish":
                    family = "flourish"
                    variant = None
                    if progression is not None and may_roll():
                        try:
                            variant = progression.roll_event(family, progression_state, {
                                "now": now, "idle_seconds": idle_seconds, "ssh_active": ssh_active,
                                "current_clients": current_clients,
                            }, progression_rng)
                        except Exception:  # noqa: BLE001
                            variant = None
                    if variant is not None:
                        render = dict(variant["render"])
                    if render.get("anim") is None and (
                        "quip" not in render or render.get("quip") is None
                    ):
                        contexts, values = (), {}
                        if world is not None and not progression_lost:
                            try:
                                local = time.localtime(now)
                                born = time.localtime(progression_state["device"]["born_at"])
                                contexts, values = quip_facts(
                                    progression_state, world, progression.rpg.duration,
                                    progression.title_for_level(progression_state["xp"]["level"]),
                                    read_cpu_temp_c(), p_hardware.get("ambient_lux"), local.tm_hour,
                                    local.tm_year > born.tm_year and local[1:3] == born[1:3])
                            except Exception:  # noqa: BLE001 - a joke is never worth a crash
                                contexts, values = (), {}
                        render = dict(render)
                        render["quip"] = quips.choose(contexts, values)
                    render = special(render)
                elif progression is not None and may_roll():
                    # Rare/secret ambient texture, layered opportunistically
                    # on top of the plain ambient cycle - almost always a
                    # no-op (see EVENT_FAMILIES["ambient"]'s own header note).
                    try:
                        variant = progression.roll_event("ambient", progression_state, {
                            "now": now, "dt": tick_dt, "idle_seconds": idle_seconds, "ssh_active": ssh_active,
                            "current_clients": current_clients, "hardware": p_hardware,
                        }, progression_rng)
                        if variant is not None:
                            render = special(dict(variant["render"]))
                    except Exception:  # noqa: BLE001
                        pass

                if render.get("anim") is not None:
                    # An animated flourish/ambient variant was picked -
                    # flash it now and fold its settle frame into the
                    # ordinary hold mechanism, exactly like an animated
                    # event reaction does above, so it stays visible for
                    # more than the one tick a plain flourish gets.
                    final_render, anim_hold_ticks = burst(render)
                    if final_render is not None:
                        render = special(final_render)
                        silly_hold_render, silly_hold_remaining = render, anim_hold_ticks
                page, extra = "silly", {"render": render, "tier": tier}

        def plain(the_page, the_extra):
            """The familiar picture of a page: what Normal shows, and Flair where it has nothing better."""
            if the_page == "fieldsync":
                the_extra = {"view": fs_view}
            elif the_page == "admin_cert":
                the_extra = {"view": cert_view}
            return build_frame(
                device, the_page, font, font_small, font_big, status, stale, mode,
                alive_on=alive_on, pulse=pulse_now, extra=the_extra,
                hardware_warning_text=hardware_warning_text,
                temp_unit=current_temp_unit,
            )

        def now_wanted():
            """For Flair: this tick's page or the touch panel's answer, and whether somebody asked for it."""
            if panel is not None:
                panel.pages = fs_rotation
                over = panel.page(page, tier, silly_enabled)
                if over is not None:
                    return *over, True
            return page, extra, status_check_active or preview_active or glance_preview_active

        def urgent():
            """Between two pictures: has something come up that must not wait for the tick?"""
            if read_mode() != mode:
                return True
            new_status, new_stale = read_status_json()
            return compute_display_tier(mode, new_status, new_stale, compute_ups_warning_text(new_status, new_stale) or hardware_warning_text) != tier

        def silly_asked():
            nonlocal panel_silly_changed
            if panel.silly is None:
                return False
            panel_silly_changed |= panel.silly != read_silly_enabled() and write_silly_switch(panel.silly)
            panel.silly = None
            return True

        def show(wipe=False):
            """Draws this tick's page, or the touch panel's answer over it."""
            the_page, the_extra = page, extra
            if panel is not None:
                panel.pages = fs_rotation
                over = panel.page(page, tier, silly_enabled)
                if over is not None:
                    (the_page, the_extra), wipe = over, False
            image = plain(the_page, the_extra)
            display_frame(device, image, old_img=last_image, transition=wipe)
            return image

        def show_again():
            """A button was touched: do not wait for the next tick."""
            nonlocal device, last_image, next_oled_attempt, panel_silly_changed
            if panel.silly is not None:
                panel_silly_changed |= panel.silly != read_silly_enabled() and write_silly_switch(panel.silly)
                panel.silly = None
            if device is None:
                return
            try:
                last_image = show()
            except Exception as exc:  # noqa: BLE001 - as below
                log.warning("Lost contact with OLED (%s) - will retry.", exc)
                device, last_image = None, None
                next_oled_attempt = time.monotonic() + RETRY_SECONDS

        try:
            if stage_on:
                if not stage_was_on:
                    stage.glass.forget()
                stage.perform(REFRESH_SECONDS, stopping, panel, now_wanted, plain,
                              flair_view(status, stale, mode, pulse_now, hardware_warning_text, current_temp_unit, stage.f), urgent, silly_asked)
                last_image = stage.image
            else:
                last_image = show(transition_wipe)
                if stage is not None:
                    stage.mirror(time.monotonic(), last_image)
                    stage.report(time.monotonic())
        except Exception as exc:
            # A real write/communication failure - the display was
            # likely unplugged mid-run. Drop back to the retry-init
            # loop rather than crashing; this is the "recovers when
            # hardware becomes available" path, not an error exit.
            log.warning("Lost contact with OLED (%s) - will retry.", exc)
            device = None
            last_image = None
            next_oled_attempt = time.monotonic() + RETRY_SECONDS

        if stage_on and device is not None:
            pass                        # the tick has been spent drawing
        elif panel is None:
            stopping.wait(REFRESH_SECONDS)
        else:
            try:
                panel.wait(stopping, REFRESH_SECONDS, show_again)
            except Exception as exc:  # noqa: BLE001 - the display goes on without it
                log.warning("Touch panel replies stopped (%s).", exc)
                panel = None
        seconds_on_current_page += REFRESH_SECONDS
        if seconds_on_current_page >= PAGE_SECONDS:
            page_index = (page_index + 1) % len(fs_rotation)
            seconds_on_current_page = 0.0

    # Saved first, whatever comes after. A goodbye only if a person asked for
    # the shutdown: the low-battery one is never made to wait for a picture.
    finish()
    if stage is not None:
        stage.keep(True)
    try:
        if device is not None and mode != "emergency" and piratebox_shutdown is not None and piratebox_shutdown.unhurried():
            for image, seconds in piratebox_oled_panel.good_night(kept, stage_on):
                device.display(image)
                time.sleep(seconds)
    except Exception as exc:  # noqa: BLE001 - cosmetic, and everything is saved
        log.info("No goodbye on the OLED (%s).", exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
