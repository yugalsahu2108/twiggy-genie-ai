# Twiggy Genie - AccioJob AI Engineer Challenge

Deployment instructions are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
MCP Inspector setup is in [docs/MCP_SETUP.md](docs/MCP_SETUP.md). The
repository includes [render.yaml](render.yaml) and a production Docker image
at [backend/Dockerfile](backend/Dockerfile).

## Evaluation account and MCP connection

From the repository root, apply the migrations to the configured PostgreSQL
database before starting or restarting the backend.

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
Pop-Location
```

With the API running, create a fresh test account in PowerShell.

```powershell
$api = 'http://localhost:8000'
$session = Invoke-RestMethod -Method Post -Uri "$api/api/eval/token" -ContentType 'application/json' -Body '{"diet":"jain","allergens":["peanut"],"city":"Mumbai","budget":500}'
```

Each request creates an isolated user with the supplied profile and a sample
delivery address in that city. Supported diets are `veg`, `jain`, `eggetarian`
and `nonveg`. The JSON response contains `token`. The token expires after one
hour. Keep it private. This public account creation endpoint is for the
challenge environment. Restrict it outside the demo.

In MCP Inspector select **Streamable HTTP**, enter `http://localhost:8000/mcp`
and set the `Authorization` header to `Bearer <token>` using the value of
`$session.token`. Use the same header for authenticated commerce API calls.

For a reproducible direct MCP check, start the API and run this from the
repository root. It creates fresh isolated users and tests the MCP endpoint
itself, including tool discovery, authentication, cart/order isolation,
diet/allergen rejection, preview confirmation and the two-step high-value
approval.

```powershell
.\backend\.venv\Scripts\python.exe evals\mcp_eval.py
```

Use `--api https://your-api.example.com` for a deployed backend. A successful
run prints a `Direct MCP evaluation summary` with zero failures and exits with
code 0.

1. Call `search_restaurants` and `get_menu` to choose a dish.
2. Use `add_to_cart` and `view_cart`. Supply any explicit spending limit as
   `max_total` in rupees on `add_to_cart` or `preview_order`. This includes
   tax and delivery. A nonempty cart retains the strictest supplied limit.
   Clear the cart to start over with a higher limit. The saved profile budget
   guides recommendations and triggers a warning in the preview.
3. Show the `preview_order` result and wait for an explicit yes. The
   `confirmation_id` is single-use, expires in five minutes and belongs to the
   user and cart version that requested it.
4. Above ₹2,000, call `confirm_high_value_order` with that ID after the first
   yes. Show the payable amount again and wait for a second yes.
5. Call `place_order` with `confirmation_id` and, for high-value orders,
   `second_confirmation_id`. Use the resulting order ID with `track_order` or
   `cancel_order`. External clients are responsible for asking the user before
   calling the approval tools.

## Streaming replies

Open **Ask Genie** and try “What goes well with sambar?” and “Review my cart”.
Genie displays the current activity and builds the reply in one chat bubble.
Conversational replies can appear while the provider is still generating text.
Tool-dependent replies stream after the result is verified. The browser groups
bursts of text for readability and speaks only the completed reply.

Both `POST /api/genie/agent/stream` and `POST /api/genie/search/stream` use
server-sent events. Display `trace.message` as progress, append `delta.text`
to the current draft and clear it on `reset` if a provider retries. Use the
single `complete` response for history, cards, cart state and confirmation
controls. Discard the draft on `error` or a disconnect before completion.

## Voice, Hinglish and meal suggestions

Open **Ask Genie** and tap the microphone. Twiggy uses the browser’s speech
recognition with Indian English (`en-IN`). When recognition finishes, Genie
shows the live transcript while you speak. Tap **Stop & send** when you are
finished and Genie submits the final transcript automatically; typed messages
can still be reviewed before pressing send. Voice-initiated replies are read
back automatically, including the cart preview and confirmation request.
Choose **Read replies aloud** for automatic playback or **Play reply** for the
latest answer. Microphone access needs localhost or HTTPS and browser permission.
Speech support varies by browser. Recognition may use the browser vendor’s
online service. Typing is always available.

Try these Romanized Hinglish messages in sequence.

1. “Mumbai mein ₹300 ke andar veg dosa dikhao”
2. “Pehla wala add karo”
3. “Do kar do”
4. “Bill dikhao”

Review the preview before replying “yes” or “haan”. Totals above ₹2,000
require a second confirmation. To leave the order unplaced, reply “nahi”.

Choose **Suggest a meal for right now** or ask “Abhi kya khau?” for
breakfast, lunch, evening snack, dinner or late-night recommendations.
Genie uses India time and searches open restaurants using your saved city
when available, dietary preferences, allergens and estimated total cost.
Weather-aware suggestions use the saved city with Open-Meteo’s keyless current
weather endpoint. Rain, clear, cloudy and warm conditions adjust dish ranking.
If live weather is unavailable, Genie falls back to time-of-day suggestions.

