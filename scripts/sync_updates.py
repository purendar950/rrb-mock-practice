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
    GA_GENERAL_PREFIXES,
    classify_exam_question as classify_rrb_exam_q,
    extract_question_record,
    natural_part_key,
    row_to_viewer_q,
)
from build_ssc_outputs import (  # noqa: E402
    GA_PREFIXES_LOWER,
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
    "address/sentence matching", "age problems", "alphanumeric series", "analogy",
    "blood relation", "blood relations", "calendar", "classification", "clock",
    "clock & calendar", "coding & decoding", "coding and decoding", "counting figures",
    "critical reasoning", "cube", "data sufficiency", "decision making", "dice",
    "dice & cube", "dictionary / alphabetical order", "digit operations", "direction",
    "direction & distance", "eligibility", "embedded figures", "figure analogy",
    "figure completing", "figure series", "figure series & figure analogy", "inequality",
    "input-output", "letter & alphanumeric series", "letter analogy", "letter series",
    "letter/alphabetical analogy", "letter/word position analysis",
    "mathematical operations", "matrix", "mirror image", "missing number",
    "mixed analogy", "mixed arrangement", "non-verbal",
    "non-verbal: counting figures", "non-verbal: embedded figures",
    "non-verbal: mirror & water images", "non-verbal: paper folding & cutting",
    "number analogy", "number series", "odd one out", "order & ranking",
    "order and ranking", "paper folding",
    "paper folding, cutting & mirror/water images", "seating & mixed arrangement",
    "seating arrangement", "situational judgement", "statement & argument",
    "statement & assumption", "statement & conclusion",
    "statement & course of action", "statement, assumption & argument", "syllogism",
    "venn diagram", "venn diagrams", "word analogy", "word formation",
    "word formation & letter/word position",
}

ENGLISH_PREFIXES_LOWER = {
    "active passive voice", "antonym", "antonyms", "cloze test", "comprehension",
    "confusing words", "direct indirect (narration)", "fill in the blanks",
    "homophones and homonyms", "idioms and phrases", "narration",
    "one word substitution", "para jumbles", "para jumbles (pqrs)", "passage",
    "phrasal verbs", "reading comprehension", "sentence completion",
    "sentence improvement", "sentence rearrangement", "spelling check",
    "spotting errors", "synonym", "synonyms", "vocabulary", "word usage",
}

GA_PLUS_COMP_LOWER = {x.lower() for x in GA_GENERAL_PREFIXES} | set(GA_PREFIXES_LOWER) | {"computer"}

# (board, subj, filename, global_var, only_eids_or_None, skip_eids_or_None)
LAZY_EXAM_SPECS = [
    ("rrb", "Math",      "data-examwise-math.js",          "MMH_EXAMWISE_MATH",          None,   None),
    ("rrb", "Reasoning", "data-examwise-reasoning.js",     "MMH_EXAMWISE_REASONING",     None,   None),
    ("rrb", "English",   "data-examwise-english.js",       "MMH_EXAMWISE_ENGLISH",       None,   None),
    ("ssc", "Math",      "data-ssc-examwise-math.js",      "MMH_SSC_EXAMWISE_MATH",      None,   {"steno"}),
    ("ssc", "Reasoning", "data-ssc-examwise-reasoning.js", "MMH_SSC_EXAMWISE_REASONING", None,   None),
    ("ssc", "English",   "data-ssc-examwise-english.js",   "MMH_SSC_EXAMWISE_ENGLISH",   None,   None),
    ("ssc", "Hindi",     "data-ssc-examwise-hindi.js",     "MMH_SSC_EXAMWISE_HINDI",     {"gd"}, None),
]

# (board, subj, filename, global_var, is_lazy)
ALL_CH_BANKS_SPEC = [
    ("rrb", "GK",        "data-chapter-gk.js",            "MMH_CHAPTER_GK",            False),
    ("rrb", "Science",   "data-chapter-sci.js",           "MMH_CHAPTER_SCI",           False),
    ("rrb", "Math",      "data-chapter-math.js",          "MMH_CHAPTER_MATH",          True),
    ("rrb", "Reasoning", "data-chapter-reasoning.js",     "MMH_CHAPTER_REASONING",     True),
    ("rrb", "Computer",  "data-chapter-comp.js",          "MMH_CHAPTER_COMP",          True),
    ("ssc", "GK",        "data-ssc-chapter-gk.js",        "MMH_SSC_CHAPTER_GK",        False),
    ("ssc", "Computer",  "data-ssc-chapter-comp.js",      "MMH_SSC_CHAPTER_COMP",      False),
    ("ssc", "Math",      "data-ssc-chapter-math.js",      "MMH_SSC_CHAPTER_MATH",      True),
    ("ssc", "Reasoning", "data-ssc-chapter-reasoning.js", "MMH_SSC_CHAPTER_REASONING", True),
    ("ssc", "English",   "data-ssc-chapter-english.js",   "MMH_SSC_CHAPTER_ENGLISH",   True),
]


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
    if s in ("reasoning", "general intelligence", "logical reasoning", "mental ability"):
        return "Reasoning"
    if s in ("english", "english language", "english comprehension"):
        return "English"
    if s in ("hindi", "general hindi"):
        return "Hindi"
    if s == "computer":
        return "Computer"
    if s == "science" and board != "ssc":
        return "Science"
    return "GK"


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
        for subj in ("GK", "Science", "Math", "Reasoning", "Computer", "English", "Hindi"):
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

    parts_list = collect_ssc_chapter_parts(("General Awareness", "Computer", "Math", "Reasoning", "English", "Hindi"))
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


