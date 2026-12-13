# AtomicAds Testing Strategy

## Run all tests

```powershell
python -m unittest discover -s tests
```

## Major suites

- `test_url_parser.py`: normalization, domains, malformed URLs, numeric segments.
- `test_relevance_scorer.py`: topic, history, target, confidence, context filters, 28-entry fixture.
- `test_auditor.py`: article, topic, domain, false-positive/negative, and cache evidence.
- `test_crawler.py`: crawler safety, cache, extraction, timeout, redirect, and robots behavior.
- `test_application.py`: dataset loading, repeat execution, cache, crawl, audit, deliverable, and JSON integration.
- `test_target_matcher.py`: target domains and slash-boundary paths.
- `test_deliverables.py`: CSV schemas and recommendation add/remove rows.

## Current verification baseline

The latest complete suite run, verified December 13, 2026, passed 187 tests with 0 failures and 0 errors. Targeted suites are also run while implementing isolated changes.

## Known limitations

- `sampled_count` provenance is unresolved.
- Article/crawl cache coverage is limited.
- Some synthetic 28-entry history aggregates are fixtures rather than full-dataset snapshots.
- Repeat-run and crawl-budget integration coverage should continue to be expanded.
