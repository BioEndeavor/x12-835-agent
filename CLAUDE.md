Engineering contract for "x12-835-agent": the build plan, the verified
facts and the rules that code must satisfy. Working style and the
progress log are in CLAUDE.local.md (gitignored).

STEPS (specs for each area are further below)
1 Setup + versions (spec A)
2 CAS and group codes (spec B)
3 Segment reference (spec B)
4 Parser: delimiters + payments: ISA, ST/SE, BPR, TRN, N1 (spec C)
5 Parser: claims: CLP, NM1, SVC, CAS, LQ (spec C)
6 Parser: PLB + reconcile (spec C)
7 Sample files with x12sdk + parser tests (spec C)
8 MCP server: list_payments, get_claims (spec D)
9 MCP server: remaining tools, resources, prompt (spec D)
10 Custom agent: one hard-coded tool, one question (spec E)
11 Custom agent: tools loaded from MCP (spec E)
12 LangGraph: parse -> analyse, no LLM (spec F)
13 LangGraph: explain node + model switching (spec F)
14 LangGraph: human review with interrupt() (spec F)
15 LangGraph: Q&A mode + appeal drafts (spec F)
16 FastAPI endpoints (spec G)
17 React frontend (spec H) - STOP before this step: we design the UI
   together first, then build
18 Evals + README (specs I, J)
- Never use real patient data. Never commit .env.

ACCURACY RULES (no hallucination)
- X12 facts (segment layouts, element positions, code meanings) must come
  from the sources listed below. Do not write them from memory.
- Code lists: copy CARC/RARC/group code descriptions from x12.org pages,
  and put the source URL in a comment at the top of the file.
- Library usage (LangGraph, LangChain, MCP SDK, Anthropic SDK): read the
  current official docs before writing code; APIs change often. Print the
  installed version of each package in Phase 1.
- If a source doesn't answer something, say "not verified" and ask me.
  Never guess.
- If a source listed below is unusable (dead, paywalled, JS-rendered),
  STOP and ask before substituting another. Record the failure here
  with the date and what was observed, so it is not retried.

CODING STANDARDS
Python
- PEP 8, formatted and linted with ruff (ruff format + ruff check).
  Add a pre-commit hook that runs both, plus pytest.
- Type hints on every function. Docstrings (Google style) on every
  module, class and public function.
- Comments explain WHY, not what. Short functions, one job each.
- No magic numbers or strings: thresholds, model names and paths come
  from .env / a config module.
- Use logging, not print (except the custom agent's step-by-step demo
  output, which is meant to be read).
- Handle errors clearly: bad 835 input raises a clear ValueError with
  the segment that failed; tools return readable error messages.
- Every parser function has a test.
React
- Functional components + hooks, one component per file, small files.
- ESLint + Prettier. Clear names; no unused code.
- API calls in one api.js module, not inside components.
General
- Meaningful names over clever code. Delete dead code; no commented-out
  blocks.

SOURCES
- X12 codes: https://x12.org/codes (CARC, RARC, group codes, provider
  adjustment reason codes)
- 835 segment structure: x12sdk==3.2.0, module x12sdk.v5010.segments
  (pydantic models for guide 005010X221A1: docstrings carry official
  segment names, field order is X12 element order, inner Enums carry
  code values). Version-locked and offline; app/segments.py derives its
  table from it at import rather than transcribing it.
- NOT USABLE - Stedi 835 guide (listed here originally):
  https://www.stedi.com/app/guides/view/hipaa/835/01GRYB6DS30MGXWBPFZCM3695E
  Verified 2026-12-13: 308-redirects to portal.stedi.com, returns HTTP
  200, but the body is JavaScript-rendered so a text fetch yields only
  the page title. Do not retry; use x12sdk above.
- 835 rules in practice: CMS 835 companion guide
  https://www.cgsmedicare.com/pdf/edi/835_compguide.pdf
- LangGraph interrupts: https://docs.langchain.com/oss/python/langgraph/interrupts
- MCP Python SDK 1.x docs: https://py.sdk.modelcontextprotocol.io/v1/
- Anthropic tool use: https://docs.claude.com

PROJECT
An AI agent that analyses X12 835 remittance files, explains denied/
underpaid claims in plain English, suggests next steps, drafts appeal
notes, and asks a human before acting on large denials.

PACKAGES
Python 3.11+: x12sdk, mcp, anthropic, langchain, langchain-anthropic,
langchain-openai, langgraph, langchain-mcp-adapters, fastapi, uvicorn,
python-multipart, python-dotenv, pytest. Frontend: React + Vite.
Use EXACTLY these tested versions in requirements.txt (do not upgrade):
x12sdk==3.2.0, mcp[cli]==1.30.0, anthropic==2.20.0, langchain==1.6.0,
langchain-core==1.9.4, langchain-anthropic==1.9.1,
langchain-openai==1.8.9, langgraph==1.3.3,
langchain-mcp-adapters==0.3.2, fastapi==0.168.0, uvicorn==0.54.0,
python-multipart==0.0.32, python-dotenv==1.2.3, pytest==9.1.1.
Frontend: React 19.3.1, Vite 8.4.2.

