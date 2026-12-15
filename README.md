# Knock-On Atlas

When a large company files an 8-K (a plant closing, an impairment, a big new contract), which of its suppliers are exposed, and how much of their revenue is at stake?

Knock-On Atlas answers that from public SEC data:
- It builds a **point-in-time supplier graph** from the customer-concentration facts companies disclose in XBRL ("Walmart accounted for N% of our net sales").
- It walks that graph **two hops** out from the filer.
- It finds **evidence in the suppliers' own 10-K and 10-Q text**, measures how their stocks moved with an **event study**, and has a small **LangGraph team** draft a brief.
- Every claim in the brief cites a verified passage. Risky briefs wait for a **human reviewer** before they publish.

It runs on AWS Lambda, SQS, DynamoDB and EventBridge Scheduler, with Postgres on Neon and the UI on Vercel. It is designed to cost $0.

> Not investment advice. The brief describes exposure; a check rejects buy, sell or price-target language.

## How an analysis runs

```mermaid
flowchart TD
  S([8-K from a hub customer]) --> T["Triage<br/>item rules; Jev for free-text items"]
  T -->|routine| E1([ends, 0 model calls])
  T -->|material or uncertain| P["Planner<br/>2-hop graph query as of the filing date"]
  P -->|parallel| X["Exposure analyst"]
  P -->|parallel| R["Evidence researcher<br/>search scoped to the planner's companies"]
  P -->|parallel| M["Event study<br/>market model, CAR[0,+1], CAR[-1,+5]"]
  X & R & M --> V["Verifier<br/>quote is in the stored filing,<br/>share matches the edge"]
  V -->|fails, up to 2 retries| R
  V --> G{"Risk gate"}
  G -->|needs a reviewer| H["Human review<br/>(the run pauses)"]
  G -->|clear| B["Brief<br/>verified citations only"]
  H -->|approve| B
  H -->|reject| E2([ends])
```

