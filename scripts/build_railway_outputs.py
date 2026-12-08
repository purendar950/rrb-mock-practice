#!/usr/bin/env python3
"""Build Railway GK + Science JSON, CSV, summary, and interactive quiz JS bundles
from cached API responses and existing workspace data.

Exam-wise rules:
- Dedicated `GK` and `SCIENCE` sections stay intact (no topic-splitting out of them).
  * Group D, RRB JE, RRB Technician Grade III -> dedicated `GK` + dedicated `SCIENCE`.
  * NTPC UG, RRB Technician Grade I -> dedicated `GK` section intact (incl. Computer in NTPC UG).
- Unified `General` / `Test` / `Full Length Tests` exams (`ntpcg`, `alp`) -> keep their
  General Awareness block (including Science & Computer in NTPCG, and GA+Science in ALP)
  intact as `GK` without splitting Science out by topic.
- `rrb-section-controller` has only Math, Reasoning, and English (`0` GK/Science).
"""
import argparse
import csv
import json
import os
import re
from collections import defaultdict

GA_GENERAL_PREFIXES = {
    "Ancient History",
    "Medieval History",
    "Modern History",
    "Art and Culture",
    "Polity",
    "Geography",
    "Economics",
    "Static GK",
    "Current Affairs",
    "Science and Technology",
    "Physics",
    "Chemistry",
    "Biology",
    "Environment",
    "Computer",
}

EXAM_META = {
    "ntpcg": {"name": "RRB NTPC Graduate Level", "sub": "Non-Technical Popular Categories"},
    "ntpc-ug": {"name": "RRB NTPC UG", "sub": "Non-Technical Popular Categories"},
    "group-d": {"name": "RRB Group D", "sub": "Level 1 Post"},
    "alp": {"name": "RRB ALP", "sub": "Assistant Loco Pilot"},
    "rrb-je": {"name": "RRB JE", "sub": "Junior Engineer"},
    "rrb-technician-gr1": {"name": "RRB Technician Grade I", "sub": "Technician Grade I Signal"},
    "rrb-technician-gr3": {"name": "RRB Technician Grade III", "sub": "Technician Grade III"},
    "rrb-section-controller": {"name": "RRB Section Controller", "sub": "Section Controller"},
}


def loc(val, lang="en") -> str:
    if isinstance(val, dict):
        return str(val.get(lang) or "")
    if lang == "en" and val is not None:
        return str(val)
    return ""


def classify_exam_question(exam_id: str, section: str, topic: str) -> str | None:
    if section == "GK":
        return "GK"
    if section == "SCIENCE":
        return "Science"
    if exam_id in ("ntpcg", "alp") and section in ("General", "Test", "Full Length Tests"):
        tp = (topic or "").strip()
        pref = tp.split(":", 1)[0].strip() if ":" in tp else ""
        if pref in GA_GENERAL_PREFIXES:
            return "GK"
    return None


def extract_question_record(qobj: dict) -> dict:
    ans_1 = int(str(qobj.get("answer", "0")).strip() or 0)
    opts_en = [loc(qobj.get(f"option_{i}"), "en") for i in range(1, 5)]
    opts_hi = [loc(qobj.get(f"option_{i}"), "hi") for i in range(1, 5)]
    opts_img = [str(qobj.get(f"option_image_{i}") or qobj.get(f"option_{i}_image") or "").strip() for i in range(1, 5)]
    rec = {
        "q": loc(qobj.get("question"), "en"),
        "q_hi": loc(qobj.get("question"), "hi"),
        "o": opts_en,
        "o_hi": opts_hi,
        "a": ans_1,
        "answer_index": ans_1 - 1 if 1 <= ans_1 <= 4 else -1,
        "s": loc(qobj.get("solution_text"), "en"),
        "s_hi": loc(qobj.get("solution_text"), "hi"),
    }
    if any(opts_img):
        rec["option_images"] = opts_img
    if qobj.get("question_image"):
        rec["question_image"] = qobj["question_image"]
    if qobj.get("solution_image"):
        rec["solution_image"] = str(qobj["solution_image"]).strip()
    if qobj.get("question_table"):
        rec["question_table"] = qobj["question_table"]
    return rec


