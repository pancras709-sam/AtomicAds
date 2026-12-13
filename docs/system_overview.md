# AtomicAds System Overview

AtomicAds is a local data/audit system for scoring URLs relevant to a US homebuilder campaign.

It does not automatically crawl. Crawl missing pages only when `--crawl-missing` is supplied.

## Advertiser scope

Relevant content includes home buying/selling, new construction, mortgages, housing news, home design, kitchen renovation, residential landscaping/outdoor living, and relocation guides.

Irrelevant content includes recipes, shopping roundups, celebrity entertainment, sports/gaming, politics/crime, weather, commercial real estate, rentals-only content, and ordinary indoor plant care or vegetable growing.

## Core modules

- `src/application.py`: pipeline entry point.
- `src/url_parser.py`: URL normalization and token extraction.
- `src/relevance_scorer.py`: URL, history, target, and confidence scoring.
- `src/crawler.py`: cache and optional crawl safeguards.
- `src/auditor.py`: article analysis and recommendations.
- `src/target_matcher.py`: exact target-domain matching.
- `src/deliverables.py`: CSV construction.

## Primary data

- `data/match_log.csv`
- `data/miss_log.csv`
- `data/target_list.csv`
- `data/crawl_cache.sqlite3`

## Primary outputs

- `outputs/scored_matches.csv`
- `outputs/scored_misses.csv`
- `outputs/recommendations.csv`
- `outputs/phase7_report.json`
