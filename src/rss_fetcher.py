import email.utils, html, json, re, time, urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
import yaml

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Cookie": "SOCS=CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg",
    "Accept-Language": "hu-HU,hu;q=0.9,en;q=0.8",
}
_CACHE_PATH = Path("data/yt_channel_cache.json")
_GENERIC_STOP_MARKERS = [
    "Iratkozz fel", "Támogass minket", "Legyél rendszeres támogató", "Kövess minket",
    "Itt is megtalálsz", "Weboldal:", "Facebook:", "Instagram:", "Hallgasd meg élőben",
    "Támogasd a munkánk", "Írj nekünk!", "Bizalmas információ", "Csak tőled függ",
    "támogatás:", "Kövess minket a közösségi", "Hírek, cikkek:", "Hírlevelek:",
    "E-mail:", "Műsorvezető:", "Nézd meg a teljes adást", "Nézd meg a teljes filmet",
    "Fejezetek:", "Csatlakozz te is", "Zene:", "Szöveg:", "Szerző:", "Ne feledd!",
    "Lapozz a ", "Keresd az újságárusoknál", "Pénzadomány a ", "Ha nem akartok lemaradni",
    "Még több befektetéssel", "---", "___",
]
_CUSTOM_STOP_MARKERS: List[str] = []
_CUSTOM_PREFIX_PROMO: List[str] = []


def configure_rss_fetcher(cfg: Dict[str, Any] | None) -> None:
    global _CUSTOM_STOP_MARKERS, _CUSTOM_PREFIX_PROMO
    st = (cfg or {}).get("settings") or {}
    _CUSTOM_STOP_MARKERS = [str(x) for x in (st.get("promo_stop_markers") or []) if x]
    _CUSTOM_PREFIX_PROMO = [str(x) for x in (st.get("promo_prefix_patterns") or []) if x]


def _load_cache() -> Dict[str, str]:
    try:
        return json.loads(_CACHE_PATH.read_text(encoding="utf-8")) if _CACHE_PATH.exists() else {}
    except Exception:
        return {}


def _save_cache(data: Dict[str, str]) -> None:
    try:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def strip_promo_sallang(s: str) -> str:
    t = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    for rx in _CUSTOM_PREFIX_PROMO:
        t = re.sub(rx, "", t.strip(), flags=re.IGNORECASE | re.DOTALL)
    for marker in _GENERIC_STOP_MARKERS + _CUSTOM_STOP_MARKERS:
        idx = t.find(marker)
        if idx != -1:
            t = t[:idx]
    t = re.sub(r"https?://\S+|www\.\S+|bit\.ly/\S+", "", t)
    t = re.sub(r"(?:\b\d{1,2}:\d{2}:\d{2}\b|\b00:\d{2}\b).*$", "", t)
    t = re.sub(r"#\w+", "", t)
    t = re.sub(r"[^\w\s.,!?;:()„”\"\x27–\-%€$£/+]", "", t)
    t = re.sub(r"\s*The post .*? first appeared on .*?\.\s*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) >= 25 else ""


def _clean(s: str, max_len: int = 420) -> str:
    t = strip_promo_sallang(s)
    if len(t) <= max_len:
        return t
    cut = t[:max_len]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if end >= max_len // 2:
        return cut[:end + 1].strip()
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > 0 else cut).rstrip(" ,;:-") + "..."


def _parse_dt(raw: str) -> str:
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        return email.utils.parsedate_to_datetime(raw.strip()).astimezone(timezone.utc).isoformat()
    except Exception:
        return ""


