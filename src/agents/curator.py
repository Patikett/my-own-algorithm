import json, re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo
import yaml
from src.local_llm import run_local_json
from src.rss_fetcher import strip_promo_sallang
from src.storage import FeedStorage

_LAST_FEED_PATH = Path("data/last_feed.json")
_LOG_PATH = Path("data/feedback_log.jsonl")
_STOP = {
    "hogy", "mert", "vagy", "mint", "szerint", "után", "előtt", "között", "miatt", "ellen",
    "alatt", "felett", "lesz", "volt", "vannak", "lehet", "már", "még", "csak", "nagyon",
    "több", "első", "másik", "saját", "teljes", "újabb", "magyar", "videó", "youtube",
    "shorts", "news", "with", "from", "that", "this", "what", "when", "will", "over",
    "after", "about", "into", "their", "have", "been", "says", "more",
}
_BIGRAM_STOP = _STOP | {"az", "és", "de", "ha", "ez", "meg", "nem", "egy", "is", "ki", "mi", "be", "el", "le", "fel", "ami", "aki", "így", "itt", "ott", "van"}


def _title_tokens(title: str) -> set[str]:
    words = re.findall(r"[a-záéíóöőúüű0-9]{3,}", (title or "").lower())
    return {w[:5] for w in words if w not in _STOP}


def _title_bigrams(title: str) -> set[tuple[str, str]]:
    words = [w for w in re.findall(r"[a-záéíóöőúüű0-9]{2,}", (title or "").lower()) if w not in _BIGRAM_STOP]
    return {(words[i][:5], words[i + 1][:5]) for i in range(len(words) - 1) if len(words[i]) + len(words[i + 1]) >= 6}


def _is_topic_duplicate(title: str, source_label: str, kept_entries: List[tuple], summary: str = "") -> bool:
    toks = _title_tokens(title)
    if not toks:
        return False
    bgs = _title_bigrams(title)
    clean_sum = strip_promo_sallang(summary or "")
    btoks = _title_tokens(f"{title} {clean_sum}") if clean_sum else toks
    bbgs = _title_bigrams(f"{title} {clean_sum}") if clean_sum else bgs
    for entry in kept_entries:
        k_src, kt, kbg = entry[0], entry[1], entry[2]
        kbt = entry[3] if len(entry) >= 4 else kt
        kbbg = entry[4] if len(entry) >= 5 else kbg
        inter = toks & kt
        if len(inter) >= 3:
            return True
        if len(inter) >= 2 and (len(inter) / min(len(toks), len(kt))) >= 0.35:
            return True
        if len(toks) == 1 and len(inter) == 1 and len(next(iter(toks))) >= 5:
            return True
        if source_label == k_src and (len(toks) <= 3 or len(kt) <= 3) and (bgs & kbg):
            return True
        if clean_sum or len(entry) >= 4:
            b_inter, b_bg_inter = btoks & kbt, bbgs & kbbg
            if len(btoks) >= 6 and len(kbt) >= 6 and len(b_inter) >= 5 and len(b_bg_inter) >= 2 and (len(b_inter) / min(len(btoks), len(kbt))) >= 0.45:
                return True
            if len(toks) >= 5 and len(toks & kbt) >= 5 and len(bgs & kbbg) >= 2 and (len(toks & kbt) / len(toks)) >= 0.55:
                return True
            if len(kt) >= 5 and len(kt & btoks) >= 5 and len(kbg & bbgs) >= 2 and (len(kt & btoks) / len(kt)) >= 0.55:
                return True
    return False


def _is_redundant_summary(summary: str, title: str, source_label: str = "") -> bool:
    if not summary or len(summary) < 30:
        return True
    if summary.lower() == title.lower():
        return True
    extra = _title_tokens(summary) - _title_tokens(title) - _title_tokens(source_label)
    return len(extra) < 2


