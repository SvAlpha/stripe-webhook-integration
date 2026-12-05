import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY_SIZE = 1024 * 1024
SIGNATURE_TOLERANCE_SECONDS = 300
DOWNSTREAM_TIMEOUT_SECONDS = 5


class InvalidSignature(ValueError):
    pass


class DownstreamError(Exception):
    pass


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


def verify_signature(raw_body, signature_header, secret):
    """Verify a Stripe-style timestamped HMAC against the unmodified body."""
    if not isinstance(raw_body, bytes) or not isinstance(secret, (str, bytes)):
        raise InvalidSignature
    if isinstance(secret, str):
        secret = secret.encode("utf-8")
    if not secret or not isinstance(signature_header, str) or len(signature_header) > 8192:
        raise InvalidSignature

    timestamp = None
    signatures = []
    for component in signature_header.split(","):
        parts = component.strip().split("=")
        if len(parts) != 2:
            raise InvalidSignature
        key, value = parts
        if not key or not value or not re.fullmatch(r"[A-Za-z0-9_]+", key):
            raise InvalidSignature
        if any(not char.isascii() or char.isspace() for char in value):
            raise InvalidSignature
        if key == "t":
            if timestamp is not None or not re.fullmatch(r"[0-9]{1,12}", value):
                raise InvalidSignature
            timestamp = int(value)
        elif key == "v1":
            if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
                raise InvalidSignature
            signatures.append(value.lower())

    if timestamp is None or not signatures:
        raise InvalidSignature
    if abs(time.time() - timestamp) > SIGNATURE_TOLERANCE_SECONDS:
        raise InvalidSignature

    signed_payload = str(timestamp).encode("ascii") + b"." + raw_body
    expected = hmac.new(secret, signed_payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise InvalidSignature
    return True


def map_payment(event):
    """Return the seven-field contract payload, or None for ignored events."""
    if not isinstance(event, dict):
        raise ValueError("invalid event")
    if event.get("type") != "checkout.session.completed":
        return None

    data = event.get("data")
    session = data.get("object") if isinstance(data, dict) else None
    if not isinstance(session, dict):
        raise ValueError("invalid checkout session")

    payment_status = session.get("payment_status")
    if not isinstance(payment_status, str):
        raise ValueError("invalid payment status")
    if payment_status != "paid":
        return None

    customer_details = session.get("customer_details")
    metadata = session.get("metadata")
    if not isinstance(customer_details, dict) or not isinstance(metadata, dict):
        raise ValueError("invalid checkout details")

    event_id = event.get("id")
    session_id = session.get("id")
    amount_total = session.get("amount_total")
    currency = session.get("currency")
    customer_email = customer_details.get("email")
    plan = metadata.get("plan")
    if not isinstance(event_id, str) or not event_id.strip():
        raise ValueError("invalid event id")
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("invalid session id")
    if type(amount_total) is not int or amount_total < 0:
        raise ValueError("invalid amount")
    if not isinstance(currency, str) or not re.fullmatch(r"[a-z]{3}", currency):
        raise ValueError("invalid currency")
    if not isinstance(customer_email, str) or not customer_email.strip():
        raise ValueError("invalid customer email")
    if not isinstance(plan, str) or not plan.strip():
        raise ValueError("invalid plan")

    return {
        "event_id": event_id,
        "session_id": session_id,
        "amount_total": amount_total,
        "currency": currency,
        "payment_status": payment_status,
        "customer_email": customer_email,
        "plan": plan,
    }


def forward_payment(payload, url):
    """Send only the mapped payment object to the configured logging API."""
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        opener = urllib.request.build_opener(_NoRedirectHandler())
        with opener.open(request, timeout=DOWNSTREAM_TIMEOUT_SECONDS) as response:
            if not 200 <= response.status < 300:
                raise DownstreamError
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        raise DownstreamError from error


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"status": "ok"})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/webhook":
            return self.reply(404, {"error": "not found"})
        if self.headers.get("Transfer-Encoding") is not None:
            return self.reply(400, {"error": "invalid request"})

        content_lengths = self.headers.get_all("Content-Length", [])
        if (
            len(content_lengths) != 1
            or not content_lengths[0].isascii()
            or not content_lengths[0].isdigit()
        ):
            return self.reply(400, {"error": "invalid request"})
        if len(content_lengths[0]) > len(str(MAX_BODY_SIZE)):
            return self.reply(413, {"error": "request body too large"})
        content_length = int(content_lengths[0])
        if content_length > MAX_BODY_SIZE:
            return self.reply(413, {"error": "request body too large"})

        raw_body = self.rfile.read(content_length)
        if len(raw_body) != content_length:
            return self.reply(400, {"error": "invalid request"})

        try:
            verify_signature(
                raw_body,
                self.headers.get("Stripe-Signature"),
                os.environ["STRIPE_WEBHOOK_SECRET"],
            )
        except InvalidSignature:
            return self.reply(400, {"error": "invalid signature"})

        try:
            event = json.loads(raw_body.decode("utf-8"))
            payload = map_payment(event)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return self.reply(400, {"error": "invalid event"})
        if payload is None:
            return self.reply(200, {"received": True})

        try:
            forward_payment(payload, os.environ["LOG_ENDPOINT"])
        except DownstreamError:
            return self.reply(502, {"error": "logging service unavailable"})
        return self.reply(200, {"received": True})


if __name__ == "__main__":
    if not os.environ.get("STRIPE_WEBHOOK_SECRET") or not os.environ.get("LOG_ENDPOINT"):
        raise SystemExit("Set STRIPE_WEBHOOK_SECRET and LOG_ENDPOINT before startup")
    ThreadingHTTPServer(
        ("127.0.0.1", int(os.getenv("WEBHOOK_PORT", "8000"))), Handler
    ).serve_forever()
