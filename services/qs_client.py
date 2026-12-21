"""Relay a single authorized project operation. Keep project identity out of browser payloads."""
from hashlib import sha256
import os

from flask import Response
from itsdangerous import URLSafeTimedSerializer
import requests


def call(project, *, actor, edit, manage, grant, body):
    secret = os.environ.get("VECTOPLAN_QS_GATEWAY", "")
    if len(secret) < 32 or (not grant and body):
        raise RuntimeError("QS access unavailable")
    signed = URLSafeTimedSerializer(secret, salt="vp-qs-v1").dumps(dict(
        project=project.public_id, name=project.name, actor=actor, edit=edit, manage=manage,
        page=grant is None, digest=sha256(body).hexdigest()))
    headers = {"Content-Type":"application/json", "X-Project-QS":signed}
    if grant:
        headers["X-Vectoplan-Filecloud-Access"] = grant
    base = os.environ.get("VECTOPLAN_QS_INTERNAL_URL", "http://vectoplan-qs:5000")
    result = requests.post(base.rstrip("/") + "/workspace", data=body, headers=headers,
                           timeout=(3, 55), allow_redirects=False)
    if result.is_redirect:
        raise RuntimeError("Unexpected redirect")
    response = Response(result.content, result.status_code, content_type=result.headers.get("Content-Type"))
    response.headers.update({"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
                             "Referrer-Policy":"no-referrer",
                             "Content-Security-Policy":"default-src 'self'; style-src 'unsafe-inline'; "
                             "script-src 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"})
    return response
