#!/usr/bin/env python3
"""Real-packet test of the field firewall profile in a throwaway network
namespace (no root, nothing on the host touched).

    python3 tools/test_fieldsync_firewall_netns.py

Builds, inside an unprivileged user+network namespace:
    box netns:  eth0 (192.0.2.1)  pb-ap (10.0.0.1)   <- etc/nftables-fieldsync.conf
    client netns "lan":  peer of eth0 (192.0.2.2)
    client netns "wifi": peer of pb-ap (10.0.0.23)
starts TCP listeners on 22/80/443/53 and a UDP mDNS sink on the lan
client, then drives the real piratebox_fieldsync_firewall.sh through every
trust state and checks which connections get through. Skips (exit 0) when
unprivileged namespaces are unavailable.
"""
import os
import shutil
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

INNER = r'''
set -eu
R="$1"; T="$2"
nft -f "$R/etc/nftables-fieldsync.conf"
ip link set lo up
# Two client namespaces, each held open by a sleeping process.
unshare -n sleep 600 & LAN=$!
unshare -n sleep 600 & WIFI=$!
sleep 0.3
ip link add eth0 type veth peer name lanpeer
ip link add pb-ap type veth peer name wifipeer
ip link set lanpeer netns $LAN; ip link set wifipeer netns $WIFI
ip addr add 192.0.2.1/24 dev eth0; ip link set eth0 up
ip addr add 10.0.0.1/24 dev pb-ap; ip link set pb-ap up
nsenter -t $LAN -n sh -c 'ip link set lo up; ip addr add 192.0.2.2/24 dev lanpeer; ip link set lanpeer up'
nsenter -t $WIFI -n sh -c 'ip link set lo up; ip addr add 10.0.0.23/24 dev wifipeer; ip link set wifipeer up'
python3 -I - <<'PY' &
import socket, threading
def serve(port):
    s = socket.socket(socket.AF_INET6 if False else socket.AF_INET); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port)); s.listen(16)
    while True:
        c, _ = s.accept(); c.close()
for p in (22, 80, 443, 53):
    threading.Thread(target=serve, args=(p,), daemon=True).start()
threading.Event().wait(600)
PY
SRV=$!
sleep 0.5
export LAN WIFI
export PIRATEBOX_TRUST_FILE="$T/trust" PIRATEBOX_FW_STATE_DIR="$T/state" PIRATEBOX_UPTIME_FILE="$T/uptime" PIRATEBOX_CARRIER_CHANGES_FILE="$T/cc"
python3 -I "$R/tools/test_fieldsync_firewall_netns.py" --inner "$R" "$T"
rc=$?
kill $SRV $LAN $WIFI 2>/dev/null || true
exit $rc
'''


