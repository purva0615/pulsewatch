"""API keys are dashboard/API principals. No browser persistence of secrets."""
from contextlib import asynccontextmanager
from pathlib import Path
import hmac,re,logging,secrets,time,threading
from collections import OrderedDict
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError,VerificationError,InvalidHashError
from .security import issue_key
from typing import Literal
from fastapi import FastAPI,Depends,HTTPException,Query,Request
from fastapi.responses import JSONResponse,PlainTextResponse,FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from pydantic import BaseModel,Field,ConfigDict,field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select,insert,update,delete,func,or_,bindparam,BigInteger
from .config import Config
from .db import DB
from .schema import *
from .service import Actor,Missing,Conflict,uid,now,rows,one,scope,get,issue,record,monowner,owner,toggle,metrics
from .security import key_digest,target_host
log=logging.getLogger('pulsewatch.api')
bearer=HTTPBearer(auto_error=False)
password_hasher=PasswordHasher(time_cost=2,memory_cost=19456,parallelism=1)
# Constant work for unknown users; generated from random bytes, never a credential.
dummy_hash=password_hasher.hash(secrets.token_urlsafe(32))
class Admission:
    def __init__(self):self.lock=threading.Lock();self.items=OrderedDict()
    def allow(self,ip,login=False):
        bucket=int(time.monotonic())//60; key=(ip,login)
        with self.lock:
            old,n=self.items.pop(key,(bucket,0)); n=n if old==bucket else 0
            if n>=(10 if login else 600):self.items[key]=(bucket,n);return False
            if len(self.items)>=2048:self.items.popitem(last=False)
            self.items[key]=(bucket,n+1);return True


class Input(BaseModel): model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Registration(Input):
    tenant: str=Field(min_length=1,max_length=100)
    application:str=Field(min_length=1,max_length=100)
    telegram_chat:str|None=Field(default=None,pattern=r'^-?[0-9]{1,20}$')
class Application(Input): name:str=Field(min_length=1,max_length=100)
class KeyInput(Input):
    role:Literal['operator','viewer']='operator'
    app_id:str|None=Field(default=None,max_length=36)
class MonitorInput(Input):
    app_id:str=Field(min_length=1,max_length=36)
    name:str=Field(min_length=1,max_length=100)
    url:str=Field(min_length=1,max_length=2048)
    interval:int=Field(60,ge=60,le=86400)
    timeout:int=Field(5,ge=1,le=10)
    retries:int=Field(1,ge=0,le=2)
    expected_status:int=Field(200,ge=200,le=599)
    contains:str|None=Field(None,max_length=200)
    failures_required:int=Field(2,ge=1,le=10)
    successes_required:int=Field(2,ge=1,le=10)
    alert_enabled:bool=True
    @field_validator('expected_status')
    @classmethod
    def no_redirect(cls,v):
        if 300<=v<400:raise ValueError('redirects cannot be accepted')
        return v
class NewUser(Input):
    username:str=Field(min_length=3,max_length=80,pattern=r'^[a-zA-Z0-9_.@-]+$')
    tenant_id:str=Field(min_length=1,max_length=36)
    app_id:str|None=Field(None,max_length=36)
    role:Literal['operator','viewer']='viewer'
class Login(Input):
    username:str=Field(min_length=3,max_length=80)
    password:str=Field(min_length=12,max_length=128)
    tenant:str=Field(min_length=1,max_length=100)
class MembershipInput(Input):
    tenant_id:str=Field(min_length=1,max_length=36)
    app_id:str|None=Field(None,max_length=36)
    role:Literal['operator','viewer']='viewer'
class Toggle(Input): enabled:bool
class AlertPolicy(Input): enabled:bool
class Window(Input):
    start_at:int=Field(ge=0,le=4102444800)
    end_at:int=Field(ge=0,le=4102444800)
    reason:str=Field(min_length=1,max_length=200)
class Chat(Input): telegram_chat:str|None=Field(default=None,pattern=r'^-?[0-9]{1,20}$')

