# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.4.5] - 2026-12-23

### Fixed

- Article-prefix fallback: words that appear in the Quran only with the
  definite article or attached proclitics now resolve when typed without them.
  E.g. «صابرین» (normalized «صابرين») matches «ٱلصَّٰبِرِينَ / وَٱلصَّٰبِرِينَ /
  لِلصَّٰبِرِينَ» and resolves to root «صبر» (38 words, 93 verses) instead of
  «واژه یافت نشد».

## [0.4.4] - 2026-12-23

### Fixed

- Lemma fallback for word lookup: words that appear in the Quran only in an
  inflected form but are typed as the dictionary lemma now resolve. E.g.
  «استکبار» (lemma) matches the Quranic «ٱسْتِكْبَارًا» and resolves to root
  «كبر» instead of returning «یافت نشد». Added `segments(lemma_norm)` index.

## [0.4.3] - 2026-12-19

### Changed

- New, shorter `/start` welcome message with steps and the analysis philosophy:
  Quran only, Arabic (not translation), and same-root words share one core
  meaning. The cold-start «first reply may take a minute» sentence is removed.
  When `/analyze` is available, one line about it is appended.
- Activity logging is always on for all users: full user info (username, name,
  user id), Tehran time, message content and outcome are posted to the channel
  for every private incoming message. The user-facing privacy notice and the
  `ACTIVITY_LOG_IDENTIFIERS` / `ACTIVITY_LOG_HASH_SALT` options and startup test
  message are removed; replies are not logged.

## [0.4.2] - 2026-12-18

### Changed

- Activity log identifiers default to `full` (username, name, user id), as
  requested for the owner's log channel; `hash` and `none` remain available.
  The log line now labels Tehran time (`زمان (تهران): ...`) and keeps up to 500
  characters of the incoming message.
- Log sending is synchronous and records `last_ok`/`last_error`; on startup the
  bot sends a test message «لاگ فعالیت فعال شد» to the configured channel.
- `/healthz` exposes `activity_log`, `activity_ok` and `activity_error` (short
  error description without the token) so channel logging can be verified
  without reading server logs.

## [0.4.1] - 2026-12-15

### Changed

- The chat prompt now asks the chatbot to end with a section «سه واژه برای
  مطالعهٔ بیشتر» naming up to three Quranic words that are synonymous,
  complementary or antonymous to the searched root, with a sample «سوره:آیه»
  reference and no analysis — so the user can ask the bot about them later.

### Removed

- Bot-computed co-occurrence suggestions: the report's «پیشنهاد ادامهٔ پژوهش»
  section, the extra bot hint message, `src/semantic_hints.py` and the
  `segments(root, surah, ayah)` index are removed. The bot no longer computes
  or sends any suggestions itself.

## [0.4.0] - 2026-12-14

### Added

- Data-only root suggestions: after each report the bot sends up to three
  co-occurring roots, and the report's last part documents each with its shared
  verse count, total verse count and one example verse. Ranking is Jaccard
  similarity over verse sets; only roots with a content word (noun/verb/
  adjective/proper noun) in the shared verses are eligible, and roots covering
  more than 800 verses are skipped as uninformative. No external thesaurus,
  semantic label or model guess is used.
- Optional activity log to a Bale channel (`ACTIVITY_LOG_CHAT_ID`): Tehran
  timestamp, chat, message, root, word/verse/part counts, duration and outcome.
  `/id` returns a chat id and forwarding a channel post to the bot reveals the
  channel id. Identity modes `none|hash|full` (default `hash`); when logging is
  enabled, `/start` prints a privacy notice.
- `segments(root, surah, ayah)` index with a data-validation check, cutting
  co-occurrence lookups to roughly 10–40 ms (previously seconds).

### Changed

- The chat prompt now points to the report's «پیشنهاد ادامهٔ پژوهش» section and
  forbids suggesting words from outside the attached file.

## [0.3.0] - 2026-12-07

### Added

- Multi-part reports: reports larger than `REPORT_PART_MAX_CHARS` (default
  36,000 characters) are split into `part k of n` files. Every part carries the
  same report ID, its part number, the verse range and count it contains, and a
  unique end marker (`RPT-XXXXXXXX-Pk`). No verse is ever split across parts and
  every verse appears exactly once.
