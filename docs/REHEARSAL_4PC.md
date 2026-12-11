# 4-PC rehearsal checklist

Goal: show on four real lab PCs that the FYP-I features work, and record the numbers the proposal
promises. Do this before the FYP-I evaluation (weeks 16-17). Fill in the "Result" column as you go,
and keep screenshots or logs for each row.

## Before you start

| # | Check | Result |
|---|---|---|
| 1 | The live backend, IDS and portal are the latest version (`/health` answers on both services) | |
| 2 | `POOL_MASTER_KEY` is set on Render (and a copy is stored safely) | |
| 3 | Four PCs, each with the new agent from the portal's download page and its own device key (join from the website) | |
| 4 | Each PC has Docker Desktop running, or the Windows sandbox set up (`setup_sandbox.bat`) | |
| 5 | At least one PC with Hyper-V, a VM, a `CleanState` snapshot, `use_hyperv_vms.txt`, and the VM password in `vm_credentials.json` | |
| 6 | Four test accounts: one admin, three students. Use a throwaway password per account | |
| 7 | Every PC shows **online** on the Resource pool page | |

Write down for each PC: name, cores, RAM, free disk, sandbox type.

## A. Resource pool (Objective 1)

| # | Do this | Pass if | Result |
|---|---|---|---|
| A1 | Open the Resource pool page and note the time a changed value (for example pause one PC) appears | Changes show within 15 seconds | |
| A2 | Compare the page totals with the PCs' real cores and RAM | Totals match | |
| A3 | Pause a PC, then resume it | State changes on the page and the PC takes no new work while paused | |
| A4 | After the rehearsal, open a device's history | History is kept (7-day target; only a few hours will exist yet) | |
| A5 | The page shows VM slots free, reserved and in use | Counts match what you set up | |

## B. Scheduler and fairness (Objective 2)

| # | Do this | Pass if | Result |
|---|---|---|---|
| B1 | Student 1, 2 and 3 each submit several small jobs at the same moment | Every student gets a turn before anyone gets a second | |
| B2 | Submit more work than the PCs can hold | Nothing runs above a PC's shared cores or RAM; the rest waits | |
| B3 | Submit a session while jobs are running | The session is served first (interactive outranks batch) | |
| B4 | Compute Jain's index from each student's completed work (`backend/tests/load/compute_fairness.py` shows the method) | 0.9 or higher | |

## C. Batch job on four PCs (Objective 3)

The site limits a job file to 10 MB, so the proposal's 8 GB test cannot run yet. Use a scaled job and
say so in the report.

| # | Do this | Pass if | Result |
|---|---|---|---|
| C1 | Run a job that takes a few minutes on one PC. Record the time | Time T1: ____ | |
| C2 | Run the same job split into 4 parts across the 4 PCs. Record the time | Time T4: ____ | |
| C3 | Work out T1 / T4 | 2.5 or more | |
| C4 | Compare the combined result of C2 with the result of C1 | Identical | |
| C5 | Look at the job's page | It shows each part's checkpoint (sha256) | |

## D. Failure recovery (Objective 4)

Run each test three times and write down every time.

| # | Do this | Pass if | Result |
|---|---|---|---|
| D1 | During a 4-part job, switch off one PC's power or pull its network cable | The lost part runs on another PC within 60 seconds of the failure | |
| D2 | Check the other three parts | They were not repeated; only the lost part ran again | |
| D3 | The final result of D1 | Identical to C1 | |
| D4 | Close the agent window on a PC while it runs a part, then reopen it | The part moves or restarts; no duplicate result is accepted | |
| D5 | Block a PC's internet for 20 seconds, then restore it (a short drop, not a failure) | No part is moved | |
| D6 | Make a PC drop out three times in a row | It is taken out of scheduling for a while (quarantine) and an admin can clear it | |
| D7 | Count false alarms: parts moved although the PC was fine. Do 20 short network drops (5 to 20 seconds) with the new lease agent, then the same on the old rule if you can | Target: 90% fewer false alarms than the old rule | |

Not covered by leases: a remote session cannot resume on another PC. Say this in the report.

## E. Remote sessions and VM slots

