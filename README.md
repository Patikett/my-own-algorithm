# My Own Algorithm

Multi-agent personalized daily news and recommendation system with dual execution branches: a zero-cost **Local AI + Direct RSS/YouTube Atom** branch (default) and an opt-in **Google Cloud ADC (`gemini`)** branch. Features single-source-of-truth YAML config (`config/interests.yaml`), `±0.01` source affinity voting (`--feedback`, `--dislike`), format and keyword management CLI (`--set-format`, `--add-boost`, `--add-penalty`, `--add-exclude`, `--remove-kw`, `--profile`), transparent per-item score breakdowns (no hidden priority bonuses), URL + 7-day title and cross-category topic deduplication, optional local AI summary translation with leak/numeric guards (or original-language pass-through with sentence-boundary trimming), live source validation (`--check-sources`), configurable 24-hour sports fixtures, optional SMTP email delivery (`--email`), and `.txt`-only reports ending with all active sources, multipliers, keywords, filters, and copy-pasteable CLI commands.

## Privacy & Personal Configuration
- Personal source lists, topic keywords, regex exclusion patterns, summary leak-guard rules, outlet promo markers, sports fixture endpoints, weights, history databases, feedback logs, and generated reports are strictly excluded via `.gitignore` (`config/interests.yaml`, `data/`, `output/`, `.env`).
- Copy `config/interests.example.yaml` to `config/interests.yaml` locally to define private sources, filters, fixtures, and tuning parameters.
- No personal email addresses, credentials, media names, or private keywords belong in tracked code or documentation; store optional secondary environment file paths in `ALGO_EXTRA_ENV_FILE` inside `.env`.

## Directory Structure

```text
my-own-algorithm/
├── config/
│   └── interests.example.yaml # Anonymized template for categories, sources, filters, fixtures, and weights
├── src/
│   ├── agents/
│   │   ├── collector.py       # Agent 1: Parallel RSS/Atom feed reader (6 workers) & opt-in AI search
│   │   ├── curator.py         # Agent 2: Dedup, filtering, scoring breakdown, leak/numeric guards, ±0.01 votes & CLI
│   │   └── reporter.py        # Agent 3: Plain-text (.txt) report & active sources/multipliers/keywords/filters footer
│   ├── client.py              # Google Cloud Vertex AI (ADC) client initialization
│   ├── ddg_search.py          # Web search wrapper (ddgs / optional Tavily API)
│   ├── local_llm.py           # Ollama profiles (custom-modelfile, local-cpu) & JSON parsing
│   ├── mailer.py              # Optional SMTP email delivery (.env / ALGO_EXTRA_ENV_FILE)
│   ├── source_manager.py      # Add/remove YouTube, news portal & podcast sources via CLI
│   ├── rss_fetcher.py         # RSS/RDF/YouTube Atom reader, HTTP check, promo stripper, sentence trim & 24h fixtures
│   └── storage.py             # Local SQLite history with URL + 7-day normalized title dedup (data/feed_history.db)
├── output/                    # Daily dated .txt feed reports (git-ignored)
├── data/                      # Local SQLite DB, last_feed.json & feedback_log.jsonl (git-ignored)
├── main.py                    # CLI entrypoint orchestrating the 3-agent pipeline & format/keyword/profile commands (Python 3.10+)
├── modelfile.md               # Reference guide for local Ollama model and ADC interactions
├── requirements.txt           # Python package dependencies
├── .gitignore                 # Exclusion rules for private config, secrets, data/, and output/
├── LICENSE                    # MIT License
├── README.md                  # Repository overview and architecture
├── USER_GUIDE.en.md           # English user guide
└── USER_GUIDE.hu.md           # Hungarian user guide (Felhasználói kézikönyv)
```

## License

This project is licensed under the [MIT License](LICENSE).

> Note: Code and documentation in this repository were generated with AI assistance (Gemini).

- [User Guide](USER_GUIDE.en.md)
- [Felhasználói kézikönyv](USER_GUIDE.hu.md)