def resolve_yt_channel_id(handle: str) -> Optional[str]:
    h = handle.strip().lstrip("/")
    cache = _load_cache()
    if h in cache:
        return cache[h]
    url = h if h.startswith("http") else f"https://www.youtube.com/{urllib.parse.quote(h, safe='@/:._-')}"
    try:
        req = urllib.request.Request(url, headers=_HEADERS)
        with urllib.request.urlopen(req, timeout=10) as r:
            body = r.read().decode("utf-8", errors="ignore")
        m = (
            re.search(r'rel="canonical"[^>]+href="https://www\.youtube\.com/channel/(UC[\w-]{20,})"', body)
            or re.search(r'"externalId":"(UC[\w-]{20,})"', body)
            or re.search(r'"browseId":"(UC[\w-]{20,})"', body)
            or re.search(r'"channelId":"(UC[\w-]{20,})"', body)
            or re.search(r"channel/(UC[\w-]{20,})", body)
        )
        if m:
            cache[h] = m.group(1)
            _save_cache(cache)
            return m.group(1)
    except Exception:
        return None
    return None


def fetch_feed_with_status(url: str, limit: int = 6, attempts: int = 2, backoff_sec: float = 0.9) -> tuple[List[Dict[str, Any]], str]:
    root, last_err = None, ""
    for attempt in range(max(1, attempts)):
        wait_s = min(backoff_sec * (2 ** attempt), 6.0)
        try:
            req = urllib.request.Request(url, headers=_HEADERS)
            with urllib.request.urlopen(req, timeout=12) as r:
                data = r.read()
            try:
                root = ET.fromstring(data)
                if root.tag.rsplit("}", 1)[-1].lower() == "html":
                    last_err = "XML helyett HTML (consent/rate-limit)"
                    root = None
                else:
                    last_err = ""
                    break
            except ET.ParseError as pe:
                head = data[:300].decode("utf-8", "ignore").lower()
                if any(m in head for m in ("<html", "consent", "unusual traffic", "/sorry/")):
                    last_err = "XML helyett HTML (consent/rate-limit)"
                else:
                    last_err = f"XML hiba: {str(pe)[:60]}"
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            ra = (e.headers.get("Retry-After") or "").strip() if getattr(e, "headers", None) else ""
            if ra.isdigit():
                wait_s = min(float(ra), 8.0)
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {str(exc)[:60]}"
        if attempt + 1 < attempts:
            time.sleep(wait_s)
    if root is None:
        return [], last_err or "ismeretlen hiba"
    out: List[Dict[str, Any]] = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower()
        if tag not in ("item", "entry"):
            continue
        title, link, enc_link, desc, pub = "", "", "", "", ""
        for ch in list(el):
            ct = ch.tag.rsplit("}", 1)[-1].lower()
            if ct == "title" and not title:
                title = (ch.text or "").strip()
            elif ct == "link" and not link:
                link = (ch.attrib.get("href") or ch.text or "").strip()
            elif ct == "enclosure" and not enc_link:
                et = (ch.attrib.get("type") or "").lower()
                eu = (ch.attrib.get("url") or "").strip()
                if eu and not et.startswith("image/") and not eu.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
                    enc_link = eu
            elif ct in ("description", "summary", "encoded") and not desc:
                desc = (ch.text or "").strip()
            elif ct == "group" and not desc:
                for gch in list(ch):
                    if gch.tag.rsplit("}", 1)[-1].lower() == "description" and gch.text:
                        desc = gch.text.strip()
                        break
            elif ct in ("pubdate", "published", "updated", "date") and not pub:
                pub = _parse_dt(ch.text or "")
        link = link or enc_link
        if title and link.startswith("http"):
            clean_title = re.sub(r"\s+#\S+", "", html.unescape(re.sub(r"<[^>]+>", " ", title)))
            clean_title = re.sub(r"[-_–—]{3,}", " ", clean_title)
            clean_title = re.sub(r"\s+", " ", clean_title).strip()[:160]
            out.append({"title": clean_title, "url": link, "summary": _clean(desc, 420), "published_at": pub})
            if len(out) >= limit:
                break
    return out, ("" if out else "üres feed (0 tétel)")


def fetch_feed(url: str, limit: int = 6) -> List[Dict[str, Any]]:
    return fetch_feed_with_status(url, limit=limit)[0]

def verify_article_url(url: str) -> str:
    try:
        req = urllib.request.Request(url, headers=_HEADERS, method="HEAD")
        with urllib.request.urlopen(req, timeout=6) as r:
            return f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}" if e.code in (301, 302, 403, 405) else f"HIBA {e.code}"
    except Exception:
        return "TIMEOUT"


