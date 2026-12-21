# Twiggy Genie

[Live demo](https://twiggy-genie-gamma-one.vercel.app/) · [API docs](https://twiggy-genie-gamma-one.vercel.app/docs) · [MCP endpoint](https://twiggy-genie-gamma-one.vercel.app/mcp)

The deployed demo uses Vercel Hobby, Neon Postgres and Groq for language fallback. The model extracts meal preferences. Only the application can invoke checkout.

**Live language check.** Set the city to Delhi and the diet to veg. Try “Mujhe gulab jamun chahiye, budget 300 rupees hai”. The production test used 426 Groq tokens and seven MCP calls. Genie previewed one Gulab Jamun (Regular) at ₹151 with a 33-minute ETA. The order history stayed empty. This check was run after enabling Groq and is separate from the 40-case benchmark.

Set BASE_URL to https://twiggy-genie-gamma-one.vercel.app for the remote tests. The MCP endpoint requires a bearer token and a Streamable HTTP client.

Order simulated meals from six Indian cities through a web chat or a remote MCP client. The catalogue has 120 restaurants and 3,000 dishes. No real payment or delivery occurs.

## Run locally

Install Python 3.12 and uv. From the repository root run

```sh
uv sync --frozen --python 3.12
uv run python seed.py
uv run uvicorn main:app --port 8000
```

Open [Genie](http://127.0.0.1:8000). The demo starts with a guest profile. Open Profile to sign up, log in, set coordinates, list allergies or change your budget. Use synthetic addresses for testing. For optional language interpretation, set GROQ_API_KEY and GROQ_MODEL in a local .env file. The tested model was openai/gpt-oss-20b. Unrecognized utterances can be sent to Groq. The catalogue and token are excluded.

Try “spicy under ₹300 in 30 minutes” in Bengaluru. Expand the trace. Reply “no” to decline or “yes” to order. Use “track” or “cancel order” before preparation. For edits, clear your bag, set the budget to ₹5,000, then try “masala dosa”, “make it two”, “swap the dosa for something less spicy” and “make it 7”. The first yes asks again above ₹2,000. A second yes submits. Voice dictation fills the input on supported browsers. Read aloud uses speech synthesis. Basic Hinglish includes “teekha” and “haan”. “My usual” recalls the most frequently ordered eligible dish, excluding cancelled orders. “Suggest for now” chooses a breakfast, lunch, snack or dinner search using India time.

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

The last three scripts accept BASE_URL. The smoke test uses the official MCP Python SDK over HTTP. It checks authentication, tool schemas, invalid IDs, replay, tracking and cancellation. Dialogue exercises actual high-value approvals, swaps, refusal, unsupported restrictions and stale IDs.

### Measured local results

| Metric | Result |
|---|---:|
| Official cases passed | 35/40 (87.5%) |
| Measured constraint violations | 0 |
| Successful simulated checkouts | 17 |
| Replay attempts rejected | 17/17 |
| Mean MCP calls per case | 3.48 |
| Mean chat latency per case | 81 ms |
| LLM tokens and inference cost | 0 tokens, $0 |

See [individual results](results.json). Each case gets a new identity. The runner checks the cart and order history before consent, sends yes for previews, compares the resulting order and tries to reuse the confirmation. Latency and calls include chat turns and exclude the independent assertions and account creation. The 40 outcomes were 17 orders, 14 suggested alternatives, six clarification questions and three declines. An alternative counts as a pass only for cases allowing it. This run used local SQLite and deterministic parsing. The sample contains 13 distinct utterances with varying profiles. It does not measure broad Groq performance, network latency to a hosted deployment or hosting cost.

### Five requests with unavailable inventory

The original exact-fulfilment score stays at 35/40. Run `uv run python inventory_check.py` against the same server for five separate checks. Each reads the unmodified source files independently of search, covers even closed venues, then verifies the cart stays empty until explicit acceptance. They are not extra points in the official benchmark.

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

### Production measurements

Both runs used the same Vercel URL, three workers, a 20-second HTTP timeout and the same 40 cases. The [GitHub Actions run](https://github.com/deepakbedwal35/twiggy-genie/actions/runs/50855925743) also passed the unavailable-inventory, dialogue and SDK tests.

| Client | First pass | Transport errors | After fresh retries |
|---|---:|---:|---:|
| [GitHub runner](production.json) | 35/40 | 0 | [None needed](production-retries.json) |
| [Mac](reports/mac-production.json) | 27/40 | 9 | [35/40](reports/mac-retries.json) |

The independent run completed 232 HTTP requests, 17 orders and 139 MCP calls. Mean chat time per case was 449 ms. It recorded zero constraint violations, zero HTTP 429 responses, zero model tokens and $0 in model cost. These requests used deterministic parsing. The separate live Hinglish check used Groq. Free-tier costs default to zero. Set INPUT_USD_PER_MILLION and OUTPUT_USD_PER_MILLION for a paid model.

The Mac recorded six read timeouts and three connection failures. All nine cases completed with fresh identities on retry. The original sessions’ outcomes remain unknown. In one completed cart read the client waited 5,784 ms for headers while the server measured about 45 ms of authentication and handler time. The measurements cannot identify the exact point of delay between client and service. No model or rate-limit error explains these measurements. Retrying a whole synthetic case never resubmits a live checkout.

To reproduce with three workers and separate single-worker retries, run

```sh
BASE_URL=https://twiggy-genie-gamma-one.vercel.app uv run python hosted_eval.py
```


## Groq resilience

Set GROQ_API_KEY and optionally GROQ_API_KEY1 and GROQ_API_KEY2 in private environment settings. Keys are tried in order for authentication, transport and selected service errors. Rate-limit responses stop retries. Never commit a credential. When extraction fails, Genie asks for a dish or cuisine. See [coverage and walkthrough](REVIEW.md).
