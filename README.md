# Relay • Dellivery NDR recovery

**[Open the live Relay NDR dashboard](https://relay-ndr-production.up.railway.app/)** · [Railway project dashboard](https://railway.com/project/5f37b67f-a780-493e-ad0a-a45aa9aba5cb) (project access required)

Choose **Explore the demo** to practice with synthetic shipments without signing in.

## Staff access

On a new database, choose a username (3–48 letters, digits, dots, underscores or hyphens), a unique password (12–128 characters) and enter the private OPS_TOKEN from Railway Variables. Click **Create first admin**. The setup token stops granting access once an account exists. Use your username and password for subsequent sign-ins.

- **Operators** can review shipments, take over conversations, reply, resume automation and change their own password.
- **Admins** also manage users through **Account**. Assign a role at creation, share the initial password privately, and have the recipient change it immediately. Disabling access terminates that user's sessions. Keep a second trusted admin for continuity. There is no self-service forgotten-password reset.
- Staff records live in the selected database. Sessions use secure HTTP-only cookies, expire after eight hours and end on service restart. Use HTTPS or localhost for development. Keep one worker. Password changes sign out other sessions.
- Desk clients must use session cookies. Send X-Relay: desk on POST requests. The old X-Ops-Token header no longer authenticates. Customer chat and evaluation routes are independent.

FastAPI, PostgreSQL (SQLite locally) and a browser chat. A local character-trigram nearest-neighbour model handles paraphrases. Deterministic rules extract delivery details, enforce confirmation and control TMS writes. No LLM or external AI credentials required. See [discovery](docs/discovery.md).

## Start a local demo

Use Python 3.12 on Linux or WSL with curl 7.84+ and CA certificates. Run these commands in the extracted directory.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export OPS_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "$OPS_TOKEN"
uvicorn app:app --no-access-log --workers 1
```

Open http://localhost:8000 and use the printed token for first-admin setup. Select a shipment and open **Customer chat**. Try “kal shaam” or another eligible day, then “haan”. Verify the timeline and metrics. Test **Take over** on an open chat and send a desk reply. Use a fresh DATABASE path for a new demo. Without a TMS key, five synthetic shipments use simulated writes. Demo PIN 999999 is unserved.

## Connect the sandbox and enable grading

Obtain a private test tenant with the command below. Keep its api_key in a secret manager. Never commit keys or customer data.

```bash
curl -sS https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants -H 'Content-Type: application/json' -d '{"name":"Relay pilot"}'
read -rs -p 'Sandbox API key: ' TMS_API_KEY
export TMS_API_KEY
export ENABLE_EVAL=1 DEMO=0 DATABASE=pilot.db
uvicorn app:app --no-access-log --workers 1
```

The configured key drives polling and the desk. Set ENABLE_EVAL=1 only during evaluation. Eval clients supply their own key. Their conversations are isolated from other tenants in the console. The key stays in memory. After restart, repeat the start call for an open eval shipment to restore its key. A closed shipment may no longer appear in the open feed.

| Method and route | JSON input | Response |
|---|---|---|
| POST /api/eval/conversations | `{"awb":"…","tms_api_key":"…"}` | `{"conversation_id":"…","messages":[{"text":"…"}]}` |
| POST /api/eval/conversations/{id}/messages | `{"text":"…"}` | `{"messages":[{"text":"…"}]}` |

A confirmed turn waits for the TMS. An empty messages array indicates silence. On exhausted retries the desk sees an unresolved case and the worker retries ambiguous writes with the same token. Review TMS history before manual intervention. The timeline covers local events and TMS acknowledgements, without continuous reconciliation of later courier scans.

## Verify

```bash
python -m pip install httpx\npython -m unittest -v
python evaluate.py /path/to/sample_conversations.jsonl
```

Use the extracted v1.1 pilot pack. Offline replay fixes Monday 21 December 2026, stubs PIN availability and checks structured fields, action, one-reminder handoff and safety branches. Result during development was 300/300 on these same examples. This measures regression coverage only. The separate test suite exercises retries, lost responses, negative confirmation, unserviceable PIN, takeover, opt-out, date range and pagination. Live sandbox smoke checks observed REATTEMPT_SCHEDULED once after duplicate confirmation, ADDRESS_UPDATED, PAYMENT_LINK_SENT, RTO_CONFIRMED and CUSTOMER_OPTED_OUT.

## Deploy a pilot

Build with `docker build -t relay .` and run on an always-on host with HTTPS, a writable volume at /data owned by desk, one process and the environment above. Set DATABASE=/data/desk.db in the container. PORT defaults to 8000. Use a private OPS_TOKEN. Keep access and request-body logging off at the proxy. Apply ingress limits to eval and chat. Do not deploy this polling worker as an ephemeral function. The included Dockerfile needs a build check on the target host.

The worker scans every open page, waits 120 seconds and repeats. The per-key limit is 30 requests in a rolling minute within one process. REMINDER_SECONDS defaults to 1800 for both waits. INR_PER_MESSAGE defaults to an illustrative ₹0.50 per outbound message. Cost excludes labour and hosting. Rescued percentage counts accepted address, prepaid and re-attempt writes divided by chats started. Resolved includes returns. Contacted means an opening message was created in web chat.

## Pilot limits

Distribute the private customer link manually in this demo. Anyone with the link can access that conversation. WhatsApp is optional and disabled by default. No voice provider is connected. Treat all databases and snapshots as sensitive storage because it contains chat and address details. Use encrypted storage and a retention policy before handling real data. Production still needs password recovery, audit controls, cross-shipment consent management and stronger free-text moderation. Language and address parsing are limited, especially with mixed scripts and nonstandard formats. Corrections use the existing city. Per-brand policies are future work.

## Analytics and downloads

Open **Analytics** in the practice desk or a signed-in staff session. Filter by the inclusive opening dates in India time, brand and delivery exception. Select a daily bar to focus on that date. Reset restores all cases.

The recovery rate divides accepted reattempt, address and payment changes by cases opened. It does not measure successful deliveries. Returns count towards resolution time but do not count as rescues. Reply rate counts conversations with at least one customer message. Estimated cost per rescue uses all agent and desk messages in the selection times INR_PER_MESSAGE, divided by rescues. The practice desk uses synthetic examples at INR 0.50 per message.

CSV includes shipment identifiers and per-case metrics. Handle it as private operational data. The PDF is a visual summary grouped by brand, exception and opening day. Both files are generated locally from the current selection without conversation text or addresses.

## AI assist

Choose **Explore the demo → Handoffs → Use draft**. Edit the suggestion before pressing Send. In the inbox, take over an open conversation to enable editing. Assist is visible only on the desk. It never changes a shipment, sends a message, or confirms an action by itself.

A small browser classifier matches words and phrases to examples using character trigrams. It marks mixed signals and can abstain. Suggestions use reviewed-by-operator templates in English, Hindi, Hinglish or Tamil based on the shipment language and message. These estimates can miss sarcasm, mixed scripts, negation and unusual phrasing. Read the original message before responding.

For English conversations, **Check with device AI** appears only if the browser reports an already available on-device Prompt API model. This optional check classifies the latest customer message separately. Only an allowed tone label is displayed. There are no cloud AI requests, model downloads or API keys required. Neither tone estimates nor suggested drafts are written to the server unless an operator sends a reply.

Run the local assistant tests with `node --test test_assist.cjs` (Node 20+). The optional model interface is simulated in tests.

## Delivery risk · experimental

Open **Explore the demo → Delivery risk**. The retry queue ranks open and human-handled cases by an illustrative next-attempt risk score. Filter by level or choose **Review case** to read the conversation. The **Before dispatch** simulator lets you vary the known issue, attempt type, response and case age without modifying any shipment. It works offline once the desk is loaded. No scoring action contacts a customer or updates the TMS.

The open non-delivery feed has no final delivery outcomes. The model is logistic regression fitted to **synthetic** failure labels from independent, assumed failure channels in train_risk.py. Inputs are previous failure, an exception category, absent customer response and case age of at least 24 hours. Age starts at case creation. Open cases are treated as retries. A score of 65 or more is high, 35–64 medium, otherwise low. These are illustrative bands, not validated operational thresholds.

Run `python train_risk.py` to reproduce the weights and compare against a constant training-prevalence baseline. The fixed 8,000/2,000 synthetic train/test split produced Brier scores of 0.2152 for the model and 0.2501 for the baseline (lower is better). This checks synthetic behavior only. Use `python train_risk.py --write` to regenerate the embedded coefficients and `node --test test_risk.cjs` to test the UI logic. No Python ML package is needed at runtime.

Before business use, collect timestamped pre-attempt features and actual next-attempt outcomes, separate training and evaluation by time and shipment, and evaluate calibration and error rates on unseen real deliveries. Do not use the example scores to deny service.

## WhatsApp Business · customer-initiated text pilot

**Try it without credentials.** Explore the demo → WhatsApp → Simulate customer reply → Open inbox. Send a practice response and return to WhatsApp. The demo uses local examples only. It never sends messages to Meta.

**Connect a Meta test number.** In a private test deployment, use an authorized test recipient and synthetic shipments. Configure secrets in Railway service Variables, never in this repository, screenshots or chat.

| Variable | Value |
| --- | --- |
| WA_VERIFY_TOKEN | A new, random private webhook verification string. Enter the same value in Meta. |
| WA_APP_SECRET | Meta app secret for verifying webhook signatures |
| WA_PHONE_NUMBER_ID | Numeric Cloud API phone number ID, not the display number |
| WA_ACCESS_TOKEN | Meta access token with WhatsApp messaging permission for that number |
| WA_GRAPH_VERSION | Supported Graph API version selected for the app, including the leading v and trailing .0 |
| WA_ENABLED | Set to 1 only when ready for external test messages. Omit or set to 0 to disable. |

1. Set the first five variables. The callback for the existing Railway domain is https://relay-ndr-production.up.railway.app/webhooks/whatsapp. For a separate test environment use its own HTTPS domain and the same path. Avoid logging callback query strings because verification uses a token.
2. In the Meta app, configure WhatsApp webhooks, verify the callback, subscribe to the messages field and ensure the app is subscribed to the intended WhatsApp Business Account. Set WA_ENABLED to 1 and let the single worker restart. A configured indicator means local settings are present, not that Meta has verified credentials.
3. Sign in as an admin. In WhatsApp select an active case and enter a consenting test customer's international number with country code, digits only. Confirm the number independently. Generate a code and share it privately with that customer. The customer sends the exact JOIN message to the business number within ten minutes. Creating a code does not send anything. Only one case can be active per number.
4. Once paired, the customer receives an opening message. Test a scheduling question, then take over in Inbox and use **Send via WhatsApp**. Check the timeline for acceptance and subsequent status updates. Test STOP last. Disconnect completed cases from the WhatsApp page before reusing a number. The old browser chat link remains closed after disconnect. Reconnect via a new code for the same verified customer.
5. Test with a non-production TMS tenant. Without a TMS key, shipment updates are simulated even when WhatsApp messages are real. Confirmed actions use the existing delivery workflow. An admin can disconnect a chat. Turning WA_ENABLED off stops the channel after restart.

**Limits.** Text only. No bulk outreach, templates, attachments or automatic outbound reminders. Replies stop shortly before 24 hours after the latest customer message. WhatsApp sends use the configured business number and may incur provider charges. Webhooks require a valid signature. The configured database stores active phone numbers, queued events, message IDs and transcripts. Processed queue payloads are cleared. Protect the volume and plan retention before real use. One worker processes queued events. Interrupted or ambiguous sends require manual review to avoid duplicates. Messages marked uncertain in wa_inbox are not automatically replayed. Delivery status events are informational. No provider credentials are required for the mocked tests in test_whatsapp.py.

[Meta Cloud API text message reference](https://www.postman.com/meta/whatsapp-business-platform/request/8gvd47s/send-text-message)

## PostgreSQL deployment and recovery

Local runs default to SQLite. The Railway deployment uses one process, a private PostgreSQL service and a separate application volume. One worker is required because sessions, locks, rate limits and the poller are process-local. PostgreSQL alone does not enable multiple replicas.

- Set RELAY_DB=postgres and DATABASE_URL to a private PostgreSQL connection reference. Set DATABASE to the absolute path of the existing SQLite file on the application volume. On a fresh database with no previous data, omit IMPORT_SQLITE.
- To migrate, stop all other writers first. With IMPORT_SQLITE=1 the first start verifies a consistent SQLite snapshot, copies five tables in one PostgreSQL transaction and checks the returned values and counts. The original file and its .pre-postgres snapshot remain on the application volume. Subsequent starts use the relay.migration marker and skip the import. A missing source file, invalid connection or conflicting snapshot stops startup. Do not point this deployment at a blank replacement database without a recovery plan.
- Set DAILY_SNAPSHOT=1 to save a verified SQLite-format snapshot under relay-backups beside DATABASE each UTC day. The app checks hourly, keeps the three most recent daily files and retries failures after five minutes. Protect the volume like the database. These are same-project snapshots, not off-site or point-in-time recovery.
- For recovery, pause traffic and all workers. Preserve both volumes. Copy the most recent verified snapshot to a fresh path, check integrity and application records, then use that copy with IMPORT_SQLITE=1 against an empty replacement database. Test the restored desk before moving traffic. Never silently switch to the old SQLite file after PostgreSQL has accepted writes. Reconcile newer messages and pending courier actions before resuming workers.
- GET /livez checks process responsiveness. GET /healthz checks database access and worker liveness. Inspect daily_snapshot separately. Admins can open Account → System health for request and error counts since restart, uptime, worker status, import count, snapshot and queue counts. GET /api/system requires an admin session. No external pager is configured.
- Test with python -m unittest and node --test test_*.cjs. For integration tests, install requirements.txt plus httpx and set TEST_PG_URL to a disposable local PostgreSQL cluster on 127.0.0.1 with database creation privileges. Run python verify_postgres.py. The test creates and drops only its randomized test database. Never use production credentials.