def check_source(src: Dict[str, Any]) -> tuple[bool, str, int, str, str]:
    pl_id, yt_id, rss_u = src.get("youtube_playlist_id"), src.get("youtube_channel_id"), src.get("rss_url")
    if not yt_id and not pl_id and src.get("youtube_handle"):
        yt_id = resolve_yt_channel_id(src["youtube_handle"])
        if not yt_id:
            return False, f"https://www.youtube.com/{src['youtube_handle']}", 0, "", "Nem sikerült feloldani a YouTube @handle azonosítót"
    if pl_id:
        u = f"https://www.youtube.com/feeds/videos.xml?playlist_id={pl_id}"
        rows = fetch_feed(u, limit=3)
        if rows:
            return True, u, len(rows), rows[0]["url"], ""
    if yt_id:
        u = f"https://www.youtube.com/feeds/videos.xml?channel_id={yt_id}"
        rows = fetch_feed(u, limit=3)
        if rows:
            return True, u, len(rows), rows[0]["url"], ""
        return False, u, 0, "", "Üres vagy elérhetetlen YouTube Atom feed"
    if rss_u:
        rows = fetch_feed(rss_u, limit=3)
        if rows:
            return True, rss_u, len(rows), rows[0]["url"], ""
        return False, rss_u, 0, "", "Üres vagy elérhetetlen RSS feed"
    return False, "-", 0, "", "Nincs megadva RSS vagy YouTube forrás"


def _detect_tv_league(row_upper: str, leagues: List[Dict[str, Any]]) -> str:
    for lg in leagues:
        inc = [str(x).upper() for x in (lg.get("include_any") or [])]
        exc = [str(x).upper() for x in (lg.get("exclude_any") or [])]
        if inc and any(i in row_upper for i in inc) and not any(e in row_upper for e in exc):
            return str(lg.get("name") or lg.get("code") or "")
    return ""


def _fetch_tv_map(dates_hu: set[str], tv_cfg: Dict[str, Any]) -> List[Dict[str, str]]:
    url = str(tv_cfg.get("tv_map_url") or "").strip()
    leagues = tv_cfg.get("leagues") or []
    strip_rx = str(tv_cfg.get("tv_strip_regex") or "").strip()
    if not (url and leagues):
        return []
    try:
        req = urllib.request.Request(url, headers=_HEADERS)
        with urllib.request.urlopen(req, timeout=10) as r:
            page = r.read().decode("utf-8", errors="ignore")
    except Exception:
        return []
    out: List[Dict[str, str]] = []
    cur_date = ""
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, flags=re.I | re.S):
        cells = [
            re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.I | re.S)
        ]
        row_txt = " ".join(cells)
        dm = re.search(r"(20\d{2}\.\d{2}\.\d{2})", row_txt)
        if dm:
            cur_date = dm.group(1)
            continue
        lg = _detect_tv_league(row_txt.upper(), leagues)
        if cur_date in dates_hu and lg and len(cells) >= 3:
            tm = cells[0].replace(".", ":")
            ch = cells[1].strip()
            match_raw = re.split(strip_rx, cells[2], flags=re.I)[0].strip(" ,-|") if strip_rx else cells[2].strip(" ,-|")
            if match_raw:
                out.append({"date": cur_date, "time": tm, "channel": ch, "league": lg, "match": match_raw})
    return out


def _match_tv_channel(match_name: str, date_hu: str, tv_rows: List[Dict[str, str]], aliases: Dict[str, str]) -> str:
    m_low = match_name.lower()
    for k, v in aliases.items():
        m_low = m_low.replace(str(k).lower(), str(v).lower())
    toks = {
        w for w in re.findall(r"[a-z]{4,}", m_low)
        if w not in {"united", "city", "town", "athletic", "albion", "hotspur", "wanderers", "rovers", "real", "club", "calcio", "sport"}
    }
    for r in tv_rows:
        if r["date"] != date_hu:
            continue
        rt = r["match"].lower()
        hits = sum(1 for t in toks if t in rt)
        if hits >= 2 or (len(toks) == 1 and hits == 1):
            return r["channel"]
    return ""


