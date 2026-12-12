# CRMS: what is left, and how to finish it

Updated 12 December 2026, after commit `d01140a`. It compares the code with the FYP proposal
(`D:\FYP Proposal.pdf`). The longer review is in `D:\CRMS_Deploy_Package\proposal_vs_code_review.md`.

By the Gantt chart the FYP-I evaluation is in weeks 16-17. FYP-I needs a secure platform, the pool
manager, the scheduler, the VM slot pool and recovery. Everything marked "needs real PCs" below can
only be proven on lab hardware; the development PC has no Docker or Hyper-V.

Effort figures are rough working days for one person who knows the code.

## 1. Where things stand

| Objective | Code | Proven on real PCs? |
|---|---|---|
| 1 Pool manager (15 s refresh, 7-day history, VM slots) | Done | No |
| 2 Scheduler, quotas, fairness 0.9 | Done | Tested only with simulated PCs |
| 3 Batch jobs (split, identical result, 2.5x) | Done up to 10 MB input | No |
| 4 Recovery (per-unit leases, resume in 60 s) | Done | No |
| 5 Security | Done, plus the settings in section 2 | Partly (tests pass) |
| 6 Explainable intrusion detection | Done except F1 0.90 (now 0.8854) | No |
| 7 Off-campus access | Tunnel works for workspaces; no signed token | No |

"Done" means written, tested and live on Render and Vercel. Agent and VM parts were tested with
stand-ins only.

## 2. Settings only you can change (about 1 hour)

| # | What | How to do it |
|---|---|---|
| 2.1 | `POOL_MASTER_KEY` on Render | Run `python -c "import secrets; print(secrets.token_urlsafe(48))"`. In Render open `crms-backend`, Environment, add `POOL_MASTER_KEY` with that value, save. Keep a copy somewhere safe. Files stored before this still open while `JWT_SECRET_KEY` is unchanged. After this, never change or lose it |
| 2.2 | `ALLOW_LEGACY_AGENTS=false` (decision) | Set it on `crms-backend` only after every PC has joined with a device key. Then run `python -m pytest tests/test_endpoint_auth.py` in `backend` and confirm all PCs still show online. The old lab-PC agent and browser devices stop working. This is what makes "zero unauthenticated endpoints" true |
| 2.3 | `IDS_FAIL_MODE=closed` (decision) | Leave on `open` until the detection service stays awake (section 6.8). Open `/health/ids` on the backend to see how many logins went unscreened |
| 2.4 | Supabase | Storage, bucket `datasets`: make it private if public. Check row-level security is on for every table with this query: `select relname from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='r' and not c.relrowsecurity;` It must return no rows. For any row returned, run `alter table public."<name>" enable row level security;` |
| 2.5 | Old passwords | Change any password that was ever in `node-agent/agent.py` on every PC and VM that used it. The old values remain in git history, `SESSION_SUMMARY.md` and `docs/handoff/R4_sessions_gateway_plan.md`. Removing them from history needs a force-push and agreement from the whole team, so changing the passwords is the real fix |
| 2.6 | New agent on every lab PC | Portal download page. Older agents have no job leases, no unique VM passwords and no tunnel restart |

## 3. Work on real PCs

### 3.1 The 4-PC rehearsal (about 3 days, needs 4 PCs and your team)

How to run it:
1. Do section 2.1, 2.2 and 2.6 first.
2. Give each PC a device key (join from the website), Docker Desktop running, and start the agent once
   so the workspace image and `cloudflared` are downloaded before any timed test.
3. Create one admin and three student accounts with throwaway passwords.
4. Follow `docs/REHEARSAL_4PC.md` row by row and fill in the Result column. Keep screenshots or logs.
5. For each failed row, write the cause and the fix. A failed row with a cause is better than a missing row.

What the rehearsal proves: 15 s refresh, fairness 0.9, 2.5x speed-up, resume within 60 s, 90% fewer
false alarms, endpoint tests, intrusion detection, and the off-campus timing.

For the 90% false-alarm number you need a baseline. Run the same 20 short network drops once with
the old rule (set the job lease off by running an old agent, so only the 60 s heartbeat rule applies)
and once with the new agent, and compare how many parts were moved although the PC was fine.

### 3.2 Hyper-V VM sessions (about 2 days, needs one PC with Hyper-V)

