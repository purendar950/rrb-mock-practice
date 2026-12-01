#!/usr/bin/env python3
"""Fetch Railway exam-wise (8 active exams) and chapter-wise (GK + Science)
question data from https://mockmatrixhub.in/ using authenticated Supabase JWT.

Raw API responses are cached under --cache-dir so interrupted runs resume cleanly.
"""
import argparse
import concurrent.futures
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PROXY_URL = "https://auth.mockmatrixhub.in"
API_URL = "https://api.mockmatrixhub.in/"
SITE_URL = "https://mockmatrixhub.in"
DATA_BASE = "https://data.mockmatrixhub.in/data/"
SUPABASE_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImR1cW1lanl5cHFna3JqbHBwbHJ6Iiwicm9sZSI6"
    "ImFub24iLCJpYXQiOjE3NzE2MDIyNTAsImV4cCI6MjA4NzE3ODI1MH0."
    "aAIITdr-BS-D-TJHY1fEkqgN4CRVwsyz90d2I9IrhVc"
)
UA = (
    "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)


class TokenManager:
    """Thread-safe Supabase JWT holder with automatic password re-login on 401."""

    def __init__(self, email: str, password: str):
        self.email = email
        self.password = password
        self._lock = threading.Lock()
        self._token = None
        self._expires_at = 0.0

    def login(self) -> str:
        with self._lock:
            return self._login_locked()

    def _login_locked(self) -> str:
        req = urllib.request.Request(
            f"{PROXY_URL}/auth/v1/token?grant_type=password",
            data=json.dumps({"email": self.email, "password": self.password}).encode(),
            headers={"Content-Type": "application/json", "apikey": SUPABASE_KEY, "User-Agent": UA},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self._token = payload["access_token"]
        self._expires_at = time.time() + int(payload.get("expires_in", 3600)) - 120
        return self._token

    def get(self, force_refresh: bool = False) -> str:
        with self._lock:
            if force_refresh or not self._token or time.time() >= self._expires_at:
                return self._login_locked()
            return self._token


def fetch_public_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_api_cached(
    tm: TokenManager,
    quiz_id: str,
    cache_path: str,
    section: str | None = None,
    retries: int = 4,
) -> tuple[str, dict | None, str | None]:
    if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                return ("cached", json.load(f), None)
        except json.JSONDecodeError:
            pass

    url = f"{API_URL}?id={urllib.parse.quote(quiz_id)}"
    if section:
        url += f"&section={urllib.parse.quote(section)}"

    last_err = None
    force = False
    for attempt in range(retries):
        token = tm.get(force_refresh=force)
        force = False
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Origin": SITE_URL,
                "Referer": f"{SITE_URL}/exams/test.html",
                "User-Agent": UA,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read().decode("utf-8")
                data = json.loads(raw)
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                tmp = f"{cache_path}.tmp.{threading.get_ident()}"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(raw)
                os.replace(tmp, cache_path)
                return ("fetched", data, None)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")[:200]
            last_err = f"HTTP {e.code}: {body}"
            if e.code == 401:
                force = True
            elif e.code in (402, 403, 404):
                return ("error", None, last_err)
        except Exception as e:
            last_err = str(e)
        time.sleep(min(8.0, 0.7 * (2 ** attempt)))
    return ("error", None, last_err)


def collect_exam_mocks(exam_filter: set[str] | None = None) -> list[dict]:
    rj = fetch_public_json(f"{SITE_URL}/data/exams/railway.json")
    mocks = []
    seen = set()
    for it in rj["items"]:
        eid = it["id"]
        if it.get("comingSoon") or eid == "rrb-sub":
            continue
        if exam_filter and eid not in exam_filter:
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
                        if not mid or mid in seen:
                            continue
                        seen.add(mid)
                        mocks.append({
                            "exam_id": eid,
                            "exam_title": it["title"],
                            "tier": tier,
                            "year": str(yr),
                            "category": cat_key,
                            "mock_id": mid,
                            "mock_title": m.get("title", mid),
                            "mock_type": m.get("type", "free"),
                            "release_date": m.get("releaseDate", ""),
                            "qs": m.get("qs"),
                            "time": m.get("time", ""),
                            "marks": m.get("marks"),
                        })
    return mocks


def collect_chapter_parts(subjects: tuple[str, ...]) -> list[dict]:
    items = []
    for yr in ("2025", "2024"):
        d = fetch_public_json(f"{DATA_BASE}rrb-sub-{yr}.json")
        default_cfg = d.get("config", {}).get("default", {})
        part_qs_default = int(default_cfg.get("partQs") or 25)
        yr_node = d.get(yr, {})
        for subj in subjects:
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
                        n_parts = len(parts)
                    else:
                        tq = int(sv.get("totalQs") or sv.get("qs") or 0)
                        pq = int(sv.get("partQs") or part_qs_default)
                        n_parts = max(1, (tq + pq - 1) // pq)
                    for idx in range(1, n_parts + 1):
                        part_name = f"PART-{idx}"
                        items.append({
                            "subject": subj,
                            "year": yr,
                            "group": group_name,
                            "subtopic": sub_name,
                            "quiz_id": qid,
                            "title": sv.get("title", qid),
                            "type": sv.get("type", "free"),
                            "catalog_total": int(sv.get("totalQs") or sv.get("qs") or 0),
                            "part": part_name,
                        })
    return items


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--cache-dir", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--subjects", default="Science", help="Comma-separated rrb-sub subjects to fetch (default: Science; GK can also be passed)")
    ap.add_argument("--exams", default="", help="Comma-separated exam IDs to fetch (default: all active)")
    ap.add_argument("--skip-exams", action="store_true")
    ap.add_argument("--skip-chapters", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.cache_dir, exist_ok=True)
    tm = TokenManager(args.email, args.password)
    tm.login()
    print("Authenticated OK.", flush=True)

    manifest = {"exam_mocks": [], "chapter_parts": [], "errors": []}

    if not args.skip_exams:
        exam_filter = {e.strip() for e in args.exams.split(",") if e.strip()} or None
        mocks = collect_exam_mocks(exam_filter)
        manifest["exam_mocks"] = mocks
        print(f"Exam-wise catalog: {len(mocks)} mocks across 8 active Railway exams.", flush=True)
        done = cached = errs = 0

        def work_mock(m):
            cpath = os.path.join(args.cache_dir, "mocks", f"{m['mock_id']}.json")
            status, _, err = fetch_api_cached(tm, m["mock_id"], cpath)
            return m, status, err

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            for m, status, err in ex.map(work_mock, mocks):
                done += 1
                if status == "cached":
                    cached += 1
                elif status == "error":
                    errs += 1
                    manifest["errors"].append({"kind": "mock", "id": m["mock_id"], "error": err})
                if done % 50 == 0 or done == len(mocks):
                    print(f"  Mocks: {done}/{len(mocks)} (cached={cached}, errors={errs})", flush=True)

    if not args.skip_chapters:
        subjects = tuple(s.strip() for s in args.subjects.split(",") if s.strip())
        parts = collect_chapter_parts(subjects)
        manifest["chapter_parts"] = parts
        print(f"Chapter-wise catalog ({','.join(subjects)}): {len(parts)} parts.", flush=True)
        done = cached = errs = 0

        def work_part(p):
            cpath = os.path.join(args.cache_dir, "chapters", f"{p['quiz_id']}__{p['part']}.json")
            status, _, err = fetch_api_cached(tm, p["quiz_id"], cpath, section=p["part"])
            return p, status, err

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            for p, status, err in ex.map(work_part, parts):
                done += 1
                if status == "cached":
                    cached += 1
                elif status == "error":
                    errs += 1
                    manifest["errors"].append({"kind": "chapter", "id": p["quiz_id"], "part": p["part"], "error": err})
                if done % 50 == 0 or done == len(parts):
                    print(f"  Chapters: {done}/{len(parts)} (cached={cached}, errors={errs})", flush=True)

    man_path = os.path.join(args.cache_dir, "manifest.json")
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"Saved manifest to {man_path}. Total errors: {len(manifest['errors'])}", flush=True)
    if manifest["errors"]:
        for e in manifest["errors"][:15]:
            print("  ERR:", e, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
