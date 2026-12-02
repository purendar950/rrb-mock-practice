#!/usr/bin/env python3
"""Incremental upstream sync & delta-merge for MockMatrixHub -> GitHub Pages.

1. Fetches only PUBLIC catalog JSONs (~18 small GETs, no auth) and compares them
   against `catalog-snapshot.json`.
2. Exits immediately in ~3s with zero Auth API calls when nothing changed.
3. When new exams, unlocked coming-soon exams, new mocks, or extra chapter Qs
   appear, logs in via MMH_EMAIL / MMH_PASSWORD, fetches ONLY the new/changed IDs,
   merges them directly into the affected `data-*.js` bundles, refreshes
   `*-summary.json` + `catalog-snapshot.json`, and bumps `updates.json`.
"""
import argparse
import concurrent.futures
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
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
    collect_ssc_chapter_parts,
    collect_ssc_exam_mocks,
)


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
    _norm_subject as norm_ssc_subj,
    _norm_subtopic as norm_ssc_subtopic,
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


def now_ist_iso() -> str:
    return datetime.now(IST).replace(microsecond=0).isoformat()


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
        for subj in ("GK", "Science"):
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

    parts_list = collect_ssc_chapter_parts(("General Awareness", "Computer"))
    meta_by_quiz = {}
    parts_by_quiz = defaultdict(list)
    for p in parts_list:
        qid = p["quiz_id"]
        parts_by_quiz[qid].append(p)
        if qid not in meta_by_quiz:
            meta_by_quiz[qid] = {
                "source": p["source"],
                "exam_folder": p.get("exam_folder", ""),
                "subject": norm_ssc_subj(p["subject"]),
                "year": str(p["year"]),
                "group": p["group"],
                "subtopic": norm_ssc_subtopic(p["subtopic"]),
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


def fetch_public_snapshot():
    rrb_exams, rrb_mocks = _rrb_exam_mocks_and_catalog()
    rrb_ch_meta, rrb_ch_parts = _rrb_chapter_catalog()
    ssc_exams, ssc_mocks, ssc_ch_meta, ssc_ch_parts = _ssc_catalog()
    snapshot = {
        "generated_at": now_ist_iso(),
        "rrb": {
            "exams": rrb_exams,
            "mocks": {
                k: {
                    "eid": v["exam_id"],
                    "title": v["mock_title"],
                    "qs": v.get("qs"),
                    "release_date": v.get("release_date", ""),
                    "tier": v.get("tier", ""),
                    "year": v.get("year", ""),
                }
                for k, v in rrb_mocks.items()
            },
            "chapters": {
                k: {
                    "subject": v["subject"],
                    "year": v["year"],
                    "group": v["group"],
                    "subtopic": v["subtopic"],
                    "totalQs": v["totalQs"],
                    "parts": v["parts"],
                }
                for k, v in rrb_ch_meta.items()
            },
        },
        "ssc": {
            "exams": ssc_exams,
            "mocks": {
                k: {
                    "eid": v["exam_id"],
                    "title": v["mock_title"],
                    "qs": v.get("qs"),
                    "release_date": v.get("release_date", ""),
                    "tier": v.get("tier", ""),
                    "year": v.get("year", ""),
                }
                for k, v in ssc_mocks.items()
            },
            "chapters": {
                k: {
                    "subject": v["subject"],
                    "year": v["year"],
                    "group": v["group"],
                    "subtopic": v["subtopic"],
                    "totalQs": v["totalQs"],
                    "parts": v["parts"],
                }
                for k, v in ssc_ch_meta.items()
            },
        },
    }
    raw_catalog = {
        "rrb": {"exams": rrb_exams, "mocks": rrb_mocks, "ch_parts": rrb_ch_parts, "ch_meta": rrb_ch_meta},
        "ssc": {"exams": ssc_exams, "mocks": ssc_mocks, "ch_parts": ssc_ch_parts, "ch_meta": ssc_ch_meta},
    }
    return snapshot, raw_catalog


def _title_from_slug(eid: str, catalog_title: str | None = None) -> str:
    if catalog_title:
        return catalog_title.title().replace("Rrb ", "RRB ").replace("Ssc ", "SSC ").replace("Ntpc", "NTPC").replace("Ug", "UG").replace("Je", "JE").replace("Alp", "ALP").replace("Cgl", "CGL").replace("Chsl", "CHSL").replace("Mts", "MTS").replace("Cpo", "CPO").replace("Gd", "GD").replace("Rpf", "RPF").replace("Si", "SI")
    return eid.replace("-", " ").title()


def build_catalog_meta(repo_dir: str, rrb_ex, rrb_gk, rrb_sci, ssc_ex, ssc_gk, ssc_comp, live_snap=None) -> dict:
    # Summarize RRB exams
    rrb_counts = defaultdict(lambda: {"mocks": 0, "GK": 0, "Science": 0})
    for m in rrb_ex:
        eid = m["eid"]
        rrb_counts[eid]["mocks"] += 1
        for q in m.get("qs", []):
            sb = q.get("sb", "GK")
            rrb_counts[eid][sb if sb in ("GK", "Science") else "GK"] += 1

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
        if cnt["mocks"] == 0 and eid == "rrb-section-controller":
            rrb_exams_meta.append({
                "eid": eid, "name": name, "sub": "8 mocks · Math, Reasoning & English only",
                "icon": RRB_DEFAULT_ICONS.get(eid, "🚦"), "badge": "0 GK/Sci", "locked": True,
                "mockCount": 0, "qCount": 0,
            })
        elif cnt["mocks"] > 0:
            if cnt["GK"] and cnt["Science"]:
                sub = f"Dedicated GK ({cnt['GK']:,}) + Science ({cnt['Science']:,}) sections"
            else:
                sub = f"GK / GA section intact ({tot_q:,} Qs)"
            rrb_exams_meta.append({
                "eid": eid, "name": name, "sub": sub,
                "icon": RRB_DEFAULT_ICONS.get(eid, "🚆"), "badge": f"{cnt['mocks']} mocks",
                "locked": False, "mockCount": cnt["mocks"], "qCount": tot_q,
            })

    ssc_counts = defaultdict(lambda: {"mocks": 0, "GK": 0, "Computer": 0})
    for m in ssc_ex:
        eid = m["eid"]
        ssc_counts[eid]["mocks"] += 1
        for q in m.get("qs", []):
            sb = q.get("sb", "GK")
            ssc_counts[eid][sb if sb in ("GK", "Computer") else "GK"] += 1
    ssc_order = ["cgl", "gd", "selection-post", "chsl", "mts", "steno", "cpo"]
    for eid in sorted(ssc_counts.keys()):
        if eid not in ssc_order:
            ssc_order.append(eid)
    ssc_live_ex = (live_snap or {}).get("ssc", {}).get("exams", {})

    ssc_exams_meta = []
    for eid in ssc_order:
        cnt = ssc_counts[eid]
        if cnt["mocks"] == 0:
            continue
        tot_q = cnt["GK"] + cnt["Computer"]
        meta = SSC_EXAM_META.get(eid) or {}
        name = meta.get("name") or _title_from_slug(eid, (ssc_live_ex.get(eid) or {}).get("title"))
        if cnt["GK"] and cnt["Computer"]:
            sub = f"GK ({cnt['GK']:,}) + Computer ({cnt['Computer']:,}) sections"
        else:
            sub = f"GK / GA section ({tot_q:,} Qs)"
        ssc_exams_meta.append({
            "eid": eid, "name": name, "sub": sub,
            "icon": SSC_DEFAULT_ICONS.get(eid, "🏛️"), "badge": f"{cnt['mocks']} mocks",
            "locked": False, "mockCount": cnt["mocks"], "qCount": tot_q,
        })

    rrb_ch_years = sorted({str(q["y"]) for b in (rrb_gk, rrb_sci) for q in b.get("quizzes", []) if q.get("y")}, reverse=True)
    ssc_ch_years = sorted({str(q["y"]) for b in (ssc_gk, ssc_comp) for q in b.get("quizzes", []) if q.get("y")}, reverse=True)

    rrb_ex_q = sum(len(m.get("qs", [])) for m in rrb_ex)
    rrb_gk_u = len(rrb_gk.get("qbank", {}))
    rrb_sci_u = len(rrb_sci.get("qbank", {}))
    ssc_ex_q = sum(len(m.get("qs", [])) for m in ssc_ex)
    ssc_gk_u = len(ssc_gk.get("qbank", {}))
    ssc_comp_u = len(ssc_comp.get("qbank", {}))

    return {
        "totals": {
            "rrbExamMocks": len(rrb_ex),
            "rrbExamQs": rrb_ex_q,
            "rrbChGK": rrb_gk_u,
            "rrbChSci": rrb_sci_u,
            "rrbChTotal": rrb_gk_u + rrb_sci_u,
            "sscExamMocks": len(ssc_ex),
            "sscExamQs": ssc_ex_q,
            "sscChGK": ssc_gk_u,
            "sscChComp": ssc_comp_u,
            "sscChTotal": ssc_gk_u + ssc_comp_u,
        },
        "catalogMeta": {
            "rrb": {"exams": rrb_exams_meta, "chYears": rrb_ch_years or ["2025", "2024"]},
            "ssc": {"exams": ssc_exams_meta, "chYears": ssc_ch_years or ["2026", "2025"]},
        },
    }


def diff_catalog(old_snap: dict, new_snap: dict, force: bool = False):
    deltas = {"rrb": {"mocks": [], "chapters": {}}, "ssc": {"mocks": [], "chapters": {}}}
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
                    # If totalQs grew inside the quiz, re-fetch all parts so newly appended Qs aren't missed
                    deltas[board]["chapters"][qid] = list(nq.get("parts", []))
                elif extra_parts:
                    deltas[board]["chapters"][qid] = extra_parts
    return deltas


def _parse_exam_mock_to_viewer(board: str, meta: dict, d: dict, live_exams: dict) -> dict | None:
    eid = meta["exam_id"]
    secs = d.get("sections", {})
    qdict = d.get("questions", {})
    mock_qs = []
    seen = set()
    for sname, sbody in secs.items():
        qlist = sbody.get("questions", sbody) if isinstance(sbody, dict) else sbody
        for item in qlist:
            qid = item[1] if isinstance(item, list) else item
            if qid in seen:
                continue
            qobj = qdict.get(qid)
            if not qobj:
                continue
            tp = (qobj.get("topic") or "").strip()
            if board == "rrb":
                subj = classify_rrb_exam_q(eid, sname, tp)
                # Unknown newly-launched RRB exam fallback (e.g. RPF SI / Station Master):
                if not subj and eid not in RRB_EXAM_META:
                    sec_u = sname.strip().upper()
                    if sec_u in ("GK", "GENERAL AWARENESS", "GA", "GS", "GENERAL STUDIES"):
                        subj = "GK"
                    elif sec_u in ("SCIENCE", "GENERAL SCIENCE"):
                        subj = "Science"
                    elif sec_u in ("GENERAL", "TEST", "FULL LENGTH TESTS", "ALL"):
                        pref = tp.split(":", 1)[0].strip() if ":" in tp else ""
                        if pref:
                            subj = "Science" if pref in ("Physics", "Chemistry", "Biology", "Environment") else "GK"
                fallback_tp = "General Awareness: RRB GK" if subj == "GK" else "General Science: RRB Science"
                ex_name = (RRB_EXAM_META.get(eid) or {}).get("name") or _title_from_slug(eid, (live_exams.get(eid) or {}).get("title"))
            else:
                subj = classify_ssc_exam_q(eid, sname, tp)
                if not subj and eid not in SSC_EXAM_META:
                    sec_u = sname.strip().upper()
                    if sec_u in ("GK", "GENERAL AWARENESS", "GA", "GS"):
                        subj = "GK"
                    elif sec_u in ("COMPUTER", "COMPUTER KNOWLEDGE", "COMPUTER AWARENESS"):
                        subj = "Computer"
                fallback_tp = "Computer: Computer Knowledge" if subj == "Computer" else "General Awareness: SSC GK"
                ex_name = (SSC_EXAM_META.get(eid) or {}).get("name") or _title_from_slug(eid, (live_exams.get(eid) or {}).get("title"))
            if not subj:
                continue
            seen.add(qid)
            rec = extract_question_record(qobj)
            row = {
                "subject": subj,
                "topic": tp or fallback_tp,
                "section": sname,
                "qid": qid,
                **rec,
            }
            mock_qs.append(row_to_viewer_q(row))
    if not mock_qs:
        return None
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
    subj = "Computer" if (board == "ssc" and norm_ssc_subj(meta0["subject"]) == "Computer") else (
        "Science" if (board == "rrb" and meta0["subject"] == "Science") else "GK"
    )
    qid = meta0["quiz_id"]
    if board == "ssc":
        sub = norm_ssc_subtopic(meta0["subtopic"])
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
                    "q": rec["q"],
                    "qh": rec["q_hi"],
                    "o": rec["o"],
                    "oh": rec["o_hi"],
                    "a": rec["answer_index"],
                    "s": rec["s"],
                    "sh": rec["s_hi"],
                    "tp": tp,
                    "sb": subj,
                }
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
        "sb": subj,
        "y": str(meta0["year"]),
        "c": meta0["group"],
        "st": sub,
        "am": 1 if is_mixed else 0,
        "id": qid,
        "t": meta0["title"],
        "ty": meta0.get("type", "free"),
        "parts": parts_viewer,
    }
    if board == "ssc":
        qz_item["src"] = meta0.get("source", "ssc-sub")
        if meta0.get("exam_folder"):
            qz_item["ef"] = meta0["exam_folder"]
    return qz_item, qbank_entries


