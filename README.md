# AtomicAds

AtomicAds is a Python-based URL relevance scoring and audit application for an advertiser promoting newly constructed US single-family homes and townhomes to buyers planning a purchase within 6-18 months.

The system:

- Normalizes and scores URL evidence.
- Uses match/miss history and target-domain membership.
- Optionally reads cached article content or crawls pages only when explicitly enabled.
- Produces scored match/miss CSVs, recommendation CSV output, and a JSON pipeline report.

## Problem statement

Generic keyword matching is insufficient for evaluating whether an article or URL is relevant to a homebuilder campaign. AtomicAds combines URL evidence, domain history, target membership, optional article content, confidence, and explainable recommendation rules.

## Objectives

- Preserve URL-first scoring and existing public interfaces.
- Keep crawling opt-in and cache-safe.
- Separate URL, domain-history, target, recency, and article-content evidence.
- Produce explainable add/remove recommendations.
- Maintain reproducible CSV and JSON deliverables.

## Key features

- Exact normalized URL parsing and domain extraction.
- Context-aware positive and negative URL terms.
- Domain match/miss evidence and target-domain scoring.
- URL-only confidence with separate article-confidence handling.
- Cached article-content integration.
- Robots-aware, public-network-only crawler safeguards.
- Article, topic, and domain recommendation output.
- CLI execution and temporary-cache-friendly integration tests.

## Technology stack

- Python 3
- pandas
- requests
- BeautifulSoup
- SQLite cache
- unittest

## Project structure

```text
src/
  application.py       Pipeline orchestration and CLI
  auditor.py           Article analysis and recommendations
  relevance_scorer.py  URL relevance score and signals
  url_parser.py        URL normalization and tokenization
  crawler.py           Cache and crawler implementation
  target_matcher.py    Exact-domain target matching
  deliverables.py      CSV and recommendation construction

tests/                 unittest test suite
data/                  Match, miss, target, and local cache inputs
outputs/               Existing generated deliverables
docs/                  Technical and project documentation
```

## Prerequisites

- Python 3.10 or newer.
- Dependencies in `requirements.txt`.

Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

## Dataset formats

### `data/match_log.csv`

Required column:

```text
url
```

Optional column:

```text
sampled_count
```

### `data/miss_log.csv`

Required column:

```text
url
```

Optional column:

```text
sampled_count
```

### `data/target_list.csv`

Required column:

```text
target
```

## Execute the application

Run with the default `data` directory and `outputs` directory:

```powershell
python -m src.application
```

The CLI writes:

- `outputs/scored_matches.csv`
- `outputs/scored_misses.csv`
- `outputs/recommendations.csv`
- `outputs/phase7_report.json`

Example with explicit paths:

```powershell
python -m src.application --data-dir data --output-dir outputs
```

## CLI options

- `--data-dir`: Directory containing the three CSV datasets.
- `--cache-path`: Optional SQLite cache path; defaults to `data/crawl_cache.sqlite3`.
- `--crawl-missing`: Opt in to crawling URLs not found in the fresh cache.
- `--max-crawl-urls`: Maximum uncached URLs to fetch; default is 100.
- `--output-dir`: Destination directory for CSV deliverables and default JSON report.
- `--output`: Optional explicit JSON report path.

Crawler access is disabled unless `--crawl-missing` is supplied.

## Run tests

Run the complete suite:

```powershell
python -m unittest discover -s tests
```

Run the relevance scorer suite:

```powershell
python -m unittest discover -s tests -p "test_relevance_scorer.py"
```

## Outputs

- `scored_matches.csv`: Normalized match-log URL scores and target matches.
- `scored_misses.csv`: Normalized miss-log URL scores.
- `recommendations.csv`: Add/remove recommendations by site, section, or page.
- `phase7_report.json`: Pipeline metrics, audit results, crawling stats, errors, and timing/memory values.

## Safety limitations

- Crawling requires explicit opt-in.
- Private/internal IP addresses are blocked.
- Robots.txt is checked before fetching.
- Redirect targets are validated.
- Cache TTL and crawl budget protect repeat execution.
- `sampled_count` provenance is not established by the project data.

## Architecture

See [ARCHITECTURE.md](./ARCHITECTURE.md) and [docs/](./docs/).
