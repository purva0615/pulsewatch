import asyncio,logging, argparse
from sqlalchemy import select,delete,func,or_
from .config import Config
from .db import DB
from .service import schedule,claim,job_monitor,finish,now,rollup_day
from .probe import run_probe,Observation
from .alerts import claim_alerts,send_telegram,finish_alert
from .schema import jobs,results,rollups,limits,monitors,sessions
log=logging.getLogger('pulsewatch.worker')

async def execute(db,cfg,j):
    m=await asyncio.to_thread(job_monitor,db,j)
    if not m or not m['enabled'] or j['deadline']<=now() or j['claims']>3: obs=[Observation('unknown','expired_or_exhausted')]
    else:
        try:
            async with asyncio.timeout(min(35,max(.01,j['deadline']-now()))): obs=await run_probe(m,cfg)
        except TimeoutError:obs=[Observation('unknown','job_deadline')]
        except Exception:obs=[Observation('unknown','worker_error')];log.exception('Probe execution failed (job %s)',j['id'])
    return await asyncio.to_thread(finish,db,j,obs)

async def deliver(db,cfg,r):
    try:
        async with asyncio.timeout(12): success,reason=await send_telegram(r,cfg)
    except Exception: success,reason=False,'delivery_error'
    return await asyncio.to_thread(finish_alert,db,r,success,reason)

async def tick(db,cfg,grace=90):
    n=await asyncio.to_thread(schedule,db,grace=grace)
    j=await asyncio.to_thread(claim,db,cfg.concurrency)
    # Separate queues; failed alerts cannot block future monitor work beyond bounded batch duration.
    a=await asyncio.to_thread(claim_alerts,db,5)
    output=await asyncio.gather(*(execute(db,cfg,x) for x in j),*(deliver(db,cfg,x) for x in a),return_exceptions=True)
    failed=sum(isinstance(x,BaseException) for x in output)
    if failed:log.error('Batch contained %s failed writes; leases allow retry',failed)
    return {'scheduled':n,'claimed':len(j),'alerts':len(a),'completed':sum(x is True for x in output),'errors':failed}

def retention(db):
    today=now()//86400*86400
    # Roll up every complete day of the raw retention window, including gaps.
    for day in range(today-31*86400,today,86400):rollup_day(db,day)
    with db.tx(True) as c:
        c.execute(delete(results).where(results.c.slot<today-30*86400))
        c.execute(delete(jobs).where(jobs.c.slot<today-30*86400,jobs.c.status.in_(['done','cancelled'])))
        c.execute(delete(rollups).where(rollups.c.day<today-90*86400))
        c.execute(delete(limits).where(limits.c.bucket<now()//60-2))
        c.execute(delete(sessions).where(sessions.c.expires_at<now()-86400))

async def loop(db,cfg,once):
    last_day=-1
    while True:
        try:
            stats=await tick(db,cfg)
            if stats['claimed'] or stats['alerts']:log.info('batch %s',stats)
            day=now()//86400
            if not once and day!=last_day and now()%86400>=120:
                await asyncio.to_thread(retention,db);last_day=day
        except Exception:
            log.exception('Worker batch failed')
            if once:raise
        if once:return
        await asyncio.sleep(cfg.poll)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s %(message)s')
    cfg=Config.load();db=DB(cfg.db_url)
    try:asyncio.run(loop(db,cfg,args.once))
    except KeyboardInterrupt:pass
    finally:db.engine.dispose()
if __name__=='__main__': main()
