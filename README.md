# AtomicAds

AtomicAds is a Python command-line application for scoring and auditing URLs against a US homebuilder advertising campaign. The campaign promotes newly constructed single-family homes and townhomes to adults aged 25+ who plan to purchase within 6–18 months.

The application combines URL evidence with match/miss history and target-list membership. It can also use fresh cached article content; fetching uncached pages is optional and disabled by default.

## 1. Project overview

AtomicAds turns URL match logs, miss logs, and a target list into explainable relevance scores and review candidates. Its scoring is URL-first: cached article content can adjust the URL score and support recommendations, but it does not replace URL evidence.

The project is intended to help a campaign operator review potential page-, section-, and site-level actions. Its outputs are decision support, not automatic targeting instructions.

## 2. Problem statement

Broad keyword matching can misclassify content when a word has different meanings in different contexts. For example, “kitchen” can refer to a recipe or a renovation, and “garden” can refer to plant care or residential landscaping. Domain history and a target-domain list can also be misleading if treated as proof that every page on a domain is relevant.

AtomicAds makes these evidence sources visible and applies contextual rules to selected URL and recommendation signals. Match/miss observations remain observations; they are not independent relevance labels.

## 3. Solution and workflow

The default workflow is:

1. Load `match_log.csv`, `miss_log.csv`, and `target_list.csv` from the data directory.
2. Validate required columns, parse and normalize URLs, and identify malformed or duplicate normalized URLs.
3. Score each unique valid log URL using URL terms, domain history, target-domain membership, and URL date recency.
4. Read fresh SQLite cache records. If `--crawl-missing` is enabled, consult the cache and optionally fetch uncached URLs within the configured budget.
5. Analyze URL and available article evidence; calculate audit confidence and potential false-positive/false-negative flags.
6. Generate eligible article, topic, domain, and removal candidates.
7. Write scored CSVs, recommendation rows, and a JSON pipeline report.

Target matching is performed against the target list for scored match rows. It uses exact hostnames and exact URLs or slash-boundary path descendants, preferring the most specific matching target.

## 4. Key features

- URL normalization, tokenization, deduplication, and malformed-input isolation.
- Explainable URL scores with topic, history, target, and recency contributions.
- Contextual positive and negative URL evidence, including rules for selected kitchen, garden, house, and other keyword traps.
- Optional article-content scoring from successful cached or explicitly crawled extraction records.
- Separate raw positive signals and context-filtered effective positives for domain recommendation evidence.
- Exact-host target matching with path-boundary semantics.
- Article-, topic-, and domain-level recommendations, plus page-level removal review candidates.
- SQLite cache reuse, cache expiry, and bounded opt-in crawling.
- CSV deliverables and a JSON report containing audit, scoring, target-match, crawl, error, and execution summaries.

## 5. Architecture

```mermaid
flowchart LR
    I[Match, miss, and target CSVs] --> L[Dataset loading and validation]
    L --> P[URL parsing, normalization, deduplication]
    P --> S[URL relevance scorer]
    C[Fresh SQLite cache] --> CR[Cache reader]
    CR --> O[Optional crawler for cache misses]
    O --> A[Audit and article evidence analysis]
    S --> A
    A --> R[Recommendation generation]
    P --> T[Target matcher]
    S --> D[Scored rows]
    T --> D
    D --> F[CSV deliverables]
    R --> F
    D --> J[JSON pipeline report]
    A --> J
    O --> J
```

The runtime sequence and component responsibilities are documented in [ARCHITECTURE.md](ARCHITECTURE.md). Related references: [system overview](docs/system_overview.md), [data flow](docs/data_flow.md), [scoring engine](docs/scoring_engine.md), and [recommendation engine](docs/recommendation_engine.md).

## 6. Scoring methodology

### URL score

For a valid URL, `RelevanceScorer.score_parsed()` calculates:

```text
score = clamp(round(35 + topic_score + domain_history_score
                    + target_score + recency_score), 0, 100)
```

- **Topic score:** exact URL tokens are compared with configured positive and negative term weights. Positive and negative terms are context-filtered where rules exist. The positive component is capped at 58, the negative component at 75, and the resulting topic score is bounded from −75 to 58. An adjacent `real estate` phrase can receive an additional positive adjustment, subject to the cap.
- **Domain history:** uses conflict-free matched and missed URL-row counts for the URL's domain. With `evidence = matched_rows + missed_rows`, the implementation calculates `posterior = (matched_rows + 1) / (evidence + 2)`, `shrinkage = min(1, evidence / 20)`, and `history_score = round((posterior - 0.5) * 26 * shrinkage)`. These are eligible input-row counts, not `sampled_count` observations. If the URL has no positive or negative topic matches, both the history and target contributions are set to zero.
- **Target membership:** target-list entries are counted by domain. The contribution is zero when absent and otherwise `min(8, 2 + round(sqrt(target_count)))`.
- **Recency:** recognized year/date segments contribute +3 for the current year and +2 for the previous or next year. After those cases, the code contributes +1 when the year is at least `current_year - 3` (which also includes later years beyond the next year), −1 when it is at most `current_year - 5`, and 0 otherwise.

