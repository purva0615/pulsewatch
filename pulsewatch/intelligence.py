"""Bounded lexical RAG, deterministic analytics, durable AI queue and read-only tools.
No private monitoring URLs, response bodies, tenant names or private runbook text leave PulseWatch.
"""
import json, re, statistics, os, math
from collections import Counter
from sqlalchemy import select,insert,update,func,and_,or_,delete
from .ai_schema import *
from .service import now,uid,rows,one,owner,monowner,scope,record,get,Conflict,percentile

TOOLS=('get_monitor_status','get_recent_checks','get_latency_statistics','get_incident_timeline','search_runbooks','get_previous_incidents','get_dependency_health')
REASONS={'ok','timeout','network_error','dns_error','tls_error','unexpected_status','redirect_blocked','body_mismatch_or_limit','unsupported_content_encoding','invalid_response','worker_error','late_or_maintenance','unsafe_dns','target_policy_rejected','job_deadline','expired_or_exhausted'}
def reason(x): return x if x in REASONS else 'other'
def terms(s): return re.findall(r'[a-z0-9]{2,}',s.lower())[:2000]
def split_text(s):
    words=s.split(); return [' '.join(words[i:i+100])[:1200] for i in range(0,len(words),80) if words[i:i+100]][:40]
def add_runbook(c,db,a,app,title,text,public):
    db.platform_lock(c)
    if public and not a.admin: raise Conflict('Only administrator may approve synthetic/public runbooks for AI transmission')
    own={'tenant_id':app['tenant_id'],'app_id':app['id']}
    if c.execute(select(func.count()).select_from(runbooks).where(runbooks.c.app_id==app['id'])).scalar_one()>=20: raise Conflict('Runbook limit reached')
    rid=uid();c.execute(insert(runbooks).values(id=rid,**own,title=title,created_at=now(),public_demo=public))
    for n,t in enumerate(split_text(text)):c.execute(insert(chunks).values(id=uid(),**own,runbook_id=rid,number=n,text=t))
    record(c,a,'runbook.create',rid,own['tenant_id'],own['app_id']);return rid

def retrieve(c,own,query,public_only=False):
    # Bounded per-app corpus; lexical TF/IDF (not embeddings). Same retrieval used by local UI and agent.
    q=set(terms(query)); data=rows(c,select(chunks.c.id,chunks.c.runbook_id,chunks.c.number,chunks.c.text,runbooks.c.title).select_from(chunks.join(runbooks,chunks.c.runbook_id==runbooks.c.id)).where(chunks.c.tenant_id==own['tenant_id'],chunks.c.app_id==own['app_id'],*( [runbooks.c.public_demo.is_(True)] if public_only else [])).limit(800))
    counts=[Counter(terms(x['text'])) for x in data]; df=Counter(t for x in counts for t in x if t in q)
    ranked=[]
    for d,tf in zip(data,counts):
        score=sum((1+math.log(tf[t]))*math.log(1+(len(data)+1)/(df[t]+1)) for t in q if tf[t])
        if score:ranked.append((score,d))
    return [{**d,'score':round(s,3)} for s,d in sorted(ranked,key=lambda x:(-x[0],x[1]['id']))[:4]]

def detect(history,current):
    """Causal rolling baseline (only earlier results). Unknown checks excluded."""
    valid=[x for x in history if x['outcome'] in ('success','failure')]
    good=[float(x['latency_ms']) for x in valid if x['outcome']=='success' and x['latency_ms'] is not None];out=[]
    if len(good)>=8 and current['outcome']=='success' and current['latency_ms'] is not None:
        med=statistics.median(good);mad=statistics.median(abs(x-med) for x in good);ewma=good[0]
        for x in good[1:]:ewma=.3*x+.7*ewma
        v=float(current['latency_ms']); threshold=med+max(50,3*1.4826*mad)
        if v>threshold:out.append(('latency_mad',v,threshold))
        threshold=ewma+max(50,ewma*.5)
        if v>threshold:out.append(('latency_ewma',v,threshold))
    if len(valid)>=10 and current['outcome'] in ('success','failure'):
        base=valid[:-4]; recent=valid[-4:]+[current]
        old=sum(x['outcome']=='failure' for x in base)/len(base); new=sum(x['outcome']=='failure' for x in recent)/len(recent); threshold=max(.4,old+.3)
        if new>=threshold:out.append(('failure_rate',new,threshold))
    return out

