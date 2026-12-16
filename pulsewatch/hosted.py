"""Authenticated, bounded hosted batches. No continuous polling on free hosting."""
import os,hmac,asyncio,logging
from fastapi import Request,HTTPException
from .schema import limits
from .service import now
from .worker import tick,retention
from .ai_worker import tick as intelligence_tick
log=logging.getLogger(__name__)

def admit(db,kind,ts=None):
    # Store epoch minutes so existing retention can prune these rows too.
    ts=now() if ts is None else ts
    bucket=(ts//3600)*60
    with db.tx(True) as c:
        return bool(db.insert_once(c,limits,{'actor':'hosted:'+kind,'bucket':bucket,'count':1},['actor','bucket']))

def attach_hosted(app):
    @app.post('/internal/batch/{kind}')
    async def batch(kind:str,request:Request):
        cfg=request.app.state.cfg;db=request.app.state.db
        secret=os.getenv('PW_CRON_TOKEN','')
        token=request.headers.get('authorization','')
        if cfg.environment!='production' or len(secret)<32 or not hmac.compare_digest(token.encode(),('Bearer '+secret).encode()):
            raise HTTPException(404,'Not found')
        if kind not in ('monitor','ai','retention'):raise HTTPException(404,'Not found')
        minute=now()%3600//60
        if (kind=='monitor' and minute>=5) or (kind=='ai' and not 10<=minute<15) or (kind=='retention' and not 20*60<=now()%86400<25*60):raise HTTPException(409,'Outside scheduled batch window')
        if not await asyncio.to_thread(admit,db,kind):return {'status':'already_admitted','kind':kind}
        try:
            if kind=='monitor':
                stats=await tick(db,cfg,grace=300)
                if stats['errors']:raise RuntimeError('batch write failed')
                return {'status':'completed','kind':kind,**stats}
            if kind=='ai':await intelligence_tick(db,os.getenv('PW_AI_GATEWAY_KEY',''))
            else:await asyncio.to_thread(retention,db)
            return {'status':'completed','kind':kind}
        except Exception:
            log.error('Hosted %s batch failed; durable jobs retain lease recovery',kind)
            raise HTTPException(503,'Batch failed; inspect logs')
