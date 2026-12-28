from types import SimpleNamespace
import pytest
from flask import Flask
from extensions import db
from models.projects import Project
from models.users import AppUser
from routes import projects_api as api, viewer
from services import planning


@pytest.fixture
def workspace(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    app.register_blueprint(api.bp)
    with app.app_context():
        db.create_all()
        alice = AppUser(username="alice", display_name="Alice")
        db.session.add(alice)
        db.session.flush()
        projects = {s: Project(name=s, public_id=s, owner_user_id=alice.id, city="Bonn") for s in ("alpha", "beta")}
        db.session.add_all(projects.values())
        db.session.commit()
        state = SimpleNamespace(role="owner", revision="2|aa", grants=[])
        monkeypatch.setattr(api, "_require_persistent_context", lambda: None)
        monkeypatch.setattr(api, "_is_demo_mode", lambda: False)
        monkeypatch.setattr(api, "_current_user_id_optional", lambda: alice.id)
        monkeypatch.setattr(api, "_current_auth_user_id", lambda: "auth")
        monkeypatch.setattr(api, "_current_user_context_dict", lambda **kw: {})
        monkeypatch.setattr(api, "_workspace_filecloud_grant", lambda *a: state.grants.append(a) or "ticket")
        monkeypatch.setattr(api, "resolve_project", projects.get)
        monkeypatch.setattr(api, "_require_project_permission_checked", lambda *a, **kw: True)
        monkeypatch.setattr(api, "serialize_project_permissions", lambda *a, **kw: dict(
            role=state.role, can_edit=state.role == "owner", can_view=True))
        monkeypatch.setattr(viewer, "_configured_project_context", lambda *args: ({}, None))
        monkeypatch.setattr(planning, "current_revision", lambda project: state.revision)
        yield app.test_client(), state


ROOT = "/ui/project/alpha/planning/statik/"
DATA = dict(element='["ref","EG","slab"]', model="2|aa", version=0,
            fields=dict(label="E1", height=210, confirmed="yes"), plan=[[1, [[0, 0], [300, 240]]]])


def test_acoustic_book_uses_only_core_and_rejects_stale_requests(workspace,monkeypatch):
    from services import acoustic_book
    client, state = workspace
    root = ROOT.replace("statik","schall")
    sent = []
    def send(url, json, headers, **options):
        sent.append((url,json,headers))
        assert json["design"] == {"bodies":[]}
        assert json["project"] == "alpha"
        if url.endswith("/bookpdf"):
            assert headers["X-Vectoplan-Filecloud-Access"] == "ticket"
            return SimpleNamespace(status_code=200,headers={"Content-Type":"application/pdf"},content=b"%PDF")
        return SimpleNamespace(status_code=200,headers={"Content-Type":"application/json"},content=b"{}",
                               json=lambda:dict(model=state.revision,version=json["version"],hash="checked",
                                                geometry={"hash":"checked"},results={},index={},engine=acoustic_book.ENGINE))
    monkeypatch.setattr(acoustic_book,"committed_design",lambda project,model:{"bodies":[]})
    monkeypatch.setattr(planning.requests,"post",send)
    data = dict(model=state.revision,version=0,changes={},known="checked",design={"untrusted":True})
    assert client.post(root+"acoustics",json=data).status_code==200
    assert client.post(root+"open",json={}).json["book"]["version"]==0
    assert client.post(root+"booksave",json=data).status_code==200
    assert client.post(root+"open",json={}).json["acousticResult"]["version"]==1
    assert client.post(root+"bookread",json={"slot":1}).json["result"]["geometry"]["hash"]=="checked"
    assert client.post(root+"booksave",json=data).status_code==409
    assert client.post(root.replace("alpha","beta")+"bookread",json={}).json["version"]==0
    data["version"]=1
    assert client.post(root+"bookpdf",json=dict(data,known="other")).status_code==409
    assert client.post(root+"bookpdf",json=data).status_code==200
    state.role="viewer"
    for op in ("booksave","bookpdf"):
        assert client.post(root+op,json=data).status_code==403
    state.revision="3|bb"
    assert client.post(root+"acoustics",json=data).status_code==409
    assert len(sent)==3
    # A broken service, an interrupted revision and a private preview must not evict the cache.
    data["model"]=state.revision
    monkeypatch.setattr(planning.requests,"post",lambda *a,**kw: SimpleNamespace(
        headers={},status_code=503))
    assert client.post(root+"acoustics",json=data).status_code==502
    prior=client.post(root+"bookread",json={}).json["result"]
    assert prior["model"]=="2|aa"
    monkeypatch.setattr(planning.requests,"post",send)
    assert client.post(root+"acoustics",json=dict(data,changes={"profile":{}})).status_code==200
    assert client.post(root+"bookread",json={}).json["result"]==prior
    from services import acoustic_refresh
    project=Project.query.filter_by(public_id="alpha").one()
    acoustic_refresh.refresh(project)
    updated=client.post(root+"open",json={}).json["acousticResult"]
    assert updated["model"]=="3|bb" and updated["version"]==1
    assert client.post(root+"bookread",json={"slot":1}).json["result"]==prior
    before=len(sent)
    acoustic_refresh.refresh(project)
    assert len(sent)==before
    def unavailable(*a):
        raise RuntimeError("offline")
    monkeypatch.setattr(planning,"current_revision",unavailable)
    offline=client.post(root+"open",json={}).json
    assert not offline["edit"] and offline["model"] is None and offline["acousticResult"]==updated


@pytest.mark.parametrize("changes,seconds",[
    ({},200),
    ({"global":{"designMode":"envelope"}},3600),
    ({"global":{"analysis":"shell"}},420),
    ({"global":{"sizing":"fixed"}},100),
    ({"global":{"analysis":"shell","sizing":"fixed"},"D":{"sizing":"thickness"}},420),
])
def test_structural_sizing_time_budget(workspace,monkeypatch,changes,seconds):
    client,state=workspace
    def reply(url,**kwargs):
        assert kwargs["timeout"]==(3,seconds)
        return SimpleNamespace(status_code=200,headers={"Content-Type":"application/json"},content=b"{}")
    monkeypatch.setattr(planning.requests,"post",reply)
    body=dict(version=0,model=state.revision,changes=changes,elements=[dict(id="D")])
    assert client.post(ROOT+"structure",json=body).status_code==200


def test_progressive_structure_keeps_the_project_ticket(workspace,monkeypatch):
    client,state=workspace
    def reply(url,**kwargs):
        body=kwargs["json"]
        assert body["progressive"] and body["ticket"]!="a"*32
        assert body["model"]==state.revision and body["project"]
        return SimpleNamespace(status_code=200,headers={"Content-Type":"application/json"},content=b'{"pending":true}')
    monkeypatch.setattr(planning.requests,"post",reply)
    body=dict(version=0,model=state.revision,changes={},elements=[dict(id="D")],ticket="a"*32,progressive=True)
    assert client.post(ROOT+"structure",json=body).json["pending"]


def test_window_trial_is_a_revision_bound_preview(workspace,monkeypatch):
    client,state=workspace
    sent=[]
    def send(url,**kwargs):
        sent.append(kwargs)
        return SimpleNamespace(status_code=200,headers={"Content-Type":"application/json"},content=b"{}")
    monkeypatch.setattr(planning.requests,"post",send)
    body=dict(version=0,model=state.revision,changes={},wallTrial="graded",
              elements=[dict(id=str(n)) for n in range(200)])
    assert client.post(ROOT+"structure",json=body).status_code==200
    assert sent[0]["json"]["wallTrial"]=="graded"
    assert sent[0]["timeout"]==(3,800)
    assert client.post(ROOT+"bookread",json={}).json["version"]==0
    state.revision="3|bb"
    assert client.post(ROOT+"structure",json=body).status_code==409
    assert len(sent)==1


def test_building_book_is_project_bound_versioned_and_stamped(workspace,monkeypatch):
    client,state=workspace
    sent=[]
    def send(url,**kwargs):
        sent.append(kwargs["json"])
        mime="application/pdf" if url.endswith("/bookpdf") else "application/json"
        return SimpleNamespace(status_code=200,headers={"Content-Type":mime},content=b"{}")
    monkeypatch.setattr(planning.requests,"post",send)
    body=dict(version=0,model="2|aa",changes={"global":{"q":2}},elements=[dict(id="D")],actor=999)
    assert client.post(ROOT+"structure",json=body).status_code==200
    assert sent[-1]["stamps"]["global"]["q"]["draft"]
    assert client.post(ROOT+"bookread",json={}).json["version"]==0
    assert client.post(ROOT+"booksave",json=body).status_code==200
    assert client.post(ROOT+"booksave",json=body).status_code==409
    stamp=client.post(ROOT+"open",json={}).json["book"]["stamps"]["global"]["q"]
    assert stamp["actor"]==1 and stamp["version"]==1 and not stamp["draft"]
    assert client.post(ROOT.replace("alpha","beta")+"bookread",json={}).json["version"]==0
    body["version"]=1
    assert client.post(ROOT+"bookpdf",json=dict(body,elements=[dict(id="other")])).status_code==409
    assert client.post(ROOT+"bookpdf",json=body).status_code==200
    state.role="viewer"
    for op in ("booksave","bookpdf"):
        assert client.post(ROOT+op,json=body).status_code==403
    state.role="owner"
    body["changes"]["global"]["g2"]=1
    assert client.post(ROOT+"booksave",json=body).status_code==200
    assert sent[-1]["stamps"]["global"]["q"]==stamp
    assert sent[-1]["stamps"]["global"]["g2"]["version"]==2
    state.revision="3|bb"
    assert client.post(ROOT+"structure",json=dict(body,version=2)).status_code==409


def test_energy_assessment_is_separate_from_components_and_only_exports_saved_snapshots(workspace, monkeypatch):
    client, state = workspace
    root = ROOT.replace("statik", "energie")
    fields = dict(mode="existing", **{f"key{i}": i for i in range(200)})
    fields["thermalModel"] = dict(model="2|aa", parts=[dict(key="wall", layers=[dict(mm=240)])])
    payload = dict(element=planning.ENERGY_ASSESSMENT, model="2|aa", version=0, fields=fields)
    stale = dict(fields, thermalModel=dict(model="1|old", parts=[]))
    assert client.post(root+"save", json=dict(payload, fields=stale)).status_code == 422
    excess = dict(mode="existing", **{f"key{i}": i for i in range(420)})
    assert client.post(root+"save", json=dict(payload, fields=excess)).status_code == 422
    assert client.post(root+"save", json=dict(payload, element="wall")).status_code == 422
    assert client.post(root+"save", json=payload).json == {"version": 1}
    scope = client.post(root+"open", json={}).json
    assert scope["draftKey"]
    assert client.post(root+"save", json=payload).json == {"version": 1}
    assert client.post(root+"save", json=dict(payload, fields=dict(fields, key1=3))).status_code == 409
    assert scope["address"] == "Bonn" and scope["inputs"][0]["fields"] == fields
    assert client.post(root+"calculate", json=payload).status_code == 409
    sent = []

    def mock(url, **kwargs):
        sent.append(kwargs)
        mime = "application/pdf" if url.endswith("/pdf") else "application/json"
        return SimpleNamespace(status_code=200, headers={"Content-Type": mime,
                               "X-Vectoplan-Filecloud": "created"}, content=b"test")

    monkeypatch.setattr(planning.requests, "post", mock)
    payload.update(version=1, document="thermal", state="ist", project="other")
    draft = dict(payload, fields=dict(fields, key1=100))
    assert client.post(root+"calculate", json=draft).status_code == 200
    assert not state.grants and sent[-1]["json"]["assessment"] == planning.ENERGY_ASSESSMENT
    assert client.post(root+"pdf", json=draft).status_code == 409
    response = client.post(root+"pdf", json=payload)
    assert response.status_code == 200 and response.headers["X-Vectoplan-Filecloud"] == "created"
    assert sent[-1]["json"]["project"] == "alpha" and sent[-1]["json"]["state"] == "ist"
    assert sent[-1]["headers"]["X-Vectoplan-Filecloud-Access"] == "ticket"
    state.revision = "3|other"
    assert client.post(root+"pdf", json=payload).status_code == 409
    state.role = "viewer"
    for action in ("save", "pdf"):
        assert client.post(root+action, json=payload).status_code == 403
    assert len(sent) == 2


def test_separate_roles_drafts_and_versions(workspace):
    client, state = workspace
    assert client.post(ROOT+"save", json=DATA).json == {"version":1}
    assert client.post(ROOT+"save", json=DATA).status_code == 409
    assert client.post(ROOT+"save", json=dict(DATA, version=1)).json == {"version":2}
    for path in [ROOT.replace("alpha","beta"), ROOT.replace("statik","schall"), ROOT.replace("statik","energie")]:
        assert client.post(path+"open", json={}).json["inputs"] == []
    state.role = "viewer"
    data = client.post(ROOT+"open", json={}).json
    assert not data["edit"] and data["inputs"] == [dict(element=DATA["element"], model="2|aa", version=2, fields=DATA["fields"])]
    for operation in ("save","pdf","saf","dossier"):
        assert client.post(ROOT+operation, json=DATA).status_code == 403
    state.role = "public"
    assert client.post(ROOT+"open", json={}).status_code == 403
    assert not state.grants


def test_change_detection_and_invalid_payload(workspace):
    client, state = workspace
    assert client.post(ROOT+"save", json=dict(DATA, plan=[[0, [["x",1],[0,2]]]])).status_code == 422
    assert client.post(ROOT+"save", json=DATA, headers={"Sec-Fetch-Site":"cross-site"}).status_code == 400
    assert client.post(ROOT+"save", json=DATA).status_code == 200
    assert client.post(ROOT+"pdf", json=DATA).status_code == 409
    assert client.post(ROOT+"pdf", json=dict(DATA, version=1, fields=dict(height=215))).status_code == 409
    state.revision = "2|bb"
    for action in ("calculate","save","pdf","saf","dossier"):
        assert client.post(ROOT+action, json=dict(DATA, version=1)).status_code == 409


def test_export_uses_only_saved_scope(workspace, monkeypatch):
    client, state = workspace
    assert client.post(ROOT+"save", json=DATA).status_code == 200
    def export(url, json, headers, **options):
        assert url.endswith("/planning/dossier")
        assert headers["X-Vectoplan-Filecloud-Access"] == "ticket"
        assert headers["X-Vectoplan-Project-Id"] == json["project"] == "alpha"
        assert json["positions"][0]["plan"] == DATA["plan"]
        return SimpleNamespace(headers={"Content-Type":"application/pdf","X-Vectoplan-Filecloud":"updated"},
                               status_code=200, content=b"%PDF")
    monkeypatch.setattr(planning.requests,"post",export)
    payload = dict(DATA, version=1, plan=[], versions={DATA["element"]:1})
    response = client.post(ROOT+"dossier", json=payload)
    assert response.data == b"%PDF" and response.headers["X-Vectoplan-Filecloud"] == "updated"


def test_structural_progress_uses_same_ticket_and_revision(workspace,monkeypatch):
    client,state=workspace
    sent=[]
    def mock(url,json,headers,**kwargs):
        sent.append((url,json))
        return SimpleNamespace(status_code=200,headers={"Content-Type":"application/json"},content=b"{}")
    monkeypatch.setattr(planning.requests,"post",mock)
    key=dict(model=state.revision,version=0,ticket="a"*32)
    assert client.post(ROOT+"structure",json=dict(key,elements=[dict(id="D")],changes={})).status_code==200
    assert client.post(ROOT+"bookprogress",json=key).status_code==200
    assert sent[0][1]["ticket"]==sent[1][1]["ticket"]!=key["ticket"]
    assert client.post(ROOT+"bookprogress",json=dict(key,ticket="")).status_code==422
    assert client.post(ROOT+"bookprogress",json=dict(key,version=1)).status_code==409

def test_energy_finance_context_is_project_bound(workspace, monkeypatch):
    from services import energy_funding
    client, state = workspace
    root = ROOT.replace("statik", "energie")
    calls = []

    def get(url, headers, **options):
        calls.append((url, headers))
        assert not options["allow_redirects"]
        return SimpleNamespace(status_code=200, json=lambda: dict(
            project=headers["X-Vectoplan-Project-Id"],
            documents=[dict(id="lv", name="Baukosten", net="500000.00", private="omitted")]))

    client.application.config["VECTOPLAN_LV_INTERNAL_URL"] = "http://lv/"
    monkeypatch.setattr(energy_funding.requests, "get", get)
    monkeypatch.setattr(energy_funding, "rates", lambda: [{"code": "261"}])
    state.role = "viewer"
    result = client.post(root+"energycosts", json={"project": "beta", "url": "https://example.com"})
    assert result.json["documents"][0]["net"] == "500000.00"
    assert "private" not in result.json["documents"][0]
    assert calls == [("http://lv/v1/construction-costs", {
        "X-Vectoplan-Project-Id": "alpha", "X-Vectoplan-User-Id": "auth"})]
    monkeypatch.setattr(viewer, "_configured_project_context",
                        lambda _, area: (None, ("denied", 403) if area == "lv" else None))
    assert client.post(root+"energycosts", json={}).status_code == 403
    assert client.post(root+"energyrates", json={}).json == {"rates": [{"code": "261"}]}
    assert len(calls) == 1
    state.role = "guest"
    assert client.post(root+"energyrates", json={}).status_code == 403


def test_kfw_rate_table_selects_current_unambiguous_annuity_rows():
    from datetime import date
    from services.energy_funding import parse_rates
    line = ("<tr><td>KFN Wohngebäude<br>25/ 3/ 10</td><td>298</td><td>&nbsp;</td>"
            "<td>2,55<br>(2,58)</td><td>100</td><td>17.12.2026</td></tr>")
    today = date(2026, 12, 20)
    assert parse_rates(line, today) == [dict(code="298", years=25, grace=3, fixed=10,
                                             nominal=2.55, effective=2.58, since="17.12.2026")]
    assert not parse_rates(line, date(2026, 12, 16))
    assert not parse_rates(line + line.replace("2,55", "2,54"), today)
    for old, new in (("25/ 3", "10/ 10"), ("298", "999"), ("&nbsp;", "Sonderzins"),
                     ("2,55", "-,--"), ("KFN", "Sonstige"), ("100", "97")):
        assert not parse_rates(line.replace(old, new), today)


def test_precompute_is_version_bound_and_does_not_save(workspace,monkeypatch):
    client,state=workspace
    sent=[]
    def mock(url,json,headers,**kwargs):
        sent.append((url,json))
        return SimpleNamespace(status_code=200,headers={"Content-Type":"application/json"},content=b"{}")
    monkeypatch.setattr(planning.requests,"post",mock)
    body=dict(model=state.revision,version=0,background=True,elements=[dict(id="D")],changes={})
    assert client.post(ROOT+"structure",json=body).status_code==200
    assert sent[0][0].endswith("/planning/precompute")
    assert client.post(ROOT+"bookread",json={}).json["version"]==0
    assert client.post(ROOT+"structure",json=dict(body,version=5)).status_code==409
    assert client.post(ROOT+"structure",json=dict(body,model="1|stale")).status_code==409
    assert len(sent)==1


def test_energy_attachments_and_revision_bound_model_images(workspace, monkeypatch):
    from base64 import b64encode
    client, state = workspace
    root = ROOT.replace("statik", "energie")
    photo = b64encode(b"\xff\xd8\xff" + bytes(20000) + b"\xff\xd9").decode()
    fields = dict(mode="existing", reportPhotos={"house": photo, "window": photo})
    data = dict(element=planning.ENERGY_ASSESSMENT, model="2|aa", version=0, fields=fields)
    for pictures in ({"house": "garbage"}, {"other": photo}, {"roof": photo*8}, ["x"]):
        bad = dict(data, fields=dict(fields, reportPhotos=pictures))
        assert client.post(root+"save", json=bad).status_code == 422
    assert client.post(root+"save", json=dict(data, modelViews={"house": photo})).status_code == 422
    assert client.post(root+"save", json=data).json == {"version": 1}
    saved = client.post(root+"open", json={}).json["inputs"][0]
    assert saved["fields"] == fields and "modelViews" not in saved
    sent = []
    def post(url, **kwargs):
        sent.append(kwargs["json"])
        return SimpleNamespace(status_code=200, headers={"Content-Type": "application/pdf"}, content=b"test")
    monkeypatch.setattr(planning.requests, "post", post)
    data.update(version=1, document="isfp", state="soll", modelViews={"wall": photo})
    assert client.post(root+"pdf", json=data).status_code == 200
    assert sent[0]["modelViews"] == data["modelViews"]
    assert client.post(root+"pdf", json=dict(data, fields=dict(fields, reportPhotos={}))).status_code == 409
    state.revision = "3|other"
    assert client.post(root+"pdf", json=data).status_code == 409
