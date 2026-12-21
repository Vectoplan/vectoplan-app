"""Read pinned diagnostic models for an already-authorized App project.

GeoServer owns source bytes. App keeps a disposable, content-addressed cache,
never a second model head or an arbitrary URL proxy.
"""
import hashlib
import math
from pathlib import Path,PurePosixPath
import re
import tempfile
from urllib.parse import quote
import requests
from flask import current_app

MAX_BYTES=48*1024*1024


def variants(project):
    settings=getattr(project,'settings',None) or {}
    if not isinstance(settings,dict):return []
    preview=settings.get('reality_preview',{})
    if not isinstance(preview,dict) or not isinstance(preview.get('variants'),list):return []
    result=[]
    for row in preview.get('variants',[])[:12]:
        if not isinstance(row,dict):continue
        path=str(row.get('path',''));parts=PurePosixPath(path)
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',str(row.get('id',''))):continue
        if not path.startswith('diagnostics/') or '\\' in path or '..' in parts.parts or '%' in path:continue
        if not re.fullmatch(r'[A-Za-z0-9_./-]+',path) or parts.suffix!='.glb':continue
        if not re.fullmatch(r'[a-f0-9]{64}',str(row.get('sha256',''))):continue
        size=row.get('bytes')
        if type(size) is not int or not 28<=size<=MAX_BYTES:continue
        camera=row.get('camera')
        if camera is not None:
            if not isinstance(camera,dict):continue
            if any(not isinstance(camera.get(key),list) or len(camera[key])!=3 or
                   any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1e6 for v in camera[key])
                   for key in ('position','target')):continue
            if sum((a-b)**2 for a,b in zip(camera['position'],camera['target']))<1e-8:continue
        result.append({'id':row['id'],'label':str(row.get('label',row['id']))[:160],
                       'path':path,'sha256':row['sha256'],'bytes':size,
                       'note':str(row.get('note',''))[:1200],
                       'camera':row.get('camera') if isinstance(row.get('camera'),dict) else None})
    if len({r['id'] for r in result})!=len(result):return []
    return result


def cached_model(row):
    cache=Path(current_app.config.get('REALITY_PREVIEW_CACHE_DIR') or Path(current_app.instance_path)/'reality-preview-cache')
    cache.mkdir(parents=True,exist_ok=True)
    path=cache/(row['sha256']+'.glb')
    if path.exists() and path.stat().st_size==row['bytes'] and hashlib.sha256(path.read_bytes()).hexdigest()==row['sha256']:
        return path
    base=current_app.config['GEOSERVER_ORCHESTRATOR_INTERNAL_URL'].rstrip('/')
    url=base+'/admin/api/production-publications/3d-reality-mesh/files/'+quote(row['path'],safe='/')
    headers={}
    token=current_app.config.get('REALITY_PREVIEW_GEOSERVER_SERVICE_TOKEN')
    if token:headers['X-Vectoplan-Service-Token']=token
    temporary=None
    try:
        with requests.get(url,headers=headers,stream=True,timeout=(5,45),allow_redirects=False) as response:
            if response.status_code!=200:raise ValueError('Pinned GeoServer model is unavailable')
            with tempfile.NamedTemporaryFile(dir=cache,prefix='incoming-',delete=False) as stream:
                temporary=Path(stream.name);digest=hashlib.sha256();size=0
                for chunk in response.iter_content(1024*1024):
                    size+=len(chunk)
                    if size>row['bytes']:raise ValueError('Model exceeds its pinned size')
                    digest.update(chunk);stream.write(chunk)
            if size!=row['bytes'] or digest.hexdigest()!=row['sha256']:raise ValueError('Pinned model integrity mismatch')
            with temporary.open('rb') as stream:
                if stream.read(4)!=b'glTF':raise ValueError('Model is not a GLB')
            temporary.replace(path);temporary=None
        return path
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
