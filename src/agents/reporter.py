from collections import defaultdict
from datetime import datetime
from pathlib import Path
import shlex
import textwrap
from typing import Any, Dict, List, Tuple
import yaml
from src.rss_fetcher import strip_promo_sallang


def _cli_prefix() -> str:
    root = Path(__file__).resolve().parents[2]
    try:
        cd_arg = f"~/{root.relative_to(Path.home())}"
    except ValueError:
        cd_arg = shlex.quote(str(root))
    act = ". .venv/bin/activate && " if (root / ".venv" / "bin" / "activate").exists() else ""
    return f"cd {cd_arg} && {act}python3 main.py"

_TYPE_HU = {
    "video_report": "Videós riport",
    "deep_analysis": "Mélyelemzés",
    "youtube_video": "YouTube videó",
    "youtube_short": "YouTube Shorts",
    "sports_update": "Sport",
    "podcast": "Podcast",
    "short_news": "Hír",
    "interview": "Interjú",
    "opinion": "Vélemény",
    "explainer": "Háttérmagyarázó",
    "live_stream": "Élő közvetítés",
    "newsletter": "Hírlevél",
}


def get_dated_path(output_dir: str = "output", suffix: str = "", ext: str = "txt") -> Path:
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    s = f"-{suffix.strip('-')}" if suffix.strip("-") else ""
    return Path(output_dir) / f"feed-{stamp}{s}.{ext.lstrip('.')}"


def _wrap(text: str, indent: str = "    ", width: int = 86) -> str:
    clean = strip_promo_sallang(text) or text.strip()
    return textwrap.fill(clean, width=width, initial_indent=indent, subsequent_indent=" " * len(indent))


def _wrap_list(prefix: str, items: List[str], width: int = 86) -> str:
    return textwrap.fill(prefix + ", ".join(items), width=width, subsequent_indent="    ")


def _load_config(config_path: str = "config/interests.yaml") -> Tuple[Dict[str, Any], str]:
    cp = Path(config_path)
    if not cp.exists():
        return {}, ""
    try:
        return yaml.safe_load(cp.read_text(encoding="utf-8")) or {}, ""
    except Exception as exc:
        return {}, str(exc)


def _append_sports_block(tx: List[str], fixtures: List[Dict[str, str]] | None, fx_cfg: Dict[str, Any]) -> None:
    fx = fixtures or []
    top_fx = [m for m in fx if m.get("group", "top_leagues") == "top_leagues"]
    hu_fx = [m for m in fx if m.get("group") == "hu_national"]

    sum_lbl = str(fx_cfg.get("summary_label") or "ÖSSZEFOGLALÓK").strip()
    sum_url = str(fx_cfg.get("summary_url") or "").strip()
    top_lbl = str(fx_cfg.get("top_leagues_label") or "KÖVETKEZŐ 24 ÓRA: TOP BAJNOKSÁGOK – HU TV").strip()
    nat_lbl = str(fx_cfg.get("national_team_label") or "KÖVETKEZŐ 24 ÓRA: VÁLOGATOTTAK").strip()

    if sum_url:
        tx.append(f"  [{sum_lbl}]: {sum_url}")
    tx.append(f"  [{top_lbl}]")
    if top_fx:
        for m in top_fx:
            lg = f"[{m['league']}] " if m.get("league") else ""
            tv = f" | TV: {m['tv']}" if m.get("tv") else ""
            tx.append(f"    • {m['kickoff']} | {lg}{m['match']}{tv}")
    else:
        tx.append("    • A következő 24 órában nincs kiírt top ligás mérkőzés.")
    tx.append(f"  [{nat_lbl}]")
    if hu_fx:
        for m in hu_fx:
            lg = f"[{m['league']}] " if m.get("league") else ""
            tv = f" | TV: {m['tv']}" if m.get("tv") else ""
            src = f" | Forrás: {m['source_url']}" if m.get("source_url") else ""
            tx.append(f"    • {m['kickoff']} | {lg}{m['match']}{tv}{src}")
    else:
        tx.append("    • A következő 24 órában nincs kiírt válogatott vagy egyéni verseny.")
    off_cals = fx_cfg.get("official_calendars") or []
    nt_cfg = fx_cfg.get("national_teams") or {}
    sched_u = str(nt_cfg.get("schedule_url") or "").strip()
    sched_l = str(nt_cfg.get("schedule_source_label") or "Élő TV-műsoroldal").strip()
    if sched_u or off_cals:
        tx.append("  [HITELES SPORTMENETREND & HIVATALOS SZÖVETSÉGI VERSENYNAPTÁRAK]")
        if sched_u:
            tx.append(f"    • {sched_l}: {sched_u}")
        for cal in off_cals:
            cn, cu = str(cal.get("name") or "").strip(), str(cal.get("url") or "").strip()
            if cu:
                tx.append(f"    • {cn}: {cu}" if cn else f"    • {cu}")
    tx.append("")


