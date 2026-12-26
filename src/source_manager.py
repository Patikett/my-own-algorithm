import re, urllib.parse, urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import yaml
from src.rss_fetcher import _HEADERS, check_source, resolve_yt_channel_id

_POD_HINTS = ("libsyn", "anchor.fm", "omnycontent", "simplecast", "megaphone", "soundcloud", "rss.com", "acast", "buzzsprout", "podbean", "spreaker", "transistor", "captivate", "podcasts.apple")


def _extract_yt_channel(url: str) -> Optional[str]:
    try:
        req = urllib.request.Request(url, headers=_HEADERS)
        body = urllib.request.urlopen(req, timeout=12).read().decode("utf-8", errors="ignore")
    except Exception:
        return None
    m = re.search(r'"(?:externalChannelId|externalId)":"(UC[\w-]{20,})"|rel="canonical"[^>]+channel/(UC[\w-]{20,})', body)
    return (m.group(1) or m.group(2)) if m else None


def _parse_target(raw: str, fmt: Optional[str], verify: bool) -> Tuple[Optional[Dict[str, str]], str, str]:
    s = raw.strip()
    sl = s.lower()
    if re.fullmatch(r"UC[\w-]{20,}", s):
        return {"youtube_channel_id": s, "query": f"site:youtube.com/channel/{s}"}, "youtube", ""
    if re.fullmatch(r"(PL|UU|UUSH|OL)[\w-]{10,}", s):
        return {"youtube_playlist_id": s, "query": f"site:youtube.com/playlist?list={s}"}, "youtube", ""
    if s.startswith("@") or "youtube.com" in sl or "youtu.be" in sl:
        sp = urllib.parse.urlsplit(s if "://" in s else "https://www.youtube.com/" + s.lstrip("/"))
        qs = urllib.parse.parse_qs(sp.query)
        pid = (qs.get("playlist_id") or (qs.get("list") if "/playlist" in sp.path else []) or [""])[0]
        if pid:
            return {"youtube_playlist_id": pid, "query": f"site:youtube.com/playlist?list={pid}"}, "youtube", ""
        cid = (qs.get("channel_id") or [""])[0]
        mc = re.search(r"/channel/(UC[\w-]{20,})", sp.path)
        cid = cid if re.fullmatch(r"UC[\w-]{20,}", cid) else (mc.group(1) if mc else "")
        if cid:
            return {"youtube_channel_id": cid, "query": f"site:youtube.com/channel/{cid}"}, "youtube", ""
        mh = re.search(r"(@[\w.\-]+)", s)
        if mh:
            h = mh.group(1)
            if verify:
                rcid = resolve_yt_channel_id(h)
                if not rcid: return None, "youtube", f"Nem oldható fel a handle: {h}"
                return {"youtube_channel_id": rcid, "query": f"site:youtube.com/channel/{rcid}"}, "youtube", ""
            return {"youtube_handle": h, "query": f"site:youtube.com/{h}"}, "youtube", ""
        if verify:
            vcid = _extract_yt_channel(s)
            if not vcid: return None, "youtube", f"Nem található csatorna-ID: {s}"
            return {"youtube_channel_id": vcid, "query": f"site:youtube.com/channel/{vcid}"}, "youtube", ""
        return None, "youtube", "Offline módban @handle, UC... vagy playlist ID szükséges."
    if sl.startswith(("http://", "https://")):
        dom = urllib.parse.urlsplit(s).netloc
        det = "podcast" if (fmt == "podcast" or any(h in sl for h in _POD_HINTS)) else "domestic"
        return {"rss_url": s, "query": f"site:{dom}"}, det, ""
    return None, "", f"Érvénytelen forrás: {s}"

_SRC_KEYS = ("label", "rss_url", "youtube_channel_id", "youtube_playlist_id", "youtube_handle")


def _find_cat(cfg: Dict[str, Any], target: str) -> Optional[Dict[str, Any]]:
    tl = target.strip().lower()
    for c in cfg.get("categories") or []:
        if str(c.get("type") or "").lower() == tl or str(c.get("name") or "").lower() == tl:
            return c
    return None


