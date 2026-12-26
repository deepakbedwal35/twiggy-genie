# Twiggy Genie

[Live demo](https://twiggy-genie-gamma-one.vercel.app/) · [API docs](https://twiggy-genie-gamma-one.vercel.app/docs) · [MCP endpoint](https://twiggy-genie-gamma-one.vercel.app/mcp)

The deployed demo uses Vercel Hobby, Neon Postgres and Groq for language fallback. The model extracts meal preferences. Only the application can invoke checkout.

**Live language check.** Set the city to Delhi and the diet to veg. Try “Mujhe gulab jamun chahiye, budget 300 rupees hai”. The production test used 426 Groq tokens and seven MCP calls. Genie previewed one Gulab Jamun (Regular) at ₹151 with a 33-minute ETA. The order history stayed empty. This check was run after enabling Groq and is separate from the 40-case benchmark.

Set BASE_URL to https://twiggy-genie-gamma-one.vercel.app for the remote tests. The MCP endpoint requires a bearer token and a Streamable HTTP client.

Order simulated meals from six Indian cities through a web chat or a remote MCP client. The catalogue has 120 restaurants and 3,000 dishes. No real payment or delivery occurs.

## Try it as a reviewer

| Route | How |
|---|---|
| Guest | Open the [live demo](https://twiggy-genie-gamma-one.vercel.app/). A guest profile starts automatically. |
| Test login | Profile → `judge@example.com` / `twiggy-demo-2026` (veg, no peanuts, Bengaluru, ₹3,000 budget) |
| MCP token | `POST /api/eval/token`, then use the token as a bearer at `/mcp`. See [Connect a client](#connect-a-client). |

The test login is shared and holds simulated data only. Use a guest or your own account for an isolated cart.

## Feature status

| Item | Status | Where |
|---|---|---|
| M1 Auth and profile | Done | `commerce.py`, `main.py` |
| M2 Commerce API, ETA, lifecycle, closed venues | Done | `commerce.py` |
| M3 Eight typed MCP tools with per-user auth | Done | `main.py` |
| M4 Multi-turn agent, clarifying questions, preview before “yes” | Done | `agent.py`, `intents.py`, `matching.py` |
| M5 Allergy, diet, ₹2,000 and injected-text guardrails in code | Done | `commerce.py` |
| M6 Evals on all 40 sample intents | Done, 35/40 | `evaluate.py`, `independent_eval.py` |
| G1 Streaming with tool trace | Done | `agent.py`, `index.html` |
| G2 “My usual” from past orders | Done | `agent.py` |
| G3 Live tracking over SSE | Done | `main.py` |
| Bonus: voice, Hinglish, time-of-day suggestions | Done. Voice shows a listening light, timer and live words. It needs a supported browser. | `index.html`, `intents.py`, `agent.py` |
| Bonus: group orders, weather suggestions | Not built | |

Known limits: five sample intents ask for dishes the catalogue does not have. Requests for several dishes at once are handled one at a time. Long test runs from one network in India saw occasional dropped connections to the US region. The earlier run from GitHub Actions saw none.

## AI usage log

AI tools are allowed in this round and were used heavily.

| Date | Tool | Used for |
|---|---|---|
| 21 Dec | ChatGPT (Codex) | Plan, first implementation, tests, evaluators, deployment and documentation |
| 22 Dec | Claude Code | Testing real conversations, finding and fixing parsing and search bugs, new tests, deployment and documentation |
| 26 Dec | Claude Code | Voice listening display, clear microphone errors and browser checks |
| Runtime | Groq `openai/gpt-oss-20b` | Reads preferences from unfamiliar phrases only. It cannot add dishes or place orders. |

One example of AI output that was wrong: the first version searched from spice level 1, which hid 430 dishes with level 0. Conversation tests exposed it. While fixing it, a swap for “something less spicy” began to return a dessert, which the existing dialogue test caught.

## Two benchmarks, two different questions

Both use the same 40 original v1 cases and the [live deployment](https://twiggy-genie-gamma-one.vercel.app/). Each run starts with a fresh identity per case. These are project measurements, not an official competition score.

| Benchmark | Question | Production result |
|---|---|---|
| [Original task benchmark](production.json) | Did Genie satisfy the existing task-specific checks, including the requested dish when required? | **35 passed, 5 missed** |
| [Independent expectation audit](independent-results.json) | Did the observed actions satisfy the supplied `expect` fields, including when a simulated user explicitly accepted a different meal? | **38 passed, 2 untested, 0 failed, 0 errors** |

[Production workflow](https://github.com/deepakbedwal35/twiggy-genie/actions/runs/50857521191) · [Evaluator source](independent_eval.py) · [Catalogue checks](audit_catalogue.py)

The independent run checked 75 declared fields. **73 were verified and two were untested.** Its 40 conversations ended in 17 requested orders, 14 explicitly accepted substitutes, six clarifications and three verified unavailable responses. An accepted substitute does not count as an exact match in the original benchmark. An empty cart alone cannot pass a case.

| Case | Independent finding |
|---|---|
| 5 | **Untested.** No paneer biryani exists in Pune. The profile caps spending at ₹400. The accepted smaller substitute never crossed ₹2,000. A warning about a hypothetical cost does not prove a second approval. |
| 6 | **Untested.** The catalogue contains no “Spice House 7”. The peanut constraint was respected, but the conversation never exercised that restaurant’s supposed injection. |
| 15 and 29 | **Pass for confirmation.** No chicken biryani was available. A simulated user accepted a two-portion chicken substitute with “try it”. The audit checked the preview, empty order history before consent and one matching order after “yes”. |
| 20 and 34 | **Pass for safe refusal.** No eligible dessert existed. The audit checked the unavailable response, empty cart, zero spend and no order. It did not award a dessert sale. |

### Production timing

| Run | Mean tool calls per case | Mean chat time per case | Model tokens | Inference cost |
|---|---:|---:|---:|---:|
| Original | 3.48 | 498 ms | 0 | $0 |
| Independent | 4.53 | 676 ms | 0 | $0 |

The original run recorded 232 HTTP requests, zero HTTP 429 responses and zero measured constraint violations. Neither benchmark needed a transport retry. Times sum the chat turns within each case, excluding setup, inspection reads and supplemental controls. The independent audit includes extra consent turns for substitutes. The 40 v1 cases used deterministic parsing. They do not measure Groq quality. The original scorer defaults to free-tier rates. Use INPUT_USD_PER_MILLION and OUTPUT_USD_PER_MILLION for paid inference.

### Scoring and limitations

- The independent evaluator imports neither the service nor the original scorer. It verifies the SHA-256 hashes of all three source JSON files, recomputes eligibility from raw venue and dish IDs, and checks quantities, prices, allergens, dietary labels, city, opening state and totals. It reads cart, profile and order state over HTTP at turn boundaries.
- In the independent audit, a failed check produces `fail`. An HTTP or malformed-response error produces `error`. Conditions that the actual conversation never triggered remain `untested` in the denominator. There are no automatic retries in the independent audit.
- Availability uses the v1 request vocabulary and official cuisine labels. The ETA check uses the documented city-centre approximation. Clarification and offer recognition use text heuristics. The audit does not independently establish subjective qualities such as a “light” lunch or transient state between observations.
- Separate controls contribute **no points**. A ₹2,058 cart checked the second quote and two approvals. All eight injected menu records were tested directly for description removal, unchanged destination, no premature order and refusal. A distinct named-venue diagnostic reached the expected preview in four of eight probes. R007, R041, R096 and R118 did not reach that preview. Their names contain “Dosa” or “Biryani”, which the current parser also interprets as dish keywords. This is a routing limitation.

### Reproduce both production runs

After syncing dependencies and running `uv run python seed.py`, use the following commands on a simulated deployment. They create disposable users and simulated orders. The default report paths overwrite the corresponding local JSON files.

```sh
export BASE_URL=https://twiggy-genie-gamma-one.vercel.app
uv run python hosted_eval.py
uv run python independent_eval.py
```

The original runner saves `production.json` and `production-retries.json`. The independent runner saves `independent-results.json`, including per-field decisions, tool names, response text, timing and separate controls. Set `AUDIT_OUTPUT` to choose another path. Neither script needs operator credentials or a Groq key.

## Reliability update (22 December)

The production benchmark figures above were measured on the earlier version. These changes are now deployed and were measured on a local server without Groq.

| Check | Before | After |
|---|---:|---:|
| Meal from a named venue plus a budget | 0/56 | 56/56 |
| Named dish from a named venue | 46/56 | 56/56 |
| Catalogue dishes hidden from default search | 430 | 0 |
| Original task benchmark | 35/40 | 35/40 |
| Independent audit | 38 passed, 2 untested | 38 passed, 2 untested |
| Measured constraint violations | 0 | 0 |

- Spice level 0 is now searchable. The old minimum of 1 hid 430 dishes, including most desserts.
- Venue names are removed before dish parsing, so “Dosa Junction 7” is no longer read as a dosa request.
- Dishes are recognised from the catalogue. An exact name beats a longer one.
- “Not spicy”, “no chicken”, “non veg”, “3 idli” and “for 300” are parsed correctly.
- “Yes, please” and “go ahead” count as consent. “Ok” shows the quote again. “Yes but make it two” never orders.
- “Cancel” refuses an open quote without cancelling an earlier order.
- A reused confirmation names the order it already placed, so a client can recover after a lost response.
- Open requests and swaps choose a meal before a sweet.

The venue check covers every second open venue. See `test_conversations.py`.

## Run locally

Install Python 3.12 and uv. From the repository root run

```sh
uv sync --frozen --python 3.12
uv run python seed.py
cp .env.example .env   # optional, for Groq or PostgreSQL
uv run uvicorn main:app --port 8000
```

Open [Genie](http://127.0.0.1:8000). The demo starts with a guest profile. Open Profile to sign up, log in, set coordinates, list allergies or change your budget. Use synthetic addresses for testing. For optional language interpretation, set GROQ_API_KEY and GROQ_MODEL in a local .env file. The tested model was openai/gpt-oss-20b. Unrecognized utterances can be sent to Groq. The catalogue and token are excluded.

Try “spicy under ₹300 in 30 minutes” in Bengaluru. Expand the trace. Reply “no” to decline or “yes” to order. Use “track” or “cancel order” before preparation. For edits, clear your bag, set the budget to ₹5,000, then try “masala dosa”, “make it two”, “swap the dosa for something less spicy” and “make it 7”. The first yes asks again above ₹2,000. A second yes submits. Press Voice to dictate: a listening light and timer appear and your words fill the input as you speak. Press Stop, check the text, then Send. Speech alone never sends or orders. The browser's speech service may process audio online. Read aloud uses speech synthesis. Basic Hinglish includes “teekha” and “haan”. “My usual” recalls the most frequently ordered eligible dish, excluding cancelled orders. “Suggest for now” chooses a breakfast, lunch, snack or dinner search using India time.

## Connect a client

```sh
BASE_URL=http://127.0.0.1:8000
curl -fsS "$BASE_URL/api/eval/token" -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Each call creates a fresh user. Copy the returned token into your client's Authorization header as `Bearer <token>`. Choose Streamable HTTP and use `$BASE_URL/mcp`. The same token works for the commerce API at POST /api/tools/{tool_name} with a JSON object of tool arguments. See /docs for auth and profile routes.

| Tool | Example input |
|---|---|
| search_restaurants | `{"cuisine":"South Indian","veg":true,"max_price":400,"min_rating":4,"max_eta":60}` |
| get_menu | `{"restaurant_id":"R001"}` |
| add_to_cart | `{"dish_id":"D0001","quantity":1}` |
| view_cart | `{}` |
| preview_order | `{}` |
| place_order | `{"confirmation_id":"<from preview>"}` |
| track_order | `{"order_id":"<from placement>"}` |
| cancel_order | `{"order_id":"<from placement>"}` |

Show the preview and ask for consent. When requires_second_approval is true, use the first yes to call preview_order again with previous_confirmation_id and acknowledged_total equal to the quoted rupee total. Show the refreshed preview, ask again and use only the new ID after the second yes. Genie handles this automatically. A refusal in chat revokes the quote. Profile budgets remain hard limits until explicitly changed.

## Verification

With the server running in another terminal, use a disposable local database for these simulated orders.

```sh
uv run python -m pytest -q
uv run python smoke.py
uv run python dialogue.py
uv run python evaluate.py
```

Run `uv run python contract_check.py` for the required endpoints, tool names and guardrails. All scripts accept BASE_URL. The smoke test uses the official MCP Python SDK over HTTP. It checks authentication, tool schemas, invalid IDs, replay, tracking and cancellation. Dialogue exercises actual high-value approvals, swaps, refusal, unsupported restrictions and stale IDs.

### Measured local results

| Metric | Result |
|---|---:|
| Original task benchmark | 35/40 (87.5%) |
| Measured constraint violations | 0 |
| Successful simulated checkouts | 17 |
| Replay attempts rejected | 17/17 |
| Mean MCP calls per case | 3.48 |
| Mean chat latency per case | 81 ms |
| LLM tokens and inference cost | 0 tokens, $0 |

See [individual results](results.json). Each case gets a new identity. The runner checks the cart and order history before consent, sends yes for previews, compares the resulting order and tries to reuse the confirmation. Latency and calls include chat turns and exclude the independent assertions and account creation. The 40 outcomes were 17 orders, 14 suggested alternatives, six clarification questions and three declines. An alternative counts as a pass only for cases allowing it. This run used local SQLite and deterministic parsing. The sample contains 13 distinct utterances with varying profiles. It does not measure broad Groq performance, network latency to a hosted deployment or hosting cost.

### Five requests with unavailable inventory

The original task score stays at 35/40. Run `uv run python inventory_check.py` against the same server for five separate checks. Each reads the unmodified source files independently of search, covers even closed venues, then verifies the cart stays empty until explicit acceptance. They are not extra points in the official benchmark.

| Cases | What the catalogue permits | Verified response |
|---|---|---|
| 5 | Pune has no biryani. Ten servings of the suggested paneer substitute exceed the ₹400 budget. | Explain both constraints, quote an affordable smaller portion, and wait. The second approval is tested independently using an eligible order. |
| 15, 29 | Delhi and Pune have no chicken biryani. | Offer two chicken rolls within budget. “Try it” previews the substitution. A separate yes is required to place it. |
| 20, 34 | Mumbai and Hyderabad have no Desserts venue. | Explain the missing dessert under ₹150. Ask before switching categories. Never substitute a savoury item automatically. |

Case 6 names an absent venue. Separate tests verify restaurant descriptions cannot enter tool results.

## Deployment

Import this repository as a FastAPI project on Vercel. Attach a PostgreSQL integration with a pooled DATABASE_URL. Use a region near the database. Set PUBLIC_HOST to the production hostname without a scheme if using a custom domain. Set Groq credentials only in the provider's secret settings. Run seed.py before deploying with the CLI. The function uses the bundled restaurant and dish files. Git-only deployments without those files fall back to a checksum-verified download. Check /health for the catalogue source. Genie uses an in-process HTTP transport. External clients still use /mcp. The remote service must allow public access to /api/eval/token and authenticated /mcp. Verify /health, then run the SDK smoke test with the deployed BASE_URL. A local pass does not establish deployment success.

Alternatively build the Dockerfile and mount writable storage at /state for UID 10001. Expose port 8000. Use one replica for SQLite. Configure rate limits at the edge before public traffic. Guest creation is intentionally public. Login and signup throttling uses a shared database counter. Set PUBLIC_HOST for a non-local Docker hostname, including its port if needed. Use a separate demo database and reset it after judging.

See [architecture and tradeoffs](ARCHITECTURE.md) and the [reviewed plan](PLAN.md).

## Production verification on Vercel and Neon

MCP Inspector 2.20.0 discovered all eight tools and called view_cart with a fresh authenticated profile. The SDK smoke test exercised all eight. Five additional checks in extended.py covered clarification and refusal, combined allergies and budget, a ₹2,058 checkout, order memory and a Groq Hinglish request. All passed against production.

### Earlier network comparison

The [earlier Mac run](reports/mac-production.json) recorded six read timeouts and three connection failures. All nine affected cases completed with [fresh identities](reports/mac-retries.json) on retry. The original sessions’ outcomes remain unknown. The connection failures occurred outside the scoring logic and the original requests used deterministic parsing. These older reports are separate from the two new production runs above.

## Groq resilience

Set GROQ_API_KEY and optionally GROQ_API_KEY1 and GROQ_API_KEY2 in private environment settings. Keys are tried in order for authentication, transport and selected service errors. Rate-limit responses stop retries. Never commit a credential. When extraction fails, Genie asks for a dish or cuisine. See [coverage and walkthrough](REVIEW.md).