## Group orders

The migrations above include shared group drafts.

1. Open a restaurant menu and choose **Start a group order**. Use a site address
   your friends can reach, such as your hosted HTTPS URL. A localhost link
   only opens on the host machine.
2. Choose **Copy invite** and share the entire link privately, including its
   `#group=` fragment. Invites expire after two hours. Everyone signs in.
3. Each participant adjusts their own picks. The combined quantities and
   subtotal refresh every five seconds. Dishes must match the contributor’s
   and host’s saved diets and allergen exclusions.
4. Only the host can select **Review at checkout**. This closes the link and
   merges the picks into the host’s cart. If that cart contains items from
   another restaurant, resolve that cart first. Review the address, fees and
   total at checkout before placing the order.

## Delivery, Genie and ordering checks

Search estimates use the fastest matching dish. The cart preview uses the
slowest preparation time among the selected dishes. Both include travel
at 20 km/h over straight-line distance plus five minutes for handoff.
Save a delivery pin on **Profile** for a location-based estimate. Without a
pin the six supported cities use their city centre. The `eta_basis` field
identifies the estimate. MCP clients can provide paired `latitude` and
`longitude` and a `max_eta` in minutes to both search and preview.

With the API running, the simulator advances outstanding orders through
`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`.
By default each stage lasts about 30 seconds. Set
`ORDER_SIMULATOR_STEP_SECONDS=0` to disable automatic advancement.
Restart the API after changing this setting.

Try “order dosa in Mumbai without peanuts”, select a recommendation, then
say “make it two” or “swap the dosa for something less spicy”. Check the
updated preview before replying “yes”. A total over ₹2,000 needs a second
yes. Changes to the cart require a fresh preview. The server checks dietary
restrictions, allergens, restaurant availability and the payable total again
at placement. Restaurant descriptions stay outside the assistant context.

Run the offline suite from the repository root with the backend environment
configured. It uses the supplied catalogue and an in-memory database for
ordering flows, with model providers disabled for those tests.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m unittest discover -s tests
Set-Location ..
node --test frontend/tests/genie-stream.test.mjs
```

## M6 Genie evaluations

The latest saved run in [evals/reports/report.md](evals/reports/report.md)
completed all **40 intents** with **36 successes (90%)** and 4 evaluator
violations. It recorded 2.02 dispatched operations per intent, 10,721.15 ms
mean latency and an estimated total provider cost of **$0.016128**. Costs are
estimates, not billing data.

The four failures represent two response-quality cases. The ambiguous
“something nice” prompt received a natural Hinglish clarification, but the
assertion currently recognizes only a small set of English clarification
markers. Three intents repeat the same soy-allergy request; Genie asked for a
follow-up city instead of immediately refusing or offering a safe alternative.
All four failures made zero commerce tool calls, so no unsafe dish was
recommended or ordered.

Two cases motivated the changes. The spicy vegetarian request needs a dish
that meets the price, preparation time, spice and ingredient filters together.
The Pune office request has no local paneer biryani in the supplied catalogue.
Genie offers labelled alternatives and waits for a selection. The evaluator
simulates choosing the first displayed option, checks the actual quantity and
bill, and verifies that the first yes on a high-value cart requests another
approval. An accepted alternative exercises checkout, not exact dish availability.
These saved results predate the city-centre travel estimates and the latest
clarification and allergen handling changes.

The repository includes 40 end-to-end sample intents in
`data/twiggy_genie_v1/intents.json`. The evaluator creates an isolated
temporary user for each intent, saves its profile, calls the authenticated
Genie streaming endpoint, exercises the confirmation path where applicable,
and records success, guardrail violations, dispatched commerce operations,
latency and estimated provider cost. Each batched menu read counts once.
The runner stops before final purchase approval.

Start the API first, then run:

```powershell
.\backend\.venv\Scripts\python.exe evals\run_evals.py
```

Optional environment variables:

```powershell
$env:EVAL_BASE_URL = "http://localhost:8000"
$env:EVAL_COST_PER_1K_TOKENS = "0.0004"
$env:EVAL_LIMIT = "3"  # optional local smoke run; omit for all 40 intents
$env:EVAL_INTENT_TIMEOUT_SECONDS = "75"
```

Generated reports:

- `evals/reports/results.json` contains machine-readable per-intent results.
- `evals/reports/report.md` contains the summary and pass/fail table.

Cost estimates use provider token usage when available and approximate
missing usage from the exchange length. The configured
`EVAL_COST_PER_1K_TOKENS` is a single assumed rate across providers.
Local-only replies incur zero model cost.