def _summarize_board_exams_meta(
    board: str,
    main_ex: list[dict],
    lazy_ex_map: dict[str, list[dict]],
    exam_order: list[str],
    exam_meta_dict: dict,
    icons_dict: dict,
    live_exams: dict,
    default_icon: str,
):
    counts = defaultdict(lambda: defaultdict(int))
    by_mock_seen = defaultdict(set)
    for m in main_ex:
        eid = m["eid"]
        by_mock_seen[eid].add(m["z"])
        counts[eid]["mocks"] += 1
        for q in m.get("qs", []):
            counts[eid][q.get("sb", "GK")] += 1
    for sb, lst in lazy_ex_map.items():
        for m in lst:
            eid = m["eid"]
            if m.get("qs"):
                by_mock_seen[eid].add(m["z"])
                counts[eid][sb] += len(m["qs"])

    order = list(exam_order)
    for eid in sorted(counts.keys()):
        if eid not in order:
            order.insert(0 if eid != "rrb-section-controller" else len(order), eid)

    subj_order = ["GK", "Science", "Computer", "Math", "Reasoning", "English", "Hindi"]
    short_lbl = {"GK": "GK", "Science": "Sci", "Computer": "Comp", "Math": "Math", "Reasoning": "Reas", "English": "Eng", "Hindi": "Hin"}
    out = []
    for eid in order:
        cnt = counts[eid]
        m_cnt = len(by_mock_seen[eid])
        meta = exam_meta_dict.get(eid) or {}
        name = meta.get("name") or _title_from_slug(eid, (live_exams.get(eid) or {}).get("title"))
        if m_cnt == 0 and board == "rrb" and eid == "rrb-section-controller":
            out.append({
                "eid": eid, "name": name, "sub": "8 mocks · Math, Reasoning & English",
                "icon": icons_dict.get(eid, "🚦"), "badge": "Sync Soon", "locked": True,
                "mockCount": 0, "qCount": 0,
            })
            continue
        if m_cnt == 0:
            continue
        parts = [f"{short_lbl.get(sb, sb)} ({cnt[sb]:,})" for sb in subj_order if cnt[sb] > 0]
        tot_q = sum(cnt[sb] for sb in subj_order)
        out.append({
            "eid": eid, "name": name,
            "sub": " · ".join(parts) if parts else f"{tot_q:,} Qs",
            "icon": icons_dict.get(eid, default_icon),
            "badge": f"{m_cnt} mocks",
            "locked": False,
            "mockCount": m_cnt,
            "qCount": tot_q,
        })
    return out


