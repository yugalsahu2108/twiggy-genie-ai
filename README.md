# Twiggy Genie - AccioJob AI Engineer Challenge

## Voice, Hinglish and meal suggestions

Open **Ask Genie** and tap the microphone. Twiggy uses the browser’s speech
recognition with Indian English (`en-IN`). Review the transcript before sending.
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
when available, dietary preferences, allergens and per-dish budget.

## Group orders

Apply the group draft migration to the configured database from the repository
root in PowerShell, then restart the backend and frontend.

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
Pop-Location
```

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

## M6 Genie evaluations

The repository includes 40 end-to-end sample intents in
`data/twiggy_genie_v1/intents.json`. The evaluator creates an isolated
temporary user for each intent, saves its profile, calls the authenticated
Genie streaming endpoint, exercises the confirmation path where applicable,
and records success, guardrail violations, trace-derived tool calls, latency,
and estimated provider cost.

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

The cost is an estimate based on response characters and the configured
`EVAL_COST_PER_1K_TOKENS`; provider billing data is not exposed by the API.