def process_anomalies(db):
    # A separate process computes anomalies; monitoring writes never depend on intelligence.
    with db.tx(True) as c:
        db.platform_lock(c)
        for m in rows(c,select(monitors)):
            cursor=one(c,select(ai_cursor).where(ai_cursor.c.monitor_id==m['id']));last=cursor['last_slot'] if cursor else 0
            batch=rows(c,select(results).where(results.c.monitor_id==m['id'],results.c.slot>last).order_by(results.c.slot).limit(100))
            if not batch:continue
            baseline=list(reversed(rows(c,select(results).where(results.c.monitor_id==m['id'],results.c.slot<batch[0]['slot']).order_by(results.c.slot.desc()).limit(30))))
            for r in batch:
                for kind,value,threshold in detect(baseline,r):db.insert_once(c,anomalies,{'id':uid(),**monowner(m),'slot':r['slot'],'kind':kind,'value':value,'threshold':threshold,'created_at':now()},['monitor_id','slot','kind'])
                baseline=(baseline+[r])[-30:]
            if cursor:c.execute(update(ai_cursor).where(ai_cursor.c.monitor_id==m['id']).values(last_slot=batch[-1]['slot']))
            else:c.execute(insert(ai_cursor).values(**monowner(m),last_slot=batch[-1]['slot']))
        c.execute(delete(anomalies).where(anomalies.c.slot<now()-90*86400))

def enqueue(c,db,i):
    db.insert_once(c,ai_jobs,{'id':uid(),**owner(i),'incident_id':i['id'],'status':'pending','available_at':now(),'attempts':0,'created_at':now()},['incident_id'])

def discover(db):
    with db.tx(True) as c:
        q=select(incidents).where(incidents.c.opened_at>=now()-30*86400,~select(ai_jobs.c.id).where(ai_jobs.c.incident_id==incidents.c.id).exists()).order_by(incidents.c.opened_at).limit(50)
        for i in rows(c,q):enqueue(c,db,i)

def claim_ai(db):
    ts=now()
    with db.tx(True) as c:
        j=one(c,db.locked(select(ai_jobs).where(or_(and_(ai_jobs.c.status=='pending',ai_jobs.c.available_at<=ts),and_(ai_jobs.c.status=='running',ai_jobs.c.lease_until<=ts))).order_by(ai_jobs.c.available_at).limit(1),True))
        if not j:return None
        token=uid(); c.execute(update(ai_jobs).where(ai_jobs.c.id==j['id']).values(status='running',lease_until=ts+180,token=token,attempts=j['attempts']+1));return {**j,'token':token,'attempts':j['attempts']+1}

def reserve(db,job,limit=5):
    day=now()//86400
    with db.tx(True) as c:
        db.platform_lock(c)
        live=one(c,db.locked(select(ai_jobs).where(ai_jobs.c.id==job['id'])))
        if not live or live['token']!=job['token'] or live['status']!='running' or live['lease_until']<=now():return 'lease_lost'
        breaker=one(c,select(ai_circuit).where(ai_circuit.c.id==1))
        if breaker and breaker['blocked_until']>now():return 'circuit_open'
        db.insert_once(c,ai_budget,{'day':day,'calls':0},['day'])
        n=c.execute(update(ai_budget).where(ai_budget.c.day==day,ai_budget.c.calls<limit).values(calls=ai_budget.c.calls+1)).rowcount
        return 'ok' if n else 'daily_budget'

def breaker_result(db,ok):
    with db.tx(True) as c:
        db.platform_lock(c);db.insert_once(c,ai_circuit,{'id':1,'failures':0,'blocked_until':0},['id']);r=one(c,select(ai_circuit).where(ai_circuit.c.id==1));f=0 if ok else r['failures']+1
        c.execute(update(ai_circuit).where(ai_circuit.c.id==1).values(failures=f,blocked_until=now()+300 if f>=2 else 0))

