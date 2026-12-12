# DATA_NOTES.md — Phase 0 Dataset Reconnaissance

> Verified read-only against `dataset/` on 2026-12-13. No agent code written.
> Source of truth for output contract: `problem_statement.md` and `dataset/output_json.md`.

---

## 1. File Inventory & Request CSVs

| File / Folder | Count / Rows | Notes |
|---|---:|---|
| `dataset/marketing_requests.csv` | 500 rows | Scored requests (`case_id` distinct from sample; 0 overlap). `as_of`: `2026-01-13` .. `2026-12-20`. Covers all 30 campaigns. |
| `dataset/sample_marketing_requests.csv` | 37 rows | Dev sample requests. `as_of`: `2026-01-17` .. `2026-12-17`. Covers all 30 campaigns. |
| `dataset/sample_output.csv` | 37 rows | Worked plans matched 1-to-1 by `case_id` to `sample_marketing_requests.csv`. |
| `dataset/output.csv` | 0 data rows | Blank submission header template. |
| `dataset/campaign_briefs/*.md` | 30 files | One markdown brief per `campaign_id` (`campaign_01` .. `campaign_30`). |
| `dataset/media/<brand>/*` | 88 files | 60 `.jpg`, 28 `.mp4` across 39 brand folders (30 client brands + 9 peer brands). |

### Request CSV Columns (13 columns, identical in scored & sample)
`case_id, campaign_id, question, as_of, decision_deadline, budget_usd, objective, success_event, outcome_value_usd, incentive_cost_usd, secondary_metric, secondary_operator, secondary_limit_pct`

Observed values across 500 scored / 37 sample requests:
- `objective`: `cost_per_outcome`, `max_confirmed_outcomes`, `net_value`.
- `secondary_operator`: `<=`, `>=`.
- `outcome_value_usd`: populated in 36/500 scored and 2/37 sample rows (`26.0`, `42.0`, etc.); **empty in 16 scored `net_value` requests** where per-ad signed contribution terms are stated inside `question` instead.
- `incentive_cost_usd`: populated in 10/500 scored rows (`0.55` .. `2.00`), 0/37 sample rows.

---

## 2. SQLite Schemas, Row Counts, Null Rates, Date Ranges

All 8 `.sqlite` databases contain exactly one table each:

### 2.1 `ads.sqlite` -> `ads` (221 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `ad_id` | TEXT | 1 | 0 (0.0%) | 221 distinct |
| `campaign_id` | TEXT | 0 | 0 (0.0%) | 30 distinct (`campaign_01`..`campaign_30`) |
| `ad_copy` | TEXT | 0 | 3 (1.4%) | 168 distinct |
| `cta` | TEXT | 0 | 18 (8.1%) | 19 distinct (some ads have no CTA button) |
| `media_path` | TEXT | 0 | 0 (0.0%) | **8 ads have `""` (text-only)**; **6 ads have `\n`-separated carousel paths** (all individual image files exist on disk) |
| `ad_source` | TEXT | 0 | 0 (0.0%) | `['campaign', 'peer']` |
| `brand` | TEXT | 0 | 0 (0.0%) | 40 distinct |

### 2.2 `case_scopes.sqlite` -> `case_scopes` (1,239 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `scope_id` | TEXT | 1 | 0 (0.0%) | 1,239 distinct |
| `case_id` | TEXT | 0 | 45 (3.6%) | 537 distinct non-null (`500 + 37`). **All 45 `NULL` rows are peer scopes** (`eligible IS NULL`, `max_spend_usd IS NULL`). |
| `country` | TEXT | 0 | 0 (0.0%) | 20 distinct |
| `region` | TEXT | 0 | 0 (0.0%) | 63 distinct |
| `audience` | TEXT | 0 | 0 (0.0%) | 225 distinct |
| `platform` | TEXT | 0 | 0 (0.0%) | `Facebook`..`YouTube` |
| `channel` | TEXT | 0 | 0 (0.0%) | 16 distinct |
| `device` | TEXT | 0 | 0 (0.0%) | `['mobile', 'desktop', 'tablet']` |
| `os` | TEXT | 0 | 0 (0.0%) | 8 distinct |
| `language` | TEXT | 0 | 2 (0.2%) | 24 distinct |
| `age_band` | TEXT | 0 | 0 (0.0%) | 20 distinct |
| `eligible` | INTEGER | 0 | 45 (3.6%) | `0`, `1`, or `NULL` (peer scopes) |
| `max_spend_usd` | REAL | 0 | 593 (47.9%) | `0.0` .. `160.0` (always `NULL` when `eligible=0` or peer; `0.0` means eligible placement whose buy has ended/exhausted) |