def inner(repo, tmp):
    import socket
    import time
    lan, wifi = os.environ["LAN"], os.environ["WIFI"]
    helper = os.path.join(repo, "piratebox_fieldsync_firewall.sh")
    fails = []

    def setf(name, val):
        with open(os.path.join(tmp, name), "w") as fh:
            fh.write(val)

    def run_helper():
        r = subprocess.run(["bash", helper], capture_output=True, text=True, timeout=20)
        if r.returncode:
            fails.append("helper rc %d: %s" % (r.returncode, r.stderr.strip()))

    def tcp(ns, host, port):
        code = ("import socket,sys\ns=socket.socket();s.settimeout(1.2)\n"
                "try:\n s.connect((%r,%d));print('open')\nexcept ConnectionRefusedError:print('refused')\n"
                "except OSError:print('dropped')\n") % (host, port)
        r = subprocess.run(["nsenter", "-t", ns, "-n", "python3", "-I", "-c", code], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or r.stderr.strip()

    def mdns_out_allowed():
        # Box -> lan client, UDP 5353: does our own announcement leave eth0?
        rcv = subprocess.Popen(["nsenter", "-t", lan, "-n", "python3", "-I", "-c",
                                "import socket\ns=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(('0.0.0.0',5353));s.settimeout(1.5)\n"
                                "try:\n s.recv(64);print('got')\nexcept OSError:print('none')\n"],
                               stdout=subprocess.PIPE, text=True)
        time.sleep(0.3)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.sendto(b"x", ("192.0.2.2", 5353))
        except OSError:
            pass
        out = rcv.communicate(timeout=10)[0].strip()
        return out == "got"

    def expect(label, ssh, mgmt, mdns):
        got_ssh, got_web, got_tls = tcp(lan, "192.0.2.1", 22), tcp(lan, "192.0.2.1", 80), tcp(lan, "192.0.2.1", 443)
        got_mdns = mdns_out_allowed()
        ok = (got_ssh == ssh and got_web == mgmt and got_tls == mgmt and got_mdns == mdns)
        print(("ok   " if ok else "FAIL ") + "%-58s ssh=%s web=%s tls=%s mdns_out=%s" % (label, got_ssh, got_web, got_tls, got_mdns))
        if not ok:
            fails.append(label)
        # The visitor side never changes: portal + HTTPS admin reachable, SSH reset.
        v = (tcp(wifi, "10.0.0.1", 22), tcp(wifi, "10.0.0.1", 80), tcp(wifi, "10.0.0.1", 443))
        if v != ("refused", "open", "open"):
            fails.append(label + " (visitor side %s)" % (v,))
            print("FAIL   visitor side changed:", v)

    setf("uptime", "30.0 10.0\n"); setf("cc", "4\n")
    expect("boot default (profile just loaded, no report)", "open", "dropped", False)
    run_helper()
    expect("no report, 30 s after boot -> recovery window", "open", "dropped", False)
    setf("trust", "trusted\n"); run_helper()
    expect("trusted", "open", "open", True)
    setf("trust", "stopped\n"); run_helper()
    expect("FieldSync stopped at home, same cable -> hold trusted", "open", "open", True)
    setf("cc", "6\n"); setf("uptime", "5000.0 1\n"); run_helper()
    expect("FieldSync stopped, cable replugged -> closed (not trust)", "dropped", "dropped", False)
    setf("trust", "untrusted\n"); run_helper()
    expect("untrusted", "dropped", "dropped", False)
    setf("trust", "stopped\n"); run_helper()
    expect("stopped after untrusted, same cable -> stays closed", "dropped", "dropped", False)
    os.remove(os.path.join(tmp, "trust")); run_helper()
    expect("trust file missing, same cable -> stays closed", "dropped", "dropped", False)
    setf("trust", "nolink\n"); run_helper()
    expect("nolink", "dropped", "dropped", False)
    setf("trust", "trusted\n"); run_helper()
    expect("back home: trusted again", "open", "open", True)
    setf("trust", "garbage\n"); setf("cc", "9\n"); run_helper()
    expect("garbage word + new cable, after window -> closed", "dropped", "dropped", False)
    shutil.rmtree(os.path.join(tmp, "state")); setf("uptime", "100.0 1\n"); run_helper()
    expect("fresh boot (no state), FieldSync dead -> SSH recovery only", "open", "dropped", False)
    setf("uptime", "601.0 1\n"); run_helper()
    expect("recovery window expired -> closed", "dropped", "dropped", False)
    # rate limit in the recovery window: 6/min burst 6 -> some of 12 rapid SYNs dropped
    setf("uptime", "100.0 1\n"); run_helper()
    res = [tcp(lan, "192.0.2.1", 22) for _ in range(12)]
    limited = res.count("dropped") > 0 and res.count("open") >= 1
    print(("ok   " if limited else "FAIL ") + "recovery window SSH is rate-limited: %s" % res)
    if not limited:
        fails.append("rate limit")
    r = subprocess.run(["nft", "list", "chain", "inet", "filter", "forward"], capture_output=True, text=True)
    fwd = "policy drop" in r.stdout
    print(("ok   " if fwd else "FAIL ") + "forward policy drop")
    if not fwd:
        fails.append("forward")
    print("%d failed" % len(fails))
    return 1 if fails else 0


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "--inner":
        return inner(sys.argv[2], sys.argv[3])
    for tool in ("unshare", "nsenter", "nft", "ip"):
        if not shutil.which(tool) and not os.path.exists("/usr/sbin/" + tool):
            print("skip: %s not available" % tool)
            return 0
    import tempfile
    tmp = tempfile.mkdtemp(prefix="pbfw-")
    env = dict(os.environ, PATH=os.environ.get("PATH", "") + ":/usr/sbin:/sbin")
    probe = subprocess.run(["unshare", "--user", "--map-root-user", "--net", "true"], capture_output=True, env=env)
    if probe.returncode:
        print("skip: unprivileged user+net namespaces unavailable")
        return 0
    r = subprocess.run(["unshare", "--user", "--map-root-user", "--net", "--fork", "bash", "-c", INNER, "x", REPO, tmp],
                       env=env, timeout=240)
    shutil.rmtree(tmp, ignore_errors=True)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
