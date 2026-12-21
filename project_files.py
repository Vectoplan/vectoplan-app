"""VECTOPLAN project file client. Edit project_files/client.py and run scripts/sync_project_files.py."""
from hashlib import sha256
from http.client import HTTPConnection, HTTPSConnection
import json
import os
from urllib.parse import urlsplit
from uuid import uuid4

from flask import current_app, request


def credentials():
    """Forward only the current request's project credential. Never persist credentials."""
    ticket = request.headers.get("X-Vectoplan-Filecloud-Access")
    if ticket:
        return {"X-Vectoplan-Filecloud-Access": ticket}
    # Internal clients can use Authorization for the service itself. Only a separate
    # user session or a Filecloud grant may authorize delivery in that case.
    service_call = (request.headers.get("X-Service-API-Key") or request.headers.get("X-Service-ID")
                    or request.headers.get("X-Converter-Api-Key") or current_app.config.get("REQUIRE_INTERNAL_AUTH")
                    or current_app.config.get("REQUIRE_API_KEY"))
    if not service_call:
        for name in ("Authorization", "X-Vectoplan-API-Key", "X-API-Key"):
            if request.headers.get(name):
                return {name: request.headers[name]}
    session_name = os.getenv("VECTOPLAN_AUTH_SESSION_COOKIE_NAME", "jany_auth_session")
    names = (session_name, os.getenv("VECTOPLAN_AUTH_CLIENT_IDENTITY_COOKIE_NAME", "jany_client_identity"))
    if request.cookies.get(session_name):
        return {"Cookie": "; ".join(f"{n}={request.cookies[n]}" for n in names if request.cookies.get(n))}
    return {}


def project_id():
    return request.headers.get("X-Vectoplan-Project-Id", "").strip()


def document(kind, object_id, name, content, sequence=None):
    if not isinstance(content, bytes):
        content = json.dumps(content, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode()
    return dict(kind=kind, object=str(object_id), name=name, content=content, sequence=sequence)


def deliver(project, documents):
    """Send an ordered batch. Each result must be acknowledged independently."""
    headers = credentials()
    if not headers or not project or (project_id() and project_id() != project):
        return [{"error": "project_access_required"} for _ in documents]
    if not documents:
        return []
    target = urlsplit(current_app.config.get("VECTOPLAN_FILECLOUD_INTERNAL_URL") or
                      os.getenv("VECTOPLAN_FILECLOUD_INTERNAL_URL", "http://vectoplan-filecloud:5000"))
    if not target.hostname or target.scheme not in ("http", "https") or target.username:
        return [{"error": "filecloud_not_configured"} for _ in documents]
    metadata = [{**{k: v for k, v in d.items() if k != "content"},
                 "sha256": sha256(d["content"]).hexdigest()} for d in documents]
    boundary = uuid4().hex
    parts = []
    for field, value in (("producer", PRODUCER.encode()), ("documents", json.dumps(metadata).encode())):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n'.encode() + value + b"\r\n")
    for index, doc in enumerate(documents):
        parts.extend((f'--{boundary}\r\nContent-Disposition: form-data; name="{index}"; filename="data"\r\n'
                      'Content-Type: application/octet-stream\r\n\r\n'.encode(), doc["content"], b"\r\n"))
    parts.append(f"--{boundary}--\r\n".encode())
    headers.update({"X-Vectoplan-Project-ID": project, "X-Vectoplan-Publication": "1",
                    "Content-Type": "multipart/form-data; boundary=" + boundary})
    connection = (HTTPSConnection if target.scheme == "https" else HTTPConnection)(target.hostname, target.port, timeout=6)
    try:
        # No redirects or user-provided destination URLs.
        connection.request("POST", target.path.rstrip("/") + "/api/v1/project-files", b"".join(parts), headers)
        response = connection.getresponse()
        payload = json.loads(response.read(131072))
        results = payload.get("results") if isinstance(payload, dict) else None
        if isinstance(results, list) and len(results) == len(documents) and all(isinstance(d, dict) for d in results):
            return results
        error = payload.get("error", "delivery_failed") if isinstance(payload, dict) else "delivery_failed"
    except Exception as exc:
        current_app.logger.warning("Filecloud delivery failed (%s)", type(exc).__name__)
        error = "filecloud_unavailable"
    finally:
        connection.close()
    return [{"error": error} for _ in documents]


def publish_response(response, kind, object_id, filename, content, *, project=None):
    """For explicit saves/exports only. Keep the primary result available on failure."""
    project = project or project_id()
    if project and credentials() and request.method in ("POST", "PUT", "PATCH") and 200 <= response.status_code < 300:
        try:
            result = deliver(project, [document(kind, object_id, filename, content)])[0]
            response.headers["X-Vectoplan-Filecloud"] = result.get("status") or result.get("error", "delivery_failed")
        except Exception as exc:
            current_app.logger.warning("Filecloud handoff failed (%s)", type(exc).__name__)
            response.headers["X-Vectoplan-Filecloud"] = "delivery_failed"
    return response


PRODUCER = "vectoplan-app"