### 2.3 `delivery_report.sqlite` -> `delivery_report` (2,155 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `delivery_id` | TEXT | 1 | 0 (0.0%) | 2,155 distinct |
| `scope_id` | TEXT | 0 | 0 (0.0%) | 1,236 distinct (45 deliveries belong to the 45 peer scopes) |
| `delivery_date` | TEXT | 0 | 0 (0.0%) | `2025-02-18` .. `2026-12-09` |
| `impressions` | INTEGER | 0 | 0 (0.0%) | |
| `clicks` | INTEGER | 0 | 0 (0.0%) | |
| `interactions` | INTEGER | 0 | 0 (0.0%) | |
| `video_starts` | INTEGER | 0 | 1,252 (58.1%) | `420` .. `98,644` (`NULL` for non-video ads) |
| `spend_usd` | REAL | 0 | 0 (0.0%) | `36.0` .. `4187.54` |
| `ad_id` | TEXT | 0 | 0 (0.0%) | 221 distinct |

### 2.4 `outcome_reports.sqlite` -> `outcome_reports` (4,571 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `report_id` | TEXT | 1 | 0 (0.0%) | 4,571 distinct |
| `delivery_id` | TEXT | 0 | 0 (0.0%) | 2,155 distinct |
| `event` | TEXT | 0 | 0 (0.0%) | 82 distinct |
| `stage` | TEXT | 0 | 0 (0.0%) | `['funnel', 'outcome']` |
| `count` | INTEGER | 0 | 62 (1.4%) | `NULL` **iff** `settles_on IS NOT NULL` (62/62 pending rows). |
| `reported_on` | TEXT | 0 | 0 (0.0%) | `2025-02-19` .. `2026-12-22` (54 rows have `reported_on > case.as_of`!) |
| `settles_on` | TEXT | 0 | 4,509 (98.6%) | `2026-01-12` .. `2026-12-20` (32 rows have `settles_on > case.as_of`) |
| `measurement_definition` | TEXT | 0 | 4,049 (88.6%) | Notes snapshot replacement / exclusions / open review |

### 2.5 `secondary_reports.sqlite` -> `secondary_reports` (2,193 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `report_id` | TEXT | 1 | 0 (0.0%) | 2,193 distinct |
| `delivery_id` | TEXT | 0 | 0 (0.0%) | 2,096 distinct |
| `metric` | TEXT | 0 | 0 (0.0%) | 61 distinct |
| `numerator` | INTEGER | 0 | 77 (3.5%) | `0` .. `194`; `NULL` **iff** `settles_on IS NOT NULL` (77/77 pending rows). |
| `denominator` | INTEGER | 0 | 0 (0.0%) | `6` .. `2227` |
| `window_days` | INTEGER | 0 | 0 (0.0%) | `2` .. `8` |
| `reported_on` | TEXT | 0 | 0 (0.0%) | `2025-02-21` .. `2026-12-25` (71 rows have `reported_on > case.as_of`!) |
| `settles_on` | TEXT | 0 | 2,116 (96.5%) | `2026-01-18` .. `2026-12-23` (77 rows > `as_of`) |

