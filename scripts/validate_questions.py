#!/usr/bin/env python3
"""Fail if any question in chunks/ is structurally broken.

Checks, per question: options is a non-empty list, the keyed answer index is an
in-range integer, the keyed option has text, no option is blank (unless it is an
image), and no two options are identical. Known, unfixable problems are listed in
scripts/known_data_issues.json (by qid) and are reported but do not fail the run.
"""
import html
import json
import os
import re
import sys

TAG = re.compile(r"<[^>]*>")


_DEC = json.JSONDecoder()


def read_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def load_examwise(path):
    """chunks/examwise/**: `window.X=[{...mock with qs...}];`"""
    s = read_text(path)
    start = s.index("=") + 1
    value, _ = _DEC.raw_decode(s[start:].lstrip())
    return value


def load_chapterwise(path):
    """chunks/chapterwise/**: `(function(){var q={"QID":{...},...};...})();`"""
    s = read_text(path)
    start = s.index("var q=") + len("var q=")
    value, _ = _DEC.raw_decode(s[start:].lstrip())
    return value


def plain(x):
    return re.sub(r"\s+", " ", TAG.sub("", str(x))).strip()


def has_img(x):
    return "<img" in str(x).lower()


def option_has_image(q, i):
    """Image options live in `oi` (parallel to `o`) or inline as <img> in the option text."""
    oi = q.get("oi")
    if isinstance(oi, list) and i < len(oi) and oi[i]:
        return True
    return has_img((q.get("o") or [""] * (i + 1))[i])


def symbol_only(text):
    """Figure-style options such as '&#9632;' have no letters/digits; repeats are intended there."""
    return not re.search(r"\w", html.unescape(text))


def check(q):
    o = q.get("o")
    if not isinstance(o, list) or not o:
        return "no options"
    a = q.get("a")
    if not isinstance(a, int) or isinstance(a, bool):
        return "answer index missing or not an integer (a=%r)" % (a,)
    if a < 0 or a >= len(o):
        return "answer index %d out of range for %d options" % (a, len(o))
    if not plain(o[a]) and not option_has_image(q, a):
        return "keyed answer option is empty"
    for i, x in enumerate(o):
        if not plain(x) and not option_has_image(q, i):
            return "option %d is empty" % (i + 1)
    norm = [plain(x) for i, x in enumerate(o) if plain(x) and not symbol_only(plain(x)) and not option_has_image(q, i)]
    if len(set(norm)) < len(norm):
        return "duplicate options"
    return None


def iter_questions(repo):
    """Yield (path, qid, question, parse_error)."""
    for kind, loader in (("examwise", load_examwise), ("chapterwise", load_chapterwise)):
        for root, _d, fns in os.walk(os.path.join(repo, "chunks", kind)):
            for fn in sorted(fns):
                if not fn.endswith(".js") or fn == "index.js":
                    continue
                path = os.path.join(root, fn)
                try:
                    data = loader(path)
                except Exception as e:  # noqa: BLE001
                    yield path, None, None, str(e)
                    continue
                if kind == "examwise":
                    for m in (data if isinstance(data, list) else [data]):
                        for q in (m.get("qs") or []) if isinstance(m, dict) else []:
                            if isinstance(q, dict) and "o" in q:
                                yield path, q.get("qid"), q, None
                else:
                    for qid, q in (data.items() if isinstance(data, dict) else []):
                        if isinstance(q, dict) and "o" in q:
                            yield path, qid, q, None


MAX_LINES = 40


def main():
    repo = sys.argv[1] if len(sys.argv) > 1 else "."
    known_path = os.path.join(repo, "scripts", "known_data_issues.json")
    known = {}
    if os.path.exists(known_path):
        known = {k: v for k, v in json.load(open(known_path, encoding="utf-8")).items() if not k.startswith("_")}
    errors, waived, total, seen_files = [], [], 0, set()
    for path, qid, q, perr in iter_questions(repo):
        seen_files.add(path)
        rel = os.path.relpath(path, repo)
        if perr:
            errors.append("%s: cannot parse (%s)" % (rel, perr))
            continue
        total += 1
        why = check(q)
        if why:
            (waived if qid in known else errors).append("%s  %s  %s" % (qid, rel, why))
    print("checked %d questions in %d files" % (total, len(seen_files)))
    for w in waived:
        print("  known issue (waived): " + w)
    for e in errors[:MAX_LINES]:
        print("  ERROR: " + e)
    if len(errors) > MAX_LINES:
        print("  ... and %d more" % (len(errors) - MAX_LINES))
    if errors:
        print("%d question(s) failed validation" % len(errors))
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
