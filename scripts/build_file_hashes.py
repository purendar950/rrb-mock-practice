#!/usr/bin/env python3
"""Stamp a per-file content-hash manifest into updates.json.

Run at deploy time (see .github/workflows/deploy-pages.yml), not committed.

The app requests lazy data files as  <file>?h=<hash>.  A file's URL therefore
only changes when *that file's* content changes, so the service worker keeps
every unchanged bundle/chunk cached across data syncs instead of re-downloading
everything whenever the global updates "version" is bumped.

Manifest shape:  updates.json -> "files": { "<path>": ["<sha1[:10]>", <bytes>], ... }
"""
import hashlib
import json
import os
import sys


def collect(repo):
    out = {}
    for name in sorted(os.listdir(repo)):
        if name.startswith("data-") and name.endswith(".js"):
            out[name] = os.path.join(repo, name)
    chunks = os.path.join(repo, "chunks")
    for root, _dirs, files in os.walk(chunks):
        for fn in sorted(files):
            if fn.endswith(".js"):
                full = os.path.join(root, fn)
                out[os.path.relpath(full, repo).replace(os.sep, "/")] = full
    return out


def main():
    repo = sys.argv[1] if len(sys.argv) > 1 else "."
    upd_path = os.path.join(repo, "updates.json")
    with open(upd_path, "r", encoding="utf-8") as f:
        upd = json.load(f)
    files = {}
    for rel, full in collect(repo).items():
        h = hashlib.sha1()
        with open(full, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        files[rel] = [h.hexdigest()[:10], os.path.getsize(full)]
    upd["files"] = files
    with open(upd_path, "w", encoding="utf-8") as f:
        json.dump(upd, f, ensure_ascii=False, separators=(",", ":"))
    print(f"stamped {len(files)} file hashes into updates.json")


if __name__ == "__main__":
    main()