def _is_dup(cat_obj: Dict[str, Any], entry: Dict[str, Any]) -> bool:
    for s in cat_obj.get("sources") or []:
        if str(s.get("label") or "").strip().lower() == str(entry.get("label") or "").strip().lower():
            return True
        for k in _SRC_KEYS[1:]:
            if entry.get(k) and str(s.get(k) or "").strip().rstrip("/").lower() == str(entry[k]).strip().rstrip("/").lower():
                return True
    return False


def manage_sources(config_path: str = "config/interests.yaml", add_source: Optional[List[List[str]]] = None, remove_source: Optional[List[str]] = None, cat_scope: Optional[str] = None, fmt: Optional[str] = None, aff: Optional[float] = None, src_lang: Optional[str] = None, verify: bool = True) -> List[str]:
    cp = Path(config_path)
    if not cp.exists(): return [f"Nem található: {config_path}"]
    cfg = yaml.safe_load(cp.read_text(encoding="utf-8")) or {}
    msgs, changed = [], False
    for pair in add_source or []:
        lbl, raw = pair[0].strip(), pair[1].strip()
        if not lbl or not raw: msgs.append("[HIBA] Üres név vagy forrás."); continue
        parsed, det_cat, err = _parse_target(raw, fmt, verify)
        if not parsed: msgs.append(f"[HIBA] {lbl}: {err}"); continue
        t_cat = (cat_scope or det_cat).strip().lower()
        cat_obj = _find_cat(cfg, t_cat)
        if cat_obj is None: msgs.append(f"[HIBA] Ismeretlen kategória: {t_cat}"); continue
        ctype = str(cat_obj.get("type") or t_cat)
        eff_fmt = (fmt or ("youtube_video" if ctype == "youtube" else "podcast" if ctype == "podcast" else "sports_update" if ctype == "sports" else "short_news")).strip().lower()
        def_aff = float((cfg.get("settings") or {}).get("default_source_affinity", 1.0))
        eff_aff = round(max(0.10, min(3.00, float(aff if aff is not None else def_aff))), 2)
        eff_lang = (src_lang or "hu").strip().lower()
        entry = {"label": lbl, **parsed, "affinity": eff_aff, "preferred_format": eff_fmt, "lang": eff_lang}
        if _is_dup(cat_obj, entry):
            msgs.append(f"[SKIP] Már létezik ({ctype}): {lbl}"); continue
        if verify:
            ok, furl, _, _, cerr = check_source(entry)
            if not ok: msgs.append(f"[HIBA] Elérhetetlen feed ({lbl}): {cerr} | {furl}"); continue
        cat_obj.setdefault("sources", []).append(entry)
        changed = True
        msgs.append(f"[+FORRÁS] [{ctype}] {lbl} | alap={eff_aff:.2f} | fmt={eff_fmt} | nyelv={eff_lang}")
    for q_rm in remove_source or []:
        ql = q_rm.strip().rstrip("/").lower()
        scopes = {x.strip().lower() for x in (cat_scope or "all").split(",") if x.strip()}
        cands = [c for c in (cfg.get("categories") or []) if "all" in scopes or str(c.get("type") or "").lower() in scopes or str(c.get("name") or "").lower() in scopes]
        exact = [(c, i, s) for c in cands for i, s in enumerate(c.get("sources") or []) if ql in [str(s.get(k) or "").strip().rstrip("/").lower() for k in _SRC_KEYS if s.get(k)]]
        hits = exact if exact else [(c, i, s) for c in cands for i, s in enumerate(c.get("sources") or []) if any(ql in str(s.get(k) or "").lower() for k in _SRC_KEYS)]
        if not hits: msgs.append(f"[NEM TALÁLHATÓ] '{q_rm}'")
        elif len(hits) > 1:
            names = ", ".join(f"[{c.get('type')}] {s.get('label')}" for c, _, s in hits)
            msgs.append(f"[FIGYELEM] Több találat '{q_rm}' — pontosíts vagy használj --cat kapcsolót: {names}")
        else:
            c, i, s = hits[0]
            c["sources"].pop(i)
            changed = True
            msgs.append(f"[-FORRÁS] [{c.get('type')}] {s.get('label')}")
    if changed:
        cp.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return msgs or ["Nincs forrásmódosítás."]
