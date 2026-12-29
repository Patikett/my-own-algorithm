import argparse, os, yaml
from datetime import datetime, timezone
from src.agents.collector import run_collector_agent
from src.agents.curator import apply_feedback, get_profile_report, manage_formats, manage_keywords, remove_scoped_keywords, run_curator_agent
from src.agents.reporter import get_dated_path, run_reporter_agent
from src.client import get_genai_client
from src.local_llm import resolve_local_profile, resolve_web_backend
from src.mailer import send_feed_email
from src.rss_fetcher import configure_rss_fetcher, fetch_next_24h_fixtures
from src.source_manager import manage_sources
from src.storage import FeedStorage


def main() -> None:
    p = argparse.ArgumentParser(description="My Own Algorithm - Magyar nyelvű, többügynökös napi hír- és ajánlórendszer")
    p.add_argument("--simulate", action="store_true", help="Offline szimulációs teszt (valódi hálózat és költség nélkül)")
    p.add_argument("--check-sources", action="store_true", help="Minden RSS/YouTube forrás élő HTTP ellenőrzése (0 Ft)")
    p.add_argument("--dry-run", action="store_true", help="Konfiguráció, források és SQLite ellenőrzése éles futás nélkül")
    p.add_argument("--feedback", type=int, nargs="+", help="Like sorszámok: +0.01 a forrás alap súlyához")
    p.add_argument("--dislike", type=int, nargs="+", help="Dislike sorszámok: -0.01 a forrás alap súlyához")
    p.add_argument("--add-boost", nargs="+", metavar="SZÓ[:SÚLY]", help="Pozitív kulcsszó felvétele/módosítása (alap: +1.00)")
    p.add_argument("--add-penalty", nargs="+", metavar="SZÓ[:SÚLY]", help="Negatív kulcsszó felvétele/módosítása (alap: -2.00)")
    p.add_argument("--add-exclude", nargs="+", metavar="SZÓ", help="Kizáró szó felvétele a --cat által jelölt kategóriába")
    p.add_argument("--cat", default=None, help="Célkategória --add-exclude / --remove-exclude / --add-source / --remove-source esetén (podcast, domestic, youtube, international, sports, all vagy vesszővel pl. domestic,youtube)")
    p.add_argument("--set-format", nargs="+", metavar="TÍPUS:SÚLY", help="Formátumszorzó állítása (pl. TÍPUS:SÚLY)")
    p.add_argument("--add-source", action="append", nargs=2, metavar=("NÉV", "FORRÁS"), help="Forrás felvétele (RSS URL, @handle, UC... vagy YT link)")
    p.add_argument("--remove-source", nargs="+", metavar="NÉV", help="Forrás törlése név, URL vagy ID alapján")
    p.add_argument("--fmt", default=None, help="Formátum --add-source esetén")
    p.add_argument("--aff", type=float, default=None, help="Kezdő alap súly --add-source esetén (alap: 1.00)")
    p.add_argument("--lang", default=None, help="Forrás nyelve --add-source esetén (alap: hu)")
    p.add_argument("--no-verify", action="store_true", help="Élő ellenőrzés kihagyása --add-source esetén")
    p.add_argument("--remove-boost", nargs="+", metavar="SZÓ", help="Csak pozitív kulcsszó törlése (topic_boosts)")
    p.add_argument("--remove-penalty", nargs="+", metavar="SZÓ", help="Csak negatív kulcsszó törlése (topic_penalties)")
    p.add_argument("--remove-exclude", nargs="+", metavar="SZÓ", help="Csak tiltószó törlése (exclude_keywords)")
    p.add_argument("--remove-kw", nargs="+", metavar="SZÓ", help="Kulcsszó törlése a pozitív, negatív és kizáró listákból")
    p.add_argument("--profile", action="store_true", help="Aktív forrássúlyok, kulcsszavak és szavazatszám áttekintése")
    p.add_argument("--email", action="store_true", help="Az elkészült TXT riport elküldése e-mailben is")
    p.add_argument("--no-ai-summary", action="store_true", help="Helyi AI összefoglaló kihagyása (villámfutás)")
    p.add_argument("--engine", choices=["gemini", "local"], default=None, help="Keresési ág: local (alapértelmezett, 0 Ft) vagy gemini (csak kézi ADC indításhoz)")
    p.add_argument("--no-fallback", action="store_true", help="Automatikus motorváltás tiltása")
    p.add_argument("--local-model", default=None, help="Helyi Ollama modell felülírása")
    p.add_argument("--max-per-cat", type=int, default=None, help="Kategóriánkénti elemszám korlát")
    p.add_argument("--suffix", default="", help="Riport fájlnév utótag")
    p.add_argument("--config", default="config/interests.yaml", help="YAML konfigurációs fájl")
    p.add_argument("--output-dir", default="output", help="Riportok célmappája")
    args = p.parse_args()

    if args.profile:
        print(get_profile_report(config_path=args.config))
        return
    if args.feedback or args.dislike:
        print("[VISSZAJELZÉS] Forrás alap súlyának frissítése (±0.01 a config/interests.yaml-ban):")
        for m in apply_feedback(args.feedback or [], args.dislike or [], config_path=args.config):
            print(f"  - {m}")
        return
    if args.add_source or args.remove_source:
        print("[FORRÁSOK] Konfiguráció frissítése:")
        for m in manage_sources(config_path=args.config, add_source=args.add_source, remove_source=args.remove_source, cat_scope=args.cat, fmt=args.fmt, aff=args.aff, src_lang=args.lang, verify=not args.no_verify):
            print(f"  - {m}")
        if not (args.set_format or args.add_boost or args.add_penalty or args.add_exclude or args.remove_kw or args.remove_boost or args.remove_penalty or args.remove_exclude):
            return
    if args.set_format:
        print("[FORMÁTUMOK] Konfiguráció frissítése:")
        for m in manage_formats(config_path=args.config, set_format=args.set_format):
            print(f"  - {m}")
        if not (args.add_boost or args.add_penalty or args.add_exclude or args.remove_kw or args.remove_boost or args.remove_penalty or args.remove_exclude):
            return
    if args.remove_boost or args.remove_penalty or args.remove_exclude:
        print("[KULCSSZÓ-TÖRLÉS] Konfiguráció frissítése:")
        for m in remove_scoped_keywords(config_path=args.config, remove_boost=args.remove_boost, remove_penalty=args.remove_penalty, remove_exclude=args.remove_exclude, cat_scope=args.cat or "all"):
            print(f"  - {m}")
        if not (args.add_boost or args.add_penalty or args.add_exclude or args.remove_kw):
            return
    if args.add_boost or args.add_penalty or args.add_exclude or args.remove_kw:
        print("[KULCSSZÓK] Konfiguráció frissítése:")
        for m in manage_keywords(
            config_path=args.config,
            add_boost=args.add_boost,
            add_penalty=args.add_penalty,
            add_exclude=args.add_exclude,
            cat_scope=args.cat or "domestic",
            remove_kw=args.remove_kw,
        ):
            print(f"  - {m}")
        return

    with open(args.config, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    configure_rss_fetcher(cfg)
    st = cfg.get("settings", {})
    weights = cfg.get("algorithm_weights", {})
    cats = cfg.get("categories", [])
    lang = st.get("language", "hu")
    max_cat = args.max_per_cat or int(st.get("max_items_per_category", 8))
    max_per_src_cat = int(st.get("max_per_source_in_cat", 2))
    sum_ai = False if args.no_ai_summary else bool(st.get("summarize_short_or_foreign", True))
    engine = args.engine or os.getenv("ALGO_ENGINE") or st.get("default_engine", "local")
    fb = False if args.no_fallback else bool(st.get("fallback_enabled", False))
    mid = os.getenv("GEMINI_MODEL") or st.get("default_model", "gemini-3.5-flash-lite")
    lcfg = dict(st.get("local_llm", {}))
    if args.local_model:
        lcfg["model_override"] = args.local_model
        lcfg["model"] = args.local_model
    scfg = st.get("search", {})
    leff = lcfg.get("model_override") or os.getenv("OLLAMA_MODEL") or lcfg.get("model", "my-own-algorithm")
    lprof = resolve_local_profile(leff, lcfg, scfg)
    backend = resolve_web_backend(scfg)
    sfx = args.suffix or engine
    desc = (
        f"ADC ({mid}) + Google Search [KÉZI]"
        if engine == "gemini"
        else f"Helyi Ollama ({leff}, profil={lprof['profile_name']}) + RSS/Atom/{backend} [0 Ft]"
    )
    print(f"[KERESÉS-KONFIG] Aktív ág: {engine} | Motor: {desc} | Fallback: {fb}")
    print("[ÜGYNÖKÖK] 1. Gyűjtő (6 szál) -> 2. Kurátor (Súlyozás + 24ó ablak + Menetrend) -> 3. Riport (HU)")
    for c in cats:
        print(f"  - Kategória: {c['name']} ({len(c.get('sources', []))} forrás)")

    if args.check_sources:
        from src.rss_fetcher import check_source, verify_article_url
        ok_n, tot_n = 0, 0
        print("[FORRÁS-ELLENŐRZÉS] Élő HTTP-teszt minden forrásra (0 Ft, AI nélkül)...")
        for c in cats:
            print(f"\n== {c['name']} ==")
            for s in c.get("sources", []):
                tot_n += 1
                ok, furl, cnt, su, err = check_source(s)
                if ok:
                    ok_n += 1
                    print(f"  [OK]   {s['label']} ({cnt} db) | Feed: {furl}")
                    print(f"         Legfrissebb link [{verify_article_url(su)}]: {su}")
                else:
                    print(f"  [HIBA] {s['label']} | Ok: {err} | URL: {furl}")
        print(f"\n[ÖSSZEGZÉS] Elérhető források: {ok_n}/{tot_n}")
        return

    if args.simulate:
        now_iso = datetime.now(timezone.utc).isoformat()
        sample = [
            {"category": "Podcast Ajánló", "cat_type": "podcast", "cat_max_items": 5, "cat_max_per_source": 2, "max_age_hours": 48, "published_at": now_iso, "source_label": "Példa Podcast", "src_lang": "hu", "title": "Mélyelemző gazdasági és technológiai podcast epizód", "url": "https://example.com/demo-pod-01", "summary": "Általános szimulációs minta a Podcast szekció 1. helyre sorolásának tesztelésére.", "content_type": "podcast", "affinity": 1.0, "engine_used": "simulate"},
            {"category": "Hazai Hírportálok", "cat_type": "domestic", "cat_max_items": 5, "cat_max_per_source": 2, "max_age_hours": 48, "published_at": now_iso, "source_label": "Példa Hazai Portál", "src_lang": "hu", "title": "Gazdasági háttér és elemzés a hazai piaci trendekről", "url": "https://example.com/demo-hu-01", "summary": "Általános szimulációs minta hazai elemző cikk tesztelésére.", "content_type": "deep_analysis", "affinity": 1.0, "engine_used": "simulate"},
            {"category": "YouTube Videók", "cat_type": "youtube", "cat_max_items": 5, "max_age_hours": 48, "published_at": now_iso, "source_label": "Példa Videó Csatorna", "src_lang": "hu", "title": "Helyszíni videós riport és interjú", "url": "https://example.com/demo-yt-01", "summary": "Általános szimulációs minta videós riport súlyozásának ellenőrzésére.", "content_type": "youtube_video", "affinity": 1.0, "engine_used": "simulate"},
            {"category": "Nemzetközi Hírek", "cat_type": "international", "cat_max_items": 5, "max_age_hours": 48, "published_at": now_iso, "source_label": "Nemzetközi Hírportál", "src_lang": "en", "title": "European economy and energy market outlook", "url": "https://example.com/demo-intl-01", "summary": "Általános szimulációs minta nemzetközi gazdasági hír rangsorolására.", "content_type": "short_news", "affinity": 1.0, "engine_used": "simulate"},
            {"category": "Sport", "cat_type": "sports", "cat_max_items": 5, "max_age_hours": 48, "published_at": now_iso, "source_label": "Sport Hírportál", "src_lang": "hu", "title": "Hétvégi meccseredmények és összefoglalók", "url": "https://example.com/demo-sport-01", "summary": "Általános szimulációs minta sporthír tesztelésére.", "content_type": "sports_update", "affinity": 1.0, "engine_used": "simulate"},
        ]
        cur = run_curator_agent(
            sample, weights, FeedStorage(":memory:"),
            max_per_cat=max_cat, max_per_source_in_cat=max_per_src_cat,
            summarize_ai=False, save_last_feed=False,
        )
        tx_o = run_reporter_agent(
            cur, mode_label="SZIMULÁCIÓ (offline v0.9.20 - minta linkek)",
            output_dir=args.output_dir, suffix="sim", config_path=args.config,
        )
        print(f"[SZIMULÁCIÓ] Kész -> TXT={tx_o}")
        return

    storage = FeedStorage()
    if args.dry_run:
        feed_c = sum(1 for c in cats for s in c.get("sources", []) if s.get("rss_url") or s.get("youtube_playlist_id") or s.get("youtube_channel_id") or s.get("youtube_handle"))
        ai_c = sum(1 for c in cats for s in c.get("sources", []) if not (s.get("rss_url") or s.get("youtube_playlist_id") or s.get("youtube_channel_id") or s.get("youtube_handle")))
        print(f"[AUDIT] Összes forrás: {feed_c + ai_c} | Közvetlen feed (0 Ft): {feed_c} | AI-keresés: {ai_c} | ADC csak kézzel: {engine != 'gemini' and not fb}")
        print(f"[SZÁRAZ-TESZT] Kimenet: TXT={get_dated_path(args.output_dir, sfx, 'txt')}")
        print("[SZÁRAZ-TESZT] Konfiguráció, SQLite és 3 ügynök rendben. Kilépés.")
        return

    client = None
    if engine == "gemini" or fb:
        try:
            client = get_genai_client()
        except Exception as exc:
            if engine == "gemini" and not fb:
                raise
            print(f"[FIGYELMEZTETÉS] ADC kliens nem elérhető ({exc}).")

    feed_warnings: list = []
    raw = run_collector_agent(client, engine, fb, mid, lcfg, scfg, cats, lang, max_cat, warnings_out=feed_warnings)
    curated = run_curator_agent(
        raw, weights, storage,
        max_per_cat=max_cat, max_per_source_in_cat=max_per_src_cat,
        local_cfg=lcfg, search_cfg=scfg, summarize_ai=sum_ai, save_last_feed=True,
    )
    storage.save_items(curated["fresh_items"])
    mlabel = f"ág={engine}, fallback={fb}, helyi={leff} ({lprof['profile_name']})"
    fixtures = fetch_next_24h_fixtures(cfg.get("fixtures"))
    tx_o = run_reporter_agent(
        curated, mode_label=mlabel, output_dir=args.output_dir,
        suffix=sfx, fixtures=fixtures, config_path=args.config,
        feed_warnings=feed_warnings,
    )
    print(f"\nRiport elkészült: TXT={tx_o} (új: {len(curated['fresh_items'])} db)")
    if feed_warnings:
        wn = len(feed_warnings)
        print(f"[FIGYELEM] Elérhetetlen/üres feedek: {wn} db (részletek a riport fejlécében)")
    if args.email:
        send_feed_email(tx_o)


if __name__ == "__main__":
    main()