High-intent terms contribute to URL confidence assessment; they are not a separate additive score component. URL confidence is `high` when domain history has at least 10 rows, there is at least one topic/intent hit, and topic score is positive. Otherwise it is `medium` when history has at least 3 rows, there are at least 2 topic/intent hits, or there is a positive match; remaining cases are `low` (no positive or negative matches are `low`). With article content, audit confidence is `high` when either positive-only or negative-only distinct signal strength is at least 3, `medium` when it is at least 1, and otherwise `low`. Without content, audit confidence is `medium` with at least three direct URL signal terms and `low` otherwise. These are rule-based labels, not calibrated probabilities.

### Cached article evidence

Article evidence is available only when extraction status is `success` and a title or non-empty extracted text is present. The auditor examines the title and up to the first 5,000 characters of extracted body text.

The article adjustment adds 5 points per distinct positive term found in content but not in URL evidence, capped at +15; it subtracts 5 points per distinct negative term found in content but not in URL evidence, capped at −35. The adjusted score is clamped to 0–100. These score adjustments use the raw content term sets; contextual filtering is applied separately to effective positive evidence used for domain eligibility. Raw `positive_signals`, `content_positive_signals`, and `content_negative_signals` remain available for explanation.

Content-derived topic terms follow a separate rule: the auditor adds known topic tokens when net content polarity is at least 2. This content-topic path is distinct from the contextual effective-positive evidence used for domain eligibility.

## 7. Recommendation engine

Recommendations are candidates for human review. They are not guaranteed: a dataset may legitimately produce no recommendation rows.

| Candidate | Eligibility |
|---|---|
| Article (`page`) | A non-conflicting missed record with medium/high audit confidence, score ≥70, direct raw positive signals, and available successful article content. |
| Topic (`section`) | A missed record with medium/high audit confidence and score ≥70 contributes topic evidence. At least three distinct normalized URLs and a `sampled_count`-weighted average score ≥70 are required. Confidence is high with at least five supporting URLs and average score ≥75; otherwise it is medium. URL topic evidence uses effective URL positives; content topic terms are added when net content polarity is at least 2. |
| Domain (`site`) | A non-conflicting missed record with medium/high audit confidence, score ≥70, and at least one effective positive signal contributes support. At least three distinct normalized URLs and a supporting-to-total missed `sampled_count` ratio ≥80% are required. Confidence is high with at least five supported URLs and support ratio ≥85%; otherwise it is medium. Effective content positives use the existing contextual matcher. |
| Removal (`page`) | A non-conflicting matched record may produce a removal-review candidate when successful article evidence meets the auditor's potential-false-positive conditions: score ≤35, at least two negative content terms, and net negative content polarity of at most −2. |

Article recommendations use raw direct positive signals, while domain recommendations require context-filtered effective positives. Topic content evidence follows its separate polarity rule described above. Read the [recommendation-engine notes](docs/recommendation_engine.md) for additional detail.

## 8. Technology stack

| Technology | Use |
|---|---|
| Python 3.10+ | Application, CLI, and test suite |
| pandas | CSV loading and tabular processing |
| requests | Optional HTTP requests when crawling is enabled |
| Beautiful Soup 4 | HTML title and article-text extraction |
| SQLite | Local crawl cache |
| `unittest` | Automated tests |

The Python standard library provides argument parsing, URL/IP utilities, JSON handling, SQLite access, and robots.txt parsing. Dependencies are listed in [requirements.txt](requirements.txt).

## 9. Project structure

```text
.
├── src/
│   ├── application.py       CLI and workflow orchestration
│   ├── auditor.py           Article analysis and recommendations
│   ├── crawler.py           Optional crawler and SQLite cache
│   ├── deliverables.py      CSV row construction and writing
│   ├── relevance_scorer.py  URL scoring, history, and confidence
│   ├── target_matcher.py    Exact-host target matching
│   └── url_parser.py        URL normalization and tokenization
├── tests/                   unittest suites
├── data/                    Input CSVs and local SQLite cache
├── outputs/                 Generated CSV and JSON deliverables
├── docs/                    Supporting technical documentation
├── ARCHITECTURE.md
├── README.md
└── requirements.txt
```

## 10. Installation and prerequisites

- Python 3.10 or newer.
- A terminal with Python available as `python`.
- Network access is needed only if dependencies must be downloaded or optional crawling is explicitly enabled.

Install the declared dependencies:

```powershell
python -m pip install -r requirements.txt
```

## 11. Dataset formats

By default, the application expects these CSV files in `data/`:

| File | Required column | Optional column | Description |
|---|---|---|---|
| `match_log.csv` | `url` | `sampled_count` | URLs previously recorded as matched. |
| `miss_log.csv` | `url` | `sampled_count` | URLs previously recorded as missed. |
| `target_list.csv` | `target` | — | URL/domain/path targets used for scoring and match-row target matching. |

