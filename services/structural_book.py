"""Only project members can read the working copy. Authors and versions come from App."""
from datetime import datetime, timezone
import json
import os
from hashlib import sha256

from flask import Response, jsonify
import requests
from sqlalchemy.exc import IntegrityError

from models.planning import PlanningInput, StructuralBook, db


def latest(project):
    return StructuralBook.query.filter_by(project_id=project.id).order_by(StructuralBook.version.desc()).first()


def state(project):
    row=latest(project)
    if not row:
        return dict(version=0,model=None,changes={},stamps={})
    # Automatic wall identifiers can be reassigned on a new floor plan.
    # Return only the CAD identity fields of explicitly edited positions.
    fields=("kind","material","bearing","a","b","thickness","height","outline","holes","rooms","roomZones","usage","z","assembly")
    bindings={p["id"]:{k:p[k] for k in fields if k in p} for p in row.elements
              if p["id"] in row.changes and p.get("kind") in ("wall","plate","column","base","cap")}
    return dict(model=row.model,version=row.version,changes=row.changes,stamps=row.stamps,bindings=bindings)


def _draft_key(project, actor):
    return dict(project_id=project.id, discipline="statik-draft", element=str(actor))


def working_copy(project, actor, editable):
    book = state(project)
    if not editable:
        return book
    row = PlanningInput.query.filter_by(**_draft_key(project, actor)).first()
    book["draftVersion"] = row.version if row else 0
    if row and row.payload.get("bookVersion") == book["version"]:
        book["draft"] = {**row.payload, "model":row.model}
    return book


def save_draft(project, actor, data, model, book_version):
    """User-private snapshot, independent of FEM and published book versions."""
    from services.planning import store
    version = data.get("draftVersion")
    changes, positions = data.get("changes"), data.get("positions", {})
    if type(version) is not int or version < 0 or not isinstance(changes, dict) or not isinstance(positions, dict):
        raise ValueError("Entwurf ungültig.")
    if any(not isinstance(value, dict) or len(key)>512 or key in ("__proto__","constructor","prototype")
           for rows in (changes,positions) for key,value in rows.items()):
        raise ValueError("Abschnitte prüfen.")
    if any(not isinstance(v.get("fields"),dict) or type(v.get("version")) is not int for v in positions.values()):
        raise ValueError("Einzelposition prüfen.")
    payload=dict(bookVersion=book_version, changes=changes, positions=positions,
                 transfer=data.get("transfer") is True, token=str(data.get("token",""))[:80])
    json.dumps(payload, allow_nan=False)
    key=_draft_key(project,actor)
    query=PlanningInput.query.filter_by(**key)
    # A response can get lost on reload after the transaction succeeded.
    if payload["token"]:
        previous=query.first()
        if previous and previous.model==model and previous.payload==payload:
            return jsonify(version=previous.version)
    return store(query,key,version,actor,model,payload,None)


