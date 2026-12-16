import json,os
from fastapi import Depends,Query
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import select,delete,update
from .ai_schema import *
from .intelligence import *

class RunbookInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    app_id:str=Field(min_length=1,max_length=36)
    title:str=Field(min_length=1,max_length=120)
    text:str=Field(min_length=1,max_length=12000)
    public_demo:bool=False

class SearchInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    app_id:str=Field(min_length=1,max_length=36)
    query:str=Field(min_length=1,max_length=500)

def attach(app,actor,operator,database,app_access):
    @app.get('/api/intelligence/status')
    def status(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            out={'external_enabled':bool(os.getenv('PW_AI_GATEWAY_KEY')) and os.getenv('PW_AI_PUBLIC_DEMO','false').lower()=='true','daily_limit':5}
            if a.admin:
                b=one(c,select(ai_budget).where(ai_budget.c.day==now()//86400));breaker=one(c,select(ai_circuit).where(ai_circuit.c.id==1));out.update(calls_today=b['calls'] if b else 0,blocked_until=breaker['blocked_until'] if breaker else 0)
            return out
    @app.get('/api/intelligence/jobs')
    def queue(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(ai_jobs.c.id,ai_jobs.c.incident_id,ai_jobs.c.status,ai_jobs.c.attempts,ai_jobs.c.error,ai_jobs.c.created_at).where(*scope(ai_jobs,a)).order_by(ai_jobs.c.created_at.desc()).limit(100))
    @app.get('/api/intelligence/analyses')
    def history(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            return [{**r,'payload':json.loads(r['payload'])} for r in rows(c,select(analyses).where(*scope(analyses,a)).order_by(analyses.c.created_at.desc()).limit(100))]
    @app.get('/api/intelligence/analyses/{aid}/tools')
    def tools(aid:str,a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            r=get(c,db,analyses,a,aid)
            return [{**x,'payload':json.loads(x['payload'])} for x in rows(c,select(tool_runs).where(tool_runs.c.job_id==r['job_id'],*scope(tool_runs,a)).order_by(tool_runs.c.at).limit(50))]
    @app.post('/api/intelligence/incidents/{iid}/analyze')
    def request(iid:str,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            i=get(c,db,incidents,a,iid);enqueue(c,db,i)
            j=one(c,db.locked(select(ai_jobs).where(ai_jobs.c.incident_id==iid)))
            # Retry deterministic results only; retain successful external analyses.
            if j['status']=='done':
                r=one(c,select(analyses).where(analyses.c.job_id==j['id']))
                if r and r['mode']=='deterministic':
                    c.execute(delete(analyses).where(analyses.c.id==r['id']));c.execute(update(ai_jobs).where(ai_jobs.c.id==j['id']).values(status='pending',attempts=0,available_at=now(),error=None))
            record(c,a,'ai.request',iid,i['tenant_id'],i['app_id']);return {'ok':True}
    @app.get('/api/intelligence/anomalies')
    def anomaly_list(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(anomalies).where(*scope(anomalies,a)).order_by(anomalies.c.slot.desc()).limit(200))
    @app.get('/api/intelligence/runbooks')
    def books(a=Depends(actor),db=Depends(database)):
        with db.tx() as c:return rows(c,select(runbooks).where(*scope(runbooks,a)).order_by(runbooks.c.created_at.desc()).limit(200))
    @app.post('/api/intelligence/runbooks',status_code=201)
    def create(p:RunbookInput,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            ap=app_access(c,a,p.app_id);return {'id':add_runbook(c,db,a,ap,p.title,p.text,p.public_demo)}
    @app.post('/api/intelligence/runbooks/search')
    def search(p:SearchInput,a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            ap=app_access(c,a,p.app_id);return retrieve(c,{'tenant_id':ap['tenant_id'],'app_id':ap['id']},p.query)
    @app.get('/api/intelligence/runbooks/{rid}/chunks')
    def read_chunks(rid:str,a=Depends(actor),db=Depends(database)):
        with db.tx() as c:
            get(c,db,runbooks,a,rid);return rows(c,select(chunks).where(chunks.c.runbook_id==rid,*scope(chunks,a)).order_by(chunks.c.number))
    @app.delete('/api/intelligence/runbooks/{rid}')
    def remove(rid:str,a=Depends(operator),db=Depends(database)):
        with db.tx(True) as c:
            r=get(c,db,runbooks,a,rid,True);c.execute(delete(runbooks).where(runbooks.c.id==rid));record(c,a,'runbook.delete',rid,r['tenant_id'],r['app_id']);return {'ok':True}
