# Twiggy Genie architecture

Twiggy has three entry points for ordering food. A customer can use the web
cart, chat with Genie, or connect an external assistant to the Model Context
Protocol (MCP) server. **The commerce services own the cart, calculate the
bill and decide whether an order can be placed.** The model interprets
language and proposes actions.

See the [README](README.md) for connection instructions, test accounts and
evaluation results. This document describes the implementation in this repository.

## Runtime layout

```mermaid
flowchart TD
    Web["Next.js web app"]
    Client["External assistant or MCP Inspector"]
    subgraph API["FastAPI application"]
        Rest["Commerce REST routes"]
        Genie["Genie agent"]
        MCP["MCP server at /mcp"]
        Tools["Shared Python tool functions"]
        Services["Commerce services and guardrails"]
        Sim["Order simulator"]
    end
    Web -->|JSON requests| Rest
    Web <-->|POST and streamed replies| Genie
    Client <-->|Streamable HTTP| MCP
    Genie --> Tools
    MCP --> Tools
    Tools --> Services
    Rest --> Services
    Genie -->|Cart edits and checkout| Services
    MCP -->|Checkout and tracking| Services
    Genie <-->|Action and search parameters| Models["Configured model providers"]
    Services --> DB[("PostgreSQL")]
    Sim --> DB
```

[FastAPI startup](backend/app/main.py) registers the REST routes, mounts the
stateless MCP transport and starts the simulator worker when its interval
is positive. They share one backend process. [Genie](backend/app/modules/genie/router.py) calls the
[tool functions](backend/app/mcp_server/server.py) and underlying services
in process. This avoids a second HTTP round trip and lets Genie combine a
cart edit and its preview in one transaction. An external MCP call has its
own database session.

| Capability | Web API | MCP tools |
| --- | --- | --- |
| Discover restaurants and menus | `GET /api/restaurants/search`, `GET /api/restaurants/{restaurant_id}/menu` | `search_restaurants`, `get_menu` |
| Build a cart | `GET /api/cart`, `POST /api/cart/items` | `view_cart`, `add_to_cart` |
| Review the bill | `POST /api/orders/preview`, `POST /api/orders/preview/confirm` | `preview_order`, `confirm_high_value_order` |
| Place an order | `POST /api/orders` | `place_order` |
| Track or cancel | `GET /api/orders/{order_id}`, `POST /api/orders/{order_id}/cancel` | `track_order`, `cancel_order` |

The MCP SDK publishes typed inputs and structured outputs. Genie also
supports quantity changes, removal and swaps through the cart service.
These edits are outside the nine public MCP tools.

## Design trade-offs

| Decision | Benefit | Cost or limitation |
| --- | --- | --- |
| Run REST, Genie and MCP in one FastAPI service | All entry points share the same ownership and checkout checks. Genie can update the cart and prepare a preview in one transaction. | A backend restart interrupts all three. In-process tests cannot detect a broken MCP transport, so the [direct MCP evaluator](evals/mcp_eval.py) also exercises HTTP. |
| Use models for interpretation and Python for checkout | A model can interpret a follow-up like “make it two”. The service still checks the actual dish, price, cart version and approval. | A provider timeout can delay a reply. Local rules handle familiar requests but cover fewer phrasings. Unknown dish names can require clarification. |
| Rank individual dishes after a batched menu read | One dish must satisfy the full budget, ETA and dietary constraints. Combining the cheapest price and fastest prep time from different dishes would give false matches. | The API reads and ranks more rows per request. This is practical for the supplied 3,000 dishes. A larger catalogue would benefit from pushing more filters into SQL. |
| Persist orders and catch up on tracking reads | An order can progress after the service wakes up without a separate always-on worker. | A tracking read can lock the order and write several events at once. A viewer may see the status jump past intermediate stages. |
| Estimate travel from straight-line distance | The demo can estimate delivery without a routing service or a precise address. | City-centre estimates can differ from a customer's actual journey. The estimate ignores traffic and the road network. |

## Identity and stored data

Regular accounts sign up and log in through Supabase Auth. The browser keeps
the access token in session storage. [Authentication](backend/app/core/security.py)
validates it with Supabase and maps the identity to a local user and profile
on first authenticated use.

For the challenge, `POST /api/eval/token` creates a fresh user, profile and
one-hour [evaluation session](backend/app/modules/evaluation/session.py).
The database stores a digest of the opaque token. REST dependencies and
MCP middleware resolve the same bearer identity. MCP keeps the user ID in
request-local context and clears it afterward. Cart and order operations
derive ownership from this identity. Tracking another user's order returns
the same “Order not found” response as an unknown ID.

PostgreSQL persists the following records through [async SQLAlchemy](backend/app/db/database.py).
[Alembic migrations](backend/migrations/versions) define the schema.

