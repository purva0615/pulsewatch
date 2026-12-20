from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import select,insert,update,func
import pytest,asyncio
from pulsewatch.schema import *
from pulsewatch.service import schedule,claim,finish,now,metrics,one,rows,uid,monowner,count_slots
from pulsewatch.probe import Observation,run_probe,probe
from pulsewatch.alerts import claim_alerts,finish_alert

FAIL=Observation('failure','unexpected_status',20,503)
OK=Observation('success','ok',10,200)
def monitor(db,mid):
    with db.tx() as c:return one(c,select(monitors).where(monitors.c.id==mid))
def cycle(db,ts,obs):
    assert schedule(db,ts)==1
    j=claim(db,5,ts)[0]
    assert finish(db,j,[obs],ts+1)
    return j

def test_health(env):
    c,_,_=env
    assert c.get('/health').json()['service']=='pulsewatch'
    assert c.get('/ready').status_code==200
    assert c.get('/api/apps').status_code==401

def test_isolation_and_viewer(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    assert len(c.get('/api/monitors',headers=ha).json())==1
    assert c.get('/api/monitors',headers=hb).json()==[]
    for path in ('analytics','checks','maintenance','rollups'):
        assert c.get(f'/api/monitors/{mid}/{path}',headers=hb).status_code==404
    assert c.patch(f'/api/monitors/{mid}/enabled',headers=hb,json={'enabled':False}).status_code==404
    assert c.post('/api/monitors',headers=hb,json={'app_id':a['app_id'],'name':'bad','url':'https://example.com'}).status_code==404
    key=c.post(f"/api/tenants/{a['tenant_id']}/keys",headers=ha,json={'app_id':a['app_id'],'role':'viewer'}).json()['api_key']; hv={'Authorization':'Bearer '+key}
    assert c.get('/api/monitors',headers=hv).status_code==200
    assert c.patch(f'/api/monitors/{mid}/enabled',headers=hv,json={'enabled':False}).status_code==403
    assert c.get('/api/tenants',headers=ha).status_code==403
    assert c.post(f"/api/tenants/{b['tenant_id']}/keys",headers=ha,json={'app_id':b['app_id']}).status_code==404

def test_key_rotation(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    kid=a['client']['id'];r=c.post(f'/api/keys/{kid}/rotate',headers=admin);assert r.status_code==200,r.text
    assert c.get('/api/me',headers=ha).status_code==401
    h={'Authorization':'Bearer '+r.json()['api_key']};assert c.get('/api/me',headers=h).status_code==200
    assert 'digest' not in c.get('/api/keys',headers=h).json()[0]
    assert c.delete('/api/keys/'+r.json()['id'],headers=admin).status_code==200
    assert c.get('/api/me',headers=h).status_code==401

def test_ssrf_validation(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    for url in ['https://127.0.0.1','https://example.com:8080','https://evil.example.com','http://example.com','https://example.com?token=x','https://example.com/#x']:
        assert c.post('/api/monitors',headers=ha,json={'app_id':a['app_id'],'name':'bad','url':url}).status_code==422

def test_lifecycle_and_alerts(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;t=monitor(db,mid)['next_due']
    for i,obs in enumerate([FAIL,FAIL,FAIL,OK,OK]):cycle(db,t+i*60,obs)
    inc=c.get('/api/incidents',headers=ha).json();assert len(inc)==1 and inc[0]['resolved_at'] is not None
    assert c.get('/api/incidents',headers=hb).json()==[]
    assert c.get(f"/api/incidents/{inc[0]['id']}/timeline",headers=hb).status_code==404
    assert len(c.get(f"/api/incidents/{inc[0]['id']}/timeline",headers=ha).json())==2
    assert len(c.get('/api/notifications',headers=ha).json())==2
    assert monitor(db,mid)['status']=='up'
    with db.tx() as conn:
        v=metrics(conn,monitor(db,mid),t,t+242,t+242)
        assert v['expected']==5 and v['successes']==2 and v['failures']==3 and v['availability']==40 and v['coverage']==100 and v['p95']==10
        assert v['mttr_seconds']==180
    alerts=claim_alerts(db,5,t+250);assert len(alerts)==2
    assert finish_alert(db,alerts[0],False,'http_429',t+251)
    assert finish_alert(db,alerts[1],True,'sent',t+251)
    assert claim_alerts(db,5,t+260)==[]
    nxt=claim_alerts(db,5,t+282);assert len(nxt)==1 and nxt[0]['attempts']==2
    assert finish_alert(db,nxt[0],True,'sent',t+283)
    assert len(c.get('/api/alert-deliveries',headers=ha).json())==3
    assert c.get('/api/alert-deliveries',headers=hb).json()==[]

def test_schedule_concurrency_and_fencing(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;t=monitor(db,mid)['next_due']
    with ThreadPoolExecutor(4) as pool:assert sum(pool.map(lambda _:schedule(db,t),range(4)))==1
    with ThreadPoolExecutor(4) as pool:claimed=[j for part in pool.map(lambda _:claim(db,5,t),range(4)) for j in part]
    assert len(claimed)==1;old=claimed[0];assert claim(db,5,t+44)==[]
    new=claim(db,5,t+45)[0];assert new['token']!=old['token']
    assert not finish(db,old,[FAIL],t+46)
    assert finish(db,new,[OK],t+46)
    assert not finish(db,new,[OK],t+47)
    with db.tx() as conn:assert conn.execute(select(func.count()).select_from(results)).scalar_one()==1

def test_unknown_gap_coverage(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;t=monitor(db,mid)['next_due']
    cycle(db,t,FAIL);cycle(db,t+180,FAIL)
    assert monitor(db,mid)['status']=='degraded' and not monitor(db,mid)['incident_open']
    with db.tx() as conn:
        v=metrics(conn,monitor(db,mid),t,t+181,t+181)
        assert v['expected']==4 and v['unknown']==2 and v['coverage']==50

def test_maintenance_overlap(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;t=monitor(db,mid)['next_due']
    for start,end in [(t+60,t+181),(t+120,t+240)]:
        assert c.post(f'/api/monitors/{mid}/maintenance',headers=ha,json={'start_at':start,'end_at':end,'reason':'upgrade'}).status_code==201
    cycle(db,t,OK);assert schedule(db,t+60)==0;assert schedule(db,t+120)==0;assert schedule(db,t+180)==0;cycle(db,t+240,OK)
    with db.tx() as conn:
        v=metrics(conn,monitor(db,mid),t,t+242,t+242)
        assert v['expected']==2 and v['coverage']==100

def test_pause_resume_inflight(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;t=monitor(db,mid)['next_due'];schedule(db,t);j=claim(db,5,t)[0]
    assert c.patch(f'/api/monitors/{mid}/enabled',headers=ha,json={'enabled':False}).status_code==200
    assert not finish(db,j,[FAIL],t+1)
    assert c.patch(f'/api/monitors/{mid}/enabled',headers=ha,json={'enabled':True}).status_code==200
    t2=monitor(db,mid)['next_due'];assert t2>t;cycle(db,t2,OK)

def test_expired_slot(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;t=monitor(db,mid)['next_due'];schedule(db,t);j=claim(db,5,t+30)[0]
    assert finish(db,j,[FAIL],t+61)
    with db.tx() as conn:assert one(conn,select(results))['outcome']=='unknown'

def test_db_constraint(seeded):
    from sqlalchemy.exc import IntegrityError
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    with pytest.raises(IntegrityError):
        with db.tx(True) as conn:conn.execute(insert(segments).values(id=uid(),tenant_id=b['tenant_id'],app_id=b['app_id'],monitor_id=mid,start_at=now(),interval=60))

def test_rate_limit(seeded,monkeypatch):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    import pulsewatch.main as main
    monkeypatch.setattr(main,'now',lambda:1800000000)
    with db.tx(True) as conn:
        conn.execute(insert(limits).values(actor=a['client']['id'],bucket=1800000000//60,count=119))
    assert c.get('/api/me',headers=ha).status_code==200
    assert c.get('/api/me',headers=ha).status_code==429
    assert c.get('/api/me',headers=hb).status_code==200

def test_retry_policy(env):
    _,_,cfg=env
    async def run():
        obs=iter([FAIL,OK]);a=await run_probe({'retries':2},cfg,lambda m,c: asyncio.sleep(0,result=next(obs)));assert a==[FAIL,OK]
        async def no(m,c):return Observation('unknown','unsafe_dns')
        a=await run_probe({'retries':2},cfg,no);assert len(a)==1
    asyncio.run(run())

def test_dns_pin_and_rejection(env,monkeypatch):
    _,_,cfg=env
    import pulsewatch.probe as p
    m={'url':'https://example.com/health','timeout':2,'expected_status':200,'contains':None}
    async def good(host,port):return ('8.8.8.8',)
    async def ex(url,host,ip,expected,contains):
        assert ip=='8.8.8.8' and host=='example.com';return 'success','ok',200
    monkeypatch.setattr(p,'resolve',good);monkeypatch.setattr(p,'exchange',ex)
    assert asyncio.run(p.probe(m,cfg)).outcome=='success'
    async def bad(host,port):raise ValueError('private')
    monkeypatch.setattr(p,'resolve',bad);assert asyncio.run(p.probe(m,cfg)).reason=='unsafe_dns'

def test_slot_math():
    assert count_slots(100,60,100,221)==3
    assert count_slots(100,60,101,160)==0
    assert count_slots(100,60,0,100)==0

def test_user_session_and_membership(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    r=c.post('/api/admin/users',headers=admin,json={'username':'viewer@example.com','tenant_id':a['tenant_id'],'role':'viewer'});assert r.status_code==201,r.text
    data=r.json();payload={'username':'viewer@example.com','tenant':'A','password':data['initial_password']}
    wrong=c.post('/api/login',json={**payload,'tenant':'B'});assert wrong.status_code==401
    r=c.post('/api/login',json=payload);assert r.status_code==200,r.text
    h={'Authorization':'Bearer '+r.json()['session_token']};assert c.get('/api/monitors',headers=h).json()[0]['id']==mid
    assert c.patch(f'/api/monitors/{mid}/enabled',headers=h,json={'enabled':False}).status_code==403
    assert c.post('/api/logout',headers=h).status_code==200;assert c.get('/api/me',headers=h).status_code==401
    r=c.post('/api/login',json=payload);h={'Authorization':'Bearer '+r.json()['session_token']}
    assert c.patch('/api/admin/memberships/'+data['membership_id'],headers=admin,json={'enabled':False}).status_code==200
    assert c.get('/api/me',headers=h).status_code==401
    assert c.post('/api/login',json=payload).status_code==401

def test_flapping_and_ack(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded;t=monitor(db,mid)['next_due']
    for i,obs in enumerate([FAIL,FAIL,OK,OK,FAIL,FAIL,OK,OK,FAIL,FAIL]):cycle(db,t+i*60,obs)
    data=c.get('/api/incidents',headers=ha).json();assert len(data)==3 and data[0]['flapping']
    iid=data[0]['id'];assert c.post(f'/api/incidents/{iid}/ack',headers=hb).status_code==404
    assert c.post(f'/api/incidents/{iid}/ack',headers=ha).status_code==200
    assert c.post(f'/api/incidents/{iid}/ack',headers=ha).status_code==200
    assert [x['kind'] for x in c.get(f'/api/incidents/{iid}/timeline',headers=ha).json()].count('incident.acknowledged')==1
    assert c.get('/api/alert-queue',headers=hb).json()==[]
    assert len(c.get('/api/alert-queue',headers=ha).json())==5

def test_http_exchange_pin_tls_and_redirect(env,monkeypatch):
    import pulsewatch.probe as p
    sent=[]
    class Writer:
        def write(self,b):sent.append(b)
        async def drain(self):pass
        def close(self):pass
    async def fake_connect(ip,port,ssl,server_hostname,limit):
        assert ip=='8.8.8.8' and port==443 and server_hostname=='example.com' and ssl.check_hostname
        r=asyncio.StreamReader(limit=limit);r.feed_data(b'HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\n\r\n');r.feed_eof();return r,Writer()
    monkeypatch.setattr(p.asyncio,'open_connection',fake_connect)
    assert asyncio.run(p.exchange('https://example.com/health','example.com','8.8.8.8',200,None))==('failure','redirect_blocked',302)
    assert sent==[b'GET /health HTTP/1.1\r\nHost: example.com\r\nUser-Agent: PulseWatch/1\r\nAccept: */*\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n']

def test_user_reset_invalidates_session(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    u=c.post('/api/admin/users',headers=admin,json={'username':'operatorA','tenant_id':a['tenant_id'],'role':'operator'}).json()
    payload={'username':'operatorA','tenant':'A','password':u['initial_password']}
    h={'Authorization':'Bearer '+c.post('/api/login',json=payload).json()['session_token']}
    assert c.get('/api/me',headers=h).status_code==200
    new=c.post('/api/admin/users/'+u['id']+'/reset-password',headers=admin).json()['initial_password']
    assert c.get('/api/me',headers=h).status_code==401
    assert c.post('/api/login',json=payload).status_code==401
    assert c.post('/api/login',json={**payload,'password':new}).status_code==200

def test_check_history_pagination(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    path=f'/api/monitors/{mid}/checks'
    assert c.get(path,headers=ha).status_code==200
    assert c.get(path,headers=ha).json()==[]
    t=monitor(db,mid)['next_due']
    cycle(db,t,OK)
    cycle(db,t+60,OK)
    for params in ({}, {'before':4102444800}, {'before':2147483647}, {'before':9223372036854775807}):
        r=c.get(path,headers=ha,params=params)
        assert r.status_code==200,r.text
        assert [x['slot'] for x in r.json()]==[t+60,t]
    r=c.get(path,headers=ha,params={'before':t+60,'limit':1})
    assert r.status_code==200,r.text
    assert [x['slot'] for x in r.json()]==[t]
    assert c.get(path,headers=ha,params={'before':0}).json()==[]
    assert c.get(path,headers=ha,params={'before':9223372036854775808}).status_code==422
    assert c.get(path,headers=hb).status_code==404