def _is_clean_hu_summary(summary: str, title: str, src_blob: str, leak_rules: List[Dict[str, Any]] | None = None) -> bool:
    if len(summary) < 20:
        return False
    sl = summary.lower()
    src_l = src_blob.lower()
    if re.search(r"[\u0400-\u04FF\u0370-\u03FF\u3040-\u30FF\u4E00-\u9FFF]", sl):
        return False
    for ch in ("ä", "å", "ø", "ß", "ł", "ń", "ć", "ż", "ź"):
        if ch in sl and ch not in src_l:
            return False
    for rule in leak_rules or []:
        term = str(rule.get("term") or "").lower()
        allowed = [str(p) for p in (rule.get("allow_patterns") or [])]
        if term and term in sl and not any(re.search(rx, src_l) for rx in allowed):
            return False
    norm_sum = re.sub(r"(\d)[\s.,\u00a0]+(?=\d)", r"\1", summary)
    for num in dict.fromkeys(re.findall(r"(?<![\d\-/])\d{2,}(?![\d\-/])", title)):
        if re.fullmatch(r"(19|20)\d{2}", num):
            continue
        if not re.search(r"(?<!\d)" + re.escape(num) + r"(?!\d)", norm_sum):
            return False
    return True


def _load_yaml(config_path: str) -> Dict[str, Any]:
    cp = Path(config_path)
    return yaml.safe_load(cp.read_text(encoding="utf-8")) or {} if cp.exists() else {}


def _save_yaml(config_path: str, cfg: Dict[str, Any]) -> None:
    Path(config_path).write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _parse_kw_spec(spec: str, default_val: float) -> tuple[str, float]:
    s = spec.strip()
    if ":" in s:
        base, val_s = s.rsplit(":", 1)
        try:
            return base.strip().lower(), round(float(val_s.replace(",", ".")), 2)
        except ValueError:
            pass
    return s.lower(), round(default_val, 2)


def apply_feedback(likes: List[int], dislikes: List[int] | None = None, config_path: str = "config/interests.yaml") -> List[str]:
    if not _LAST_FEED_PATH.exists():
        return ["Nincs még mentett napi lista (data/last_feed.json), amiből tanulni lehetne."]
    cp = Path(config_path)
    if not cp.exists():
        return [f"Nem található a konfigurációs fájl: {config_path}"]
    items = json.loads(_LAST_FEED_PATH.read_text(encoding="utf-8"))
    cfg = _load_yaml(config_path)
    msgs, log_rows = [], []
    changed = False
    now = datetime.now(timezone.utc).isoformat()
    for sign, idxs, tag in [(1, likes or [], "LIKE"), (-1, dislikes or [], "DISLIKE")]:
        for idx in idxs:
            if not (1 <= idx <= len(items)):
                continue
            it = items[idx - 1]
            src_lbl = str(it.get("source_label") or "")
            cat_name = str(it.get("category") or "")
            target = None
            for c in cfg.get("categories") or []:
                if c.get("name") == cat_name:
                    for s in c.get("sources") or []:
                        if s.get("label") == src_lbl:
                            target = s
                            break
            if target is None:
                for c in cfg.get("categories") or []:
                    for s in c.get("sources") or []:
                        if s.get("label") == src_lbl:
                            target = s
                            break
            if target is None:
                msgs.append(f"[{tag}] #{idx:02d} {src_lbl} -> nem található a config/interests.yaml-ban")
                continue
            old_aff = float(target.get("affinity", 1.0))
            new_aff = round(max(0.10, min(3.00, old_aff + 0.01 * sign)), 2)
            target["affinity"] = new_aff
            changed = True
            msgs.append(f"[{tag}] #{idx:02d} {src_lbl} | alap: {old_aff:.2f} -> {new_aff:.2f}")
            log_rows.append(json.dumps({"ts": now, "vote": tag, "source": src_lbl, "category": cat_name, "delta": round(0.01 * sign, 2), "title": it.get("title", "")}, ensure_ascii=False))
    if changed:
        _save_yaml(config_path, cfg)
    if log_rows:
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_PATH.open("a", encoding="utf-8") as f:
            f.write("\n".join(log_rows) + "\n")
    return msgs or ["Nem volt érvényes sorszám a visszajelzésben."]


