# Operations runbook

## Cost spike

Symptoms: `budget.cost_usd` climbing across runs, p99 above the tenant cap, many
sub-calls per run.

1. Check `GET /api/runs` and sort by `cost_usd`.
2. Open the run trajectory: look for repeated code, long `llm_query_batched`, or a
   root that never submits.
3. Lower `ATLAS_DEFAULT_BUDGET_USD`, `ATLAS_MAX_SUB_CALLS`, and
   `ATLAS_WALL_CLOCK_SECONDS`.
4. Disable RLM for the affected model by marking the gate failed:
   `UPDATE gate_results SET passed=0 WHERE model='...';`
5. If a tenant is runaway, set its quota to 0 in the quota store (production) or
   stop the worker and cancel queued jobs.
6. Re-run the gate after a prompt/model change before re-enabling.

## Stuck job

1. `GET /api/jobs/{id}` shows status and timestamps.
2. `GET /api/jobs/{id}/events` shows the last sandbox step.
3. Cancel: `POST /api/jobs/{id}/cancel`. The run stops at the next budget check; the
   current sandbox call must finish or time out.
4. If the worker is wedged, restart the API process. Runs are persisted at the end;
   an interrupted run is lost unless you enabled checkpoints.
5. Inspect `data/runs/jobs/{job_id}.jsonl`.

## Sandbox failure

- `docker sandbox failed to start`: check the API log tail. Common causes are a
  missing sandbox image, the Docker proxy not running, or a bind path that the
  host daemon cannot see. Run `docker compose config --quiet`, then check
  `docker compose ps` and `docker compose logs api dockerproxy`.
- Containerised API: `ATLAS_SANDBOX_HOST_RUNS_DIR` must be the **host** path
  mounted at `ATLAS_RUNS_DIR`. The API refuses to start if this is missing.
- `sandbox exited`: image missing, OOM, or policy crash. Check `docker ps -a` and
  the image tag.
- `timeout`: raise `ATLAS_SANDBOX_TIMEOUT` only after checking the code; repeated
  timeouts usually mean a bad root policy.
- `policy:`: the model tried a blocked API. Treat as a security signal, not a bug
  to silence. Review the trajectory and the document that triggered it.

## Model upgrade

1. Pin the new model id and prompt template hash.
2. Run `python -m atlas.cli gate` (or the API gate endpoint) against the existing
   calibration suite.
3. If it fails, keep RLM locked; the router falls back to RAG with a reason.
4. Compare the new run with the old one using `/api/runs/{a}/diff/{b}`.
5. Record the gate result in the change ticket. Re-run the injection suite.
6. Update `ATLAS_ROOT_MODEL`, `ATLAS_SUB_MODEL`, and, if needed, prices.

## Rollback

- Code: redeploy the previous image tag; the DB schema is additive in 0.1.0.
- Model: revert the model env vars; gate results are keyed by model + template, so
  the old gate result applies again.
- Prompt: revert `atlas/rlm/prompts.py`; the template hash changes, so the gate is
  re-run automatically on next use.
- Data: restore `data/atlas.db` from backup, or re-seed the demo with
  `python -m atlas.cli seed --reset`.

## Backups

- SQLite: stop writes, copy `atlas.db` plus `-wal`/`-shm`, or use `sqlite3 .backup`.
- Postgres (production): standard PITR; include the audit table and gate results.
- Run artifacts: back up `data/runs/` (contains evidence and trajectories).
- Test restore quarterly; a backup you have not restored is a hope.

## Upgrade notes

- `rlms` and DSPy are optional adapters, not runtime dependencies. Pin them if you
  add an adapter; their APIs changed during 0.1.x / DSPy 3.5.
- The sandbox image and the API image must be versioned together.
- Re-run the capability gate after any prompt-template change: the key includes the
  template hash.

## Useful commands

```bash
python -m atlas.cli verify
python -m atlas.cli gate
python -m atlas.cli ask "How many errors did service alpha log?" --user auditor
curl -s localhost:8080/health
curl -s localhost:8080/api/audit?limit=20
```

## Metrics to alert on

- `rlm_partial_rate` > 20% for an hour
- p99 cost per run > tenant cap
- sandbox timeout rate > 5%
- ACL deny spike > 10× baseline
- gate failure after a model change
- job queue depth > 50 or oldest job > 10 minutes
