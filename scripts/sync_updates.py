#!/usr/bin/env python3
"""Incremental multi-board & multi-subject sync + delta-merge for MockMatrixHub -> GitHub Pages.

Watches ALL boards in `data/exams/boards.json` (`railway`, `ssc`, `ib`, `dsssb`, `state`, ...):
- Non-Math bundles:
    data-examwise.js / data-chapter-gk.js / data-chapter-sci.js
    data-ssc-examwise.js / data-ssc-chapter-gk.js / data-ssc-chapter-comp.js
- Lazy Maths companion bundles (full formulas, SVG geometry diagrams & option images):
    data-examwise-math.js / data-chapter-math.js
    data-ssc-examwise-math.js / data-ssc-chapter-math.js
- Extra unlocked boards (`IB`, `DSSSB`, `State`, ...):
    data-board-<id>.js

1. Fetches only PUBLIC catalog JSONs (no auth) and compares against `catalog-snapshot.json`.
2. Exits immediately (~3-5s) with zero Auth API calls when catalog is unchanged & Math is bootstrapped.
3. On Math bootstrap or new exams/mocks/chapter Qs, logs in via MMH_EMAIL / MMH_PASSWORD,
   fetches ONLY needed IDs, merges deltas cleanly into affected bundles, refreshes
   `catalog-snapshot.json` & `updates.json`, and keeps external image CDN URLs intact.
"""
import argparse
import concurrent.futures
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
import re
import sys
import tempfile
import time
import urllib.error

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import fetch_railway_data as _fr  # noqa: E402
import fetch_ssc_data as _fs  # noqa: E402
from fetch_railway_data import (  # noqa: E402
    DATA_BASE,
    SITE_URL,
    TokenManager,
    fetch_api_cached,
)
from fetch_ssc_data import (  # noqa: E402
    CHAPTER_CATALOG_IDS as SSC_CH_IDS,
    _walk_mock_lists,
    collect_ssc_chapter_parts,
    collect_ssc_exam_mocks,
)
from build_railway_outputs import (  # noqa: E402
    EXAM_META as RRB_EXAM_META,
    classify_exam_question as classify_rrb_exam_q,
    extract_question_record,
    natural_part_key,
    row_to_viewer_q,
)
from build_ssc_outputs import (  # noqa: E402
    SSC_EXAM_META,
    classify_ssc_question as classify_ssc_exam_q,
    _year_num,
)

IST = timezone(timedelta(hours=5, minutes=30))

RRB_DEFAULT_ICONS = {
    "ntpc-ug": "🚆",
    "ntpcg": "🎓",
    "group-d": "👥",
    "rrb-technician-gr3": "⚙️",
    "alp": "🛠️",
    "rrb-je": "📐",
    "rrb-technician-gr1": "📡",
    "rrb-section-controller": "🚦",
    "rrb-station-master": "🏛️",
    "rpf-constable": "🛡️",
    "rpf-si": "👮",
}
SSC_DEFAULT_ICONS = {
    "cgl": "🎓",
    "gd": "🛡️",
    "selection-post": "🪪",
    "chsl": "📓",
    "mts": "💼",
    "steno": "⌨️",
    "cpo": "🚓",
}
BOARD_DEFAULTS = {
    "railway": {"id": "rrb", "label": "Railway (RRB)", "short": "RRB", "emoji": "🚂"},
    "ssc": {"id": "ssc", "label": "SSC (CGL · CHSL · GD)", "short": "SSC", "emoji": "🏛️"},
    "ib": {"id": "ib", "label": "IB Exams", "short": "IB", "emoji": "🕵️"},
    "dsssb": {"id": "dsssb", "label": "DSSSB Exams", "short": "DSSSB", "emoji": "📋"},
    "state": {"id": "state", "label": "State Exams", "short": "State", "emoji": "🗺️"},
}

MATH_PREFIXES_LOWER = {
    "age problems", "ages", "problems based on ages", "problems on ages",
    "algebra", "average", "boat and stream", "compound interest (ci)",
    "coordinate geometry", "data interpretation (di)", "data interpretation",
    "decimal and fraction", "decimal and fractions", "fractions", "discount",
    "elementary statistics", "statistics", "geometry", "height and distance",
    "lcm and hcf", "hcf and lcm", "linear equations", "logarithms",
    "mensuration", "mensuration (2d)", "mensuration (3d)",
    "mixture and alligation", "number system", "partnership", "percentage",
    "permutation and combination", "pipe and cistern", "pipes and cisterns",
    "powers and exponents", "probability", "problems on trains",
    "profit and loss", "progression", "quadratic equations",
    "ratio and proportion", "set relation and function", "simple interest (si)",
    "simplification", "simplification and approximation", "square and cube root",
    "surds and indices", "time and work", "time speed and distance", "trigonometry",
}

REASONING_HINTS_LOWER = {
    "analogy", "number analogy", "letter analogy", "word analogy", "coding & decoding",
    "coding and decoding", "number series", "letter series", "alphanumeric series",
    "letter & alphanumeric series", "missing number", "odd one out", "classification",
    "syllogism", "venn diagram", "direction", "blood relation", "seating arrangement",
    "order & ranking", "order and ranking", "dice", "cube", "non-verbal", "mirror image",
    "paper folding", "counting figures", "mathematical operations", "statement & conclusion",
    "clock & calendar", "calendar", "clock", "address/sentence matching",
}


def fetch_public_json(url: str, retries: int = 4) -> dict:
    for attempt in range(retries):
        try:
            return _raw_fetch_public(url)
        except urllib.error.HTTPError as e:
            if e.code in (403, 404) or attempt == retries - 1:
                raise
        except Exception:
            if attempt == retries - 1:
                raise
        time.sleep(min(6.0, 0.8 * (2 ** attempt)))
    raise RuntimeError(f"Failed fetching {url}")


_raw_fetch_public = _fr.fetch_public_json
_fr.fetch_public_json = fetch_public_json
_fs.fetch_public_json = fetch_public_json


def now_ist_iso() -> str:
    return datetime.now(IST).replace(microsecond=0).isoformat()


def extra_board_bundle_info(bid: str) -> tuple[str, str]:
    slug = re.sub(r"[^a-z0-9]+", "-", bid.lower()).strip("-") or "extra"
    gname = "MMH_EXTRA_" + re.sub(r"[^A-Z0-9]+", "_", bid.upper()).strip("_")
    return f"data-board-{slug}.js", gname


