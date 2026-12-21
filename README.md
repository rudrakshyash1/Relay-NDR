# Relay • Dellivery NDR recovery

**[Open the live Relay NDR dashboard](https://relay-ndr-production.up.railway.app/)** · [Railway project dashboard](https://railway.com/project/5f37b67f-a780-493e-ad0a-a45aa9aba5cb) (project access required)

The demo uses synthetic shipments. Sign in with your operator token.

FastAPI, SQLite and a browser chat. A local character-trigram nearest-neighbour model handles paraphrases. Deterministic rules extract delivery details, enforce confirmation and control TMS writes. No LLM or external AI credentials required. See [discovery](docs/discovery.md).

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

Open http://127.0.0.1:8000 and sign in with the printed token. Select a shipment and open **Customer chat**. Try “kal shaam” or another eligible day, then “haan”. Verify the timeline and metrics. Test **Take over** on an open chat and send a desk reply. Use a fresh DATABASE path for a new demo. Without a TMS key, five synthetic shipments use simulated writes. Demo PIN 999999 is unserved.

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
python -m unittest -v
python evaluate.py /path/to/sample_conversations.jsonl
```

Use the extracted v1.1 pilot pack. Offline replay fixes Monday 21 December 2026, stubs PIN availability and checks structured fields, action, one-reminder handoff and safety branches. Result during development was 300/300 on these same examples. This measures regression coverage only. The separate test suite exercises retries, lost responses, negative confirmation, unserviceable PIN, takeover, opt-out, date range and pagination. Live sandbox smoke checks observed REATTEMPT_SCHEDULED once after duplicate confirmation, ADDRESS_UPDATED, PAYMENT_LINK_SENT, RTO_CONFIRMED and CUSTOMER_OPTED_OUT.

## Deploy a pilot

Build with `docker build -t relay .` and run on an always-on host with HTTPS, a writable volume at /data owned by desk, one process and the environment above. Set DATABASE=/data/desk.db in the container. PORT defaults to 8000. Use a private OPS_TOKEN. Keep access and request-body logging off at the proxy. Apply ingress limits to eval and chat. Do not deploy this polling worker as an ephemeral function. The included Dockerfile needs a build check on the target host.

The worker scans every open page, waits 120 seconds and repeats. The per-key limit is 30 requests in a rolling minute within one process. REMINDER_SECONDS defaults to 1800 for both waits. INR_PER_MESSAGE defaults to an illustrative ₹0.50 per outbound message. Cost excludes labour and hosting. Rescued percentage counts accepted address, prepaid and re-attempt writes divided by chats started. Resolved includes returns. Contacted means an opening message was created in web chat.

## Pilot limits

Distribute the private customer link manually in this demo. Anyone with the link can access that conversation. No outbound WhatsApp or voice provider is connected. Treat SQLite as sensitive storage because it contains chat and address details. Use encrypted storage and a retention policy before handling real data. The desk has one shared token. Production needs individual accounts, audit controls, cross-shipment consent management and stronger free-text moderation. Language and address parsing are limited, especially with mixed scripts and nonstandard formats. Corrections use the existing city. Per-brand policies are future work.
