"""Fail closed before exposing a production listener; no background polling."""
import os,hmac
import uvicorn
from alembic.config import Config as AlembicConfig
from alembic import command
from .config import Config

def main():
    cfg=Config.load(); token=os.getenv('PW_CRON_TOKEN','')
    if cfg.environment!='production' or len(token)<32 or token in (cfg.admin_token,cfg.pepper.decode()):raise SystemExit('Production requires independent PW_CRON_TOKEN and production config')
    command.upgrade(AlembicConfig('alembic.ini'),'head')
    uvicorn.run('pulsewatch.main:app',host='0.0.0.0',port=int(os.getenv('PORT','8001')),workers=1,proxy_headers=False,access_log=False,limit_concurrency=30)
if __name__=='__main__':main()
