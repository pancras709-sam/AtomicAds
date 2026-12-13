# AtomicAds Implementation Plan

## Status

Project status: implementation and regression review completed.

Production scoring and recommendation code has been corrected incrementally. No scoring weights or recommendation thresholds were changed.

## Advertiser brief

AtomicAds promotes newly constructed US single-family homes and townhomes to adults aged 25 or older planning to purchase within 6-18 months.

Relevant topics:

- Home buying and selling
- New construction and floor plans
- Mortgages and financing
- Housing market and local real-estate news
- Home design and decor
- Kitchen design and renovation
- Residential landscaping and outdoor living
- Relocation and neighbourhood guides

Irrelevant topics:

- Recipes and cooking
- Shopping and gift roundups
- Celebrity and entertainment
- Sports and gaming
- Politics and crime
- Weather
- Commercial real estate
- Rentals-only content
- Indoor plant care and vegetable growing

## Completed production changes

1. Removed duplicate negative-term subtraction.
2. Corrected adjacent `real estate` phrase detection.
3. Filtered contextual residential `plans` intent.
4. Distinguished indoor plant/vegetable gardening from residential outdoor context.
5. Added topic-empty history/target suppression.
6. Corrected confidence handling for net-positive, net-negative, mixed, and topic-empty signals.
7. Suppressed housing-context `forecast` penalties.
8. Added narrow Realtor property-address handling for `sport`.
9. Added narrow residential-context handling for incidental `food`.
10. Added context-aware kitchen positive-match filtering.
11. Added context-aware house false-positive filtering.
12. Reused effective positive URL matches for topic aggregation.
13. Excluded conflicting normalized match/miss URLs from domain history.
14. Required cached article evidence for article recommendations.
15. Added effective-positive domain recommendation evidence while preserving raw positive signals.

## Regression coverage

The complete suite includes:

- 28-entry relevance evaluation coverage.
- Duplicate normalized URL and conflict tests.
- Contextual positive/negative tests.
- Confidence boundary tests.
- Auditor article/topic/domain tests.
- Repeat-run and crawl-budget application tests.
- Crawler/cache and deliverable tests.

## Remaining risks

- `sampled_count` provenance is unresolved.
- Cached article coverage is limited in the current local dataset.
- Article/domain context remains partly keyword-driven.
- Full-dataset performance benchmarks are not established.

## Protected behavior

The following must not be changed without separate approval:

- Keyword weights
- Recommendation thresholds
- CSV/JSON schemas
- Crawler safety
- Cache behavior
- Public Python interfaces
