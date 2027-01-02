from concurrent.futures import ThreadPoolExecutor
import threading, time
import urllib.error, urllib.parse, urllib.request
from typing import Any, Dict, List, Literal, Optional
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from src.ddg_search import search_web
from src.local_llm import resolve_local_profile, resolve_web_backend, run_local_json
from src.rss_fetcher import fetch_feed, fetch_feed_with_status, resolve_yt_channel_id

_GOOGLE_SEM = threading.Semaphore(2)
_GOOGLE_HOSTS = ("youtube.com", "youtu.be", "news.google.com")


class CollectedEntry(BaseModel):
    title: str = Field(description="Headline or video title")
    url: str = Field(description="Direct URL to article or video")
    summary: str = Field(description="Concise 2-sentence summary in target language")
    content_type: Literal["video_report", "deep_analysis", "youtube_video", "youtube_short", "sports_update", "podcast", "short_news", "interview", "opinion", "explainer", "live_stream", "newsletter"] = Field(default="short_news")


class CollectedBatch(BaseModel):
    items: List[CollectedEntry]


def _build_item(cat: dict, src: dict, title: str, url: str, summary: str, published_at: str, content_type: str, engine_used: str) -> Dict[str, Any]:
    return {
        "category": cat["name"],
        "cat_type": cat.get("type", "general"),
        "max_age_hours": cat.get("max_age_hours"),
        "cat_max_items": cat.get("max_items"),
        "cat_max_per_source": cat.get("max_per_source"),
        "src_lang": src.get("lang", "hu"),
        "exclude_url_parts": cat.get("exclude_url_parts") or [],
        "exclude_keywords": cat.get("exclude_keywords") or [],
        "exclude_patterns": cat.get("exclude_patterns") or [],
        "source_label": src["label"],
        "title": title,
        "url": url,
        "summary": summary,
        "published_at": published_at,
        "content_type": content_type,
        "affinity": float(src.get("affinity", 1.0)),
        "engine_used": engine_used,
    }


