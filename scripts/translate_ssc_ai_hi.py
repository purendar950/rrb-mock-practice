#!/usr/bin/env python3
"""Batch translate All PYQs till 2024 (data-ssc-ai-quiz.js) into data-hi-cache.json offline."""

import argparse
import concurrent.futures
import json
import os
import re
import sys
import tempfile
import time

DEFAULT_BOILERPLATE_HI = {
    "none of the above": "इनमें से कोई नहीं",
    "none of these": "इनमें से कोई नहीं",
    "none of them": "इनमें से कोई नहीं",
    "all of the above": "उपरोक्त सभी",
    "all of these": "उपरोक्त सभी",
    "all of them": "ये सभी",
    "both a and b": "A और B दोनों",
    "both (a) and (b)": "A और B दोनों",
    "both a & b": "A और B दोनों",
    "both 1 and 2": "1 और 2 दोनों",
    "both i and ii": "I और II दोनों",
    "neither a nor b": "न तो A और न ही B",
    "neither 1 nor 2": "न तो 1 और न ही 2",
    "neither i nor ii": "न तो I और न ही II",
    "only 1": "केवल 1",
    "only 2": "केवल 2",
    "only i": "केवल I",
    "only ii": "केवल II",
    "both": "दोनों",
    "neither": "कोई नहीं",
    "true": "सत्य",
    "false": "असत्य",
    "yes": "हाँ",
    "no": "नहीं",
    "cannot be determined": "निर्धारित नहीं किया जा सकता",
    "data inadequate": "डेटा अपर्याप्त है",
}

PASSTHROUGH_RE = re.compile(r"^[\d\s.,:%/+\-–—()°\[\]A-Da-d×÷=<>]+$")
NUMERIC_RE = re.compile(r"^[\d\s.,:%/+\-–—()°]+$")
TAG_RE = re.compile(r"(\s*(?:<br\s*/?>)?\s*\[(?:RRB|RPF|SSC|Delhi\s+Police)[^\]]+\]\s*)$", re.I)

_WORKER_TRANSLATOR = None


def _init_argos_worker():
    global _WORKER_TRANSLATOR
    import argostranslate.translate

    langs = argostranslate.translate.get_installed_languages()
    en = next((l for l in langs if l.code == "en"), None)
    hi = next((l for l in langs if l.code == "hi"), None)
    if en is None or hi is None:
        raise RuntimeError("Argos en->hi language package is not installed.")
    tr = en.get_translation(hi)
    if tr is None:
        raise RuntimeError("Argos en->hi translation mapping missing.")
    _WORKER_TRANSLATOR = tr


def _argos_translate_chunk(texts):
    out = []
    tr = _WORKER_TRANSLATOR
    for txt in texts:
        try:
            res = tr.translate(txt)
            out.append(str(res or "").strip())
        except Exception:
            out.append("")
    return out


def strip_trailing_stem_dash(text):
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    m = TAG_RE.search(s)
    tag = ""
    if m:
        tag = m.group(1).strip()
        s = s[: m.start()].strip()
    # Replace dangling MCQ fill-in dash ("... defeated by-") with clean phrasing for NMT
    s = re.sub(r"(?<!\d)\s*[-–—:]+\s*$", "", s).strip()
    return s, tag


def prep_text(raw, is_stem=False):
    if is_stem:
        clean, tag = strip_trailing_stem_dash(raw)
        return clean, tag
    return re.sub(r"\s+", " ", str(raw or "")).strip(), ""


def should_passthrough(text, is_opt=False):
    if not text:
        return True
    if NUMERIC_RE.fullmatch(text):
        return True
    if is_opt and len(text) <= 3 and PASSTHROUGH_RE.fullmatch(text):
        return True
    return False


def lookup_fast(text, tag=""):
    low = re.sub(r"\s+", " ", text.lower()).strip().rstrip(".")
    if low in DEFAULT_BOILERPLATE_HI:
        hi = DEFAULT_BOILERPLATE_HI[low]
        return f"{hi} {tag}".strip() if tag else hi
    return None


