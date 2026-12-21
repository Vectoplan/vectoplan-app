"""Private, project-authorized inspection of pinned Reality diagnostic artifacts."""
import json,secrets
from types import SimpleNamespace
from flask import Blueprint,abort,render_template,send_file,request,session,redirect,url_for
from requests import RequestException
from services.current_user import get_current_user_id_optional
from services.project_service import resolve_project,update_project_result
from services.project_permissions import require_project_permission,PermissionDenied
from services.reality_preview_service import variants,cached_model

bp=Blueprint('reality_preview',__name__)

def authorized_project(project_id):
    uid=get_current_user_id_optional()
    if uid is None:abort(401)
    project=resolve_project(project_id)
    if project is None:abort(404)
    try:require_project_permission(project,'view',user_id=uid,allow_public_view=False)
    except PermissionDenied as error:abort(getattr(error,'status_code',403))
    return project

@bp.get('/ui/project/<project_id>/reality')
def preview(project_id):
    project=authorized_project(project_id)
    items=variants(project)
    if not items or request.args.get('configure')=='1':
        try:require_project_permission(project,'manage',user_id=get_current_user_id_optional(),allow_public_view=False)
        except PermissionDenied:abort(404)
        session.setdefault('reality_csrf',secrets.token_urlsafe(32))
        return render_template('viewer/reality_setup.html',project=project,csrf=session['reality_csrf']),200,{'Cache-Control':'private, no-store'}
    response=render_template('viewer/reality_preview.html',project_id=project.public_id,
                             project_name=project.name,variants=items)
    return response,200,{'Cache-Control':'private, no-store'}

@bp.post('/ui/project/<project_id>/reality/assign')
def assign(project_id):
    project=authorized_project(project_id)
    try:require_project_permission(project,'manage',user_id=get_current_user_id_optional(),allow_public_view=False)
    except PermissionDenied:abort(403)
    token=session.get('reality_csrf','')
    if not token or not secrets.compare_digest(token,request.form.get('csrf','')):abort(403)
    raw=request.form.get('manifest','')
    if len(raw)>65536:abort(413)
    try:
        value=json.loads(raw)
        rows=value['variants']
        checked=variants(SimpleNamespace(settings={'reality_preview':{'variants':rows}}))
        if not rows or len(rows)!=len(checked):abort(400)
    except (ValueError,KeyError,TypeError,AttributeError):abort(400)
    result=update_project_result(project_id,{'settings':{'reality_preview':{'variants':checked}}},user_id=get_current_user_id_optional())
    if not result.ok:abort(result.status_code)
    return redirect(url_for('reality_preview.preview',project_id=project.public_id),code=303)

@bp.get('/ui/project/<project_id>/reality/models/<variant_id>.glb')
def model(project_id,variant_id):
    project=authorized_project(project_id)
    row=next((r for r in variants(project) if r['id']==variant_id),None)
    if row is None:abort(404)
    try:path=cached_model(row)
    except (ValueError,OSError,RequestException):abort(502)
    response=send_file(path,mimetype='model/gltf-binary',conditional=True,etag=row['sha256'])
    response.headers['Cache-Control']='private, no-store'
    return response