def verify_url_reachable(url: str) -> Optional[str]:
    if not url or not url.startswith("http"):
        return None
    p = urllib.parse.urlsplit(url.strip())
    safe = urllib.parse.urlunsplit((
        p.scheme, p.netloc,
        urllib.parse.quote(p.path, safe="/:@!$&()*+,;=-._~%"),
        urllib.parse.quote(p.query, safe="=&?/:@!$()*+,;=-._~%"),
        p.fragment,
    ))
    req = urllib.request.Request(safe, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"})
    try:
        with urllib.request.urlopen(req, timeout=7) as r:
            if r.status >= 400:
                return None
            fu = r.geturl()
            return None if "vertexaisearch.cloud.google.com" in fu else fu
    except urllib.error.HTTPError as e:
        fu = str(getattr(e, "url", "") or safe)
        return fu if (e.code == 403 and "vertexaisearch.cloud.google.com" not in fu) else None
    except Exception:
        return None


def _grounding_urls(resp: Any) -> List[str]:
    out = []
    for c in getattr(resp, "candidates", None) or []:
        gm = getattr(c, "grounding_metadata", None)
        for ch in getattr(gm, "grounding_chunks", None) or []:
            u = getattr(getattr(ch, "web", None), "uri", None)
            if u and str(u).startswith("http") and u not in out:
                out.append(str(u))
    return out


def _fetch_throttled(url: str, limit: int, attempts: int = 2, backoff_sec: float = 0.9) -> tuple[List[Dict[str, Any]], str]:
    host = urllib.parse.urlsplit(url).netloc.lower()
    if any(h in host for h in _GOOGLE_HOSTS):
        with _GOOGLE_SEM:
            time.sleep(0.25)
            return fetch_feed_with_status(url, limit=limit, attempts=attempts, backoff_sec=backoff_sec)
    return fetch_feed_with_status(url, limit=limit, attempts=attempts, backoff_sec=backoff_sec)


def collect_via_feed_with_status(cat: dict, src: dict, limit: int, attempts: int = 2, backoff_sec: float = 0.9) -> tuple[List[Dict[str, Any]], str]:
    feed_url = src.get("rss_url")
    pl_id = src.get("youtube_playlist_id")
    yt_id = src.get("youtube_channel_id")
    if not yt_id and not pl_id and src.get("youtube_handle"):
        yt_id = resolve_yt_channel_id(src["youtube_handle"])
    kws = [k.lower() for k in (src.get("include_keywords") or [])]
    fetch_lim = max(limit * 4, 15) if kws else limit
    rows, tag, err = [], "rss_feed", ""
    if pl_id:
        rows, err = _fetch_throttled(f"https://www.youtube.com/feeds/videos.xml?playlist_id={pl_id}", limit=fetch_lim, attempts=attempts, backoff_sec=backoff_sec)
        tag = "youtube_shorts_atom"
    if not rows and yt_id:
        rows, err = _fetch_throttled(f"https://www.youtube.com/feeds/videos.xml?channel_id={yt_id}", limit=fetch_lim, attempts=attempts, backoff_sec=backoff_sec)
        tag = "youtube_atom"
    if not rows and feed_url:
        rows, err = _fetch_throttled(feed_url, limit=fetch_lim, attempts=attempts, backoff_sec=backoff_sec)
        tag = "rss_feed"
    if not rows and not err:
        err = "nincs érvényes feed-URL/csatorna-ID"
    if kws and rows:
        rows = [r for r in rows if any(k in (r["title"] + " " + r["summary"]).lower() for k in kws)][:limit]
    else:
        rows = rows[:limit]
    pref = src.get("preferred_format", "short_news")
    items = [_build_item(cat, src, r["title"], r["url"], r["summary"], r.get("published_at", ""), pref, tag) for r in rows]
    return items, ("" if items else (err or "üres feed (0 egyezés)"))


def collect_via_feed(cat: dict, src: dict, limit: int) -> List[Dict[str, Any]]:
    return collect_via_feed_with_status(cat, src, limit)[0]


def collect_via_gemini(client: genai.Client, model_id: str, cat: dict, src: dict, lang: str, limit: int) -> List[Dict[str, Any]]:
    pref = src.get("preferred_format", "short_news")
    prompt = f"Find up to {limit} latest news items for Category: {cat['name']} | Source: {src['label']} | Query: {src['query']}. Write title and 2-sentence summary in '{lang}'. Use exact URLs from Google Search."
    resp = client.models.generate_content(
        model=model_id,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[{"google_search": {}}],
            response_mime_type="application/json",
            response_schema=CollectedBatch,
            temperature=0.2,
        ),
    )
    parsed = CollectedBatch.model_validate_json(resp.text)
    g_urls = _grounding_urls(resp)
    res = []
    for i, e in enumerate(parsed.items[:limit]):
        cands = [e.url] + ([g_urls[i]] if i < len(g_urls) else [])
        vu = next((verify_url_reachable(u) for u in cands if u), None)
        if vu:
            res.append(_build_item(cat, src, e.title.strip(), vu, e.summary.strip(), "", e.content_type or pref, f"adc({model_id})"))
    return res


def collect_via_local(local_cfg: dict, search_cfg: dict, cat: dict, src: dict, lang: str, limit: int) -> List[Dict[str, Any]]:
    model = local_cfg.get("model_override") or local_cfg.get("model", "my-own-algorithm")
    prof = resolve_local_profile(model, local_cfg, search_cfg)
    backend = resolve_web_backend(search_cfg)
    pref = src.get("preferred_format", "short_news")
    hits = search_web(query=src["query"], region=search_cfg.get("region", "hu-hu"), max_results=int(prof["max_results"]))
    if not hits:
        return []
    snips = "\n".join(f"- {h['title'][:110]} | URL: {h['href'][:220]} | {h['body'][:180]}" for h in hits)
    prompt = f"Source: {src['label']} | Language: {lang} | Prefer: {pref}\nSnippets:\n{snips}\nReturn JSON: {{\"items\": [{{\"title\": \"...\", \"url\": \"exact URL\", \"summary\": \"2-sentence summary in {lang}\", \"content_type\": \"{pref}\"}}]}}"
    try:
        d = run_local_json(local_cfg, search_cfg, prompt)
        raw = d.get("items", []) if isinstance(d, dict) else []
    except Exception:
        raw = [{"title": h["title"], "url": h["href"], "summary": h["body"][:200], "content_type": pref} for h in hits[:limit]]
    res = []
    for it in raw[:limit]:
        u = verify_url_reachable(str(it.get("url") or ""))
        if u:
            res.append(_build_item(cat, src, str(it.get("title") or "").strip(), u, str(it.get("summary") or "").strip(), "", str(it.get("content_type") or pref), f"local({model}/{prof['profile_name']})+{backend}"))
    return res


