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
| Mean MCP calls per case | 3.53 |
| Mean chat latency per case | 73.1 ms |
| LLM tokens and inference cost | 0 tokens, $0 |

See [individual results](results.json). Each case gets a new identity. The runner checks the cart and order history before consent, sends yes for previews, compares the resulting order and tries to reuse the confirmation. Latency and calls include chat turns and exclude the independent assertions and account creation. The 40 outcomes were 17 orders, 14 suggested alternatives, six clarification questions and three declines. An alternative counts as a pass only for cases allowing it. This run used local SQLite and deterministic parsing. The sample contains 13 distinct utterances with varying profiles. It does not measure broad Groq performance, network latency to a hosted deployment or hosting cost.

**Five misses.** Case 5 requests ten paneer biryanis in Pune with ₹400. The venue inventory did not support the request, so no high-value preview was possible. Cases 15 and 29 request chicken biryani for two in Delhi and Pune. Cases 20 and 34 request desserts under ₹150 in Mumbai and Hyderabad. These had no exact eligible match. Initially Genie only declined. It now quotes a safe alternative where possible and waits for “try it”. These still count as missed tasks. Case 6 names a venue absent from the dataset. Separate tests check that descriptions never reach tool results.

## Deployment

Import this repository as a FastAPI project on Vercel. Attach a PostgreSQL integration with a pooled DATABASE_URL. Use a region near the database. Set PUBLIC_HOST to the production hostname without a scheme if using a custom domain. Set Groq credentials only in the provider's secret settings. The function fetches the checksum-verified catalogue on cold start and uses an in-process HTTP transport for Genie. External clients still use /mcp. The remote service must allow public access to /api/eval/token and authenticated /mcp. Verify /health, then run the SDK smoke test with the deployed BASE_URL. A local pass does not establish deployment success.

Alternatively build the Dockerfile and mount writable storage at /state for UID 10001. Expose port 8000. Use one replica for SQLite. Configure rate limits at the edge before public traffic. Guest creation is intentionally public. Login and signup throttling uses a shared database counter. Set PUBLIC_HOST for a non-local Docker hostname, including its port if needed. Use a separate demo database and reset it after judging.

See [architecture and tradeoffs](ARCHITECTURE.md) and the [reviewed plan](PLAN.md).

## Production verification on Vercel and Neon

MCP Inspector 2.20.0 discovered all eight tools and called view_cart with a fresh authenticated profile. The SDK smoke test exercised all eight. Five additional checks in extended.py covered clarification and refusal, combined allergies and budget, a ₹2,058 checkout, order memory and a Groq Hinglish request. All passed against production.

The [three-worker run](production.json) passed **33/40 on first attempt**. Cases 1 and 2 timed out during the replay assertion. Case 5 timed out on cart inspection. On [fresh, sequential retries](production-retries.json), 1 and 2 passed and 5 declined safely. That yields **35/40 after retries**. A fresh identity cannot establish the original sessions’ final state.

The 37 completed first attempts recorded zero measured constraint violations, 15 completed checkouts, 3.46 mean MCP calls, 769 ms mean chat time and $0 LLM inference cost. Timed-out cases have unknown safety outcomes and are excluded from these averages. The official requests used deterministic parsing even with Groq enabled. The separate live Hinglish check used 432 tokens on this run. The cost calculation defaults to free-tier rates. Set INPUT_USD_PER_MILLION and OUTPUT_USD_PER_MILLION for a paid model.

With mcp-inspector on PATH and BASE_URL set, run `uv run python inspector_check.py`. The script uses a temporary disposable test profile and a temporary client configuration. Run `uv run python extended.py` with Groq enabled on the target service. The cloud deployment uses the Vercel CLI. A GitHub push runs CI but does not deploy.

To reproduce with three workers and separate single-worker retries, run

```sh
BASE_URL=https://twiggy-genie-gamma-one.vercel.app uv run python hosted_eval.py
```


## Groq resilience

Set GROQ_API_KEY and optionally GROQ_API_KEY1 and GROQ_API_KEY2 in private environment settings. Keys are tried in order for authentication, transport and selected service errors. Rate-limit responses stop retries. Never commit a credential. When extraction fails, Genie asks for a dish or cuisine. See [coverage and walkthrough](REVIEW.md).