| # | Do this | Pass if | Result |
|---|---|---|---|
| E1 | Student starts a session on the Hyper-V PC | A VM slot goes from free to reserved to in use | |
| E2 | Read the credentials the student sees | The password differs from the one in `vm_credentials.json` | |
| E3 | Start a second session for the same VM type while the first runs | It waits or takes another VM; the first session is untouched | |
| E4 | Stop the first session on the website | The VM shuts down within about 10 seconds and the slot becomes free | |
| E5 | Start a new session on that VM | It is clean (files from the earlier session are gone) and has a new password | |
| E6 | Start two sessions at once on a PC with Docker | Each gets its own workspace and its own password | |

## F. Security (Objective 5)

| # | Do this | Pass if | Result |
|---|---|---|---|
| F1 | Run the endpoint test: `python -m pytest tests/test_endpoint_auth.py` in `backend`, and the same in `ids` | All pass | |
| F2 | Set `ALLOW_LEGACY_AGENTS=false` on Render and restart. Check that the four PCs still work | They work (keyed devices only). Old agents and browser devices stop. Record whether you keep this setting | |
| F3 | Call a protected address with no token (for example `/pool/overview`) | 401 | |
| F4 | Try a student account on an admin address (`/admin/users`) | 403 | |
| F5 | Try one student reading another student's job result | Refused | |
| F6 | Store a file, then look at what the PCs keep | Only encrypted pieces | |
| F7 | Supabase: confirm row-level security is on for every table and the `datasets` bucket is private | Done | |

## G. Intrusion detection (Objective 6)

| # | Do this | Pass if | Result |
|---|---|---|---|
| G1 | Send at least 20 login attempts with SQL and script tricks from one test PC | Each is refused | |
| G2 | Open the Security dashboard | Each alert lists its reasons (the rule, or the top 3 features for model alerts) | |
| G3 | After 3 attacks from one address, open Blocked IP | The address is under "Waiting for review" and is **not** blocked yet | |
| G4 | Press Block, then try to log in from that address | Refused. Unblock restores access | |
| G5 | Run 50 normal logins from several PCs | No false alarms (record how many) | |
| G6 | F1 score on your labelled test set (`ids/training`) | 0.90 or higher. The last measured value was 0.8854, so expect a miss and record it | |

## After the rehearsal

1. Record the date, the commit (`git log -1`), and the four PCs' details.
2. Copy every Result into the report, including failures. A failed row with a cause and a fix is
   better than a missing row.
3. Anything you could not test (off-campus access, an 8 GB job, shared student storage) goes in the
   report as "not yet built", not as passed.

## H. Off-campus access (Objective 7)

Workspace sessions use an outbound tunnel (cloudflared). Hyper-V VM sessions are on the lab network
only and do not meet "no inbound ports"; say so in the report. Prepare each PC first: start the
agent once with Docker running and wait until the log says the workspace image is ready and
cloudflared is downloaded.

| # | Do this | Pass if | Result |
|---|---|---|---|
| H1 | From a phone on mobile data (not campus Wi-Fi), request a workspace and time it until the editor opens | Under 60 seconds on a prepared PC. Also read the "Ready N s after the request" line in the session's log | |
| H2 | On the lab PC run `netstat -ano \| findstr LISTENING` while a workspace runs | The workspace ports show `127.0.0.1` only, never `0.0.0.0` | |
| H3 | Stop the session on the website | The address stops answering within about 15 seconds | |
| H4 | Open the session, then look at its log as admin | An "Opened by ... from <address>" line with the phone's address | |
| H5 | Try the address of a running session while logged in as a different student | Refused (403) | |
| H6 | Let a session pass its end time | The password and address stop working; the session shows as finished | |
| H7 | Leave a workspace with no browser connected for the idle time (30 minutes, or set `CRMS_IDLE_MINUTES` lower for the test) | It closes and the log says why | |
| H8 | Kill the `cloudflared` process on the lab PC during a session | A new address appears within about 30 seconds; the "Open" button works again; the end time did not change | |

Known limit: a quick-tunnel address works for anyone who has it and the password. What expires is the
session password and the tunnel. A named tunnel with Cloudflare Access (signed, expiring tokens per
user) needs a Cloudflare account and a domain, and is the production version.
