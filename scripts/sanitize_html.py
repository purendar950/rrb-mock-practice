#!/usr/bin/env python3
"""Python twin of js/sanitize.js and supabase/functions/_shared/sanitize.js.
Keep the three allow-lists identical. Used by apply_overrides.py on every build."""
import html
import re
import json

ALLOWED_TAGS = {'p','br','b','i','u','sub','sup','strong','em','span','img','table','tr','td','th','ul','ol','li'}
VOID_TAGS = {'br','img'}
HOSTS = {'cdn.testbook.com','i.imgur.com','imgur.com','i.postimg.cc'}
FIELDS = {'q','qh','o','oh','a','s','sh','tp','oi','qi'}
ATTR = re.compile(r'([\w:-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'=<>`]+))')
TAG = re.compile(r'<\s*(/?)\s*([a-zA-Z][\w-]*)([^>]*?)/?>')
DANGEROUS = re.compile(r'<\s*(script|style|iframe|object|embed|svg|math)\b[^>]*>[\s\S]*?<\s*/\s*\1\s*>', re.I)
DANGEROUS_OPEN = re.compile(r'<\s*(script|style|iframe|object|embed|svg|math)\b[^>]*/?>', re.I)
STYLE_VALUES = {
    'text-align': re.compile(r'^(left|center|right|justify)$', re.I),
    'height': re.compile(r'^\d{1,4}(\.\d+)?(px|em|rem|%)$', re.I),
    'max-width': re.compile(r'^\d{1,4}(\.\d+)?(px|em|rem|%)$', re.I),
}


def safe_style(value):
    out = []
    for part in str(value).split(';'):
        if ':' not in part:
            continue
        prop, val = part.split(':', 1)
        prop, val = prop.strip().lower(), val.strip()
        if prop in STYLE_VALUES and STYLE_VALUES[prop].match(val):
            out.append(f'{prop}:{val}')
        elif prop == 'height' and val == 'auto':
            out.append('height:auto')
    return ';'.join(out)


def _attrs(raw, tag):
    kept = []
    for m in ATTR.finditer(raw or ''):
        name = (m.group(1) or '').lower()
        value = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else (m.group(4) or ''))
        if name.startswith('on') or name in {'href', 'srcdoc', 'formaction'}:
            continue
        if tag == 'img' and name == 'src':
            if not value.lower().startswith('https://'):
                continue
            host = value.split('/')[2].split(':')[0].lower() if len(value.split('/')) > 2 else ''
            if not any(host == h or host.endswith('.' + h) for h in HOSTS):
                continue
            kept.append('src="' + html.escape(value, quote=True) + '"')
        elif name == 'style':
            style = safe_style(value)
            if style:
                kept.append('style="' + html.escape(style, quote=True) + '"')
    return kept


def sanitize_html(value):
    text = '' if value is None else str(value)
    text = re.sub(r'<!--[\s\S]*?-->', '', text)
    text = DANGEROUS.sub('', text)
    text = DANGEROUS_OPEN.sub('', text)

    def repl(match):
        slash, raw_tag, raw_attrs = match.group(1), match.group(2), match.group(3)
        tag = raw_tag.lower()
        if tag not in ALLOWED_TAGS:
            return ''
        if slash:
            return '' if tag in VOID_TAGS else f'</{tag}>'
        attrs = _attrs(raw_attrs, tag)
        if tag == 'img' and not any(a.startswith('src=') for a in attrs):
            return ''
        return f'<{tag}{" " + " ".join(attrs) if attrs else ""}>'

    return TAG.sub(repl, text)


def sanitize_patch(patch):
    out = {}
    for key, value in (patch or {}).items():
        if key not in FIELDS:
            continue
        if isinstance(value, list):
            out[key] = [sanitize_html(v) if isinstance(v, str) else v for v in value]
        elif isinstance(value, str):
            out[key] = sanitize_html(value)
        else:
            out[key] = value
    return out


if __name__ == '__main__':
    import sys
    print(sanitize_html(sys.argv[1] if len(sys.argv) > 1 else ''))
