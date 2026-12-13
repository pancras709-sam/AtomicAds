# AtomicAds Recommendation Engine

## Article recommendations

A missed record qualifies for an article recommendation only if:

- It has medium/high auditor confidence.
- Final score is at least 70.
- It has direct positive signals.
- Cached article evidence is available.

The `positive_signals` field combines URL and article positive evidence.

## Topic recommendations

Topic aggregation:

- Uses missed records with medium/high confidence.
- Requires each article score to be at least 70.
- Requires at least three distinct normalized URLs.
- Uses missed `sampled_count` to calculate a weighted average.
- Requires weighted average at least 70.
- Medium confidence is otherwise returned; high confidence requires at least five URLs and weighted average at least 75.

URL-derived topic terms reuse effective positive URL matches. Content-derived topic terms are augmented from cached article evidence.

## Domain recommendations

A domain qualifies when:

- Missed records score at least 70.
- They have effective positive URL or cached article evidence.
- At least three distinct supported URLs exist.
- Supporting missed `sampled_count` is at least 80% of all missed sampled count for the domain.

Domain confidence:

- High: at least five supported URLs and support ratio at least 85%.
- Medium: otherwise.

## Sampled count

`sampled_count` is imported from the match/miss CSVs and summed for weighting and reporting. The project does not establish whether it represents impressions, occurrences, or crawl observations.

## False positives and negatives

The auditor also identifies:

- Potential false positives for matched, cached, strongly negative content.
- Potential false negatives for missed, cached, strongly positive content.

These classifications do not by themselves create domain/topic eligibility.