def make_app(cfg=None,db=None):
    @asynccontextmanager
    async def life(app):
        app.state.cfg=cfg or Config.load();app.state.cfg.validate();app.state.db=db or DB(app.state.cfg.db_url)
        with app.state.db.tx() as c:c.execute(select(settings.c.id).where(settings.c.id==1)).one()
        try:yield
        finally:
            if db is None:app.state.db.engine.dispose()
    app=FastAPI(title='PulseWatch',version='1.0.0-p3',lifespan=life,docs_url=None,redoc_url=None,openapi_url=None)
    admission=Admission()
    @app.middleware('http')
    async def headers(req,call):
        if req.url.path.startswith('/api/') and not admission.allow(req.client.host if req.client else 'unknown',req.url.path=='/api/login'):
            return JSONResponse({'detail':'Admission rate limit exceeded'},429,headers={'Retry-After':'60'})
        if req.headers.get('content-length'):
            try:n=int(req.headers['content-length'])
            except ValueError:return JSONResponse({'detail':'Invalid length'},400)
            if n<0 or n>32768:return JSONResponse({'detail':'Request too large'},413)
        # Require Content-Length on mutation requests with bodies; block unbounded chunked payloads.
        if req.method in ('POST','PUT','PATCH') and ('transfer-encoding' in req.headers or ('content-length' not in req.headers and 'content-type' in req.headers)):
            return JSONResponse({'detail':'Length required'},411)
        response=await call(req);response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff';response.headers['X-Frame-Options']='DENY';response.headers['Referrer-Policy']='no-referrer';response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response
    @app.exception_handler(Missing)
    async def missing(req,exc):return JSONResponse({'detail':'Resource not found'},404)
    @app.exception_handler(Conflict)
    async def conflict(req,exc):return JSONResponse({'detail':str(exc)},409)
    @app.exception_handler(IntegrityError)
    async def integrity(req,exc):return JSONResponse({'detail':'Conflicting resource or invalid ownership'},409)
    from fastapi.exceptions import RequestValidationError
    @app.exception_handler(RequestValidationError)
    async def invalid(req,exc):return JSONResponse({'detail':'Invalid request fields','fields':[{'loc':e['loc'],'type':e['type']} for e in exc.errors()]},422)
    def database(r:Request):return r.app.state.db
    def config(r:Request):return r.app.state.cfg
    def actor(cred:HTTPAuthorizationCredentials|None=Depends(bearer),db:DB=Depends(database),cfg:Config=Depends(config)):
        raw=cred.credentials if cred else ''
        if not raw or len(raw)>200:raise HTTPException(401,'Invalid credentials',headers={'WWW-Authenticate':'Bearer'})
        with db.tx(True) as c:
            if hmac.compare_digest(raw.encode(),cfg.admin_token.encode()):a=Actor('platform-admin','admin')
            else:
                try:digest=key_digest(raw,cfg.pepper)
                except ValueError:raise HTTPException(401,'Invalid credentials')
                row=one(c,select(keys).where(keys.c.digest==digest,keys.c.revoked_at.is_(None)))
                if row:a=Actor(row['id'],row['role'],row['tenant_id'],row['app_id'])
                else:
                    session=one(c,select(sessions.c.id.label('sid'),memberships.c.id,memberships.c.role,memberships.c.tenant_id,memberships.c.app_id).select_from(sessions.join(memberships,sessions.c.membership_id==memberships.c.id).join(users,memberships.c.user_id==users.c.id)).where(sessions.c.digest==digest,sessions.c.revoked_at.is_(None),sessions.c.expires_at>now(),memberships.c.enabled.is_(True),users.c.disabled.is_(False)))
                    if not session:raise HTTPException(401,'Invalid credentials')
                    a=Actor(session['id'],session['role'],session['tenant_id'],session['app_id'],session['sid'])
            bucket=now()//60
            if db.sqlite:from sqlalchemy.dialects.sqlite import insert as upsert
            else:from sqlalchemy.dialects.postgresql import insert as upsert
            n=c.execute(upsert(limits).values(actor=a.id,bucket=bucket,count=1).on_conflict_do_update(index_elements=['actor','bucket'],set_={'count':limits.c.count+1},where=limits.c.count<120).returning(limits.c.count)).scalar_one_or_none()
            if n is None:raise HTTPException(429,'Rate limit exceeded',headers={'Retry-After':str(60-now()%60)})
        return a
    def operator(a=Depends(actor)):
        if a.role=='viewer':raise HTTPException(403,'Operator required')
        return a
    def admin(a=Depends(actor)):
        if not a.admin:raise HTTPException(403,'Administrator required')
        return a
    def app_access(c,a,app_id):
        s=select(apps).where(apps.c.id==app_id)
        if not a.admin:s=s.where(apps.c.tenant_id==a.tenant_id)
        if a.app_id:s=s.where(apps.c.id==a.app_id)
        x=one(c,s)
        if not x:raise Missing()
        return x
    def tenant_access(c,a,tenant):
        if not a.admin and (a.tenant_id!=tenant or a.app_id):raise Missing()
        if not one(c,select(tenants).where(tenants.c.id==tenant)):raise Missing()
    @app.get('/health')
    def health():return {'status':'ok','service':'pulsewatch','stage':'package3'}
    @app.get('/ready')
    def ready(db=Depends(database)):
        try:
            with db.tx() as c:c.execute(select(settings.c.id).where(settings.c.id==1)).one()
        except Exception:return JSONResponse({'status':'not_ready'},503)
        return {'status':'ready'}
    @app.get('/api/me')
    def me(a=Depends(actor)):return a.__dict__
    @app.post('/api/admin/users',status_code=201)
    def create_user(p:NewUser,a=Depends(admin),db=Depends(database)):
        password=secrets.token_urlsafe(24);digest=password_hasher.hash(password)
        with db.tx(True) as c:
            db.platform_lock(c);tenant_access(c,a,p.tenant_id)
            if p.app_id and app_access(c,a,p.app_id)['tenant_id']!=p.tenant_id:raise Missing()
            if c.execute(select(func.count()).select_from(users)).scalar_one()>=100:raise Conflict('User limit reached')
            u=uid();mid=uid();c.execute(insert(users).values(id=u,username=p.username.lower(),password_hash=digest,created_at=now(),disabled=False));c.execute(insert(memberships).values(id=mid,tenant_id=p.tenant_id,user_id=u,app_id=p.app_id,role=p.role,enabled=True));record(c,a,'user.create',u,p.tenant_id,p.app_id)
        return {'id':u,'membership_id':mid,'initial_password':password}
    @app.get('/api/admin/users')
    def user_list(a=Depends(admin),db=Depends(database)):
        with db.tx() as c:return rows(c,select(users.c.id,users.c.username,users.c.disabled,memberships.c.id.label('membership_id'),memberships.c.tenant_id,memberships.c.app_id,memberships.c.role,memberships.c.enabled).select_from(users.join(memberships)).order_by(users.c.username))
    @app.post('/api/admin/users/{user_id}/memberships',status_code=201)
    def add_membership(user_id:str,p:MembershipInput,a=Depends(admin),db=Depends(database)):
        with db.tx(True) as c:
            db.platform_lock(c);tenant_access(c,a,p.tenant_id)
            if not one(c,select(users).where(users.c.id==user_id)):raise Missing()
            if p.app_id and app_access(c,a,p.app_id)['tenant_id']!=p.tenant_id:raise Missing()
            mid=uid();c.execute(insert(memberships).values(id=mid,user_id=user_id,tenant_id=p.tenant_id,app_id=p.app_id,role=p.role,enabled=True));record(c,a,'membership.create',mid,p.tenant_id,p.app_id)
        return {'id':mid}
    @app.patch('/api/admin/memberships/{mid}')
    def membership_toggle(mid:str,p:Toggle,a=Depends(admin),db=Depends(database)):
        with db.tx(True) as c:
            member=get(c,db,memberships,a,mid,True);c.execute(update(memberships).where(memberships.c.id==mid).values(enabled=p.enabled))
            if not p.enabled:c.execute(update(sessions).where(sessions.c.membership_id==mid,sessions.c.revoked_at.is_(None)).values(revoked_at=now()))
            record(c,a,'membership.toggle',mid,member['tenant_id'],member['app_id'])
        return {'ok':True}
    @app.post('/api/admin/users/{user_id}/reset-password')
    def password_reset(user_id:str,a=Depends(admin),db=Depends(database)):
        password=secrets.token_urlsafe(24);digest=password_hasher.hash(password)
        with db.tx(True) as c:
            u=one(c,db.locked(select(users).where(users.c.id==user_id)))
            if not u:raise Missing()
            c.execute(update(users).where(users.c.id==user_id).values(password_hash=digest));c.execute(update(sessions).where(sessions.c.membership_id.in_(select(memberships.c.id).where(memberships.c.user_id==user_id)),sessions.c.revoked_at.is_(None)).values(revoked_at=now()));record(c,a,'user.password_reset',user_id)
        return {'initial_password':password}
    @app.post('/api/login')
    def login(p:Login,db=Depends(database),cfg=Depends(config)):
        with db.tx() as c:
            u=one(c,select(users).where(users.c.username==p.username.lower()))
        try:valid=password_hasher.verify(u['password_hash'] if u else dummy_hash,p.password)
        except (VerificationError,InvalidHashError):valid=False
        if not valid or not u or u['disabled']:raise HTTPException(401,'Invalid credentials or membership')
        with db.tx(True) as c:
            fresh=one(c,db.locked(select(users).where(users.c.id==u['id'])))
            if not fresh or fresh['disabled'] or fresh['password_hash']!=u['password_hash']:raise HTTPException(401,'Invalid credentials or membership')
            member=one(c,db.locked(select(memberships).select_from(memberships.join(tenants)).where(memberships.c.user_id==u['id'],memberships.c.enabled.is_(True),or_(tenants.c.name==p.tenant,tenants.c.id==p.tenant))))
            if not member:raise HTTPException(401,'Invalid credentials or membership')
            token=issue_key();sid=uid();ts=now()
            c.execute(update(sessions).where(sessions.c.membership_id==member['id'],sessions.c.revoked_at.is_(None)).values(revoked_at=ts))
            c.execute(insert(sessions).values(id=sid,membership_id=member['id'],digest=key_digest(token,cfg.pepper),expires_at=ts+8*3600));record(c,Actor(member['id'],member['role'],member['tenant_id'],member['app_id']),'session.login',sid)
        return {'session_token':token,'expires_at':ts+8*3600}
    @app.post('/api/logout')
    def sign_out(a=Depends(actor),db=Depends(database)):
        if a.session_id:
            with db.tx(True) as c:c.execute(update(sessions).where(sessions.c.id==a.session_id).values(revoked_at=now()));record(c,a,'session.logout',a.session_id)
        return {'ok':True}
    @app.post('/api/admin/register',status_code=201)
    def register(p:Registration,a=Depends(admin),db=Depends(database),cfg=Depends(config)):
        with db.tx(True) as c:
            db.platform_lock(c)
            if c.execute(select(func.count()).select_from(tenants)).scalar_one()>=50:raise Conflict('Tenant limit reached')
            tid,aid=uid(),uid();ts=now()
            c.execute(insert(tenants).values(id=tid,name=p.tenant,created_at=ts,telegram_chat=p.telegram_chat))
            c.execute(insert(apps).values(id=aid,tenant_id=tid,name=p.application,created_at=ts));record(c,a,'tenant.register',tid,tid,aid)
            return {'tenant_id':tid,'app_id':aid,'client':issue(c,cfg,a,tid,aid,'operator')}
    @app.get('/api/tenants')
    def list_tenants(a=Depends(admin),db=Depends(database)):
        with db.tx() as c:return rows(c,select(tenants.c.id,tenants.c.name,tenants.c.created_at).order_by(tenants.c.name))
    @app.put('/api/admin/tenants/{tid}/telegram')
    def telegram(tid:str,p:Chat,a=Depends(admin),db=Depends(database)):
        with db.tx(True) as c:
            tenant_access(c,a,tid);c.execute(update(tenants).where(tenants.c.id==tid).values(telegram_chat=p.telegram_chat));record(c,a,'tenant.telegram',tid,tid)
        return {'ok':True}
    @app.get('/api/apps')
    def list_apps(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            s=select(apps)
            if not a.admin:s=s.where(apps.c.tenant_id==a.tenant_id)
            if a.app_id:s=s.where(apps.c.id==a.app_id)
            return rows(c,s.order_by(apps.c.name))
    @app.post('/api/tenants/{tid}/apps',status_code=201)
    def add_app(tid:str,p:Application,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            db.platform_lock(c);tenant_access(c,a,tid)
            if c.execute(select(func.count()).select_from(apps).where(apps.c.tenant_id==tid)).scalar_one()>=10:raise Conflict('Application limit reached')
            aid=uid();c.execute(insert(apps).values(id=aid,tenant_id=tid,name=p.name,created_at=now()));record(c,a,'app.create',aid,tid,aid)
        return {'id':aid}
    @app.get('/api/keys')
    def list_keys(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(keys.c.id,keys.c.tenant_id,keys.c.app_id,keys.c.role,keys.c.prefix,keys.c.created_at,keys.c.revoked_at).where(*scope(keys,a)).order_by(keys.c.created_at.desc()).limit(200))
    @app.post('/api/tenants/{tid}/keys',status_code=201)
    def new_key(tid:str,p:KeyInput,a=Depends(operator),db=Depends(database),cfg=Depends(config)):
        with db.tx(True) as c:
            db.platform_lock(c)
            if a.app_id:
                if a.tenant_id!=tid or a.app_id!=p.app_id:raise Missing()
            else:tenant_access(c,a,tid)
            if p.app_id and app_access(c,a,p.app_id)['tenant_id']!=tid:raise Missing()
            if c.execute(select(func.count()).select_from(keys).where(keys.c.tenant_id==tid,keys.c.revoked_at.is_(None))).scalar_one()>=20:raise Conflict('Active key limit reached')
            return issue(c,cfg,a,tid,p.app_id,p.role)
    @app.post('/api/keys/{kid}/rotate')
    def rotate(kid:str,a=Depends(operator),db=Depends(database),cfg=Depends(config)):
        with db.tx(True) as c:
            db.platform_lock(c);old=get(c,db,keys,a,kid,True)
            if old['revoked_at'] is not None:raise Conflict('Key already revoked')
            c.execute(update(keys).where(keys.c.id==kid).values(revoked_at=now()));record(c,a,'key.rotate',kid,old['tenant_id'],old['app_id']);return issue(c,cfg,a,old['tenant_id'],old['app_id'],old['role'])
    @app.delete('/api/keys/{kid}')
    def revoke(kid:str,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            old=get(c,db,keys,a,kid,True)
            if old['revoked_at'] is None:c.execute(update(keys).where(keys.c.id==kid).values(revoked_at=now()));record(c,a,'key.revoke',kid,old['tenant_id'],old['app_id'])
        return {'ok':True}
    @app.get('/api/monitors')
    def list_monitors(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            r=rows(c,select(monitors).where(*scope(monitors,a)).order_by(monitors.c.created_at));ts=now()
            for m in r:m['effective_status']='paused' if not m['enabled'] else 'maintenance' if c.execute(select(windows.c.id).where(windows.c.monitor_id==m['id'],windows.c.start_at<=ts,windows.c.end_at>ts).limit(1)).first() else 'unknown' if m['next_due']+min(m['interval'],90)<=ts else m['status']
            return r
    @app.post('/api/monitors',status_code=201)
    def add_monitor(p:MonitorInput,a=Depends(operator),db=Depends(database),cfg=Depends(config)):
        if cfg.environment=='production' and p.interval%3600:raise HTTPException(422,'Hosted interval must be a multiple of 3600 seconds')
        try:target_host(p.url,cfg.allowed_hosts,allow_http=cfg.allow_http)
        except ValueError:raise HTTPException(422,'Target rejected by approved-host policy')
        with db.tx(True) as c:
            db.platform_lock(c);application=app_access(c,a,p.app_id);tid=application['tenant_id']
            if c.execute(select(func.count()).select_from(monitors)).scalar_one()>=cfg.max_monitors or c.execute(select(func.count()).select_from(monitors).where(monitors.c.tenant_id==tid)).scalar_one()>=cfg.max_tenant_monitors:raise Conflict('Monitor quota exceeded')
            mid=uid();ts=now();slot=((ts+3599)//3600)*3600 if cfg.environment=='production' else ts;c.execute(insert(monitors).values(id=mid,tenant_id=tid,**p.model_dump(),enabled=True,next_due=slot,created_at=ts,status='unknown',failures=0,successes=0,last_slot=-1,incident_open=False));c.execute(insert(segments).values(id=uid(),tenant_id=tid,app_id=p.app_id,monitor_id=mid,start_at=slot,interval=p.interval));record(c,a,'monitor.create',mid,tid,p.app_id)
        return {'id':mid}
    @app.patch('/api/monitors/{mid}/enabled')
    def enable(mid:str,p:Toggle,a=Depends(operator),db=Depends(database),cfg=Depends(config)):
        with db.tx(True) as c:
            m=get(c,db,monitors,a,mid,True);toggle(c,db,m,p.enabled,now(),cfg.environment=='production');record(c,a,'monitor.toggle',mid,m['tenant_id'],m['app_id'])
        return {'ok':True}
    @app.patch('/api/monitors/{mid}/alerts')
    def alert_policy(mid:str,p:AlertPolicy,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            m=get(c,db,monitors,a,mid,True);c.execute(update(monitors).where(monitors.c.id==mid).values(alert_enabled=p.enabled));record(c,a,'monitor.alerts',mid,m['tenant_id'],m['app_id'])
        return {'ok':True}
    @app.get('/api/monitors/{mid}/maintenance')
    def maintenance_list(mid:str,a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            get(c,db,monitors,a,mid);return rows(c,select(windows).where(windows.c.monitor_id==mid).order_by(windows.c.start_at.desc()).limit(100))
    @app.post('/api/monitors/{mid}/maintenance',status_code=201)
    def maintenance_add(mid:str,p:Window,a=Depends(operator),db=Depends(database)):
        ts=now()
        if not ts+1<=p.start_at<p.end_at<=ts+90*86400 or p.end_at-p.start_at>7*86400:raise HTTPException(422,'Future window within 90 days, duration <= 7 days required')
        with db.tx(True) as c:
            m=get(c,db,monitors,a,mid,True)
            if c.execute(select(func.count()).select_from(windows).where(windows.c.monitor_id==mid,windows.c.end_at>ts)).scalar_one()>=20:raise Conflict('Maintenance window limit reached')
            wid=uid();c.execute(insert(windows).values(id=wid,**monowner(m),**p.model_dump()));record(c,a,'maintenance.create',wid,m['tenant_id'],m['app_id'])
        return {'id':wid}
    @app.delete('/api/monitors/{mid}/maintenance/{wid}')
    def maintenance_remove(mid:str,wid:str,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            m=get(c,db,monitors,a,mid,True);w=get(c,db,windows,a,wid,True)
            if w['monitor_id']!=mid:raise Missing()
            if w['start_at']<=now():raise Conflict('Only future windows may be removed')
            c.execute(delete(windows).where(windows.c.id==wid));record(c,a,'maintenance.remove',wid,m['tenant_id'],m['app_id'])
        return {'ok':True}
    @app.get('/api/monitors/{mid}/checks')
    def checks(mid:str,limit:int=Query(100,ge=1,le=500),before:int=Query(4102444800,ge=0,le=9223372036854775807),a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            get(c,db,monitors,a,mid);return rows(c,select(results).where(results.c.monitor_id==mid,results.c.slot<bindparam('before_slot',before,type_=BigInteger)).order_by(results.c.slot.desc()).limit(limit))
    @app.get('/api/checks/{rid}/attempts')
    def attempts_list(rid:str,a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            get(c,db,results,a,rid);return rows(c,select(attempts).where(attempts.c.result_id==rid,*scope(attempts,a)).order_by(attempts.c.number))
    @app.get('/api/monitors/{mid}/analytics')
    def analytics(mid:str,days:int=Query(7,ge=1,le=30),a=Depends(actor),db=Depends(database)):
        ts=now();start=max(ts-days*86400,(ts//86400-30)*86400)
        with db.tx() as c:
            m=get(c,db,monitors,a,mid);return {'from':start,'to':ts+1,**metrics(c,m,start,ts+1,ts)}
    @app.get('/api/monitors/{mid}/rollups')
    def rollups_list(mid:str,a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            get(c,db,monitors,a,mid);return rows(c,select(rollups).where(rollups.c.monitor_id==mid).order_by(rollups.c.day.desc()).limit(90))
    @app.get('/api/incidents')
    def incident_list(open_only:bool=False,limit:int=Query(100,ge=1,le=500),a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            s=select(incidents).where(*scope(incidents,a));s=s.where(incidents.c.resolved_at.is_(None)) if open_only else s
            return rows(c,s.order_by(incidents.c.opened_at.desc()).limit(limit))
    @app.get('/api/incidents/{iid}/timeline')
    def timeline(iid:str,a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            get(c,db,incidents,a,iid);return rows(c,select(events).where(events.c.incident_id==iid).order_by(events.c.at,events.c.id))
    @app.post('/api/incidents/{iid}/ack')
    def ack(iid:str,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            i=get(c,db,incidents,a,iid,True)
            if i['resolved_at'] is not None:raise Conflict('Incident resolved')
            if i['acknowledged_at'] is None:
                ts=now();c.execute(update(incidents).where(incidents.c.id==iid).values(acknowledged_at=ts));c.execute(insert(events).values(id=uid(),**owner(i),incident_id=iid,kind='incident.acknowledged',at=ts,detail='Acknowledged by operator'));record(c,a,'incident.ack',iid,i['tenant_id'],i['app_id'])
        return {'ok':True}
    @app.get('/api/notifications')
    def notices(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(notifications).where(*scope(notifications,a)).order_by(notifications.c.created_at.desc()).limit(200))
    @app.patch('/api/notifications/{nid}/read')
    def read(nid:str,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            n=get(c,db,notifications,a,nid,True)
            if n['read_at'] is None:c.execute(update(notifications).where(notifications.c.id==nid).values(read_at=now()))
        return {'ok':True}
    @app.get('/api/alert-queue')
    def queue_list(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(outbox.c.id,outbox.c.notification_id,outbox.c.status,outbox.c.attempts,outbox.c.available_at,outbox.c.last_error).where(*scope(outbox,a)).order_by(outbox.c.available_at.desc()).limit(200))
    @app.get('/api/alert-deliveries')
    def delivery_list(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(deliveries).where(*scope(deliveries,a)).order_by(deliveries.c.at.desc()).limit(200))
    @app.get('/api/audit')
    def audit_list(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(audit).where(*scope(audit,a)).order_by(audit.c.at.desc()).limit(200))
    @app.get('/metrics',response_class=PlainTextResponse)
    def prom(a=Depends(admin),db=Depends(database)):
        with db.tx() as c:
            output=[]
            for t in (monitors,jobs,incidents,outbox):
                n=c.execute(select(func.count()).select_from(t)).scalar_one();output.append(f'pulsewatch_{t.name}_total {n}')
            overdue=c.execute(select(func.count()).select_from(monitors).where(monitors.c.enabled.is_(True),monitors.c.next_due<now()-90)).scalar_one();output.append(f'pulsewatch_overdue_monitors {overdue}')
            return '\n'.join(output)+'\n'
    from .hosted import attach_hosted
    attach_hosted(app)
    from .ai_api import attach
    attach(app,actor,operator,database,app_access)
    dist=Path(__file__).resolve().parent.parent/'frontend'/'dist'
    if (dist/'assets').exists():app.mount('/assets',StaticFiles(directory=dist/'assets'),name='assets')
    @app.get('/')
    def dashboard():
        if (dist/'index.html').is_file():return FileResponse(dist/'index.html')
        return PlainTextResponse('PulseWatch API ready. Run setup.cmd to build the React dashboard, then restart the API.')
    return app
app=make_app()