1. Turn on Hyper-V. Create a Windows VM named exactly `windows_10` (and `windows_10.2` for a second).
   Enable WinRM inside the VM.
2. Take a snapshot called `CleanState` while the VM is clean: `Checkpoint-VM -Name windows_10 -SnapshotName CleanState`.
3. In `node-agent` copy `vm_credentials.example.json` to `vm_credentials.json` and put each VM's
   password in it. Do not commit this file.
4. Create an empty file `node-agent/use_hyperv_vms.txt`. Run the agent as administrator.
5. The agent log should say `VM slots: windows_10, ...` and the Resource pool page should show the slots.
6. Run rehearsal section E. If a session fails to start, the task shows the reason from the agent.

To add more VMs: add an entry to `VM_CONFIGS` (new `http_port`) and `TASK_VM_MAP` in
`node-agent/agent.py`, take the snapshot and add the password. A VM returns to `CleanState` before
and after every session, so anything saved outside the snapshot is lost.

## 4. Documents your team has to write (about 4 days)

The repo has no SRS, design document or baseline report. The Gantt chart had them due in week 8.

| Document | How to write it |
|---|---|
| SRS | One requirement per proposal objective. For each, copy the success number and name the rehearsal row that tests it (for example Objective 4 is tested by rows D1 to D7) |
| Design document | One diagram of the parts: portal, backend, detection service, agent, Supabase. Then the allocation rules (`backend/app/allocation_engine.py`), the lease design (`backend/app/leases.py`), the file-key design (`backend/app/pool_security.py`) and the tunnel path. Each section: what it does, why, and how it was tested |
| Baseline report | Numbers measured before the improvements: one job on one PC (rehearsal C1), false alarms under the old heartbeat rule (D7) and time to start a session (H1) |
| Proposal fixes | The member count (3 or 4), the "Moeez" entries in the work plan, and Table 11. `docs/handoff/README.md` says some areas are graded individually; agree who presents the R1, R2 and R4 areas, because recent changes touch them |
| Supervisor sign-offs | Book the review meetings in the Gantt chart; bring the rehearsal results |

## 5. Decisions for your team and supervisor

### 5.1 The intrusion detection score (F1 0.8854, target 0.90)

Retraining cannot fix it. 568 of the 601 missed attack events are the first or second attempt of an
attack burst, which looks like a normal login. Whole attack bursts are caught (98.6% to 100%), but
72.8% of benign quick-retry bursts also raise an alert. Details: `docs/handoff/R2_explainable_ids_plan.md` item 2g.

How to solve it, pick one:
1. **Report an alert-level result (recommended, about 1 day).** Add a second table to the report: per
   burst, attacks caught and false alerts, with the per-event F1 beside it. Explain in one paragraph why
   the first attempt cannot be seen. `ids/training/analyze_f1_ceiling.py` already prints these numbers.
2. **Change the labels.** In `ids/training/simulate_attacks.py` label only events after the second
   attempt of a burst as attacks (or label a whole burst by its last event), retrain with
   `ids/training/train_combined_model.py`, and run every check in item 2f of the R2 notes (real
   password list, varied email shapes, novel attacks) before replacing `ids/r2_model.pkl`. Update the
   pinned hash in `ids/ids/model_loader.py`. Say in the report that the labels were changed and why.

Do not make the simulated attacks easier just to raise the number; earlier models that did this failed
on real logins.

### 5.2 Signed access token per user (Objective 7)

Needs a Cloudflare account and a domain, which only you can create. See section 6.4 for the steps.
Until then, say in the report that access uses a quick tunnel and the signed token is future work.

## 6. Build work still to do, with how to solve each

### 6.1 Job input above 10 MB, and the 8 GB test (Objective 3), about 10-15 days

Why it is stuck: the site reads the whole upload into memory (`MAX_JOB_INPUT` in
`backend/app/pool_routes.py`, `MAX_CONTENT_LENGTH` in `backend/app/__init__.py`) and keeps the input in
the database as a `PoolBlob`. Render's free plan has 512 MB of memory and Supabase's free database is
small, so gigabytes cannot pass through them.

How to solve it:
1. **Pick where the bytes live.** Best fit: a file server on the campus LAN (MinIO, section 6.5), or the
   pooled storage the PCs already provide (encrypted 4 MB chunks, two copies each). Do not route 8 GB
   through Render.
