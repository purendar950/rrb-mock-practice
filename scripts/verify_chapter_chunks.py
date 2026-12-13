#!/usr/bin/env python3
"""Verify chunks/chapterwise/** the same way the app loads them.

For every quiz in every index.js it loads only the files the app would load for that quiz
(its shards via quizShards, or the single chapter chunk) and checks that every question of the
quiz is present. Also fails on missing or orphaned chunk files and on questions living in more
than one shard (which would duplicate bytes).

Usage: python3 scripts/verify_chapter_chunks.py [repo_dir]
Exit status 1 on any problem (used by .github/workflows/deploy-pages.yml).
"""
from __future__ import annotations

import json
import os
import sys

_DEC = json.JSONDecoder()


def parse_assignment(path: str, marker: str):
    with open(path, "r", encoding="utf-8") as f:
        s = f.read()
    i = s.index(marker) + len(marker)
    value, _ = _DEC.raw_decode(s[i:].lstrip())
    return value


def verify_dir(root: str, d: str) -> list[str]:
    errs: list[str] = []
    idx = parse_assignment(os.path.join(d, "index.js"), "var d=")
    files = set(idx.get("chunkFiles", {}).values())
    shards = idx.get("chunkShards") or {}
    for names in shards.values():
        files.update(names)
    on_disk = {f for f in os.listdir(d) if f.endswith(".js") and f != "index.js"}
    for f in sorted(files - on_disk):
        errs.append(f"{d}: referenced file missing: {f}")
    # chapters that are sharded reference their first shard in chunkFiles; everything else on disk is an orphan
    for f in sorted(on_disk - files):
        errs.append(f"{d}: orphan chunk file not referenced by index.js: {f}")
    cache: dict[str, set[str]] = {}

    def qids_of(fn: str) -> set[str]:
        if fn not in cache:
            cache[fn] = set(parse_assignment(os.path.join(d, fn), "var q=").keys())
        return cache[fn]

    known = set(idx.get("qhashes", {}).keys())
    quiz_shards = idx.get("quizShards") or {}
    # A question may legitimately appear in several *different* chapters, but inside one sharded
    # chapter it must live in exactly one shard (otherwise the shard split just duplicates bytes).
    for ck, names in shards.items():
        seen_in: dict[str, str] = {}
        for fn in names:
            if fn not in on_disk:
                continue
            for qid in qids_of(fn):
                if qid in seen_in and seen_in[qid] != fn:
                    errs.append(f"{d}: {qid} duplicated in {seen_in[qid]} and {fn} (chapter {ck})")
                seen_in[qid] = fn
    for qz in idx.get("quizzes", []):
        sb = str(qz.get("sb") or "").strip()
        ck_candidates = [k for k in idx.get("chunkFiles", {}) if k.endswith("::" + str(qz.get("c") or "").strip())]
        ck = f"{sb}::{str(qz.get('c') or '').strip()}"
        if ck not in idx.get("chunkFiles", {}):
            ck = ck_candidates[0] if ck_candidates else ck
        if ck not in idx.get("chunkFiles", {}):
            errs.append(f"{d}: quiz {qz.get('id')} has no chunk key {ck}")
            continue
        need = {str(q) for p in qz.get("parts") or [] for q in p.get("qids") or [] if q and str(q) in known}
        if ck in shards:
            sel = quiz_shards.get(str(qz.get("id")))
            if sel is None:
                sel = list(range(len(shards[ck])))
            names = [shards[ck][i] for i in sel if i < len(shards[ck])]
        else:
            names = [idx["chunkFiles"][ck]]
        have: set[str] = set()
        for fn in names:
            if fn in on_disk:
                have |= qids_of(fn)
        miss = need - have
        if miss:
            errs.append(f"{d}: quiz {qz.get('id')} is missing {len(miss)} question(s) after loading {names}")
    return errs


def main() -> int:
    root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
    base = os.path.join(root, "chunks", "chapterwise")
    errs: list[str] = []
    n = 0
    for dirpath, _dn, fns in os.walk(base):
        if "index.js" in fns:
            n += 1
            errs += verify_dir(root, dirpath)
    for e in errs[:50]:
        print("ERROR", e)
    print(f"checked {n} chapterwise banks, {len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