### 2.6 `ad_limits.sqlite` -> `ad_limits` (792 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `limit_id` | TEXT | 1 | 0 (0.0%) | 792 distinct |
| `scope_id` | TEXT | 0 | 0 (0.0%) | 324 distinct |
| `ad_id` | TEXT | 0 | 0 (0.0%) | 94 distinct |
| `max_spend_usd` | REAL | 0 | 0 (0.0%) | `0.0` .. `160.0` |
| `remaining_capacity` | INTEGER | 0 | 774 (97.7%) | `[12, None, 0]` |
| `effective_on` | TEXT | 0 | 0 (0.0%) | `2026-01-08` .. `2026-12-21` (184 rows > `as_of`) |
| `reported_on` | TEXT | 0 | 0 (0.0%) | `2026-01-08` .. `2026-12-17` (116 rows > `as_of`; 68 rows `reported_on <= as_of` AND `effective_on > as_of`) |
| `reason` | TEXT | 0 | 0 (0.0%) | Explanation of cap / clearance |

### 2.7 `ab_tests.sqlite` -> `ab_tests` (210 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `comparison_id` | TEXT | 1 | 0 (0.0%) | 98 distinct comparisons (all 98 map to a single `case_id` each) |
| `arm_id` | TEXT | 2 | 0 (0.0%) | `['arm_01', 'arm_02']` |
| `delivery_id` | TEXT | 3 | 0 (0.0%) | 210 distinct (an arm can span multiple deliveries) |
| `assignment_method` | TEXT | 0 | 0 (0.0%) | Text describing randomization / assignment |
| `changed_element` | TEXT | 0 | 0 (0.0%) | Text describing what varied |
| `held_fixed` | TEXT | 0 | 0 (0.0%) | Text describing what stayed fixed |
| `reported_on` | TEXT | 0 | 0 (0.0%) | `2025-07-28` .. `2026-12-17` |

### 2.8 `video_segment_metrics.sqlite` -> `video_segment_metrics` (594 rows)
| Column | Type | PK | Nulls | Notes / Ranges |
|---|---|---:|---:|---|
| `segment_report_id` | TEXT | 1 | 0 (0.0%) | 594 distinct |
| `delivery_id` | TEXT | 0 | 0 (0.0%) | 270 distinct |
| `segment_start_ms` | INTEGER | 0 | 0 (0.0%) | `0` .. `34,610` (milliseconds from start of linked video) |
| `segment_end_ms` | INTEGER | 0 | 0 (0.0%) | `550` .. `35,800` |
| `playbacks_at_start` | INTEGER | 0 | 0 (0.0%) | `243` .. `18,648` |
| `playbacks_at_end` | INTEGER | 0 | 0 (0.0%) | `134` .. `16,305` |
| `cta_clicks` | INTEGER | 0 | 0 (0.0%) | 86 distinct |
| `reported_on` | TEXT | 0 | 0 (0.0%) | `2026-02-05` .. `2026-12-12` |

Referential integrity: **0 orphan foreign keys** across all 8 databases.

---

## 3. Join Map (`case_id` vs `campaign_id`)

```text
marketing_requests.csv (case_id, campaign_id, as_of, ...)
  ├── campaign_id ──> campaign_briefs/*.md  (shared campaign goal, deadline, total budget)
  ├── campaign_id ──> ads.sqlite (ad_id, ad_source='campaign'|'peer', media_path, ad_copy, cta)
  │
  └── case_id ──────> case_scopes.sqlite (scope_id, eligible, max_spend_usd, market/audience/placement)
                        ├── (scope_id, ad_id) ──> ad_limits.sqlite (reported_on, effective_on, max_spend_usd)
                        └── scope_id ───────────> delivery_report.sqlite (delivery_id, ad_id, spend_usd, delivery_date)
                                                    ├── delivery_id ──> outcome_reports.sqlite
                                                    ├── delivery_id ──> secondary_reports.sqlite
                                                    ├── delivery_id ──> ab_tests.sqlite (comparison_id, arm_id)
                                                    └── delivery_id ──> video_segment_metrics.sqlite

Peer ads path:
  ads (campaign_id, ad_source='peer') ──> delivery_report (ad_id) ──> case_scopes (case_id IS NULL, eligible IS NULL)
```