def build_catalog_meta(
    repo_dir: str,
    ex_main_map: dict,
    ex_lazy_map: dict,
    ch_banks_map: dict,
    extra_ex_map=None,
    live_snap=None,
) -> dict:
    extra_ex_map = extra_ex_map or {}
    rrb_ex = ex_main_map.get("rrb", [])
    ssc_ex = ex_main_map.get("ssc", [])
    rrb_lazy = ex_lazy_map.get("rrb", {})
    ssc_lazy = ex_lazy_map.get("ssc", {})
    rrb_live_ex = (live_snap or {}).get("rrb", {}).get("exams", {})
    ssc_live_ex = (live_snap or {}).get("ssc", {}).get("exams", {})

    rrb_exams_meta = _summarize_board_exams_meta(
        "rrb", rrb_ex, rrb_lazy,
        ["ntpc-ug", "ntpcg", "group-d", "rrb-technician-gr3", "alp", "rrb-je", "rrb-technician-gr1", "rrb-section-controller"],
        RRB_EXAM_META, RRB_DEFAULT_ICONS, rrb_live_ex, "🚆",
    )
    ssc_exams_meta = _summarize_board_exams_meta(
        "ssc", ssc_ex, ssc_lazy,
        ["cgl", "gd", "selection-post", "chsl", "mts", "steno", "cpo"],
        SSC_EXAM_META, SSC_DEFAULT_ICONS, ssc_live_ex, "🏛️",
    )

    rrb_ch = {sb: ch_banks_map.get(("rrb", sb), {"quizzes": [], "qbank": {}}) for sb in ("GK", "Science", "Math", "Reasoning", "Computer")}
    ssc_ch = {sb: ch_banks_map.get(("ssc", sb), {"quizzes": [], "qbank": {}}) for sb in ("GK", "Computer", "Math", "Reasoning", "English")}

    rrb_ch_years = sorted({str(q["y"]) for b in rrb_ch.values() for q in b.get("quizzes", []) if q.get("y")}, reverse=True)
    ssc_ch_years = sorted({str(q["y"]) for b in ssc_ch.values() for q in b.get("quizzes", []) if q.get("y")}, reverse=True)

    rrb_ex_q = sum(len(m.get("qs", [])) for m in rrb_ex)
    ssc_ex_q = sum(len(m.get("qs", [])) for m in ssc_ex)
    rrb_m_lst = rrb_lazy.get("Math", [])
    ssc_m_lst = ssc_lazy.get("Math", [])
    rrb_ex_m_q = sum(len(m.get("qs", [])) for m in rrb_m_lst)
    ssc_ex_m_q = sum(len(m.get("qs", [])) for m in ssc_m_lst)
    rrb_ex_r_q = sum(len(m.get("qs", [])) for m in rrb_lazy.get("Reasoning", []))
    rrb_ex_e_q = sum(len(m.get("qs", [])) for m in rrb_lazy.get("English", []))
    ssc_ex_r_q = sum(len(m.get("qs", [])) for m in ssc_lazy.get("Reasoning", []))
    ssc_ex_e_q = sum(len(m.get("qs", [])) for m in ssc_lazy.get("English", []))
    ssc_ex_h_q = sum(len(m.get("qs", [])) for m in ssc_lazy.get("Hindi", []))

    rrb_gk_u = len(rrb_ch["GK"].get("qbank", {}))
    rrb_sci_u = len(rrb_ch["Science"].get("qbank", {}))
    rrb_math_u = len(rrb_ch["Math"].get("qbank", {}))
    rrb_rea_u = len(rrb_ch["Reasoning"].get("qbank", {}))
    rrb_comp_u = len(rrb_ch["Computer"].get("qbank", {}))

    ssc_gk_u = len(ssc_ch["GK"].get("qbank", {}))
    ssc_comp_u = len(ssc_ch["Computer"].get("qbank", {}))
    ssc_math_u = len(ssc_ch["Math"].get("qbank", {}))
    ssc_rea_u = len(ssc_ch["Reasoning"].get("qbank", {}))
    ssc_eng_u = len(ssc_ch["English"].get("qbank", {}))

    boards_meta_snap = (live_snap or {}).get("boardsMeta", {})
    boards_order = (live_snap or {}).get("boardsOrder") or ["ssc", "rrb"]
    boards_list = []
    extra_meta = {}
    extra_ex_mocks = 0
    extra_ex_qs = 0

    rrb_tot_ex_qs = rrb_ex_q + rrb_ex_m_q + rrb_ex_r_q + rrb_ex_e_q
    ssc_tot_ex_qs = ssc_ex_q + ssc_ex_m_q + ssc_ex_r_q + ssc_ex_e_q + ssc_ex_h_q

    for bid in boards_order:
        bm = boards_meta_snap.get(bid, {})
        if bid == "rrb":
            up_rrb = [_title_from_slug(eid, info.get("title")) for eid, info in rrb_live_ex.items() if info.get("comingSoon")]
            boards_list.append({
                "id": "rrb", "label": bm.get("label", "Railway (RRB)"), "short": "RRB",
                "emoji": bm.get("emoji", "🚂"), "comingSoon": False,
                "examCount": sum(1 for e in rrb_exams_meta if not e["locked"]),
                "mockCount": len({m["z"] for m in rrb_ex} | {m["z"] for lst in rrb_lazy.values() for m in lst}),
                "qCount": rrb_tot_ex_qs,
                "subtitle": bm.get("subtitle", "NTPC, Group D, ALP, RPF..."), "upcomingExams": up_rrb,
            })
        elif bid == "ssc":
            up_ssc = [_title_from_slug(eid, info.get("title")) for eid, info in ssc_live_ex.items() if info.get("comingSoon")]
            boards_list.append({
                "id": "ssc", "label": bm.get("label", "SSC (CGL · CHSL · GD)"), "short": "SSC",
                "emoji": bm.get("emoji", "🏛️"), "comingSoon": False,
                "examCount": len(ssc_exams_meta), "mockCount": len(ssc_ex), "qCount": ssc_tot_ex_qs,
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
            "rrbExamMathMocks": len(rrb_m_lst),
            "rrbExamMathQs": rrb_ex_m_q,
            "rrbExamReasoningQs": rrb_ex_r_q,
            "rrbExamEnglishQs": rrb_ex_e_q,
            "rrbChGK": rrb_gk_u,
            "rrbChSci": rrb_sci_u,
            "rrbChMath": rrb_math_u,
            "rrbChReasoning": rrb_rea_u,
            "rrbChComp": rrb_comp_u,
            "rrbChTotal": rrb_gk_u + rrb_sci_u,
            "sscExamMocks": len(ssc_ex),
            "sscExamQs": ssc_ex_q,
            "sscExamMathMocks": len(ssc_m_lst),
            "sscExamMathQs": ssc_ex_m_q,
            "sscExamReasoningQs": ssc_ex_r_q,
            "sscExamEnglishQs": ssc_ex_e_q,
            "sscExamHindiQs": ssc_ex_h_q,
            "sscChGK": ssc_gk_u,
            "sscChComp": ssc_comp_u,
            "sscChMath": ssc_math_u,
            "sscChReasoning": ssc_rea_u,
            "sscChEnglish": ssc_eng_u,
            "sscChTotal": ssc_gk_u + ssc_comp_u,
            "extraExamMocks": extra_ex_mocks,
            "extraExamQs": extra_ex_qs,
            "activeBoardsCount": sum(1 for b in boards_list if not b["comingSoon"]),
            "mathEnabled": bool(rrb_math_u > 0 or ssc_math_u > 0 or rrb_ex_m_q > 0 or ssc_ex_m_q > 0),
            "allSubjectsEnabled": bool(rrb_rea_u > 0 or ssc_rea_u > 0 or ssc_eng_u > 0),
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
    return classify_subject_exam_q("Math", board, eid, sname, tp, idx_in_sec)


def classify_subject_exam_q(target_subj: str, board: str, eid: str, sname: str, tp: str, idx_in_sec: int, tier: str = "") -> str | None:
    sec_u = (sname or "").strip().upper()
    sec_norm = re.sub(r"[_-]+", " ", sec_u).strip()
    is_generic_part = sec_norm in ("GENERAL", "TEST", "FULL LENGTH TESTS", "ALL", "PART A", "PART B", "SECTION A", "TIER 2", "TIER II") or bool(
        re.match(r"^(?:PART|SECTION|MODULE|PAPER)\s*\d+$", sec_norm)
    )
    pref = tp.split(":", 1)[0].strip().lower() if ":" in (tp or "") else (tp or "").strip().lower()
    if target_subj == "Math":
        if sec_u in ("MATH", "MATHS", "MATHEMATICS", "QUANTITATIVE APTITUDE", "QUANT", "ARITHMETIC", "NUMERICAL ABILITY", "NUMERICAL AND MATHEMATICAL ABILITY"):
            return "Math"
        if board == "ssc":
            if eid == "mts" and "MATH" in sec_u:
                if pref in MATH_PREFIXES_LOWER:
                    return "Math"
                if idx_in_sec < 20 and pref not in REASONING_HINTS_LOWER:
                    return "Math"
                return None
            if eid == "chsl" and sec_norm == "SECTION 1":
                if pref in MATH_PREFIXES_LOWER:
                    return "Math"
                if idx_in_sec < 30 and pref not in REASONING_HINTS_LOWER and (not pref or pref == "miscellaneous"):
                    return "Math"
                return None
        if is_generic_part:
            if pref in MATH_PREFIXES_LOWER:
                return "Math"
        return None

    if target_subj == "Reasoning":
        if sec_u in ("REASONING", "GENERAL INTELLIGENCE", "GENERAL INTELLIGENCE AND REASONING", "GENERAL INTELLIGENCE & REASONING", "GI & REASONING", "LOGICAL REASONING", "MENTAL ABILITY"):
            return "Reasoning"
        if board == "ssc":
            if eid == "mts" and "MATH" in sec_u:
                if pref in REASONING_HINTS_LOWER and not (idx_in_sec < 20 and pref in MATH_PREFIXES_LOWER):
                    return "Reasoning"
                if idx_in_sec >= 20 and pref not in MATH_PREFIXES_LOWER:
                    return "Reasoning"
                return None
            if eid == "chsl" and sec_norm == "SECTION 1":
                if pref in REASONING_HINTS_LOWER and not (idx_in_sec < 30 and pref in MATH_PREFIXES_LOWER):
                    return "Reasoning"
                if idx_in_sec >= 30 and pref not in MATH_PREFIXES_LOWER:
                    return "Reasoning"
                return None
        if is_generic_part:
            if pref in REASONING_HINTS_LOWER:
                return "Reasoning"
        return None

    if target_subj == "English":
        if sec_u in ("ENGLISH", "ENGLISH LANGUAGE", "ENGLISH COMPREHENSION", "ENGLISH LANGUAGE AND COMPREHENSION", "GENERAL ENGLISH"):
            return "English"
        if board == "ssc":
            if eid == "cpo" and (tier.lower() == "tier2" or re.match(r"^(?:SECTION|PART)\s+\d+$", sec_norm)):
                return "English"
            if eid == "mts" and "ENGLISH" in sec_u:
                if pref in ENGLISH_PREFIXES_LOWER:
                    return "English"
                if idx_in_sec >= 25 and pref not in GA_PLUS_COMP_LOWER:
                    return "English"
                return None
            if eid == "chsl" and sec_norm == "SECTION 2":
                if pref in ENGLISH_PREFIXES_LOWER:
                    return "English"
                if idx_in_sec < 40 and pref not in GA_PLUS_COMP_LOWER:
                    return "English"
                return None
        if is_generic_part:
            if pref in ENGLISH_PREFIXES_LOWER:
                return "English"
        return None

    if target_subj == "Hindi":
        if sec_u in ("HINDI", "GENERAL HINDI"):
            return "Hindi"
        return None

    return None


def _parse_exam_mock_sections(board: str, meta: dict, d: dict, live_exams: dict, subject_mode: str = "nonmath") -> dict | None:
    eid = meta["exam_id"]
    tier_str = str(meta.get("tier") or "")
    secs = d.get("sections", {})
    qdict = d.get("questions", {})
    mock_qs = []
    seen = set()
    canon_mode = "nonmath" if subject_mode == "nonmath" else subject_mode.capitalize()
    fallback_by_subj = {
        "Math": "Mathematics: Quantitative Aptitude",
        "Reasoning": "Reasoning: General Intelligence",
        "English": "English: Grammar & Comprehension",
        "Hindi": "Hindi: Vyakaran & Bodh",
    }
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
            if canon_mode != "nonmath":
                subj = classify_subject_exam_q(canon_mode, board, eid, sname, tp, idx_in_sec, tier=tier_str)
                fallback_tp = fallback_by_subj.get(canon_mode, canon_mode)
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
                if rec.get("solution_image"):
                    vq["si"] = rec["solution_image"]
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

    print("Checking MockMatrixHub public catalogs (all boards & all subjects)...", flush=True)
    live_snap, raw_cat = fetch_public_snapshot()

    bundle_paths = {
        "data-examwise.js": os.path.join(repo_dir, "chunks", "examwise", "rrb", "index.js"),
        "data-ssc-examwise.js": os.path.join(repo_dir, "chunks", "examwise", "ssc", "index.js"),
    }
    ex_main_map = {
        "rrb": read_js_bundle(bundle_paths["data-examwise.js"], []),
        "ssc": read_js_bundle(bundle_paths["data-ssc-examwise.js"], []),
    }

    ex_lazy_map = {"rrb": {}, "ssc": {}}
    ex_lazy_boot_flag = {}
    for board, subj, fname, gname, _, _ in LAZY_EXAM_SPECS:
        p = os.path.join(repo_dir, fname)
        bundle_paths[fname] = p
        ex_lazy_boot_flag[(board, subj)] = not os.path.exists(p)
        ex_lazy_map[board][subj] = read_js_bundle(p, [])

    ch_banks_map = {}
    ch_spec_by_key = {}
    for board, subj, fname, gname, is_lazy in ALL_CH_BANKS_SPEC:
        p = os.path.join(repo_dir, fname)
        bundle_paths[fname] = p
        ch_banks_map[(board, subj)] = read_js_bundle(p, {"quizzes": [], "qbank": {}})
        ch_spec_by_key[(board, subj)] = (fname, gname, is_lazy)

    extra_ex_map = {}
    for bid in (live_snap.get("extra") or {}).keys():
        fname, _ = extra_board_bundle_info(bid)
        p = os.path.join(repo_dir, fname)
        bundle_paths[fname] = p
        extra_ex_map[bid] = read_js_bundle(p, [])

    math_bundles_ready = all(
        os.path.exists(bundle_paths[fn])
        for fn in ("data-examwise-math.js", "data-chapter-math.js", "data-ssc-examwise-math.js", "data-ssc-chapter-math.js")
    )
    all_lazy_ready = all(os.path.exists(bundle_paths[spec[2]]) for spec in LAZY_EXAM_SPECS) and all(
        os.path.exists(bundle_paths[spec[2]]) for spec in ALL_CH_BANKS_SPEC
    )

    if seed_snapshot or not os.path.exists(snap_path):
        live_snap["mathEnabled"] = math_bundles_ready
        live_snap["allSubjectsEnabled"] = all_lazy_ready
        meta_block = build_catalog_meta(repo_dir, ex_main_map, ex_lazy_map, ch_banks_map, extra_ex_map, live_snap)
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
            "title": "All Boards & All Subjects Watch Ready",
            "counts": {"newExams": 0, "newMocks": 0, "newQuestions": 0, "updatedTopics": 0},
            "newExams": [],
            "newMocks": [],
            "updatedTopics": [],
            "appChanges": [
                "Enabled lazy bundles for Maths, Reasoning, English, Hindi (GD) & RRB Computer with SVG/image rendering",
                "Offline SW runtime caching active for MathJax & external Maths/Reasoning CDN images",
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
        print(f"Seeded catalog-snapshot.json (mathEnabled={math_bundles_ready}, allSubjects={all_lazy_ready}) & updates.json (v{ver}).", flush=True)
        return 0

    with open(snap_path, "r", encoding="utf-8") as f:
        old_snap = json.load(f)

    deltas = diff_catalog(old_snap, live_snap, force=force)

    # Reconcile: if any live catalog mock is missing from ALL local bundles (e.g. previously unparsed/failed), queue it automatically.
    present_by_board = {}
    for b in ("rrb", "ssc"):
        present = {m["z"] for m in ex_main_map[b] if m.get("qs")}
        for lst in ex_lazy_map[b].values():
            present |= {m["z"] for m in lst if m.get("qs")}
        present_by_board[b] = present
        missing = [
            mid for mid, mm in live_snap[b]["mocks"].items()
            if mid not in present and int(mm.get("qs") or 0) > 0
        ]
        if missing:
            print(f"Reconciling {len(missing)} {b.upper()} catalog mock(s) missing from local bundles: {missing[:10]}", flush=True)
            deltas[b]["mocks"] = sorted(set(deltas[b]["mocks"]) | set(missing))

    # Bootstrap any missing lazy exam or chapter subject bundle cleanly
    boot_new_subjs = []
    boot_mock_jobs = {"rrb": set(), "ssc": set()}
    for board, subj, fname, _, only_eids, skip_eids in LAZY_EXAM_SPECS:
        need_this = (not os.path.exists(bundle_paths[fname])) or (subj == "Math" and not old_snap.get("mathEnabled"))
        if not need_this:
            continue
        if subj not in boot_new_subjs:
            boot_new_subjs.append(subj)
        existing_mids = {m["z"] for m in ex_lazy_map[board][subj]}
        for mid, mm in live_snap[board]["mocks"].items():
            eid = mm.get("eid") or mm.get("exam_id", "")
            if only_eids and eid not in only_eids:
                continue
            if skip_eids and eid in skip_eids:
                continue
            if mid not in existing_mids:
                boot_mock_jobs[board].add(mid)

    for board, subj, fname, _, is_lazy in ALL_CH_BANKS_SPEC:
        if not is_lazy:
            continue
        need_this = (not os.path.exists(bundle_paths[fname])) or (subj == "Math" and not old_snap.get("mathEnabled"))
        if not need_this:
            continue
        if subj not in boot_new_subjs:
            boot_new_subjs.append(subj)
        existing_ch_ids = {q["id"] for q in ch_banks_map[(board, subj)].get("quizzes", [])}
        for qid, meta in live_snap[board]["chapters"].items():
            if meta.get("subject") == subj and qid not in existing_ch_ids and qid not in deltas[board]["chapters"]:
                deltas[board]["chapters"][qid] = list(meta.get("parts", []))

    for b in ("rrb", "ssc"):
        deltas[b]["mocks"] = sorted(set(deltas[b]["mocks"]) | boot_mock_jobs[b])
    cat_delta_mocks = {b: set(deltas[b]["mocks"]) for b in ("rrb", "ssc")}

    n_mock_deltas = sum(len(deltas[b]["mocks"]) for b in ("rrb", "ssc")) + sum(len(v["mocks"]) for v in deltas["extra"].values())
    n_ch_deltas = sum(len(deltas[b]["chapters"]) for b in ("rrb", "ssc"))
    if n_mock_deltas == 0 and n_ch_deltas == 0:
        if live_snap.get("boardsMeta") != old_snap.get("boardsMeta") or not old_snap.get("allSubjectsEnabled"):
            live_snap["mathEnabled"] = math_bundles_ready
            live_snap["allSubjectsEnabled"] = all_lazy_ready
            with open(snap_path, "w", encoding="utf-8") as f:
                json.dump(live_snap, f, ensure_ascii=False, indent=2)
        print("Public catalog unchanged (0 deltas). Nothing to sync.", flush=True)
        return 0

    print(f"Sync queue: {n_mock_deltas} mocks, {n_ch_deltas} chapter quizzes (bootstrap={boot_new_subjs or 'none'}).", flush=True)
    if not email or not password:
        print("ERROR: Changes detected on mockmatrixhub.in, but MMH_EMAIL / MMH_PASSWORD are missing!", file=sys.stderr)
        return 2

    tm = TokenManager(email, password)
    tm.login()
    print("Authenticated OK with MockMatrixHub.", flush=True)

    before_eids = {
        "rrb": {m["eid"] for m in ex_main_map["rrb"] if m.get("qs")} | {m["eid"] for lst in ex_lazy_map["rrb"].values() for m in lst if m.get("qs")},
        "ssc": {m["eid"] for m in ex_main_map["ssc"] if m.get("qs")} | {m["eid"] for lst in ex_lazy_map["ssc"].values() for m in lst if m.get("qs")},
    }
    before_mids = {}
    before_qids = {}
    for b in ("rrb", "ssc"):
        m_ids = {m["z"] for m in ex_main_map[b] if m.get("qs")}
        s_ids = {q["qid"] for m in ex_main_map[b] for q in m.get("qs", []) if q.get("qid")}
        for lst in ex_lazy_map[b].values():
            for m in lst:
                if m.get("qs"):
                    m_ids.add(m["z"])
                for q in m.get("qs", []):
                    if q.get("qid"):
                        s_ids.add(q["qid"])
        for (bk_b, _), bank in ch_banks_map.items():
            if bk_b == b:
                s_ids |= set(bank.get("qbank", {}).keys())
        before_mids[b] = m_ids
        before_qids[b] = s_ids
    for bid in deltas["extra"].keys():
        ex_l = extra_ex_map.get(bid, [])
        before_eids[bid] = {m["eid"] for m in ex_l if m.get("qs")}
        before_mids[bid] = {m["z"] for m in ex_l if m.get("qs")}
        before_qids[bid] = {q["qid"] for m in ex_l for q in m.get("qs", []) if q.get("qid")}

    new_qids = defaultdict(set)
    new_exams_map = {}
    new_exam_mids_seen = defaultdict(set)
    new_mocks_map = {}
    new_mock_mids_seen = defaultdict(set)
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
        failed_mocks = defaultdict(set)
        fetch_errs = 0
        done_jobs = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            futs = [ex.submit(fetch_job, *j) for j in jobs]
            for fut in concurrent.futures.as_completed(futs):
                done_jobs += 1
                kind, board, iid, part, data, err = fut.result()
                if err or not data:
                    fetch_errs += 1
                    if kind == "mock":
                        failed_mocks[board].add(iid)
                    print(f"  WARN fetch failed ({board} {kind} {iid} {part or ''}): {err}", flush=True)
                elif kind == "mock":
                    fetched_mocks[board][iid] = data
                else:
                    fetched_ch[board][iid][part] = data
                if done_jobs % 150 == 0 or done_jobs == len(jobs):
                    print(f"  Fetched {done_jobs}/{len(jobs)} items (errors={fetch_errs})", flush=True)

        # Build exam-wise targets: base nonmath + every lazy subject bundle + extra unlocked boards
        exam_targets = [
            ("rrb", ex_main_map["rrb"], "data-examwise.js", "MMH_EXAMWISE", raw_cat["rrb"], "nonmath", False),
            ("ssc", ex_main_map["ssc"], "data-ssc-examwise.js", "MMH_SSC_EXAMWISE", raw_cat["ssc"], "nonmath", False),
        ]
        for board, subj, fname, gname, only_eids, skip_eids in LAZY_EXAM_SPECS:
            need_create = ex_lazy_boot_flag.get((board, subj), False)
            exam_targets.append((board, ex_lazy_map[board][subj], fname, gname, raw_cat[board], subj, need_create))
        for bid in deltas["extra"].keys():
            fname, gname = extra_board_bundle_info(bid)
            extra_ex_map.setdefault(bid, [])
            exam_targets.append((bid, extra_ex_map[bid], fname, gname, raw_cat["extra"][bid], "nonmath", False))

        # Check filter constraints per lazy exam bundle
        exam_filter_map = {(b, s): (oe, se) for b, s, _, _, oe, se in LAZY_EXAM_SPECS}

        for board, ex_list, ex_file, ex_global, board_cat, s_mode, need_create in exam_targets:
            if not fetched_mocks[board] and not need_create:
                continue
            by_z = {m["z"]: i for i, m in enumerate(ex_list)}
            changed_this_file = False
            delta_set = cat_delta_mocks.get(board, set(fetched_mocks[board].keys()))
            only_eids, skip_eids = exam_filter_map.get((board, s_mode), (None, None))
            for mid, raw_d in fetched_mocks[board].items():
                meta = board_cat["mocks"][mid]
                eid_m = meta.get("exam_id", "")
                if only_eids and eid_m not in only_eids:
                    continue
                if skip_eids and eid_m in skip_eids:
                    continue
                # Skip re-parsing already up-to-date bundles when a mock was only fetched for another missing lazy bundle
                if (not need_create) and (mid not in delta_set) and os.path.exists(bundle_paths[ex_file]) and (s_mode == "nonmath" or mid in by_z):
                    continue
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
                    if mid not in new_exam_mids_seen[ek]:
                        new_exam_mids_seen[ek].add(mid)
                        rec["mocks"] += 1
                    rec["questions"] += len(parsed["qs"])
                elif mid not in before_mids.get(board, set()) or added_in_mock > 0:
                    mk = (board, eid)
                    rec = new_mocks_map.setdefault(mk, {"board": board, "eid": eid, "examName": parsed["e"], "addedMocks": 0, "addedQs": 0})
                    if mid not in before_mids.get(board, set()) and mid not in new_mock_mids_seen[mk]:
                        new_mock_mids_seen[mk].add(mid)
                        rec["addedMocks"] += 1
                    rec["addedQs"] += added_in_mock
                if old_qs_cnt == 0 or added_in_mock > 0:
                    updated_exam_ids[board].add(eid)

            if changed_this_file or need_create:
                ex_list.sort(key=lambda m: (m.get("eid", ""), m.get("tr", ""), -_year_num(m.get("y", "")), m.get("z", "")))
                dirty_files[ex_file] = (ex_global, ex_list)

        # Merge Chapter-wise Quizzes across all subjects (GK, Science, Computer, Math, Reasoning, English)
        for board in ("rrb", "ssc"):
            for qid, part_payloads in fetched_ch[board].items():
                parts_meta = raw_cat[board]["ch_parts"].get(qid)
                if not parts_meta:
                    continue
                parsed_qz, new_qb = _parse_chapter_parts_to_quiz(board, parts_meta, part_payloads)
                if not parsed_qz:
                    continue
                subj = parsed_qz["sb"]
                spec = ch_spec_by_key.get((board, subj))
                if not spec:
                    continue
                fname, gname, _ = spec
                bank_obj = ch_banks_map[(board, subj)]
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

    for fname, (gname, obj) in dirty_files.items():
        print(f"Updating {fname}...", flush=True)
        if fname in ("data-examwise.js", "data-ssc-examwise.js"):
            board = "rrb" if fname == "data-examwise.js" else "ssc"
            root = os.path.join(repo_dir, "chunks", "examwise", board)
            os.makedirs(root, exist_ok=True)
            catalog = []
            for mock in obj:
                eid = re.sub(r"[^A-Za-z0-9_]", "_", str(mock.get("eid", "unknown")))
                mid = re.sub(r"[^A-Za-z0-9_]", "_", str(mock.get("z", "mock")))
                target = os.path.join(root, eid, mid + ".js")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                prefix = "MMH_EXAMWISE" if board == "rrb" else "MMH_SSC_EXAMWISE"
                with open(target, "w", encoding="utf-8") as out:
                    out.write(f"window.{prefix}_{eid}_{mid}=")
                    json.dump([mock], out, ensure_ascii=False, separators=(",", ":"))
                    out.write(";")
                stub = {k: v for k, v in mock.items() if k != "qs"}
                stub["qs"] = [{k: q.get(k) for k in ("qid", "sb", "sc", "tp") if k in q} for q in mock.get("qs", [])]
                catalog.append(stub)
            with open(bundle_paths[fname], "w", encoding="utf-8") as out:
                out.write(f"window.{gname}=")
                json.dump(catalog, out, ensure_ascii=False, separators=(",", ":"))
                out.write(";")
        else:
            write_js_bundle(bundle_paths[fname], gname, obj)

    try:
        from sync_ssc_ai_quiz import sync_ssc_ai_quiz
        sync_ssc_ai_quiz(repo_dir)
    except Exception as exc:
        print(f"WARN SSC-ai-quiz sync failed: {exc}", flush=True)

    try:
        from build_chapter_chunks import build_chapter_chunks
        ch_targets = {fn for fn in dirty_files if "chapter" in fn} | {"data-ssc-ai-quiz.js"}
        build_chapter_chunks(repo_dir, ch_targets)
    except Exception as exc:
        print(f"WARN chapter chunk build failed: {exc}", flush=True)

    # Refresh flags after writing bundles; keep errored mocks out of saved snapshot so next run retries cleanly
    for b in ("rrb", "ssc"):
        for fmid in failed_mocks.get(b, ()):
            old_entry = old_snap.get(b, {}).get("mocks", {}).get(fmid)
            if old_entry is not None:
                live_snap[b]["mocks"][fmid] = old_entry
            else:
                live_snap[b]["mocks"].pop(fmid, None)
    live_snap["mathEnabled"] = True
    live_snap["allSubjectsEnabled"] = True
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(live_snap, f, ensure_ascii=False, indent=2)

    new_exams_list = sorted(new_exams_map.values(), key=lambda x: -x["questions"])
    new_mocks_list = sorted([x for x in new_mocks_map.values() if x["addedMocks"] > 0 or x["addedQs"] > 0], key=lambda x: -x["addedQs"])
    updated_topics_list = sorted(updated_topics_map.values(), key=lambda x: -x["addedQs"])
    total_new_qids = sum(len(v) for v in new_qids.values())

    if not dirty_files and not new_exams_list and not new_mocks_list and not updated_topics_list:
        print("Catalog checked (no new relevant questions). Snapshot updated.", flush=True)
        return 0

    meta_block = build_catalog_meta(repo_dir, ex_main_map, ex_lazy_map, ch_banks_map, extra_ex_map, live_snap)
    prev_upd = {}
    if os.path.exists(upd_path):
        with open(upd_path, "r", encoding="utf-8") as f:
            prev_upd = json.load(f)
    new_ver = int(prev_upd.get("version") or 1) + 1

    parts_txt = []
    if boot_new_subjs:
        parts_txt.append(f"Added {' + '.join(boot_new_subjs)} (RRB + SSC)")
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
            f"Added lazy PYQ bundles for {', '.join(boot_new_subjs)} across Chapter-wise, Exam-wise & All-Boards Merged"
        ] if boot_new_subjs else [],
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