def manage_keywords(
    config_path: str = "config/interests.yaml",
    add_boost: List[str] | None = None,
    add_penalty: List[str] | None = None,
    add_exclude: List[str] | None = None,
    cat_scope: str = "domestic",
    remove_kw: List[str] | None = None,
) -> List[str]:
    cfg = _load_yaml(config_path)
    if not cfg:
        return [f"Nem található vagy üres: {config_path}"]
    aw = cfg.setdefault("algorithm_weights", {})
    tb = aw.setdefault("topic_boosts", {})
    tp = aw.setdefault("topic_penalties", {})
    msgs: List[str] = []

    for spec in add_boost or []:
        kw, val = _parse_kw_spec(spec, 1.0)
        if not kw:
            continue
        val = round(abs(val), 2)
        tp.pop(kw, None)
        tb[kw] = val
        msgs.append(f"[+BOOST] '{kw}' = +{val:.2f}")

    for spec in add_penalty or []:
        kw, val = _parse_kw_spec(spec, -2.0)
        if not kw:
            continue
        val = round(-abs(val), 2)
        tb.pop(kw, None)
        tp[kw] = val
        msgs.append(f"[-PENALTY] '{kw}' = {val:.2f}")

    for raw_kw in add_exclude or []:
        kw = raw_kw.strip().lower()
        if not kw:
            continue
        hit_cats = []
        for c in cfg.get("categories") or []:
            scopes = {x.strip().lower() for x in cat_scope.split(",") if x.strip()}
            if "all" in scopes or str(c.get("type") or "").lower() in scopes or str(c.get("name") or "").lower() in scopes:
                ex = list(c.get("exclude_keywords") or [])
                if kw not in [str(x).lower() for x in ex]:
                    ex.append(kw)
                    c["exclude_keywords"] = ex
                    hit_cats.append(str(c.get("type") or c.get("name")))
        msgs.append(f"[EXCLUDE] '{kw}' hozzáadva ({', '.join(hit_cats) if hit_cats else 'már szerepelt / nincs ilyen kategória'})")

    for raw_kw in remove_kw or []:
        kw = raw_kw.strip().lower()
        removed_from = []
        for k in list(tb.keys()):
            if str(k).lower() == kw:
                tb.pop(k)
                removed_from.append("topic_boosts")
        for k in list(tp.keys()):
            if str(k).lower() == kw:
                tp.pop(k)
                removed_from.append("topic_penalties")
        for c in cfg.get("categories") or []:
            ex = c.get("exclude_keywords") or []
            new_ex = [x for x in ex if str(x).lower() != kw]
            if len(new_ex) != len(ex):
                c["exclude_keywords"] = new_ex
                removed_from.append(f"exclude:{c.get('type')}")
            pats = c.get("exclude_patterns") or []
            new_pats = [x for x in pats if str(x).lower() != kw]
            if len(new_pats) != len(pats):
                c["exclude_patterns"] = new_pats
                removed_from.append(f"pattern:{c.get('type')}")
        msgs.append(f"[TÖRÖLVE] '{kw}' -> {', '.join(removed_from) if removed_from else 'nem szerepelt egyik listában sem'}")

    if msgs:
        _save_yaml(config_path, cfg)
    return msgs or ["Nem történt kulcsszó-módosítás."]


