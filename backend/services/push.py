"""Web Push: reminder notifications when Saathi isn't open (phone or desktop).

Standard Web Push with VAPID (free, no account): the browser gives us a subscription, and we send an encrypted
message through the browser maker's push service (Google, Mozilla, Apple). The keys are made on first use and
kept in the local database (never in git).

Important: the server has to be running to send a notification. On your own PC that's whenever run.ps1 is
running; on Cloud Run with min instances 0, nothing runs while the app is idle (see docs/deployment.md).
Needs the optional `pywebpush` package; without it the feature reports itself as unavailable.
"""
from __future__ import annotations

import base64
import json
import logging

from backend import storage
from backend.core.config import settings
from backend.tools.builtin import now_local

log = logging.getLogger("push")


def available() -> bool:
    try:
        import pywebpush  # noqa: F401
        return True
    except ImportError:
        return False


def _keys() -> tuple[str, str]:
    """(private key PEM, public key for the browser: base64url uncompressed point). Made once, kept in the DB."""
    pem, pub = storage.db.kv_get("vapid_private_pem"), storage.db.kv_get("vapid_public_b64")
    if pem and pub:
        return pem, pub
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid

    v = Vapid()
    v.generate_keys()
    pem = v.private_pem().decode()
    raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    pub = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    storage.db.kv_set("vapid_private_pem", pem)
    storage.db.kv_set("vapid_public_b64", pub)
    log.info("created web push keys")
    return pem, pub


def public_key() -> str:
    return _keys()[1]


def subscribe(sub: dict) -> None:
    keys = sub.get("keys") or {}
    endpoint = str(sub.get("endpoint") or "")
    if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("invalid push subscription")
    storage.db.add_push_sub(endpoint, keys["p256dh"], keys["auth"], now_local())


def has_subscribers() -> bool:
    return available() and bool(storage.db.push_subs())


def send(payload: dict, ttl: int = 3600) -> dict:
    """Send to every subscribed device (blocking: call via asyncio.to_thread). Drops expired subscriptions."""
    from py_vapid import Vapid
    from pywebpush import WebPushException, webpush

    pem, _ = _keys()
    vapid = Vapid.from_pem(pem.encode())
    sent = dropped = failed = 0
    for s in storage.db.push_subs():
        info = {"endpoint": s["endpoint"], "keys": {"p256dh": s["p256dh"], "auth": s["auth"]}}
        try:
            webpush(info, json.dumps(payload), vapid_private_key=vapid,
                    vapid_claims={"sub": settings.vapid_subject}, ttl=ttl, timeout=10)
            sent += 1
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):            # the browser unsubscribed or the subscription expired
                storage.db.delete_push_sub(s["endpoint"])
                dropped += 1
            else:
                failed += 1
                log.warning("push failed (%s): %s", code, str(e)[:200])
        except Exception as e:  # noqa: BLE001
            failed += 1
            log.warning("push failed: %s", str(e)[:200])
    return {"sent": sent, "dropped": dropped, "failed": failed}


def reminder_payload(r: dict) -> dict:
    return {"kind": "reminder", "title": "⏰ Reminder", "body": r["text"], "id": r["id"], "text": r["text"],
            "tag": f"reminder-{r['id']}"}