def _build_sources_footer(cfg: Dict[str, Any], err: str, sep_main: str, sep_sub: str) -> List[str]:
    if err:
        return ["", sep_main, f"AKTÍV FORRÁSOK, SÚLYOK ÉS KULCSSZAVAK – beolvasási hiba: {err}", sep_main]
    if not cfg:
        return []

    st = cfg.get("settings") or {}
    aw = cfg.get("algorithm_weights") or {}
    ct_w = aw.get("content_type_weights") or {}
    decay = aw.get("freshness_decay") or {}
    default_mps_eff = min(int(st.get("max_per_source_in_cat", 2)), 2)

    order_map = {"podcast": 0, "domestic": 1, "youtube": 2, "international": 3, "sports": 4}
    cats = sorted(cfg.get("categories") or [], key=lambda x: order_map.get(x.get("type", ""), 9))

    lines = [
        "",
        sep_main,
        "AKTÍV FORRÁSOK, SÚLYOK ÉS KULCSSZAVAK (config/interests.yaml)",
        sep_main,
    ]
    total_src = 0
    for c in cats:
        cname = str(c.get("name") or c.get("type") or "Ismeretlen")
        c_max = c["max_items"] if c.get("max_items") is not None else st.get("max_items_per_category", 8)
        c_mps = c["max_per_source"] if c.get("max_per_source") is not None else default_mps_eff
        c_age = c["max_age_hours"] if c.get("max_age_hours") is not None else "-"
        srcs = c.get("sources") or []
        total_src += len(srcs)

        lines.append("")
        lines.append(f"[{cname}] ({len(srcs)} forrás | max={c_max} db | max/forrás={c_mps} db | ablak={c_age} óra)")
        lines.append(sep_sub)
        for s in srcs:
            lbl = str(s.get("label") or "-")
            aff = float(s.get("affinity", 1.0))
            fmt = str(s.get("preferred_format") or "short_news")
            lang = str(s.get("lang") or "-")
            lines.append(f"  • {lbl} | alap={aff:.2f} | fmt={fmt} | nyelv={lang}")

    lines.extend(["", sep_sub, f"Összes aktív forrás: {total_src} db"])
    lines.append("Fix szorzó: 3.00 | Minimum pontszám: 1.00")
    if ct_w:
        lines.append(_wrap_list("Formátumszorzók: ", [f"{k}={float(v):.2f}" for k, v in ct_w.items()]))
    if decay:
        lines.append(_wrap_list("Frissességi szorzók: ", [f"{k}={float(v):.2f}" for k, v in decay.items()] + [f"nincs_dátum={float(aw.get('freshness_bonus_recent', 1.0)):.2f}"]))

    tb = sorted((aw.get("topic_boosts") or {}).items(), key=lambda x: float(x[1]), reverse=True)
    tp = sorted((aw.get("topic_penalties") or {}).items(), key=lambda x: float(x[1]))
    lines.append("")
    lines.append(_wrap_list(f"Pozitív kulcsszavak (topic_boosts, {len(tb)} db): ", [f"{k} (+{float(v):.2f})" for k, v in tb]) if tb else "Pozitív kulcsszavak: (üres)")
    lines.append(_wrap_list(f"Negatív kulcsszavak (topic_penalties, {len(tp)} db): ", [f"{k} ({float(v):.2f})" for k, v in tp]) if tp else "Negatív kulcsszavak: (üres)")

    lines.append("")
    lines.append("Kizáró szavak, URL-részek és regex szűrők:")
    groups: Dict[tuple, List[str]] = defaultdict(list)
    for c in cats:
        ex_k = [str(x) for x in (c.get("exclude_keywords") or [])]
        if ex_k: groups[tuple(ex_k)].append(str(c.get("type")))
    for kws, tlist in groups.items():
        tn = ", ".join(tlist)
        lines.append(_wrap_list(f"  [{tn}] kizárás ({len(kws)} db): ", list(kws)))
    any_pat = False
    for c in cats:
        ct = str(c.get("type"))
        ex_u = [str(x) for x in (c.get("exclude_url_parts") or [])]
        ex_p = [str(x) for x in (c.get("exclude_patterns") or [])]
        if ex_u: lines.append(_wrap_list(f"  [{ct}] url_kizárás: ", ex_u))
        if ex_p: any_pat = True; lines.append(_wrap_list(f"  [{ct}] minta (regex): ", ex_p))
    if not any_pat: lines.append("  [regex minta]: (nincs aktív regex szűrő)")
    cli = _cli_prefix()
    lines.extend(["  -> kizárás: a címben (sportnál a címben + összefoglalóban) szereplő tiltott kifejezés pontozás előtt kizárja a tételt.", "  -> url_kizárás: ha a cikk URL útvonalában szerepel a részlet (pl. /kizart-rovat/), a tétel kimarad.", "  -> minta (regex): szóhatáros szabály az exclude_patterns alatt (pl. \\bszó\\w*\\b), hogy ne tiltson részsztringet.", "", "Képlet: Pont = max(1, (alap × formátumszorzó × frissesség × 3) + kulcsszavak)", "Formátumszorzók módosítása:", "  A szorzó a tartalomtípus súlyát állítja a képletben (új típus is megadható, 0.10–5.00 között).", "  Egyedi forrás alapértelmezett típusa a config/interests.yaml preferred_format (fmt) mezőjében állítható.", f"  Paranccsal:  {cli} --set-format TÍPUS:SÚLY", "  Kézzel:      config/interests.yaml -> algorithm_weights.content_type_weights", "", "Bemásolható parancsok (hideg terminálból indítva):", "  [Forrás alap súlyának ±0.01 módosítása a napi riport sorszámai alapján]", f"    {cli} --feedback 1 3 --dislike 2 4", "  [Pozitív kulcsszó felvétele (alap +1.00 pt) / törlése csak innen]", f"    {cli} --add-boost SZÓ[:SÚLY]", f"    {cli} --remove-boost SZÓ", "  [Negatív kulcsszó felvétele (alap -2.00 pt) / törlése csak innen]", f"    {cli} --add-penalty SZÓ[:SÚLY]", f"    {cli} --remove-penalty SZÓ", "  [Tiltószó (kizárás) felvétele / törlése csak innen kategóriánként]", f"    {cli} --add-exclude SZÓ --cat KATEGÓRIA", f"    {cli} --remove-exclude SZÓ --cat KATEGÓRIA", "  [Törlés mindhárom listából egyszerre / aktív profil megtekintése]", f"    {cli} --remove-kw SZÓ", f"    {cli} --profile", "", "Források felvétele / törlése (YouTube, hírportál, podcast):", "  [Hírportál RSS felvétele (--lang hu/en, --aff kezdő súly, --fmt formátum)]", f"    {cli} --add-source \"Név\" \"RSS_URL\" --cat domestic --lang hu --aff 1.0", "  [Podcast RSS felvétele]", f"    {cli} --add-source \"Név\" \"PODCAST_RSS_URL\" --cat podcast --lang hu --aff 1.0", "  [YouTube-csatorna felvétele (@handle, UC... ID, videó- vagy playlist-URL)]", f"    {cli} --add-source \"Név\" \"@handle_vagy_UC_ID_vagy_YT_URL\" --cat youtube --aff 1.0", "  [Meglévő forrás törlése név, URL vagy ID alapján]", f"    {cli} --remove-source \"Név\" --cat KATEGÓRIA", "  (--cat opcionális; --remove-exclude alapból minden kategóriában keres; --no-verify kihagyja az élő ellenőrzést.)"])
    return lines