def handle(project,actor,editable,operation,data,grant):
    from services.planning import conflict, current_revision, ENDPOINTS
    if operation in ("booksave","bookpdf","bookdraft") and not editable:
        return jsonify(message="Nur Lesezugriff."),403
    if operation=="bookpdf" and not grant:
        return jsonify(message="Keine Berechtigung zur Projektablage."),403
    model=data.get("model")
    if operation=="bookread":
        return jsonify(state(project))
    if not isinstance(model,str) or model!=current_revision(project):
        return conflict()
    old=state(project)
    if type(data.get("version")) is not int or data["version"]!=old["version"]:
        return conflict()
    if operation=="bookdraft":
        return save_draft(project,actor,data,model,old["version"])
    ticket=data.get("ticket")
    if ticket is not None:
        if not isinstance(ticket,str) or len(ticket)!=32 or not ticket.isalnum():
            raise ValueError("Ungültiger Rechenlauf.")
        ticket=sha256(json.dumps([project.public_id,actor,model,old["version"],ticket]).encode()).hexdigest()
    if operation=="bookprogress":
        if not ticket:
            raise ValueError("Rechenlauf fehlt.")
        env,default=ENDPOINTS["statik"]
        url=(os.environ.get(env) or default).rstrip("/")+"/planning/bookprogress"
        progress=dict(project=project.public_id,ticket=ticket)
        frame=data.get("frame")
        if isinstance(frame,str) and len(frame)==32 and frame.isalnum():
            progress["frame"]=frame
        response=requests.post(url,json=progress,
                               headers={"X-Vectoplan-Project-Id":project.public_id},timeout=(2,4))
        return Response(response.content,status=response.status_code,mimetype="application/json",
                        headers={"Cache-Control":"private, no-store"})
    changes=data.get("changes")
    if not isinstance(changes,dict) or len(json.dumps(changes,allow_nan=False))>350000:
        raise ValueError("Dokument zu groß.")
    elements=data.get("elements")
    if not isinstance(elements,list) or not elements or not all(
            isinstance(e,dict) and isinstance(e.get("id"),str) for e in elements):
        raise ValueError("Keine Modellgeometrie.")
    if operation=="bookpdf":
        stored=latest(project)
        if (not stored or stored.version!=old["version"] or changes!=stored.changes or stored.model!=model
                or sorted(elements,key=lambda x:x["id"])!=sorted(stored.elements,key=lambda x:x["id"])):
            return conflict()
        elements=stored.elements
    stamp=dict(actor=actor,at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
               version=old["version"]+1,model=model)
    stamps={}
    for section,values in changes.items():
        if not isinstance(values,dict) or len(section)>512:
            raise ValueError("Änderungen prüfen.")
        stamps[section]={}
        for key,value in values.items():
            previous=old["stamps"].get(section,{}).get(key)
            if value==old["changes"].get(section,{}).get(key) and previous:
                stamps[section][key]=previous
            else:
                stamps[section][key]={**stamp,"draft":operation=="structure"}
    body=dict(model=model,project=project.public_id,name=project.name,changes=changes,stamps=stamps,
              elements=elements,version=old["version"]+(operation=="booksave"))
    if operation=="structure" and "wallTrial" in data:
        body["wallTrial"]=data["wallTrial"]
    if operation=="structure" and ticket:
        body["ticket"]=ticket
        if data.get("progressive") is True and "wallTrial" not in body:
            body["progressive"]=True
    env,default=ENDPOINTS["statik"]
    warm=operation=="structure" and data.get("background") is True and "wallTrial" not in body and not ticket
    url=(os.environ.get(env) or default).rstrip("/")+"/planning/"+("precompute" if warm else operation)
    headers={"X-Vectoplan-Project-Id":project.public_id}
    if grant and operation=="bookpdf":
        headers["X-Vectoplan-Filecloud-Access"]=grant
    # Sizing reruns the full contact system after each thickness update.
    # The workspace allows another 15 seconds for the response.
    settings=changes.get("global",{})
    iterative=(settings.get("sizing","adaptive" if data["version"]==0 else "fixed")!="fixed"
               or any(entry.get("sizing") in ("adaptive","thickness") for entry in changes.values()))
    timeout = 210 if settings.get("analysis")=="shell" else 100
    if iterative:
        timeout *= 8 if len(elements)>=200 else 2
    if settings.get("designMode")=="envelope":
        timeout=max(timeout,3600)
    response=requests.post(url,json=body,headers=headers,timeout=(3,10 if warm else timeout),allow_redirects=False)
    mime=response.headers.get("Content-Type","").split(";")[0]
    if response.status_code==422 and mime=="application/json":
        return jsonify(message=response.json().get("message","Eingaben prüfen.")),422
    if response.status_code!=200 or mime!=("application/pdf" if operation=="bookpdf" else "application/json"):
        return jsonify(message="Statikdienst nicht verfügbar."),502
    if operation=="booksave":
        if model!=current_revision(project):
            return conflict()
        row=StructuralBook(project_id=project.id,actor=actor,model=model,version=body["version"],
                           elements=elements,changes=changes,stamps=stamps,changed=datetime.now(timezone.utc))
        try:
            db.session.add(row)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return conflict()
    result=Response(response.content,mimetype=mime)
    if operation=="bookpdf":
        result.headers["X-Vectoplan-Filecloud"]=response.headers.get("X-Vectoplan-Filecloud","unconfirmed")
    result.headers["Cache-Control"]="private, no-store"
    return result
