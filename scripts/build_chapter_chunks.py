#!/usr/bin/env python3
"""Split monolithic chapter-wise data-*.js bundles into lightweight index.js + per-chapter chunks.

Original data-*.js files are kept untouched so offline packs and existing scripts keep working.
Each generated directory under chunks/chapterwise/<board>/<subj>/ contains:
  - index.js: lightweight { quizzes, qCount, qhashes, chunkBase, chunkFiles, qbank: {} }
  - chap_NNN_<slug>.js: per-chapter qbank chunk merging cleanly into window[GLOBAL_KEY].qbank
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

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

    # Group referenced QIDs per (sb, c) chapter key so each chapter chunk is self-contained
    chap_qids: dict[str, set[str]] = {}
    chap_order: list[str] = []
    for qz in quizzes:
        sb = str(qz.get("sb") or default_sb).strip()
        chap = str(qz.get("c") or "").strip()
        ck = f"{sb}::{chap}"
        if ck not in chap_qids:
            chap_qids[ck] = set()
            chap_order.append(ck)
        for p in qz.get("parts") or []:
            for qid in p.get("qids") or []:
                if qid:
                    chap_qids[ck].add(str(qid))

    chunk_files: dict[str, str] = {}
    expected_names = {"index.js"}
    chunk_bytes_total = 0

    for idx, ck in enumerate(chap_order, start=1):
        fname = safe_slug(ck, idx)
        expected_names.add(fname)
        chunk_files[ck] = fname
        sub_qb = {qid: qbank[qid] for qid in chap_qids[ck] if qid in qbank}
        out_path = os.path.join(out_dir, fname)
        body = (
            "(function(){var q="
            + json.dumps(sub_qb, ensure_ascii=False, separators=(",", ":"))
            + f";var g=window.{global_key}||(window.{global_key}={{quizzes:[],qbank:{{}}}});"
            + "if(!g.qbank)g.qbank={};"
            + "for(var k in q)if(Object.prototype.hasOwnProperty.call(q,k))g.qbank[k]=q[k];"
            + "if(!g._loadedChunks)g._loadedChunks={};"
            + f"g._loadedChunks[{json.dumps(ck, ensure_ascii=False)}]=1;"
            + "})();"
        )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(body)
        chunk_bytes_total += len(body.encode("utf-8"))

    # Remove stale chapter chunk files if chapters were renamed/deleted upstream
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
    idx_path = os.path.join(out_dir, "index.js")
    idx_js = (
        "(function(){var d="
        + json.dumps(index_payload, ensure_ascii=False, separators=(",", ":"))
        + f";var c=window.{global_key};"
        + "d.qbank=(c&&c.qbank)?c.qbank:{};"
        + "if(c&&c._loadedChunks)d._loadedChunks=c._loadedChunks;"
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
            f"idx={r['indexBytes']/1e3:6.1f}KB (was {r['srcBytes']/1e6:5.2f}MB) · {r['chapters']} chunks",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
