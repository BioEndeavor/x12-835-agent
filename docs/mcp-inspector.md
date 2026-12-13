# Testing the MCP server with MCP Inspector

MCP Inspector is a browser UI that speaks MCP. It launches the server as
a subprocess over **stdio**, lists its tools, resources and prompts, and
lets you call them by hand. It is the fastest way to see what an LLM
client will see.

Requires Node (for `npx`). Nothing is installed permanently.

## 0. Node version

The Inspector declares a minimum Node version and **hangs rather than failing
loudly** if you are below it: `initialize` and the `*/list` calls answer, then
`tools/call` never returns and times out after 60 seconds.

Inspector 2.19.0 requires `^22.23.4 || ^24.22.1 || >=26.12.1`. Check before
blaming the server:

```bash
node -v
npx @modelcontextprotocol/inspector@latest --version   # prints an EBADENGINE warn if too old
```

The `npm warn EBADENGINE` line appears in the launch output. It is a warning,
not an error, so the Inspector starts anyway and then misbehaves.

If the server itself is in doubt, test it without the Inspector at all - a
plain stdio client reaches it in under a second, which isolates the Inspector
from your code.

## 1a. CLI mode - works, and is scriptable

The Inspector also runs headless. This is the reliable path, and the one to
use when the web UI misbehaves:

```bash
npx @modelcontextprotocol/inspector --cli .venv/bin/python -m mcp_server.server \
  --method tools/list

npx @modelcontextprotocol/inspector --cli .venv/bin/python -m mcp_server.server \
  --method tools/call --tool-name load_sample

npx @modelcontextprotocol/inspector --cli .venv/bin/python -m mcp_server.server \
  --method tools/call --tool-name trace_amount --tool-arg claim_id=SPLIT1005
```

It prints the raw `CallToolResult`, which is the best way to see what a client
actually receives:

```json
{
  "content": [{ "type": "text", "text": "Loaded sample_03_mixed.835: 1 payment(s)..." }],
  "structuredContent": { "result": "Loaded sample_03_mixed.835: 1 payment(s)..." },
  "isError": false
}
```

**Limitation, and it is ours, not the Inspector's.** Each CLI invocation spawns
a fresh server process, so the third command above returns *"No 835 file is
loaded"* even though the second one loaded it. Our server keeps the parsed file
in module state, which only survives inside one process. A stateless client
cannot use a stateful server. The web UI holds one process open for the whole
session, which is why the load-then-query sequence works there and not here.

## 1b. Launch the web UI

From the repo root:

```bash
npx @modelcontextprotocol/inspector .venv/bin/python -m mcp_server.server
```

Everything after `inspector` is the command the Inspector runs. It must
be the venv's Python, not the system one, or the imports fail.

The alternative, `mcp dev mcp_server/server.py:mcp`, is the SDK's own
wrapper. It re-resolves dependencies with `uv`, so it can run against a
different environment than the venv. Prefer the explicit command above.

Open the printed `http://localhost:6274/...` URL (it carries a session
token) and press **Connect**.

### If the web UI hangs

Observed on 2026-12-13: `initialize` and the `*/list` methods answer, then
`tools/call` never returns and times out after 60s.

**Resolution: it was the browser.** The same URL worked immediately in a
different browser. Everything else was ruled out by direct measurement first:

- the server answers a plain stdio client in 0.55s, all 10 tools;
- `--cli --method tools/call` returns a correct `CallToolResult`;
- driving the Inspector's own web API with curl - `/api/mcp/connect`, then
  `initialize`, `notifications/initialized`, `tools/call`, with the replies read
  off the `/api/mcp/events` SSE stream - succeeds;
- protocol negotiation is fine: the Inspector client offers `2026-07-28`, this
  server (mcp 1.30.0, latest `2025-11-25`) answers `2025-11-25`, and the call
  still succeeds.

So a stale cached JS bundle, a service worker or a browser extension was
swallowing the request. Try another browser BEFORE suspecting the server.

Check in this order, cheapest first:

0. Open it in a different browser. One minute, and it is the single most
   likely cause of a UI that connects but cannot call.

1. `PYTHONPATH=. python -m scripts.check_mcp_server` - is the server reachable
   at all? Answers in under a second.
2. `--cli --method tools/call` as above - is it the Inspector's core or its UI?
3. `node -v` against the engine requirement in section 0.
4. `lsof -nP -iTCP:6274 -sTCP:LISTEN` - an older Inspector squatting the port
   makes a new one exit with `PORT IS IN USE`, and the browser then talks to a
   proxy whose server is gone.
5. Use the full tokenised URL. A bare `localhost:6274` is not authenticated and
   the UI spins as though the server were slow.

## 2. What you should see

| Tab | Expected |
| --- | --- |
| Tools | 10: `load_sample`, `list_sample_files`, `list_payments`, `get_payment`, `reconcile`, `get_claims`, `find_claim`, `trace_amount`, `explain_code`, `explain_segment` |
| Resources | `cas-codes://reference`, `x12-segments://reference` |
| Resource Templates | `remittance://{trace_no}` |
| Prompts | `explain_remittance` |

## 3. A run that exercises the whole server

Order matters: the server holds one parsed file in memory, so nothing
file-shaped answers until `load_sample` has run.

1. **Tools -> `load_sample`** -> Run with no arguments.
   Loads `sample_03_mixed.835`.
2. **`list_payments`** -> one payment, trace `0136505588`, 965.00,
   SAMPLE MUTUAL -> RIVERSIDE CLINIC, reconcile status.
3. **`get_claims`** with `trace_no = 0136505588` -> five claims, one of
   them `LAB1003 DENIED`.
4. **`trace_amount`** with `claim_id = SPLIT1005` -> the 290.00 unpaid
   split into CO-45 200.00 / PR-2 60.00 / CO-97 30.00, with the line
   `The parts add up to the unpaid amount exactly.` This is spec D's
   hardest requirement; if it ever prints a mismatch, that is a bug.
5. **`find_claim`** with `query = wilson` -> finds `LAB1003` by patient
   name, not claim id.
6. **`explain_code`** with `code = 197`, then `CR`, then `31`.
   197 is actionable; CR comes back DISCONTINUED; 31 says it is not in
   the table and refuses to guess.
7. **`explain_segment`** with
   `segment_text = CAS*CO*197*500.00` -> each element labelled.
8. **Resources -> `remittance://{trace_no}`** -> enter `0136505588`.
9. **Prompts -> `explain_remittance`** -> leave `trace_no` empty for the
   whole file, or fill it to narrow to one payment.

## 4. Things worth checking deliberately

- Call `list_payments` **before** `load_sample` (use the Inspector's
  reconnect button to reset the process). It must return a readable
  sentence telling you to load a file, never a stack trace.
- `explain_code` and `explain_segment` work with no file loaded: they
  answer from the code tables, not from the remittance.
- Watch the Inspector's **Notifications / stderr** pane. All logging
  goes to stderr on purpose: under stdio, stdout *is* the JSON-RPC
  channel, so a single `print()` would corrupt the protocol.
