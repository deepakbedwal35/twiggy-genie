# Twiggy Genie implementation plan

Each milestone gets a separate commit and push to a new public repository.

1. Bootstrap FastAPI, SQLite and the official Python MCP SDK. Fetch the pinned dataset and verify IDs, counts and schema. Keep raw challenge data out of Git.
2. Build signup, login, profile, eval tokens and commerce. Use server-side diet, allergy, price, city, ETA and opening checks. Test ownership and cart edits.
3. Expose eight typed tools over authenticated Streamable HTTP at /mcp. Bind expiring single-use previews to user and cart revision. Require a second approval above ₹2,000. Test races, replay, cross-user access and lifecycle using an SDK client.
4. Build Genie with a constrained intent parser, MCP client and explicit confirmation state machine. Stream tool events, cart and tracking into a responsive UI. Support edits, clarification, Hinglish and voice. Exclude descriptions from model context.
5. Run all 40 official intents through chat and MCP. Report success, violations, calls, latency and cost. Investigate failures and add regression tests.
6. Document architecture, token setup, real client walkthrough, deployment with persistent storage and demo. Verify deployed endpoints and GitHub history.

## Changes after Claude's plan review

Use a single SQLite write transaction for confirmation consumption and order creation. Require separate human approval above ₹2,000. Use integer rupees throughout because the source prices are whole rupees and there are no fees. Test the HTTP transport early and keep the exact eight required tool names. Run one worker with a persistent volume. Test injection with real descriptions because the named venue in intent 6 is absent.