SPEC A - Setup
requirements.txt, .env.example (ANTHROPIC_API_KEY, OPENAI_API_KEY,
MODEL=anthropic:claude-haiku-5-5, REVIEW_THRESHOLD=500), .gitignore
(.env, .venv, node_modules). Check x12sdk installs and works.

SPEC B - Code tables
app/cas_codes.py: group codes (CO, PR, OA, PI, CR), ~20 common CARC
codes, ACTIONABLE set (16, 18, 22, 27, 29, 50, 96, 97, 109, 197, 204).
app/segments.py: name + element meanings for ISA, GS, ST, BPR, TRN, REF,
DTM, N1, N3, N4, PER, LX, CLP, NM1, SVC, CAS, LQ, AMT, PLB, SE.

SPEC C - Parser (app/parser.py, no X12 library)
- Delimiters from ISA. One file can contain several ST/SE transactions:
  group claims per payment with BPR amount/date, TRN trace no., N1 payer
  (PR) and payee (PE).
- Parse CLP, NM1*QC, SVC, CAS (up to 6 per segment; CAS after SVC belongs
  to that line), LQ remark codes, PLB provider adjustments.
- Ignore unknown segments without failing.
- Dataclasses: File -> Payment -> Claim -> ServiceLine -> Adjustment.
- reconcile(): BPR = sum(CLP paid) - sum(PLB); report mismatch.
- samples/: generate 3 files with x12sdk; hand-edit one payment to have:
  paid in full, PR-2 coinsurance, CO-197 denial, CO-45 underpayment.
- pytest: parser tests + a test that we parse x12sdk files correctly.

SPEC D - MCP server (mcp_server/server.py)
Use MCP Python SDK 1.x (mcp==1.30.0): `from mcp.server.fastmcp import
FastMCP`. Do NOT use mcp 2.x / MCPServer: langchain-mcp-adapters 0.3.2
requires mcp<2 and breaks with 2.x.
Tools: list_payments, get_claims(trace_no), explain_code(code),
explain_segment(segment_text), reconcile(trace_no),
get_payment(trace_no) (payer, payee, amount, payment date, method),
find_claim(claim_id or patient name),
trace_amount(claim_id) (billed minus paid, broken down by every CAS
group/reason at claim and line level, plus patient responsibility;
the parts must add up exactly to the unpaid amount).
Resources: cas-codes://reference, x12-segments://reference,
remittance://{trace_no}. Prompt: explain_remittance.
Show me how to test it with MCP Inspector.

SPEC E - Custom agent (app/custom_agent.py)
No agent frameworks. Raw anthropic SDK + while-loop. Load tools from the
MCP server with the MCP Python client and convert to Anthropic tool
format. Loop until stop_reason != "tool_use". Print every step.

SPEC F - LangGraph agent (app/graph_agent.py)
- Model via init_chat_model(MODEL from .env).
- Tools from the same MCP server via langchain-mcp-adapters.
- Flow: parse -> analyse -> needs_review? -> human_review -> explain
  -> draft_appeal -> END
- parse/analyse are plain Python (no LLM). Flag denied, underpaid, or
  actionable claims.
- Denied or unpaid > REVIEW_THRESHOLD: interrupt() with a checkpointer.
- explain: plain-English reason + next step (bill patient / correct and
  resubmit / appeal / write off), grouped per payment.
- draft_appeal: short appeal or resubmission note for each denial.
- Segment questions: call explain_segment, never guess element meanings.
- Q&A mode: answer free questions about the loaded file, e.g. "why was
  LAB1003 denied?", "where did the $290 go?", "who paid?", "when was
  it paid?". Use tools only. Every number, name and date in the answer
  must come from a tool result. If the file doesn't contain it, say so.

SPEC G - API (app/main.py)
POST /analyze (upload; returns result or "awaiting_review" + thread_id;
params: agent=custom|graph, model). POST /review/{thread_id}
(approve/reject). POST /ask (any question about the loaded file or a segment; keep the
parsed file in memory per session). Process files in memory
only, never save them. CORS for the Vite dev server.

SPEC H - Frontend (frontend/, React + Vite, plain CSS)
Upload + "Try sample file"; banner "Demo only - do not upload real
patient data"; payment cards (trace no., amount, payer, claim count,
reconcile status); claims table with status colours, explanation, next
step, appeal draft; Approve/Reject panel when awaiting review; "Ask
about this file" chat box (e.g. "Why was LAB1003 denied?"); dropdowns for agent and model.

SPEC I - Evals (evals/)
20 labelled cases from x12sdk (include reversals, multiple CAS, PLB,
secondary payer). Expected: flagged claim ids + next-step category.
Plus 10 Q&A cases (who paid, when, why denied, where did $X go): check
that every number, name and date in the answer matches the parsed file.
Code-based scoring only. Print a table comparing custom vs LangGraph and
Claude vs OpenAI: accuracy, tokens, time.

SPEC J - README
Purpose, architecture diagram (mermaid: MCP server shared by both
agents), how to run, how to switch models, eval results, custom vs
LangGraph comparison. Leave "Why I built this" for me to write.
