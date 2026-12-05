# Technical Summary

## Architecture

`INPUT_FILES/starter/webhook.py` serves `/webhook` on loopback, checks the signature on bounded raw bytes before parsing, filters/marshals the event, and POSTs the mapped object to `LOG_ENDPOINT`. The supplied `logger.py` accepts that object at `/internal/payment-log` and appends valid entries to `received.jsonl`. Both services and the supplied signed fixture sender use only the Python standard library.

## Local Setup

Requires Python 3.10+ and no third-party packages. Set `STRIPE_WEBHOOK_SECRET` to the same locally generated test value in each terminal, and set `LOG_ENDPOINT` to `http://127.0.0.1:8001/internal/payment-log`.

From `INPUT_FILES/starter`, set the environment in each terminal and start the supplied logger in one terminal and the webhook in another (replace the placeholder with your local test secret):

```powershell
# Terminal 1
$env:STRIPE_WEBHOOK_SECRET = '<local test secret>'
$env:LOG_ENDPOINT = 'http://127.0.0.1:8001/internal/payment-log'
python logger.py

# Terminal 2
$env:STRIPE_WEBHOOK_SECRET = '<same local test secret>'
$env:LOG_ENDPOINT = 'http://127.0.0.1:8001/internal/payment-log'
python webhook.py
```

In a third terminal with the same environment variables, send the signed local fixture:

```powershell
$env:STRIPE_WEBHOOK_SECRET = '<same local test secret>'
$env:LOG_ENDPOINT = 'http://127.0.0.1:8001/internal/payment-log'
python send_fixture.py ..\fixtures\checkout_completed.json --mode valid
```

Check `http://127.0.0.1:8000/health` for the webhook and `http://127.0.0.1:8001/health` for the logger. Do not commit the local signing secret.

## Field mapping

Only a paid `checkout.session.completed` event is forwarded:

| Logging field | Event source | Validation |
| --- | --- | --- |
| `event_id` | `event.id` | Non-empty string |
| `session_id` | `event.data.object.id` | Non-empty string |
| `amount_total` | `event.data.object.amount_total` | Non-negative integer in minor currency units; never divided |
| `currency` | `event.data.object.currency` | Three lowercase letters |
| `payment_status` | `event.data.object.payment_status` | Exactly `paid` |
| `customer_email` | `event.data.object.customer_details.email` | Non-empty string |
| `plan` | `event.data.object.metadata.plan` | Non-empty string |

Other event types and unpaid sessions receive HTTP 200 without forwarding. Invalid signatures, malformed JSON, and invalid/missing fields on a paid event receive HTTP 400. Oversized bodies receive HTTP 413. Downstream errors/timeouts receive HTTP 502.

## Signature and error handling

The handler requires a `Stripe-Signature` timestamp and at least one well-formed `v1` signature. It computes HMAC-SHA256 over `timestamp + "." + raw_body`, compares candidates with `hmac.compare_digest`, and accepts only timestamps within 300 seconds of the local clock. The body limit is 1 MiB. The signing secret and raw payload are not logged. The logging API receives only the seven mapped values, with a five-second request timeout.

## Observed local test results

Observed by running `send_fixture.py` against the local services with a freshly generated local secret:

| # | Case | Expected status | Actual status | Logger line-count change | Result |
| --- | --- | ---: | ---: | ---: | --- |
| 1 | Paid completion, valid signature | 200 | 200 | +1 | Pass |
| 2 | Invalid signature | 400 | 400 | 0 | Pass |
| 3 | Stale signature | 400 | 400 | 0 | Pass |
| 4 | Missing signature | 400 | 400 | 0 | Pass |
| 5 | Malformed JSON, valid signature | 400 | 400 | 0 | Pass |
| 6 | Ignored event type, valid signature | 200 | 200 | 0 | Pass |
| 7 | Unpaid checkout, valid signature | 200 | 200 | 0 | Pass |
| 8 | Logger stopped, paid completion | 502 or 503 | 502 | 0 | Pass |
| 9 | Paid completion missing `amount_total` | 400 | 400 | 0 | Pass |

An additional direct POST to the logger returned HTTP 200 with `{"accepted": true, "event_id": "evt_zenith_001"}`. This request added one extra log line after the nine-case matrix. The actual forwarded JSON had exactly seven fields and preserved `amount_total` as `4900`.

Additional edge checks passed: a valid second `v1` among multiple signatures returned 200 and added one expected line; a malformed signature header returned 400 with no added line; and a raw body above 1 MiB returned 413 with no added line.

Expected successful mapped payload (verified against the actual logger entry after testing):

```json
{
  "event_id": "evt_zenith_001",
  "session_id": "cs_test_zenith_001",
  "amount_total": 4900,
  "currency": "usd",
  "payment_status": "paid",
  "customer_email": "billing@example.com",
  "plan": "starter_monthly"
}
```
## Postman Verification

The Postman collection was imported into the Postman application and manually tested against the local logging endpoint.

- Request method: POST
- Endpoint: http://127.0.0.1:8001/internal/payment-log
- Content-Type: application/json
- Observed HTTP status: 200 OK
- Response: `{"accepted": true, "event_id": "evt_zenith_001"}`
- Result: Pass

The verified collection was exported in Postman v2.1 format as `Payment_Log.postman_collection.json`.

All nine mandatory local fixture tests and the manual Postman verification have been completed successfully. No known local implementation or testing issues remain.
