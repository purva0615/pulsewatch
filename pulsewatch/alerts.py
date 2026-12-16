"""Durable Telegram outbox; external delivery is at-least-once, not exactly-once."""
import re, httpx
from sqlalchemy import select,update,insert,and_,or_
from .schema import outbox,deliveries
from .service import rows,one,uid,owner,now

def claim_alerts(db,limit=5,ts=None):
    ts=now() if ts is None else ts; claimed=[]
    with db.tx(True) as c:
        eligible=or_(and_(outbox.c.status=='pending',outbox.c.available_at<=ts),and_(outbox.c.status=='running',outbox.c.lease_until<=ts))
        for r in rows(c,db.locked(select(outbox).where(eligible).order_by(outbox.c.available_at).limit(limit),True)):
            if r['attempts']>=5:
                c.execute(update(outbox).where(outbox.c.id==r['id']).values(status='dead',last_error='attempt_limit',token=None,lease_until=None));continue
            token=uid(); n=r['attempts']+1
            c.execute(update(outbox).where(outbox.c.id==r['id']).values(status='running',token=token,attempts=n,lease_until=ts+60)); claimed.append({**r,'token':token,'attempts':n})
    return claimed

async def send_telegram(r,cfg):
    if not cfg.telegram_token:return False,'not_configured'
    if not re.fullmatch(r'[0-9]{5,20}:[A-Za-z0-9_-]{20,100}',cfg.telegram_token):return False,'invalid_configuration'
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8),follow_redirects=False,trust_env=False) as client:
            async with client.stream('POST',f'https://api.telegram.org/bot{cfg.telegram_token}/sendMessage',json={'chat_id':r['chat_id'],'text':r['message']}) as response:
                if response.status_code!=200:return False,f'http_{response.status_code}'
                data=bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data)>65536:return False,'response_too_large'
                import json
                return (True,'sent') if json.loads(data).get('ok') is True else (False,'telegram_rejected')
    except (httpx.HTTPError,ValueError,TypeError,AttributeError): return False,'delivery_error'

def finish_alert(db,r,success,reason,ts=None):
    ts=now() if ts is None else ts
    with db.tx(True) as c:
        live=one(c,db.locked(select(outbox).where(outbox.c.id==r['id'])))
        if not live or live['status']!='running' or live['token']!=r['token'] or live['lease_until']<=ts:return False
        status='sent' if success else 'dead' if live['attempts']>=5 else 'pending'
        c.execute(update(outbox).where(outbox.c.id==r['id']).values(status=status,available_at=ts+min(3600,30*2**(live['attempts']-1)),last_error=None if success else reason,token=None,lease_until=None))
        c.execute(insert(deliveries).values(id=uid(),**owner(r),outbox_id=r['id'],attempt=live['attempts'],at=ts,status='sent' if success else 'failed',reason=reason));return True
