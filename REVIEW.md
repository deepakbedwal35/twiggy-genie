# Selection review and walkthrough

## Mandatory requirements

| Area | Evidence | Limits |
|---|---|---|
| M1 · Auth and profiles | Signup, login, profile editing, eval tokens, Argon2, per-user state. test_commerce.py checks password verification and isolation. | Guest tokens last 24 hours. Use synthetic demo data. |
| M2 · Commerce | 120 venues, 3,000 dishes, typed filters, menu, cart, cancellation and five timed stages. Tests cover closed venues, ETA filters and lifecycle. | The dataset is_open flag controls availability. Coordinates drive distance. Free text addresses are not geocoded. |
| M3 · MCP | Eight typed tools at /mcp. Production Inspector discovery and authenticated cart passed. The SDK exercised all eight. Expiry, concurrent replay, user mismatch, wrong amount and stale edits are tested. | External clients must ask for consent. The server verifies IDs and the second quote but cannot establish who typed yes. |
| M4 · Agent | Genie uses MCP. dialogue.py covers quantities, a less-spicy swap, explicit yes, refusal and tracking. extended.py exercises Groq, memory, ambiguous choices and combined constraints. | Complex requests can require clarification. Ask for multiple dishes one at a time. |
| M5 · Guardrails | Profile and cart restrictions are applied again during checkout. Unknown profile allergens block orders. Restaurant descriptions are removed before serving tools. | Allergy detection depends on catalogue labels. Save allergies in Profile. No cross-contact data is available. |
| M6 · Evaluation | All 40 official examples run through chat. Reports separate tasks, failures, calls, time, usage and costs. See README and raw JSON. | Five inventory misses. Zero transport errors on GitHub Actions, nine on the Mac before retries. No access to hidden cases. |

## Optional coverage

- G1 streams tool events and response fragments. Expand the trace for timing.
- G2 ranks prior non-cancelled order lines by frequency. Say “hello” or “my usual”.
- G3 streams status changes via SSE and reconnects after interruption. The full 80-second timeline has unit coverage. Forced network interruption has not been tested on every browser.
- Bonuses include Hinglish, time-of-day suggestions and browser speech input and output. Speech depends on browser support and microphone permission. Shared group links and weather-based suggestions are absent.

## Three questions to rehearse

**Why put confirmation in code?** A model can misread text. The database binds a random five-minute ID to a user's current cart. Edits invalidate the quote. One transaction consumes it and creates an order. Above ₹2,000 the first ID is exchanged for a fresh one after checking the exact total. Show that the first yes leaves order history empty.

**When does Genie ask?** It asks when a dish, edit target or choice is unclear. It can preview a safe concrete request. A proposed substitute does not enter the cart until the user says “try it”. Only explicit consent can place the preview.

**Which evaluation failed?** Case 15 requests chicken biryani for two in Delhi. Initial output was a generic decline. The revised flow searches affordable alternatives and quotes two portions before changing the cart. It still counts as a miss because the exact requested dish is unavailable. Do not inflate the score by accepting an unsolicited substitution.

## Independent review decisions

Claude identified the external high-value checkout gap, incomplete allergy parsing, search overhead, memory limitations and missing CI. The fixes include a second quote, combined allergy checks, ranked dish matches, history-aware suggestions and GitHub Actions. The official sample mean fell from 8.15 to 3.48 MCP calls per case.

We retained explicit budget limits. Case 5 has a ₹400 budget and no matching Pune paneer biryani. Raising the budget silently would not solve the missing inventory. Run dialogue.py to demonstrate a real high-value cart instead. We also retained deterministic parsing for common requests so an unavailable language provider cannot prevent a safe checkout.
