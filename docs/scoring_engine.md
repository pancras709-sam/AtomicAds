# AtomicAds Scoring Engine

## Formula

`score_parsed()` calculates:

```text
35 baseline
+ topic_score
+ domain_history_score
+ target_score
+ recency_score
```

The final result is rounded and clamped from 0 to 100.

## Topic matching

URL paths are lowercased and split into exact alphanumeric tokens. `_topic_score()`:

1. Matches exact positive terms.
2. Matches exact negative terms.
3. Applies contextual positive filtering.
4. Caps positive score at 58.
5. Caps negative score at 75.
6. Subtracts negative score from positive score.
7. Clamps the topic score to -75 through 58.

Contextual filters include:

- Residential landscaping/outdoor protection from houseplant and vegetable disqualification.
- Kitchen shopping/food suppression.
- Residential house/plan phrases.
- Housing/mortgage context for forecast.
- Realtor property-address context for `sport`.
- Residential context for incidental `food`.

## Domain history

```text
evidence = matched URL count + missed URL count
posterior = (matched + 1) / (evidence + 2)
shrinkage = min(1, evidence / 20)
history = round((posterior - 0.5) * 26 * shrinkage)
```

Cross-log conflicting normalized URLs are excluded from domain-history aggregation.

## Target-domain score

```text
0 if absent
otherwise min(8, 2 + round(sqrt(target_count)))
```

## URL-only confidence

- LOW for no positive or negative matches.
- HIGH with evidence at least 10, at least one topic hit, and positive net topic score.
- MEDIUM for other existing evidence branches.

## Article-content adjustment

The auditor adds up to 15 points for positive terms found only in article content and subtracts up to 35 points for negative terms found only in article content. It clamps the result to 0-100.