def remove_scoped_keywords(config_path="config/interests.yaml", remove_boost=None, remove_penalty=None, remove_exclude=None, cat_scope="all"):
    cfg = _load_yaml(config_path)
    if not cfg: return [f"Nem található: {config_path}"]
    aw = cfg.setdefault("algorithm_weights", {})
    msgs, changed = [], False
    for lbl, sec, items in (("topic_boosts", aw.get("topic_boosts") or {}, remove_boost), ("topic_penalties", aw.get("topic_penalties") or {}, remove_penalty)):
        for raw in items or []:
            k = raw.strip().lower()
            hit = next((x for x in list(sec.keys()) if str(x).strip().lower() == k), None)
            if hit is not None: sec.pop(hit, None); changed = True; msgs.append(f"[TÖRÖLVE] {hit} -> {lbl}")
            else: msgs.append(f"[NEM TALÁLHATÓ] {raw} -> {lbl}")
    scopes = {x.strip().lower() for x in (cat_scope or "all").split(",") if x.strip()}
    for raw in remove_exclude or []:
        k, rc = raw.strip().lower(), []
        for c in cfg.get("categories") or []:
            ct, cn = str(c.get("type") or "").lower(), str(c.get("name") or "").lower()
            if "all" in scopes or ct in scopes or cn in scopes:
                ex = c.get("exclude_keywords") or []
                nx = [x for x in ex if str(x).strip().lower() != k]
                if len(nx) < len(ex): c["exclude_keywords"] = nx; rc.append(str(c.get("type")))
        if rc: changed = True; rs = ", ".join(rc); msgs.append(f"[TÖRÖLVE] {raw} -> exclude ({rs})")
        else: msgs.append(f"[NEM TALÁLHATÓ] {raw} -> exclude ({cat_scope})")
    if changed: _save_yaml(config_path, cfg)
    return msgs or ["Nincs módosítás."]


def manage_formats(config_path: str = "config/interests.yaml", set_format: List[str] | None = None) -> List[str]:
    cfg = _load_yaml(config_path)
    if not cfg: return [f"Nem található: {config_path}"]
    ct_w = cfg.setdefault("algorithm_weights", {}).setdefault("content_type_weights", {})
    msgs = []
    for spec in set_format or []:
        if ":" not in spec: msgs.append(f"[HIBA] Használd: TÍPUS:SÚLY ({spec})"); continue
        fk, fv = spec.rsplit(":", 1)
        k = fk.strip().lower().replace(" ", "_")
        try:
            val = round(max(0.10, min(5.00, float(fv.strip().replace(",", ".")))), 2)
        except ValueError:
            msgs.append(f"[HIBA] Érvénytelen szám: {spec}"); continue
        old = ct_w.get(k); ct_w[k] = val
        old_s = f"{float(old):.2f} -> " if old is not None else "új = "
        msgs.append(f"[FORMÁTUM] {k}: {old_s}{val:.2f}")
    if msgs: _save_yaml(config_path, cfg)
    return msgs or ["Nincs módosítás."]

def get_profile_report(config_path: str = "config/interests.yaml") -> str:
    cfg = _load_yaml(config_path)
    votes = sum(1 for _ in _LOG_PATH.read_text(encoding="utf-8").splitlines() if _.strip()) if _LOG_PATH.exists() else 0
    lines = ["=" * 76, f"AKTÍV PROFIL ÉS KULCSSZAVAK (Naplózott szavazatok: {votes} db)", "=" * 76]
    if not cfg:
        lines.append(f"Nem található konfiguráció: {config_path}")
        return "\n".join(lines)
    for c in cfg.get("categories") or []:
        lines.append(f"\n[{c.get('name')}]")
        for s in c.get("sources") or []:
            lines.append(f"  • {s.get('label'):<48} alap={float(s.get('affinity', 1.0)):.2f}")
    aw = cfg.get("algorithm_weights") or {}
    tb = sorted((aw.get("topic_boosts") or {}).items(), key=lambda x: float(x[1]), reverse=True)
    tp = sorted((aw.get("topic_penalties") or {}).items(), key=lambda x: float(x[1]))
    ct_s = sorted((aw.get("content_type_weights") or {}).items())
    lines.append(f"\n* Formátumszorzók ({len(ct_s)} db):")
    lines.append("  " + (", ".join(f"{k}={float(v):.2f}" for k, v in ct_s) if ct_s else "(üres)"))
    lines.append(f"\n+ Pozitív kulcsszavak ({len(tb)} db):")
    lines.append("  " + (", ".join(f"{k} (+{float(v):.2f})" for k, v in tb) if tb else "(üres)"))
    lines.append(f"\n- Negatív kulcsszavak ({len(tp)} db):")
    lines.append("  " + (", ".join(f"{k} ({float(v):.2f})" for k, v in tp) if tp else "(üres)"))
    lines.append("=" * 76)
    return "\n".join(lines)