2. **Chunked upload.** New routes: `POST /pool/uploads` (name, total size) returns an upload id;
   `PUT /pool/uploads/<id>/chunks/<n>` sends one chunk (about 8 MB) that is written straight to storage and
   never held whole; `POST /pool/uploads/<id>/complete` checks every chunk and its sha256. The browser
   splits the file with `File.slice` and retries a failed chunk.
3. **Split on the PCs, not on the server.** At the moment `_split_lines` cuts the data in the backend.
   Instead store the file once, give each part a byte range (`part * size / parts` to the next line break),
   and let each agent read only its range from storage. A part then never passes through the backend.
4. **Agent.** `run_job` in `node-agent/pool_runtime.py` downloads the input to disk in a stream (not into
   memory) and checks the sha256.
5. **Results.** Same for large results: stream to storage, keep only the sha256 and size in the database.
6. **Tests.** Unit tests with small chunk sizes; then the real test on 4 PCs with 4 GB free each: one
   8 GB file, 4 parts, compare the output with a one-PC run, and record the speed-up (target 2.5x).

Honest limit: the 8 GB figure also needs enough free disk (the file twice if you keep two copies) and a
fast LAN. If you cannot get that, run the test at 1 GB and state the scale in the report.

### 6.2 Student files kept in shared storage ("Z Drive"), about 5-7 days

Today a workspace and its files are deleted when the session ends.

How to solve it:
1. **Per-student area.** Reuse the pooled storage: a folder per student with a size limit (for example
   2 GB) enforced by the backend, owned by that student only (the ownership check in `_own_file`).
2. **Session start.** `start_workspace` downloads the student's saved archive into the container's
   `/config/workspace` before opening the tunnel.
3. **Session end and idle close.** `stop_workspace` zips `/config/workspace`, uploads it (encrypted), and
   only then removes the container. A failed upload must stop the removal and report an error, so files
   are never lost silently.
4. **New agent routes:** `GET /agent/workspace/<task>/files` and `POST /agent/workspace/<task>/files`,
   keyed devices only, allowed only for the task assigned to that PC.
5. **Portal.** A "My files" page that already lists pooled files can show the saved workspace.
6. **Tests.** Backend tests for ownership, size limit and cross-student access; a rehearsal row: save
   a file, end the session, start a new one, find the file.

### 6.3 Hyper-V sessions from outside the campus (Objective 7), about 8-10 days

Today a VM session is a web page on the lab network and the student connects to the VM's LAN address.

How to solve it:
1. Run Apache Guacamole (`guacd` and the web app) in Docker on the same PC as the VM, bound to
   `127.0.0.1` only. Because `guacd` and the VM are on one machine, the "same machine" assumption in
   `backend/app/guacamole_gateway.py` (`GUACAMOLE_PROTOTYPE_TARGET_HOST`) becomes true; set it to the VM's
   IP. The Docker files are in `guacamole/`.
2. Open the same outbound tunnel (`_open_tunnel`) to Guacamole's port instead of the LAN web page, and
   report that address as the session link. No inbound port is opened.
3. Add an RDP connection (Windows VM) to the token in `issue_ssh_connection_token`, using the VM's
   per-session password the agent already sets.
4. Keep using `/tasks/<id>/open` so access stays checked and logged.
5. Test on a Hyper-V PC from a phone on mobile data; add the result to rehearsal section H.

### 6.4 Signed, expiring access token (Objective 7), about 5 days after you have a domain

1. Create a free Cloudflare account and add a domain (buy one, or ask the university IT department for a
   subdomain).
2. In Cloudflare Zero Trust, create an Access application for `*.yourdomain` with a policy that allows your
   university email addresses (or a one-time PIN). Cloudflare then issues each user a signed, expiring token.
3. Replace the quick tunnel with a named tunnel: one tunnel per PC (`cloudflared tunnel create <pc>`), and a
   hostname per session such as `ws-<task id>.yourdomain`, set through Cloudflare's API from the backend
   (the API token stays on the backend, never on a lab PC).
4. In `node-agent/pool_runtime.py` change `_open_tunnel` to start the named tunnel and return that hostname.
5. The portal needs no change: `/tasks/<id>/open` already checks and logs the open.
6. Never paste a Cloudflare API token into a chat or commit it. Put it in a Render environment variable.

### 6.5 Campus server and MinIO, about 10-15 days (team decision first)