def translate_strings_argos(strings, workers=4):
    if not strings:
        return {}
    chunk_size = 32
    chunks = [strings[i : i + chunk_size] for i in range(0, len(strings), chunk_size)]
    result = {}
    if workers <= 1:
        _init_argos_worker()
        for ch in chunks:
            vals = _argos_translate_chunk(ch)
            for src, dst in zip(ch, vals):
                result[src] = dst or src
        return result

    with concurrent.futures.ProcessPoolExecutor(max_workers=workers, initializer=_init_argos_worker) as ex:
        done = 0
        total = len(strings)
        for ch, vals in zip(chunks, ex.map(_argos_translate_chunk, chunks)):
            for src, dst in zip(ch, vals):
                result[src] = dst or src
            done += len(ch)
            if done % 640 == 0 or done == total:
                print(f"  [argos] {done}/{total} unique strings translated", flush=True)
    return result


def translate_strings_opus(strings, batch_size=48):
    if not strings:
        return {}
    import torch
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    model_name = "Helsinki-NLP/opus-mt-en-hi"
    tokenizer = AutoTokenizer.from_pretrained(model_name)
    model = AutoModelForSeq2SeqLM.from_pretrained(model_name)
    model.eval()
    result = {}
    total = len(strings)
    ordered = sorted(strings, key=len)
    with torch.no_grad():
        for i in range(0, total, batch_size):
            batch = ordered[i : i + batch_size]
            enc = tokenizer(batch, return_tensors="pt", padding=True, truncation=True, max_length=256)
            gen = model.generate(**enc, max_new_tokens=256, num_beams=1)
            decoded = tokenizer.batch_decode(gen, skip_special_tokens=True)
            for src, dst in zip(batch, decoded):
                result[src] = str(dst or "").strip() or src
            done = min(total, i + len(batch))
            if done % 480 == 0 or done == total:
                print(f"  [opus] {done}/{total} unique strings translated", flush=True)
    return result


def load_ssc_ai_qbank(repo_dir):
    js_path = os.path.join(repo_dir, "data-ssc-ai-quiz.js")
    raw = open(js_path, encoding="utf-8").read()
    eq = raw.find("=")
    if eq < 0:
        raise RuntimeError("Invalid data-ssc-ai-quiz.js format")
    data = json.loads(raw[eq + 1 :].rstrip().rstrip(";"))
    return data.get("qbank", {})


def load_hi_cache(repo_dir):
    path = os.path.join(repo_dir, "data-hi-cache.json")
    if not os.path.exists(path):
        return {"version": 1, "updatedAt": 0, "items": {}}
    with open(path, encoding="utf-8") as f:
        obj = json.load(f)
    if not isinstance(obj, dict) or not isinstance(obj.get("items"), dict):
        return {"version": 1, "updatedAt": 0, "items": {}}
    return obj


