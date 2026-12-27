# User Guide - My Own Algorithm

> Note: This guide and project code were generated with AI assistance (Gemini).

## 1. Setup & Privacy
- **Private Configuration:** Copy `config/interests.example.yaml` to `config/interests.yaml`. All personal sources, keywords, regex filters, leak-guard rules, promo markers, sports fixture endpoints, weights, logs, `.env`, and generated `.txt` reports are git-ignored.
- **Local Branch (`local`, default, zero-cost):** Direct RSS / Podcast / YouTube Atom feeds + local Ollama model (`modelfile.md`), `.txt`-only output (with active sources, multipliers, keywords, filters, and copy-pasteable CLI commands in the footer), and optional email delivery (`--email` via `.env` or `ALGO_EXTRA_ENV_FILE`).
- **Cloud Branch (`gemini`, manual opt-in):** Google Cloud ADC triggered only via `--engine gemini`.
- **Deduplication & Guards:** URL normalization plus 7-day normalized title and cross-category topic deduplication (`data/feed_history.db`), sentence-boundary excerpt trimming, per-source diversity caps (max 2 per source globally, further tunable per category), and foreign-character, leak-rule, and numeric checks when local AI translation is enabled (`summarize_short_or_foreign: true`).

## 2. Weight Tuning & Commands
Score formula: `Score = max(1, (affinity * content_type_weight * freshness_factor * 3) + keywords)`. Each item displays its full calculation breakdown.
- **Source affinity voting (`±0.01`):** `python3 main.py --feedback 1 3 5 --dislike 2 8` (updates the affinity value of each source directly in `config/interests.yaml` within `0.10-3.00`, does not auto-alter keywords, and logs votes in `data/feedback_log.jsonl`).
- **Format multiplier CLI:** `--set-format TYPE:WEIGHT` (updates or adds a format multiplier in `0.10-5.00`).
- **Keyword management CLI:** `--add-boost WORD[:WEIGHT]` (default `+1.00`), `--add-penalty WORD[:WEIGHT]` (default `-2.00`), `--add-exclude WORD --cat {podcast|domestic|youtube|international|sports|all}` (or comma-separated, e.g. `cat1,cat2`), `--remove-boost WORD`, `--remove-penalty WORD`, `--remove-exclude WORD` (optional `--cat`), and `--remove-kw WORD` (removes from all lists).
- **Source management CLI:** `--add-source NAME SOURCE` (RSS URL, `@handle`, `UC...`, or YT URL; optional `--cat`, `--fmt`, `--aff`, `--lang`, `--no-verify`) and `--remove-source NAME` (optional `--cat`).
- **Inspect active profile (sources, formats, keywords):** `python3 main.py --profile`
- **Offline / live checks:** `--dry-run`, `--simulate`, `--check-sources`, `--no-ai-summary`, `--max-per-cat`, `--suffix`, `--config`, `--output-dir`.
- **Manual tuning (`config/interests.yaml`):** Edit `affinity` (source baseline, e.g. `1.00`), `content_type_weights` (`podcast`, `video_report`, `deep_analysis`, `youtube_video`, `youtube_short`, `sports_update`, `short_news`, `interview`, `opinion`, `explainer`, `live_stream`, `newsletter`, or custom keys), `freshness_decay` / `freshness_bonus_recent`, `topic_boosts` / `topic_penalties`, `max_items`, `max_per_source`, `max_age_hours`, `exclude_url_parts`, `exclude_keywords`, `exclude_patterns`, `summary_leak_rules`, `promo_stop_markers`, `promo_prefix_patterns`, `fixtures`, and `max_per_source_in_cat`.

## 3. Common Commands
- `python3 main.py --check-sources`
- `python3 main.py --engine local --no-fallback --suffix daily --email`
- `python3 main.py --feedback 1 3 5 --dislike 2 8`
- `python3 main.py --set-format TYPE:WEIGHT`
- `python3 main.py --add-boost example:2.0 --add-exclude noise --cat domestic`
- `python3 main.py --profile`

- [User Guide](USER_GUIDE.en.md)
- [Felhasználói kézikönyv](USER_GUIDE.hu.md)
