#!/usr/bin/env python3
"""Build admin-index.ndjson: one compact line per question for the admin search.

Run from the repo root after chunks are final. Upload the result to the private
Supabase Storage bucket 'admin-index' (CI step). The admin never downloads the
255 MB chunk tree; opening one question fetches only its own chunk.
"""
import json
import pathlib
import re
import sys

from apply_overrides import parse_chunk

TAG = re.compile(r'<[^>]*>')


def plain(value):
    return re.sub(r'\s+', ' ', TAG.sub(' ', str(value or ''))).strip()


def build(root):
    root = pathlib.Path(root)
    lines = []
    for path in sorted((root / 'chunks').rglob('*.js')):
        text = path.read_text(encoding='utf-8')
        try:
            kind, _, value, _ = parse_chunk(text)
        except (ValueError, json.JSONDecodeError):
            continue
        rel = str(path.relative_to(root))
        if kind == 'index':
            continue
        if kind == 'examwise':
            for mock in value if isinstance(value, list) else []:
                for question in mock.get('qs', []):
                    lines.append({
                        'qid': question.get('qid'), 'exam': mock.get('e') or mock.get('eid'),
                        'mock': mock.get('t') or mock.get('z'), 'topic': question.get('tp'),
                        'snippet': plain(question.get('q'))[:200], 'path': rel,
                        'flags': {'hidden': False, 'validator': False},
                    })
        elif isinstance(value, dict):
            parts = rel.split('/')
            topic = path.stem.replace('_', ' ')
            for qid, question in value.items():
                lines.append({
                    'qid': qid, 'exam': parts[2] if len(parts) > 2 else '', 'mock': path.stem,
                    'topic': question.get('tp') or topic,
                    'snippet': plain(question.get('q'))[:200], 'path': rel,
                    'flags': {'hidden': False, 'validator': False},
                })
    return lines


def main(argv=None):
    argv = argv or sys.argv[1:]
    if not argv:
        print('usage: build_search_index.py REPO_DIR [OUTPUT.ndjson]', file=sys.stderr)
        return 2
    lines = build(argv[0])
    output = '\n'.join(json.dumps(x, ensure_ascii=False) for x in lines) + '\n'
    if len(argv) > 1:
        pathlib.Path(argv[1]).write_text(output, encoding='utf-8')
    else:
        sys.stdout.write(output)
    print(f'# {len(lines)} questions, {len(output.encode("utf-8"))} bytes', file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