def _strip_html_noise(page: str) -> str:
    return re.sub(r"<(script|style|noscript|svg|template)\b[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)


def _match_fixture_label(text: str, sport_rx, nat_rx, indiv_sport_rx, indiv_rx, team_lbl: str, indiv_lbl: str) -> str:
    if sport_rx and nat_rx and sport_rx.search(text) and nat_rx.search(text):
        return team_lbl
    if indiv_sport_rx and indiv_rx and indiv_sport_rx.search(text) and indiv_rx.search(text):
        return indiv_lbl
    return ""


def _fetch_national_team_fixtures(now: datetime, nat_cfg: Dict[str, Any]) -> List[Dict[str, str]]:
    if not nat_cfg:
        return []
    rss_url = str(nat_cfg.get("rss_url") or "").strip()
    sched_url = str(nat_cfg.get("schedule_url") or "").strip()
    title_kw = str(nat_cfg.get("rss_title_keyword") or "").lower()
    max_age_h = float(nat_cfg.get("rss_max_age_hours", 20))
    tv_label = str(nat_cfg.get("schedule_tv_label") or "TV")
    team_lbl = str(nat_cfg.get("team_league_label") or nat_cfg.get("league_label") or "Csapat")
    indiv_lbl = str(nat_cfg.get("individual_league_label") or "Egyéni")
    require_tv = bool(nat_cfg.get("require_tv_channel", False))
    rss_src_lbl = str(nat_cfg.get("rss_source_label") or "")
    sched_src_lbl = str(nat_cfg.get("schedule_source_label") or "")
    skip_terms = [str(x).lower() for x in (nat_cfg.get("skip_terms") or [])]
    footer_terms = tuple(str(x).lower() for x in (nat_cfg.get("footer_stop_terms") or []))
    sub_prefixes = tuple(str(x).lower() for x in (nat_cfg.get("subheading_prefixes") or []))
    c = lambda k: re.compile(str(nat_cfg[k]), re.I) if nat_cfg.get(k) else None
    youth_rx, sport_rx, nat_rx = c("youth_exclude_regex"), c("sport_filter_regex"), c("team_filter_regex")
    indiv_sport_rx, indiv_rx, ctx_rx = c("individual_sport_filter_regex"), c("individual_filter_regex"), c("context_keywords_regex")
    if not ((sport_rx and nat_rx) or (indiv_sport_rx and indiv_rx)):
        return []
    out: List[Dict[str, str]] = []
    seen_keys: set[str] = set()
    if rss_url:
        try:
            for r in fetch_feed(rss_url, limit=35):
                if title_kw and title_kw not in r["title"].lower():
                    continue
                pub_raw = r.get("published_at") or ""
                if pub_raw and (datetime.now(timezone.utc) - datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))).total_seconds() / 3600.0 > max_age_h:
                    continue
                src_u = r["url"]
                src_l = rss_src_lbl or urllib.parse.urlsplit(src_u).netloc
                page = _strip_html_noise(urllib.request.urlopen(urllib.request.Request(src_u, headers=_HEADERS), timeout=10).read().decode("utf-8", errors="ignore"))
                plain = re.sub(r"<[^>]+>", " ", html.unescape(re.sub(r"<(?:br|p|/p|li|/li|div|/div|h\d|/h\d)[^>]*>", "\n", page, flags=re.I)))
                cur_sport, cur_context = "", ""
                sport_youth, ctx_youth = False, False
                for ln in plain.splitlines():
                    line = re.sub(r"\s+", " ", ln).strip()
                    if len(line) < 3 or len(line) > 220:
                        continue
                    ll = line.lower()
                    if footer_terms and any(ft in ll for ft in footer_terms):
                        cur_sport, cur_context = "", ""
                        sport_youth, ctx_youth = False, False
                        continue
                    if not re.search(r"\b\d{1,2}[:.]\d{2}\b", line):
                        ch = line.strip(" :-–—•")
                        if 3 <= len(ch) <= 80 and ch == ch.upper() and re.search(r"[A-ZÁÉÍÓÖŐÚÜŰ]{3,}", ch):
                            if (sport_rx and sport_rx.search(ch)) or (indiv_sport_rx and indiv_sport_rx.search(ch)):
                                cur_sport = ch.capitalize() if len(ch.split()) == 1 else ch
                                cur_context, ctx_youth = "", False
                                sport_youth = bool(youth_rx and youth_rx.search(ch))
                            elif cur_sport and ((sub_prefixes and ch.lower().startswith(sub_prefixes)) or (ctx_rx and ctx_rx.search(ch))):
                                cur_context = ch
                                ctx_youth = bool(youth_rx and youth_rx.search(ch))
                            else:
                                cur_sport, cur_context = "", ""
                                sport_youth, ctx_youth = False, False
                        elif cur_sport and 3 <= len(line) <= 95 and not line.endswith((".", "!", "?")):
                            cur_context = line
                            ctx_youth = bool(youth_rx and youth_rx.search(line))
                        continue
                    ck = " ".join(p for p in (cur_sport, cur_context, line) if p)
                    if sport_youth or ctx_youth or (youth_rx and youth_rx.search(ck)):
                        continue
                    ml = _match_fixture_label(ck, sport_rx, nat_rx, indiv_sport_rx, indiv_rx, team_lbl, indiv_lbl)
                    if not ml:
                        continue
                    tv_m = re.search(r"\(\s*Tv:\s*([^)]+)\)", line, re.I)
                    if require_tv and not tv_m:
                        continue
                    tm = re.search(r"(\d{1,2})[:.](\d{2})", line)
                    hhmm = f"{int(tm.group(1)):02d}:{tm.group(2)}" if tm else "00:00"
                    disp = re.sub(r"\s*\(\s*Tv:[^)]+\).*$", "", line, flags=re.I).strip()
                    core = re.sub(r"^\d{1,2}[:.]\d{2}\s*[-:–]?\s*", "", disp).lower()
                    key_src = (cur_sport.lower() + " " + core) if (cur_sport and cur_sport.lower()[:5] not in core) else core
                    key = hhmm + "_" + re.sub(r"\W+", "", key_src)[:28]
                    if key not in seen_keys:
                        seen_keys.add(key)
                        parts = []
                        if cur_sport and cur_sport.lower()[:5] not in disp.lower():
                            parts.append(cur_sport)
                        if cur_context and cur_context.lower()[:6] not in disp.lower():
                            parts.append(cur_context)
                        parts.append(disp)
                        full_d = " – ".join(parts)
                        ko = now.strftime("%Y-%m-%d") + (" " + hhmm if tm else "")
                        out.append({"group": "hu_national", "league": ml, "kickoff": ko, "match": full_d, "tv": tv_m.group(1).strip() if tv_m else "lásd műsor", "source_label": src_l, "source_url": src_u})
                break
        except Exception:
            pass
    if sched_url:
        try:
            src_l = sched_src_lbl or urllib.parse.urlsplit(sched_url).netloc
            page = _strip_html_noise(urllib.request.urlopen(urllib.request.Request(sched_url, headers=_HEADERS), timeout=10).read().decode("utf-8", errors="ignore"))
            plain = re.sub(r"(?:\s*\|\s*)+", " | ", re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " | ", page))))
            for m in re.finditer(r"(\d{2}:\d{2})\s*\|\s*([^|]{0,160})", plain):
                tm_s, blk = m.group(1), m.group(2).strip()
                bl_low = blk.lower()
                if any(bad in bl_low for bad in skip_terms):
                    continue
                yr_m = re.search(r"\((20\d{2})\)", blk)
                if yr_m and int(yr_m.group(1)) < now.year:
                    continue
                if youth_rx and youth_rx.search(blk):
                    continue
                ml = _match_fixture_label(blk, sport_rx, nat_rx, indiv_sport_rx, indiv_rx, team_lbl, indiv_lbl)
                if not ml:
                    continue
                blk_clean = blk.replace("Élő", "").strip(" |-")
                key = tm_s + "_" + re.sub(r"\W+", "", blk_clean.lower())[:28]
                if key not in seen_keys:
                    seen_keys.add(key)
                    out.append({"group": "hu_national", "league": ml, "kickoff": now.strftime("%Y-%m-%d") + " " + tm_s, "match": blk_clean, "tv": tv_label, "source_label": src_l, "source_url": sched_url})
        except Exception:
            pass
    return sorted(out, key=lambda x: x["kickoff"])