Each row represents an input record. URLs are normalized before scoring; each distinct valid normalized log URL is scored once, while audit records combine normalized duplicates and their labels/counts. Repeated CSV rows can still contribute separately to domain-history row counts. Invalid or missing URLs are isolated and reported rather than treated as relevant evidence.

`sampled_count` is optional and defaults to one when missing or unusable. It is used in selected summaries and recommendation support/weighting, but its source meaning is not established by the project.

## 12. Execution instructions

Run the application with the default `data/` input and `outputs/` destination:

```powershell
python -m src.application
```

Use explicit paths when working with another dataset or when you want to keep generated files separate:

```powershell
python -m src.application --data-dir data --output-dir outputs
```

The application writes or replaces files with the same names in the chosen output directory. Running it is separate from running the tests.

## 13. CLI options

| Option | Default | Description |
|---|---|---|
| `--data-dir PATH` | `data` | Directory containing the three CSV datasets and, by default, the SQLite cache. |
| `--cache-path PATH` | `<data-dir>/crawl_cache.sqlite3` | Override the local SQLite cache location. |
| `--output-dir PATH` | `outputs` | Directory for the scored CSVs, recommendations CSV, and default JSON report. |
| `--output PATH` | `<output-dir>/phase7_report.json` | Explicit JSON report path. |
| `--crawl-missing` | Off | Explicitly opt in to fetching URLs not available in the fresh cache. |
| `--max-crawl-urls N` | `100` | Maximum uncached URLs to fetch when crawling is enabled; values below zero are treated as zero. |

Crawling is disabled by default. Merely running `python -m src.application` does not opt in to fetching uncached URLs.

## 14. Generated outputs

| Output | Contents |
|---|---|
| `scored_matches.csv` | Distinct match-log URLs, scores, scoring source, reason, and matched target. Columns: `url`, `score`, `scored_from`, `reason`, `matched_target`. |
| `scored_misses.csv` | Distinct miss-log URLs, scores, scoring source, and reason. Columns: `url`, `score`, `scored_from`, `reason`. |
| `recommendations.csv` | Add/remove review candidates at site, section, or page level. Columns: `target`, `action`, `level`, `score`, `url_count`, `sampled_count`, `reason`. |
| `phase7_report.json` | Dataset and score summaries, content-score comparisons, target matching, crawl statistics, audit findings, deliverable summaries, errors, and execution timing/memory measurements. |

`recommendations.csv` can contain only its header if no candidate meets the current evidence and threshold rules.

## 15. Automated testing

Run the full suite:

```powershell
python -m unittest discover -s tests -v
```

The suite covers URL parsing, relevance scoring, auditing and recommendations, crawler/cache safeguards, application integration, target matching, and CSV deliverables. Crawler behavior is tested with controlled test doubles; running the suite does not require enabling live crawling.

**Latest verified result in this checkout:** 187 tests passed in 2.435 seconds; no failures or errors.

## 16. Safety and crawler safeguards

- Crawling is opt-in via `--crawl-missing`; the default run does not fetch cache misses.
- The crawler accepts HTTP and HTTPS URLs, resolves hosts, and rejects private, loopback, link-local, reserved, and multicast addresses.
- Redirect destinations are revalidated; the redirect loop is capped at five iterations. Defaults are an 8-second request timeout, two retries, and a 1-second per-domain delay between fetch attempts.
- It checks `robots.txt` and does not fetch URLs disallowed for its user agent. If `robots.txt` cannot be fetched or returns an HTTP error, the current implementation proceeds without an applicable robots restriction.
- Fetches are limited by `--max-crawl-urls`.
- SQLite cache entries expire after seven days by default. With crawling disabled, the application reads the cache without initiating network fetches.

These are implementation safeguards, not a guarantee of site permission or policy compliance. Review applicable requirements before enabling live crawling.

## 17. Known limitations

- Match/miss logs are observed outcomes, not independent ground truth.
- The provenance and meaning of `sampled_count` are unknown; it must not be assumed to represent impressions or independent observations.
- Domain history and domain recommendations can overgeneralize from a site's subset of observed URLs to individual pages or sections.
- Article-level recommendations require available successful article content. With crawling disabled, uncached URLs remain URL-only and cannot qualify for article recommendations.
- Keyword and contextual rules are deterministic and limited to cases implemented in the scorer; they do not establish semantic relevance.
- Article recommendations use raw direct positive signals; domain recommendations use effective context-filtered positives. Topic content evidence has a separate polarity rule.
- Cached article coverage may be sparse, and recommendations are not guaranteed to be generated.
- Live crawling is opt-in and can fail or be skipped because of cache state, crawl budget, network conditions, or site responses.
- No production-scale performance benchmark or independent recommendation-precision measurement is claimed.

## 18. Future improvements

The following are proposals, not implemented capabilities:

- Establish and document the source definition of `sampled_count`.
- Evaluate scoring and recommendation behavior against an independently reviewed, campaign-specific dataset.
- Expand representative offline article fixtures for mixed-context and ambiguous-content cases.
- Measure recommendation quality from human-reviewed outcomes before proposing threshold or weight changes.
- Keep CLI, architecture, scoring, recommendation, and testing documentation synchronized with future code changes.