def write_hi_cache_atomic(repo_dir, cache_obj):
    path = os.path.join(repo_dir, "data-hi-cache.json")
    fd, tmp_path = tempfile.mkstemp(prefix=".hi_cache_", suffix=".json", dir=repo_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cache_obj, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def seed_string_cache(qbank, cache_items):
    str_cache = {}
    for qid, rec in cache_items.items():
        q = qbank.get(qid)
        if not q or not isinstance(rec, dict):
            continue
        oh = rec.get("oh")
        if isinstance(oh, list) and len(oh) == len(q.get("o", [])):
            for oe, ohi in zip(q.get("o", []), oh):
                clean_e, _ = prep_text(oe, is_stem=False)
                if clean_e and ohi and not should_passthrough(clean_e, is_opt=True):
                    str_cache.setdefault(clean_e, str(ohi).strip())
    return str_cache


def main():
    ap = argparse.ArgumentParser(description="Translate data-ssc-ai-quiz.js questions into data-hi-cache.json")
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--engine", choices=["argos", "opus"], default="argos")
    ap.add_argument("--limit", type=int, default=0, help="Max pending questions to translate in this invocation (0 = all)")
    ap.add_argument("--save-every", type=int, default=1500, help="Save checkpoint every N questions")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--count-remaining", action="store_true")
    args = ap.parse_args()

    qbank = load_ssc_ai_qbank(args.repo_dir)
    hi_obj = load_hi_cache(args.repo_dir)
    items = hi_obj["items"]

    pending = [
        qid
        for qid, q in qbank.items()
        if not (isinstance(items.get(qid), dict) and items[qid].get("qh") and len(items[qid].get("oh", [])) == len(q.get("o", [])))
    ]

    if args.count_remaining:
        print(len(pending))
        return

    if not pending:
        print("All 16,915 questions already have Hindi translations in data-hi-cache.json.")
        return

    target_ids = pending[: args.limit] if args.limit > 0 else pending
    str_cache = seed_string_cache(qbank, items)
    print(
        f"Starting Hindi translation: {len(target_ids)}/{len(pending)} pending Qs "
        f"(total bank: {len(qbank)}, seeded opt cache: {len(str_cache)}, engine: {args.engine}, workers: {args.workers})",
        flush=True,
    )

    t0 = time.time()
    slice_sz = max(100, args.save_every)
    translated_total = 0

    for offset in range(0, len(target_ids), slice_sz):
        sub_ids = target_ids[offset : offset + slice_sz]
        needed_strings = []
        seen_needed = set()

        for qid in sub_ids:
            q = qbank[qid]
            stem_clean, tag = prep_text(q["q"], is_stem=True)
            if stem_clean and not should_passthrough(stem_clean, False) and not lookup_fast(stem_clean, tag):
                if stem_clean not in str_cache and stem_clean not in seen_needed:
                    seen_needed.add(stem_clean)
                    needed_strings.append(stem_clean)
            for opt in q["o"]:
                opt_clean, _ = prep_text(opt, is_stem=False)
                if opt_clean and not should_passthrough(opt_clean, True) and not lookup_fast(opt_clean):
                    if opt_clean not in str_cache and opt_clean not in seen_needed:
                        seen_needed.add(opt_clean)
                        needed_strings.append(opt_clean)

        print(f"Slice {offset + 1}-{offset + len(sub_ids)}/{len(target_ids)}: translating {len(needed_strings)} unique strings...", flush=True)
        if needed_strings:
            if args.engine == "opus":
                new_map = translate_strings_opus(needed_strings)
            else:
                new_map = translate_strings_argos(needed_strings, workers=args.workers)
            str_cache.update(new_map)

        for qid in sub_ids:
            q = qbank[qid]
            stem_clean, tag = prep_text(q["q"], is_stem=True)
            fast_q = lookup_fast(stem_clean, tag) if stem_clean else ""
            if fast_q is not None and stem_clean:
                qh = fast_q
            elif not stem_clean or should_passthrough(stem_clean, False):
                qh = q["q"]
            else:
                tr_q = str_cache.get(stem_clean, "").strip() or stem_clean
                qh = f"{tr_q} {tag}".strip() if tag else tr_q

            oh = []
            for opt in q["o"]:
                opt_clean, _ = prep_text(opt, is_stem=False)
                fast_o = lookup_fast(opt_clean) if opt_clean else ""
                if fast_o is not None and opt_clean:
                    oh.append(fast_o)
                elif not opt_clean or should_passthrough(opt_clean, True):
                    oh.append(opt)
                else:
                    oh.append(str_cache.get(opt_clean, "").strip() or opt)

            items[qid] = {"qh": qh, "oh": oh}
            translated_total += 1

        hi_obj["version"] = 1
        hi_obj["updatedAt"] = int(time.time() * 1000)
        write_hi_cache_atomic(args.repo_dir, hi_obj)
        print(
            f"Saved data-hi-cache.json: {len(items)}/{len(qbank)} total items "
            f"(+{translated_total} this run, {round(time.time() - t0, 1)}s elapsed)",
            flush=True,
        )


if __name__ == "__main__":
    main()