def run_collector_agent(client: Optional[genai.Client], engine: str, fallback: bool, model_id: str, local_cfg: dict, search_cfg: dict, categories: List[dict], lang: str, max_per_cat: int, warnings_out: Optional[List[Dict[str, str]]] = None) -> List[Dict[str, Any]]:
    feed_jobs, ai_jobs, cat_map = [], [], {}
    for cat in categories:
        cname = cat["name"]
        cat_map[cname] = []
        n_src = max(len(cat.get("sources", [])), 1)
        per_src = max(2, (max_per_cat + n_src - 1) // n_src)
        for src in cat.get("sources", []):
            lim = 25 if cat.get("type") == "international" else (12 if cat.get("type") == "sports" else (10 if cat.get("type") == "domestic" else (5 if cat.get("type") == "podcast" else 8 if cat.get("type") == "youtube" else max(per_src, 6))))
            if src.get("rss_url") or src.get("youtube_playlist_id") or src.get("youtube_channel_id") or src.get("youtube_handle"):
                feed_jobs.append((cat, src, lim))
            else:
                ai_jobs.append((cat, src, lim))

    failed_jobs = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [(cat, src, lim, ex.submit(collect_via_feed_with_status, cat, src, lim)) for cat, src, lim in feed_jobs]
        for cat, src, lim, fut in futs:
            cn, sl = cat["name"], src["label"]
            try:
                rows, err = fut.result()
            except Exception as exc:
                rows, err = [], f"{type(exc).__name__}: {str(exc)[:60]}"
            if rows:
                eng = rows[0]["engine_used"]
                print(f"  [Agent 1: Collector] {cn} -> {sl} ({eng}: {len(rows)} items)")
                cat_map[cn].extend(rows)
            else:
                failed_jobs.append((cat, src, lim, err))

    if failed_jobs:
        print(f"  [Agent 1: Collector] [RETRY] {len(failed_jobs)} feed újrapróbálása (2.5s várakozás után, szekvenciálisan)...")
        time.sleep(6.0)
        t0 = time.monotonic()
        for cat, src, lim, prev_err in failed_jobs:
            cn, sl = cat["name"], src["label"]
            if time.monotonic() - t0 > 150:
                print(f"  [Agent 1: Collector] [FIGYELEM] Üres vagy elérhetetlen feed: {sl} ({prev_err}; retry-limit)")
                if warnings_out is not None:
                    warnings_out.append({"category": cn, "cat_type": cat.get("type", ""), "source": sl, "reason": prev_err})
                continue
            time.sleep(0.4)
            try:
                rows, err = collect_via_feed_with_status(cat, src, lim, attempts=2, backoff_sec=2.0)
            except Exception as exc:
                rows, err = [], f"{type(exc).__name__}: {str(exc)[:60]}"
            if rows:
                eng = rows[0]["engine_used"]
                print(f"  [Agent 1: Collector] [RETRY-OK] {cn} -> {sl} ({eng}: {len(rows)} items)")
                cat_map[cn].extend(rows)
            else:
                reason = err or prev_err or "ismeretlen hiba"
                print(f"  [Agent 1: Collector] [FIGYELEM] Üres vagy elérhetetlen feed: {sl} ({reason})")
                if warnings_out is not None:
                    warnings_out.append({"category": cn, "cat_type": cat.get("type", ""), "source": sl, "reason": reason})

    for cat, src, lim in ai_jobs:
        print(f"  [Agent 1: Collector] {cat['name']} -> {src['label']} ({engine})...")
        items = []
        if engine == "gemini":
            try:
                if client is None:
                    raise RuntimeError("ADC client unavailable")
                items = collect_via_gemini(client, model_id, cat, src, lang, lim)
            except Exception as exc:
                print(f"    [WARNING] ADC error ({exc})")
                if fallback:
                    print("    [FALLBACK] Switching to local collector...")
                    items = collect_via_local(local_cfg, search_cfg, cat, src, lang, lim)
        else:
            try:
                items = collect_via_local(local_cfg, search_cfg, cat, src, lang, lim)
            except Exception as exc:
                print(f"    [WARNING] Local error ({exc})")
                if fallback and client is not None:
                    print("    [FALLBACK] Switching to ADC collector...")
                    items = collect_via_gemini(client, model_id, cat, src, lang, lim)
        cat_map[cat["name"]].extend(items)

    out = []
    for cat in categories:
        out.extend(cat_map[cat["name"]])
    return out