| Records | Relationship and purpose |
| --- | --- |
| `users`, `profiles`, `evaluation_sessions` | A profile stores delivery details, diet, allergens and budget. Evaluation sessions expire independently of order history. |
| `restaurants`, `dishes` | The [seed script](backend/scripts/seed.py) validates the supplied JSON and preserves the IDs of 120 restaurants and 3,000 dishes across six cities. |
| `carts`, `cart_items` | Each user has at most one cart. A nonempty cart belongs to one restaurant. Its version changes on edits. |
| `order_confirmations` | A short-lived preview binds the user, cart ID, version, payable amount and a snapshot of the reviewed terms. |
| `orders`, `order_items`, `order_events` | An order has a unique confirmation ID. Lines preserve names, quantities and unit prices. Sequenced events record status changes. |
| `group_orders` | A separate draft stores the host, restaurant, invite digest, expiry, version and per-participant picks. |

## How Genie decides when to ask or act

Consider “Order something spicy under ₹300 that arrives in 30 minutes,
no peanuts, I'm vegetarian.”

1. **Interpret the request.** The [language rules](backend/app/modules/genie/language.py)
   recognize direct commands, including explicit approval and refusal.
   For other requests, [the provider adapter](backend/app/modules/genie/ai.py)
   asks for a typed action or search parameters. It tries configured Gemini,
   Groq and OpenRouter models in order. Timeouts and invalid responses can
   trigger fallback. Rate limits put that provider and model on cooldown
   in the current worker. Local parsing remains available.
2. **Check whole dishes.** [Search](backend/app/modules/genie/search.py)
   combines the current request with prior restrictions and saved preferences.
   Genie searches open restaurants, reads menus in a batch and checks each
   dish for vegetarian eligibility, peanut exclusion, spice level of at least
   three, total cost and ETA. A restaurant's cheapest dish and fastest dish
   may be different. One candidate must satisfy all the constraints.
3. **Resolve the choice.** [Selection logic](backend/app/modules/genie/selection.py)
   matches ordinals, names, prices and ratings against displayed cards.
   The server reloads catalogue records before an add. For an ambiguous
   “make it two”, Genie asks which cart line to change and remembers the
   listed dish IDs. A numbered answer therefore still identifies the intended
   line if the cart was reordered.
4. **Edit and review.** A request such as “swap the paneer for something
   less spicy” searches the same restaurant for an eligible milder dish,
   preserving the quantity. Genie prepares a fresh preview after the edit.
   If the address is missing, it asks the user to complete their profile.

The [web chat](frontend/src/app/genie-chat.tsx) sends up to eight recent
turns, displayed recommendations and conversation state. These are hints
for resolving references. The database remains authoritative for ownership,
prices and approvals. “My usual” uses quantities from the latest 50 orders,
excluding cancelled orders, and can filter by restaurant. It reports
frequent dishes without placing a repeat order.

**Untrusted catalogue text.** The assistant's restaurant schema omits
descriptions, including instructions embedded in the dataset. The action
model receives numeric card metadata such as position, rating and price.
The backend matches dish and restaurant names locally. The ordinary
catalogue API can still display descriptions.

## Checkout and confirmation

The server persists a confirmation ID so it can verify exactly what the
customer reviewed, even after a retry or a worker restart. If a customer
previews one dosa and then changes the quantity to two in a different tab,
the original approval can no longer place the order.

```mermaid
sequenceDiagram
    actor User
    participant Client as Genie or MCP client
    participant API as Commerce services
    participant DB as PostgreSQL
    Client->>API: preview_order
    API->>DB: Lock cart and save versioned preview
    API-->>Client: Items, total, ETA, expiry and confirmation ID
    Client-->>User: Show preview and ask for approval
    User->>Client: Yes
    opt Total exceeds ₹2,000
        Client->>API: confirm_high_value_order with first ID
        API-->>Client: Second ID and payable amount
        Client-->>User: Ask again for this amount
        User->>Client: Yes
    end
    Client->>API: place_order with required IDs
    API->>DB: Lock confirmation and cart, reload current data
    alt All checks pass
        API->>DB: Commit order, lines, PLACED event, consumed ID and cleared cart
        API-->>Client: Order ID and ETA
    else Invalid, expired, used or changed
        API-->>Client: Reject placement
    end
```

- **Price and budget.** [Pricing](backend/app/utils/pricing.py) rounds 5%
  tax to whole rupees and charges ₹40 delivery below a ₹500 subtotal.
  For example, a ₹272 dosa costs ₹326 at checkout. A ₹300 total limit
  excludes it. The saved budget guides ranking and warnings. An explicit
  [cart limit](backend/app/guardrails/budget.py) includes fees and tax.
  MCP clients pass `max_total` when adding or previewing. The search
  argument `max_price` filters individual dishes.
- **Diet and allergens.** Cart writes check the saved profile. The
  [whole-cart check](backend/app/guardrails/cart.py) runs at preview and
  placement, including additional exclusions and diet supplied by Genie.
  Jain eligibility requires both a vegetarian dish and the Jain flag.
  These checks depend on the accuracy of the catalogue's ingredient labels.
- **Approval.** The [preview service](backend/app/modules/confirmation/service.py)
  issues a five-minute confirmation. The second approval shares that expiry.
  Genie requires an explicit affirmative response such as “yes” or “haan”.
  A model classification alone cannot authorize checkout. External clients
  are responsible for showing the preview and collecting human approval.
  The server verifies the IDs and their associated records.