The code still runs on Render, Vercel and Supabase. Moving to a campus server also fixes the sleeping
detection service and gives a place for large files.

How to solve it:
1. Get a Linux server with Docker, a fixed address and a name from the department.
2. Write a `docker-compose.yml`: Nginx (TLS from Let's Encrypt), Postgres, the backend (`gunicorn run:app`),
   the detection service, MinIO, and optionally Guacamole.
3. Move the data: `pg_dump` from Supabase, restore into the new Postgres.
4. **Code change you cannot skip:** the detection service and `backend/app/admin_routes.py` read and write
   `intrusion_logs` and `blacklisted_ips` through Supabase's web API with a service key. Replace those calls
   with direct SQL (`psycopg2` is already in the requirements). About 1-2 days with tests.
5. Serve the portal from Nginx, or keep it on Vercel and point `CORS_ALLOWED_ORIGINS` and the portal's
   `API_BASE` at the new address.
6. Point every agent at the new address (`backend_url.txt`); rebuild `crms-agent.zip`.
7. Set the same environment variables as on Render, plus `POOL_MASTER_KEY` and `IDS_BASE`.
8. Run both systems side by side for a week, then switch. Keep the Supabase project as a backup until the
   rehearsal is done.

### 6.6 Microservices (team decision)

The proposal lists separate services. Today there are two: the backend and the detection service.
Splitting everything is days of work and adds failure points, so the recommended path is:
1. Keep the backend as one service (scheduler, quotas, leases, pool manager share one database and must
   lock rows together).
2. Keep the detection service separate (already done).
3. Add a separate gateway (Guacamole, section 6.3) and a storage service (MinIO, section 6.5).
4. In the design document, draw the proposal's components and show which service each one lives in, and say
   why the scheduler stays together. Ask your supervisor to accept this.

### 6.7 Database migrations with Alembic, about 2 days

Today `backend/app/migrations.py` adds columns by hand at start-up.
1. `pip install alembic`; run `alembic init` in `backend`.
2. Point `env.py` at `app.models` and the `DATABASE_URL`.
3. Generate a first revision from the models; compare it with the live database; mark the live database as
   up to date with `alembic stamp head`.
4. From then on each change is an `alembic revision --autogenerate`. Keep `migrations.py` for the row-level
   security and index statements, or turn them into revisions.
5. In CI run `alembic upgrade head` on an empty database so a broken revision fails the build.

### 6.8 Keep the detection service awake, about 1 day

Free Render services sleep. Either use a paid instance (about a few dollars a month), run it on the campus
server (6.5), or have a free external monitor call `/health` every 10 minutes (this only softens the cold
start). When it stays awake, set `IDS_FAIL_MODE=closed` (2.3).

## 7. Housekeeping

- `PROJECT_STATUS.md` is not committed, and its "Done" labels are stronger than the proposal's. Update or delete it.
- `D:\CRMS_Deploy_Package\cloud-agent` is an old copy of the agent outside git; remove it once nobody uses it.
- Tests: in `backend`, `venv\Scripts\python.exe -m pytest -q` (163 pass); in `ids`, the same (65 pass).
  Portal: `cd frontend; npx vite build`.
- After a change in `node-agent`, rebuild `frontend/public/crms-agent.zip` from the files git tracks in
  `node-agent` only (never from the folder, which holds device keys and logs).
- Co-author lines: a search of every commit and file on 12 December found no `Co-Authored-By: Claude`
  line, so nothing needed removing. Commit messages for this user carry none. The only mentions of
  "Claude" are the `.claude/launch.json` preview setting and two notes that name it.

## 8. Suggested order and effort

| Step | What | Days |
|---|---|---|
| 1 | Section 2 settings, then the new agent on the 4 PCs | 0.5 |
| 2 | Set up the Hyper-V PC (3.2) | 2 |
| 3 | Run the rehearsal and record every result (3.1) | 3 |
| 4 | SRS, design document, baseline report (4) | 4 |
| 5 | Decide the F1 reporting (5.1) and write it up | 1 |
| 6 | Alembic (6.7) and a paid or campus detection service (6.8) | 3 |
| 7 | After FYP-I: signed tokens (6.4), then large files (6.1) and shared student files (6.2) | 20-25 |
| 8 | Hyper-V off campus (6.3), campus server and MinIO (6.5), service split (6.6) | 20-30 |
