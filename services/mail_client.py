"""Same-origin project gateway. The browser never holds service or Filecloud grants."""
from hashlib import sha256
import os

from flask import Response, current_app
from itsdangerous import URLSafeTimedSerializer
import requests


def organization(project):
    owner = str(project.auth_account_id or "").strip()
    key = "account:" + owner if owner else "user:" + str(project.auth_owner_user_id or project.owner_user_id)
    return sha256(key.encode()).hexdigest()


def call(project, operation, *, body=b"", grant=None, **claims):
    secret = os.environ.get("VECTOPLAN_MAIL_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("Mail service not configured")
    if operation != "demo-page":
        claims.update(project=project.public_id, name=project.name, org=organization(project))
    signed = URLSafeTimedSerializer(secret, salt="vectoplan-mail-v1").dumps(dict(
        operation=operation, digest=sha256(body).hexdigest(), **claims))
    headers = {"Content-Type":"application/json", "X-Project-Mail":signed}
    if grant:
        headers["X-Vectoplan-Filecloud-Access"] = grant
    base = os.environ.get("VECTOPLAN_MAIL_INTERNAL_URL", "http://vectoplan-mail:5000")
    result = requests.post(base.rstrip("/") + "/workspace", data=body, headers=headers,
                           timeout=(2, 4 if operation == "provision" else 45), allow_redirects=False)
    if result.is_redirect:
        raise RuntimeError("unexpected redirect")
    response = Response(result.content, result.status_code, content_type=result.headers.get("Content-Type"))
    for name in ("Content-Disposition", "Content-Security-Policy"):
        if name in result.headers:
            response.headers[name] = result.headers[name]
    response.headers.update({"Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff",
                             "Referrer-Policy":"no-referrer"})
    return response


def reserve(project):
    if not os.environ.get("VECTOPLAN_MAIL_SECRET") or project.is_demo:
        return False
    try:
        if call(project, "provision").status_code == 200:
            return True
    except (RuntimeError, requests.RequestException):
        pass
    current_app.logger.warning("Mailbox reservation deferred until next mail access")
    return False
