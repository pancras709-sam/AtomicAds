# AtomicAds Data Flow

## Input

The application loads:

```text
match_log.csv       url[, sampled_count]
miss_log.csv        url[, sampled_count]
target_list.csv     target
crawl_cache.sqlite3 optional cached article records
```

## Processing flow

1. `_load_dataset()` validates required columns.
2. `_prepare_urls()` normalizes valid log/target URLs.
3. `RelevanceScorer` aggregates domain history and target membership.
4. Every normalized log URL is scored once.
5. `_read_cache()` loads fresh SQLite cache records.
6. `_crawl_urls()` either returns cached records or performs explicit crawl misses.
7. `AuditEngine.analyze()` combines URL and cached article evidence.
8. `AuditEngine.build_report()` builds audit and recommendation sections.
9. `build_scored_rows()` and `build_recommendation_rows()` create CSV dictionaries.
10. `write_csv()` and `write_json_report()` persist deliverables.

## Duplicate handling

- `parse_url()` normalizes tracking parameters and fragments.
- `_prepare_urls()` keeps distinct normalized log URLs.
- `build_scored_rows()` emits normalized duplicates once in each log file.
- `_aggregate_history()` counts conflict-free dataframe rows by domain.
- Audit normalized records combine duplicate tracking variants and retain labels.

## Cache flow

- Cache hit: normalize URL and return fresh `CrawlRecord`.
- Cache miss: if crawling is disabled, remain URL-only.
- Cache miss with crawling enabled: validate URL, robots.txt, address, redirects, content type, and extract text.
