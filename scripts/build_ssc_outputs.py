#!/usr/bin/env python3
"""Build SSC GK + Computer JSON, CSV, summary, and interactive quiz JS bundles
from cached API responses in ssc-cache/.

Exam-wise rules:
- Dedicated `GK` / `GENERAL AWARENESS` sections -> `GK`.
- Dedicated `COMPUTER` section (CGL Tier 2) -> `Computer`.
- `chsl` Tier 2 `SECTION 3` -> `Computer`.
- Combined `mts` (`ENGLISH AND GK`) & `chsl` Tier 2 (`SECTION 2`) -> extract GK questions
  whose topic prefix belongs to GA_GENERAL_PREFIXES (and keep Computer prefixes out).
"""
import argparse
import csv
import json
import os
import re
from collections import defaultdict
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from build_railway_outputs import (  # noqa: E402
    extract_question_record,
    natural_part_key,
    row_to_viewer_q,
)

GA_PREFIXES_LOWER = {
    "ancient history",
    "medieval history",
    "modern history",
    "history",
    "art and culture",
    "polity",
    "geography",
    "economics",
    "economy",
    "static gk",
    "current affairs",
    "science and technology",
    "physics",
    "chemistry",
    "biology",
    "environment",
    "general awareness",
    "gk",
}

SSC_EXAM_META = {
    "cgl": {"name": "SSC CGL", "sub": "Combined Graduate Level · Tier 1 GK + Tier 2 GK & Computer"},
    "chsl": {"name": "SSC CHSL", "sub": "Combined Higher Secondary Level · Tier 1 GA + Tier 2 GA & Computer"},
    "gd": {"name": "SSC GD Constable", "sub": "General Duty Constable · GK"},
    "selection-post": {"name": "SSC Selection Post", "sub": "Phase 13 & 14 (Matric / HSL / Grad) · GK"},
    "mts": {"name": "SSC MTS", "sub": "Multi Tasking Staff · GK extracted cleanly from English+GK"},
    "steno": {"name": "SSC Stenographer", "sub": "Grade C & D · General Awareness (50 Qs/mock)"},
    "cpo": {"name": "SSC CPO", "sub": "Central Police Organization · Tier 1 GA"},
}


def classify_ssc_question(exam_id: str, section: str, topic: str) -> str | None:
    sec_u = (section or "").strip().upper()
    if sec_u in ("GK", "GENERAL AWARENESS"):
        return "GK"
    if sec_u == "COMPUTER":
        return "Computer"
    if exam_id == "chsl" and sec_u == "SECTION 3":
        return "Computer"
    if (exam_id == "mts" and "GK" in sec_u) or (exam_id == "chsl" and sec_u == "SECTION 2"):
        tp = (topic or "").strip()
        pref = (tp.split(":", 1)[0] if ":" in tp else tp).strip().lower()
        if pref in GA_PREFIXES_LOWER:
            return "GK"
        if pref == "computer":
            return "Computer"
    return None


def _year_num(yr: str) -> int:
    m = re.search(r"\d{4}", str(yr or ""))
    return int(m.group(0)) if m else 0