Key distinction:
- **`campaign_id`** retrieves the shared campaign brief and creative catalog (including `peer` ads whose scopes have `case_id IS NULL`).
- **`case_id`** retrieves only that request's `case_scopes`, deliveries, reports, ad limits, and A/B tests. Do **not** mix deliveries from other `case_id`s in the same campaign.

---

## 4. `as_of` Semantics & Snapshot Rules

1. **Cutoff is inclusive (`date <= case.as_of`)**: Verified in `case_01` (`as_of=2026-06-05`), where `ad-limit_01` (`reported_on=2026-06-05`) and `secondary-report_04` (`reported_on=2026-06-05`) ARE used.
2. **Every time-stamped table must be filtered in the data layer**:
   - `delivery_report`: `delivery_date <= as_of`
   - `outcome_reports`: `reported_on <= as_of`
   - `secondary_reports`: `reported_on <= as_of`
   - `ad_limits`: `reported_on <= as_of` (and note `effective_on <= as_of` vs future `effective_on > as_of` announced on/before `as_of` — see Open Questions)
   - `ab_tests`: `reported_on <= as_of`
   - `video_segment_metrics`: `reported_on <= as_of`
   - Peer deliveries/reports (`case_id IS NULL`): also filter by `<= request.as_of`.
3. **Multiple snapshots per `(delivery_id, event)` or `(delivery_id, metric)`**:
   - `outcome_reports` has 167 `(delivery_id, event)` pairs with >1 row (e.g., an early cumulative snapshot replaced by a signed review/reconciliation, or an open review row with `count=NULL, settles_on=...` followed by a later settled row with `reported_on > as_of`).
   - `secondary_reports` has 76 `(delivery_id, metric)` pairs with >1 row (e.g., pending `numerator=NULL, settles_on=...` on `as_of`, followed by settled `numerator` on `settles_on > as_of`; or an updated count reported later).
   - Rule: Filter `reported_on <= as_of` first, then take the **latest** `reported_on` (tie-break by `report_id` or settled non-null over null if same day).
4. **Pending vs Zero**:
   - When the latest visible report by `as_of` has `count IS NULL` / `numerator IS NULL` (with `settles_on`), the metric status is `"pending"` and JSON `value` is `null` (and `meets_limit` is `null`), **never `0`**.

---

## 5. Metric Definitions (Verified Against `sample_output.csv`)

