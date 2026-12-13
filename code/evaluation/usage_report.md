# Token Usage and Cost Analysis

- **Generated at (UTC):** 2026-12-13T01:34:38+00:00
- **Requests evaluated:** 500
- **Total input tokens:** 2,116,449
- **Total output tokens:** 316,287
- **Total tokens:** 2,432,736 (avg 4,865.5 tokens/request)
- **Live reasoning/repair calls recorded across all 500 traces:** 529 (25 canary: 29 calls, 3 repairs; 475 resumed: 500 calls, 22 repairs)
- **Repairs / Strong escalations / Fallbacks:** 25 / 4 / 0
- **Estimated API cost (USD):** $0.00 (Google AI Studio free-tier quota)

## Model Breakdown (Trace Calls)

| Provider | Model | Calls |
|---|---|---:|
| Google Gemini API | `gemini-3.1-flash-lite` | 259 |
| Google Gemini API | `gemini-3.5-flash-lite` | 266 |
| Google Gemini API | `gemini-4-hydrogen` | 4 |
| Google Gemini API (Judge) | `gemma-4-31b-it` | 40 |

## Today's Pacific Quota Counters (`.cache/quota_<date>.json`)

| Model | Live Calls Today (PT) |
|---|---:|
| `gemini-3.1-flash-lite` | 274 |
| `gemini-3.5-flash-lite` | 499 |
| `gemini-3.8-flash` | 4 |
| `gemini-4-hydrogen` | 9 |
| `gemma-4-31b-it` | 53 |

## Adversarial Suite Calls: 3 perturbation cases executed.
