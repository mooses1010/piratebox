#!/usr/bin/env python3
"""Map library: check it, or download missing maps again from their publishers.

  python3 recovery/maps.py verify [FOLDER]     compare with maps-manifest.json (changes nothing)
  python3 recovery/maps.py fetch FOLDER        download what is missing in FOLDER (Internet, hours)
  python3 recovery/maps.py manifest FOLDER     write the list of a complete library (after adding maps)

The catalog (data/utility/maps/library.json, in Git) holds title, place, licence
and source address of every map; maps-manifest.json adds size and SHA-256 of every
file. A download that is not the same picture is refused (--accept-changed keeps it).
Viewing copies of PDFs and very large scans and the previews are made again here,
so they look the same but are not byte-identical: only a backup with the part
"maps" restores the library exactly.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
CATALOG = os.path.join(REPO, "var/www/html/data/utility/maps/library.json")
MANIFEST = os.path.join(REPO, "recovery/maps-manifest.json")
LIVE = "/var/www/html/public/utility/maps/library"
KINDS = ("files", "orig", "thumbs")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def catalog():
    out = load(CATALOG)["maps"]
    for m in out:
        for k in ("file", "original", "thumb"):
            if m.get(k) and (m[k].split("/")[0] not in KINDS or m[k].count("/") != 1):
                raise SystemExit(f"catalog: unexpected path {m[k]!r}")
    return out


def manifest(folder, out=MANIFEST):
    files = {}
    for m in catalog():
        for rel in filter(None, (m["file"], m.get("original"), m["thumb"])):
            p = os.path.join(folder, rel)
            files[rel] = [os.path.getsize(p), sha(p)]
    with open(out + ".new", "w", encoding="utf-8") as f:
        f.write('{"format": 1, "files": {\n' + ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(files.items())) + "\n}}\n")
    os.replace(out + ".new", out)
    print(f"{len(files)} files, {sum(v[0] for v in files.values()) / 1e6:.0f} MB")


def verify(folder, listing=MANIFEST):
    missing, other, files = [], [], load(listing)["files"]
    for rel, (size, digest) in files.items():
        p = os.path.join(folder, rel)
        if not os.path.exists(p):
            missing.append(rel)
        elif os.path.getsize(p) != size or sha(p) != digest:
            other.append(rel)
    for x in missing[:20]:
        print("missing   " + x)
    for x in other[:20]:
        print("different " + x)
    print(f"{len(files)} files: {len(files) - len(missing) - len(other)} identical, {len(missing)} missing, "
          f"{len(other)} different (normal for copies made again by `fetch`)")
    return 1 if missing else 0


def fetch(folder, limit=0, accept_changed=False, listing=MANIFEST, process=None, get=None):
    sys.path.insert(0, os.path.join(REPO, "tools/maplib"))
    import fetch as maplib      # needs python3-pil and poppler-utils, which PirateBox installs
    process, get = process or maplib.process, get or maplib.http_get
    files = load(listing)["files"]
    todo = [m for m in catalog() if not all(os.path.exists(os.path.join(folder, m[k])) for k in ("file", "original", "thumb") if m.get(k))]
    if limit:
        todo = todo[:limit]
    need = sum(files[m[k]][0] for m in todo for k in ("file", "original", "thumb") if m.get(k))
    os.makedirs(folder, exist_ok=True)
    print(f"{len(todo)} maps to get, about {need / 1e6:.0f} MB")
    if shutil.disk_usage(folder).free < need * 1.2 + 5e8:
        raise SystemExit("not enough room")
    failed = 0
    for i, m in enumerate(todo, 1):
        try:
            raw = get(m["url"], min_gap=2.0)
            want = files[m.get("original") or m["file"]][1]
            # A huge scan whose original was not kept has no listed source file.
            known = bool(m.get("original")) or m["bytes"] == m["bytes_original"]
            if (hashlib.sha256(raw).hexdigest() != want if known else len(raw) != m["bytes_original"]) and not accept_changed:
                raise ValueError("the publisher's file has changed; look at it, then use --accept-changed")
            with tempfile.TemporaryDirectory(dir=folder, prefix=".new-") as tmp:
                os.mkdir(tmp + "/in")
                maplib.http_get = lambda *a, **k: raw      # already downloaded and checked
                try:
                    rec = process(m, tmp + "/out", tmp + "/in")
                finally:
                    maplib.http_get = get
                if any(rec.get(k) != m.get(k) for k in ("file", "original", "thumb")):
                    raise ValueError("the file type has changed")
                for k in ("original", "thumb", "file"):
                    if m.get(k):
                        os.makedirs(os.path.dirname(os.path.join(folder, m[k])), exist_ok=True)
                        os.chmod(os.path.join(tmp, "out", m[k]), 0o644)
                        os.replace(os.path.join(tmp, "out", m[k]), os.path.join(folder, m[k]))
            print(f"{i}/{len(todo)} ok {m['id']}", flush=True)
        except Exception as e:  # noqa: BLE001 - one lost map must not stop the others
            failed += 1
            print(f"{i}/{len(todo)} FAILED {m['id']}: {e}  ({m['url']})", flush=True)
    print(f"{len(todo) - failed} fetched, {failed} failed. Run again to retry; then copy the folder to {LIVE}")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["verify", "fetch", "manifest"])
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--limit", type=int, default=0, help="at most this many maps")
    ap.add_argument("--accept-changed", action="store_true")
    a = ap.parse_args()
    if a.command == "verify":
        return verify(a.folder or LIVE)
    if not a.folder:
        ap.error("give the folder")
    return fetch(a.folder, a.limit, a.accept_changed) if a.command == "fetch" else manifest(a.folder)


if __name__ == "__main__":
    sys.exit(main())
