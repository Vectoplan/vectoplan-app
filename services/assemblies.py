"""Private Library API. Project identity comes exclusively from the checked App route."""
import hashlib
import os

import requests
from flask import current_app, jsonify


def library(project, edit, operation, data):
    write = operation == "assemblysave"
    if write and not edit:
        return jsonify(message="Keine Schreibberechtigung für dieses Projekt."), 403
    tenant = hashlib.sha256(("assemblies:" + project.public_id).encode()).hexdigest()
    url = (current_app.config.get("VECTOPLAN_LIBRARY_INTERNAL_URL")
           or os.environ.get("VECTOPLAN_LIBRARY_INTERNAL_URL", "")).rstrip("/")
    key = os.environ.get("VECTOPLAN_MODEL_KEY")
    if not url or not key:
        return jsonify(message="Library-Verbindung fehlt."), 503
    try:
        response = requests.request("PUT" if write else "GET",
            url + "/api/v1/vplib/definitions/assemblies/" + tenant, json=data if write else None,
            headers={"X-Service-API-Key": key}, timeout=(3, 12), allow_redirects=False)
        if response.status_code in (400, 409, 422):
            return jsonify(message=response.json()["message"]), response.status_code
        if response.status_code == 200:
            return jsonify(**response.json(), edit=edit)
    except (requests.RequestException, ValueError, KeyError):
        current_app.logger.warning("Library assemblies unavailable")
    return jsonify(message="Aufbauten derzeit nicht erreichbar."), 503