- **Supplier graph:**
  - Customer revenue shares come from the SEC's Financial Statement and Notes data sets. Each named customer is matched to a hub company by exact alias or by a fuzzy score, with Jev deciding the close cases.
  - Each edge is **valid from the date its 10-K was filed until the supplier's next 10-K**, so a backtest never sees a disclosure before it was public.
  - Second hops (a supplier's own suppliers) carry a weight that is the product of two shares: a heuristic, and labelled as one.
- **Evidence:**
  - Items 1, 1A and 7 of each 10-K and Item 2 of each 10-Q are cut into ~260-word chunks.
  - BM25 and BGE embeddings rank them, fused by reciprocal rank fusion. Every search must name the companies and an as-of date.
  - The agents reach filings only through a read-only MCP server (`edgar-intel`, 7 tools, each needing a token scope).
- **Agents:**
  - Every agent runs one tool loop with a per-agent tool allowlist, arguments the node fixes (which companies, which date), a token, call and time budget, and tool output wrapped as data rather than instructions.
  - The brief may cite only passages the verifier passed, and may state a revenue share only if it appears in a cited passage or the graph.
- **Durability:**
  - Every step is checkpointed to DynamoDB. A crashed run resumes where it stopped, and a published brief is never rewritten.
- **Review:**
  - Reviewers approve or reject paused briefs and pending supplier links. A reviewer's decision is the only way the API writes to the graph.

## Architecture on AWS

```mermaid
flowchart LR
  UI["Web app<br/>(Vercel)"] -->|JWT| API["koa-api<br/>Lambda + function URL"]
  API --> PG[("Postgres + pgvector<br/>(Neon)")]
  API -->|job| Q[["SQS koa-jobs<br/>+ dead-letter queue"]]
  Q -->|max 2 at a time| W["koa-worker<br/>LangGraph run"]
  W --> CK[("DynamoDB<br/>checkpoints")]
  W -->|scoped service token| MCP["koa-mcp<br/>edgar-intel tools"]
  W --> LLM["Groq<br/>(chat models)"]
  MCP --> PG
  W --> PG
  SCH["EventBridge Scheduler"] --> POL["koa-poller<br/>new 8-Ks, daily event studies"]
  POL --> PG
  SSM[("SSM Parameter Store<br/>secrets + demo switch")] -.-> API & W & MCP & POL
  GH["GitHub Actions<br/>(OIDC, no keys)"] -->|code + live alias| API & W & MCP & POL
```

- **One code zip, four functions.** CI deploys it on every merge to `main`: it publishes a version and moves each function's `live` alias.
- **A demo switch.** One SSM parameter, `/koa/prod/DEMO_LIVE_UNTIL`, holds a time. Before it, live runs are allowed. After it, the API refuses new runs, the worker drops queued jobs, and the poller exits before touching the database, so Neon's compute sleeps. Published analyses stay readable.
- **Cost guardrails.**
  - Only always-free or free-tier services: no NAT gateway, VPC, EC2, RDS or ECR.
  - DynamoDB uses provisioned capacity inside the always-free allowance.
  - Search on AWS uses BM25 alone, because the embedding model does not fit in a Lambda bundle. Locally, search is hybrid.
- **Infrastructure:** Terraform in `infra/terraform/`, applied from a laptop. Secrets never pass through Terraform; it only references parameter names.

## Results

Every number here comes from the file next to it. Anything not yet measured says so.

| What | Result | Source |
|---|---|---|
| Supplier graph | 115 edges across 17 hub customers: 91 approved, 24 pending review; 9 are supplier-to-supplier (second hops) | `evals/edge_load/2026-11-03T0237Z.json` |
| Edge precision | TBD: all 91 approved edges are drawn for the audit and waiting for hand labels; `scripts/measure_edge_audit.py` scores them | `evals/edge_audit/2026-11-03T0240Z.csv` |
| Evidence corpus | 28,673 chunks from 381 filings of 99 companies; database 242.3 MB | `evals/index/2026-11-03T0235Z.json` |
| Retrieval, 20 labelled queries | recall@10: BM25 0.6692, dense 0.7158, hybrid 0.6817 | `evals/reports/retrieval_2026-11-03T0409Z.json` |
| Event studies | 62 eval 8-Ks, all with a full estimation window; 302 studies, 288 complete | `evals/event_study/2026-11-03T0523Z.json` |
| Crash recovery | 9 crash points, each resumed to the same brief (resume rate 1.0); 0 duplicate briefs; p95 checkpoint 17,014 bytes, written in 27.5 ms on DynamoDB Local | `evals/durability/2026-11-07T2318Z.json` |
| Eval suite (37 cases) | 37/37 passed; injection 5/5; citations 21/21; exposure numbers 31/31; escalation precision and recall 24/24 | `evals/reports/agent_2026-11-17T0835Z.json` |
| Trigger → published brief | TBD: needs at least 20 live runs on the deployed stack; `scripts/measure_latency.py` measures from the analyst starting a run to its brief: published, or ready for a reviewer, so approval time isn't counted | — |

What these numbers do and don't say:
- **The eval suite measures the system around the model, not the model.** Chat models are scripted, often as the worst model would behave: following text injected into an 8-K, inflating a share, calling a tool it doesn't have. The suite checks that triage, the tool allowlist, fixed arguments, the verifier, the risk gate, budgets and the brief checks hold. CI fails on any case regression and on the aggregate thresholds; a pull request that removed the tool allowlist check failed CI.
- **The retrieval labels are a small, self-labelled set.** On it, hybrid search did not beat dense search.
- **Coverage depends on disclosure.** Most companies anonymize customers ("Customer A"); those links can't be made, and the graph says nothing about them.

## Run it locally

You need [uv](https://docs.astral.sh/uv/), Docker, Node 26 and a descriptive SEC User-Agent (a name and an email). Live runs also need [Ollama](https://ollama.com) with `qwen3:8b`.

```bash
git clone https://github.com/nishanth3112/Knock_On_Atlas.git && cd Knock_On_Atlas
uv sync
docker compose up -d                 # Postgres 17 + pgvector, DynamoDB Local
cp .env.example .env                 # set SEC_USER_AGENT, a 32+ character JWT_SECRET, and JEV_ROUTE=off without a Jev key
uv run python scripts/migrate.py
```

Then build the data. Every script fetches its own inputs: the SEC is rate-limited to 5 requests a second and cached on disk, and prices come from Twelve Data (free key).

```bash
uv run python scripts/load_fsn.py 2025_11 2025_12 2026_02 2026_03   # customer concentration facts
uv run python scripts/build_edges.py          # supplier -> customer edges (Jev decides close name matches)
uv run python scripts/review_edges.py list    # then: approve ID ... / reject ID ...
uv run python scripts/fetch_sections.py       # 10-K / 10-Q sections, chunked
uv run python scripts/build_index.py          # embeddings + BM25 index (slow on CPU)
uv run python scripts/load_events.py          # the inbox's 8-Ks
uv run python scripts/backfill_prices.py      # daily closes (needs TWELVEDATA_API_KEY)
uv run python scripts/refresh_event_studies.py  # also needs TWELVEDATA_API_KEY
uv run python scripts/create_user.py you@example.com reviewer
```

Run the app: the API and a worker in one process, and the web dev server.

```bash
uv run python scripts/serve.py               # .env's DEMO_LIVE_UNTIL keeps live runs on
cd web && npm ci && npm run dev               # http://localhost:5173
```

Other useful commands:

```bash
uv run python scripts/run_analysis.py 0000037996 0000037996-25-000238   # one run, no UI
uv run python scripts/search.py "Walmart share of net sales" --cik 0001278027 --as-of 2026-06-30
uv run pytest && uv run ruff check . && uv run mypy src                 # backend checks
cd web && npm run lint && npm test && npm run build                      # web checks
```

Reproduce the results table (the data scripts above write the graph, index and event-study files):

```bash
uv run python scripts/eval_retrieval.py                                 # retrieval recall
EVAL_REPORT=evals/reports uv run pytest tests/test_evals.py tests/test_evals_gate.py   # eval suite
DURABILITY_REPORT=evals/durability uv run pytest tests/test_durability.py              # crash recovery
uv run python scripts/sample_edge_audit.py                              # draw the edge audit, then label it
uv run python scripts/measure_edge_audit.py evals/edge_audit/<file>.csv # edge precision
uv run python scripts/measure_latency.py --since <YYYY-MM-DD>           # trigger -> brief
```

`JEV_ROUTE=off` skips Jev: close name matches go to review, and every analysis pauses for a reviewer. Tests never call Jev or any network service; every external service has a fake.

## Deploy to AWS

The day-to-day operations and the interview demo are in [docs/runbook.md](docs/runbook.md). First-time setup:

1. **Accounts:** an AWS account (Free plan), a Neon project in `us-east-1` with `CREATE EXTENSION vector;`, a Groq API key.
2. **Data:** run `scripts/migrate.py` on the local database, then copy it into Neon, leaving out local users and runs. Create an analyst and a reviewer there with `scripts/create_user.py`.
3. **Secrets:** create these in SSM Parameter Store (SecureString unless noted):
   - `/koa/prod/DATABASE_URL`: Neon's pooled connection string;
   - `/koa/prod/GROQ_API_KEY`, `/koa/prod/TWELVEDATA_API_KEY`;
   - `/koa/prod/JWT_SECRET` and `/koa/prod/MCP_JWT_SECRET`: two different random values;
   - `/koa/prod/SEC_USER_AGENT` (String);
   - `/koa/prod/DEMO_LIVE_UNTIL` (String, `2000-01-01T00:00:00Z` = off).

   Add `/koa/prod/LOGFIRE_TOKEN` and a Jev key only if you turn those on.
4. **Infrastructure:** `cd infra/terraform && terraform init && terraform plan -out tf.plan`, review the plan, then `terraform apply tf.plan`. State is local, so back it up after every apply.
5. **UI:** import the repo into Vercel with root directory `web` and `VITE_API_URL` = the `api_url` output. Then set `allowed_origin` to the Vercel URL in Terraform and apply again.
6. **CI:** add repository variables `AWS_ROLE_ARN` (the `deploy_role_arn` output), `AWS_REGION`, `API_URL` and `MCP_URL`. Then merge to `main`: the deploy workflow packages, deploys, moves `live` and runs the smoke test.

Terraform variables: `jev_route` (`off` by default; `typesafe` or `openrouter` to turn Jev on) and `with_logfire` (traces to Logfire).

## Repository

```
src/knock_on_atlas/
  edgar/          SEC clients: submissions, filings, FS&N concentration facts
  graph_store/    supplier edges, name resolution, 2-hop traversal, edge review
  retrieval/      chunking, BM25, embeddings, hybrid search
  market/         prices, trading calendar, event study
  jev/            Jev client and the typed questions it answers
  mcp_server/     edgar-intel: read-only MCP tools with token scopes
  agents/         triage, planner, analyst, researcher, verifier, risk gate, brief
  workflow/       graph wiring, budgets, checkpoints, the worker
  api/            FastAPI app, auth, demo switch, job queue
  lambdas/        AWS entry points for the four functions
web/              React + TypeScript app (inbox, analysis, exposure map, review)
infra/terraform/  AWS infrastructure
evals/            eval cases and every measured result
scripts/          data pipeline, local server, packaging, deploy, smoke test
tests/            offline tests, including the 37-case eval suite and its gate
```
