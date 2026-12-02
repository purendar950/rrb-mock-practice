#!/usr/bin/env python3
"""Fetch SSC exam-wise mocks and chapter-wise GK + Computer PYQs from MockMatrixHub.

Reuses TokenManager and atomic HTTP caching helpers from fetch_railway_data.py.
Credentials must be passed at runtime (--email/--password or MMH_EMAIL/MMH_PASSWORD env vars).
"""
import argparse
import concurrent.futures
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from fetch_railway_data import (  # noqa: E402
    DATA_BASE,
    SITE_URL,
    TokenManager,
    fetch_api_cached,
    fetch_public_json,
)

CHAPTER_CATALOG_IDS = {"ssc-sub", "exam-ssc-sub", "ssc-sub-top"}


def _walk_mock_lists(node: object, path: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], list[dict]]]:
    out = []
    if isinstance(node, list):
        if node and isinstance(node[0], dict) and "id" in node[0]:
            out.append((path, node))
        return out
    if isinstance(node, dict):
        for k, v in node.items():
            out.extend(_walk_mock_lists(v, path + (str(k),)))
    return out


def collect_ssc_exam_mocks(exam_filter: set[str] | None = None) -> list[dict]:
    sj = fetch_public_json(f"{SITE_URL}/data/exams/ssc.json")
    mocks = []
    seen = set()
    for it in sj.get("items", []):
        eid = it.get("id", "")
        if it.get("comingSoon") or not eid or eid in CHAPTER_CATALOG_IDS:
            continue
        if exam_filter and eid not in exam_filter:
            continue
        df = it.get("data") or f"{eid}-data.json"
        url = df if df.startswith("http") else f"{DATA_BASE}{df}"
        d = fetch_public_json(url)
        for path, arr in _walk_mock_lists(d.get("data", {})):
            # 3-level: (tier, year, category); 4-level: (group, tier, year, category)
            if len(path) >= 4:
                group, tier, yr, cat_key = path[0], path[1], path[2], path[-1]
            elif len(path) == 3:
                group, tier, yr, cat_key = "", path[0], path[1], path[2]
            else:
                group, tier, yr, cat_key = "", "/".join(path[:-1]), "", (path[-1] if path else "")
            for m in arr:
                mid = m.get("id")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                mocks.append({
                    "exam_id": eid,
                    "exam_title": it.get("title", eid),
                    "group": group,
                    "tier": tier,
                    "year": str(yr),
                    "category": cat_key,
                    "mock_id": mid,
                    "mock_title": m.get("title", mid),
                    "mock_type": m.get("type", "free"),
                    "release_date": m.get("releaseDate", ""),
                    "qs": m.get("qs"),
                    "time": m.get("time", ""),
                    "marks": m.get("marks"),
                })
    return mocks


def compute_part_names(node: dict, default_cfg: dict) -> list[str]:
    parts = node.get("parts")
    if isinstance(parts, list) and parts:
        return [str(p if isinstance(p, str) else f"PART-{i + 1}") for i, p in enumerate(parts)]
    tq = int(node.get("totalQs") or node.get("qs") or 0)
    pq = int(node.get("partQs") or default_cfg.get("partQs") or 25)
    merge_last = bool(node.get("mergeLast", default_cfg.get("mergeLast", False)))
    merge_thresh = int(node.get("mergeThreshold") or default_cfg.get("mergeThreshold") or 15)
    n_parts = tq // pq
    rem = tq % pq
    if rem > 0:
        if n_parts == 0:
            n_parts = 1
        elif merge_last and rem < merge_thresh:
            pass
        else:
            n_parts += 1
    if n_parts <= 0:
        n_parts = 1
    return [f"PART-{i}" for i in range(1, n_parts + 1)]


def _walk_chapter_leaves(
    node: object,
    source: str,
    year: str,
    subject: str,
    exam_folder: str,
    default_cfg: dict,
    path: tuple[str, ...] = (),
) -> list[dict]:
    items = []
    if not isinstance(node, dict):
        return items
    if "id" in node and ("parts" in node or "totalQs" in node or "qs" in node):
        qid = node["id"]
        grp = path[0] if path else ""
        sub = path[1] if len(path) > 1 else (path[0] if path else node.get("title", qid))
        tq = int(node.get("totalQs") or node.get("qs") or 0)
        for pname in compute_part_names(node, default_cfg):
            items.append({
                "source": source,
                "exam_folder": exam_folder,
                "subject": subject,
                "year": str(year),
                "group": grp,
                "subtopic": sub,
                "quiz_id": qid,
                "title": node.get("title", qid),
                "type": node.get("type", "free"),
                "catalog_total": tq,
                "part": pname,
            })
        return items
    for k, v in node.items():
        if isinstance(v, dict):
            items.extend(_walk_chapter_leaves(v, source, year, subject, exam_folder, default_cfg, path + (str(k),)))
    return items