def tool(db,job,name):
    """No tool-selected IDs, URL, SQL or arbitrary arguments. Scope comes from durable job."""
    if name not in TOOLS:raise ValueError('unknown tool')
    with db.tx() as c:
        i=one(c,select(incidents).where(incidents.c.id==job['incident_id'],incidents.c.tenant_id==job['tenant_id'],incidents.c.app_id==job['app_id']))
        if not i:raise ValueError('incident not found')
        m=one(c,select(monitors).where(monitors.c.id==i['monitor_id'],monitors.c.tenant_id==i['tenant_id'],monitors.c.app_id==i['app_id']))
        checks=rows(c,select(results).where(results.c.monitor_id==m['id'],results.c.tenant_id==i['tenant_id'],results.c.app_id==i['app_id'],results.c.slot<=i['opened_at']).order_by(results.c.slot.desc()).limit(20))
        if name=='get_monitor_status':return {'state':m['status'],'failure_threshold':m['failures_required'],'incident_open':i['resolved_at'] is None,'incident_reason':reason(i['reason'])}
        if name=='get_recent_checks':return [{'outcome':x['outcome'],'reason':reason(x['reason']),'status':x['http_status'],'latency_ms':x['latency_ms']} for x in checks[:10]]
        if name=='get_latency_statistics':
            vals=[x['latency_ms'] for x in checks if x['outcome']=='success' and x['latency_ms'] is not None];return {'sample_count':len(vals),'p50':percentile(vals,.5),'p95':percentile(vals,.95),'failures':sum(x['outcome']=='failure' for x in checks)}
        if name=='get_incident_timeline':return [{'event':x['kind'],'seconds_after_open':x['at']-i['opened_at']} for x in rows(c,select(events).where(events.c.incident_id==i['id'],events.c.tenant_id==i['tenant_id'],events.c.app_id==i['app_id']).order_by(events.c.at).limit(20))]
        if name=='search_runbooks':return [{'source_id':x['id'],'text':x['text']} for x in retrieve(c,owner(i),reason(i['reason'])+' incident recovery health latency',True)]
        if name=='get_previous_incidents':return [{'reason':reason(x['reason']),'duration_seconds':x['resolved_at']-x['opened_at'] if x['resolved_at'] else None} for x in rows(c,select(incidents).where(incidents.c.tenant_id==i['tenant_id'],incidents.c.app_id==i['app_id'],incidents.c.monitor_id==i['monitor_id'],incidents.c.id!=i['id'],incidents.c.opened_at<=i['opened_at']).order_by(incidents.c.opened_at.desc()).limit(10))]
        # Known same-app monitors only; no arbitrary outbound probe.
        return [{'state':x['status'],'enabled':x['enabled']} for x in rows(c,select(monitors).where(monitors.c.tenant_id==i['tenant_id'],monitors.c.app_id==i['app_id'],monitors.c.id!=m['id']).limit(10))]

def log_tool(db,job,name,payload):
    with db.tx(True) as c:
        live=one(c,db.locked(select(ai_jobs).where(ai_jobs.c.id==job['id'])))
        if not live or live['token']!=job['token'] or live['lease_until']<=now():raise ValueError('lease lost')
        c.execute(insert(tool_runs).values(id=uid(),**owner(job),job_id=job['id'],tool=name,at=now(),payload=json.dumps(payload)))

def finish_ai(db,job,payload,mode,error=None):
    with db.tx(True) as c:
        live=one(c,db.locked(select(ai_jobs).where(ai_jobs.c.id==job['id'])))
        if not live or live['token']!=job['token'] or live['status']!='running' or live['lease_until']<=now():return False
        if error and job['attempts']<3:
            delay=(86400-now()%86400+1) if error=='daily_budget' else 300*job['attempts']
            c.execute(update(ai_jobs).where(ai_jobs.c.id==job['id']).values(status='pending',available_at=now()+delay,error=error,token=None,lease_until=None));return True
        c.execute(insert(analyses).values(id=uid(),**owner(job),incident_id=job['incident_id'],job_id=job['id'],created_at=now(),mode=mode,payload=json.dumps(payload)))
        c.execute(update(ai_jobs).where(ai_jobs.c.id==job['id']).values(status='done',error=error,token=None,lease_until=None));return True
