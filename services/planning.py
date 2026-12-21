"""Project-bound planning gateway. The browser never supplies a service URL or a project grant."""
from base64 import b64decode
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from urllib.parse import quote

from flask import Response, current_app, jsonify
import requests
from sqlalchemy.exc import IntegrityError

from models.planning import PlanningInput, db

ENERGY_ASSESSMENT = "energy-assessment/v1"
ENERGY_PICTURES = {"house", "wall", "roof", "window", "floor", "heat", "future", "certificate"}


def valid_energy_pictures(pictures):
    """Bound each JPEG separately. Photos are part of the versioned project input."""
    if not isinstance(pictures, dict) or not pictures.keys() <= ENERGY_PICTURES:
        return False
    for value in pictures.values():
        if not isinstance(value, str) or not 4 <= len(value) <= 192000:
            return False
        try:
            raw = b64decode(value, validate=True)
        except ValueError:
            return False
        if not (raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9")):
            return False
    return True



WORKSPACES = {
    "statik": "structural_calculation",
    "energie": "energy_calculation",
    "schall": "sound_protection_calculation",
}
ENDPOINTS = {
    "schall": ("VECTOPLAN_SCHALL_INTERNAL_URL", "http://vectoplan-schall:5000/api/v1/schall"),
    "statik": ("VECTOPLAN_STATIK_INTERNAL_URL", "http://vectoplan-statik:5000/api/v1/statik"),
    "energie": ("VECTOPLAN_ENERGIE_INTERNAL_URL", "http://vectoplan-energie:5000/api/v1/energie"),
}


def conflict():
    return jsonify(message="Stand hat sich geändert. Modell und Fachwerte erneut laden."), 409


def thermal_catalog():
    url = current_app.config.get("VECTOPLAN_LIBRARY_INTERNAL_URL", "").rstrip("/")
    if not url or current_app.testing:
        return None
    try:
        response = requests.get(url + "/api/v1/vplib/definitions/thermal-materials",
                                timeout=(1, 3), allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict) and data.get("schema") == "vplib.thermal.v1":
            return data
    except (requests.RequestException, ValueError):
        current_app.logger.warning("Library-Materialdaten nicht verfügbar.")
    return None


def current_revision(project):
    base = current_app.config["VECTOPLAN_CORE_INTERNAL_URL"].rstrip("/")
    ref = quote(project.public_id, safe="")
    response = requests.get(f"{base}/api/v1/projects/by-app/{ref}/quantities?revision=1",
                            headers={"X-Service-API-Key": current_app.config["VECTOPLAN_APP_CORE_SERVICE_API_KEY"]},
                            timeout=(3, 10), allow_redirects=False)
    response.raise_for_status()
    data = response.json()
    if data.get("project") != project.public_id or type(data.get("revision")) is not int or not data.get("etag"):
        raise ValueError("Modellversion nicht verfügbar.")
    return str(data["revision"]) + "|" + data["etag"]


def check_outline(value):
    if not isinstance(value, list) or len(value) > 950:
        raise ValueError("Grundriss ungültig.")
    total = 0
    for selected, path in value:
        if selected not in (0, 1) or not isinstance(path, list) or len(path) < 2:
            raise ValueError("Kontur ungültig.")
        total += len(path)
        for x, y in path:
            if type(x) is not int or type(y) is not int or max(abs(x), abs(y)) > 10**12:
                raise ValueError("Planpunkt ungültig.")
    if total > 1801:
        raise ValueError("Plan zu groß.")
    return value


def store(query, key, version, actor, model, fields, outline):
    values = dict(version=version + 1, actor=actor, model=model, payload=fields, outline=outline,
                  changed=datetime.now(timezone.utc))
    try:
        if version == 0:
            db.session.add(PlanningInput(**key, **values))
        elif query.filter_by(version=version).update(values, synchronize_session=False) != 1:
            db.session.rollback()
            return conflict()
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return conflict()
    return jsonify(version=version + 1)


def handle(project, actor, editable, discipline, operation, data, grant=None):
    query = PlanningInput.query.filter_by(project_id=project.id, discipline=discipline)
    if operation == "revision":
        if discipline=="schall":
            from services.acoustic_book import catalog, latest, structural_version
            saved=latest(project)
            return jsonify(model=current_revision(project), version=saved.version if saved else 0,
                           catalog=(catalog() or {}).get("fingerprint"),structuralVersion=structural_version(project))
        return jsonify(model=current_revision(project))
    if operation == "open":
        from services.structural_book import working_copy
        from services.acoustic_book import state as acoustic_state, snapshot, frozen
        cached = snapshot(project) if discipline == "schall" else None
        try:
            opened_model = current_revision(project)
        except (requests.RequestException, ValueError, RuntimeError):
            if not cached:
                raise
            opened_model = None
        address = None
        if discipline == "energie":
            street = " ".join(filter(None, (project.street, project.house_number)))
            city = " ".join(filter(None, (project.postal_code, project.city)))
            address = (project.address_text or ", ".join(filter(None, (street, city))))[:120]
        return jsonify(project=project.public_id, name=project.name, edit=editable and bool(opened_model), model=opened_model,
                       acousticResult=cached, frozen=frozen(project) if discipline=="schall" else None,
                       region=project.region if discipline == "schall" else None,
                       draftKey=sha256(f"{project.public_id}|{actor}".encode()).hexdigest()
                       if discipline in ("energie","statik") and editable else None,
                       address=address, thermalCatalog=thermal_catalog() if discipline == "energie" else None,
                       book=working_copy(project,actor,editable) if discipline=="statik" else acoustic_state(project) if discipline=="schall" else None,
                       inputs=[dict(element=row.element, model=row.model, version=row.version,
                                    fields=row.payload) for row in query])
    if discipline == "schall" and operation in {"acoustics","bookread","booksave","bookpdf"}:
        from services.acoustic_book import handle as acoustic_book
        return acoustic_book(project, actor, editable, operation, data, grant)
    if discipline == "schall" and operation != "save":
        return jsonify(message="Unbekannte Schallaktion."), 404
    if discipline=="statik" and operation in {"structure","bookread","booksave","bookpdf","bookprogress","bookdraft"}:
        from services.structural_book import handle as book
        return book(project,actor,editable,operation,data,grant)
    if operation not in {"calculate", "save", "pdf", "saf", "dossier"}:
        return jsonify(message="Aktion unbekannt."), 404
    if operation in {"save", "pdf", "saf", "dossier"} and not editable:
        return jsonify(message="Nur Lesezugriff."), 403
    assessment = discipline == "energie" and data.get("element") == ENERGY_ASSESSMENT
    energy_pdf = assessment and operation == "pdf"
    if operation in {"pdf", "saf", "dossier"} and (not grant or (discipline != "statik" and not energy_pdf)):
        return jsonify(message="Keine Berechtigung zur Projektablage."), 403
    element, model, fields = (data.get(key) for key in ("element", "model", "fields"))
    version = data.get("version")
    if assessment and isinstance(fields, dict) and not valid_energy_pictures(fields.get("reportPhotos", {})):
        return jsonify(message="Ungültiges Foto in den Energieunterlagen."), 422
    if "modelViews" in data and not (assessment and operation in {"calculate", "pdf"}
                                     and isinstance(fields, dict)
                                     and (fields.get("documentPreview") if operation == "calculate" else data.get("document"))
                                     in ("certificate", "isfp") and valid_energy_pictures(data["modelViews"])):
        return jsonify(message="Ungültige Modellbilder."), 422
    if assessment and isinstance(fields, dict) and "thermalModel" in fields:
        snapshot = fields["thermalModel"]
        if (not isinstance(snapshot, dict) or snapshot.get("model") != model
                or not isinstance(snapshot.get("parts"), list) or len(snapshot["parts"]) > 160
                or len(json.dumps(snapshot, ensure_ascii=False)) > 262144):
            return jsonify(message="Bauteilliste und Modellstand prüfen."), 422
    if (not isinstance(element, str) or not 1 <= len(element) <= 512 or not isinstance(model, str)
            or not 1 <= len(model) <= 256 or type(version) is not int or not 0 <= version < 2147483647
            or not isinstance(fields, dict) or not 1 <= len(fields) <= (420 if assessment else 45)
            or (assessment and fields.get("mode") not in ("existing", "new"))
            or any(not isinstance(value, (str, int, float)) or len(str(value)) > 240
                   for k, value in fields.items() if not (assessment and k in {"thermalModel", "reportPhotos"}))
            or len(json.dumps({k: v for k, v in fields.items() if k != "thermalModel" and not (assessment and k == "reportPhotos")}, allow_nan=False)) > (40960 if assessment else 8192)):
        return jsonify(message="Ungültige Positionsdaten."), 422
    if model != current_revision(project):
        return conflict()
    row = query.filter_by(element=element)
    if operation == "save":
        if discipline == "energie":
            # A response may be lost after commit. Only acknowledge the same actor's identical retry.
            previous = row.filter_by(version=version + 1, actor=actor, model=model).first()
            if previous and previous.payload == fields:
                return jsonify(version=previous.version)
        key = dict(project_id=project.id, discipline=discipline, element=element)
        outline = check_outline(data.get("plan", [])) if discipline == "statik" else None
        return store(row, key, version, actor, model, fields, outline)
    if operation == "calculate" and assessment and not version and row.first() is not None:
        return conflict()
    if operation == "calculate" and version and row.filter_by(version=version).first() is None:
        return conflict()
    if discipline not in ENDPOINTS:
        return jsonify(message="Kein Rechendienst hinterlegt."), 404
    env, default = ENDPOINTS[discipline]
    target = os.environ.get(env) or default
    headers = {"X-Vectoplan-Project-Id": project.public_id}
    if grant:
        headers["X-Vectoplan-Filecloud-Access"] = grant
    # Position identity is independent of name, model revision and calculation result.
    body = dict(project=project.public_id, name=project.name, model=model,
                position=sha256(element.encode()).hexdigest()[:20], fields=fields)
    if assessment:
        body["assessment"] = ENERGY_ASSESSMENT
        if "modelViews" in data:
            body["modelViews"] = data["modelViews"]
        if energy_pdf:
            body.update(document=data.get("document"), state=data.get("state"))
    if operation in {"pdf", "saf", "dossier"}:
        saved = row.one_or_none()
        if not saved or saved.version != version or saved.model != model or fields != saved.payload:
            return conflict()
        body.update(fields=saved.payload, plan=saved.outline or [], version=saved.version)
        if operation == "dossier":
            positions = query.filter_by(model=model).all()
            selected = [r for r in positions if r.payload.get("confirmed") == "yes"]
            if not 1 <= len(selected) <= 24:
                return jsonify(message="Gesamtbericht benötigt 1 bis 24 bestätigte Positionen."), 422
            if data.get("versions") != {r.element: r.version for r in selected}:
                return conflict()
            body["positions"] = [dict(position=sha256(r.element.encode()).hexdigest()[:20],
                                       version=r.version, fields=r.payload, plan=r.outline or []) for r in selected]
    response = requests.post(f"{target.rstrip('/')}/planning/{operation}", json=body,
                             headers=headers, timeout=(3, 50), allow_redirects=False)
    kind = {"calculate":"application/json", "pdf":"application/pdf", "dossier":"application/pdf",
            "saf":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[operation]
    mime = response.headers.get("Content-Type","").split(";")[0]
    if response.status_code == 422 and mime == "application/json":
        return jsonify(message=response.json().get("message") or "Eingaben prüfen."), 422
    if response.status_code != 200 or mime != kind:
        return jsonify(message="Fachdienst hat kein gültiges Ergebnis geliefert."), 502
    result = Response(response.content, mimetype=kind)
    if grant:
        result.headers["X-Vectoplan-Filecloud"] = response.headers.get("X-Vectoplan-Filecloud", "unconfirmed")
    result.headers["Cache-Control"] = "private, no-store"
    return result
