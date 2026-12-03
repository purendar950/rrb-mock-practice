#!/usr/bin/env python3
"""Sync data-ssc-ai-quiz.js directly from https://purendar950.github.io/SSC-ai-quiz/."""

import argparse
import json
import os
import re
import urllib.request
from collections import defaultdict

SSC_AI_QUIZ_URL = "https://purendar950.github.io/SSC-ai-quiz/index.html"

TOPIC_MAP = {
    # CHEMISTRY
    ("CHEMISTRY", "Matter"): ("Chemistry", "Matter"),
    ("CHEMISTRY", "Atom"): ("Chemistry", "Atom and Its Structure"),
    ("CHEMISTRY", "Metal"): ("Chemistry", "Metals and Non-Metals"),
    ("CHEMISTRY", "AcidANDbase"): ("Chemistry", "Acid, Base and Salt"),
    ("CHEMISTRY", "Electrochemistry"): ("Chemistry", "Chemical Reactions"),
    ("CHEMISTRY", "Equilibrium"): ("Chemistry", "Chemical Reactions"),
    ("CHEMISTRY", "Metallurgy"): ("Chemistry", "Metals and Non-Metals"),
    ("CHEMISTRY", "CoordinationCompounds"): ("Chemistry", "Miscellaneous"),
    ("CHEMISTRY", "Carbon"): ("Chemistry", "Carbon and Its Compounds"),
    ("CHEMISTRY", "OrganicChemistry"): ("Chemistry", "Carbon and Its Compounds"),
    ("CHEMISTRY", "PeriodicTable"): ("Chemistry", "Periodic Table"),
    ("CHEMISTRY", "GasLAW"): ("Chemistry", "States of Matter"),
    ("CHEMISTRY", "ChemicalBonding"): ("Chemistry", "Atom and Its Structure"),
    ("CHEMISTRY", "ChemicalReactions"): ("Chemistry", "Chemical Reactions"),
    ("CHEMISTRY", "ChemicalProperties"): ("Chemistry", "Miscellaneous"),
    ("CHEMISTRY", "Solution"): ("Chemistry", "Mixtures, Solutions and Colloids"),
    ("CHEMISTRY", "Everydaylife"): ("Chemistry", "Chemistry in Everyday Life"),
    ("CHEMISTRY", "BiomoleculesPolymers"): ("Chemistry", "Carbon and Its Compounds"),
    ("CHEMISTRY", "Discovery"): ("Chemistry", "Discoveries and Laws"),
    ("CHEMISTRY", "CommanName"): ("Chemistry", "Chemical Formulas & Common Names"),
    ("CHEMISTRY", "Miscellaneous"): ("Chemistry", "Miscellaneous"),

    # BIOLOGY
    ("BIOLOGY", "ScientificName"): ("Biology", "Scientific Names"),
    ("BIOLOGY", "NutritionInAnimals"): ("Biology", "Nutrients"),
    ("BIOLOGY", "Nutritioninplants"): ("Biology", "Nutrients"),
    ("BIOLOGY", "PlantPhysiology"): ("Biology", "Plant Physiology"),
    ("BIOLOGY", "DISEASE"): ("Biology", "Diseases"),
    ("BIOLOGY", "ReproductioninAnimals"): ("Biology", "Reproduction"),
    ("BIOLOGY", "ReproductioninPlants"): ("Biology", "Reproduction"),
    ("BIOLOGY", "CELL"): ("Biology", "Cell"),
    ("BIOLOGY", "SensoryOrgans"): ("Biology", "Nervous System"),
    ("BIOLOGY", "CirculatorySystem"): ("Biology", "Circulatory System and Excretory System"),
    ("BIOLOGY", "ExcretorySystem"): ("Biology", "Circulatory System and Excretory System"),
    ("BIOLOGY", "EndocrineExocrine"): ("Biology", "Hormones and Plant Movement"),
    ("BIOLOGY", "EnzymesHormones"): ("Biology", "Hormones and Plant Movement"),
    ("BIOLOGY", "Respiratory"): ("Biology", "Digestion and Respiration"),
    ("BIOLOGY", "Digestivesystem"): ("Biology", "Digestion and Respiration"),
    ("BIOLOGY", "Nervoussystem"): ("Biology", "Nervous System"),
    ("BIOLOGY", "SKELETION"): ("Biology", "Skeletal and Muscular System"),
    ("BIOLOGY", "PLANTKINGDOM"): ("Biology", "Plant and Animal Kingdom"),
    ("BIOLOGY", "AnimalKingdom"): ("Biology", "Plant and Animal Kingdom"),
    ("BIOLOGY", "MicroOrganism"): ("Biology", "Microorganisms"),
    ("BIOLOGY", "Genetics"): ("Biology", "Heredity and Evolution"),
    ("BIOLOGY", "DISCOVERY"): ("Biology", "Discoveries in Biology"),
    ("BIOLOGY", "STUDY"): ("Biology", "Branches & Studies in Biology"),
    ("BIOLOGY", "Miscellaneous"): ("Biology", "Miscellaneous"),

    # GEOGRAPHY
    ("GEOGRAPHY", "Solarsystem"): ("Geography", "Solar System"),
    ("GEOGRAPHY", "Longitudes"): ("Geography", "Earth's Interior and Plate Tectonics & Latitude and Longitude"),
    ("GEOGRAPHY", "Continent"): ("Geography", "Rocks, Continents, and Oceans"),
    ("GEOGRAPHY", "Neighbour"): ("Geography", "India and Its Location"),
    ("GEOGRAPHY", "Indianriver"): ("Geography", "Indian Rivers & Dams"),
    ("GEOGRAPHY", "Worldriver"): ("Geography", "World Map"),
    ("GEOGRAPHY", "Mineral"): ("Geography", "Minerals"),
    ("GEOGRAPHY", "Agriculture"): ("Geography", "Agriculture"),
    ("GEOGRAPHY", "Soil"): ("Geography", "Soil"),
    ("GEOGRAPHY", "Vegetation"): ("Geography", "Forest and Grassland"),
    ("GEOGRAPHY", "Atmosphere"): ("Geography", "Atmosphere"),
    ("GEOGRAPHY", "ROCK"): ("Geography", "Rocks, Continents, and Oceans"),
    ("GEOGRAPHY", "Mountain"): ("Geography", "Himalayas"),
    ("GEOGRAPHY", "Volcano"): ("Geography", "Landforms"),
    ("GEOGRAPHY", "WorldGEO"): ("Geography", "World Map"),
    ("GEOGRAPHY", "MISC"): ("Geography", "Miscellaneous"),
    ("GEOGRAPHY", "Census"): ("Static GK", "Census"),

    # POLITY
    ("POLITY", "Constitution"): ("Polity", "Making of Constitution"),
    ("POLITY", "source"): ("Polity", "Sources of the Indian Constitution"),
    ("POLITY", "Article_Schedule"): ("Polity", "Articles and Schedules"),
    ("POLITY", "Amendments"): ("Polity", "Emergency & Constitutional Amendment"),
    ("POLITY", "Rights_Duties"): ("Polity", "Fundamental Rights"),
    ("POLITY", "Committee_Reports"): ("Polity", "Committees and Reports"),
    ("POLITY", "Parliament"): ("Polity", "Parliament"),
    ("POLITY", "President_VC_PM"): ("Polity", "President and Vice President of India"),
    ("POLITY", "Governor_State_Legislature"): ("Polity", "State Legislature"),
    ("POLITY", "court"): ("Polity", "Supreme Court and High Court"),
    ("POLITY", "Panchayat"): ("Polity", "Local Government"),
    ("POLITY", "Miscellaneous"): ("Polity", "Miscellaneous"),

    # STATICS
    ("Statics", "Dance"): ("Static GK", "Classical Dance"),
    ("Statics", "FESTIVAL"): ("Static GK", "Folk Dances and Festivals"),
    ("Statics", "MUSICAL_INSTRUMENT"): ("Static GK", "Music and Musical Instruments"),
    ("Statics", "SONG"): ("Static GK", "Music and Musical Instruments"),
    ("Statics", "ART_PERSONALITY"): ("Static GK", "Music and Musical Instruments"),
    ("Statics", "Art_Awards"): ("Static GK", "Awards and Honours"),
    ("Statics", "Painting_Dress_Tribes"): ("Static GK", "Art, Culture & Tribes"),
    ("Statics", "SCHEME"): ("Static GK", "Government Schemes"),
    ("Statics", "Religious_Places"): ("Static GK", "Religious Places and Temples"),
    ("Statics", "Organisation"): ("Static GK", "International Organisations"),

    # HISTORY
    ("HISTORY", "INDUS_VALLEY"): ("Ancient History", "Indus Valley Civilization"),
    ("HISTORY", "VEDIC_AGE"): ("Ancient History", "Vedic Age"),
    ("HISTORY", "JANISM"): ("Ancient History", "Jainism and Buddhism"),
    ("HISTORY", "BUDDISM"): ("Ancient History", "Jainism and Buddhism"),
    ("HISTORY", "Mahajanapadas"): ("Ancient History", "Mahajanapadas"),
    ("HISTORY", "Mauryan_Dynasty"): ("Ancient History", "Maurya Dynasty"),
    ("HISTORY", "Gupta_Dynasty"): ("Ancient History", "Gupta Dynasty"),
    ("HISTORY", "Vardhana_Dynasty"): ("Ancient History", "Post-Gupta Dynasties"),
    ("HISTORY", "Chola"): ("Ancient History", "Tripartite Struggle and Cholas"),
    ("HISTORY", "Foreign_Invasions"): ("Medieval History", "Delhi Sultanate"),
    ("HISTORY", "Delhi_Sultanate"): ("Medieval History", "Delhi Sultanate"),
    ("HISTORY", "Slave_Dynasty"): ("Medieval History", "Delhi Sultanate"),
    ("HISTORY", "Khilji_Dynasty"): ("Medieval History", "Delhi Sultanate"),
    ("HISTORY", "Tughlaq_Dynasty"): ("Medieval History", "Delhi Sultanate"),
    ("HISTORY", "Sayyid_Dynasty"): ("Medieval History", "Delhi Sultanate"),

    # MUGHAL
    ("Mughal", "Mughal_Period"): ("Medieval History", "The Mughal Empire"),
    ("Mughal", "Babur"): ("Medieval History", "The Mughal Empire"),
    ("Mughal", "Humayun_and_Sher_Shah_Suri"): ("Medieval History", "The Mughal Empire"),
    ("Mughal", "Akbar"): ("Medieval History", "The Mughal Empire"),

    # MODERN HISTORY
    ("Modern_history", "1857"): ("Modern History", "Revolt of 1857"),
    ("Modern_history", "Governors"): ("Modern History", "Governor-General and Viceroy"),
    ("Modern_history", "British_acts_Policies"): ("Modern History", "British Rule and Its Impact"),
    ("Modern_history", "Partition_Bengal"): ("Modern History", "Bengal Partition"),
    ("Modern_history", "Gandhi"): ("Modern History", "Gandhian Era"),
    ("Modern_history", "Expansion"): ("Modern History", "British Rule and Its Impact"),
    ("Modern_history", "The_Revolutionaries"): ("Modern History", "The Revolutionaries"),
    ("Modern_history", "Struggle_for_Independence"): ("Modern History", "Struggle for Independence"),
    ("Modern_history", "Socio_Religious_Reforms"): ("Modern History", "Socio Religious Reforms"),
    ("Modern_history", "Congress_Sessions"): ("Modern History", "Indian National Congress"),
    ("Modern_history", "Muslim_league"): ("Modern History", "Muslim League"),
    ("Modern_history", "Miscellaneous"): ("Modern History", "Miscellaneous"),

    # ECONOMICS
    ("Economics", "Basic_Economy"): ("Economics", "Basics of Economy"),
    ("Economics", "Demand_and_Supply"): ("Economics", "Microeconomics"),
    ("Economics", "cost_production"): ("Economics", "Microeconomics"),
    ("Economics", "GDP"): ("Economics", "National Income"),
    ("Economics", "banking"): ("Economics", "Banking"),
    ("Economics", "Scheme"): ("Economics", "Government Schemes"),
    ("Economics", "Five_year"): ("Economics", "Five Year Plan and Industrial Policy Resolution"),
    ("Economics", "Central_planning"): ("Economics", "1991 Reforms And Industrial policy"),
    ("Economics", "Foreign_trade"): ("Economics", "Poverty and Balance of Payment"),
    ("Economics", "fisical_policy"): ("Economics", "Budget and Taxation"),
    ("Economics", "Miscellaneous"): ("Economics", "Miscellaneous"),
}

