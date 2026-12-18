# Runbook

How to give the live demo, and how to run the deployed stack day to day. First-time setup is in the [README](../README.md#deploy-to-aws).

Every AWS command here assumes the project's CLI profile and region:

```bash
export AWS_PROFILE=koa
aws sts get-caller-identity          # check the account ID before changing anything
```

## The demo

### The day before

1. **Make sure one analysis is already published,** so there is something to walk through while the live run works.
   - `make demo-on`.
   - Sign in as the analyst, open the Inbox, find Ford's 8-K of 2025-12-15 (`0000037996-25-000238`, an impairment item) and press **Analyze**.
   - When it shows **Waiting for review**, sign in as the reviewer, approve it in **Review**, and wait for **Published**.
   - `make demo-off`.
2. **Pick the live filing:** Ford's 8-K of 2026-10-02, `0000037996-26-000184` (4 suppliers in the graph on that date). Ford's 2025-12-15 filing is the backup: it has one supplier and is the quickest run.
3. **Check the backups:** the recorded demo video plays, and the local stack starts (see [If something breaks](#if-something-breaks)).

### 30 minutes before

```bash
make demo-on        # live runs on for 3 hours, and the API is warmed
make smoke          # /health answers; both URLs refuse anonymous callers
```

- Open the UI in two browser windows: one signed in as the **analyst**, one as the **reviewer**. Tokens last 15 minutes, so sign in again just before you start.
- Have the published analysis open in a tab.

### The walkthrough (about 10 minutes)

1. **Start the live run first.** It takes several minutes on Groq's free tier. As the analyst, open the Inbox, find `0000037996-26-000184`, press **Analyze**, and the run opens in its analysis page.
2. **While it works, show the published analysis:**
   - **Brief:** every claim has a **Cite** button that jumps to the passage in the supplier's own filing, with the accession number and a link to the SEC document.
   - **Suppliers exposed:** the share of revenue for each supplier, as of the 8-K's date. Second-hop rows are marked "indirect, a heuristic".
   - **Market reaction:** the event study's abnormal returns (CAR) around the filing, for the filer and each supplier.
   - **How this run went:** triage, planner, the three parallel branches, verifier, risk gate, review.
3. **Exposure map:** open it from the analysis. Click a supplier to see where the link came from: the 10-K accession, the XBRL member label, the name-match method and confidence, who reviewed it, and the dates it is valid.
4. **Back to the live run:** when it shows **Waiting for review**, switch to the reviewer window, open **Review**, read the reasons it paused, add a comment and **Approve and publish**. The analysis page turns **Published** a moment later.
5. **If there's time,** show **New relationships** in Review: supplier links waiting for a person, the only way the graph changes after a build.

### Points worth making

- **The graph is point-in-time.** An edge is valid from the day its 10-K was filed, so an 8-K from last year sees only what was public then (`graph_store/traversal.py`).
- **Numbers never come from the model.** Shares and weights are copied from the graph; the verifier checks every quote against the stored filing and its share against the edge. The brief can state a share only if a cited passage or the graph contains it (`agents/verifier.py`, `agents/synthesizer.py`).
- **Agents can't widen their own scope.** Each one has a tool allowlist and arguments the node fixes (companies, date). Text inside a filing is data, not instructions. The eval suite plays agents that follow injected text; CI blocked a pull request that removed the allowlist check (`agents/loop.py`, `tests/test_evals.py`).
- **A crash doesn't lose a run.** Every step is checkpointed. In the crash suite, every injected crash resumed to the same single brief (`evals/durability/`).
- **It costs nothing when idle.** With the demo off, nothing touches the database, and every AWS service used is always-free or free-tier.

### Afterwards

```bash
make demo-off
```

The switch also turns itself off when its time passes, so forgetting is safe.

### If something breaks

| What you see | What to do |
|---|---|
| "Live runs are off" in the UI | Run `make demo-on`; the API notices within a minute |
| The live run sits at **Queued** | It is probably waiting on Groq's rate limit. Keep talking and check the worker log (below). Switch to the published analysis if it doesn't move in a few minutes |
| The run ends early ("The run stopped early: …") | Show what it found, explain the budget, then show the published analysis |
| The site doesn't load or login fails | Play the recorded video, or run locally: `docker compose up -d`, `uv run python scripts/serve.py`, then `cd web && npm run dev` |

## Operations

### Deploying

- **Code:** every merge to `main` that passes CI deploys. The workflow packages one zip, uploads it, updates all four functions, publishes a version of each, moves each `live` alias, then runs the smoke test. To deploy again without a code change (for example after a Terraform change to a function's settings), run the **deploy** workflow from the Actions tab, or `gh workflow run deploy.yml --ref main`.
- **Schema:** a merge that adds a file under `src/knock_on_atlas/db/migrations/` needs it applied to Neon before the merge, or the deployed code fails on the missing columns. Set `DATABASE_URL` to Neon's direct (not pooled) connection string and run `uv run python scripts/migrate.py`; the pooler breaks the prepared statements psycopg makes for repeated queries.
- **Infrastructure:** `cd infra/terraform`, then `terraform plan -out tf.plan`. Read the plan and `terraform apply tf.plan`. State is local: copy `terraform.tfstate` somewhere safe after every apply.

### Rolling back

Point a function's `live` alias at the previous version:

```bash
aws lambda list-versions-by-function --function-name koa-api --query 'Versions[-3:].[Version,Description]' --output table
aws lambda update-alias --function-name koa-api --name live --function-version <previous>
```

Each version's description is the commit it was built from. Repeat for `koa-worker`, `koa-mcp` and `koa-poller` to roll back everything.

### Logs and stuck jobs

```bash
aws logs tail /aws/lambda/koa-worker --since 30m --follow      # also koa-api, koa-mcp, koa-poller
aws sqs get-queue-attributes --attribute-names ApproximateNumberOfMessages \
  --queue-url "$(aws sqs get-queue-url --queue-name koa-jobs-dlq --query QueueUrl --output text)"
```

A job lands in the dead-letter queue after three failed attempts. Its run keeps its checkpoint, so fixing the cause and starting the filing again resumes rather than restarts, as long as the checkpoint hasn't expired (30 days).

### Rotating a secret

1. Update the value in SSM Parameter Store.
2. Functions read secrets once per cold start, so warm ones keep the old value until AWS recycles them. To apply it now, give the function new configuration and move `live` to it:

   ```bash
   aws lambda update-function-configuration --function-name koa-api --description "rotated $(date -u +%F)"
   aws lambda wait function-updated --function-name koa-api
   aws lambda update-alias --function-name koa-api --name live \
     --function-version "$(aws lambda publish-version --function-name koa-api --query Version --output text)"
   ```

Rotating `JWT_SECRET` signs every user out. `MCP_JWT_SECRET` must change in one go for both `koa-worker` and `koa-mcp`.

### Keeping it free

- Check **Billing → Bills** after any change; it should read $0.00. A zero-spend budget alert covers the rest.
- Neon's free plan includes 100 compute-hours a month. With the demo off, nothing wakes the database except a person browsing.
- Groq's free tier caps tokens per day. Don't spend them on rehearsals right before an interview.
- The AWS Free plan ends six months after sign-up. Before then, upgrade the account (the services used stay free), or run `terraform destroy` and delete the Neon project if the demo is no longer needed.

### Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Browser shows a CORS error | `allowed_origin` doesn't exactly match the Vercel URL | Set it in Terraform and apply |
| `prepared statement does not exist` | A connection opened without `prepare_threshold=None` through Neon's pooler | Every connection in `src/` sets it; check any new code path |
| Deploy fails at the AWS credentials step: `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The OIDC subject GitHub sends doesn't match the deploy role's trust policy (the repo uses GitHub's immutable subject, with owner and repo IDs) | Compare `gh api repos/OWNER/NAME/actions/oidc/customization/sub` with `github_repo` in Terraform, then apply |
| `missing SSM parameters` at cold start | A parameter a function needs doesn't exist | Create it; the error names it |
| `AccessDenied` creating a resource | Not available on the AWS Free plan | Use an always-free alternative |
| Groq 429 errors | Free-tier rate or daily token limit | Wait, or run fewer live analyses that day |
| Runs fail when two are started together | DynamoDB write capacity | The table is provisioned at the always-free maximum; check its throttling metric |