def row_to_viewer_q(row: dict) -> dict:
    out = {
        "qid": row["qid"],
        "q": row["q"],
        "qh": row["q_hi"],
        "o": row["o"],
        "oh": row["o_hi"],
        "a": row["answer_index"],
        "s": row["s"],
        "sh": row["s_hi"],
        "tp": row["topic"],
        "sb": row["subject"],
        "sc": row["section"],
    }
    if row.get("option_images"):
        out["oi"] = row["option_images"]
    if row.get("question_image"):
        out["qi"] = row["question_image"]
    if row.get("solution_image"):
        out["si"] = row["solution_image"]
    if row.get("question_table"):
        out["qt"] = row["question_table"]
    return out


def natural_part_key(part_name: str) -> tuple:
    m = re.search(r"(\d+)$", part_name or "")
    return (0, int(m.group(1))) if m else (1, part_name or "")


def build_examwise(cache_dir: str, out_dir: str, manifest: dict) -> dict:
    questions = []
    mocks_by_id = {}
    counts_by_exam = defaultdict(lambda: {"mocks_total": 0, "mocks_with_data": 0, "GK": 0, "Science": 0})
    unique_qids = set()

    cached_eids = {m["exam_id"] for m in manifest.get("exam_mocks", [])}

    # 1) Load cached raw mocks from manifest
    for m in manifest.get("exam_mocks", []):
        eid = m["exam_id"]
        counts_by_exam[eid]["mocks_total"] += 1
        cpath = os.path.join(cache_dir, "mocks", f"{m['mock_id']}.json")
        with open(cpath, "r", encoding="utf-8") as f:
            d = json.load(f)

        secs = d.get("sections", {})
        qdict = d.get("questions", {})
        mock_qs_viewer = []
        seen_in_mock = set()

        for sname, sbody in secs.items():
            qlist = sbody.get("questions", sbody) if isinstance(sbody, dict) else sbody
            for item in qlist:
                qid = item[1] if isinstance(item, list) else item
                if qid in seen_in_mock:
                    continue
                qobj = qdict.get(qid)
                if not qobj:
                    continue
                tp = (qobj.get("topic") or "").strip()
                subj = classify_exam_question(eid, sname, tp)
                if not subj:
                    continue
                seen_in_mock.add(qid)
                unique_qids.add(qid)
                if not tp:
                    tp = (
                        "General Awareness: Group D GK"
                        if subj == "GK"
                        else "General Science: Group D Science"
                    )
                rec = extract_question_record(qobj)
                exam_name = EXAM_META.get(eid, {}).get("name", m.get("exam_title", eid))
                row = {
                    "exam_id": eid,
                    "exam": exam_name,
                    "tier": m["tier"],
                    "year": m["year"],
                    "mock_id": m["mock_id"],
                    "mock_title": m["mock_title"],
                    "mock_type": m["mock_type"],
                    "section": sname,
                    "subject": subj,
                    "topic": tp,
                    "qid": qid,
                    **rec,
                }
                questions.append(row)
                counts_by_exam[eid][subj] += 1
                mock_qs_viewer.append(row_to_viewer_q(row))

        if mock_qs_viewer:
            counts_by_exam[eid]["mocks_with_data"] += 1
            mocks_by_id[m["mock_id"]] = {
                "eid": eid,
                "e": EXAM_META.get(eid, {}).get("name", eid),
                "tr": m["tier"],
                "y": m["year"],
                "z": m["mock_id"],
                "t": m["mock_title"],
                "ty": m["mock_type"],
                "qs": mock_qs_viewer,
            }

    # 2) For any active exam not re-fetched in this run, load from existing examwise JSON
    existing_path = os.path.join(out_dir, "railway-examwise-gk-science.json")
    if os.path.exists(existing_path) and len(cached_eids) < 7:
        with open(existing_path, "r", encoding="utf-8") as f:
            prev = json.load(f)
        seen_mocks_prev = defaultdict(set)
        for q in prev.get("questions", []):
            eid = q["exam_id"]
            if eid in cached_eids:
                continue
            subj = classify_exam_question(eid, q["section"], q["topic"])
            if not subj:
                continue
            row = dict(q)
            row["subject"] = subj
            questions.append(row)
            unique_qids.add(row["qid"])
            counts_by_exam[eid][subj] += 1
            seen_mocks_prev[eid].add(row["mock_id"])
            if row["mock_id"] not in mocks_by_id:
                mocks_by_id[row["mock_id"]] = {
                    "eid": eid,
                    "e": row["exam"],
                    "tr": row["tier"],
                    "y": row["year"],
                    "z": row["mock_id"],
                    "t": row["mock_title"],
                    "ty": row["mock_type"],
                    "qs": [],
                }
            mocks_by_id[row["mock_id"]]["qs"].append(row_to_viewer_q(row))
        for eid, mids in seen_mocks_prev.items():
            counts_by_exam[eid]["mocks_with_data"] = len(mids)
            counts_by_exam[eid]["mocks_total"] = prev.get("by_exam", {}).get(eid, {}).get("mocks_total", len(mids))
        if "rrb-section-controller" not in counts_by_exam:
            counts_by_exam["rrb-section-controller"] = prev.get("by_exam", {}).get(
                "rrb-section-controller", {"mocks_total": 8, "mocks_with_data": 0, "GK": 0, "Science": 0}
            )

    order_idx = {k: i for i, k in enumerate(EXAM_META.keys())}
    questions.sort(key=lambda q: (order_idx.get(q["exam_id"], 99), q["tier"], -int(q["year"]), q["mock_id"]))
    mocks_viewer = sorted(
        mocks_by_id.values(),
        key=lambda m: (order_idx.get(m["eid"], 99), m["tr"], -int(m["y"]), m["z"]),
    )

    exam_json_path = os.path.join(out_dir, "railway-examwise-gk-science.json")
    payload = {
        "source": "https://mockmatrixhub.in/",
        "scope": "Railway exam-wise GK & dedicated Science sections across active Railway exams",
        "subjects": ["GK", "Science"],
        "exam_count": sum(1 for v in counts_by_exam.values() if v["mocks_with_data"] > 0),
        "mock_count": sum(v["mocks_with_data"] for v in counts_by_exam.values()),
        "question_count": len(questions),
        "unique_question_count": len(unique_qids),
        "exams_notes": {
            "ntpcg_and_ntpc_ug": (
                "Full GK/General Awareness section kept intact (including Science & Computer questions inside GK)."
            ),
            "alp": "All GA + Science questions in CBT-1 General paper kept together as GK.",
            "group_d_je_tech_gr3": "Dedicated GK and SCIENCE sections preserved separately as on the website.",
            "rrb-technician-gr1": "Dedicated GK section included (10 Qs/mock); COMPUTER and ENGG sections excluded.",
            "rrb-section-controller": (
                "8 mocks fetched; contains Mathematics, Reasoning, and English only (0 GK/Science questions)."
            ),
        },
        "by_exam": {k: dict(counts_by_exam[k]) for k in EXAM_META if k in counts_by_exam},
        "questions": questions,
    }
    with open(exam_json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    exam_csv_path = os.path.join(out_dir, "railway-examwise-gk-science.csv")
    csv_cols = [
        "exam_id", "exam", "tier", "year", "mock_id", "mock_title", "mock_type",
        "section", "subject", "topic", "qid",
        "question_en", "question_hi",
        "option1_en", "option2_en", "option3_en", "option4_en",
        "option1_hi", "option2_hi", "option3_hi", "option4_hi",
        "answer", "solution_en", "solution_hi", "question_image", "question_table_json",
    ]
    with open(exam_csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(csv_cols)
        for q in questions:
            w.writerow([
                q["exam_id"], q["exam"], q["tier"], q["year"],
                q["mock_id"], q["mock_title"], q["mock_type"],
                q["section"], q["subject"], q["topic"], q["qid"],
                q["q"], q["q_hi"],
                q["o"][0], q["o"][1], q["o"][2], q["o"][3],
                q["o_hi"][0], q["o_hi"][1], q["o_hi"][2], q["o_hi"][3],
                q["a"], q["s"], q["s_hi"],
                q.get("question_image", ""),
                json.dumps(q["question_table"], ensure_ascii=False) if q.get("question_table") else "",
            ])

    # Keep only a lightweight catalog at startup; full questions are split by mock.
    chunk_root = os.path.join(out_dir, "chunks", "examwise", "rrb")
    os.makedirs(chunk_root, exist_ok=True)
    catalog = []
    for mock in mocks_viewer:
        eid = re.sub(r"[^A-Za-z0-9_]", "_", str(mock.get("eid", "unknown")))
        mid = re.sub(r"[^A-Za-z0-9_]", "_", str(mock.get("z", "mock")))
        target = os.path.join(chunk_root, eid, mid + ".js")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        key = f"MMH_EXAMWISE_{eid}_{mid}"
        with open(target, "w", encoding="utf-8") as f:
            f.write(f"window.{key}=")
            json.dump([mock], f, ensure_ascii=False, separators=(",", ":"))
            f.write(";")
        stub = {k: v for k, v in mock.items() if k != "qs"}
        stub["qs"] = [{k: q.get(k) for k in ("qid", "sb", "sc", "tp") if k in q} for q in mock.get("qs", [])]
        catalog.append(stub)
    with open(os.path.join(chunk_root, "index.js"), "w", encoding="utf-8") as f:
        f.write("window.MMH_EXAMWISE=")
        json.dump(catalog, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")

    return {
        "exam_count": payload["exam_count"],
        "mock_count": payload["mock_count"],
        "question_count": payload["question_count"],
        "unique_question_count": payload["unique_question_count"],
        "by_exam": payload["by_exam"],
    }


def _fetch_rrb_sub_meta(subject: str) -> dict:
    import urllib.request
    mapping = {}
    for yr in ("2025", "2024"):
        url = f"https://data.mockmatrixhub.in/data/rrb-sub-{yr}.json"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode("utf-8"))
        node = d.get(yr, {}).get(subject, {})
        for gname, gval in node.items():
            if isinstance(gval, dict) and "id" in gval:
                mapping[(yr, gval["id"])] = (gname, gname)
            elif isinstance(gval, dict):
                for sname, sval in gval.items():
                    if isinstance(sval, dict) and "id" in sval:
                        mapping[(yr, sval["id"])] = (gname, sname)
    return mapping


def build_chapterwise(cache_dir: str, out_dir: str, manifest: dict, gk_json_path: str) -> dict:
    with open(gk_json_path, "r", encoding="utf-8") as f:
        gk_raw = json.load(f)
    gk_subtopic_map = _fetch_rrb_sub_meta("GK")

    quizzes = []
    for qz in gk_raw["quizzes"]:
        yr = str(qz["year"])
        qid = qz["quiz_id"]
        grp, sub = gk_subtopic_map.get((yr, qid), (qz["group"], qz.get("title", "")))
        quizzes.append({
            "subject": "GK",
            "year": yr,
            "chapter": grp,
            "subtopic": sub,
            "is_all_mixed": "ALL-MIXED" in qid,
            "quiz_id": qid,
            "title": qz["title"],
            "type": qz["type"],
            "catalog_total": qz["catalog_total"],
            "sections": qz["sections"],
            "questions": qz["questions"],
        })

    sci_groups = defaultdict(list)
    for p in manifest["chapter_parts"]:
        if p["subject"] != "Science":
            continue
        sci_groups[(p["year"], p["quiz_id"])].append(p)

    for (yr, qid), plist in sci_groups.items():
        plist.sort(key=lambda x: natural_part_key(x["part"]))
        meta0 = plist[0]
        sections = {}
        questions_map = {}
        for p in plist:
            cpath = os.path.join(cache_dir, "chapters", f"{p['quiz_id']}__{p['part']}.json")
            with open(cpath, "r", encoding="utf-8") as f:
                pd = json.load(f)
            p_sec = pd.get("sections", {}).get(p["part"], {})
            sections[p["part"]] = p_sec
            for qq_id, qobj in pd.get("questions", {}).items():
                qcopy = dict(qobj)
                qcopy["_part"] = p["part"]
                questions_map[qq_id] = qcopy
        quizzes.append({
            "subject": "Science",
            "year": str(yr),
            "chapter": meta0["group"],
            "subtopic": meta0["subtopic"],
            "is_all_mixed": "ALL-MIXED" in qid,
            "quiz_id": qid,
            "title": meta0["title"],
            "type": meta0["type"],
            "catalog_total": meta0["catalog_total"],
            "sections": sections,
            "questions": questions_map,
        })

    quizzes.sort(key=lambda x: (x["subject"], -int(x["year"]), x["chapter"], not x["is_all_mixed"], x["subtopic"]))

    stats = defaultdict(lambda: {"quizzes": 0, "total_rows": 0, "unique_qids": set()})
    viewer_data = {
        "GK": {"quizzes": [], "qbank": {}},
        "Science": {"quizzes": [], "qbank": {}},
    }

    csv_path = os.path.join(out_dir, "railway-chapterwise-gk-science.csv")
    csv_cols = [
        "subject", "year", "chapter", "subtopic", "is_all_mixed",
        "quiz_id", "quiz_title", "quiz_type", "part", "qid", "topic",
        "question_en", "question_hi",
        "option1_en", "option2_en", "option3_en", "option4_en",
        "option1_hi", "option2_hi", "option3_hi", "option4_hi",
        "answer", "solution_en", "solution_hi",
    ]

    total_rows = 0
    all_unique = set()
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(csv_cols)
        for qz in quizzes:
            subj = qz["subject"]
            stats[(subj, qz["year"])]["quizzes"] += 1
            parts_viewer = []
            for part_name in sorted(qz["sections"].keys(), key=natural_part_key):
                sec_obj = qz["sections"][part_name]
                qpairs = sec_obj.get("questions", sec_obj) if isinstance(sec_obj, dict) else sec_obj
                part_qids = []
                for pair in qpairs:
                    qid = pair[1] if isinstance(pair, list) else pair
                    qobj = qz["questions"].get(qid)
                    if not qobj:
                        continue
                    rec = extract_question_record(qobj)
                    tp = (qobj.get("topic") or "").strip()
                    w.writerow([
                        subj, qz["year"], qz["chapter"], qz["subtopic"],
                        "true" if qz["is_all_mixed"] else "false",
                        qz["quiz_id"], qz["title"], qz["type"], part_name, qid, tp,
                        rec["q"], rec["q_hi"],
                        rec["o"][0], rec["o"][1], rec["o"][2], rec["o"][3],
                        rec["o_hi"][0], rec["o_hi"][1], rec["o_hi"][2], rec["o_hi"][3],
                        rec["a"], rec["s"], rec["s_hi"],
                    ])
                    total_rows += 1
                    stats[(subj, qz["year"])]["total_rows"] += 1
                    stats[(subj, qz["year"])]["unique_qids"].add(qid)
                    all_unique.add(qid)
                    part_qids.append(qid)
                    if qid not in viewer_data[subj]["qbank"]:
                        viewer_data[subj]["qbank"][qid] = {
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
                if part_qids:
                    parts_viewer.append({"p": part_name, "qids": part_qids})

            viewer_data[subj]["quizzes"].append({
                "sb": subj,
                "y": qz["year"],
                "c": qz["chapter"],
                "st": qz["subtopic"],
                "am": 1 if qz["is_all_mixed"] else 0,
                "id": qz["quiz_id"],
                "t": qz["title"],
                "ty": qz["type"],
                "parts": parts_viewer,
            })

    ch_json_path = os.path.join(out_dir, "railway-chapterwise-gk-science.json")
    ch_payload = {
        "source": "https://mockmatrixhub.in/",
        "scope": "Railway chapter-wise GK + Science PYQ (rrb-sub, 2025 + 2024)",
        "subjects": ["GK", "Science"],
        "quiz_count": len(quizzes),
        "total_rows": total_rows,
        "unique_question_count": len(all_unique),
        "quizzes": quizzes,
    }
    with open(ch_json_path, "w", encoding="utf-8") as f:
        json.dump(ch_payload, f, ensure_ascii=False)

    with open(os.path.join(out_dir, "data-chapter-gk.js"), "w", encoding="utf-8") as f:
        f.write("window.MMH_CHAPTER_GK=")
        json.dump(viewer_data["GK"], f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")

    with open(os.path.join(out_dir, "data-chapter-sci.js"), "w", encoding="utf-8") as f:
        f.write("window.MMH_CHAPTER_SCI=")
        json.dump(viewer_data["Science"], f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")

    by_subj_yr = {}
    for (subj, yr), st in sorted(stats.items()):
        by_subj_yr[f"{subj}_{yr}"] = {
            "quizzes": st["quizzes"],
            "total_rows": st["total_rows"],
            "unique_questions": len(st["unique_qids"]),
        }

    return {
        "quiz_count": len(quizzes),
        "total_rows": total_rows,
        "unique_question_count": len(all_unique),
        "by_subject_year": by_subj_yr,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", required=True)
    ap.add_argument("--out-dir", default="railway-data")
    ap.add_argument("--gk-json", default="railway-gk-questions.json")
    ap.add_argument("--skip-chapters", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.cache_dir, "manifest.json"), "r", encoding="utf-8") as f:
        manifest = json.load(f)

    ex_summary = build_examwise(args.cache_dir, args.out_dir, manifest)

    sum_path = os.path.join(args.out_dir, "railway-summary.json")
    if args.skip_chapters and os.path.exists(sum_path):
        with open(sum_path, "r", encoding="utf-8") as f:
            prev_sum = json.load(f)
        ch_summary = prev_sum["chapterwise"]
    else:
        ch_summary = build_chapterwise(args.cache_dir, args.out_dir, manifest, args.gk_json)

    summary = {
        "source": "https://mockmatrixhub.in/",
        "scope": "Railway only — Exam-wise (dedicated GK & SCIENCE sections + intact NTPC/ALP GK) & Chapter-wise (GK + Science)",
        "fetch_errors": len(manifest.get("errors", [])),
        "examwise": ex_summary,
        "chapterwise": ch_summary,
    }
    with open(sum_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