SECTION_FALLBACK = {
    "CHEMISTRY": "Chemistry",
    "BIOLOGY": "Biology",
    "GEOGRAPHY": "Geography",
    "POLITY": "Polity",
    "STATICS": "Static GK",
    "HISTORY": "Ancient History",
    "MUGHAL": "Medieval History",
    "MODERN_HISTORY": "Modern History",
    "ECONOMICS": "Economics",
    "PHYSICS": "Physics",
    "ENVIRONMENT": "Environment",
}

KEY_FIX = {"b原子": "b", "three": "a", "c =": "c"}


def fnv64_hex(s: str) -> str:
    b = s.encode("utf-8")
    h1 = 0x811C9DC5
    h2 = 0x811C9DC5 ^ 0x9E3779B9
    for byte in b:
        h1 = ((h1 ^ byte) * 0x01000193) & 0xFFFFFFFF
        h2 = ((h2 + byte) * 0x85EBCA6B) & 0xFFFFFFFF
    return f"{h1:08x}{h2:08x}"[:12]


def norm_stem(s: str) -> str:
    s = re.sub(r"\[[^\]]+\]", "", s or "")
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def map_topic(sec: str, sub: str) -> tuple[str, str]:
    hit = TOPIC_MAP.get((sec, sub))
    if hit:
        return hit
    chap = SECTION_FALLBACK.get(sec.upper(), sec.replace("_", " ").strip().title())
    subtopic = sub.replace("_", " ").strip().title()
    return chap, subtopic


