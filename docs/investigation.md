# AtomicAds Investigation Summary

## Scope

This summary documents verified source and test findings. It does not represent an external crawl or article-body inspection.

## Scoring

The URL-first score is:

```text
35 + topic_score + history_score + target_score + recency_score
```

clamped to 0-100.

Domain history uses distinct URL-row counts rather than `sampled_count`:

```text
evidence = matched URLs + missed URLs
posterior = (matched + 1) / (evidence + 2)
shrinkage = min(1, evidence / 20)
history = round((posterior - 0.5) * 26 * shrinkage)
```

Target score is:

```text
0 if absent
otherwise min(8, 2 + round(sqrt(target_count)))
```

## Context handling

Verified implementations include:

- Real-estate adjacent phrase detection.
- Residential-context filtering for `plans`.
- Indoor/vegetable disqualification for garden/gardening/plan tokens.
- Kitchen shopping/food disqualification.
- Named-place house disqualification.
- Housing/mortgage forecast suppression.
- Realtor address-specific sport suppression.
- Residential-context incidental food suppression.

## Domain recommendation consistency

Analyzed records now contain:

- Raw `positive_signals`
- Effective contextual `effective_positive_signals`

Article/domain behavior is separated:

- Article recommendations retain raw direct positive signals.
- Domain recommendations use effective URL positives combined with cached article positive evidence.

## Recommendations

Article:

- Missed
- Medium/high auditor confidence
- Score at least 70
- Positive direct evidence
- Cached article evidence

Topic:

- Missed
- Score at least 70
- At least three distinct normalized URLs
- Weighted average at least 70

Domain:

- Missed
- Score at least 70
- Effective positive support
- At least three distinct URLs
- Supporting missed `sampled_count` at least 80% of all missed domain `sampled_count`

## Known limitations

- `sampled_count` meaning is not documented by the source data.
- Article crawl coverage is limited.
- Generic positive terms can remain ambiguous outside their implemented context filters.
- Domain support is sensitive to miss-log coverage and weighted counts.
