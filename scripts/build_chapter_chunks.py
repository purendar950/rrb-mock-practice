#!/usr/bin/env python3
"""Split monolithic chapter-wise data-*.js bundles into lightweight index.js + per-chapter chunks.

Original data-*.js files are only build inputs (they are not published; see deploy-pages.yml).
Each generated directory under chunks/chapterwise/<board>/<subj>/ contains:
  - index.js: lightweight { quizzes, qCount, qhashes, chunkBase, chunkFiles, chunkShards, quizShards, qbank: {} }
  - cNNN_<slug>.js: per-chapter qbank chunk merging cleanly into window[GLOBAL_KEY].qbank
  - cNNN_<slug>_sNN.js: for big chapters (> SHARD_MIN_QIDS questions) the chapter is split into
    shards of ~SHARD_TARGET_QS questions. Every question lives in exactly ONE shard (no duplication),
    and index.js carries quizShards[quizId] = [shard indexes] so opening one quiz loads only the shards
    that hold its questions. Questions of the smallest quizzes are packed together first so small
    quizzes touch few shards.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys

# Chapters with more unique questions than this are split into shards.
SHARD_MIN_QIDS = 180
# The SSC AI quiz bank is loaded as a whole (live fetch / full bundle), so it is never sharded.
NO_SHARD_BOARDS = {"sscai"}
# Target questions per shard (~120 questions is roughly 250-300 KB raw / ~70 KB gzipped).
SHARD_TARGET_QS = 120

CHAPTER_BUNDLES = [
    ("rrb", "gk",        "data-chapter-gk.js",            "MMH_CHAPTER_GK",            "GK"),
    ("rrb", "sci",       "data-chapter-sci.js",           "MMH_CHAPTER_SCI",           "Science"),
    ("rrb", "comp",      "data-chapter-comp.js",          "MMH_CHAPTER_COMP",          "Computer"),
    ("rrb", "math",      "data-chapter-math.js",          "MMH_CHAPTER_MATH",          "Math"),
    ("rrb", "reasoning", "data-chapter-reasoning.js",     "MMH_CHAPTER_REASONING",     "Reasoning"),
    ("ssc", "gk",        "data-ssc-chapter-gk.js",        "MMH_SSC_CHAPTER_GK",        "GK"),
    ("ssc", "comp",      "data-ssc-chapter-comp.js",      "MMH_SSC_CHAPTER_COMP",      "Computer"),
    ("ssc", "math",      "data-ssc-chapter-math.js",      "MMH_SSC_CHAPTER_MATH",      "Math"),
    ("ssc", "reasoning", "data-ssc-chapter-reasoning.js", "MMH_SSC_CHAPTER_REASONING", "Reasoning"),
    ("ssc", "english",   "data-ssc-chapter-english.js",   "MMH_SSC_CHAPTER_ENGLISH",   "English"),
    ("sscai", "gk",      "data-ssc-ai-quiz.js",           "MMH_SSC_AI_QUIZ",           "GK"),
]

TAG_RE = re.compile(r"\[(?:RRB|RPF|SSC|IB|DSSSB|Delhi\s+Police)[^\]]+\]", re.I)
HTML_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
SLUG_RE = re.compile(r"[^A-Za-z0-9]+")


def fnv64_hex(s: str) -> str:
    """Exact port of JS fnv64Hex(s) in index.html."""
    h1 = 0x811C9DC5
    h2 = 0x811C9DC5 ^ 0x9E3779B9
    for b in s.encode("utf-8"):
        h1 = ((h1 ^ b) * 0x01000193) & 0xFFFFFFFF
        h2 = ((h2 + b) * 0x85EBCA6B) & 0xFFFFFFFF
    return (f"{h1:08x}{h2:08x}")[:12]


def norm_stem(q: dict) -> str:
    raw = q.get("q") or q.get("qh") or q.get("en") or q.get("hi") or ""
    s = TAG_RE.sub("", str(raw))
    s = HTML_RE.sub("", s)
    return WS_RE.sub(" ", s).strip().lower()


def read_bundle_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read().strip()
    eq = raw.find("=")
    if eq < 0:
        raise ValueError(f"Invalid JS bundle format (missing '='): {path}")
    payload = raw[eq + 1 :].rstrip("; \t\r\n")
    obj = json.loads(payload)
    if not isinstance(obj, dict) or not isinstance(obj.get("quizzes"), list):
        raise ValueError(f"Unexpected chapter bundle structure in {path}")
    return obj


def safe_slug(text: str, idx: int) -> str:
    base = SLUG_RE.sub("_", text or "").strip("_")[:48] or "chapter"
    h = hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:6]
    return f"c{idx:03d}_{base}_{h}.js"


def quiz_qids(qz: dict) -> list[str]:
    out: list[str] = []
    for p in qz.get("parts") or []:
        for qid in p.get("qids") or []:
            if qid:
                out.append(str(qid))
    return out


def plan_shards(chapter_quizzes: list[dict], qbank: dict) -> tuple[list[list[str]], dict[str, list[int]]]:
    """Split one chapter into shards. Returns (shards, quizShards).

    shards: list of qid lists; every qid appears in exactly one shard.
    quizShards: quiz id -> sorted shard indexes holding that quiz's questions.
    """
    # Smallest quizzes first (stable) so their questions end up contiguous in few shards;
    # big "All Mixed" quizzes then reuse whatever is left (they need most shards anyway).
    ordered = sorted(chapter_quizzes, key=lambda z: len(quiz_qids(z)))
    seen: dict[str, None] = {}
    for qz in ordered:
        for qid in quiz_qids(qz):
            if qid in qbank:
                seen.setdefault(qid, None)
    qids = list(seen)
    n = len(qids)
    count = max(1, math.ceil(n / SHARD_TARGET_QS))
    size = max(1, math.ceil(n / count))
    shards = [qids[i : i + size] for i in range(0, n, size)]
    where = {qid: i // size for i, qid in enumerate(qids)}
    quiz_shards: dict[str, list[int]] = {}
    for qz in chapter_quizzes:
        zid = str(qz.get("id") or "")
        if not zid:
            continue
        quiz_shards[zid] = sorted({where[q] for q in quiz_qids(qz) if q in where})
    return shards, quiz_shards


def chunk_js(global_key: str, sub_qb: dict, ck: str, shard_file: str | None = None) -> str:
    """JS body for a chapter chunk, or for one shard when shard_file is given."""
    mark = (
        f"g._loadedChunks[{json.dumps(ck, ensure_ascii=False)}]=1;"
        if shard_file is None
        else f"if(!g._loadedShards)g._loadedShards={{}};g._loadedShards[{json.dumps(shard_file)}]=1;"
    )
    return (
        "(function(){var q="
        + json.dumps(sub_qb, ensure_ascii=False, separators=(",", ":"))
        + f";var g=window.{global_key}||(window.{global_key}={{quizzes:[],qbank:{{}}}});"
        + "if(!g.qbank)g.qbank={};"
        + "for(var k in q)if(Object.prototype.hasOwnProperty.call(q,k))g.qbank[k]=q[k];"
        + "if(!g._loadedChunks)g._loadedChunks={};"
        + mark
        + "})();"
    )


def build_one_bundle(repo_dir: str, board: str, subj_slug: str, filename: str, global_key: str, default_sb: str) -> dict | None:
    src_path = os.path.join(repo_dir, filename)
    if not os.path.exists(src_path):
        return None
    obj = read_bundle_json(src_path)
    quizzes = obj.get("quizzes", [])
    qbank = obj.get("qbank") or {}

    rel_base = f"chunks/chapterwise/{board}/{subj_slug}/"
    out_dir = os.path.join(repo_dir, "chunks", "chapterwise", board, subj_slug)
    os.makedirs(out_dir, exist_ok=True)

    # Group referenced QIDs per (sb, c) chapter key so each chapter chunk is self-contained.
    # dict-based (insertion ordered) so output is deterministic between runs.
    chap_qids: dict[str, dict[str, None]] = {}
    chap_quizzes: dict[str, list[dict]] = {}
    for qz in quizzes:
        sb = str(qz.get("sb") or default_sb).strip()
        chap = str(qz.get("c") or "").strip()
        ck = f"{sb}::{chap}"
        chap_qids.setdefault(ck, {})
        chap_quizzes.setdefault(ck, []).append(qz)
        for qid in quiz_qids(qz):
            chap_qids[ck].setdefault(qid, None)
    chap_order = list(chap_qids)

    chunk_files: dict[str, str] = {}
    chunk_shards: dict[str, list[str]] = {}
    quiz_shards: dict[str, list[int]] = {}
    expected_names = {"index.js"}
    chunk_bytes_total = 0
    shard_count = 0

    for idx, ck in enumerate(chap_order, start=1):
        fname = safe_slug(ck, idx)
        present = [qid for qid in chap_qids[ck] if qid in qbank]
        if len(present) > SHARD_MIN_QIDS and board not in NO_SHARD_BOARDS:
            shards, qz_map = plan_shards(chap_quizzes[ck], qbank)
            base = fname[:-3]
            names = [f"{base}_s{i:02d}.js" for i in range(len(shards))]
            for sname, sq in zip(names, shards):
                expected_names.add(sname)
                body = chunk_js(global_key, {qid: qbank[qid] for qid in sq}, ck, sname)
                with open(os.path.join(out_dir, sname), "w", encoding="utf-8") as f:
                    f.write(body)
                chunk_bytes_total += len(body.encode("utf-8"))
            chunk_files[ck] = names[0]  # keeps every chapter key present in chunkFiles
            chunk_shards[ck] = names
            quiz_shards.update(qz_map)
            shard_count += len(names)
            continue
        expected_names.add(fname)
        chunk_files[ck] = fname
        body = chunk_js(global_key, {qid: qbank[qid] for qid in present}, ck)
        with open(os.path.join(out_dir, fname), "w", encoding="utf-8") as f:
            f.write(body)
        chunk_bytes_total += len(body.encode("utf-8"))

    # Remove stale chunk files if chapters were renamed/deleted upstream or became sharded
    for existing in os.listdir(out_dir):
        if existing.endswith(".js") and existing not in expected_names:
            try:
                os.remove(os.path.join(out_dir, existing))
            except OSError:
                pass

    qhashes = {}
    for qid, q in qbank.items():
        if isinstance(q, dict):
            qhashes[qid] = fnv64_hex(norm_stem(q))

    index_payload = {
        "quizzes": quizzes,
        "qCount": len(qbank),
        "qhashes": qhashes,
        "chunkBase": rel_base,
        "chunkFiles": chunk_files,
    }
    if chunk_shards:
        index_payload["chunkShards"] = chunk_shards
        index_payload["quizShards"] = quiz_shards
    idx_path = os.path.join(out_dir, "index.js")
    idx_js = (
        "(function(){var d="
        + json.dumps(index_payload, ensure_ascii=False, separators=(",", ":"))
        + f";var c=window.{global_key};"
        + "d.qbank=(c&&c.qbank)?c.qbank:{};"
        + "if(c&&c._loadedChunks)d._loadedChunks=c._loadedChunks;"
        + "if(c&&c._loadedShards)d._loadedShards=c._loadedShards;"
        + "if(c&&c._fullLoaded)d._fullLoaded=true;"
        + f"window.{global_key}=d;"
        + "})();"
    )
    with open(idx_path, "w", encoding="utf-8") as f:
        f.write(idx_js)

    return {
        "file": filename,
        "indexRel": rel_base + "index.js",
        "indexBytes": len(idx_js.encode("utf-8")),
        "srcBytes": os.path.getsize(src_path),
        "chapters": len(chap_order),
        "shards": shard_count,
        "chunksBytes": chunk_bytes_total,
    }


def build_chapter_chunks(repo_dir: str, only_files: set[str] | None = None) -> list[dict]:
    results = []
    for board, subj_slug, filename, global_key, default_sb in CHAPTER_BUNDLES:
        if only_files is not None and filename not in only_files:
            continue
        res = build_one_bundle(repo_dir, board, subj_slug, filename, global_key, default_sb)
        if res:
            results.append(res)
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="Build lightweight chapterwise indexes and per-chapter chunks.")
    ap.add_argument("--repo-dir", default=".", help="Repository root directory")
    ap.add_argument("--files", nargs="*", help="Optional subset of data-*.js filenames to rebuild")
    args = ap.parse_args()
    only = set(args.files) if args.files else None
    results = build_chapter_chunks(os.path.abspath(args.repo_dir), only)
    for r in results:
        print(
            f"{r['file']:30s} -> {r['indexRel']:40s} "
            f"idx={r['indexBytes']/1e3:6.1f}KB (was {r['srcBytes']/1e6:5.2f}MB) · {r['chapters']} chapters · {r['shards']} shards",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