def collect_ssc_chapter_parts(subjects: tuple[str, ...]) -> list[dict]:
    items = []
    seen_parts = set()

    def add_parts(parts: list[dict]) -> None:
        for p in parts:
            key = (p["quiz_id"], p["part"])
            if key not in seen_parts:
                seen_parts.add(key)
                items.append(p)

    # 1) All Exams Together chapter-wise catalog (ssc-sub)
    sub_meta = fetch_public_json(f"{DATA_BASE}ssc-sub-data.json")
    for yr_label, fname in (sub_meta.get("yearFiles") or {}).items():
        url = fname if fname.startswith("http") else f"{DATA_BASE}{fname.lstrip('/')}"
        yd = fetch_public_json(url)
        yr = str(yd.get("year") or yr_label)
        cfg = (yd.get("config") or {}).get("default", {})
        yr_node = yd.get(yr, yd.get("data", {}).get(yr, {}))
        for subj in subjects:
            if subj in yr_node:
                add_parts(_walk_chapter_leaves(yr_node[subj], "ssc-sub", yr, subj, "", cfg))

    # 2) Exam-wise chapter folders (exam-ssc-sub)
    esub = fetch_public_json(f"{DATA_BASE}exam-ssc-sub-data.json")
    for yr_label, files_by_exam in (esub.get("files") or {}).items():
        if not isinstance(files_by_exam, dict):
            continue
        for ex_id, fname in files_by_exam.items():
            url = fname if fname.startswith("http") else f"{DATA_BASE}{fname.lstrip('/')}"
            fd = fetch_public_json(url)
            yr = str(fd.get("year") or yr_label)
            cfg = (fd.get("config") or {}).get("default", {})
            node = fd.get(yr, fd.get("data", {}))
            for subj in subjects:
                if subj in node:
                    add_parts(_walk_chapter_leaves(node[subj], "exam-ssc-sub", yr, subj, ex_id, cfg))

    return items


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", default=os.environ.get("MMH_EMAIL", ""))
    ap.add_argument("--password", default=os.environ.get("MMH_PASSWORD", ""))
    ap.add_argument("--cache-dir", default="ssc-cache")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--subjects", default="General Awareness,Computer")
    ap.add_argument("--exams", default="")
    ap.add_argument("--skip-exams", action="store_true")
    ap.add_argument("--skip-chapters", action="store_true")
    args = ap.parse_args()

    if not args.email or not args.password:
        ap.error("--email/--password (or MMH_EMAIL/MMH_PASSWORD) required.")

    os.makedirs(args.cache_dir, exist_ok=True)
    tm = TokenManager(args.email, args.password)
    tm.login()
    print("Authenticated OK.", flush=True)

    manifest = {"exam_mocks": [], "chapter_parts": [], "errors": []}

    if not args.skip_exams:
        exam_filter = {e.strip() for e in args.exams.split(",") if e.strip()} or None
        mocks = collect_ssc_exam_mocks(exam_filter)
        manifest["exam_mocks"] = mocks
        print(f"SSC exam-wise catalog: {len(mocks)} mocks across {len({m['exam_id'] for m in mocks})} exams.", flush=True)
        done = cached = errs = 0

        def work_mock(m):
            cpath = os.path.join(args.cache_dir, "mocks", f"{m['mock_id']}.json")
            status, _, err = fetch_api_cached(tm, m["mock_id"], cpath)
            return m, status, err

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            for m, status, err in ex.map(work_mock, mocks):
                done += 1
                if status == "cached":
                    cached += 1
                elif status == "error":
                    errs += 1
                    manifest["errors"].append({"kind": "mock", "id": m["mock_id"], "error": err})
                if done % 50 == 0 or done == len(mocks):
                    print(f"  Mocks: {done}/{len(mocks)} (cached={cached}, errors={errs})", flush=True)

    if not args.skip_chapters:
        subjects = tuple(s.strip() for s in args.subjects.split(",") if s.strip())
        parts = collect_ssc_chapter_parts(subjects)
        manifest["chapter_parts"] = parts
        print(
            f"SSC chapter-wise catalog ({', '.join(subjects)}): {len(parts)} parts across {len({p['quiz_id'] for p in parts})} quizzes.",
            flush=True,
        )
        done = cached = errs = 0

        def work_part(p):
            cpath = os.path.join(args.cache_dir, "chapters", f"{p['quiz_id']}__{p['part']}.json")
            status, _, err = fetch_api_cached(tm, p["quiz_id"], cpath, section=p["part"])
            return p, status, err

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            for p, status, err in ex.map(work_part, parts):
                done += 1
                if status == "cached":
                    cached += 1
                elif status == "error":
                    errs += 1
                    manifest["errors"].append({
                        "kind": "chapter",
                        "source": p["source"],
                        "exam_folder": p["exam_folder"],
                        "id": p["quiz_id"],
                        "part": p["part"],
                        "error": err,
                    })
                if done % 100 == 0 or done == len(parts):
                    print(f"  Chapters: {done}/{len(parts)} (cached={cached}, errors={errs})", flush=True)

    man_path = os.path.join(args.cache_dir, "manifest.json")
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"Saved manifest to {man_path}. Total errors: {len(manifest['errors'])}", flush=True)
    if manifest["errors"]:
        for e in manifest["errors"][:20]:
            print("  ERR:", e, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
