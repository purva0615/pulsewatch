from concurrent.futures import ThreadPoolExecutor
from pulsewatch.hosted import admit
from pulsewatch.service import schedule,now
from sqlalchemy import select
from pulsewatch.schema import jobs,monitors,limits

def test_hosted_batch_disabled_locally(env,monkeypatch):
    c,db,cfg=env;monkeypatch.setenv('PW_CRON_TOKEN','x'*40)
    assert c.post('/internal/batch/monitor',headers={'Authorization':'Bearer '+'x'*40}).status_code==404

def test_atomic_hourly_admission(env):
    c,db,cfg=env
    with ThreadPoolExecutor(max_workers=4) as pool:
        values=list(pool.map(lambda _:admit(db,'monitor',3600),range(8)))
    assert sum(values)==1
    assert not admit(db,'monitor',3601)
    assert admit(db,'ai',3600)
    assert not admit(db,'ai',3650)
    assert admit(db,'monitor',7200)
    with db.tx() as conn:
        assert sorted(conn.execute(select(limits.c.actor,limits.c.bucket)).all())==[('hosted:ai',60),('hosted:monitor',60),('hosted:monitor',120)]

def test_hosted_grace(seeded):
    c,db,cfg,admin,a,ha,b,hb,mid=seeded
    # existing local interval 60 bounds grace; hosted 3600 uses 300.
    from sqlalchemy import update
    with db.tx(True) as conn:conn.execute(update(monitors).where(monitors.c.id==mid).values(interval=3600,next_due=3600))
    assert schedule(db,ts=3720,grace=300)==1
    with db.tx() as conn:assert conn.execute(select(jobs.c.deadline)).scalar_one()==3900
