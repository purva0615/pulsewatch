"""Explicit opt-in for public-demo gateway evidence only. Never print the key."""
from getpass import getpass
from pathlib import Path
from dotenv import set_key
from sqlalchemy import select
from pulsewatch.config import Config
from pulsewatch.db import DB
from pulsewatch.schema import apps,tenants

def main():
    cfg=Config.load();db=DB(cfg.db_url)
    with db.tx() as c:
        ids=c.execute(select(apps.c.id).select_from(apps.join(tenants,apps.c.tenant_id==tenants.c.id)).where(apps.c.name=='AI Gateway',tenants.c.name=='AI Gateway')).scalars().all()
    db.engine.dispose()
    if len(ids)!=1:raise SystemExit('Register actual AI Gateway monitor client first.')
    print('Create a distinct PulseWatch client key in AI Gateway. Verify free-only provider policy and quotas first. External AI uses sanitized public-demo evidence for the AI Gateway application ONLY.')
    if input('Type ENABLE to approve this limited data transmission, or press Enter to cancel: ')!='ENABLE':return
    key=getpass('Paste PulseWatch AI Gateway client key (hidden): ').strip()
    if len(key)<20 or len(key)>200 or any(x.isspace() for x in key):raise SystemExit('Invalid key format; nothing changed.')
    path=Path('.env');set_key(str(path),'PW_AI_GATEWAY_KEY',key);set_key(str(path),'PW_AI_PUBLIC_APP_IDS',ids[0]);set_key(str(path),'PW_AI_PUBLIC_DEMO','true')
    print('Configured privately. Restart API and AI worker. Select an incident and queue analysis in the Intelligence tab.')
if __name__=='__main__':main()
