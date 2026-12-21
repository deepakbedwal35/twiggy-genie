# Twiggy Genie architecture

```mermaid
flowchart LR
  Web[Browser] -->|chat| Agent[Genie]
  Agent -->|unfamiliar phrases| Groq[Groq preference extraction]
  Agent -->|HTTP + bearer| MCP[FastMCP]
  External[External MCP client] -->|HTTP + bearer| MCP
  MCP --> Commerce
  Web -->|cart| REST[FastAPI]
  REST --> Commerce
  Commerce --> SQLite[SQLite or PostgreSQL]
  Commerce --> Catalogue
  SQLite -->|status snapshots| SSE
  SSE --> Web
```

## Trust boundaries

FastAPI authenticates each protected request. Passwords use Argon2. The database stores SHA-256 digests of random 24-hour bearer tokens. The eval endpoint creates a new identity and cannot select an existing user. A request-local context carries identity to tools. No tool takes a user ID. The local browser stores its bearer in session storage. Use TLS for remote access.

The CLI deployment bundles the original restaurant and dish JSON after checksum verification. The verified catalogue stays in memory, indexed by restaurant ID. /health reports whether the catalogue was bundled or fetched at cold start.

intents.py extracts structured preferences and manages the optional Groq fallback. matching.py ranks eligible MCP results and proposes explicit alternatives. agent.py handles conversation state and MCP transport. main.py authenticates requests and exposes the tools. commerce.py owns persistence, validation and checkout.

Database mutations used by async tools run on worker threads. Read-only tools, profiles and order lists reuse the authenticated request snapshot. Writes still reload and lock current state. Server-Timing reports authentication and response-start time. For streams this does not include the full body.

Descriptions are discarded on load, including eight containing instructions. Groq receives the unfamiliar user utterance and a preference schema only. Its response cannot place orders. Local parsing handles common dish names, quantities and constraints. Vague input or unclear edit targets trigger a question. Groq is optional. Free-form parsing can miss qualifications, so set persistent dietary restrictions in Profile.

## Commerce and checkout

The database holds indexed identities and token hashes. Each user's state is one JSON aggregate with profile, cart, preview, dialogue state and orders. SQLite uses BEGIN IMMEDIATE. PostgreSQL locks the affected user row with SELECT FOR UPDATE. Exceptions roll back the entire operation. This trades write throughput for a simple consistency boundary. Use a single replica for SQLite. For higher throughput, separate orders and line items and use row-level locking.

Menus and cart writes enforce catalogue allergy and diet labels. Jain requires veg and the Jain flag. Eggetarian excludes nonveg. A cart has one open restaurant in the delivery city. Prices are integer rupees without fees. Travel takes 2.5 minutes per kilometre using a local planar approximation. ETA adds the slowest prep time. Set both coordinates for a precise destination. Address text is a label and the default location is the city centre.

The current preview acts as the cart version. Every cart or profile change invalidates it. A five-minute random confirmation belongs to one user and one cart. Checkout recalculates eligibility, consumes the preview and creates the order in one transaction. Above ₹2,000 the first yes asks again. A separate second turn authorizes the order. A bearer authenticates the caller, so the system cannot prove a human typed the reply. External clients collect consent twice. The first ID is exchanged for a distinct ID bound to the verified total.

The simulator derives PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED at 20-second intervals from the stored timestamp. Cancellation works for the first two stages. SSE pushes changes to the most recent order every four seconds.
