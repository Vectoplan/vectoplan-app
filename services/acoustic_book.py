"""Project-scoped and revision-checked bridge to the internal acoustic solver."""
from datetime import datetime, timezone
import json
import os
import time
from urllib.parse import quote

import requests
from flask import Response, current_app, jsonify
from sqlalchemy.exc import IntegrityError

import gzip
from models.planning import AcousticBook, AcousticResult, db

ENGINE = "schall-2.10"
_catalog_cache = None


def catalog():
    """Only the internal Library supplies parameters. Never accept them from the client."""
    global _catalog_cache
    url = (current_app.config.get("VECTOPLAN_LIBRARY_INTERNAL_URL")
           or os.environ.get("VECTOPLAN_LIBRARY_INTERNAL_URL", "")).rstrip("/")
    if current_app.testing:
        return None
    if not url:
        return None
    if _catalog_cache and _catalog_cache[0] == url and time.monotonic() < _catalog_cache[1]:
        return _catalog_cache[2]
    try:
        response = requests.get(url + "/api/v1/vplib/definitions/acoustic-materials",
                                timeout=(1, 3), allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if (isinstance(data, dict) and data.get("schema") == "vplib.acoustic.v1"
                and len(data.get("fingerprint", "")) == 16 and data.get("systems") and data.get("materials")):
            _catalog_cache = (url, time.monotonic() + 15, data)
            return data
    except (requests.RequestException, ValueError):
        current_app.logger.warning("Schall | Library nicht erreichbar.")
    _catalog_cache = (url, time.monotonic() + 5, None)
    return None


def structural_version(project):
    from models.planning import StructuralBook
    version=db.session.query(db.func.max(StructuralBook.version)).filter_by(project_id=project.id).scalar()
    return version or 0


def structural_input(project, model):
    """Only matching project and CAD revision, never copy a structural sizing trial."""
    from services.structural_book import latest as structural_latest
    book=structural_latest(project)
    if not book or book.model!=model:
        return dict(version=book.version if book else 0,current=False,walls={})
    walls={}
    for row in book.elements:
        if row.get("kind")!="wall":
            continue
        key=row["id"]
        edits=book.changes.get(key,{})
        if edits.get("thickness",row.get("thickness"))!=row.get("thickness"):
            continue
        flag=edits.get("bearing",row.get("bearing"))
        if flag in (0,1):
            walls[key]=dict(width=row.get("thickness"),bearing=bool(flag),edited="bearing" in edits)
    return dict(version=book.version,current=True,walls=walls,
                columns=any(row.get("kind")=="column" for row in book.elements))


def signature(engine, fingerprint, structural):
    return engine+(":"+fingerprint if fingerprint else "")+(":s"+str(structural) if structural else "")


def engine_id(project):
    data = catalog()
    return signature(ENGINE,(data or {}).get("fingerprint"),structural_version(project))


def snapshot(project, slot=0):
    record = db.session.get(AcousticResult, (project.id, slot))
    if not record:
        return None
    data = json.loads(gzip.decompress(record.payload))
    data["calculated"] = record.calculated.isoformat()
    data["previousEngine"] = record.engine != engine_id(project)
    return data


def persist(project, result, writing):
    # All writers hold the project row lock. Results never come from the browser.
    if not result.get("geometry") or not isinstance(result.get("results"), dict):
        return
    compressed = gzip.compress(json.dumps(result, ensure_ascii=False, allow_nan=False,
                                         separators=(",", ":")).encode(), compresslevel=3)
    now = datetime.now(timezone.utc)
    for slot in ([0, result["version"]] if writing else [0]):
        row = db.session.get(AcousticResult, (project.id, slot), populate_existing=True)
        if not row:
            row = AcousticResult(project_id=project.id, slot=slot)
            db.session.add(row)
        row.payload = compressed
        row.version = result["version"]
        row.model = result["model"]
        row.engine = signature(result.get("engine","legacy"),result.get("catalog"),result.get("structuralVersion",0))
        row.calculated = now
    result["calculated"] = now.isoformat()


def frozen(project):
    book = latest(project)
    if not book:
        return False
    return db.session.query(AcousticResult.slot).filter_by(
        project_id=project.id, slot=book.version, model=book.model, engine=engine_id(project)
    ).first() is not None


def latest(project):
    return AcousticBook.query.filter_by(project_id=project.id).order_by(AcousticBook.version.desc()).first()


def state(project):
    row = latest(project)
    if not row:
        return dict(version=0, model=None, changes={})
    return dict(version=row.version, model=row.model, changes=row.changes, actor=row.actor,
                changed=row.changed.isoformat(), hash=row.geometry_hash)


def committed_design(project, model):
    # Only trust the project mapping resolved by Core, never geometry sent by the browser.
    base = current_app.config["VECTOPLAN_CORE_INTERNAL_URL"].rstrip("/") + "/api/v1/projects/"
    def read(path):
        response = requests.get(base + path, headers={
            "X-Service-API-Key": current_app.config["VECTOPLAN_APP_CORE_SERVICE_API_KEY"]
        }, timeout=(3, 10), allow_redirects=False)
        response.raise_for_status()
        return response.json()

    ref = read("by-app/" + quote(project.public_id, safe="")).get("project") or {}
    if ref.get("appProjectId") != project.public_id or not ref.get("projectId"):
        raise ValueError("Projektzuordnung in Core fehlt.")
    record = read(quote(ref["projectId"], safe="") + "/cad-model")
    if record.get("ok") is not True or str(record.get("revision")) != model.partition("|")[0]:
        return None
    return record.get("model") or {"bodies": []}


def handle(project, actor, editable, operation, data, grant):
    from services.planning import ENDPOINTS, conflict, current_revision
    if operation == "bookread":
        slot = data.get("slot", 0)
        if type(slot) is not int or not 0 <= slot <= 2147483647:
            raise ValueError("Heftversion prüfen.")
        if slot:
            row = db.session.get(AcousticBook, (project.id, slot))
            if not row:
                return jsonify(message="Heftversion fehlt."), 404
            return jsonify(version=slot, model=row.model, changes=row.changes, result=snapshot(project, slot))
        return jsonify(**state(project), result=snapshot(project), frozen=frozen(project))
    writing = operation == "booksave"
    exporting = operation == "bookpdf"
    if (writing or exporting) and not editable or exporting and not grant:
        return jsonify(message="Schreibrecht für die Schallplanung erforderlich."), 403
    row = latest(project)
    version = row.version if row else 0
    model = data.get("model")
    if (type(data.get("version")) is not int or data["version"] != version
            or not isinstance(model, str) or current_revision(project) != model):
        return conflict()
    changes = data.get("changes")
    if not isinstance(changes, dict) or len(json.dumps(changes, allow_nan=False)) > 1500000:
        raise ValueError("Ungültiges Schallheft.")
    committed = writing or json.dumps(changes, sort_keys=True) == json.dumps(row.changes if row else {}, sort_keys=True)
    if exporting:
        if not row or row.model != model or row.changes != changes or data.get("known") != row.geometry_hash:
            return conflict()
        design, changes = row.design, row.changes
    else:
        design = committed_design(project, model)
        if design is None:
            return conflict()
    body = dict(project=project.public_id, name=project.name, model=model, design=design,
                changes=changes, version=version+int(writing), known=None if committed else data.get("known"),
                region=(project.region or "")[:160])
    if not exporting:
        body["structure"]=structural_input(project,model)
        body["catalog"] = catalog()
        if not body["catalog"] and not current_app.testing:
            return jsonify(message="Materialbibliothek nicht erreichbar. Letzter Rechenstand bleibt erhalten."), 503
    headers = {"X-Vectoplan-Project-Id": project.public_id, "X-Service-API-Key": os.environ.get("VECTOPLAN_SCHALL_KEY","")}
    if exporting:
        saved = snapshot(project, version)
        if not saved or saved.get("previousEngine") or saved.get("hash") != row.geometry_hash:
            return jsonify(message="Diesen Stand vor der Ausgabe neu speichern."), 409
        # Revalidate after loading the archived design and before issuing a file grant.
        if latest(project).version != version or current_revision(project) != model:
            return conflict()
        body.update(hash=row.geometry_hash, actor=row.actor, changed=row.changed.isoformat(), frozen=saved)
        headers["X-Vectoplan-Filecloud-Access"] = grant
    env, default = ENDPOINTS["schall"]
    response = requests.post((os.environ.get(env) or default).rstrip("/") + "/planning/" + operation,
                             headers=headers, json=body, timeout=(3, 42), allow_redirects=False)
    mime = response.headers.get("Content-Type","").split(";")[0]
    if response.status_code == 409:
        return conflict()
    if response.status_code == 422 and mime == "application/json":
        return jsonify(message=response.json().get("message") or "Schalleingaben prüfen."), 422
    if response.status_code != 200 or mime != ("application/pdf" if exporting else "application/json"):
        return jsonify(message="Schalldienst nicht verfügbar. Verbindung und Version prüfen."), 502
    if not exporting:
        result = response.json()
        if result.get("model") != model or result.get("version") != body["version"] or not result.get("hash"):
            return conflict()
        if (result.get("engine") != ENGINE or not isinstance(result.get("results"), dict)
                or result.get("catalog") != (body.get("catalog") or {}).get("fingerprint")
                or not isinstance(result.get("index"), dict)
                or (committed and (result.get("geometry") or {}).get("hash") != result["hash"])):
            return jsonify(message="Berechnung unvollständig. Letzter Stand bleibt erhalten."), 502
        if committed:
            db.session.query(type(project)).filter_by(id=project.id).with_for_update().one()
            fresh = latest(project)
            if (fresh.version if fresh else 0) != version:
                return conflict()
        if (current_revision(project) != model or structural_version(project)!=body["structure"]["version"]
                or result.get("structuralVersion",0)!=body["structure"]["version"]
                or (catalog() or {}).get("fingerprint")!=result.get("catalog")):
            return conflict()
        if writing:
            if result["hash"] != data.get("known"):
                return conflict()
            db.session.add(AcousticBook(project_id=project.id, version=version+1, model=model, actor=actor,
                                        changes=changes, design=design, geometry_hash=result["hash"],
                                        changed=datetime.now(timezone.utc)))
        if committed:
            try:
                persist(project, result, writing)
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                return conflict()
        if result["hash"] == data.get("known"):
            result["geometry"] = None
        out = jsonify(result)
        out.headers["Cache-Control"] = "private, no-store"
        return out
    out = Response(response.content, mimetype=mime)
    if exporting:
        out.headers["X-Vectoplan-Filecloud"] = response.headers.get("X-Vectoplan-Filecloud","unconfirmed")
    out.headers["Cache-Control"] = "private, no-store"
    return out