- **`cost_per_outcome`** (unit: `USD`): `spend_usd / qualifying_outcomes` (confirmed when outcome `count` is non-null; `unavailable` if `count == 0`? Check scored data). Lower is better.
- **`max_confirmed_outcomes`** (unit: `count`): `qualifying_outcomes` (`count` of the request's `success_event`). Higher is better.
- **`net_value`** (unit: `USD`):
  - When `outcome_value_usd` is given (e.g. `case_12`: `$26.0`): `net_value = qualifying_outcomes * outcome_value_usd - spend_usd`.
  - Efficiency for ranking across capped scopes (observed in `case_12` rationale): `net_value / spend_usd` (`$329 / $61 = $5.39/$` vs `$343 / $73 = $4.70/$`).
  - When `outcome_value_usd` is blank and per-ad contribution or `incentive_cost_usd` is in `question` / request: must parse/use those per-ad contribution terms and incentives cleanly via LLM/tool context.
- **Secondary metric** (unit: `percent`): `round(numerator / denominator * 100, 2)` when `numerator` is non-null. Check `value <= limit` or `value >= limit` per `secondary_operator`.

---

## 6. Exact Output Columns & JSON Shapes (Verbatim from `dataset/output_json.md`)

Header order (`dataset/output.csv` and `problem_statement.md`):
```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```
- Each `_json` cell is a compact single-line JSON array of objects (`[]` for empty, `null` for pending/undefined, `0` for measured zero). UTF-8 with LF line endings.

Verbatim examples from `dataset/output_json.md`:

### `allocations_json`
```json
[
  {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 55}
]
```

### `decision_metrics_json`
- Valid `status` values: `"confirmed"`, `"pending"`, `"unavailable"`, `"partial_window"`, `"projected"`.
- `meets_limit`: `true`, `false`, or `null`.
```json
[
  {
    "ad_variant_id": "ad_12",
    "scope": {"scope_id": "scope_110"},
    "primary": {"name": "cost_per_outcome", "value": 9, "unit": "USD", "status": "confirmed"},
    "secondary": {
      "name": "seven_day_uninstall_rate",
      "value": 4,
      "unit": "percent",
      "status": "confirmed",
      "operator": "<=",
      "limit": 10,
      "meets_limit": true
    }
  }
]
```
*(Observed optional extra fields in `sample_output.csv`: `spend_usd`, `qualifying_outcomes` on the outer object; `numerator`, `denominator` inside `secondary`.)*

### `creative_recommendations_json`
- Use `null` for `ad_variant_id` for a new idea with no base variant.
```json
[
  {
    "ad_variant_id": "ad_13",
    "element": "video opening",
    "proposed_change": "Open with the Order ahead in the app phone shot.",
    "reference": "00:03–00:04"
  }
]
```
*(Observed optional extra fields in `sample_output.csv`: `reason`, `source_id`.)*

### `comparisons_json`
```json
[
  {
    "status": "analyzed",
    "comparison_id": "ab-test_01",
    "arms": ["arm_01", "arm_02"],
    "varied": ["video attached versus text only"],
    "held_fixed": ["copy", "CTA", "offer", "audience", "placement", "spend"],
    "finding": "Video was cheaper at $6 per fulfilled order, but 12% uninstalls missed the 10% limit. Text passed at 4% and cost $9 per order."
  },
  {
    "status": "proposed",
    "comparison_id": null,
    "arms": ["current opening", "order ahead shown first"],
    "varied": ["opening scene"],
    "held_fixed": ["Seattle audience", "copy", "CTA", "offer", "placement"],
    "decision_rule": "Switch if the edit lowers cost per fulfilled first order and seven-day uninstalls stay at or below 10% after both arms settle."
  }
]
```
*(Optional fields per `output_json.md` when test prices / deadline are given: `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `fits_deadline`.)*

### `evidence_refs_json`
```json
[
  {"source_id": "secondary-report_02", "detail": "Boston text had one uninstall across 25 reviewed installs."}
]
```

---

## 7. Five Sample Cases End-to-End (`sample_output.csv` vs Evidence)

1. **`case_01` (`campaign_03` Starbucks, `as_of=2026-06-05`, `$180`, `cost_per_outcome`, `seven_day_uninstall_rate <= 10%`)**:
   - **Boston (`scope_110`, cap `$70`)**: `ab-test_01` compared `ad_13` video (`$72 / 12 = $6.00`, uninstalls `3/25 = 12%` FAIL) vs `ad_12` text (`$72 / 8 = $9.00`, uninstalls `1/25 = 4%` PASS). `ad-limit_01` (effective/reported `2026-06-05`) caps `ad_12` in `scope_110` at `$55` -> allocates **`$55` to `ad_12` in `scope_110`**.
   - **Seattle (`scope_29`, cap `$110`)**: `ad_13` video (`$90 / 15 = $6.00`, uninstalls `1/30 = 3.33%` PASS). `ad_12` text (`$90 / 9 = $10.00`) has `secondary-report_04` (`numerator=None, settles_on=2026-06-08`); `secondary-report_05` (`reported_on=2026-06-08`) is **after `as_of`**, so Seattle text is **pending (`null`)** and cannot beat video today -> allocates **`$110` to `ad_13` in `scope_29`**, leaving **`$15` unallocated**.
   - **Creative & Comparison**: `video-segment_02` (`3000–4000 ms`, `00:03–00:04`) had 36 CTA clicks out of 690 starts vs 14/1180 in `0–3s`; proposes testing the phone shot ("Order ahead in the app") as the opening scene while holding audience/copy/CTA/offer/placement fixed.

2. **`case_02` (`campaign_01` IKEA, `as_of=2026-01-17`, `$171`, `cost_per_outcome`, `kit_request_rejection_rate <= 8%`)**:
   - **Trap**: `scope_35` (Chicago, `18–24`, `eligible=0`) had 30 requests (`ad_03`, `$63 / 30 = $2.10`? Wait: `delivery_20` had 30 confirmed outcomes, `7/37 = 18.9%` rejection, AND `eligible=0`), and `scope_64` (Stockholm, `eligible=0`) is ineligible.
   - **Eligible Chicago (`scope_40`, `18+`, cap `$77`)**: `ad_05` (`$3.60`, `20%` rej FAIL), `ad_02` (`$5.12`, pending `2026-01-18`), `ad_04` (`$75 / 19 = $3.95`, `1/20 = 5%` PASS) -> **`$77` to `ad_04`**.
   - **Eligible NYC (`scope_54`, `18+`, cap `$77`)**: `ad_05` (`$52 / 19 = $2.74`, `1/20 = 5%` PASS) -> **`$77` to `ad_05`**.
   - Total allocated `$154`, **`$17` unallocated** due to `$77 + $77` scope caps.

3. **`case_03` (`campaign_02` Target, `as_of=2026-12-11`, `$185`, `max_confirmed_outcomes`, `late_gift_fulfillment_rate <= 6%`)**:
   - `scope_50` & `scope_111` are `eligible=0`. `scope_115` (Twin Cities Facebook) is `eligible=1` with **`max_spend_usd=0.0`** ("Twin Cities buy has ended").
   - In Chicago (`scope_76`, cap `$73`): `ad_08` has highest outcomes (19), but `4/23 = 17.39%` late > `6%` FAIL (max tolerated on 23 would be 1). `ad_11` (13) has pending secondary (`settles_on=2026-12-12 > as_of`). **`ad_06`** has 15 outcomes and `1/24 = 4.17% <= 6%` PASS -> **`$73` to `ad_06` in `scope_76`**, **`$112` unallocated**.

4. **`case_12` (`campaign_11` Barnes & Noble, `as_of=2026-12-16`, `$125`, `net_value`, `outcome_value_usd=26.0`, `playset_return_rate <= 13%`)**:
   - `scope_41` & `scope_102` (`18–24`) are `eligible=0`. Eligible scopes: `scope_46` (Northeast, cap `$89`) and `scope_101` (Midwest, cap `$75`).
   - In both markets, `ad_51` fails return rate (`17.39%`, `18.18% > 13%`) and `ad_52` is pending (`settles_on=2026-12-17 > as_of`). `ad_53` passes both (`5.88%` in NE, `6.25%` in MW) and beats `ad_50`.
   - Net value: Midwest `ad_53` = `15*26 - 61 = $329` (`$5.39/$ spend`); Northeast `ad_53` = `16*26 - 73 = $343` (`$4.70/$ spend`).
   - Rationale orders Midwest first (`$75` cap) and puts remaining `$50` in Northeast (`$125` total, **`$0` unallocated**).

5. **`case_32` (`campaign_22` CHAGEE, `as_of=2026-07-12`, `$40`, `cost_per_outcome`, `paid_pickup_cancellation_rate <= 8%`)**:
   - `scope_123` (Los Angeles, `eligible=1`, cap `$40`): `ab-test_32` compared `ad_102` (one-cup oolong, `$36 / 18 = $2.00`, `2%` cancel) vs `ad_101` (two-cup matcha, `$36 / 12 = $3.00`, `3%` cancel).
   - **Confounder trap**: `ab-test_32` varied **both flavor AND cup composition**, so the designer cannot credit single-cup framing alone!
   - Allocation: **`$40` to `ad_102` in `scope_123`**, **`$0` unallocated**.
   - Creative & Comparison: `analyzed` `ab-test_32` states the confounder; `proposed` test keeps oolong flavor fixed and tests 1-cup vs 2-cup oolong still.

---

## 8. Traps Discovered in the Data

1. **Future-dated `reported_on` rows** in `outcome_reports` (54), `secondary_reports` (71), and `ad_limits` (116) — must be stripped in the SQLite data layer using `reported_on <= as_of`.
2. **Multi-snapshot replacement** in `outcome_reports` (167 pairs) and `secondary_reports` (76 pairs): cumulative/pending rows followed by signed reviews or settled rows; must select the latest `reported_on <= as_of`.
3. **Pending (`NULL`) vs Zero (`0`)**: `outcome_reports.count IS NULL` (62) and `secondary_reports.numerator IS NULL` (77) always have `settles_on` set. Never coerce `NULL` to `0`.
4. **`ad_limits` `reported_on` vs `effective_on`**: 68 rows have `reported_on <= as_of` AND `effective_on > as_of` (e.g., future cap changes announced before `as_of`). Also multiple limits exist per `(scope_id, ad_id)` (194 pairs).
5. **Eligible scope with `max_spend_usd = 0.0`**: e.g. `case_03` Twin Cities (`scope_115`, `eligible=1`, `max_spend_usd=0.0`) means the buy has ended; cannot allocate `> $0`.
6. **Same city, different audience/age_band eligibility**: e.g. `case_02` Chicago `18–24` (`eligible=0`) vs `18+` (`eligible=1`). Must filter strictly by `scope_id` (`eligible == 1`), not region string.
7. **Peer scopes have `case_id IS NULL` and `eligible IS NULL`** (45 rows): peer ads (`ad_source = 'peer'`) must never be funded and must still respect `<= request.as_of` if used as benchmarks.
8. **Carousel & text-only ads in `ads.sqlite`**: 8 ads have `media_path = ""` (text-only) and 6 ads have `\n`-separated multi-image paths (carousels). Creative tools must split on `\n` and handle empty paths.
9. **Confounded A/B tests**: `ab_tests` contains comparisons where >1 variable changed (e.g., `ab-test_32` changed flavor + cup count); agent must not attribute lift to a single creative element when confounded.
10. **`net_value` terms in `question` text**: 16 scored `net_value` requests leave `outcome_value_usd` blank in the CSV and instead specify per-ad signed contribution terms inside `question` (plus 10 scored rows have `incentive_cost_usd`).
11. **Test cost & deadline feasibility**: when `question` gives arm prices / fees or a result deadline, `comparisons_json` requires `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and (when applicable) `fits_deadline`, while `unallocated_budget_usd` is still computed from **rollout allocations alone** (`problem_statement.md` line 34).

---

## 9. Open Questions (Top 5+)

1. **`ad_limits.effective_on > as_of` when `reported_on <= as_of`**: In the 68 cases where an `ad_limit` is reported on/before `as_of` with a future `effective_on` (e.g., "next inventory check" or "next release"), should Phase 1/2 expose both current active limits (`effective_on <= as_of`) and upcoming announced limits (`reported_on <= as_of AND effective_on > as_of`), or treat future `effective_on` relative to `decision_deadline`?
2. **`outcome_reports` / `secondary_reports` with `settles_on <= as_of` and `count IS NULL`**: What happens on the ~12 rows where a pending report row has `settles_on <= as_of`? Does another row on `reported_on <= as_of` supersede it, or should those be treated as still unsettled/unavailable?
3. **`net_value` with `incentive_cost_usd` & per-ad contribution terms**: Confirm exact formula when both `outcome_value_usd` (or per-ad signed contribution in `question`) and `incentive_cost_usd` appear (e.g., is `incentive_cost_usd` subtracted per qualifying outcome or per funnel/incentive unit?).
4. **LLM & VLM provider / API budget for 500 cases + evaluator**: Which provider/model(s) and API keys will be configured in `.env` for runtime agent + VLM creative inspection + LLM judge, and is there a dollar cap for the 500-case run?
5. **`code/data/` naming vs `code.zip` exclusion rule**: `PLAN.md` §4 puts our SQLite-reader Python package at `code/data/`, while `PLAN.md` §6 says "excludes `data/`, `dataset/`". Confirm we only exclude `dataset/` and local caches (keeping `code/data/` inside `code.zip`!).
