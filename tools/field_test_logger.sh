#!/bin/bash
#
# Read-only recorder for supervised physical tests (docs/FIELD-VALIDATION-PLAN.md).
# Samples FieldSync status, the homepage chip, the Situation Room, UPS and
# memory every N seconds into ~/piratebox-field-tests/<name>-<timestamp>.log,
# so a test that cuts this box's internet (unplugging Ethernet) can be
# analysed afterwards even if the operator's session drops.
#
#   tools/field_test_logger.sh <name> [seconds_total=900] [interval=5]
#
# Needs no sudo; reads world-readable files and http://127.0.0.1/ only;
# changes nothing. Stop early with Ctrl-C or `pkill -f field_test_logger`.
set -u
NAME="${1:?usage: field_test_logger.sh <name> [seconds] [interval]}"
TOTAL="${2:-900}"
STEP="${3:-5}"
OUTDIR="$HOME/piratebox-field-tests"
mkdir -p "$OUTDIR"
OUT="$OUTDIR/${NAME}-$(date +%Y%m%d-%H%M%S).log"
END=$(( $(date +%s) + TOTAL ))
echo "logging to $OUT for ${TOTAL}s"
while [ "$(date +%s)" -lt "$END" ]; do
    python3 -I - "$OUT" <<'PY' 2>>"$OUT"
import json, sys, time, urllib.request
out = sys.argv[1]
row = {"t": int(time.time()), "time": time.strftime("%H:%M:%S")}
def rd(p):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception as e:
        return {"_error": type(e).__name__}
try:
    with open("/sys/class/net/eth0/carrier") as f:
        row["carrier"] = f.read().strip()
except OSError:
    row["carrier"] = "?"
fs = rd("/run/piratebox-fieldsync/status.json")
up = fs.get("uplink") or {}
sess = fs.get("session") or {}
row["fs"] = {"age": row["t"] - int(fs.get("updated_at") or 0), "phase": fs.get("phase"), "uplink": up.get("state"),
             "trusted": up.get("trusted"), "safe": fs.get("safe_to_disconnect"),
             "session": f"{sess.get('done')}/{sess.get('total')}" if sess else None,
             "last": (fs.get("last_session") or {}).get("result"), "last_ok": (fs.get("stats") or {}).get("last_success_at"),
             "offline_since": fs.get("offline_since")}
try:
    with open("/run/piratebox-fieldsync/trust") as f:
        row["trust_word"] = f.read().strip()
except OSError:
    row["trust_word"] = None
def get(path):
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen("http://127.0.0.1" + path, timeout=8) as r:
            return r.status, r.read().decode("utf-8", "replace"), int((time.monotonic() - t0) * 1000)
    except Exception as e:
        return type(e).__name__, "", int((time.monotonic() - t0) * 1000)
st, body, ms = get("/")
chip = ""
i = body.find('id="fs-status"')
if i >= 0:
    j = body.find('fs-status-text">', i)
    chip = body[j + 16: body.find("<", j + 16)] if j >= 0 else ""
    k = body.find('data-fs-state="', i - 200)
    row["chip_state"] = body[k + 15: body.find('"', k + 15)] if k >= 0 else None
row["home"] = {"status": st, "ms": ms, "chip": chip}
st, body, ms = get("/situation/")
row["situation"] = {"status": st, "ms": ms, "has_alerts_section": "Official alerts" in body, "warnings": body.count("Warning:")}
s = rd("/run/piratebox/status.json")
u = (s.get("ups") or {})
row["ups"] = {"v": (u.get("measured") or {}).get("battery_voltage_v"), "a": (u.get("derived") or {}).get("battery_current_a"),
              "flow": (u.get("inferred") or {}).get("flow"), "clients": s.get("wifi_clients")}
try:
    with open("/proc/meminfo") as f:
        mi = dict(l.split(":", 1) for l in f)
    row["mem_avail_mb"] = int(mi["MemAvailable"].split()[0]) // 1024
except Exception:
    pass
with open(out, "a") as f:
    f.write(json.dumps(row) + "\n")
PY
    sleep "$STEP"
done
echo "done: $OUT"
