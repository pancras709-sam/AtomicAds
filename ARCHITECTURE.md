# AtomicAds Architecture

## System overview

```mermaid
flowchart LR
    D[Input datasets] --> L[Dataset loader]
    L --> P[URL preparation and normalization]
    P --> S[Relevance scorer]
    S --> A[Audit engine]
    C[Cache reader] --> A
    CR[Optional crawler] --> C
    T[Target matcher] --> D1[CSV and JSON deliverables]
    A --> R[Recommendation generation]
    R --> D1
    T --> D1
```

The actual `run()` sequence loads datasets, prepares URLs, scores unique normalized URLs, reads the cache, optionally crawls missing URLs, builds target matches, analyzes/audits records, creates recommendation rows, and writes deliverables.

## Components

### `src/application.py`

Orchestrates the pipeline, loads datasets, controls optional crawling, coordinates the auditor and target matcher, records timing/memory, and writes outputs.

### `src/url_parser.py`

Normalizes URL schemes, domains, paths, queries, fragments, tracking parameters, and numeric segments. It produces the `ParsedURL` used by scoring and target matching.

### `src/relevance_scorer.py`

Scores URL topic evidence, domain history, target-domain membership, and recency. It also produces confidence and explainable signal contributions.

### `src/auditor.py`

Combines match/miss records with URL and cached article evidence. It identifies false positives/negatives and generates article, topic, and domain recommendation candidates.

### `src/crawler.py`

Provides cache reuse, public-address validation, robots.txt checks, redirects, retries, domain delays, content extraction, and SQLite caching. Crawling is optional.

### `src/target_matcher.py`

Matches scored URLs to target entries using exact hostnames and slash-boundary path descendants.

### `src/deliverables.py`

Deduplicates scored rows and builds recommendation CSV rows and summary data.

## Important call chain

```text
main()
  -> AtomicAdsApplication.run()
  -> _load_dataset() for match/miss/target CSV
  -> _prepare_urls()
  -> RelevanceScorer()
  -> score_parsed() per normalized log URL
  -> _read_cache()
  -> _crawl_urls()
  -> URLTargetMatcher()
  -> AuditEngine.analyze()
  -> AuditEngine.build_report()
  -> AuditEngine._recommendations()
  -> build_scored_rows()
  -> build_recommendation_rows()
  -> write_csv() and write_json_report()
```

## Data flow

- Match/miss/target CSVs enter through pandas DataFrames.
- URL strings become `ParsedURL` objects.
- Scoring returns `RelevanceResult` objects.
- Cache records are JSON objects loaded from SQLite.
- Audit analysis produces normalized dictionaries with score, confidence, topic terms, labels, and recommendations.
- Deliverable builders emit CSV dictionaries.

## Cache interactions

- Cache SQLite table: `crawl_cache`.
- Cached records are read with the cache TTL.
- Cached article content is used without DNS/network access.
- Crawl opt-in is required for uncached URL fetching.
- Cache writes use an `INSERT ... ON CONFLICT` upsert.

## Error boundaries

- Dataset load and schema errors are reported but do not prevent other stages.
- Malformed URLs are isolated.
- Cache read failures become warnings/errors and continue with URL-only evidence.
- Audit exceptions become a partial empty-recommendation report.
- Scoring setup exceptions fall back to an empty scorer.
- Crawl failures are reported and do not abort audit analysis.

## Optional versus mandatory stages

Mandatory:

- Dataset loading
- URL parsing
- URL scoring
- Audit analysis
- Deliverable construction

Optional:

- Cache article content
- Network crawling
- Target matching details
- Cached article body score adjustment

See [docs/data_flow.md](./docs/data_flow.md) and [docs/testing_strategy.md](./docs/testing_strategy.md).
