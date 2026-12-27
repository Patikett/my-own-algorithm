# Felhasználói kézikönyv - My Own Algorithm

> Megjegyzés: A dokumentáció és a projekt kódja AI (Gemini) segítségével készült.

## 1. Működés és adatvédelem
- **Privát konfiguráció:** Másold át a `config/interests.example.yaml` sablont `config/interests.yaml` névre. Minden személyes forráslista, kulcsszó, kizáró minta, szivárgás-ellenőrzési szabály, promószűrő, sportmenetrend-forrás, súlyozás, napló, `.env` és riport (`output/*.txt`) a `.gitignore` miatt nem kerül verziókövetésbe.
- **Alapértelmezett helyi ág (`local`, 0 Ft):** Közvetlen RSS / Podcast / YouTube Atom feedek + helyi Ollama modell (`modelfile.md`), kizárólag `.txt` kimenettel (a jelentés végén az aktív források, szorzók, kulcsszavak, szűrők és bemásolható parancsok listájával) és opcionális e-mail küldéssel (`--email`).
- **Felhős ág (`gemini`, csak kézi indítással):** Google Cloud ADC kizárólag `--engine gemini` kapcsolóval.
- **Duplikáció- és minőségvédelem:** URL-normalizálás + 7 napos cím- és kategória-közi témaduplikáció-szűrés (`data/feed_history.db`), mondathatáros kivonatvágás, forrásonkénti korlát (általánosan max. 2 tétel/forrás, kategóriánként tovább szűkíthető), valamint bekapcsolt helyi fordításnál (`summarize_short_or_foreign: true`) idegenkarakter-, szivárgás- és szám-ellenőrzés.

## 2. Parancssori kapcsolók (`main.py`)
- `--dry-run`: Konfiguráció, forrásszám és SQLite száraz ellenőrzése.
- `--simulate`: Offline szimulációs teszt mintaadatokkal (adatbázis-írás és költség nélkül).
- `--check-sources`: Minden RSS/YouTube forrás és legfrissebb cikklink élő HTTP ellenőrzése (0 Ft).
- `--email`: A generált `.txt` riport elküldése e-mailben (`.env` vagy `ALGO_EXTRA_ENV_FILE` SMTP-beállításokkal).
- `--feedback N [N ...]` / `--dislike N [N ...]`: Forrás alap súlyának közvetlen módosítása (`+0.01` / `-0.01`) a napi riport sorszámai alapján a `config/interests.yaml` fájlban.
- `--set-format TÍPUS:SÚLY`: Formátumszorzó módosítása vagy új típus felvétele (0.10–5.00 között).
- `--add-boost SZÓ[:SÚLY]` / `--add-penalty SZÓ[:SÚLY]`: Pozitív (alap `+1.00`) vagy negatív (alap `-2.00`) kulcsszó felvétele/módosítása.
- `--add-exclude SZÓ --cat KATEGÓRIA`: Kizáró szó hozzáadása (`podcast`, `domestic`, `youtube`, `international`, `sports`, `all`, vagy vesszővel pl. `cat1,cat2`).
- `--remove-kw SZÓ`: Kulcsszó eltávolítása a pozitív, negatív és kizáró listákból.
- `--remove-boost SZÓ` / `--remove-penalty SZÓ` / `--remove-exclude SZÓ`: Törlés célzottan csak a pozitív, negatív vagy kizáró listából (utóbbinál opcionális `--cat`).
- `--add-source NÉV FORRÁS`: YouTube-csatorna (`@handle`, `UC...`, videó/playlist URL), hírportál vagy podcast RSS felvétele (opcionális: `--cat`, `--fmt`, `--aff`, `--lang`, `--no-verify`).
- `--remove-source NÉV`: Forrás törlése név, URL vagy ID alapján (opcionális `--cat` szűkítéssel).
- `--profile`: Aktív forrássúlyok, formátumszorzók, kulcsszavak és naplózott szavazatszám áttekintése.
- `--no-ai-summary`: Helyi AI összefoglaló kihagyása (villámfutás).
- `--engine {local,gemini}` / `--no-fallback` / `--local-model` / `--max-per-cat` / `--suffix` / `--config` / `--output-dir`: Futási motor és kimeneti finomhangolás.

