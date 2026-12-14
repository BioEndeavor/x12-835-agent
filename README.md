# x12-835-agent

An AI agent that reads X12 835 healthcare remittance files, explains denied
and underpaid claims in plain English, suggests what to do about each one, and
stops to ask a human before acting on large denials.

**Demo project, synthetic data only. No real patient data at any point.**

## Why I built this

<!-- Joash writes this section. -->

## What it does

Give it an 835 — the file a health insurer sends a provider to explain what it
paid and what it refused — and it will:

- parse the whole file, including line-level adjustments and provider-level
  recoveries, and reconcile the cheque total to the cent
- flag every claim that is denied, underpaid, or carries a fixable reason code
- explain each one in a sentence a billing clerk can act on
- recommend a next step: bill the patient, correct and resubmit, appeal, or
  write off
- **pause and wait for a human** on any denial, or anything unpaid above a
  configurable threshold
- answer free questions about the loaded file ("why was LAB1003 denied?",
  "where did the $290 go?"), using tools only

## How it is put together

Four pieces, three processes.

```
React (Vite)  ──▶  FastAPI  ──▶  LangGraph graph  ──▶  MCP server
  :5173            :8000         (in the API process)   (spawned per call)
```

- **The parser** is hand-written, no EDI library. Money is `Decimal`
  throughout, never `float`, so reconciliation balances exactly.
- **The MCP server** exposes the file through 11 tools, 2 resources and a
  prompt, over stdio. Both agents read it — neither imports the parser
  directly.
- **Two agents, deliberately.** One is a hand-written `while` loop on the raw
  Anthropic SDK; the other is a LangGraph state graph. They share the same
  tools and the same file, so they can be compared rather than argued about.
- **Deterministic by default.** Every figure is computed in Python. The model
  is given pre-computed facts and asked only to phrase them, and the
  recommended action is chosen by code, not by the model.

There is a full hop-by-hop walkthrough of what happens at each layer, with the
real payloads, in `docs/` — see "Under the hood" below.

## Running it

Python 3.11+ and Node 20+.

```bash
# backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then put your ANTHROPIC_API_KEY in it
python -m app.versions          # check every pinned package imports

uvicorn app.main:app --reload   # http://127.0.0.1:8000
```

```bash
# frontend, in a second terminal
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

Open <http://localhost:5173>, pick a bundled sample, and approve the review
when it appears.

### Without the frontend

```bash
# run the graph on a sample, approving at the prompt
python -m app.graph_agent

# ask one question
python -m app.graph_agent --ask "where did the 290.00 on SPLIT1005 go?"

# the hand-written agent, same tools
python -m app.custom_agent

# check the MCP server is healthy (one second, exits non-zero on failure)
python scripts/check_mcp_server.py
```

### Tests

```bash
pytest -q          # 329 tests, no network calls
ruff format . && ruff check .
```

A pre-commit hook runs all three.

## Switching models

`MODEL` in `.env`, in LangChain's `provider:model` form:

```bash
MODEL=anthropic:claude-haiku-5-5     # default
MODEL=anthropic:claude-sonnet-5-5
MODEL=openai:gpt-4o-mini             # needs OPENAI_API_KEY
```

`init_chat_model` reads that string directly, so no code changes. The model
dropdown in the UI overrides it per request.

`REVIEW_THRESHOLD` (default 500) sets the unpaid amount above which a claim
needs human sign-off. A denial always does, whatever the amount.

## Custom agent vs LangGraph

| | custom agent | LangGraph |
|---|---|---|
| Shape | a `while` loop you can read in one sitting | nodes and edges |
| Order | whatever the model decides | guaranteed by the graph |
| Human in the loop | nothing to pause | `interrupt()` + a checkpointer |
| Resumable | no | yes, by thread id |
| Providers | Anthropic only | any, via `init_chat_model` |
| Good for | open-ended questions | a pipeline that must run in order |

Both answer questions correctly. The graph exists because *"parse before you
analyse, and stop for a human before you act"* is a guarantee, and a prompt is
not.

## Evaluation

Designed, not yet run. 20 labelled cases scored in code (expected flagged
claim ids and next-step category) plus 10 question-and-answer cases checking
that every number, name and date in an answer appears in the parsed file.

The comparison is **two Claude tiers** — `claude-haiku-5-5` against
`claude-sonnet-5-5` — rather than cross-provider. That answers the question
worth asking ("why haiku?") with a number, and keeps the model as the only
variable; a second provider would add different tool-calling conventions for
no extra insight.

## Known limits

- Not deployed and not used by anyone. Synthetic data throughout.
- The mapping from reason code to recommended action is a product decision
  with no authoritative published source. x12.org says what each code *means*,
  never what to do about it, because X12 standardises the message and not the
  business process. A billing team should review `app/explain.py` before
  anyone acts on its advice.
- Paused runs are held in memory, so restarting the API loses any review that
  was waiting.
- Nothing authenticates the reviewer. Approval is checked against the session
  that started the run, but there is no identity behind it.
- The eval suite and the appeal-draft node are not built.

## Under the hood

A diagram-by-diagram walkthrough of every request — UI to API to agent to MCP
server and back, with the real payload at each hop:
<https://claude.ai/artifact/X5STfJsMtwmo6AREbRAECe>

## Licence and sources

Segment structures are derived at import from `x12sdk==3.2.0`
(guide 005010X221A1); reason-code descriptions are copied from
<https://x12.org/codes> with the retrieval date recorded in
`app/cas_tables.py`. Those descriptions are X12 intellectual property — worth
checking before reusing this commercially.