def run_sync(repo_dir: str, email: str, password: str, seed_snapshot: bool = False, force: bool = False) -> int:
    snap_path = os.path.join(repo_dir, "catalog-snapshot.json")
    upd_path = os.path.join(repo_dir, "updates.json")

    print("Checking MockMatrixHub public catalogs...", flush=True)
    live_snap, raw_cat = fetch_public_snapshot()

    rrb_ex_path = os.path.join(repo_dir, "data-examwise.js")
    rrb_gk_path = os.path.join(repo_dir, "data-chapter-gk.js")
    rrb_sci_path = os.path.join(repo_dir, "data-chapter-sci.js")
    ssc_ex_path = os.path.join(repo_dir, "data-ssc-examwise.js")
    ssc_gk_path = os.path.join(repo_dir, "data-ssc-chapter-gk.js")
    ssc_comp_path = os.path.join(repo_dir, "data-ssc-chapter-comp.js")

    rrb_ex = read_js_bundle(rrb_ex_path, [])
    rrb_gk = read_js_bundle(rrb_gk_path, {"quizzes": [], "qbank": {}})
    rrb_sci = read_js_bundle(rrb_sci_path, {"quizzes": [], "qbank": {}})
    ssc_ex = read_js_bundle(ssc_ex_path, [])
    ssc_gk = read_js_bundle(ssc_gk_path, {"quizzes": [], "qbank": {}})
    ssc_comp = read_js_bundle(ssc_comp_path, {"quizzes": [], "qbank": {}})

    if seed_snapshot or not os.path.exists(snap_path):
        meta_block = build_catalog_meta(repo_dir, rrb_ex, rrb_gk, rrb_sci, ssc_ex, ssc_gk, ssc_comp, live_snap)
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
            "title": "Auto-Sync & Smart Result Analysis Active",
            "counts": {"newExams": 0, "newMocks": 0, "newQuestions": 0, "updatedTopics": 0},
            "newExams": [],
            "newMocks": [],
            "updatedTopics": [],
            "appChanges": [
                "24/7 Cloud Auto-Sync enabled (checks MockMatrixHub every 12 hours for new exams, shifts & PYQs)",
                "New SVG Donut Result & Analysis dashboard with Attempt History, Potential Score & Topic/Question drawers",
                "Railway + SSC Dual-Engine Unified Mode (14 active exams · 147 merged shared topics)",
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
        print(f"Seeded catalog-snapshot.json & updates.json (v{ver}).", flush=True)
        return 0

    with open(snap_path, "r", encoding="utf-8") as f:
        old_snap = json.load(f)

    deltas = diff_catalog(old_snap, live_snap, force=force)
    n_mock_deltas = sum(len(deltas[b]["mocks"]) for b in ("rrb", "ssc"))
    n_ch_deltas = sum(len(deltas[b]["chapters"]) for b in ("rrb", "ssc"))
    if n_mock_deltas == 0 and n_ch_deltas == 0:
        print("Public catalog unchanged (0 deltas). Nothing to sync.", flush=True)
        return 0

    print(f"Catalog delta detected: {n_mock_deltas} mocks, {n_ch_deltas} chapter quizzes.", flush=True)
    if not email or not password:
        print("ERROR: Changes detected on mockmatrixhub.in, but MMH_EMAIL / MMH_PASSWORD are missing!", file=sys.stderr)
        return 2

    tm = TokenManager(email, password)
    tm.login()
    print("Authenticated OK with MockMatrixHub.", flush=True)

    # Snapshot pre-merge state for exact changelog diffing
    before_eids = {
        "rrb": {m["eid"] for m in rrb_ex if m.get("qs")},
        "ssc": {m["eid"] for m in ssc_ex if m.get("qs")},
    }
    before_qids = {
        "rrb": {q["qid"] for m in rrb_ex for q in m.get("qs", []) if q.get("qid")} | set(rrb_gk.get("qbank", {}).keys()) | set(rrb_sci.get("qbank", {}).keys()),
        "ssc": {q["qid"] for m in ssc_ex for q in m.get("qs", []) if q.get("qid")} | set(ssc_gk.get("qbank", {}).keys()) | set(ssc_comp.get("qbank", {}).keys()),
    }
    new_qids = {"rrb": set(), "ssc": set()}
    new_exams_map = {}
    new_mocks_map = {}
    updated_topics_map = {}
    updated_exam_ids = {"rrb": set(), "ssc": set()}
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

        fetched_mocks = {"rrb": {}, "ssc": {}}
        fetched_ch = {"rrb": defaultdict(dict), "ssc": defaultdict(dict)}
        fetch_errs = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(fetch_job, *j) for j in jobs]
            for fut in concurrent.futures.as_completed(futs):
                kind, board, iid, part, data, err = fut.result()
                if err or not data:
                    fetch_errs += 1
                    print(f"  WARN fetch failed ({board} {kind} {iid} {part or ''}): {err}", flush=True)
                    continue
                if kind == "mock":
                    fetched_mocks[board][iid] = data
                else:
                    fetched_ch[board][iid][part] = data

        # Merge Exam-wise Mocks
        for board, ex_list, ex_file, ex_global in (
            ("rrb", rrb_ex, "data-examwise.js", "MMH_EXAMWISE"),
            ("ssc", ssc_ex, "data-ssc-examwise.js", "MMH_SSC_EXAMWISE"),
        ):
            if not fetched_mocks[board]:
                continue
            by_z = {m["z"]: i for i, m in enumerate(ex_list)}
            changed_this_file = False
            for mid, raw_d in fetched_mocks[board].items():
                meta = raw_cat[board]["mocks"][mid]
                parsed = _parse_exam_mock_to_viewer(board, meta, raw_d, raw_cat[board]["exams"])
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
                    rec["addedMocks"] += 1 if old_qs_cnt == 0 else 0
                    rec["addedQs"] += added_in_mock
                if old_qs_cnt == 0 or added_in_mock > 0:
                    updated_exam_ids[board].add(eid)

            if changed_this_file:
                ex_list.sort(key=lambda m: (m.get("eid", ""), m.get("tr", ""), -_year_num(m.get("y", "")), m.get("z", "")))
                dirty_files[ex_file] = (ex_global, ex_list)

        # Merge Chapter-wise Quizzes
        ch_banks = {
            ("rrb", "GK"): ("data-chapter-gk.js", "MMH_CHAPTER_GK", rrb_gk),
            ("rrb", "Science"): ("data-chapter-sci.js", "MMH_CHAPTER_SCI", rrb_sci),
            ("ssc", "GK"): ("data-ssc-chapter-gk.js", "MMH_SSC_CHAPTER_GK", ssc_gk),
            ("ssc", "Computer"): ("data-ssc-chapter-comp.js", "MMH_SSC_CHAPTER_COMP", ssc_comp),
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

    # Always persist updated catalog-snapshot so zero-GK mocks aren't re-fetched next run
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(live_snap, f, ensure_ascii=False, indent=2)

    # Write modified JS bundles
    bundle_paths = {
        "data-examwise.js": rrb_ex_path,
        "data-chapter-gk.js": rrb_gk_path,
        "data-chapter-sci.js": rrb_sci_path,
        "data-ssc-examwise.js": ssc_ex_path,
        "data-ssc-chapter-gk.js": ssc_gk_path,
        "data-ssc-chapter-comp.js": ssc_comp_path,
    }
    for fname, (gname, obj) in dirty_files.items():
        print(f"Updating {fname}...", flush=True)
        write_js_bundle(bundle_paths[fname], gname, obj)

    new_exams_list = sorted(new_exams_map.values(), key=lambda x: -x["questions"])
    new_mocks_list = sorted([x for x in new_mocks_map.values() if x["addedMocks"] > 0 or x["addedQs"] > 0], key=lambda x: -x["addedQs"])
    updated_topics_list = sorted(updated_topics_map.values(), key=lambda x: -x["addedQs"])
    total_new_qids = len(new_qids["rrb"]) + len(new_qids["ssc"])

    if not dirty_files and not new_exams_list and not new_mocks_list and not updated_topics_list:
        print("Catalog checked (no new GK/Science/Computer questions). Snapshot updated.", flush=True)
        return 0

    meta_block = build_catalog_meta(repo_dir, rrb_ex, rrb_gk, rrb_sci, ssc_ex, ssc_gk, ssc_comp, live_snap)
    prev_upd = {}
    if os.path.exists(upd_path):
        with open(upd_path, "r", encoding="utf-8") as f:
            prev_upd = json.load(f)
    new_ver = int(prev_upd.get("version") or 1) + 1

    # Headline summary
    parts_txt = []
    if new_exams_list:
        parts_txt.append(f"+{len(new_exams_list)} Exam{'s' if len(new_exams_list)!=1 else ''}")
    tot_new_mocks = sum(x["addedMocks"] for x in new_mocks_list) + sum(x["mocks"] for x in new_exams_list)
    if tot_new_mocks:
        parts_txt.append(f"+{tot_new_mocks} Mock{'s' if tot_new_mocks!=1 else ''}")
    if total_new_qids:
        parts_txt.append(f"+{total_new_qids} New PYQs")
    headline = " · ".join(parts_txt) if parts_txt else "Question Bank Updated"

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
        "appChanges": [],
        "newQids": {
            "rrb": sorted(new_qids["rrb"])[:600],
            "ssc": sorted(new_qids["ssc"])[:600],
        },
        "updatedExamIds": {
            "rrb": sorted(updated_exam_ids["rrb"]),
            "ssc": sorted(updated_exam_ids["ssc"]),
        },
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
