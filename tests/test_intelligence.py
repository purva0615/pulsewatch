import asyncio,json
from sqlalchemy import select,insert,update,func
from pulsewatch.schema import incidents,results,monitors
from pulsewatch.ai_schema import *
from pulsewatch.intelligence import detect,discover,claim_ai,reserve,breaker_result,tool,process_anomalies,now,uid,monowner,owner
from pulsewatch.ai_worker import analyze,validate_reply

def incident(db,mid):
    with db.tx(True) as c:
        m=dict(c.execute(select(monitors).where(monitors.c.id==mid)).mappings().one());i=uid()
        c.execute(insert(incidents).values(id=i,**monowner(m),opened_at=now(),reason='timeout',flapping=False));return i

def test_anomalies():
    h=[{'outcome':'success','latency_ms':100}]*15
    assert {a[0] for a in detect(h,{'outcome':'success','latency_ms':500})}=={'latency_mad','latency_ewma'}
    assert not detect(h,{'outcome':'unknown','latency_ms':500})
    assert 'failure_rate' in {a[0] for a in detect(h+[{'outcome':'failure','latency_ms':None}]*3,{'outcome':'failure','latency_ms':None})}

def test_runbook_scope(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    url='/api/intelligence/runbooks';p={'app_id':a['app_id'],'title':'Health','text':'Timeout troubleshooting check readiness and latency.'}
    assert c.post(url,headers=ha,json={**p,'public_demo':True}).status_code==409
    r=c.post(url,headers=ha,json=p);assert r.status_code==201,r.text;rid=r.json()['id']
    assert c.get(url,headers=hb).json()==[]
    assert c.get(url+'/'+rid+'/chunks',headers=hb).status_code==404
    assert c.post(url+'/search',headers=hb,json={'app_id':a['app_id'],'query':'timeout'}).status_code==404
    assert len(c.post(url+'/search',headers=ha,json={'app_id':a['app_id'],'query':'timeout'}).json())==1
    i=incident(db,mid);discover(db);j=claim_ai(db);assert j['incident_id']==i
    assert tool(db,j,'search_runbooks')==[]
    assert c.post(url,headers=admin,json={**p,'public_demo':True}).status_code==201
    assert len(tool(db,j,'search_runbooks'))==1
    assert c.delete(url+'/'+rid,headers=ha).status_code==200

def test_fallback_dedup_and_isolation(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;i=incident(db,mid)
    discover(db);discover(db);j=claim_ai(db);assert j['incident_id']==i;assert claim_ai(db) is None
    assert asyncio.run(analyze(db,j,''))
    out=c.get('/api/intelligence/analyses',headers=ha).json();assert len(out)==1 and out[0]['mode']=='deterministic'
    assert c.get('/api/intelligence/analyses',headers=hb).json()==[]
    assert c.get('/api/intelligence/analyses/'+out[0]['id']+'/tools',headers=hb).status_code==404
    assert c.post('/api/intelligence/incidents/'+i+'/analyze',headers=hb).status_code==404
    assert c.post('/api/intelligence/incidents/'+i+'/analyze',headers=ha).status_code==200
    assert claim_ai(db)

def test_budget_circuit_and_fencing(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;incident(db,mid);discover(db);j=claim_ai(db)
    assert reserve(db,{**j,'token':'wrong'})=='lease_lost'
    assert reserve(db,j)=='ok';breaker_result(db,False);breaker_result(db,False);assert reserve(db,j)=='circuit_open'
    breaker_result(db,True)
    for _ in range(4):assert reserve(db,j)=='ok'
    assert reserve(db,j)=='daily_budget'

def test_mock_agent(seeded,monkeypatch):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;incident(db,mid);discover(db);j=claim_ai(db)
    monkeypatch.setenv('PW_AI_PUBLIC_DEMO','true');monkeypatch.setenv('PW_AI_PUBLIC_APP_IDS',a['app_id']);calls=[]
    async def send(messages,tools):
        calls.append(messages.copy())
        if len(calls)==1:return {'tool_calls':[{'id':'call_1','function':{'name':'get_recent_checks','arguments':'{}'}}]}
        return {'content':json.dumps({'summary':'Observed timeout','hypotheses':['Unknown cause'],'recommendations':['Review health'],'sources':['made-up']})}
    assert asyncio.run(analyze(db,j,'test-key',send));assert len(calls)==2
    r=c.get('/api/intelligence/analyses',headers=ha).json()[0];assert r['mode']=='gateway' and r['payload']['sources']==[]
    t=c.get('/api/intelligence/analyses/'+r['id']+'/tools',headers=ha).json();assert len(t)==1 and t[0]['tool']=='get_recent_checks'

def test_mock_gateway_failure(seeded,monkeypatch):
    from pulsewatch.ai_worker import Deferred
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;incident(db,mid);discover(db);j=claim_ai(db)
    monkeypatch.setenv('PW_AI_PUBLIC_DEMO','true');monkeypatch.setenv('PW_AI_PUBLIC_APP_IDS',a['app_id'])
    async def send(*args):raise Deferred('gateway_unavailable')
    assert asyncio.run(analyze(db,j,'test-key',send));assert c.get('/api/intelligence/jobs',headers=ha).json()[0]['status']=='pending'
    assert c.get('/health').status_code==200

def test_anomaly_persistence(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    with db.tx(True) as conn:
        m=dict(conn.execute(select(monitors).where(monitors.c.id==mid)).mappings().one());ts=now()-100
        for x in range(10):conn.execute(insert(results).values(id=uid(),**monowner(m),slot=ts+x,finished_at=ts+x,outcome='success',latency_ms=100 if x<9 else 500,http_status=200,reason='ok'))
    process_anomalies(db);process_anomalies(db)
    assert len(c.get('/api/intelligence/anomalies',headers=ha).json())==2
    assert c.get('/api/intelligence/anomalies',headers=hb).json()==[]