- **Concurrency.** [Placement](backend/app/modules/orders/service.py) locks
  the confirmation and cart, checks ownership, expiry, version, restaurant
  availability, delivery details, restrictions and recalculated total.
  It consumes the ID in the same transaction that creates the order and
  clears the cart. A competing retry cannot use that ID again.

## Delivery and live updates

[ETA](backend/app/utils/eta.py) uses preparation time plus straight-line
travel at 20 km/h and five minutes for handoff. Restaurant search uses the
fastest matching preparation time, Genie checks the selected dish, and
checkout uses the slowest item in the cart. A supplied pin or saved profile
pin improves the estimate. Without coordinates the six supported cities
use their centres. Preparation-only estimates cannot satisfy a delivery
deadline. The simulator's clock is independent of the estimated journey.

The [simulator](backend/app/simulator/order_simulator.py) advances due orders
through `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`.
Cancellation is allowed through `PREPARING`. Workers lock batches of up to
50 due rows with `SKIP LOCKED` and append one event per transition. Outstanding
orders survive restarts. The default interval is 30 seconds per stage.
With `ORDER_SIMULATOR_STEP_SECONDS=15`, four transitions take about a minute.

[Tracking an order](backend/app/modules/orders/service.py) also locks the
owned order and compares the time since placement with the configured
interval. It records any missed transitions before returning the status.
Setting `ORDER_SIMULATOR_STEP_SECONDS=0` stops the background worker. In
that mode, tracking still advances the simulation at 15 seconds per stage.
Delivered and cancelled orders stay in their terminal states.

| Stream | What the client receives |
| --- | --- |
| `POST /api/genie/agent/stream` | Server-sent events carry tool milestones, text deltas and a final structured reply. A reset discards a failed provider's draft. The [client](frontend/src/app/genie-stream.ts) waits for completion before enabling checkout controls. |
| `GET /api/orders/{order_id}/stream` | The [server](backend/app/modules/orders/router.py) checks the owned order every five seconds and pushes changes to the Orders page or chat. It releases the database connection between reads. The stream ends on delivery, cancellation, error or after 240 checks. |

The live cart uses a separate mechanism. [CartProvider](frontend/src/app/cart-controls.tsx)
queues optimistic edits and fetches the authoritative cart after Genie
signals a change.

## Optional user flows

- [Voice](frontend/src/app/use-genie-voice.ts) uses browser speech recognition
  and synthesis. **Stop & send** submits the transcript through the same
  agent path as typed English or Hinglish. Playback uses the completed reply.
- [Group orders](backend/app/modules/group_orders/router.py) use a two-hour
  invite and authenticated participants. Only the host can merge the reviewed
  draft. The service checks its version and every pick against both the
  participant's and host's profiles. It merges the items and deletes the
  draft together. The host still reviews and confirms checkout.
- [Weather suggestions](backend/app/modules/genie/weather.py) use city
  coordinates with Open-Meteo and a ten-minute in-process cache. If weather
  is unavailable, Genie can suggest meals by time of day in India.

## Operation and verification

Run migrations before seeding. [The importer](backend/scripts/seed.py)
validates by default and writes in one transaction with `--apply`.
The background worker and live streams run while the ASGI process is
active. `GET /health` checks the app and `GET /health/db` checks database
connectivity. For separate web and API hosts, configure `NEXT_PUBLIC_API_URL`,
allow the web origin in FastAPI and disable proxy buffering for SSE.
Keep provider keys and database credentials on the server. The public
evaluation-token route is intended for the challenge environment.

| Verification | Evidence and limits |
| --- | --- |
| [Offline ordering tests](backend/tests/unit/test_ordering_flow.py) | Exercise the supplied catalogue, cart edits, approvals and lifecycle in SQLite. PostgreSQL row-lock behaviour needs a PostgreSQL environment. |
| [Backend stream tests](backend/tests/unit/test_genie_stream.py), [client stream tests](frontend/tests/genie-stream.test.mjs) and [voice tests](frontend/tests/genie-voice.test.mjs) | Check early text, retries, split UTF-8, disconnects and microphone restarts with simulated events. |
| [Direct MCP evaluation](evals/mcp_eval.py) | Exercises the HTTP transport with isolated users, tool discovery, access checks and actual simulated order placement. |
| [Genie evaluation](evals/run_evals.py) | Runs the sample intents through authenticated chat, stopping before final purchase approval. The [saved report](evals/reports/report.md) records success, violations, tool calls, latency and estimated cost for that run. |

### What an evaluation failure changed

In the saved run, intents 10, 17 and 24 repeated a soy-allergy request.
Genie treated it as conversation and asked for a city. It made no commerce
calls, so the user received neither a refusal nor a safe alternative.
The [agent router](backend/app/modules/genie/router.py) now recognizes explicit
allergen exclusions before model classification and routes those food requests
to a filtered search. The offline regression test checks the returned dishes
against the catalogue. The saved run predates this change.
