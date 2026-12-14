#!/usr/bin/env python3
"""Apply data-overrides.json on top of freshly built chunks. Idempotent.

Runs after the build step and before validate_questions.py in sync-mmh-data.yml,
and whenever data-overrides.json changes (apply-overrides.yml).

Unknown qids warn, never fail. base_hash detects upstream changes; strict mode
raises, otherwise the override is still applied and the conflict is reported
for pipeline_events + a Telegram alert.
"""
import hashlib
import json
import pathlib
import sys

from sanitize_html import sanitize_patch

DECODER = json.JSONDecoder()


def question_hash(question):
    raw = json.dumps(question, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def parse_chunk(text):
    if 'window.' in text[:200] and '=' in text[:400]:
        kind = 'examwise'
        start = text.index('=') + 1
    elif 'var q=' in text[:200]:
        kind = 'chapterwise'
        start = text.index('var q=') + len('var q=')
    elif 'var d=' in text[:200]:
        kind = 'index'
        start = text.index('var d=') + len('var d=')
    else:
        raise ValueError('unrecognised chunk format')
    while start < len(text) and text[start].isspace():
        start += 1
    value, end = DECODER.raw_decode(text[start:])
    return kind, start, value, end


def render_chunk(kind, value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def apply(root, override_file, strict=False):
    root = pathlib.Path(root)
    if isinstance(override_file, (str, pathlib.Path)):
        items = json.loads(pathlib.Path(override_file).read_text(encoding='utf-8'))['items']
    else:
        items = override_file['items']

    applied_ids, hidden_ids, conflict_ids, seen = set(), set(), set(), set()
    warnings, files_changed = [], 0

    def check_hash(qid, question, item):
        base = item.get('base_hash')
        if base and question_hash(question) != base:
            if strict:
                raise Exception(f'conflict: {qid} changed upstream (base_hash mismatch)')
            conflict_ids.add(qid)
            warnings.append(f'conflict: {qid} upstream changed')

    for path in sorted((root / 'chunks').rglob('*.js')):
        text = path.read_text(encoding='utf-8')
        try:
            kind, start, value, end = parse_chunk(text)
        except (ValueError, json.JSONDecodeError):
            warnings.append(f'unparseable chunk: {path}')
            continue
        changed = False

        if kind == 'examwise':
            for mock in value if isinstance(value, list) else []:
                kept = []
                for question in mock.get('qs', []):
                    qid = question.get('qid')
                    if qid not in items:
                        kept.append(question)
                        continue
                    seen.add(qid)
                    item = items[qid]
                    if strict:
                        check_hash(qid, question, item)
                    if item.get('hide'):
                        hidden_ids.add(qid)
                        changed = True
                        continue
                    patch = sanitize_patch(item.get('set', {}))
                    if any(question.get(key) != field_value for key, field_value in patch.items()):
                        check_hash(qid, question, item)
                        for key, field_value in patch.items():
                            question[key] = field_value
                        applied_ids.add(qid)
                        changed = True
                    kept.append(question)
                mock['qs'] = kept
        elif kind == 'index':
            hidden_ids_now = {qid for qid, item in items.items() if item.get('hide')}
            removed = [0]

            def scrub(node):
                if isinstance(node, dict):
                    for key in list(node.keys()):
                        if key in hidden_ids_now:
                            del node[key]
                            seen.add(key)
                            removed[0] += 1
                        else:
                            scrub(node[key])
                elif isinstance(node, list):
                    for i, item_value in enumerate(list(node)):
                        if isinstance(item_value, str) and item_value in hidden_ids_now:
                            node.remove(item_value)
                            seen.add(item_value)
                            removed[0] += 1
                        else:
                            scrub(item_value)

            scrub(value)
            if isinstance(value, dict) and removed[0] and 'qCount' in value:
                value['qCount'] = max(0, int(value['qCount']) - removed[0])
            changed = removed[0] > 0
        elif isinstance(value, dict):
            for qid in list(value.keys()):
                if qid not in items:
                    continue
                seen.add(qid)
                item = items[qid]
                if strict:
                    check_hash(qid, value[qid], item)
                if item.get('hide'):
                    del value[qid]
                    hidden_ids.add(qid)
                    changed = True
                    continue
                patch = sanitize_patch(item.get('set', {}))
                if any(value[qid].get(key) != field_value for key, field_value in patch.items()):
                    check_hash(qid, value[qid], item)
                    for key, field_value in patch.items():
                        value[qid][key] = field_value
                    applied_ids.add(qid)
                    changed = True

        if changed:
            path.write_text(text[:start] + render_chunk(kind, value) + text[start + end:], encoding='utf-8')
            files_changed += 1

    for qid, item in items.items():
        # A hidden qid that is already absent from every chunk was applied earlier.
        if qid not in seen and item.get('hide'):
            seen.add(qid)
        elif qid not in seen:
            warnings.append(f'unknown qid: {qid}')

    return {
        'applied': len(applied_ids), 'conflicts': len(conflict_ids), 'hidden': len(hidden_ids),
        'warnings': warnings, 'files_changed': files_changed,
    }


def main(argv=None):
    argv = argv or sys.argv[1:]
    if len(argv) < 2:
        print('usage: apply_overrides.py REPO_DIR OVERRIDES_JSON [--strict]', file=sys.stderr)
        return 2
    result = apply(argv[0], argv[1], strict='--strict' in argv)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