def run_reporter_agent(
    curated: Dict[str, Any],
    mode_label: str,
    output_dir: str = "output",
    suffix: str = "",
    fixtures: List[Dict[str, str]] | None = None,
    config_path: str = "config/interests.yaml",
    feed_warnings: List[Dict[str, str]] | None = None,
) -> Path:
    tx_p = get_dated_path(output_dir, suffix, "txt")
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    fresh = curated.get("fresh_items", [])
    cfg, cfg_err = _load_config(config_path=config_path)
    fx_cfg = cfg.get("fixtures") or {}
    sep_main, sep_sub = "=" * 86, "-" * 86
    tx = [
        sep_main,
        f"MY OWN ALGORITHM – NAPI HÍRFOLYAM | {now}",
        f"Motor: {mode_label}",
        f"Összesített új tétel: {len(fresh)} db",
        f"Visszajelzés (±0.01 alap): {_cli_prefix()} --feedback 1 3 5 --dislike 2 4",
        sep_main,
    ]
    if feed_warnings:
        tx.append(f"[FIGYELEM] Elérhetetlen vagy üres források ({len(feed_warnings)} db):")
        for w in feed_warnings:
            cat_lbl = str(w.get("category") or w.get("cat_type") or "-")
            src_lbl = str(w.get("source") or "-")
            rsn = str(w.get("reason") or "ismeretlen hiba")
            tx.append(f"  • {src_lbl} [{cat_lbl}] — {rsn}")
        tx.append(sep_sub)
    by_cat: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for it in fresh:
        by_cat[it["category"]].append(it)
    idx = 0
    sport_rendered = False
    for cname, rows in by_cat.items():
        tx.extend(["", f">>> {cname.upper()} ({len(rows)} db)", sep_sub])
        if any(r.get("cat_type") == "sports" for r in rows):
            _append_sports_block(tx, fixtures, fx_cfg)
            sport_rendered = True
        for it in rows:
            idx += 1
            tl = _TYPE_HU.get(it.get("content_type", ""), it.get("content_type", ""))
            tx.append(f"{idx:02d}. [{it['score']:>5.2f} pt] {it['title']}")
            tx.append(f"    Forrás: {it['source_label']} • {tl}")
            if it.get("score_breakdown", "").strip():
                tx.append(textwrap.fill(it["score_breakdown"], width=86, initial_indent="    Szorzó: ", subsequent_indent="            "))
            if it.get("summary", "").strip():
                tx.append(_wrap(it["summary"], indent="    Lényeg: "))
            tx.append(f"    Link:   {it['url']}")
            tx.append("")

    warn_by_cat: Dict[str, int] = defaultdict(int)
    for w in feed_warnings or []:
        ct = str(w.get("cat_type") or "")
        if ct:
            warn_by_cat[ct] += 1
    for c in cfg.get("categories") or []:
        ct = str(c.get("type") or "")
        cn = str(c.get("name") or ct)
        if ct == "sports" or cn in by_cat:
            continue
        wc = warn_by_cat.get(ct, 0)
        if ct in ("youtube", "podcast") or wc > 0:
            tx.extend(["", f">>> {cn.upper()} (0 db új tétel)", sep_sub])
            tot_c = len(c.get("sources") or [])
            if wc > 0:
                tx.append(f"  • [FIGYELEM] {wc}/{tot_c} forrás elérhetetlen vagy üres volt (részletek a fejlécben).")
            else:
                tx.append("  • Az elmúlt 24 órában nem jelent meg új tétel.")
            tx.append("")
    if not sport_rendered:
        sport_name = next(
            (str(c.get("name") or "") for c in (cfg.get("categories") or []) if c.get("type") == "sports"),
            "Sport",
        )
        tx.extend(["", f">>> {sport_name.upper()} (0 db új hír)", sep_sub])
        _append_sports_block(tx, fixtures, fx_cfg)

    tx.extend(_build_sources_footer(cfg, cfg_err, sep_main, sep_sub))
    tx_p.write_text("\n".join(tx) + "\n", encoding="utf-8")
    return tx_p