def _load_default_fixtures_cfg() -> Dict[str, Any]:
    cp = Path("config/interests.yaml")
    if not cp.exists():
        return {}
    try:
        return (yaml.safe_load(cp.read_text(encoding="utf-8")) or {}).get("fixtures") or {}
    except Exception:
        return {}


def fetch_next_24h_fixtures(fixtures_cfg: Dict[str, Any] | None = None) -> List[Dict[str, str]]:
    fx_cfg = _load_default_fixtures_cfg() if fixtures_cfg is None else fixtures_cfg
    if not fx_cfg:
        return []
    tz = ZoneInfo(str(fx_cfg.get("timezone") or "Europe/Budapest"))
    now = datetime.now(tz)
    d0 = now.strftime("%Y%m%d")
    d1 = (now + timedelta(days=1)).strftime("%Y%m%d")
    dates_hu = {now.strftime("%Y.%m.%d"), (now + timedelta(days=1)).strftime("%Y.%m.%d")}

    tv_cfg = fx_cfg.get("top_leagues") or {}
    leagues = tv_cfg.get("leagues") or []
    aliases = tv_cfg.get("team_aliases") or {}
    tv_rows = _fetch_tv_map(dates_hu, tv_cfg)
    out: List[Dict[str, str]] = []
    seen_matches: set[str] = set()
    espn_headers = {"Accept": "application/json"}

    for lg in leagues:
        code = str(lg.get("code") or "").strip()
        lg_name = str(lg.get("name") or code)
        if not code:
            continue
        for day_str in (d0, d1):
            url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/scoreboard?dates={day_str}"
            try:
                req = urllib.request.Request(url, headers=espn_headers)
                with urllib.request.urlopen(req, timeout=8) as r:
                    data = json.loads(r.read().decode("utf-8"))
                for ev in data.get("events") or []:
                    name = (ev.get("name") or ev.get("shortName") or "").strip()
                    raw_dt = ev.get("date") or ""
                    try:
                        dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00")).astimezone(tz)
                    except Exception:
                        continue
                    diff = (dt - now).total_seconds()
                    if -900 <= diff <= 86400 and name:
                        k = re.sub(r"\W+", "", f"{dt.strftime('%Y%m%d')}_{name.lower()}")
                        if k in seen_matches:
                            continue
                        seen_matches.add(k)
                        ch = _match_tv_channel(name, dt.strftime("%Y.%m.%d"), tv_rows, aliases)
                        out.append({
                            "group": "top_leagues",
                            "league": lg_name,
                            "kickoff": dt.strftime("%Y-%m-%d %H:%M"),
                            "match": name,
                            "tv": ch or "nincs hazai TV adat",
                        })
            except Exception:
                continue

    for r in tv_rows:
        try:
            dt = datetime.strptime(f"{r['date']} {r['time']}", "%Y.%m.%d %H:%M").replace(tzinfo=tz)
            diff = (dt - now).total_seconds()
            if -900 <= diff <= 86400:
                dup = any(r["date"].replace(".", "-") in x["kickoff"] and _match_tv_channel(x["match"], r["date"], [r], aliases) for x in out)
                if not dup:
                    out.append({
                        "group": "top_leagues",
                        "league": r["league"],
                        "kickoff": dt.strftime("%Y-%m-%d %H:%M"),
                        "match": r["match"].title(),
                        "tv": r["channel"],
                    })
        except Exception:
            continue

    out.sort(key=lambda x: x["kickoff"])
    out.extend(_fetch_national_team_fixtures(now, fx_cfg.get("national_teams") or {}))
    return out
