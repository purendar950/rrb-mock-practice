#!/usr/bin/env python3
"""
Extract structured Vocabulary Study Lists (5,445 entries) and Practice MCQs (2,903 Qs)
from VOCAB MATRIX SSC 2025-26.pdf into lazy-loaded data-vocab-words.js and data-vocab-quiz.js.
Does not modify the input PDF.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.generic import DecodedStreamObject, NameObject

REPO_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PDF = Path("/data/user/0/ai.antigem/files/home/.antigem/uploads/998d70dc36064d33/VOCAB MATRIX SSC 2025-26.pdf")

PUA_DIRECT = {
    "0133": "ध\u094dर",
    "013F": "स\u094dर",
    "0140": "ह\u094dर",
    "0159": "फ\u094dर",
    "01AD": "ट\u094dठ",
    "01B1": "ड\u094dड",
    "01B3": "ड\u094dय",
    "01BA": "द\u094dघ",
    "01C0": "द\u094dभ",
    "01CD": "श\u094dल",
    "01F9": "\u094dर",
    "0275": "\u0940",
    "0276": "\u0940",
    "0277": "\u0940",
    "0278": "\u0940\u0902",
    "029D": "\u093c",
    "029E": "\u0941",
    "02BC": "\u0942",
}

PUA_I_PRE = "\uE090"
PUA_I_REPH = "\uE092"
PUA_R_I_ANUSV = "\uE093"
PUA_REPH = "\uE099"
PUA_REPH_ANUSV = "\uE09A"
PUA_EN = "\uE09B"
PUA_REPH_E = "\uE09C"
PUA_REPH_EN = "\uE09D"
PUA_AIN = "\uE09E"
PUA_REPH_II = "\uE09F"
PUA_TRAILING_DOT = "\uE098"

DEV_CON = r"(?:[\u0915-\u0939\u0958-\u095f]\u093c?)"
DEV_CONJ = rf"(?:{DEV_CON}(?:\u094d{DEV_CON})*)"


def patch_pdf_devanagari_cmaps(reader: PdfReader) -> dict[str, str]:
    """Patch null <0000> ToUnicode CIDs in-memory on NotoSansDevanagari fonts."""
    pua_map: dict[str, str] = {}
    special: dict[str, str] = {}
    for c in [
        "021B", "021C", "021D", "021E", "021F", "0220", "0221", "0222", "0223",
        "0224", "0225", "0226", "0227", "0228", "0229",
        "022B", "022C", "022D", "022E", "022F", "0231", "0233", "0234", "0237",
    ]:
        special[c] = PUA_I_PRE
    for c in ["024A", "024B", "024C", "024E", "024F", "0250", "0251", "0252"]:
        special[c] = PUA_I_REPH
    special["025B"] = PUA_R_I_ANUSV
    special["01F7"] = PUA_REPH
    special["01FB"] = PUA_REPH_ANUSV
    special["01FD"] = PUA_EN
    special["01FF"] = PUA_REPH_E
    special["0200"] = PUA_REPH_EN
    special["0202"] = PUA_AIN
    special["0280"] = PUA_REPH_II
    special["0283"] = PUA_REPH_II
    special["02F7"] = PUA_TRAILING_DOT

    next_pua = 0xE100
    for obj_id in [109, 112]:
        fo = reader.get_object(obj_id)
        if "/ToUnicode" not in fo:
            continue
        raw = fo["/ToUnicode"].get_object().get_data().decode("latin1", "replace")

        def repl(m):
            nonlocal next_pua
            cid_hex, uni_hex = m.group(1).upper(), m.group(2).upper()
            if uni_hex != "0000":
                return m.group(0)
            ch = chr(next_pua)
            next_pua += 1
            pua_map[ch] = PUA_DIRECT.get(cid_hex) or special.get(cid_hex) or f"?[{cid_hex}]"
            return f"<{m.group(1)}> <{ord(ch):04X}>"

        stream = DecodedStreamObject()
        stream.set_data(re.sub(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", repl, raw).encode("latin1"))
        fo[NameObject("/ToUnicode")] = stream
    return pua_map


def decode_hindi(text: str, pua_map: dict[str, str]) -> str:
    if not text:
        return ""
    out = "".join(pua_map.get(c, c) for c in text)
    out = re.sub(r"([\u0900-\u097f])\s+([\u093c-\u094f\u0901-\u0903\uE098-\uE09F])", r"\1\2", out)
    out = re.sub(rf"([{PUA_I_PRE}{PUA_I_REPH}{PUA_R_I_ANUSV}])\s+", r"\1", out)

    out = re.sub(rf"{PUA_I_REPH}({DEV_CONJ})\s*{PUA_TRAILING_DOT}", "\u0930\u094d\\1\u093f", out)
    out = re.sub(rf"{PUA_R_I_ANUSV}({DEV_CONJ})\s*{PUA_TRAILING_DOT}", "\u0930\u094d\\1\u093f\u0902", out)
    out = re.sub(rf"{PUA_I_REPH}({DEV_CONJ})", "\u0930\u094d\\1\u093f", out)
    out = re.sub(rf"{PUA_R_I_ANUSV}({DEV_CONJ})", "\u0930\u094d\\1\u093f\u0902", out)
    out = re.sub(rf"{PUA_I_PRE}({DEV_CONJ})", "\\1\u093f", out)

    out = out.replace("इ" + PUA_REPH, "ई")
    out = re.sub(rf"({DEV_CONJ}[\u093e-\u094c\u093c]*){PUA_REPH}", "\u0930\u094d\\1", out)
    out = re.sub(rf"({DEV_CONJ}[\u093e-\u094c\u093c]*){PUA_REPH_ANUSV}", "\u0930\u094d\\1\u0902", out)
    out = re.sub(
        rf"({DEV_CONJ})(\u093e?){PUA_REPH_E}",
        lambda m: "\u0930\u094d" + m.group(1) + ("\u094b" if m.group(2) else "\u0947"),
        out,
    )
    out = re.sub(rf"({DEV_CONJ}){PUA_REPH_EN}", "\u0930\u094d\\1\u0947\u0902", out)
    out = re.sub(rf"({DEV_CONJ})\s*{PUA_REPH_II}", "\u0930\u094d\\1\u0940", out)
    out = out.replace("\u093e" + PUA_EN, "\u094b\u0902").replace(PUA_EN, "\u0947\u0902")
    out = out.replace("\u093e" + PUA_AIN, "\u094c\u0902").replace(PUA_AIN, "\u0948\u0902")
    out = out.replace(PUA_TRAILING_DOT, "\u0902")
    out = re.sub(r"([\u0947\u0948\u094b\u094c]\u0902)\s+(?=(?:कना|सर|ट\b|क\b))", r"\1", out)
    out = re.sub(r"([\u0915-\u0939]\u0947)\s+([स]\b)", r"\1\2", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


RE_PDF_RECT = re.compile(rb"([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+re\b")


def extract_page_geometry(page, reader: PdfReader, need_row_boxes: bool = False):
    """Return text spans (y, x, font, size, text), indexed underline rects, and optional row boxes."""
    spans = []

    def visitor(text, cm, tm, fd, fs):
        if not text:
            return
        b = ""
        if fd:
            b = str(fd.get("/BaseFont", ""))
            if not b and "/DescendantFonts" in fd:
                try:
                    b = str(fd["/DescendantFonts"][0].get_object().get("/BaseFont", ""))
                except Exception:
                    pass
        fname = b.split("+")[-1] if b else ""
        spans.append((float(tm[5]), float(tm[4]), fname, float(fs or 0), text))

    page.extract_text(visitor_text=visitor)

    underlines_by_bin: dict[int, list[tuple[float, float, float]]] = defaultdict(list)
    row_boxes = set()
    try:
        raw_bytes = page.get_contents().get_data()
        for m in RE_PDF_RECT.finditer(raw_bytes):
            x, y, w, h = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
            if 0.4 <= h <= 2.2 and 3.0 <= w <= 220.0 and y > 1000.0:
                underlines_by_bin[int(y // 8)].append((x, x + w, y))
            if need_row_boxes and 18.0 <= x <= 40.0 and 40.0 <= w <= 65.0 and 12.0 <= h <= 450.0 and y > 1000.0:
                row_boxes.add((y, y + h))
    except Exception:
        pass
    return spans, underlines_by_bin, sorted(row_boxes)


def is_bold_font(fname: str) -> bool:
    return any(k in fname for k in ("Bold", "ExtraBold", "SemiBold"))


def group_spans_by_y(spans, y_tol: float = 4.0):
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (s[0], s[1]))
    lines = []
    cur = [ordered[0]]
    base_y = ordered[0][0]
    for sp in ordered[1:]:
        if abs(sp[0] - base_y) <= y_tol:
            cur.append(sp)
        else:
            lines.append((sum(x[0] for x in cur) / len(cur), sorted(cur, key=lambda s: s[1])))
            cur = [sp]
            base_y = sp[0]
    if cur:
        lines.append((sum(x[0] for x in cur) / len(cur), sorted(cur, key=lambda s: s[1])))
    return lines


def span_is_underlined(sp, underlines_by_bin, max_dy_above: float = 0.8, max_dy_below: float = 3.8) -> bool:
    """Strictly verify genuine text underlines (sit directly below baseline y within [sy-0.8, sy+3.8])."""
    sy, sx, _, sfs, stxt = sp
    s = stxt.strip()
    if not s:
        return False
    lead_ws = len(stxt) - len(stxt.lstrip())
    sx0 = sx + lead_ws * 2.5
    est_w = max(4.0, len(s) * (sfs * 0.46 if sfs else 5.2))
    sx1 = sx0 + est_w
    b0 = int(sy // 8)
    for b in (b0 - 1, b0, b0 + 1):
        for ux0, ux1, uy in underlines_by_bin.get(b, ()):
            dy = uy - sy
            if -max_dy_above <= dy <= max_dy_below:
                ov = min(sx1, ux1) - max(sx0, ux0)
                if ov >= min(5.0, est_w * 0.55) and (ux1 - ux0) <= max(est_w + 18.0, 20.0):
                    return True
    return False


def format_spelling_word(sp_list, underlines_by_bin) -> tuple[str, list[list[Any]]]:
    raw_parts = []
    for sp in sp_list:
        if "★" in sp[4] or sp[2] == "":
            continue
        txt = sp[4]
        if not txt.strip():
            continue
        ul = span_is_underlined(sp, underlines_by_bin, max_dy_above=2.5, max_dy_below=4.5)
        raw_parts.append([txt.strip() if len(raw_parts) == 0 else txt, ul])
    word = re.sub(r"\s+", "", "".join(p[0] for p in raw_parts).strip())
    merged: list[list[Any]] = []
    for seg, ul in raw_parts:
        seg = seg.strip() if not merged else seg
        if not seg:
            continue
        if merged and merged[-1][1] == ul:
            merged[-1][0] += seg
        else:
            merged.append([seg, bool(ul)])
    return word, merged


def parse_repeat_num(txt: str) -> int:
    m = re.search(r"(\d+)\s*[×xX]", txt or "")
    return int(m.group(1)) if m else 0


def detect_letter(word: str) -> str:
    w = re.sub(r"^[^A-Za-z]+", "", word or "")
    return w[0].upper() if w else "A"


def extract_word_lists(reader: PdfReader, pua_map: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    topics: dict[str, list[dict[str, Any]]] = defaultdict(list)

    def assign_rows(page):
        spans, underlines_by_bin, row_boxes = extract_page_geometry(page, reader, need_row_boxes=True)
        if not row_boxes:
            return [], underlines_by_bin
        buckets = [[] for _ in row_boxes]
        for sp in spans:
            sy = sp[0]
            for idx, (y0, y1) in enumerate(row_boxes):
                if y0 - 2.5 <= sy <= y1 + 2.5:
                    buckets[idx].append(sp)
                    break
        return buckets, underlines_by_bin

    def parse_simple_boxed_table(p1: int, p2: int, key: str, cols: dict[str, tuple[float, float]], has_similar=False, has_incorrect=False, has_underline=False):
        for pno in range(p1, p2 + 1):
            buckets, underlines_by_bin = assign_rows(reader.pages[pno - 1])
            for row_spans in buckets:
                no_txt = re.sub(r"\s+", "", "".join(s[4] for s in row_spans if s[1] < cols["w"][0]))
                if not re.fullmatch(r"\d+(?:\.\d+)?", no_txt):
                    continue
                word_spans = [s for s in row_spans if cols["w"][0] <= s[1] < cols["em"][0]]
                w_txt = "".join(s[4] for s in word_spans if "★" not in s[4] and s[2] != "")
                star = any("★" in s[4] for s in row_spans)
                w = re.sub(r"\s+", " ", w_txt).strip()
                if not w:
                    continue

                if key == "synant":
                    em_parts, hm_parts = [], []
                    for s in sorted([x for x in row_spans if cols["em"][0] <= x[1] < cols["extra"][0]], key=lambda x: (round(x[0] / 4), x[1])):
                        t = s[4].replace("★", "")
                        if any("\u0900" <= c <= "\u097f" or c in pua_map for c in t) or "NotoSansDevanagari" in s[2]:
                            hm_parts.append(t)
                        elif t.strip() in ("(", ")"):
                            continue
                        else:
                            em_parts.append(t)
                    em = re.sub(r"\s+", " ", "".join(em_parts)).strip().rstrip("(").strip()
                    hm = decode_hindi("".join(hm_parts), pua_map).strip("() ").strip()
                else:
                    em_sp = [s for s in row_spans if cols["em"][0] <= s[1] < cols["hm"][0]]
                    hm_sp = [s for s in row_spans if cols["hm"][0] <= s[1] < (cols["extra"][0] if "extra" in cols else cols["rep"][0])]
                    em = re.sub(r"\s+", " ", "".join(s[4] for s in sorted(em_sp, key=lambda x: (round(x[0] / 4), x[1])))).strip()
                    hm = decode_hindi("".join(s[4] for s in sorted(hm_sp, key=lambda x: (round(x[0] / 4), x[1]))), pua_map).strip()

                rep = parse_repeat_num("".join(s[4] for s in row_spans if s[1] >= cols["rep"][0]))
                item: dict[str, Any] = {
                    "id": f"vm_{key}_{len(topics[key]) + 1}",
                    "no": no_txt,
                    "l": detect_letter(w),
                    "w": w,
                    "st": 1 if (star or rep >= 4) else 0,
                    "em": em,
                    "hm": hm,
                    "r": rep,
                }
                if has_similar:
                    sim_sp = sorted([s for s in row_spans if cols["extra"][0] <= s[1] < cols["rep"][0]], key=lambda x: (round(x[0] / 4), x[1]))
                    sim_list = []
                    cur_tok, cur_b = "", False
                    for sp in sim_sp:
                        b = is_bold_font(sp[2])
                        for ch in sp[4]:
                            if ch == ",":
                                tok = re.sub(r"\s+", " ", cur_tok).strip()
                                if tok:
                                    sim_list.append([tok, 1 if cur_b else 0])
                                cur_tok, cur_b = "", False
                            else:
                                if ch.strip():
                                    cur_b = b if cur_tok == "" else (cur_b or b)
                                cur_tok += ch
                    tok = re.sub(r"\s+", " ", cur_tok).strip()
                    if tok:
                        sim_list.append([tok, 1 if cur_b else 0])
                    item["sw"] = sim_list
                if has_underline and word_spans:
                    w_clean, segs = format_spelling_word(sorted(word_spans, key=lambda x: (round(x[0] / 4), x[1])), underlines_by_bin)
                    if w_clean:
                        item["w"] = w_clean
                    if any(u for _, u in segs):
                        item["ul"] = segs
                if has_incorrect:
                    inc_sp = sorted([s for s in row_spans if cols["extra"][0] <= s[1] < cols["rep"][0]], key=lambda x: (round(x[0] / 4), x[1]))
                    inc = re.sub(r"\s+", " ", "".join(s[4] for s in inc_sp)).strip()
                    item["inc"] = [] if inc in ("", "—", "-") else [x.strip() for x in inc.split(",") if x.strip()]
                topics[key].append(item)

    parse_simple_boxed_table(5, 53, "synant", {"w": (72, 200), "em": (200, 368), "hm": (200, 368), "extra": (368, 755), "rep": (755, 900)}, has_similar=True)
    parse_simple_boxed_table(88, 112, "ows", {"w": (72, 240), "em": (240, 580), "hm": (580, 755), "rep": (755, 900)})
    parse_simple_boxed_table(133, 161, "spelling", {"w": (72, 240), "em": (240, 415), "hm": (415, 550), "extra": (550, 755), "rep": (755, 900)}, has_incorrect=True, has_underline=True)
    parse_simple_boxed_table(195, 208, "idioms", {"w": (72, 305), "em": (305, 565), "hm": (565, 755), "rep": (755, 900)})
    parse_simple_boxed_table(299, 302, "phrasal", {"w": (72, 248), "em": (248, 558), "hm": (558, 755), "rep": (755, 900)})

    for pno in range(243, 270):
        buckets, _ = assign_rows(reader.pages[pno - 1])
        for row_spans in buckets:
            no_txt = re.sub(r"\s+", "", "".join(s[4] for s in row_spans if s[1] < 72))
            if not re.fullmatch(r"\d+", no_txt):
                continue
            star = any("★" in s[4] for s in row_spans)
            rep = parse_repeat_num("".join(s[4] for s in row_spans if s[1] >= 755))
            sub_items = []
            for _, sp_line in group_spans_by_y(row_spans, y_tol=4.5):
                w_t = re.sub(r"\s+", " ", "".join(s[4] for s in sp_line if 72 <= s[1] < 240).replace("★", "")).strip()
                e_t = re.sub(r"\s+", " ", "".join(s[4] for s in sp_line if 240 <= s[1] < 550)).strip()
                h_t = decode_hindi("".join(s[4] for s in sp_line if 550 <= s[1] < 755), pua_map).strip()
                if w_t:
                    sub_items.append([w_t, e_t, h_t])
                elif sub_items:
                    if e_t:
                        sub_items[-1][1] = (sub_items[-1][1] + " " + e_t).strip()
                    if h_t:
                        sub_items[-1][2] = (sub_items[-1][2] + " " + h_t).strip()
            if sub_items:
                topics["homophones"].append({
                    "id": f"vm_hom_{len(topics['homophones']) + 1}",
                    "no": no_txt,
                    "l": detect_letter(sub_items[0][0]),
                    "w": " / ".join(it[0] for it in sub_items),
                    "st": 1 if (star or rep >= 4) else 0,
                    "items": sub_items,
                    "r": rep,
                })

    for pno in range(275, 289):
        buckets, _ = assign_rows(reader.pages[pno - 1])
        for row_spans in buckets:
            no_txt = re.sub(r"\s+", "", "".join(s[4] for s in row_spans if s[1] < 72))
            if not re.fullmatch(r"\d+(?:\.\d+)?", no_txt):
                continue
            star = any("★" in s[4] for s in row_spans)
            rep = parse_repeat_num("".join(s[4] for s in row_spans if s[1] >= 755))
            w = re.sub(r"\s+", " ", "".join(s[4] for s in sorted(row_spans, key=lambda x: (round(x[0] / 4), x[1])) if 72 <= s[1] < 232).replace("★", "")).strip()
            senses = []
            for _, sp_line in group_spans_by_y(row_spans, y_tol=4.5):
                e_t = re.sub(r"\s+", " ", "".join(s[4] for s in sp_line if 232 <= s[1] < 550)).strip()
                h_t = decode_hindi("".join(s[4] for s in sp_line if 550 <= s[1] < 755), pua_map).strip()
                if e_t or h_t:
                    senses.append([e_t, h_t])
            if w and senses:
                topics["homonyms"].append({
                    "id": f"vm_hny_{len(topics['homonyms']) + 1}",
                    "no": no_txt,
                    "l": detect_letter(w),
                    "w": w,
                    "st": 1 if (star or rep >= 4) else 0,
                    "senses": senses,
                    "em": "; ".join(s[0] for s in senses[:3] if s[0]),
                    "hm": "; ".join(s[1] for s in senses[:3] if s[1]),
                    "r": rep,
                })

    return dict(topics)


def extract_practice_sections(reader: PdfReader) -> dict[str, dict[str, Any]]:
    """Extract all 8 Practice MCQ sections strictly column-by-column ((pno, col, y))."""
    specs = [
        ("syn", "Synonyms", 54, 70, 414, True),
        ("ant", "Antonyms", 71, 87, 459, True),
        ("ows", "One Word Substitution", 113, 132, 441, True),
        ("spell", "Spelling Check", 162, 194, 789, True),
        ("idiom", "Idioms & Phrases", 209, 242, 508, True),
        ("homophone", "Homophones", 270, 274, 92, False),
        ("homonym", "Homonyms", 289, 298, 141, False),
        ("phrasal", "Phrasal Verbs", 303, 305, 59, False),
    ]
    out: dict[str, dict[str, Any]] = {}

    for key, label, p1, p2, expected_cnt, has_letters in specs:
        t0 = time.time()
        answers: dict[int, int] = {}
        raw_qs: dict[int, dict[str, Any]] = {}
        cur_letter = "A" if has_letters else ""

        for pno in range(p1, p2 + 1):
            page = reader.pages[pno - 1]
            spans, underlines_by_bin, _ = extract_page_geometry(page, reader, need_row_boxes=False)

            # Parse Answer Key entries cleanly per column so adjacent-column spans never glue
            for col in (0, 1):
                x_min, x_max = (-10.0, 422.0) if col == 0 else (422.0, 900.0)
                col_ak_spans = [s for s in spans if x_min <= s[1] < x_max]
                for _, sp_line in group_spans_by_y(col_ak_spans, y_tol=5.0):
                    t = " ".join(s[4] for s in sp_line)
                    for m in re.finditer(r"(?<!\d)(\d+)\s*\(([a-dA-D])\)", t):
                        answers[int(m.group(1))] = ord(m.group(2).lower()) - ord("a")

            # Process Left column (col=0) then Right column (col=1) in exact reading order
            for col in (0, 1):
                x_min, x_max = (-10.0, 422.0) if col == 0 else (422.0, 900.0)
                col_spans = [
                    s for s in spans
                    if x_min <= s[1] < x_max
                    and not any(tag in s[4] for tag in [
                        "YouTube", "MOCK MATRIX", "P R A C T I C E", "ENGLISH VOCAB",
                        "SCAN OR TAP", "Attempt ", "Start Test", "Detailed Solutions",
                        "All repeated questions"
                    ])
                ]
                if not col_spans:
                    continue

                # Find column milestones: HDR ("A WORD", "W - Z WORDS"), AK ("ANSWER KEY..."), and Q ("Q.123")
                milestones = []  # (y, type, payload)
                for s in col_spans:
                    sy, sx, fn, fs, st = s
                    txt_s = st.strip()
                    if "PlayfairDisplay" in fn and fs >= 13.0:
                        comp = re.sub(r"\s+", "", txt_s).upper()
                        m_hd = re.match(r"^([A-Z](?:[–-][A-Z])?)WORDS?$", comp)
                        if m_hd:
                            milestones.append((sy, "HDR", m_hd.group(1).replace("–", "-")))
                    elif fn == "Roboto-Bold" and 9.5 <= fs <= 11.2:
                        if re.fullmatch(r"Q\.(\d+)", txt_s):
                            milestones.append((sy, "Q", int(txt_s[2:])))
                        elif txt_s.startswith("ANSWER KEY"):
                            milestones.append((sy, "AK", txt_s))

                milestones.sort(key=lambda m: (m[0], 0 if m[1] == "HDR" else 1))

                for mi, (my, mtype, mval) in enumerate(milestones):
                    if mtype == "HDR":
                        if has_letters:
                            cur_letter = mval
                        continue
                    if mtype == "AK":
                        continue
                    qnum = mval
                    # Terminate Q block strictly at next milestone (next Q, HDR, or AK in same col!)
                    y_hi = milestones[mi + 1][0] - 3.0 if mi + 1 < len(milestones) else 1e12
                    q_sp = [
                        s for s in col_spans
                        if my - 4.0 <= s[0] < y_hi
                        and not ("PlayfairDisplay" in s[2])
                        and not (s[2] == "Roboto-ExtraBold" and s[3] >= 16 and len(s[4].strip()) <= 3)
                        and not (re.fullmatch(r"\d{1,3}", s[4].strip()) and "MontserratThin" in s[2])
                    ]

                    opt_badges = [s for s in q_sp if s[2] == "Roboto-Bold" and 7.0 <= s[3] <= 9.0 and s[4].strip() in ("a", "b", "c", "d")]
                    opt_badges.sort(key=lambda s: (round(s[0] / 4), s[1]))
                    rep_sp = [s for s in q_sp if "Repeated " in s[4]]
                    rep = parse_repeat_num(" ".join(s[4] for s in rep_sp))
                    cutoff_ys = [s[0] for s in opt_badges] + [s[0] for s in rep_sp]
                    prompt_end_y = min(cutoff_ys) - 2.0 if cutoff_ys else (max(s[0] for s in q_sp) + 5.0 if q_sp else my)

                    prompt_sp = [
                        s for s in q_sp
                        if s[0] < prompt_end_y
                        and not (s[2] == "Roboto-Bold" and 9.5 <= s[3] <= 11.2 and re.fullmatch(r"Q\.\d+", s[4].strip()))
                        and "Repeated " not in s[4]
                    ]
                    built_lines = []
                    for _, line_sps in group_spans_by_y(prompt_sp, y_tol=4.5):
                        line_buf = []
                        for si, sp in enumerate(line_sps):
                            txt = sp[4]
                            if not txt:
                                continue
                            is_ul = span_is_underlined(sp, underlines_by_bin)
                            seg = txt.strip() if si == 0 else txt
                            if is_ul:
                                tag = "b" if key == "homophone" else "u"
                                seg = f" <{tag}>{seg.strip()}</{tag}> "
                            line_buf.append(seg)
                        ln = re.sub(r"\s+", " ", "".join(line_buf)).strip()
                        ln = re.sub(r"\s+([.,?!:;])", r"\1", ln)
                        if ln:
                            built_lines.append(ln)
                    prompt_html = "<br>".join(built_lines)

                    opts_text = ["", "", "", ""]
                    if len(opt_badges) == 4:
                        opt_start_y = min(b[0] for b in opt_badges) - 4.0
                        opt_sp = [
                            s for s in q_sp
                            if s[0] >= opt_start_y
                            and not (s[2] == "Roboto-Bold" and 7.0 <= s[3] <= 9.0 and s[4].strip() in ("a", "b", "c", "d"))
                            and "Repeated " not in s[4]
                        ]
                        rows_y = sorted({round(b[0] / 6.0) * 6.0 for b in opt_badges})
                        for s in sorted(opt_sp, key=lambda x: (x[0], x[1])):
                            sy, sx, _, _, st = s
                            cand_rows = [ry for ry in rows_y if ry <= sy + 6.0]
                            ry = max(cand_rows) if cand_rows else rows_y[0]
                            row_badges = [b for b in opt_badges if abs(round(b[0] / 6.0) * 6.0 - ry) <= 6.0] or opt_badges
                            matching = [b for b in row_badges if b[1] <= sx + 4.0]
                            chosen = max(matching, key=lambda b: b[1]) if matching else min(row_badges, key=lambda b: abs(b[1] - sx))
                            oi = ord(chosen[4].strip()) - ord("a")
                            opts_text[oi] = (opts_text[oi] + " " + st.strip()).strip()

                    raw_qs[qnum] = {
                        "num": qnum,
                        "l": cur_letter,
                        "q": prompt_html,
                        "o": [re.sub(r"\s+", " ", o).strip() for o in opts_text],
                        "a": answers.get(qnum, 0),
                        "r": rep,
                    }

        print(f"   [{key:10s}] parsed {len(raw_qs)}/{expected_cnt} Qs in {time.time() - t0:.1f}s", flush=True)
        out[key] = {
            "key": key,
            "label": label,
            "expected": expected_cnt,
            "questions": [raw_qs[i] for i in sorted(raw_qs)],
            "ans_count": len(answers),
        }
    return out


def load_existing_english_index() -> dict[str, dict[str, Any]]:
    code = """
    const fs=require('fs'), vm=require('vm');
    const c={window:{}};
    for (const f of ['data-ssc-chapter-english.js','data-english-priority.js']) {
      try { vm.runInNewContext(fs.readFileSync(f,'utf8'), c); } catch(e) {}
    }
    const out = [];
    const addBank = (qb) => {
      for (const [qid, q] of Object.entries(qb||{})) {
        if (!q || !q.q || !Array.isArray(q.o)) continue;
        out.push({q:q.q, o:q.o, a:q.a, s:q.s||''});
      }
    };
    if (c.window.MMH_SSC_CHAPTER_ENGLISH) addBank(c.window.MMH_SSC_CHAPTER_ENGLISH.qbank);
    if (c.window.MMH_ENGLISH_PRIORITY) {
      addBank(c.window.MMH_ENGLISH_PRIORITY.combinedQbank);
      if (c.window.MMH_ENGLISH_PRIORITY.ssc) addBank(c.window.MMH_ENGLISH_PRIORITY.ssc.qbank);
    }
    process.stdout.write(JSON.stringify(out));
    """
    proc = subprocess.run(["node", "-e", code], cwd=str(REPO_DIR), capture_output=True, text=True, check=True)
    items = json.loads(proc.stdout)

    def norm(s: str) -> str:
        s = re.sub(r"\[[^\]]*Shift[^\]]*\]", "", s or "", flags=re.I)
        s = re.sub(r"<[^>]+>", " ", s)
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()

    def strip_intro(s: str) -> str:
        lines = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip() for x in re.split(r"<br\s*/?>|\n", s or "") if x.strip()]
        return norm(lines[-1] if lines else s)

    by_full, by_tail = {}, {}
    for it in items:
        tail = strip_intro(it["q"])
        ok_sig = "|".join(sorted(norm(x) for x in it["o"]))
        k1 = tail + "||" + ok_sig
        if k1 not in by_full or len(it.get("s", "")) > len(by_full[k1].get("s", "")):
            by_full[k1] = it
        k2 = tail
        if k2 and (k2 not in by_tail or len(it.get("s", "")) > len(by_tail[k2].get("s", ""))):
            by_tail[k2] = it
    return {"full": by_full, "tail": by_tail, "norm": norm, "strip_intro": strip_intro}


def build_word_lookup(words_by_topic: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    lookup: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tk, lst in words_by_topic.items():
        for wobj in lst:
            if tk == "homophones":
                for sub_w, em, hm in wobj.get("items", []):
                    k = re.sub(r"[^a-z0-9]+", " ", sub_w.lower()).strip()
                    if k:
                        lookup[k].append({"w": sub_w, "em": em, "hm": hm, "topic": tk, "r": wobj.get("r", 0)})
            else:
                k = re.sub(r"[^a-z0-9]+", " ", wobj.get("w", "").lower()).strip()
                if k:
                    lookup[k].append({**wobj, "topic": tk})
    return lookup


def enrich_solutions_and_build_quiz_js(prac: dict[str, dict[str, Any]], words: dict[str, list[dict[str, Any]]], eng_idx: dict[str, Any]):
    norm = eng_idx["norm"]
    strip_intro = eng_idx["strip_intro"]
    by_full, by_tail = eng_idx["full"], eng_idx["tail"]
    w_lookup = build_word_lookup(words)

    tp_label = {
        "syn": "SYNONYMS", "ant": "ANTONYMS", "ows": "ONE WORD SUBSTITUTION",
        "spell": "SPELLING CHECK", "idiom": "IDIOMS & PHRASES",
        "homophone": "HOMOPHONES", "homonym": "HOMONYMS", "phrasal": "PHRASAL VERBS",
    }

    qbank: dict[str, Any] = {}
    topics_out: dict[str, Any] = {}
    matched_pyq = 0
    matched_dict = 0
    total_q = 0

    for sec_key, sec in prac.items():
        letter_map: dict[str, list[str]] = defaultdict(list)
        all_qids: list[str] = []
        star_qids: list[str] = []

        for qobj in sec["questions"]:
            total_q += 1
            qid = f"VM_{sec_key}_{qobj['num']}"
            ans_idx = int(qobj["a"]) if 0 <= int(qobj["a"]) < len(qobj["o"]) else 0
            ans_txt = qobj["o"][ans_idx] if qobj["o"] else ""
            rep = int(qobj.get("r") or 0)

            # 1. Try existing detailed PYQ solution
            tail = strip_intro(qobj["q"])
            ok_sig = "|".join(sorted(norm(x) for x in qobj["o"]))
            hit = by_full.get(tail + "||" + ok_sig) or (by_tail.get(tail) if len(tail) > 20 else None)
            if hit:
                h_ans = hit["o"][hit["a"]] if (isinstance(hit.get("a"), int) and 0 <= hit["a"] < len(hit.get("o", []))) else ""
                if norm(h_ans) != norm(ans_txt):
                    hit = None

            sol_html = ""
            exam_tag = ""
            if hit and hit.get("s"):
                sol_html = hit["s"]
                matched_pyq += 1
                m_ex = re.search(r"(\[(?:SSC|Delhi|Phase)[^\]]+\])", hit["q"])
                if m_ex:
                    exam_tag = " " + m_ex.group(1)

            if not sol_html:
                # 2. Construct rich dictionary explanation from Vocab Matrix Word Lists + answer key
                notes = []
                cand_keys = []
                # Target word in <u>...</u> or bold or final short line or correct option
                for ul_m in re.findall(r"<(?:u|b)>([^<]+)</(?:u|b)>", qobj["q"]):
                    cand_keys.append(norm(ul_m))
                cand_keys.append(tail)
                cand_keys.append(norm(ans_txt))
                seen_w = set()
                for ck in cand_keys:
                    if not ck:
                        continue
                    for entry in w_lookup.get(ck, []):
                        ew = entry.get("w", "")
                        if ew in seen_w:
                            continue
                        seen_w.add(ew)
                        matched_dict += 1
                        hi_part = f" [{html_lib.escape(entry['hm'])}]" if entry.get("hm") else ""
                        line = f"<b>{html_lib.escape(ew)}</b>{hi_part} — {html_lib.escape(entry.get('em', ''))}"
                        if entry.get("sw"):
                            sw_s = ", ".join(f"<b>{html_lib.escape(x[0])}</b>" if x[1] else html_lib.escape(x[0]) for x in entry["sw"])
                            line += f"<br><b>Similar words:</b> {sw_s}"
                        if entry.get("inc"):
                            line += f"<br><b>Common misspellings:</b> {html_lib.escape(', '.join(entry['inc']))}"
                        notes.append(line)
                head = f"<b>Correct answer:</b> {html_lib.escape(ans_txt)}"
                if rep >= 2:
                    head += f" · <span class=\"cs-n\">Asked {rep}× in SSC 2025-26</span>"
                sol_html = head + ("<br><br>" + "<br>".join(notes[:3]) if notes else "")

            qbank[qid] = {
                "q": qobj["q"] + exam_tag,
                "qh": "",
                "o": qobj["o"],
                "oh": ["", "", "", ""],
                "a": ans_idx,
                "s": sol_html,
                "sh": "",
                "tp": tp_label.get(sec_key, "VOCABULARY"),
                "sb": "English",
                "r": rep,
            }
            all_qids.append(qid)
            if rep >= 4:
                star_qids.append(qid)
            if qobj.get("l"):
                letter_map[qobj["l"]].append(qid)

        topics_out[sec_key] = {
            "key": sec_key,
            "label": sec["label"],
            "total": len(all_qids),
            "all": all_qids,
            "star": star_qids,
            "letters": [{"l": k, "qids": v} for k, v in letter_map.items()],
        }

    print(f"\n=== SOLUTION ENRICHMENT AUDIT ===")
    print(f"   Total Qs={total_q}, Matched PYQ={matched_pyq}, Enriched Dict={matched_dict}")
    return {"topics": topics_out, "qbank": qbank}


def main():
    reader = PdfReader(str(DEFAULT_PDF))
    pua_map = patch_pdf_devanagari_cmaps(reader)

    print("1. Extracting all 7 Word Lists...", flush=True)
    words = extract_word_lists(reader, pua_map)
    expected_w = {
        "synant": 1866, "ows": 1068, "spelling": 1138, "idioms": 589,
        "homophones": 496, "homonyms": 141, "phrasal": 147,
    }
    for k, exp in expected_w.items():
        got = words.get(k, [])
        bad = [x for x in got if "\x00" in x.get("hm", "") or "?[" in x.get("hm", "")]
        empty_em = sum(1 for x in got if not x.get("em") and not x.get("items") and not x.get("senses"))
        print(f"   {k:12s}: {len(got):4d}/{exp:4d} | empty_em={empty_em:3d} | bad_hi={len(bad)}", flush=True)
        assert len(got) == exp, f"Word count mismatch on {k}: {len(got)} != {exp}"
        assert len(bad) == 0, f"Garbled Hindi on {k}: {bad[:2]}"

    print("\n2. Extracting all 8 Practice MCQ Sections...", flush=True)
    prac = extract_practice_sections(reader)
    for k, sec in prac.items():
        qs = sec["questions"]
        empty_opts = [q["num"] for q in qs if any(not o for o in q["o"])]
        empty_q = [q["num"] for q in qs if not q["q"]]
        letters = []
        for q in qs:
            if q["l"] and (not letters or letters[-1] != q["l"]):
                letters.append(q["l"])
        print(f"   {k:12s}: {len(qs):3d}/{sec['expected']:3d} (ans={sec['ans_count']:3d}) | empty_q={len(empty_q)} {empty_q[:5]} | empty_opt={len(empty_opts)} {empty_opts[:5]} | letters={len(letters)} {letters[:10]}", flush=True)
        assert len(qs) == sec["expected"], f"Practice count mismatch on {k}: {len(qs)} != {sec['expected']}"
        assert sec["ans_count"] == sec["expected"], f"Answer key count mismatch on {k}: {sec['ans_count']} != {sec['expected']}"
        assert len(empty_q) == 0, f"Empty prompts on {k}: {empty_q}"
        assert len(empty_opts) == 0, f"Empty options on {k}: {empty_opts}"

    print("\n3. Cross-matching solutions & writing data-vocab-words.js + data-vocab-quiz.js...", flush=True)
    eng_idx = load_existing_english_index()
    quiz_payload = enrich_solutions_and_build_quiz_js(prac, words, eng_idx)

    words_payload = {
        "meta": {
            "title": "VOCAB MATRIX SSC 2025-26",
            "updated": "Updated till SSC CPO Tier II · 28 November 2026",
            "sourceQuestionsAnalysed": 3844,
        },
        "topics": words,
    }
    words_js = "window.MMH_VOCAB_WORDS=" + json.dumps(words_payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    quiz_js = "window.MMH_VOCAB_QUIZ=" + json.dumps(quiz_payload, ensure_ascii=False, separators=(",", ":")) + ";\n"

    (REPO_DIR / "data-vocab-words.js").write_text(words_js, encoding="utf-8")
    (REPO_DIR / "data-vocab-quiz.js").write_text(quiz_js, encoding="utf-8")
    print(f"Wrote data-vocab-words.js ({len(words_js)/1024:.1f} KB) and data-vocab-quiz.js ({len(quiz_js)/1024:.1f} KB)")


if __name__ == "__main__":
    main()
