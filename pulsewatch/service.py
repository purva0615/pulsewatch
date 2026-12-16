"""Transactional domain operations, persistent job leases and tenant-scoped reads."""
import time, uuid, math
from dataclasses import dataclass
from sqlalchemy import select,update,insert,delete,func,and_,or_
from .schema import *
from .domain import State,Status,Outcome,Policy,Event,apply
from .security import issue_key,key_digest
from .probe import Observation

def now(): return int(time.time())
def uid(): return str(uuid.uuid4())
def rows(c,s): return [dict(x) for x in c.execute(s).mappings()]
def one(c,s):
    x=c.execute(s).mappings().first(); return dict(x) if x else None
class Missing(Exception): pass
class Conflict(Exception): pass
@dataclass(frozen=True)
class Actor:
    id:str; role:str; tenant_id:str|None=None; app_id:str|None=None; session_id:str|None=None
    @property
    def admin(self): return self.role=='admin'

def scope(t,a):
    q=[]
    if not a.admin: q.append(t.c.tenant_id==a.tenant_id)
    if a.app_id is not None: q.append(t.c.app_id==a.app_id)
    return q

def get(c,db,t,a,id,lock=False):
    stmt=select(t).where(t.c.id==id,*scope(t,a)); obj=one(c,db.locked(stmt) if lock else stmt)
    if not obj: raise Missing('Resource not found')
    return obj

def owner(r): return {'tenant_id':r['tenant_id'],'app_id':r['app_id']}
def monowner(r): return {**owner(r),'monitor_id':r['id']}
def record(c,a,action,obj,tenant=None,app=None,ts=None):
    c.execute(insert(audit).values(id=uid(),tenant_id=tenant if tenant is not None else a.tenant_id,app_id=app if app is not None else a.app_id,actor=a.id,action=action,object_id=obj,at=now() if ts is None else ts))
def issue(c,cfg,a,tenant,app,role):
    raw=issue_key(); kid=uid(); c.execute(insert(keys).values(id=kid,tenant_id=tenant,app_id=app,role=role,digest=key_digest(raw,cfg.pepper),prefix=raw[:12],created_at=now()))
    record(c,a,'key.issue',kid,tenant,app);return {'id':kid,'api_key':raw,'role':role,'tenant_id':tenant,'app_id':app}

def maintenance(c,m,slot): return bool(c.execute(select(windows.c.id).where(windows.c.monitor_id==m['id'],windows.c.start_at<=slot,windows.c.end_at>slot).limit(1)).first())
def transition(c,m,slot,outcome,reason,ts):
    state=State(Status(m['status']),m['failures'],m['successes'],m['incident_open'],m['last_slot'])
    tr=apply(state,slot,Outcome(outcome),Policy(m['failures_required'],m['successes_required']),interval_slots=m['interval'])
    if not tr.accepted: return
    s=tr.state
    c.execute(update(monitors).where(monitors.c.id==m['id']).values(status=s.status.value,failures=s.failures,successes=s.successes,last_slot=s.last_slot,incident_open=s.incident_open))
    if tr.event is None: return
    kind=tr.event.value
    if tr.event==Event.OPEN:
        iid=uid(); previous=c.execute(select(func.count()).select_from(incidents).where(incidents.c.monitor_id==m['id'],incidents.c.opened_at>=ts-3600)).scalar_one()
        c.execute(insert(incidents).values(id=iid,**monowner(m),opened_at=ts,reason=reason,flapping=previous>=2))
    else:
        old=one(c,select(incidents).where(incidents.c.monitor_id==m['id'],incidents.c.resolved_at.is_(None)))
        if not old: raise RuntimeError('Incident invariant violated')
        iid=old['id']; c.execute(update(incidents).where(incidents.c.id==iid).values(resolved_at=ts))
    c.execute(insert(events).values(id=uid(),**owner(m),incident_id=iid,kind=kind,at=ts,detail=reason))
    if tr.event==Event.OPEN and previous>=2:
        c.execute(insert(events).values(id=uid(),**owner(m),incident_id=iid,kind='incident.flapping',at=ts,detail='Third or later incident in 1 hour'))
    if m['alert_enabled']:
        msg=f"{kind}: {m['name']} ({reason})"[:300]; nid=uid()
        c.execute(insert(notifications).values(id=nid,**owner(m),incident_id=iid,kind=kind,message=msg,created_at=ts))
        chat=c.execute(select(tenants.c.telegram_chat).where(tenants.c.id==m['tenant_id'])).scalar_one()
        if chat: c.execute(insert(outbox).values(id=uid(),**owner(m),notification_id=nid,chat_id=chat,message=msg,status='pending',available_at=ts,attempts=0))