def _is_future_dated_title(title: str) -> bool:
    months = {"január": 1, "február": 2, "március": 3, "április": 4, "május": 5, "június": 6, "július": 7, "augusztus": 8, "szeptember": 9, "október": 10, "november": 11, "december": 12}
    m = re.search(r"(20\d{2})\.\s*([a-záéíóöőúüű]+)\s+(\d{1,2})\.", (title or "").lower())
    if not m or m.group(2) not in months:
        return False
    try:
        d = datetime(int(m.group(1)), months[m.group(2)], int(m.group(3))).date()
        return d > datetime.now(ZoneInfo("Europe/Budapest")).date()
    except Exception:
        return False


def _age_hours(pub_iso: str) -> float | None:
    if not pub_iso:
        return None
    try:
        dt = datetime.fromisoformat(pub_iso.replace("Z", "+00:00"))
        return max(0.0, (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600.0)
    except Exception:
        return None


def _detect_type(it: Dict[str, Any]) -> str:
    u, tl = (it.get("url") or "").lower(), (it.get("title") or "").lower()
    pref = str(it.get("content_type") or "short_news")
    if it.get("cat_type") == "podcast" or pref == "podcast": return "podcast"
    if "/shorts/" in u or pref == "youtube_short": return "youtube_short"
    if "youtube.com/watch" in u or "youtu.be/" in u:
        if any(k in tl for k in ("riport", "oknyomozó", "dokumentum", "elemzés")): return "video_report"
        if re.search(r"\bélő\b|\blive\b|közvetítés", tl): return "live_stream"
        if pref == "interview" or any(k in tl for k in ("interjú", "nagyinterjú", "interview", "talkshow")): return "interview"
        if any(k in tl for k in ("explainer", "fact check", "fact-check", "fact attack", "tényellenőrzés", "gyorstalpaló")): return "explainer"
        return "youtube_video"
    if any(k in u for k in ("/video/", "/videok/", "/videos/")) or any(k in tl for k in ("videóriport", "videós riport", "riportfilm", "dokumentumfilm", "documentary")): return "video_report"
    if "/live/" in u or re.search(r"\bélő\b|\blive:|liveblog|közvetítés", tl): return "live_stream"
    if pref == "opinion" or any(k in u for k in ("/velemeny/", "/opinion/", "/comment/", "/publicisztika/")) or any(k in tl for k in ("vélemény", "publicisztika", "kommentár", "editorial", "opinion")): return "opinion"
    if pref == "interview" or "/interju/" in u or any(k in tl for k in ("interjú", "nagyinterjú", "interview")): return "interview"
    if pref == "explainer" or any(k in tl for k in ("explainer", "fact check", "fact-check", "tényellenőrzés", "háttérmagyarázó", "gyorstalpaló")): return "explainer"
    if pref == "newsletter" or any(k in tl for k in ("hírlevél", "hírlevelében", "napindító", "newsletter", "briefing", "digest")): return "newsletter"
    if pref == "deep_analysis" or any(k in u for k in ("/360/", "/elemzes/", "/oknyomozo/", "/analysis/")) or any(k in tl for k in ("elemzés", "oknyomozó", "tényfeltáró", "kutatás", "analysis")): return "deep_analysis"
    return "sports_update" if pref == "sports_update" else "short_news"


def _maybe_summarize_hu(
    it: Dict[str, Any],
    local_cfg: dict,
    search_cfg: dict,
    enable_ai: bool,
    leak_rules: List[Dict[str, Any]] | None = None,
) -> str:
    raw = strip_promo_sallang(it.get("summary") or "")
    title = (it.get("title") or "").strip()
    src_l = str(it.get("src_lang") or "").lower()
    is_foreign = (src_l == "en") or (it.get("cat_type") in ("international", "sports") and src_l != "hu")
    if not is_foreign:
        return "" if _is_redundant_summary(raw, title, it.get("source_label") or "") else raw
    if not enable_ai:
        return "" if _is_redundant_summary(raw, title, it.get("source_label") or "") else raw
    src_blob = f"{title} {raw}"
    for attempt in range(2):
        try:
            ctx = f"Excerpt: {raw}" if raw else "Excerpt: (none provided; restate only the Title in one factual sentence)"
            extra = " STRICT RETRY: Keep every number verbatim and output only verified facts from Title/Excerpt in clean Hungarian Latin script." if attempt == 1 else ""
            prompt = (
                f"Summarize the input below into 1-2 faithful, grammatically natural Hungarian sentences. "
                f"Return strictly JSON.{extra}\nTitle: {title}\n{ctx}\n"
                'JSON: {"summary_hu": "..."}'
            )
            res = run_local_json(local_cfg, search_cfg, prompt)
            s = strip_promo_sallang(str(res.get("summary_hu") or ""))
            if _is_clean_hu_summary(s, title, src_blob, leak_rules=leak_rules):
                return s
        except Exception as exc:
            if attempt == 1:
                print(f"  [AI-FIGYELEM] Helyi összefoglaló hiba ({exc}) -> eredeti kivonat maradt.")
    print(f"  [AI-FIGYELEM] Szűrt/hibás fordítás elutasítva: {title[:55]} -> eredeti kivonat maradt.")
    return raw if raw and raw != title else ""


def run_curator_agent(
    items: List[Dict[str, Any]],
    weights: Dict[str, Any],
    storage: FeedStorage,
    max_per_cat: int = 8,
    max_per_source_in_cat: int = 2,
    local_cfg: dict | None = None,
    search_cfg: dict | None = None,
    summarize_ai: bool = False,
    save_last_feed: bool = True,
) -> Dict[str, Any]:
    ct_w, boosts, penalties = weights.get("content_type_weights", {}), weights.get("topic_boosts", {}), weights.get("topic_penalties", {})
    decay = weights.get("freshness_decay", {})
    leak_rules = weights.get("summary_leak_rules") or []
    fresh, seen = [], set()

    for it in items:
        u = it.get("url", "").strip()
        if not u or u in seen or storage.is_seen(u, it.get("title", "")):
            continue
        ul, tl_low = u.lower(), (it.get("title") or "").lower()
        sum_low = (it.get("summary") or "").lower()
        if any(str(ep).lower() in ul for ep in (it.get("exclude_url_parts") or [])):
            continue
        if _is_future_dated_title(it.get("title") or ""):
            continue
        ex_kws = it.get("exclude_keywords") or []
        check_blob = f"{tl_low} {sum_low}" if it.get("cat_type") == "sports" else tl_low
        if any(str(ek).lower() in check_blob for ek in ex_kws):
            continue
        if any(re.search(pat, check_blob, flags=re.I) for pat in (it.get("exclude_patterns") or [])):
            continue
        hrs = _age_hours(str(it.get("published_at") or ""))
        max_age = it.get("max_age_hours")
        if max_age is not None and hrs is not None and hrs > float(max_age):
            continue
        seen.add(u)
        ctype = _detect_type(it)
        aff = float(it.get("affinity", 1.0))
        cw = float(ct_w.get(ctype, 1.0))
        u6, u24 = float(decay.get("under_6h", 1.0)), float(decay.get("under_24h", 1.0))
        u72, old_f = float(decay.get("under_72h", 1.0)), float(decay.get("older", 1.0))
        if hrs is None:
            fm, fm_lbl = float(weights.get("freshness_bonus_recent", 1.0)), "nincs dátum"
        elif hrs <= 6:
            fm, fm_lbl = u6, (f"{hrs:.1f}ó≤24ó" if u6 == u24 else f"{hrs:.1f}ó≤6ó")
        elif hrs <= 24:
            fm, fm_lbl = u24, f"{hrs:.1f}ó≤24ó"
        elif hrs <= 72:
            fm, fm_lbl = u72, (f"{hrs:.1f}ó>24ó" if u72 == old_f else f"{hrs:.1f}ó≤72ó")
        else:
            fm, fm_lbl = old_f, (f"{hrs:.1f}ó>24ó" if u72 == old_f else f"{hrs:.1f}ó>72ó")
        blob = f"{it.get('title', '')} {it.get('summary', '')}".lower()
        b_hits = [(str(k), float(v)) for k, v in boosts.items() if str(k).lower() in blob]
        p_hits = [(str(k), float(v)) for k, v in penalties.items() if str(k).lower() in blob]
        b_pts, p_pts = sum(v for _, v in b_hits), sum(v for _, v in p_hits)
        base_p = round(aff * cw * fm * 3.0, 2)
        raw_tot = round(base_p + b_pts + p_pts, 2)
        score = round(max(1.0, raw_tot), 2)
        c_hu = {"video_report":"videós riport","deep_analysis":"mélyelemzés","youtube_video":"YouTube videó","youtube_short":"YouTube Shorts","sports_update":"sport","podcast":"podcast","short_news":"hír","interview":"interjú","opinion":"vélemény","explainer":"háttérmagyarázó","live_stream":"élő közvetítés","newsletter":"hírlevél"}.get(ctype, ctype)
        ex = [f"{v:+.2f} (+kulcsszó: {k})" for k, v in b_hits] + [f"{v:+.2f} (-kulcsszó: {k})" for k, v in p_hits]
        bd = f"{aff:.2f} (forrás alap) × {cw:.2f} ({c_hu}) × {fm:.2f} (frissesség: {fm_lbl}) × 3 (fix szorzó) = {base_p:.2f}"
        bd += (" " + " ".join(ex)) if ex else ""
        bd += (f" = {raw_tot:.2f}" if ex else "") + " -> min. 1.00 pt" if raw_tot < 1.0 else (f" = {score:.2f} pt" if ex else " pt")
        enr = dict(it)
        enr["content_type"], enr["score"], enr["score_breakdown"] = ctype, score, bd
        fresh.append(enr)

    by_cat = defaultdict(list)
    for it in sorted(fresh, key=lambda x: x["score"], reverse=True):
        by_cat[it["category"]].append(it)

    selected, global_src_cnt, global_kept = [], defaultdict(int), []
    for cname, rows in by_cat.items():
        c_lim = next((r.get("cat_max_items") for r in rows if r.get("cat_max_items") is not None), None)
        cap = int(c_lim) if c_lim is not None else max_per_cat
        c_mps = next((r.get("cat_max_per_source") for r in rows if r.get("cat_max_per_source") is not None), None)
        cat_src_cap = int(c_mps) if c_mps is not None else min(max_per_source_in_cat, 2)
        picked_cat, sc_map = [], defaultdict(int)
        for r in rows:
            sl = r.get("source_label", "")
            rt = r.get("title", "")
            rsum = strip_promo_sallang(r.get("summary", "") or "")
            if sc_map[sl] >= cat_src_cap or global_src_cnt[sl] >= 2 or _is_topic_duplicate(rt, sl, global_kept, summary=rsum):
                continue
            sc_map[sl] += 1
            global_src_cnt[sl] += 1
            full_r = f"{rt} {rsum}" if rsum else rt
            global_kept.append((sl, _title_tokens(rt), _title_bigrams(rt), _title_tokens(full_r), _title_bigrams(full_r)))
            picked_cat.append(r)
            if len(picked_cat) >= cap:
                break
        selected.extend(picked_cat)

    for it in selected:
        it["summary"] = _maybe_summarize_hu(
            it, local_cfg or {}, search_cfg or {},
            bool(summarize_ai and local_cfg is not None and search_cfg is not None),
            leak_rules=leak_rules,
        )

    rank_map = {"podcast": 0, "domestic": 1, "youtube": 2, "international": 3, "sports": 4}
    cat_order = sorted(by_cat.keys(), key=lambda c: rank_map.get(next((r.get("cat_type", "") for r in by_cat[c]), ""), 9))
    ordered_all = []
    for cname in cat_order:
        ordered_all.extend([r for r in selected if r["category"] == cname])

    if save_last_feed and ordered_all:
        _LAST_FEED_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LAST_FEED_PATH.write_text(json.dumps(ordered_all, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"fresh_items": ordered_all}