- The chat prompt is part-aware: it names the part count and report ID, requires
  the assistant to list received parts, sum their verse counts against the
  declared total and verify each part's end marker, and forbids starting the
  analysis while a part is missing or truncated.
- Single-file reports also carry the report ID and a coverage-check instruction,
  so truncation by a chat app can be detected even without splitting.
- `docs/CHATBOT_GUIDE.md`: how to hand multi-part reports to DeepSeek, ChatGPT
  and Gemini, and how to verify the assistant actually saw every verse.
- Optional in-bot analysis: `/analyze` (or `/تحلیل`) sends the current report to
  DeepSeek on NVIDIA NIM when `NVIDIA_API_KEY` is set, with a clean failure path
  when the key, model or size limit is a problem.

### Changed

- `/analyze` now feeds all report parts to the model; the automatic analysis
  prompt stays single-file because the joined text is sent in one request.

## [0.2.1] - 2026-11-22

### Fixed

- Hamza-tolerant word matching: standalone hamza (`ء`) and combining hamza
  spellings no longer split the same word, so inputs such as «آیه»، «آیات» and
  «آیٰت» resolve correctly. The report now also shows a sample lemma for the
  root (e.g. `ايي` → `ءَايَة`).
- Persian «آیت/ایت» no longer silently resolves to the Arabic imperative
  «ٱئْتِ» (root أتى); the bot offers both roots and lets the user choose.
- Added an indexed `norm_loose` column to keep hamza-tolerant lookups fast.

### Changed

- The copy-ready chat prompt requires a critical self-review: it must list
  verses that fit the proposed core meaning less well or appear to conflict,
  explain them with citations, and revise the hypothesis instead of forcing it.

## [0.2.0] - 2026-11-06

### Added

- After each report, the bot sends a copy-ready Persian chat prompt tailored to
  the resolved root and input word. It instructs the assistant to treat
  same-root words as semantically related, interpret the Quran by the Quran,
  rely only on the attached report, and explain practice and consequences with
  verse citations.

### Fixed

- Research scripts (`derive_buckwalter.py`, `find_ambiguous.py`, `show_ayah.py`)
  no longer hard-code an absolute local path; they resolve `data/` from the
  repository root, so the project works in any folder name.

### Changed

- Documentation restructured: `README.md` is now a concise overview; deployment
  details moved to `docs/DEPLOYMENT.md`, and the AI-workflow guide was shortened.
- Added `AGENTS.md`, `opencode.jsonc`, and a `/verify` command for token-efficient
  agent work.
- Data/licence facts now have a single source of truth in
  `THIRD_PARTY_NOTICES.md`.

### Security

- Webhook URLs are redacted in logs and CLI output so the secret path segment is
  no longer exposed (`redact_secret_url`).

### Added

- Webhook deployment mode (`server.py`) for free, trigger-based hosting on
  Render: Bale wakes the service on each message instead of 24/7 polling.
- `setWebhook` / `deleteWebhook` / `getWebhookInfo` in the Bale client.
- `scripts/set_webhook.py` to register, inspect, or remove the webhook.
- `render.yaml` Blueprint (free plan, Frankfurt, build-time database creation).
- Duplicate `update_id` suppression and a friendly "session expired" message.
- `/healthz` endpoint plus `WEBHOOK_SECRET`, `PUBLIC_BASE_URL`, and `PORT`
  settings.

### Changed

- `MSG_START` now tells users that the first reply after an idle period may take
  up to about a minute.
- `app.py` refuses to start in polling mode while a webhook is registered
  (`--force` removes it), to avoid disabling a production deployment by accident.
- SQLite connection can now be used from the webhook server's worker threads.

## [0.1.0] — 2026-10-30

### Added

- Initial public release of QuranA (قرآنا).
- Bale messenger bot: receives a word, resolves its Arabic root, searches the
  Quran, and sends a UTF-8 `.txt` report.
- Root resolution based on Quranic Arabic Corpus 0.4 (roots, lemmas, POS).
- Quran text from Tanzil Uthmani 1.1, aligned verse-by-verse with the corpus.
- Ambiguity handling with numbered root choices.
- Duplicate-free, sorted verse lists and distinct word-form statistics.
- CLI: `scripts/download_data.py`, `prepare_data.py`, `validate_data.py`.
- Test suite covering normalization, root resolution, search, report
  generation, bot flows, failure handling, and user isolation.
- Documentation for data provenance, licensing, and local setup.