def schedule(db,ts=None,limit=100,grace=90):
    ts=now() if ts is None else ts
    count=0
    with db.tx(True) as c:
        ms=rows(c,db.locked(select(monitors).where(monitors.c.enabled.is_(True),monitors.c.next_due<=ts).order_by(monitors.c.next_due).limit(limit),True))
        for m in ms:
            if c.execute(select(jobs.c.id).where(jobs.c.monitor_id==m['id'],jobs.c.status.in_(['pending','running'])).limit(1)).first(): continue
            slot=m['next_due']+((ts-m['next_due'])//m['interval'])*m['interval']; deadline=slot+min(m['interval'],grace)
            c.execute(update(monitors).where(monitors.c.id==m['id']).values(next_due=slot+m['interval']))
            if maintenance(c,m,slot) or ts>=deadline:
                transition(c,m,slot,'unknown','maintenance_or_missed',ts); continue
            if m['last_slot']>=0 and slot>m['last_slot']+m['interval']:
                transition(c,m,slot-m['interval'],'unknown','schedule_gap',ts)
            c.execute(insert(jobs).values(id=uid(),**monowner(m),slot=slot,deadline=deadline,status='pending',claims=0)); count+=1
    return count

def claim(db,limit=5,ts=None):
    ts=now() if ts is None else ts; out=[]
    with db.tx(True) as c:
        db.platform_lock(c)
        active=rows(c,select(jobs.c.tenant_id,func.count().label('n')).where(jobs.c.status=='running',jobs.c.lease_until>ts).group_by(jobs.c.tenant_id))
        counts={x['tenant_id']:x['n'] for x in active}; available=max(0,limit-sum(counts.values()))
        if not available:return out
        eligible=or_(jobs.c.status=='pending',and_(jobs.c.status=='running',jobs.c.lease_until<=ts))
        per_tenant=max(1,(limit+1)//2)
        for j in rows(c,db.locked(select(jobs).where(eligible).order_by(jobs.c.slot).limit(100),True)):
            if len(out)>=available:break
            if counts.get(j['tenant_id'],0)>=per_tenant:continue
            token=uid(); c.execute(update(jobs).where(jobs.c.id==j['id']).values(status='running',token=token,lease_until=ts+45,claims=j['claims']+1)); out.append({**j,'token':token,'claims':j['claims']+1})
            counts[j['tenant_id']]=counts.get(j['tenant_id'],0)+1
    return out

def job_monitor(db,j):
    with db.tx() as c: return one(c,select(monitors).where(monitors.c.id==j['monitor_id']))

def finish(db,j,observations,ts=None):
    ts=now() if ts is None else ts
    with db.tx(True) as c:
        m=one(c,db.locked(select(monitors).where(monitors.c.id==j['monitor_id'])))
        live=one(c,db.locked(select(jobs).where(jobs.c.id==j['id'])))
        if not m or not live or live['status']!='running' or live['token']!=j['token'] or live['lease_until']<=ts: return False
        if not m['enabled'] or j['slot']<=m['last_slot']:
            c.execute(update(jobs).where(jobs.c.id==j['id']).values(status='cancelled')); return False
        final=observations[-1] if observations else Observation('unknown','worker_error')
        if ts>=live['deadline'] or maintenance(c,m,j['slot']): final=Observation('unknown','late_or_maintenance')
        rid=uid(); c.execute(insert(results).values(id=rid,**monowner(m),slot=j['slot'],finished_at=ts,outcome=final.outcome,reason=final.reason,latency_ms=final.latency_ms,http_status=final.http_status))
        for n,o in enumerate(observations,1): c.execute(insert(attempts).values(id=uid(),result_id=rid,**monowner(m),number=n,outcome=o.outcome,reason=o.reason,latency_ms=o.latency_ms,http_status=o.http_status))
        transition(c,m,j['slot'],final.outcome,final.reason,ts)
        c.execute(update(jobs).where(jobs.c.id==j['id']).values(status='done',token=None,lease_until=None)); return True

def toggle(c,db,m,enabled,ts,align_hour=False):
    if m['enabled']==enabled: return
    if not enabled:
        ts=max(ts,m['last_slot']+1)
        c.execute(update(segments).where(segments.c.monitor_id==m['id'],segments.c.end_at.is_(None)).values(end_at=ts))
        c.execute(update(jobs).where(jobs.c.monitor_id==m['id'],jobs.c.status.in_(['pending','running'])).values(status='cancelled',token=None,lease_until=None))
    else:
        last_job=c.execute(select(func.max(jobs.c.slot)).where(jobs.c.monitor_id==m['id'])).scalar_one()
        previous_end=c.execute(select(func.max(segments.c.end_at)).where(segments.c.monitor_id==m['id'])).scalar_one()
        ts=max(ts,m['last_slot']+1,(last_job+1) if last_job is not None else 0,previous_end or 0)
        if align_hour: ts=((ts+3599)//3600)*3600
        c.execute(insert(segments).values(id=uid(),**monowner(m),start_at=ts,end_at=None,interval=m['interval']))
    c.execute(update(monitors).where(monitors.c.id==m['id']).values(enabled=enabled,next_due=ts,status='unknown',failures=0,successes=0))

def count_slots(anchor,interval,start,end):
    if end<=start: return 0
    return max(0,-(-(end-anchor)//interval)-max(0,-(-(start-anchor)//interval)))

def merge_windows(items):
    merged=[]
    for start,end in sorted(items):
        if merged and start<=merged[-1][1]: merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
        else: merged.append((start,end))
    return merged

def percentile(vals,p):
    if not vals:return None
    x=sorted(vals); return round(x[max(0,math.ceil(len(x)*p)-1)],2)

def metrics(c,m,start,end,ts=None):
    ts=now() if ts is None else ts; end=min(end,ts+1)
    ss=rows(c,select(segments).where(segments.c.monitor_id==m['id'],segments.c.start_at<end,or_(segments.c.end_at.is_(None),segments.c.end_at>start)))
    ws=merge_windows([(x['start_at'],x['end_at']) for x in rows(c,select(windows).where(windows.c.monitor_id==m['id'],windows.c.start_at<end,windows.c.end_at>start))])
    expected=0
    for s in ss:
        lo=max(start,s['start_at']); hi=min(end,s['end_at'] if s['end_at'] is not None else end)
        expected+=count_slots(s['start_at'],s['interval'],lo,hi)
        expected-=sum(count_slots(s['start_at'],s['interval'],max(lo,a),min(hi,b)) for a,b in ws)
    r=rows(c,select(results).where(results.c.monitor_id==m['id'],results.c.slot>=start,results.c.slot<end).order_by(results.c.slot))
    r=[x for x in r if not any(a<=x['slot']<b for a,b in ws)]
    successes=sum(x['outcome']=='success' for x in r); failures=sum(x['outcome']=='failure' for x in r); observed=successes+failures
    lat=[x['latency_ms'] for x in r if x['latency_ms'] is not None and x['outcome']=='success']
    inc=rows(c,select(incidents).where(incidents.c.monitor_id==m['id'],incidents.c.opened_at<end,or_(incidents.c.resolved_at.is_(None),incidents.c.resolved_at>start)))
    closed=[x['resolved_at']-x['opened_at'] for x in inc if x['resolved_at'] is not None and start<=x['resolved_at']<end]
    reasons={}
    for x in r:
        if x['outcome']=='failure': reasons[x['reason']]=reasons.get(x['reason'],0)+1
    return {'expected':expected,'successes':successes,'failures':failures,'unknown':max(0,expected-observed),'availability':round(100*successes/observed,2) if observed else None,'coverage':round(100*observed/expected,2) if expected else None,'p50':percentile(lat,.5),'p95':percentile(lat,.95),'p99':percentile(lat,.99),'mttr_seconds':round(sum(closed)/len(closed),2) if closed else None,'incident_seconds_in_range':sum(max(0,min(end,x['resolved_at'] if x['resolved_at'] is not None else end)-max(start,x['opened_at'])) for x in inc),'failure_distribution':reasons}

def rollup_day(db,day):
    if day%86400 or day+86400+90>now(): raise ValueError('Only completed UTC days')
    with db.tx(True) as c:
        db.platform_lock(c)
        for m in rows(c,select(monitors).where(monitors.c.created_at<day+86400)):
            if c.execute(select(rollups.c.id).where(rollups.c.monitor_id==m['id'],rollups.c.day==day)).first(): continue
            v=metrics(c,m,day,day+86400); c.execute(insert(rollups).values(id=uid(),**monowner(m),day=day,**{k:v[k] for k in ('expected','successes','failures','p50','p95','p99')}))