def read_js_bundle(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read().strip()
    eq = raw.find("=")
    if eq < 0:
        return default
    body = raw[eq + 1:].rstrip(";").strip()
    return json.loads(body)


def write_js_bundle(path: str, global_name: str, obj) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(f"window.{global_name}=")
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")
    os.replace(tmp, path)


def _title_from_slug(eid: str, catalog_title: str | None = None) -> str:
    if not catalog_title:
        return eid.replace("-", " ").title()
    s = catalog_title.strip().title()
    for pat, rep in (
        (r"\bRrb\b", "RRB"), (r"\bSsc\b", "SSC"), (r"\bIb\b", "IB"), (r"\bDsssb\b", "DSSSB"),
        (r"\bNtpc\b", "NTPC"), (r"\bNtpcg\b", "NTPCG"), (r"\bUg\b", "UG"), (r"\bJe\b", "JE"),
        (r"\bAlp\b", "ALP"), (r"\bCgl\b", "CGL"), (r"\bChsl\b", "CHSL"), (r"\bMts\b", "MTS"),
        (r"\bCpo\b", "CPO"), (r"\bGd\b", "GD"), (r"\bRpf\b", "RPF"), (r"\bSi\b", "SI"),
        (r"\bAcio\b", "ACIO"), (r"\bAso\b", "ASO"), (r"\bJja\b", "JJA"), (r"\bPcs\b", "PCS"),
    ):
        s = re.sub(pat, rep, s)
    return s


def _norm_chapter_subject(board: str, raw_subj: str) -> str:
    s = (raw_subj or "").strip().lower()
    if s in ("math", "maths", "mathematics", "quantitative aptitude"):
        return "Math"
    if board == "ssc":
        return "Computer" if s == "computer" else "GK"
    return "Science" if s == "science" else "GK"


def _rrb_exam_mocks_and_catalog():
    rj = fetch_public_json(f"{SITE_URL}/data/exams/railway.json")
    exams = {}
    mocks = {}
    for it in rj.get("items", []):
        eid = it.get("id", "")
        if not eid or eid == "rrb-sub":
            continue
        coming = bool(it.get("comingSoon"))
        exams[eid] = {"eid": eid, "title": it.get("title", eid), "comingSoon": coming}
        if coming:
            continue
        df = it.get("data") or f"{eid}-data.json"
        url = df if df.startswith("http") else f"{DATA_BASE}{df}"
        d = fetch_public_json(url)
        for tier, years in d.get("data", {}).items():
            if not isinstance(years, dict):
                continue
            for yr, cats in years.items():
                if not isinstance(cats, dict):
                    continue
                for cat_key, arr in cats.items():
                    if not isinstance(arr, list):
                        continue
                    for m in arr:
                        mid = m.get("id")
                        if not mid or mid in mocks:
                            continue
                        mocks[mid] = {
                            "exam_id": eid,
                            "exam_title": it.get("title", eid),
                            "tier": tier,
                            "year": str(yr),
                            "category": cat_key,
                            "mock_id": mid,
                            "mock_title": m.get("title", mid),
                            "mock_type": m.get("type", "free"),
                            "release_date": m.get("releaseDate", ""),
                            "qs": m.get("qs"),
                        }
    return exams, mocks


def _rrb_chapter_catalog():
    cur_yr = datetime.now(IST).year
    years_to_probe = []
    for y in ("2024", "2025", str(cur_yr), str(cur_yr + 1)):
        if y not in years_to_probe:
            years_to_probe.append(y)

    parts_by_quiz = defaultdict(list)
    meta_by_quiz = {}
    for yr in years_to_probe:
        try:
            d = fetch_public_json(f"{DATA_BASE}rrb-sub-{yr}.json")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                continue
            raise
        default_cfg = d.get("config", {}).get("default", {})
        part_qs_default = int(default_cfg.get("partQs") or 25)
        yr_node = d.get(yr, {})
        for subj in ("GK", "Science", "Math"):
            subj_node = yr_node.get(subj, {})
            if not isinstance(subj_node, dict):
                continue
            for group_name, group_val in subj_node.items():
                if not isinstance(group_val, dict):
                    continue
                if "id" in group_val and ("parts" in group_val or "totalQs" in group_val):
                    entries = [(group_name, group_val)]
                else:
                    entries = list(group_val.items())
                for sub_name, sv in entries:
                    if not isinstance(sv, dict) or "id" not in sv:
                        continue
                    qid = sv["id"]
                    parts = sv.get("parts")
                    if isinstance(parts, list) and parts:
                        part_names = [f"PART-{i}" for i in range(1, len(parts) + 1)]
                    else:
                        tq = int(sv.get("totalQs") or sv.get("qs") or 0)
                        pq = int(sv.get("partQs") or part_qs_default)
                        n_parts = max(1, (tq + pq - 1) // pq)
                        part_names = [f"PART-{i}" for i in range(1, n_parts + 1)]
                    tq_val = int(sv.get("totalQs") or sv.get("qs") or 0)
                    meta_by_quiz[qid] = {
                        "subject": subj,
                        "year": yr,
                        "group": group_name,
                        "subtopic": sub_name,
                        "quiz_id": qid,
                        "title": sv.get("title", qid),
                        "type": sv.get("type", "free"),
                        "totalQs": tq_val,
                        "parts": part_names,
                    }
                    parts_by_quiz[qid] = [
                        {**meta_by_quiz[qid], "catalog_total": tq_val, "part": pname}
                        for pname in part_names
                    ]
    return meta_by_quiz, parts_by_quiz


def _ssc_catalog():
    sj = fetch_public_json(f"{SITE_URL}/data/exams/ssc.json")
    exams = {}
    for it in sj.get("items", []):
        eid = it.get("id", "")
        if not eid or eid in SSC_CH_IDS:
            continue
        exams[eid] = {"eid": eid, "title": it.get("title", eid), "comingSoon": bool(it.get("comingSoon"))}

    mocks_list = collect_ssc_exam_mocks()
    mocks = {m["mock_id"]: m for m in mocks_list}

    parts_list = collect_ssc_chapter_parts(("General Awareness", "Computer", "Math"))
    meta_by_quiz = {}
    parts_by_quiz = defaultdict(list)
    for p in parts_list:
        qid = p["quiz_id"]
        parts_by_quiz[qid].append(p)
        if qid not in meta_by_quiz:
            meta_by_quiz[qid] = {
                "source": p["source"],
                "exam_folder": p.get("exam_folder", ""),
                "subject": _norm_chapter_subject("ssc", p["subject"]),
                "year": str(p["year"]),
                "group": p["group"],
                "subtopic": p["subtopic"].strip() if p["subtopic"].strip().upper() != "ALL MIXED" else "All Mixed",
                "quiz_id": qid,
                "title": p["title"],
                "type": p.get("type", "free"),
                "totalQs": int(p.get("catalog_total") or 0),
                "parts": [],
            }
        if p["part"] not in meta_by_quiz[qid]["parts"]:
            meta_by_quiz[qid]["parts"].append(p["part"])
    for qz in meta_by_quiz.values():
        qz["parts"].sort(key=natural_part_key)
    return exams, mocks, meta_by_quiz, parts_by_quiz


def _extra_board_catalog(bid: str, board_info: dict):
    exams = {}
    mocks = {}
    if board_info.get("comingSoon"):
        return exams, mocks
    try:
        bj = fetch_public_json(f"{SITE_URL}/data/exams/{bid}.json")
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return exams, mocks
        raise
    for it in bj.get("items", []):
        eid = it.get("id", "")
        if not eid or eid.endswith("-sub") or eid.endswith("-sub-top"):
            continue
        coming = bool(it.get("comingSoon"))
        exams[eid] = {"eid": eid, "title": it.get("title", eid), "comingSoon": coming}
        if coming:
            continue
        df = it.get("data") or f"{eid}-data.json"
        url = df if df.startswith("http") else f"{DATA_BASE}{df}"
        try:
            d = fetch_public_json(url)
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                continue
            raise
        for path, arr in _walk_mock_lists(d.get("data", {})):
            tier = path[0] if len(path) >= 1 else ""
            yr = path[1] if len(path) >= 2 else ""
            cat_key = path[-1] if path else ""
            for m in arr:
                mid = m.get("id")
                if not mid or mid in mocks:
                    continue
                mocks[mid] = {
                    "exam_id": eid,
                    "exam_title": it.get("title", eid),
                    "tier": tier,
                    "year": str(yr),
                    "category": cat_key,
                    "mock_id": mid,
                    "mock_title": m.get("title", mid),
                    "mock_type": m.get("type", "free"),
                    "release_date": m.get("releaseDate", ""),
                    "qs": m.get("qs"),
                }
    return exams, mocks


def _compact_mocks_map(mocks_dict: dict) -> dict:
    return {
        k: {
            "eid": v["exam_id"],
            "title": v["mock_title"],
            "qs": v.get("qs"),
            "release_date": v.get("release_date", ""),
            "tier": v.get("tier", ""),
            "year": v.get("year", ""),
        }
        for k, v in mocks_dict.items()
    }


def _compact_ch_map(ch_meta: dict) -> dict:
    return {
        k: {
            "subject": v["subject"],
            "year": v["year"],
            "group": v["group"],
            "subtopic": v["subtopic"],
            "totalQs": v["totalQs"],
            "parts": v["parts"],
        }
        for k, v in ch_meta.items()
    }


def fetch_public_snapshot():
    try:
        bj = fetch_public_json(f"{SITE_URL}/data/exams/boards.json")
        raw_boards = bj.get("boards", [])
    except Exception:
        raw_boards = [
            {"id": "ssc", "title": "SSC EXAMS", "subtitle": "CGL, CHSL, MTS, CPO, STENO, PHASE...", "comingSoon": False},
            {"id": "railway", "title": "RAILWAY EXAMS", "subtitle": "NTPC, Group D, ALP, RPF...", "comingSoon": False},
        ]

    boards_order = []
    boards_meta = {}
    for b in raw_boards:
        raw_id = b.get("id", "")
        if not raw_id:
            continue
        bid = "rrb" if raw_id == "railway" else raw_id
        dflt = BOARD_DEFAULTS.get(raw_id, {})
        boards_order.append(bid)
        boards_meta[bid] = {
            "id": bid,
            "rawId": raw_id,
            "title": b.get("title", bid.upper()),
            "label": dflt.get("label") or _title_from_slug(bid, b.get("title", bid)),
            "short": dflt.get("short") or bid.upper(),
            "emoji": dflt.get("emoji") or "📚",
            "subtitle": b.get("subtitle", ""),
            "comingSoon": bool(b.get("comingSoon")),
        }

    rrb_exams, rrb_mocks = _rrb_exam_mocks_and_catalog()
    rrb_ch_meta, rrb_ch_parts = _rrb_chapter_catalog()
    ssc_exams, ssc_mocks, ssc_ch_meta, ssc_ch_parts = _ssc_catalog()

    extra_snap = {}
    extra_raw = {}
    for bid in boards_order:
        if bid in ("rrb", "ssc"):
            continue
        ex_map, mk_map = _extra_board_catalog(bid, boards_meta[bid])
        extra_snap[bid] = {"exams": ex_map, "mocks": _compact_mocks_map(mk_map), "chapters": {}}
        extra_raw[bid] = {"exams": ex_map, "mocks": mk_map, "ch_parts": {}, "ch_meta": {}}

    snapshot = {
        "generated_at": now_ist_iso(),
        "mathEnabled": True,
        "boardsOrder": boards_order,
        "boardsMeta": boards_meta,
        "rrb": {
            "exams": rrb_exams,
            "mocks": _compact_mocks_map(rrb_mocks),
            "chapters": _compact_ch_map(rrb_ch_meta),
        },
        "ssc": {
            "exams": ssc_exams,
            "mocks": _compact_mocks_map(ssc_mocks),
            "chapters": _compact_ch_map(ssc_ch_meta),
        },
        "extra": extra_snap,
    }
    raw_catalog = {
        "rrb": {"exams": rrb_exams, "mocks": rrb_mocks, "ch_parts": rrb_ch_parts, "ch_meta": rrb_ch_meta},
        "ssc": {"exams": ssc_exams, "mocks": ssc_mocks, "ch_parts": ssc_ch_parts, "ch_meta": ssc_ch_meta},
        "extra": extra_raw,
    }
    return snapshot, raw_catalog


def _build_extra_exams_meta(bid: str, ex_list: list[dict], live_board_snap: dict):
    counts = defaultdict(lambda: {"mocks": 0, "GK": 0, "Science": 0, "Computer": 0, "Math": 0})
    for m in ex_list:
        eid = m["eid"]
        counts[eid]["mocks"] += 1
        for q in m.get("qs", []):
            sb = q.get("sb", "GK")
            counts[eid][sb if sb in ("GK", "Science", "Computer", "Math") else "GK"] += 1
    live_ex = (live_board_snap or {}).get("exams", {})
    exams_meta = []
    for eid in sorted(counts.keys()):
        cnt = counts[eid]
        if cnt["mocks"] == 0:
            continue
        tot_q = cnt["GK"] + cnt["Science"] + cnt["Computer"] + cnt["Math"]
        name = _title_from_slug(eid, (live_ex.get(eid) or {}).get("title"))
        exams_meta.append({
            "eid": eid,
            "name": name,
            "sub": f"GK / Science / Math ({tot_q:,} Qs)",
            "icon": "📚",
            "badge": f"{cnt['mocks']} mocks",
            "locked": False,
            "mockCount": cnt["mocks"],
            "qCount": tot_q,
        })
    return exams_meta, len(ex_list), sum(len(m.get("qs", [])) for m in ex_list)


def build_catalog_meta(
    repo_dir: str,
    rrb_ex, rrb_gk, rrb_sci, rrb_math_ch, rrb_ex_math,
    ssc_ex, ssc_gk, ssc_comp, ssc_math_ch, ssc_ex_math,
    extra_ex_map=None, live_snap=None,
) -> dict:
    extra_ex_map = extra_ex_map or {}
    rrb_counts = defaultdict(lambda: {"mocks": 0, "GK": 0, "Science": 0, "mathMocks": 0, "Math": 0})
    for m in rrb_ex:
        eid = m["eid"]
        rrb_counts[eid]["mocks"] += 1
        for q in m.get("qs", []):
            sb = q.get("sb", "GK")
            rrb_counts[eid][sb if sb in ("GK", "Science") else "GK"] += 1
    for m in rrb_ex_math:
        eid = m["eid"]
        if m.get("qs"):
            rrb_counts[eid]["mathMocks"] += 1
            rrb_counts[eid]["Math"] += len(m["qs"])

    rrb_order = ["ntpc-ug", "ntpcg", "group-d", "rrb-technician-gr3", "alp", "rrb-je", "rrb-technician-gr1", "rrb-section-controller"]
    for eid in sorted(rrb_counts.keys()):
        if eid not in rrb_order:
            rrb_order.insert(0 if eid != "rrb-section-controller" else len(rrb_order), eid)
    rrb_live_ex = (live_snap or {}).get("rrb", {}).get("exams", {})

    rrb_exams_meta = []
    for eid in rrb_order:
        cnt = rrb_counts[eid]
        tot_q = cnt["GK"] + cnt["Science"]
        meta = RRB_EXAM_META.get(eid) or {}
        name = meta.get("name") or _title_from_slug(eid, (rrb_live_ex.get(eid) or {}).get("title"))
        math_suffix = f" + Math ({cnt['Math']:,})" if cnt["Math"] else ""
        if cnt["mocks"] == 0 and cnt["mathMocks"] > 0:
            rrb_exams_meta.append({
                "eid": eid, "name": name, "sub": f"Math section intact ({cnt['Math']:,} Qs)",
                "icon": RRB_DEFAULT_ICONS.get(eid, "🚦"), "badge": f"{cnt['mathMocks']} mocks",
                "locked": False, "mockCount": cnt["mathMocks"], "qCount": cnt["Math"],
            })
        elif cnt["mocks"] == 0 and eid == "rrb-section-controller":
            rrb_exams_meta.append({
                "eid": eid, "name": name, "sub": "8 mocks · Math (Sync pending or click Maths)",
                "icon": RRB_DEFAULT_ICONS.get(eid, "🚦"), "badge": "Math Soon", "locked": True,
                "mockCount": 0, "qCount": 0,
            })
        elif cnt["mocks"] > 0 or cnt["mathMocks"] > 0:
            base_sub = (
                f"GK ({cnt['GK']:,}) + Science ({cnt['Science']:,})"
                if (cnt["GK"] and cnt["Science"])
                else f"GK / GA ({tot_q:,} Qs)"
            )
            rrb_exams_meta.append({
                "eid": eid, "name": name, "sub": f"{base_sub}{math_suffix}",
                "icon": RRB_DEFAULT_ICONS.get(eid, "🚆"), "badge": f"{max(cnt['mocks'], cnt['mathMocks'])} mocks",
                "locked": False, "mockCount": max(cnt["mocks"], cnt["mathMocks"]), "qCount": tot_q + cnt["Math"],
            })

    ssc_counts = defaultdict(lambda: {"mocks": 0, "GK": 0, "Computer": 0, "mathMocks": 0, "Math": 0})
    for m in ssc_ex:
        eid = m["eid"]
        ssc_counts[eid]["mocks"] += 1
        for q in m.get("qs", []):
            sb = q.get("sb", "GK")
            ssc_counts[eid][sb if sb in ("GK", "Computer") else "GK"] += 1
    for m in ssc_ex_math:
        eid = m["eid"]
        if m.get("qs"):
            ssc_counts[eid]["mathMocks"] += 1
            ssc_counts[eid]["Math"] += len(m["qs"])

    ssc_order = ["cgl", "gd", "selection-post", "chsl", "mts", "steno", "cpo"]
    for eid in sorted(ssc_counts.keys()):
        if eid not in ssc_order:
            ssc_order.append(eid)
    ssc_live_ex = (live_snap or {}).get("ssc", {}).get("exams", {})

    ssc_exams_meta = []
    for eid in ssc_order:
        cnt = ssc_counts[eid]
        if cnt["mocks"] == 0 and cnt["mathMocks"] == 0:
            continue
        tot_q = cnt["GK"] + cnt["Computer"]
        meta = SSC_EXAM_META.get(eid) or {}
        name = meta.get("name") or _title_from_slug(eid, (ssc_live_ex.get(eid) or {}).get("title"))
        math_suffix = f" + Math ({cnt['Math']:,})" if cnt["Math"] else ""
        base_sub = (
            f"GK ({cnt['GK']:,}) + Comp ({cnt['Computer']:,})"
            if (cnt["GK"] and cnt["Computer"])
            else f"GK / GA ({tot_q:,} Qs)"
        )
        ssc_exams_meta.append({
            "eid": eid, "name": name, "sub": f"{base_sub}{math_suffix}",
            "icon": SSC_DEFAULT_ICONS.get(eid, "🏛️"), "badge": f"{max(cnt['mocks'], cnt['mathMocks'])} mocks",
            "locked": False, "mockCount": max(cnt["mocks"], cnt["mathMocks"]), "qCount": tot_q + cnt["Math"],
        })

    rrb_ch_years = sorted({str(q["y"]) for b in (rrb_gk, rrb_sci, rrb_math_ch) for q in b.get("quizzes", []) if q.get("y")}, reverse=True)
    ssc_ch_years = sorted({str(q["y"]) for b in (ssc_gk, ssc_comp, ssc_math_ch) for q in b.get("quizzes", []) if q.get("y")}, reverse=True)

    rrb_ex_q = sum(len(m.get("qs", [])) for m in rrb_ex)
    rrb_ex_m_q = sum(len(m.get("qs", [])) for m in rrb_ex_math)
    rrb_gk_u = len(rrb_gk.get("qbank", {}))
    rrb_sci_u = len(rrb_sci.get("qbank", {}))
    rrb_math_u = len(rrb_math_ch.get("qbank", {}))

    ssc_ex_q = sum(len(m.get("qs", [])) for m in ssc_ex)
    ssc_ex_m_q = sum(len(m.get("qs", [])) for m in ssc_ex_math)
    ssc_gk_u = len(ssc_gk.get("qbank", {}))
    ssc_comp_u = len(ssc_comp.get("qbank", {}))
    ssc_math_u = len(ssc_math_ch.get("qbank", {}))

    boards_meta_snap = (live_snap or {}).get("boardsMeta", {})
    boards_order = (live_snap or {}).get("boardsOrder") or ["ssc", "rrb"]
    boards_list = []
    extra_meta = {}
    extra_ex_mocks = 0
    extra_ex_qs = 0

    for bid in boards_order:
        bm = boards_meta_snap.get(bid, {})
        if bid == "rrb":
            up_rrb = [_title_from_slug(eid, info.get("title")) for eid, info in rrb_live_ex.items() if info.get("comingSoon")]
            boards_list.append({
                "id": "rrb", "label": bm.get("label", "Railway (RRB)"), "short": "RRB",
                "emoji": bm.get("emoji", "🚂"), "comingSoon": False,
                "examCount": sum(1 for e in rrb_exams_meta if not e["locked"]),
                "mockCount": len(rrb_ex), "qCount": rrb_ex_q + rrb_ex_m_q,
                "subtitle": bm.get("subtitle", "NTPC, Group D, ALP, RPF..."), "upcomingExams": up_rrb,
            })
        elif bid == "ssc":
            up_ssc = [_title_from_slug(eid, info.get("title")) for eid, info in ssc_live_ex.items() if info.get("comingSoon")]
            boards_list.append({
                "id": "ssc", "label": bm.get("label", "SSC (CGL · CHSL · GD)"), "short": "SSC",
                "emoji": bm.get("emoji", "🏛️"), "comingSoon": False,
                "examCount": len(ssc_exams_meta), "mockCount": len(ssc_ex), "qCount": ssc_ex_q + ssc_ex_m_q,
                "subtitle": bm.get("subtitle", "CGL, CHSL, MTS, CPO, STENO, PHASE..."), "upcomingExams": up_ssc,
            })
        else:
            b_live = ((live_snap or {}).get("extra") or {}).get(bid, {})
            ex_list = extra_ex_map.get(bid, [])
            ex_meta, mc, qc = _build_extra_exams_meta(bid, ex_list, b_live)
            fname, gname = extra_board_bundle_info(bid)
            up_list = [_title_from_slug(eid, info.get("title")) for eid, info in (b_live.get("exams") or {}).items() if info.get("comingSoon")]
            if not up_list and bm.get("subtitle"):
                up_list = [x.strip() for x in bm["subtitle"].replace("...", "").split(",") if x.strip()]
            has_live = len(ex_meta) > 0 and qc > 0
            extra_ex_mocks += mc
            extra_ex_qs += qc
            entry = {
                "id": bid, "label": bm.get("label") or _title_from_slug(bid, bm.get("title", bid)),
                "short": bm.get("short") or bid.upper(), "emoji": bm.get("emoji", "📚"),
                "comingSoon": not has_live, "examCount": len(ex_meta), "mockCount": mc, "qCount": qc,
                "subtitle": bm.get("subtitle", ""), "upcomingExams": up_list,
                "examFile": fname, "examGlobal": gname,
            }
            boards_list.append(entry)
            if has_live:
                extra_meta[bid] = {**entry, "exams": ex_meta, "chBanks": []}

    return {
        "totals": {
            "rrbExamMocks": len(rrb_ex),
            "rrbExamQs": rrb_ex_q,
            "rrbExamMathMocks": len(rrb_ex_math),
            "rrbExamMathQs": rrb_ex_m_q,
            "rrbChGK": rrb_gk_u,
            "rrbChSci": rrb_sci_u,
            "rrbChMath": rrb_math_u,
            "rrbChTotal": rrb_gk_u + rrb_sci_u,
            "sscExamMocks": len(ssc_ex),
            "sscExamQs": ssc_ex_q,
            "sscExamMathMocks": len(ssc_ex_math),
            "sscExamMathQs": ssc_ex_m_q,
            "sscChGK": ssc_gk_u,
            "sscChComp": ssc_comp_u,
            "sscChMath": ssc_math_u,
            "sscChTotal": ssc_gk_u + ssc_comp_u,
            "extraExamMocks": extra_ex_mocks,
            "extraExamQs": extra_ex_qs,
            "activeBoardsCount": sum(1 for b in boards_list if not b["comingSoon"]),
            "mathEnabled": bool(rrb_math_u > 0 or ssc_math_u > 0 or rrb_ex_m_q > 0 or ssc_ex_m_q > 0),
        },
        "catalogMeta": {
            "rrb": {"exams": rrb_exams_meta, "chYears": rrb_ch_years or ["2025", "2024"]},
            "ssc": {"exams": ssc_exams_meta, "chYears": ssc_ch_years or ["2026", "2025"]},
            "boardsList": boards_list,
            "extra": extra_meta,
        },
    }


def diff_catalog(old_snap: dict, new_snap: dict, force: bool = False):
    deltas = {"rrb": {"mocks": [], "chapters": {}}, "ssc": {"mocks": [], "chapters": {}}, "extra": {}}
    for board in ("rrb", "ssc"):
        old_b = old_snap.get(board, {})
        new_b = new_snap.get(board, {})
        old_mocks = old_b.get("mocks", {})
        new_mocks = new_b.get("mocks", {})
        for mid, nm in new_mocks.items():
            om = old_mocks.get(mid)
            if force or not om or nm.get("qs") != om.get("qs") or nm.get("release_date") != om.get("release_date"):
                deltas[board]["mocks"].append(mid)

        old_ch = old_b.get("chapters", {})
        new_ch = new_b.get("chapters", {})
        for qid, nq in new_ch.items():
            oq = old_ch.get(qid)
            if force or not oq:
                deltas[board]["chapters"][qid] = list(nq.get("parts", []))
            else:
                old_parts = set(oq.get("parts", []))
                extra_parts = [p for p in nq.get("parts", []) if p not in old_parts]
                if int(nq.get("totalQs") or 0) > int(oq.get("totalQs") or 0):
                    deltas[board]["chapters"][qid] = list(nq.get("parts", []))
                elif extra_parts:
                    deltas[board]["chapters"][qid] = extra_parts

    old_extra = old_snap.get("extra", {})
    new_extra = new_snap.get("extra", {})
    for bid, new_b in new_extra.items():
        old_b = old_extra.get(bid, {})
        old_mocks = old_b.get("mocks", {})
        new_mocks = new_b.get("mocks", {})
        mids = []
        for mid, nm in new_mocks.items():
            om = old_mocks.get(mid)
            if force or not om or nm.get("qs") != om.get("qs") or nm.get("release_date") != om.get("release_date"):
                mids.append(mid)
        if mids:
            deltas["extra"][bid] = {"mocks": mids}
    return deltas


def classify_generic_exam_q(sname: str, tp: str) -> str | None:
    sec_u = (sname or "").strip().upper()
    pref = tp.split(":", 1)[0].strip().lower() if ":" in (tp or "") else (tp or "").strip().lower()
    if sec_u in ("COMPUTER", "COMPUTER KNOWLEDGE", "COMPUTER AWARENESS") or pref == "computer":
        return "Computer"
    if sec_u in ("SCIENCE", "GENERAL SCIENCE") or pref in ("physics", "chemistry", "biology", "environment"):
        return "Science"
    if sec_u in ("GK", "GENERAL AWARENESS", "GA", "GS", "GENERAL STUDIES", "CURRENT AFFAIRS"):
        return "GK"
    if any(k in sec_u for k in ("GENERAL AWARENESS", "GENERAL KNOWLEDGE", "GENERAL STUDIES", "GK", "GA")):
        return "GK"
    if sec_u in ("GENERAL", "TEST", "FULL LENGTH TESTS", "ALL"):
        if pref in (
            "ancient history", "medieval history", "modern history", "history", "art and culture",
            "polity", "geography", "economics", "economy", "static gk", "current affairs",
            "science and technology", "general awareness", "gk",
        ):
            return "GK"
    return None


def classify_math_exam_q(board: str, eid: str, sname: str, tp: str, idx_in_sec: int) -> str | None:
    sec_u = (sname or "").strip().upper()
    pref = tp.split(":", 1)[0].strip().lower() if ":" in (tp or "") else (tp or "").strip().lower()
    if sec_u in ("MATH", "MATHS", "MATHEMATICS", "QUANTITATIVE APTITUDE", "QUANT", "ARITHMETIC", "NUMERICAL ABILITY", "NUMERICAL AND MATHEMATICAL ABILITY"):
        return "Math"
    if board == "ssc":
        if eid == "mts" and "MATH" in sec_u:
            if pref in MATH_PREFIXES_LOWER:
                return "Math"
            if idx_in_sec < 20 and pref not in REASONING_HINTS_LOWER:
                return "Math"
            return None
        if eid == "chsl" and sec_u == "SECTION 1":
            if pref in MATH_PREFIXES_LOWER:
                return "Math"
            if idx_in_sec < 30 and pref not in REASONING_HINTS_LOWER and (not pref or pref == "miscellaneous"):
                return "Math"
            return None
    if sec_u in ("GENERAL", "TEST", "FULL LENGTH TESTS", "ALL", "PART-A", "PART A", "SECTION-A"):
        if pref in MATH_PREFIXES_LOWER:
            return "Math"
    return None


def _parse_exam_mock_sections(board: str, meta: dict, d: dict, live_exams: dict, subject_mode: str = "nonmath") -> dict | None:
    eid = meta["exam_id"]
    secs = d.get("sections", {})
    qdict = d.get("questions", {})
    mock_qs = []
    seen = set()
    for sname, sbody in secs.items():
        qlist = sbody.get("questions", sbody) if isinstance(sbody, dict) else sbody
        for idx_in_sec, item in enumerate(qlist):
            qid = item[1] if isinstance(item, list) else item
            if qid in seen:
                continue
            qobj = qdict.get(qid)
            if not qobj:
                continue
            tp = (qobj.get("topic") or "").strip()
            if subject_mode == "math":
                subj = classify_math_exam_q(board, eid, sname, tp, idx_in_sec)
                fallback_tp = "Mathematics: Quantitative Aptitude"
            else:
                if board == "rrb":
                    subj = classify_rrb_exam_q(eid, sname, tp)
                    if not subj and eid not in RRB_EXAM_META:
                        subj = classify_generic_exam_q(sname, tp)
                    fallback_tp = "General Awareness: RRB GK" if subj == "GK" else "General Science: RRB Science"
                elif board == "ssc":
                    subj = classify_ssc_exam_q(eid, sname, tp)
                    if not subj and eid not in SSC_EXAM_META:
                        subj = classify_generic_exam_q(sname, tp)
                    fallback_tp = "Computer: Computer Knowledge" if subj == "Computer" else "General Awareness: SSC GK"
                else:
                    subj = classify_generic_exam_q(sname, tp)
                    fallback_tp = f"General Awareness: {board.upper()} GK"
            if not subj:
                continue
            seen.add(qid)
            rec = extract_question_record(qobj)
            row = {"subject": subj, "topic": tp or fallback_tp, "section": sname, "qid": qid, **rec}
            mock_qs.append(row_to_viewer_q(row))
    if not mock_qs:
        return None

    if board == "rrb":
        ex_name = (RRB_EXAM_META.get(eid) or {}).get("name") or _title_from_slug(eid, (live_exams.get(eid) or {}).get("title"))
    elif board == "ssc":
        ex_name = (SSC_EXAM_META.get(eid) or {}).get("name") or _title_from_slug(eid, (live_exams.get(eid) or {}).get("title"))
    else:
        ex_name = _title_from_slug(eid, (live_exams.get(eid) or {}).get("title"))

    return {
        "eid": eid,
        "e": ex_name,
        "tr": meta.get("tier", ""),
        "y": str(meta.get("year", "")),
        "z": meta["mock_id"],
        "t": meta["mock_title"],
        "ty": meta.get("mock_type", "free"),
        "qs": mock_qs,
    }


def _parse_chapter_parts_to_quiz(board: str, parts_meta: list[dict], part_payloads: dict):
    meta0 = parts_meta[0]
    subj = _norm_chapter_subject(board, meta0["subject"])
    qid = meta0["quiz_id"]
    if board == "ssc":
        sub = meta0["subtopic"].strip()
        if sub.upper() == "ALL MIXED":
            sub = "All Mixed"
        is_mixed = ("-ALL" in qid.upper()) or (sub.lower() == "all mixed")
    else:
        sub = meta0["subtopic"]
        is_mixed = ("ALL-MIXED" in qid)

    parts_viewer = []
    qbank_entries = {}
    for pname in sorted(part_payloads.keys(), key=natural_part_key):
        pd = part_payloads[pname]
        sec_obj = pd.get("sections", {}).get(pname, {})
        qdict = pd.get("questions", {})
        qpairs = sec_obj.get("questions", sec_obj) if isinstance(sec_obj, dict) else sec_obj
        part_qids = []
        for pair in qpairs:
            qq_id = pair[1] if isinstance(pair, list) else pair
            qobj = qdict.get(qq_id)
            if not qobj:
                continue
            rec = extract_question_record(qobj)
            tp = (qobj.get("topic") or "").strip() or (
                f"Computer: {meta0['group']}" if subj == "Computer" else f"{meta0['group']}: {sub}"
            )
            part_qids.append(qq_id)
            if qq_id not in qbank_entries:
                vq = {
                    "q": rec["q"], "qh": rec["q_hi"], "o": rec["o"], "oh": rec["o_hi"],
                    "a": rec["answer_index"], "s": rec["s"], "sh": rec["s_hi"], "tp": tp, "sb": subj,
                }
                if rec.get("option_images"):
                    vq["oi"] = rec["option_images"]
                if rec.get("question_image"):
                    vq["qi"] = rec["question_image"]
                if rec.get("question_table"):
                    vq["qt"] = rec["question_table"]
                qbank_entries[qq_id] = vq
        if part_qids:
            parts_viewer.append({"p": pname, "qids": part_qids})
    if not parts_viewer:
        return None, {}
    qz_item = {
        "sb": subj, "y": str(meta0["year"]), "c": meta0["group"], "st": sub,
        "am": 1 if is_mixed else 0, "id": qid, "t": meta0["title"],
        "ty": meta0.get("type", "free"), "parts": parts_viewer,
    }
    if board == "ssc":
        qz_item["src"] = meta0.get("source", "ssc-sub")
        if meta0.get("exam_folder"):
            qz_item["ef"] = meta0["exam_folder"]
    return qz_item, qbank_entries


def run_sync(repo_dir: str, email: str, password: str, seed_snapshot: bool = False, force: bool = False) -> int:
    snap_path = os.path.join(repo_dir, "catalog-snapshot.json")
    upd_path = os.path.join(repo_dir, "updates.json")

    print("Checking MockMatrixHub public catalogs (all boards + Math)...", flush=True)
    live_snap, raw_cat = fetch_public_snapshot()

    rrb_ex_path = os.path.join(repo_dir, "data-examwise.js")
    rrb_ex_math_path = os.path.join(repo_dir, "data-examwise-math.js")
    rrb_gk_path = os.path.join(repo_dir, "data-chapter-gk.js")
    rrb_sci_path = os.path.join(repo_dir, "data-chapter-sci.js")
    rrb_math_ch_path = os.path.join(repo_dir, "data-chapter-math.js")

    ssc_ex_path = os.path.join(repo_dir, "data-ssc-examwise.js")
    ssc_ex_math_path = os.path.join(repo_dir, "data-ssc-examwise-math.js")
    ssc_gk_path = os.path.join(repo_dir, "data-ssc-chapter-gk.js")
    ssc_comp_path = os.path.join(repo_dir, "data-ssc-chapter-comp.js")
    ssc_math_ch_path = os.path.join(repo_dir, "data-ssc-chapter-math.js")

    rrb_ex = read_js_bundle(rrb_ex_path, [])
    rrb_ex_math = read_js_bundle(rrb_ex_math_path, [])
    rrb_gk = read_js_bundle(rrb_gk_path, {"quizzes": [], "qbank": {}})
    rrb_sci = read_js_bundle(rrb_sci_path, {"quizzes": [], "qbank": {}})
    rrb_math_ch = read_js_bundle(rrb_math_ch_path, {"quizzes": [], "qbank": {}})

    ssc_ex = read_js_bundle(ssc_ex_path, [])
    ssc_ex_math = read_js_bundle(ssc_ex_math_path, [])
    ssc_gk = read_js_bundle(ssc_gk_path, {"quizzes": [], "qbank": {}})
    ssc_comp = read_js_bundle(ssc_comp_path, {"quizzes": [], "qbank": {}})
    ssc_math_ch = read_js_bundle(ssc_math_ch_path, {"quizzes": [], "qbank": {}})

    extra_ex_map = {}
    for bid in (live_snap.get("extra") or {}).keys():
        fname, _ = extra_board_bundle_info(bid)
        extra_ex_map[bid] = read_js_bundle(os.path.join(repo_dir, fname), [])

    math_bundles_ready = all([
        os.path.exists(rrb_ex_math_path),
        os.path.exists(rrb_math_ch_path),
        os.path.exists(ssc_ex_math_path),
        os.path.exists(ssc_math_ch_path),
    ])

    if seed_snapshot or not os.path.exists(snap_path):
        live_snap["mathEnabled"] = math_bundles_ready
        meta_block = build_catalog_meta(
            repo_dir,
            rrb_ex, rrb_gk, rrb_sci, rrb_math_ch, rrb_ex_math,
            ssc_ex, ssc_gk, ssc_comp, ssc_math_ch, ssc_ex_math,
            extra_ex_map, live_snap,
        )
        with open(snap_path, "w", encoding="utf-8") as f:
            json.dump(live_snap, f, ensure_ascii=False, indent=2)
        prev_upd = {}
        if os.path.exists(upd_path):
            with open(upd_path, "r", encoding="utf-8") as f:
                prev_upd = json.load(f)
        ver = int(prev_upd.get("version") or 1)
        latest = {
            "version": ver,
            "date": now_ist_iso(),
            "title": "All Boards Watch & SVG/Math Image Engine Ready",
            "counts": {"newExams": 0, "newMocks": 0, "newQuestions": 0, "updatedTopics": 0},
            "newExams": [],
            "newMocks": [],
            "updatedTopics": [],
            "appChanges": [
                "Added option images (option_image_1..4), SVG <use>/<tspan> geometry support & dark-mode SVG visibility",
                "Offline SW runtime caching enabled for MathJax formulas & Maths figure images",
                "All-Boards Watcher active: monitors SSC, Railway (+ RPF/Station Master), IB, DSSSB & State every 12h",
            ],
            "newQids": {"rrb": [], "ssc": []},
            "updatedExamIds": {"rrb": [], "ssc": []},
        }
        upd_payload = {
            "version": ver,
            "updatedAt": now_ist_iso(),
            **meta_block,
            "latest": latest,
            "history": prev_upd.get("history") or [{k: v for k, v in latest.items() if k != "newQids"}],
        }
        with open(upd_path, "w", encoding="utf-8") as f:
            json.dump(upd_payload, f, ensure_ascii=False, indent=2)
        print(f"Seeded catalog-snapshot.json (mathEnabled={math_bundles_ready}) & updates.json (v{ver}).", flush=True)
        return 0

    with open(snap_path, "r", encoding="utf-8") as f:
        old_snap = json.load(f)

    deltas = diff_catalog(old_snap, live_snap, force=force)

    # Check if one-time Maths bootstrap is needed (creates Math chapter + Math exam-wise bundles)
    need_math_bootstrap = (not old_snap.get("mathEnabled")) or (not math_bundles_ready)
    math_bootstrap_jobs = {"rrb": {"mocks": set(), "chapters": {}}, "ssc": {"mocks": set(), "chapters": {}}}
    if need_math_bootstrap:
        existing_rrb_ch_ids = {q["id"] for q in rrb_math_ch.get("quizzes", [])}
        existing_ssc_ch_ids = {q["id"] for q in ssc_math_ch.get("quizzes", [])}
        existing_rrb_ex_mids = {m["z"] for m in rrb_ex_math}
        existing_ssc_ex_mids = {m["z"] for m in ssc_ex_math}

        for qid, meta in live_snap["rrb"]["chapters"].items():
            if meta.get("subject") == "Math" and qid not in existing_rrb_ch_ids:
                math_bootstrap_jobs["rrb"]["chapters"][qid] = list(meta.get("parts", []))
        for qid, meta in live_snap["ssc"]["chapters"].items():
            if meta.get("subject") == "Math" and qid not in existing_ssc_ch_ids:
                math_bootstrap_jobs["ssc"]["chapters"][qid] = list(meta.get("parts", []))

        if not os.path.exists(rrb_ex_math_path) or not existing_rrb_ex_mids:
            for mid in live_snap["rrb"]["mocks"].keys():
                if mid not in existing_rrb_ex_mids:
                    math_bootstrap_jobs["rrb"]["mocks"].add(mid)
        if not os.path.exists(ssc_ex_math_path) or not existing_ssc_ex_mids:
            for mid, mm in live_snap["ssc"]["mocks"].items():
                if mm.get("eid") == "steno":
                    continue  # Steno is 100% Reasoning/GA/English (0 Math)
                if mid not in existing_ssc_ex_mids:
                    math_bootstrap_jobs["ssc"]["mocks"].add(mid)

        # Merge bootstrap sets into fetch deltas cleanly (without duplicate fetches)
        for b in ("rrb", "ssc"):
            merged_mids = set(deltas[b]["mocks"]) | math_bootstrap_jobs[b]["mocks"]
            deltas[b]["mocks"] = sorted(merged_mids)
            for qid, parts in math_bootstrap_jobs[b]["chapters"].items():
                if qid not in deltas[b]["chapters"]:
                    deltas[b]["chapters"][qid] = parts

    n_mock_deltas = sum(len(deltas[b]["mocks"]) for b in ("rrb", "ssc")) + sum(len(v["mocks"]) for v in deltas["extra"].values())
    n_ch_deltas = sum(len(deltas[b]["chapters"]) for b in ("rrb", "ssc"))
    if n_mock_deltas == 0 and n_ch_deltas == 0:
        if live_snap.get("boardsMeta") != old_snap.get("boardsMeta"):
            with open(snap_path, "w", encoding="utf-8") as f:
                json.dump(live_snap, f, ensure_ascii=False, indent=2)
        print("Public catalog unchanged (0 deltas). Nothing to sync.", flush=True)
        return 0

    print(f"Sync queue: {n_mock_deltas} mocks, {n_ch_deltas} chapter quizzes (math_bootstrap={need_math_bootstrap}).", flush=True)
    if not email or not password:
        print("ERROR: Changes detected on mockmatrixhub.in, but MMH_EMAIL / MMH_PASSWORD are missing!", file=sys.stderr)
        return 2

    tm = TokenManager(email, password)
    tm.login()
    print("Authenticated OK with MockMatrixHub.", flush=True)

    before_eids = {
        "rrb": {m["eid"] for m in rrb_ex if m.get("qs")} | {m["eid"] for m in rrb_ex_math if m.get("qs")},
        "ssc": {m["eid"] for m in ssc_ex if m.get("qs")} | {m["eid"] for m in ssc_ex_math if m.get("qs")},
    }
    before_qids = {
        "rrb": (
            {q["qid"] for m in rrb_ex for q in m.get("qs", []) if q.get("qid")}
            | {q["qid"] for m in rrb_ex_math for q in m.get("qs", []) if q.get("qid")}
            | set(rrb_gk.get("qbank", {}).keys()) | set(rrb_sci.get("qbank", {}).keys()) | set(rrb_math_ch.get("qbank", {}).keys())
        ),
        "ssc": (
            {q["qid"] for m in ssc_ex for q in m.get("qs", []) if q.get("qid")}
            | {q["qid"] for m in ssc_ex_math for q in m.get("qs", []) if q.get("qid")}
            | set(ssc_gk.get("qbank", {}).keys()) | set(ssc_comp.get("qbank", {}).keys()) | set(ssc_math_ch.get("qbank", {}).keys())
        ),
    }
    for bid in deltas["extra"].keys():
        ex_l = extra_ex_map.get(bid, [])
        before_eids[bid] = {m["eid"] for m in ex_l if m.get("qs")}
        before_qids[bid] = {q["qid"] for m in ex_l for q in m.get("qs", []) if q.get("qid")}

    new_qids = defaultdict(set)
    new_exams_map = {}
    new_mocks_map = {}
    updated_topics_map = {}
    updated_exam_ids = defaultdict(set)
    dirty_files = {}

    with tempfile.TemporaryDirectory(prefix="mmh_sync_") as tmp_dir:
        def fetch_job(kind, board, item_id, part=None):
            sub = "mocks" if kind == "mock" else "chapters"
            fname = f"{item_id}.json" if kind == "mock" else f"{item_id}__{part}.json"
            cpath = os.path.join(tmp_dir, board, sub, fname)
            _, data, err = fetch_api_cached(tm, item_id, cpath, section=part)
            return kind, board, item_id, part, data, err

        jobs = []
        for board in ("rrb", "ssc"):
            for mid in deltas[board]["mocks"]:
                jobs.append(("mock", board, mid, None))
            for qid, pnames in deltas[board]["chapters"].items():
                for pname in pnames:
                    jobs.append(("chapter", board, qid, pname))
        for bid, bd in deltas["extra"].items():
            for mid in bd["mocks"]:
                jobs.append(("mock", bid, mid, None))

        fetched_mocks = defaultdict(dict)
        fetched_ch = defaultdict(lambda: defaultdict(dict))
        fetch_errs = 0
        done_jobs = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            futs = [ex.submit(fetch_job, *j) for j in jobs]
            for fut in concurrent.futures.as_completed(futs):
                done_jobs += 1
                kind, board, iid, part, data, err = fut.result()
                if err or not data:
                    fetch_errs += 1
                    print(f"  WARN fetch failed ({board} {kind} {iid} {part or ''}): {err}", flush=True)
                elif kind == "mock":
                    fetched_mocks[board][iid] = data
                else:
                    fetched_ch[board][iid][part] = data
                if done_jobs % 150 == 0 or done_jobs == len(jobs):
                    print(f"  Fetched {done_jobs}/{len(jobs)} items (errors={fetch_errs})", flush=True)

        # Build exam-wise targets: both non-Math (main bundle) AND Math (lazy companion bundle) for rrb & ssc
        exam_targets = [
            ("rrb", rrb_ex, "data-examwise.js", "MMH_EXAMWISE", raw_cat["rrb"], "nonmath", True),
            ("rrb", rrb_ex_math, "data-examwise-math.js", "MMH_EXAMWISE_MATH", raw_cat["rrb"], "math", False),
            ("ssc", ssc_ex, "data-ssc-examwise.js", "MMH_SSC_EXAMWISE", raw_cat["ssc"], "nonmath", True),
            ("ssc", ssc_ex_math, "data-ssc-examwise-math.js", "MMH_SSC_EXAMWISE_MATH", raw_cat["ssc"], "math", False),
        ]
        for bid in deltas["extra"].keys():
            fname, gname = extra_board_bundle_info(bid)
            extra_ex_map.setdefault(bid, [])
            exam_targets.append((bid, extra_ex_map[bid], fname, gname, raw_cat["extra"][bid], "nonmath", True))

        # Track whether mock came purely from Math-bootstrap so we don't duplicate existing non-math mocks
        for board, ex_list, ex_file, ex_global, board_cat, s_mode, skip_boot_existing in exam_targets:
            if not fetched_mocks[board]:
                continue
            by_z = {m["z"]: i for i, m in enumerate(ex_list)}
            changed_this_file = False
            boot_set = math_bootstrap_jobs.get(board, {}).get("mocks", set())
            for mid, raw_d in fetched_mocks[board].items():
                if skip_boot_existing and (mid in boot_set) and (mid in by_z):
                    continue  # Already synced cleanly in GK/Sci/Comp file
                meta = board_cat["mocks"][mid]
                parsed = _parse_exam_mock_sections(board, meta, raw_d, board_cat["exams"], subject_mode=s_mode)
                if not parsed:
                    continue
                eid = parsed["eid"]
                old_qs_cnt = 0
                if mid in by_z:
                    old_m = ex_list[by_z[mid]]
                    old_qs_cnt = len(old_m.get("qs", []))
                    if old_m != parsed:
                        ex_list[by_z[mid]] = parsed
                        changed_this_file = True
                else:
                    ex_list.append(parsed)
                    by_z[mid] = len(ex_list) - 1
                    changed_this_file = True

                added_in_mock = max(0, len(parsed["qs"]) - old_qs_cnt)
                for q in parsed["qs"]:
                    qid = q.get("qid")
                    if qid and qid not in before_qids[board]:
                        new_qids[board].add(qid)
                        before_qids[board].add(qid)
                if eid not in before_eids[board]:
                    ek = (board, eid)
                    rec = new_exams_map.setdefault(ek, {"board": board, "eid": eid, "name": parsed["e"], "mocks": 0, "questions": 0})
                    rec["mocks"] += 1
                    rec["questions"] += len(parsed["qs"])
                elif old_qs_cnt == 0 or added_in_mock > 0:
                    mk = (board, eid)
                    rec = new_mocks_map.setdefault(mk, {"board": board, "eid": eid, "examName": parsed["e"], "addedMocks": 0, "addedQs": 0})
                    if old_qs_cnt == 0 and s_mode == "nonmath":
                        rec["addedMocks"] += 1
                    rec["addedQs"] += added_in_mock
                if old_qs_cnt == 0 or added_in_mock > 0:
                    updated_exam_ids[board].add(eid)

            if changed_this_file or (s_mode == "math" and not os.path.exists(os.path.join(repo_dir, ex_file))):
                ex_list.sort(key=lambda m: (m.get("eid", ""), m.get("tr", ""), -_year_num(m.get("y", "")), m.get("z", "")))
                dirty_files[ex_file] = (ex_global, ex_list)

        # Merge Chapter-wise Quizzes (GK, Science, Computer, AND Math)
        ch_banks = {
            ("rrb", "GK"): ("data-chapter-gk.js", "MMH_CHAPTER_GK", rrb_gk),
            ("rrb", "Science"): ("data-chapter-sci.js", "MMH_CHAPTER_SCI", rrb_sci),
            ("rrb", "Math"): ("data-chapter-math.js", "MMH_CHAPTER_MATH", rrb_math_ch),
            ("ssc", "GK"): ("data-ssc-chapter-gk.js", "MMH_SSC_CHAPTER_GK", ssc_gk),
            ("ssc", "Computer"): ("data-ssc-chapter-comp.js", "MMH_SSC_CHAPTER_COMP", ssc_comp),
            ("ssc", "Math"): ("data-ssc-chapter-math.js", "MMH_SSC_CHAPTER_MATH", ssc_math_ch),
        }
        for board in ("rrb", "ssc"):
            for qid, part_payloads in fetched_ch[board].items():
                parts_meta = raw_cat[board]["ch_parts"].get(qid)
                if not parts_meta:
                    continue
                parsed_qz, new_qb = _parse_chapter_parts_to_quiz(board, parts_meta, part_payloads)
                if not parsed_qz:
                    continue
                subj = parsed_qz["sb"]
                fname, gname, bank_obj = ch_banks[(board, subj)]
                qz_list = bank_obj.setdefault("quizzes", [])
                qb_dict = bank_obj.setdefault("qbank", {})
                old_idx = next((i for i, x in enumerate(qz_list) if x["id"] == qid), None)
                old_ids = set()
                if old_idx is not None:
                    old_qz = qz_list[old_idx]
                    old_ids = {pid for p in old_qz.get("parts", []) for pid in p.get("qids", [])}
                    part_map = {p["p"]: p for p in old_qz.get("parts", [])}
                    for p in parsed_qz["parts"]:
                        part_map[p["p"]] = p
                    merged_parts = [part_map[k] for k in sorted(part_map.keys(), key=natural_part_key)]
                    parsed_qz["parts"] = merged_parts
                    if old_qz != parsed_qz:
                        qz_list[old_idx] = parsed_qz
                        dirty_files[fname] = (gname, bank_obj)
                else:
                    qz_list.append(parsed_qz)
                    dirty_files[fname] = (gname, bank_obj)

                for qq_id, vq in new_qb.items():
                    if qq_id not in qb_dict or qb_dict[qq_id] != vq:
                        qb_dict[qq_id] = vq
                        dirty_files[fname] = (gname, bank_obj)
                    if qq_id not in before_qids[board]:
                        new_qids[board].add(qq_id)
                        before_qids[board].add(qq_id)

                all_now_ids = {pid for p in parsed_qz["parts"] for pid in p.get("qids", [])}
                added_cnt = len(all_now_ids - old_ids)
                if added_cnt > 0 and not parsed_qz.get("am"):
                    tk = (board, subj, parsed_qz["c"].strip(), parsed_qz["st"].strip())
                    mkey = f"{parsed_qz['c'].strip().lower()}::{parsed_qz['st'].strip().lower()}"
                    trec = updated_topics_map.setdefault(tk, {
                        "board": board, "subject": subj, "chapter": parsed_qz["c"],
                        "subtopic": parsed_qz["st"], "addedQs": 0, "mergedKey": mkey,
                    })
                    trec["addedQs"] += added_cnt

    # Persist updated snapshot with mathEnabled flag
    live_snap["mathEnabled"] = True
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(live_snap, f, ensure_ascii=False, indent=2)

    bundle_paths = {
        "data-examwise.js": rrb_ex_path,
        "data-examwise-math.js": rrb_ex_math_path,
        "data-chapter-gk.js": rrb_gk_path,
        "data-chapter-sci.js": rrb_sci_path,
        "data-chapter-math.js": rrb_math_ch_path,
        "data-ssc-examwise.js": ssc_ex_path,
        "data-ssc-examwise-math.js": ssc_ex_math_path,
        "data-ssc-chapter-gk.js": ssc_gk_path,
        "data-ssc-chapter-comp.js": ssc_comp_path,
        "data-ssc-chapter-math.js": ssc_math_ch_path,
    }
    for bid in (live_snap.get("extra") or {}).keys():
        fname, _ = extra_board_bundle_info(bid)
        bundle_paths[fname] = os.path.join(repo_dir, fname)

    for fname, (gname, obj) in dirty_files.items():
        print(f"Updating {fname}...", flush=True)
        write_js_bundle(bundle_paths[fname], gname, obj)

    new_exams_list = sorted(new_exams_map.values(), key=lambda x: -x["questions"])
    new_mocks_list = sorted([x for x in new_mocks_map.values() if x["addedMocks"] > 0 or x["addedQs"] > 0], key=lambda x: -x["addedQs"])
    updated_topics_list = sorted(updated_topics_map.values(), key=lambda x: -x["addedQs"])
    total_new_qids = sum(len(v) for v in new_qids.values())

    if not dirty_files and not new_exams_list and not new_mocks_list and not updated_topics_list:
        print("Catalog checked (no new relevant questions). Snapshot updated.", flush=True)
        return 0

    meta_block = build_catalog_meta(
        repo_dir,
        rrb_ex, rrb_gk, rrb_sci, rrb_math_ch, rrb_ex_math,
        ssc_ex, ssc_gk, ssc_comp, ssc_math_ch, ssc_ex_math,
        extra_ex_map, live_snap,
    )
    prev_upd = {}
    if os.path.exists(upd_path):
        with open(upd_path, "r", encoding="utf-8") as f:
            prev_upd = json.load(f)
    new_ver = int(prev_upd.get("version") or 1) + 1

    parts_txt = []
    if need_math_bootstrap:
        parts_txt.append("Full Maths Added (RRB + SSC)")
    if new_exams_list:
        parts_txt.append(f"+{len(new_exams_list)} Exam{'s' if len(new_exams_list)!=1 else ''}")
    tot_new_mocks = sum(x["addedMocks"] for x in new_mocks_list) + sum(x["mocks"] for x in new_exams_list)
    if tot_new_mocks:
        parts_txt.append(f"+{tot_new_mocks} Mock{'s' if tot_new_mocks!=1 else ''}")
    if total_new_qids:
        parts_txt.append(f"+{total_new_qids:,} New PYQs")
    headline = " · ".join(parts_txt) if parts_txt else "Question Bank Updated"

    out_new_qids = {"rrb": sorted(new_qids["rrb"])[:600], "ssc": sorted(new_qids["ssc"])[:600]}
    out_upd_eids = {"rrb": sorted(updated_exam_ids["rrb"]), "ssc": sorted(updated_exam_ids["ssc"])}
    for bid in deltas["extra"].keys():
        if new_qids[bid]:
            out_new_qids[bid] = sorted(new_qids[bid])[:600]
        if updated_exam_ids[bid]:
            out_upd_eids[bid] = sorted(updated_exam_ids[bid])

    latest = {
        "version": new_ver,
        "date": now_ist_iso(),
        "title": headline,
        "counts": {
            "newExams": len(new_exams_list),
            "newMocks": tot_new_mocks,
            "newQuestions": total_new_qids,
            "updatedTopics": len(updated_topics_list),
        },
        "newExams": new_exams_list,
        "newMocks": new_mocks_list,
        "updatedTopics": updated_topics_list[:40],
        "appChanges": [
            "Mathematics Chapter-wise + Exam-wise PYQs added across Railway & SSC with SVG diagrams & LaTeX"
        ] if need_math_bootstrap else [],
        "newQids": out_new_qids,
        "updatedExamIds": out_upd_eids,
    }
    history = prev_upd.get("history") or []
    history = [{k: v for k, v in latest.items() if k != "newQids"}, *history][:12]

    upd_payload = {
        "version": new_ver,
        "updatedAt": now_ist_iso(),
        **meta_block,
        "latest": latest,
        "history": history,
    }
    with open(upd_path, "w", encoding="utf-8") as f:
        json.dump(upd_payload, f, ensure_ascii=False, indent=2)

    print(f"Sync complete -> updates.json v{new_ver}: {headline} (fetch_errs={fetch_errs})", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=os.path.dirname(SCRIPT_DIR))
    ap.add_argument("--email", default=os.environ.get("MMH_EMAIL", ""))
    ap.add_argument("--password", default=os.environ.get("MMH_PASSWORD", ""))
    ap.add_argument("--seed-snapshot", action="store_true")
    ap.add_argument("--force", default="false")
    args = ap.parse_args()
    force_flag = str(args.force).strip().lower() in ("1", "true", "yes")
    return run_sync(os.path.abspath(args.repo_dir), args.email, args.password, seed_snapshot=args.seed_snapshot, force=force_flag)


if __name__ == "__main__":
    raise SystemExit(main())