def build_ssc_examwise(cache_dir: str, out_dir: str, manifest: dict) -> dict:
    questions = []
    mocks_by_id = {}
    counts_by_exam = defaultdict(lambda: {"mocks_total": 0, "mocks_with_data": 0, "GK": 0, "Computer": 0})
    unique_qids = set()
    skipped_none_in_combined = []

    for m in manifest.get("exam_mocks", []):
        eid = m["exam_id"]
        counts_by_exam[eid]["mocks_total"] += 1
        cpath = os.path.join(cache_dir, "mocks", f"{m['mock_id']}.json")
        if not os.path.exists(cpath):
            continue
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
                subj = classify_ssc_question(eid, sname, tp)
                if not subj:
                    if eid == "mts" and "GK" in sname.upper() and not tp:
                        skipped_none_in_combined.append((m["mock_id"], qid))
                    continue
                seen_in_mock.add(qid)
                unique_qids.add(qid)
                if not tp:
                    tp = "Computer: Computer Knowledge" if subj == "Computer" else "General Awareness: SSC GK"
                rec = extract_question_record(qobj)
                exam_name = SSC_EXAM_META.get(eid, {}).get("name", m.get("exam_title", eid))
                row = {
                    "exam_id": eid,
                    "exam": exam_name,
                    "group": m.get("group", ""),
                    "tier": m.get("tier", ""),
                    "year": str(m.get("year", "")),
                    "mock_id": m["mock_id"],
                    "mock_title": m["mock_title"],
                    "mock_type": m.get("mock_type", "free"),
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
                "e": SSC_EXAM_META.get(eid, {}).get("name", eid),
                "tr": m.get("tier", ""),
                "y": str(m.get("year", "")),
                "z": m["mock_id"],
                "t": m["mock_title"],
                "ty": m.get("mock_type", "free"),
                "qs": mock_qs_viewer,
            }

    order_idx = {k: i for i, k in enumerate(SSC_EXAM_META.keys())}
    questions.sort(key=lambda q: (order_idx.get(q["exam_id"], 99), q["tier"], -_year_num(q["year"]), q["mock_id"]))
    mocks_viewer = sorted(
        mocks_by_id.values(),
        key=lambda m: (order_idx.get(m["eid"], 99), m["tr"], -_year_num(m["y"]), m["z"]),
    )

    exam_json_path = os.path.join(out_dir, "ssc-examwise-gk-computer.json")
    payload = {
        "source": "https://mockmatrixhub.in/",
        "scope": "SSC exam-wise GK & Computer Knowledge sections across 7 SSC exams",
        "subjects": ["GK", "Computer"],
        "exam_count": sum(1 for v in counts_by_exam.values() if v["mocks_with_data"] > 0),
        "mock_count": sum(v["mocks_with_data"] for v in counts_by_exam.values()),
        "mocks_catalog_total": sum(v["mocks_total"] for v in counts_by_exam.values()),
        "question_count": len(questions),
        "unique_question_count": len(unique_qids),
        "exams_notes": {
            "cgl_and_chsl": "Tier 1 GA/GK intact; Tier 2 includes both GK and dedicated Computer Knowledge sections (CGL COMPUTER / CHSL SECTION 3).",
            "mts": "GK questions cleanly extracted by GA topic prefix from combined ENGLISH AND GK section.",
            "cpo": "Tier 1 GA included (25 Qs/mock); CPO Tier 2 mocks are English Language only (0 GK/Computer).",
            "steno_selection_post_gd": "Dedicated GK/GENERAL AWARENESS section kept intact.",
        },
        "by_exam": {k: dict(counts_by_exam[k]) for k in SSC_EXAM_META if k in counts_by_exam},
        "questions": questions,
    }
    with open(exam_json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    exam_csv_path = os.path.join(out_dir, "ssc-examwise-gk-computer.csv")
    csv_cols = [
        "exam_id", "exam", "group", "tier", "year", "mock_id", "mock_title", "mock_type",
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
                q["exam_id"], q["exam"], q["group"], q["tier"], q["year"],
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
    chunk_root = os.path.join(out_dir, "chunks", "examwise", "ssc")
    os.makedirs(chunk_root, exist_ok=True)
    catalog = []
    for mock in mocks_viewer:
        eid = re.sub(r"[^A-Za-z0-9_]", "_", str(mock.get("eid", "unknown")))
        mid = re.sub(r"[^A-Za-z0-9_]", "_", str(mock.get("z", "mock")))
        target = os.path.join(chunk_root, eid, mid + ".js")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        key = f"MMH_SSC_EXAMWISE_{eid}_{mid}"
        with open(target, "w", encoding="utf-8") as f:
            f.write(f"window.{key}=")
            json.dump([mock], f, ensure_ascii=False, separators=(",", ":"))
            f.write(";")
        stub = {k: v for k, v in mock.items() if k != "qs"}
        stub["qs"] = [{k: q.get(k) for k in ("qid", "sb", "sc", "tp") if k in q} for q in mock.get("qs", [])]
        catalog.append(stub)
    with open(os.path.join(chunk_root, "index.js"), "w", encoding="utf-8") as f:
        f.write("window.MMH_SSC_EXAMWISE=")
        json.dump(catalog, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")

    return {
        "exam_count": payload["exam_count"],
        "mock_count": payload["mock_count"],
        "mocks_catalog_total": payload["mocks_catalog_total"],
        "question_count": payload["question_count"],
        "unique_question_count": payload["unique_question_count"],
        "skipped_none_in_mts": len(skipped_none_in_combined),
        "by_exam": payload["by_exam"],
    }


def _norm_subject(raw_subj: str) -> str:
    return "Computer" if raw_subj.strip().lower() == "computer" else "GK"


def _norm_subtopic(sub: str) -> str:
    s = (sub or "").strip()
    if s.upper() == "ALL MIXED":
        return "All Mixed"
    return s


def build_ssc_chapterwise(cache_dir: str, out_dir: str, manifest: dict) -> dict:
    grouped = defaultdict(list)
    for p in manifest.get("chapter_parts", []):
        grouped[(p["source"], p.get("exam_folder", ""), p["subject"], str(p["year"]), p["quiz_id"])].append(p)

    quizzes = []
    for (source, exam_folder, raw_subj, yr, qid), plist in grouped.items():
        plist.sort(key=lambda x: natural_part_key(x["part"]))
        meta0 = plist[0]
        subj = _norm_subject(raw_subj)
        sections = {}
        questions_map = {}
        for p in plist:
            cpath = os.path.join(cache_dir, "chapters", f"{p['quiz_id']}__{p['part']}.json")
            if not os.path.exists(cpath):
                continue
            with open(cpath, "r", encoding="utf-8") as f:
                pd = json.load(f)
            p_sec = pd.get("sections", {}).get(p["part"], {})
            sections[p["part"]] = p_sec
            for qq_id, qobj in pd.get("questions", {}).items():
                qcopy = dict(qobj)
                qcopy["_part"] = p["part"]
                questions_map[qq_id] = qcopy

        if not questions_map:
            continue
        subtopic_norm = _norm_subtopic(meta0["subtopic"])
        is_mixed = ("-ALL" in qid.upper()) or (subtopic_norm.lower() == "all mixed")
        quizzes.append({
            "source": source,
            "exam_folder": exam_folder,
            "subject": subj,
            "year": str(yr),
            "chapter": meta0["group"],
            "subtopic": subtopic_norm,
            "is_all_mixed": is_mixed,
            "quiz_id": qid,
            "title": meta0["title"],
            "type": meta0.get("type", "free"),
            "catalog_total": meta0.get("catalog_total", 0),
            "sections": sections,
            "questions": questions_map,
        })

    quizzes.sort(key=lambda x: (
        x["subject"],
        -_year_num(x["year"]),
        x["source"],
        x["exam_folder"],
        x["chapter"],
        not x["is_all_mixed"],
        x["subtopic"],
    ))

    stats = defaultdict(lambda: {"quizzes": 0, "total_rows": 0, "unique_qids": set()})
    viewer_data = {
        "GK": {"quizzes": [], "qbank": {}},
        "Computer": {"quizzes": [], "qbank": {}},
    }

    csv_path = os.path.join(out_dir, "ssc-chapterwise-gk-computer.csv")
    csv_cols = [
        "source", "exam_folder", "subject", "year", "chapter", "subtopic", "is_all_mixed",
        "quiz_id", "quiz_title", "quiz_type", "part", "qid", "topic",
        "question_en", "question_hi",
        "option1_en", "option2_en", "option3_en", "option4_en",
        "option1_hi", "option2_hi", "option3_hi", "option4_hi",
        "answer", "solution_en", "solution_hi", "question_image", "question_table_json",
    ]

    total_rows = 0
    all_unique = set()
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(csv_cols)
        for qz in quizzes:
            subj = qz["subject"]
            stat_key = (subj, qz["year"], qz["source"], qz["exam_folder"] or "all")
            stats[stat_key]["quizzes"] += 1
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
                    tp = (qobj.get("topic") or "").strip() or (
                        f"Computer: {qz['chapter']}" if subj == "Computer" else f"{qz['chapter']}: {qz['subtopic']}"
                    )
                    w.writerow([
                        qz["source"], qz["exam_folder"], subj, qz["year"], qz["chapter"], qz["subtopic"],
                        "true" if qz["is_all_mixed"] else "false",
                        qz["quiz_id"], qz["title"], qz["type"], part_name, qid, tp,
                        rec["q"], rec["q_hi"],
                        rec["o"][0], rec["o"][1], rec["o"][2], rec["o"][3],
                        rec["o_hi"][0], rec["o_hi"][1], rec["o_hi"][2], rec["o_hi"][3],
                        rec["a"], rec["s"], rec["s_hi"],
                        rec.get("question_image", ""),
                        json.dumps(rec["question_table"], ensure_ascii=False) if rec.get("question_table") else "",
                    ])
                    total_rows += 1
                    stats[stat_key]["total_rows"] += 1
                    stats[stat_key]["unique_qids"].add(qid)
                    all_unique.add(qid)
                    part_qids.append(qid)
                    if qid not in viewer_data[subj]["qbank"]:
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
                        if rec.get("option_images"):
                            vq["oi"] = rec["option_images"]
                        if rec.get("question_image"):
                            vq["qi"] = rec["question_image"]
                        if rec.get("solution_image"):
                            vq["si"] = rec["solution_image"]
                        if rec.get("question_table"):
                            vq["qt"] = rec["question_table"]
                        viewer_data[subj]["qbank"][qid] = vq
                if part_qids:
                    parts_viewer.append({"p": part_name, "qids": part_qids})

            qz_item = {
                "sb": subj,
                "y": qz["year"],
                "c": qz["chapter"],
                "st": qz["subtopic"],
                "am": 1 if qz["is_all_mixed"] else 0,
                "id": qz["quiz_id"],
                "t": qz["title"],
                "ty": qz["type"],
                "src": qz["source"],
                "parts": parts_viewer,
            }
            if qz["exam_folder"]:
                qz_item["ef"] = qz["exam_folder"]
            viewer_data[subj]["quizzes"].append(qz_item)

    ch_json_path = os.path.join(out_dir, "ssc-chapterwise-gk-computer.json")
    ch_payload = {
        "source": "https://mockmatrixhub.in/",
        "scope": "SSC chapter-wise GK + Computer PYQ (ssc-sub 2025+2026 & exam-ssc-sub 2026)",
        "subjects": ["GK", "Computer"],
        "quiz_count": len(quizzes),
        "total_rows": total_rows,
        "unique_question_count": len(all_unique),
        "quizzes": quizzes,
    }
    with open(ch_json_path, "w", encoding="utf-8") as f:
        json.dump(ch_payload, f, ensure_ascii=False)

    with open(os.path.join(out_dir, "data-ssc-chapter-gk.js"), "w", encoding="utf-8") as f:
        f.write("window.MMH_SSC_CHAPTER_GK=")
        json.dump(viewer_data["GK"], f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")

    with open(os.path.join(out_dir, "data-ssc-chapter-comp.js"), "w", encoding="utf-8") as f:
        f.write("window.MMH_SSC_CHAPTER_COMP=")
        json.dump(viewer_data["Computer"], f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")

    breakdown = {}
    subj_unique = defaultdict(set)
    for (subj, yr, src, ef), st in sorted(stats.items()):
        breakdown[f"{subj}_{yr}_{src}_{ef}"] = {
            "quizzes": st["quizzes"],
            "total_rows": st["total_rows"],
            "unique_questions": len(st["unique_qids"]),
        }
        subj_unique[subj].update(st["unique_qids"])

    return {
        "quiz_count": len(quizzes),
        "total_rows": total_rows,
        "unique_question_count": len(all_unique),
        "unique_by_subject": {k: len(v) for k, v in subj_unique.items()},
        "breakdown": breakdown,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", default="ssc-cache")
    ap.add_argument("--out-dir", default="ssc-data")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.cache_dir, "manifest.json"), "r", encoding="utf-8") as f:
        manifest = json.load(f)

    ex_summary = build_ssc_examwise(args.cache_dir, args.out_dir, manifest)
    ch_summary = build_ssc_chapterwise(args.cache_dir, args.out_dir, manifest)

    # Combined unique question count across exam-wise + chapter-wise SSC
    with open(os.path.join(args.out_dir, "ssc-examwise-gk-computer.json"), "r", encoding="utf-8") as f:
        ex_qids = {q["qid"] for q in json.load(f).get("questions", [])}
    with open(os.path.join(args.out_dir, "ssc-chapterwise-gk-computer.json"), "r", encoding="utf-8") as f:
        ch_qids = set()
        for qz in json.load(f).get("quizzes", []):
            ch_qids.update(qz.get("questions", {}).keys())

    summary = {
        "source": "https://mockmatrixhub.in/",
        "scope": "SSC complete GK + Computer Knowledge — Exam-wise (7 exams) & Chapter-wise (ssc-sub 2025/2026 + exam-ssc-sub 2026)",
        "fetch_errors": len(manifest.get("errors", [])),
        "combined_unique_question_count": len(ex_qids | ch_qids),
        "examwise": ex_summary,
        "chapterwise": ch_summary,
    }
    sum_path = os.path.join(args.out_dir, "ssc-summary.json")
    with open(sum_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