def extract_quiz_data_from_html(html: str) -> dict:
    """Extract and parse `const quizData = { ... };` from SSC-ai-quiz HTML."""
    m = re.search(r"\bconst\s+quizData\s*=\s*\{", html)
    if not m:
        raise ValueError("const quizData not found in HTML")
    start = m.end() - 1
    depth = 0
    in_str = False
    q_ch = ""
    esc = False
    end = -1
    i = start
    n = len(html)
    while i < n:
        ch = html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == q_ch:
                in_str = False
            i += 1
            continue
        if ch in ('"', "'", "`"):
            in_str = True
            q_ch = ch
            i += 1
            continue
        if ch == "/" and i + 1 < n and html[i + 1] == "/":
            nl = html.find("\n", i)
            i = n if nl < 0 else nl + 1
            continue
        if ch == "/" and i + 1 < n and html[i + 1] == "*":
            ce = html.find("*/", i + 2)
            i = n if ce < 0 else ce + 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
        i += 1
    if end < 0:
        raise ValueError("Unclosed quizData object")

    raw_obj = html[start:end]
    out = []
    i = 0
    m_len = len(raw_obj)
    while i < m_len:
        ch = raw_obj[i]
        if ch in ('"', "'"):
            quote = ch
            i += 1
            buf = ['"']
            while i < m_len:
                c = raw_obj[i]
                if c == "\\" and i + 1 < m_len:
                    nxt = raw_obj[i + 1]
                    if quote == "'" and nxt == "'":
                        buf.append("'")
                    elif nxt == "\n":
                        pass
                    elif nxt == "\r":
                        if i + 2 < m_len and raw_obj[i + 2] == "\n":
                            i += 1
                    elif nxt in ('"', "\\", "/", "b", "f", "n", "r", "t", "u"):
                        buf.append("\\" + nxt)
                    else:
                        buf.append(nxt)
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                if c == '"':
                    buf.append('\\"')
                elif c == "\n":
                    buf.append("\\n")
                elif c == "\r":
                    pass
                elif c == "\t":
                    buf.append("\\t")
                else:
                    buf.append(c)
                i += 1
            buf.append('"')
            out.append("".join(buf))
            continue
        if ch == "/" and i + 1 < m_len and raw_obj[i + 1] == "/":
            nl = raw_obj.find("\n", i)
            i = m_len if nl < 0 else nl + 1
            continue
        if ch == "/" and i + 1 < m_len and raw_obj[i + 1] == "*":
            ce = raw_obj.find("*/", i + 2)
            i = m_len if ce < 0 else ce + 2
            continue
        if ch == ",":
            j = i + 1
            while j < m_len and raw_obj[j] in " \t\r\n":
                j += 1
            if j < m_len and raw_obj[j] in ("}", "]"):
                i += 1
                continue
            out.append(ch)
            i += 1
            continue
        if ch.isalnum() or ch in ("_", "$"):
            j = i + 1
            while j < m_len and (raw_obj[j].isalnum() or raw_obj[j] in ("_", "$")):
                j += 1
            ident = raw_obj[i:j]
            k = j
            while k < m_len and raw_obj[k] in " \t\r\n":
                k += 1
            if k < m_len and raw_obj[k] == ":":
                out.append('"' + ident + '"')
                i = j
                continue
            out.append(ident)
            i = j
            continue
        out.append(ch)
        i += 1
    return json.loads("".join(out))


