from types import SimpleNamespace
from unittest.mock import patch
import hashlib
import json
from flask import Flask
import pytest
from services.reality_preview_service import variants,cached_model
from routes.reality_preview import bp
from services.project_permissions import PermissionDenied

def valid_row():return {'id':'case-one','label':'Test','path':'diagnostics/test/v1/model.glb','sha256':'a'*64,'bytes':32}
def project(row):return SimpleNamespace(public_id='prj_test',name='Test',settings={'reality_preview':{'variants':[row]}})

@pytest.mark.parametrize('path',['https://evil.invalid/x.glb','diagnostics/../private.glb','diagnostics/%2e%2e/private.glb','diagnostics/x\\y.glb','diagnostics/x.json'])
def test_catalog_does_not_become_arbitrary_url_or_path_proxy(path):
    assert variants(project({**valid_row(),'path':path}))==[]

def test_declared_oversize_rejected():
    assert variants(project({**valid_row(),'bytes':49*1024*1024}))==[]

def test_view_and_model_require_identity_before_reading_project():
    app=Flask(__name__);app.register_blueprint(bp)
    with patch('routes.reality_preview.get_current_user_id_optional',return_value=None),patch('routes.reality_preview.resolve_project') as resolve:
        for suffix in ('','/models/case-one.glb'):
            assert app.test_client().get('/ui/project/prj_test/reality'+suffix).status_code==401
        resolve.assert_not_called()

def test_pinned_cache_is_read_only_after_authorization(tmp_path):
    app=Flask(__name__);app.config['REALITY_PREVIEW_CACHE_DIR']=str(tmp_path)
    raw=b'glTF'+b'0'*28;digest=hashlib.sha256(raw).hexdigest()
    (tmp_path/(digest+'.glb')).write_bytes(raw)
    with app.app_context(),patch('services.reality_preview_service.requests.get') as request:
        assert cached_model({**valid_row(),'sha256':digest}).read_bytes()==raw
        request.assert_not_called()

def test_unknown_variant_does_not_fetch_another_model():
    app=Flask(__name__);app.register_blueprint(bp)
    with patch('routes.reality_preview.authorized_project',return_value=project(valid_row())),patch('routes.reality_preview.cached_model') as cache:
        assert app.test_client().get('/ui/project/prj_test/reality/models/unlisted.glb').status_code==404
        cache.assert_not_called()

def test_cross_project_denial_prevents_model_fetch():
    app=Flask(__name__);app.register_blueprint(bp)
    with patch('routes.reality_preview.get_current_user_id_optional',return_value=7),patch('routes.reality_preview.resolve_project',return_value=project(valid_row())),patch('routes.reality_preview.require_project_permission',side_effect=PermissionDenied()),patch('routes.reality_preview.cached_model') as cache:
        assert app.test_client().get('/ui/project/prj_other/reality/models/case-one.glb').status_code==403
        cache.assert_not_called()

def test_assignment_rejects_missing_csrf_before_mutation():
    app=Flask(__name__);app.secret_key='unit-test';app.register_blueprint(bp)
    with patch('routes.reality_preview.authorized_project',return_value=project(valid_row())),patch('routes.reality_preview.require_project_permission'),patch('routes.reality_preview.update_project_result') as update:
        assert app.test_client().post('/ui/project/prj_test/reality/assign',data={'manifest':json.dumps({'variants':[valid_row()]})}).status_code==403
        update.assert_not_called()

@pytest.mark.parametrize('rows',[[None],{},[{'id':'bad'}]])
def test_assignment_invalid_manifest_is_atomic(rows):
    app=Flask(__name__);app.secret_key='unit-test';app.register_blueprint(bp);client=app.test_client()
    with client.session_transaction() as session:session['reality_csrf']='valid-unit-token'
    with patch('routes.reality_preview.authorized_project',return_value=project(valid_row())),patch('routes.reality_preview.require_project_permission'),patch('routes.reality_preview.update_project_result') as update:
        response=client.post('/ui/project/prj_test/reality/assign',data={'csrf':'valid-unit-token','manifest':json.dumps({'variants':rows})})
        assert response.status_code==400
        update.assert_not_called()

def test_corrupt_upstream_bytes_never_enter_cache(tmp_path):
    app=Flask(__name__);app.config.update(REALITY_PREVIEW_CACHE_DIR=str(tmp_path),GEOSERVER_ORCHESTRATOR_INTERNAL_URL='http://configured-service')
    with app.app_context(),patch('services.reality_preview_service.requests.get') as get:
        response=get.return_value.__enter__.return_value;response.status_code=200;response.iter_content.return_value=[b'glTF'+b'x'*28]
        with pytest.raises(ValueError,match='integrity'):cached_model(valid_row())
    assert list(tmp_path.iterdir())==[]

def test_invalid_camera_cannot_break_viewer():
    assert variants(project({**valid_row(),'camera':{'position':[float('nan'),0,0],'target':[0,0,0]}}))==[]
