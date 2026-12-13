# AtomicAds

### Turning 20,000 URLs into smarter advertising inventory

---

## 1. The challenge

**Not every website visit is a valuable advertising opportunity.**

A homebuilder advertising campaign needs to reach people interested in purchasing newly constructed homes—not simply people browsing anything related to houses, kitchens, gardens, or property.

AtomicAds was developed to evaluate website inventory, identify potentially irrelevant placements, and uncover missed opportunities using URL intelligence and available content evidence.

**Campaign context:** US residential real estate | Adults 25+ | Purchase intent within 6–18 months | Single-family homes and townhomes.

## 2. The solution

### An intelligent URL auditing pipeline

AtomicAds transforms raw URL datasets into structured relevance scores and inventory insights through seven processing stages:

1. **Ingest** — Load target lists, matched URLs, and missed URLs.
2. **Normalize** — Standardize URLs and extract meaningful domain and path tokens.
3. **Score** — Assign a 0–100 relevance score using positive and negative signals.
4. **Enrich** — Reuse cached article content and support controlled, optional crawling.
5. **Match** — Compare URLs against existing advertising targets.
6. **Audit** — Examine matched inventory and missed opportunities using evidence and confidence thresholds.
7. **Report** — Generate scored datasets, recommendations, and a structured JSON report.

### Engineering architecture

| Component | Engineering responsibility |
|---|---|
| Application | Pipeline orchestration and CLI |
| URL Parser | URL normalization and token extraction |
| Relevance Scorer | Signal-based scoring |
| Crawler | Optional content extraction |
| Target Matcher | Existing inventory matching |
| Auditor | Inventory analysis and recommendations |
| Deliverables | CSV and JSON report generation |

**Technology:** Python 3 · Pandas · Requests · BeautifulSoup · SQLite · unittest · Git

## 3. The results

### 20,000 URLs. One complete evaluation pipeline.

*Observed production execution — December 2026*

| Metric | Result |
|---|---:|
| Total unique URLs processed | **20,000** |
| Existing matched URLs | 10,000 |
| Missed URLs examined | 10,000 |
| Scored records generated | 20,000 |
| Cached article-content URLs | 2 |
| Pipeline errors | 0 |
| Recommendations generated | 0 |

### What the evidence revealed

- 19,998 URLs had URL-only or unavailable article evidence.
- The crawler was disabled during this execution.
- Two cached article pages were reused.
- Recommendation thresholds withheld unsupported suggestions rather than generating speculative targeting decisions.

**The important engineering decision:** A keyword match is not proof of audience relevance. AtomicAds preserves this distinction when evaluating inventory.

## 4. Validation and quality

### Testing the implementation

**193 automated tests passed**

- 187 main application tests.
- 6 benchmark evaluation tests.

A separate benchmark contained 200 candidates:

| Label | Candidates |
|---|---:|
| Relevant | 8 |
| Irrelevant | 108 |
| Uncertain | 84 |

The benchmark report includes score distributions, averages, and medians. Its limited sample size does not establish validated classification accuracy or independent ground truth.

## 5. Beyond the current version

### The next engineering milestones

- **Better evidence coverage** — Introduce controlled crawling and richer article-level extraction.
- **Context-aware scoring** — Distinguish genuine homeownership content from misleading keyword matches.
- **Human-in-the-loop auditing** — Allow reviewers to approve or reject uncertain inventory recommendations.
- **Continuous feedback** — Use independently reviewed decisions to monitor scoring quality and content trends.
- **Production scalability** — Improve caching, batch processing, incremental updates, and latency management for larger advertising datasets.

## 6. The outcome

### From raw URLs to evidence-driven inventory decisions

AtomicAds establishes a modular foundation for URL relevance scoring and advertising inventory auditing. It successfully processed 20,000 URLs, generated structured outputs, and passed its automated test suite.

The current evaluation also exposed a significant limitation: insufficient article-level evidence. Rather than disguising this limitation with unsupported recommendations, the system withheld them.

**The next step is not simply to score more URLs. It is to make better decisions with stronger evidence.**

---

**ATOMICADS**  
*Build relevance. Verify evidence. Improve inventory.*