## 3. A súlyozás működése és állíthatósága
A napi pontszám képlete: `Pont = max(1, (alap × formátumszorzó × frissesség × 3) + kulcsszavak)`. Minden tétel alatt megjelenik a tételes `Szorzó:` levezetés.

### A) Forrássúly-szavazás és kulcsszókezelés parancsokkal
- **Tetsző forrás erősítése (`+0.01`):** `python3 main.py --feedback 1 3 5`
- **Kevésbé érdekes forrás gyengítése (`-0.01`):** `python3 main.py --dislike 2 8`
- **Kombinált visszajelzés:** `python3 main.py --feedback 1 4 7 --dislike 2 9`
- **Formátumszorzó állítása:** `python3 main.py --set-format TÍPUS:SÚLY`
- **Kulcsszavak állítása:** `python3 main.py --add-boost kulcsszó:2.5`, `--add-penalty zaj:-3.0`, `--add-exclude kizárás --cat domestic`, `--remove-kw régi_szó`
- **Aktuális profil megtekintése:** `python3 main.py --profile`
- A szavazatok közvetlenül a `config/interests.yaml` adott forrásának `affinity` értékét frissítik (`0.10–3.00` között), kulcsszót nem módosítanak automatikusan; a szavazásnapló a `data/feedback_log.jsonl` fájlba kerül.

### B) Kézi finomhangolás (`config/interests.yaml`)
- **`affinity`** (forrásonként, ajánlott induló érték `1.00`): Alap forrássúly; magasabb érték = a forrás elemei előrébb kerülnek.
- **`content_type_weights`**: Formátum-szorzók (`podcast`, `video_report`, `deep_analysis`, `youtube_video`, `youtube_short`, `sports_update`, `short_news`, `interview`, `opinion`, `explainer`, `live_stream`, `newsletter`, vagy egyedi kulcs).
- **`freshness_decay` / `freshness_bonus_recent`**: Időalapú lecsengés (`under_6h`, `under_24h`, `under_72h`, `older`) és dátum nélküli tételek szorzója (`nincs_dátum`).
- **`topic_boosts` / `topic_penalties`**: Pozitív/negatív pontszám kulcsszavakra (pl. tényalapú elemzések emelése, hatásvadász kifejezések büntetése).
- **`max_items` / `max_per_source` / `max_age_hours`** (kategóriánként): Darabszám-, diverzitás- és időablak-korlátok (pl. 24 órás hírablak).
- **`exclude_url_parts` / `exclude_keywords` / `exclude_patterns`**: Kategóriánkénti útvonal-, kulcsszó- és regex-alapú kizárások.
- **`summary_leak_rules` / `promo_stop_markers` / `promo_prefix_patterns` / `fixtures`**: Privát fordítási szivárgás-ellenőrzési szabályok, promólevágó minták és a 24 órás sportmenetrend-beállítások.
- **`max_per_source_in_cat`**: Általános forráskorlát (kódszinten legfeljebb 2 tétel/forrás, hogy egyetlen portál se uralja el a listát).

## 4. Gyakori parancsok
- `python3 main.py --check-sources`
- `python3 main.py --engine local --no-fallback --suffix daily --email`
- `python3 main.py --feedback 1 3 5 --dislike 2 8`
- `python3 main.py --set-format TÍPUS:SÚLY`
- `python3 main.py --add-boost példa:2.0 --add-exclude kizárás --cat domestic`
- `python3 main.py --profile`

- [User Guide](USER_GUIDE.en.md)
- [Felhasználói kézikönyv](USER_GUIDE.hu.md)