def load_existing_stems(repo_dir: str) -> set[str]:
    existing = set()
    for fn in ("data-ssc-chapter-gk.js", "data-chapter-gk.js", "data-chapter-sci.js", "data-examwise.js", "data-ssc-examwise.js"):
        p = os.path.join(repo_dir, fn)
        if not os.path.exists(p):
            continue
        s = open(p, encoding="utf-8").read()
        d = json.loads(s[s.index("=") + 1:].strip().rstrip(";"))
        if isinstance(d, dict) and "qbank" in d:
            for q in d["qbank"].values():
                existing.add(norm_stem(q.get("q", "")))
        elif isinstance(d, list):
            for m in d:
                for q in m.get("qs", []):
                    existing.add(norm_stem(q.get("q", "")))
    return existing


def build_bundle(qd: dict, existing_stems: set[str]) -> dict:
    seen_stems = set(existing_stems)
    grouped = defaultdict(list)

    for sec, subs in qd.items():
        if sec in ("pre", "prge") or not isinstance(subs, dict):
            continue
        for sub, arr in subs.items():
            if (sec == "Statics" and sub == "GENERAL_KNOWLEDGE") or not isinstance(arr, list):
                continue
            chap, subtopic = map_topic(sec, sub)
            for q in arr:
                if not isinstance(q, dict):
                    continue
                q_txt = str(q.get("question") or "").strip()
                if not q_txt:
                    continue
                raw_opts = q.get("options") or {}
                clean_opts = {}
                for k, v in raw_opts.items():
                    ck = KEY_FIX.get(k, k).strip().lower()
                    cv = str(v or "").strip()
                    if ck in ("a", "b", "c", "d") and cv:
                        clean_opts[ck] = cv
                ordered_keys = [k for k in ("a", "b", "c", "d") if k in clean_opts]
                if len(ordered_keys) < 2:
                    continue
                corr_key = str(q.get("correct") or q.get("correct overal") or "").strip().lower()
                if corr_key not in ordered_keys:
                    continue
                ans_idx = ordered_keys.index(corr_key)
                opts_arr = [clean_opts[k] for k in ordered_keys]
                nst = norm_stem(q_txt)
                if not nst or nst in seen_stems:
                    continue
                seen_stems.add(nst)
                grouped[(chap, subtopic)].append((nst, {
                    "q": q_txt,
                    "o": opts_arr,
                    "a": ans_idx,
                    "tp": f"{chap}: {subtopic}",
                    "sb": "GK",
                }))

    quizzes = []
    qbank = {}
    for (chap, subtopic) in sorted(grouped.keys()):
        items = grouped[(chap, subtopic)]
        if not items:
            continue
        qz_id = f"SSC-AI-{fnv64_hex(f'{chap}::{subtopic}')[:10]}"
        qids = []
        for nst, item in items:
            qid = f"SSCAI_{fnv64_hex(nst)}"
            qbank[qid] = item
            qids.append(qid)
        parts = [{"p": f"PART-{(idx // 25) + 1}", "qids": qids[idx:idx + 25]} for idx in range(0, len(qids), 25)]
        quizzes.append({
            "sb": "GK",
            "y": "Till 2024",
            "c": chap,
            "st": subtopic,
            "am": 0,
            "id": qz_id,
            "t": f"All PYQs till 2024 · {subtopic}",
            "ty": "free",
            "src": "ssc-ai",
            "parts": parts,
        })
    return {"quizzes": quizzes, "qbank": qbank}


def sync_ssc_ai_quiz(repo_dir: str, url: str = SSC_AI_QUIZ_URL) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": "rrb-mock-practice-sync/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8")
    qd = extract_quiz_data_from_html(html)
    existing = load_existing_stems(repo_dir)
    bundle = build_bundle(qd, existing)
    out_path = os.path.join(repo_dir, "data-ssc-ai-quiz.js")
    new_text = "window.MMH_SSC_AI_QUIZ=" + json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + ";"
    old_text = open(out_path, encoding="utf-8").read() if os.path.exists(out_path) else ""
    if new_text == old_text:
        print(f"SSC-ai-quiz unchanged ({len(bundle['qbank'])} Qs across {len(bundle['quizzes'])} topics).", flush=True)
        return False
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(new_text)
    print(f"Updated data-ssc-ai-quiz.js ({len(bundle['qbank'])} Qs across {len(bundle['quizzes'])} topics).", flush=True)
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--url", default=SSC_AI_QUIZ_URL)
    args = ap.parse_args()
    sync_ssc_ai_quiz(os.path.abspath(args.repo_dir), args.url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
