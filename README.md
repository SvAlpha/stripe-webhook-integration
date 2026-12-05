# Stripe-compatible payment webhook

This standard-library-only Python service verifies Stripe-style webhook signatures and forwards only paid `checkout.session.completed` events to the local logging API. It listens on `127.0.0.1:8000`; the supplied logger listens on `127.0.0.1:8001`.

## Prerequisites

- Python 3.10 or later
- No third-party Python packages

## Local setup

Run the services from `INPUT_FILES/starter`. Generate a local secret once with `python -c "import secrets; print(secrets.token_hex(32))"` and keep it available only for the local test. Set that same value in each terminal that runs a service or fixture sender. Do not copy it into source files, this README, or Postman.

### Windows PowerShell

In the logger terminal:

```powershell
cd INPUT_FILES\starter
$env:STRIPE_WEBHOOK_SECRET = '<paste the locally generated value>'
$env:LOG_ENDPOINT = 'http://127.0.0.1:8001/internal/payment-log'
python logger.py
```

In a second terminal, set `$env:STRIPE_WEBHOOK_SECRET` to the same locally generated value and start the webhook:

```powershell
cd INPUT_FILES\starter
$env:STRIPE_WEBHOOK_SECRET = '<same local value>'
$env:LOG_ENDPOINT = 'http://127.0.0.1:8001/internal/payment-log'
python webhook.py
```

In a third terminal, set the same two environment variables and send the paid local fixture:

```powershell
cd INPUT_FILES\starter
$env:STRIPE_WEBHOOK_SECRET = '<same local value>'
$env:LOG_ENDPOINT = 'http://127.0.0.1:8001/internal/payment-log'
python send_fixture.py ..\fixtures\checkout_completed.json --mode valid
```

### Bash

In the first terminal, set the locally generated value and start the logger:

```bash
cd INPUT_FILES/starter
export STRIPE_WEBHOOK_SECRET='<paste the locally generated value>'
export LOG_ENDPOINT=http://127.0.0.1:8001/internal/payment-log
python logger.py
```

Set `STRIPE_WEBHOOK_SECRET` to that same local value in the other two terminals. Start the webhook in one:

```bash
cd INPUT_FILES/starter
export STRIPE_WEBHOOK_SECRET='<same local value>'
export LOG_ENDPOINT=http://127.0.0.1:8001/internal/payment-log
python webhook.py
```

Then send the fixture in the third:

```bash
cd INPUT_FILES/starter
export STRIPE_WEBHOOK_SECRET='<same local value>'
export LOG_ENDPOINT=http://127.0.0.1:8001/internal/payment-log
python send_fixture.py ../fixtures/checkout_completed.json --mode valid
```

The health checks are `http://127.0.0.1:8000/health` and `http://127.0.0.1:8001/health`. `WEBHOOK_PORT` and `LOGGER_PORT` can optionally override their respective ports.

## Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `STRIPE_WEBHOOK_SECRET` | Yes | Locally generated webhook signing secret; never commit or log it. |
| `LOG_ENDPOINT` | Yes | Internal API URL; local example `http://127.0.0.1:8001/internal/payment-log`. |
| `WEBHOOK_PORT` | No | Webhook listen port; defaults to `8000`. |
| `LOGGER_PORT` | No | Logger listen port; defaults to `8001`. |

## Testing

The required sender supports `valid`, `invalid`, `stale`, and `missing` signature modes:

```powershell
python send_fixture.py ..\fixtures\checkout_completed.json --mode invalid
```

Run the nine-case matrix documented in [Technical_Summary.md](./Technical_Summary.md), starting with an empty `received.jsonl`. Confirm that only the valid paid event adds a line and that the line contains exactly the seven contract fields. The malformed-field case uses a temporary copy of a fixture; do not modify the supplied fixtures.

`Payment_Log.postman_collection.json` is a generated Postman v2.1 collection containing the contract payload and local logging URL. The `postman` command was not found; no Postman GUI session was performed. The local HTTP request verification is separate from GUI verification. To verify/export manually:

1. Import the JSON collection into Postman.
2. Open **POST Internal Payment Log** and confirm the URL is `http://127.0.0.1:8001/internal/payment-log` and the body is the seven-field successful mapped payload.
3. Ensure the supplied logger is running, click **Send**, and confirm HTTP 200.
4. Select the collection's **… > Export**, choose **Collection v2.1**, and save as `Payment_Log.postman_collection.json`. Do not add signing secrets or real customer/payment data.

The generated collection and local HTTP request verification are not evidence of a Postman GUI verification.

## Security considerations

- Signatures are checked against the exact raw request body before JSON parsing, using HMAC-SHA256, constant-time comparison, all supplied `v1` candidates, and a 300-second timestamp window.
- Request bodies are capped at 1 MiB. Malformed headers, signatures, JSON, or required paid-event fields are rejected without logging body contents.
- Only the seven contract fields are forwarded. The amount remains in minor units; full event objects, card data, and signing secrets are never sent to the logger.
- Downstream requests use a five-second timeout. The development services bind to loopback; use an appropriately secured deployment and transport for any non-local endpoint.
- Fixtures use example.com data and must remain the only test payment data for this assignment.
