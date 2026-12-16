"""Register the actual deployed AI Gateway and its /health, /ready targets locally.
No outbound monitoring occurs in this script. Worker executes probes afterward.
"""
import argparse,os,sys
from pathlib import Path
from sqlalchemy import select
import httpx
from pulsewatch.config import Config
HOST='https://portfolio-ai-gateway-h5g3.onrender.com'
def main():
    p=argparse.ArgumentParser();p.add_argument('--interval',type=int,default=3600);p.add_argument('--hosted',action='store_true');args=p.parse_args()
    if not 60<=args.interval<=86400:raise SystemExit('Interval must be 60..86400 seconds')
    if args.hosted:
        from getpass import getpass
        import re
        base=input('Hosted PulseWatch URL: ').strip().rstrip('/')
        if not re.fullmatch(r'https://[a-z0-9-]+\.onrender\.com',base):raise SystemExit('Use own HTTPS Render URL')
        h={'Authorization':'Bearer '+getpass('Hosted PulseWatch admin token: ')}
    else:
        cfg=Config.load();base='http://127.0.0.1:8001';h={'Authorization':'Bearer '+cfg.admin_token}
    def request(method,path,json=None):
        r=httpx.request(method,base+path,headers=h,json=json,timeout=75,trust_env=False,follow_redirects=False);r.raise_for_status();return r.json()
    matches=[x for x in request('GET','/api/tenants') if x['name']=='AI Gateway']
    p=Path('data/hosted-gateway-client-key.txt' if args.hosted else 'data/gateway-client-key.txt');p.parent.mkdir(exist_ok=True)
    if matches:
        tid=matches[0]['id'];apps=[x for x in request('GET','/api/apps') if x['tenant_id']==tid and x['name']=='AI Gateway'];
        if not apps:raise SystemExit('Tenant exists without expected application. Use administration dashboard.')
        aid=apps[0]['id']
        if not p.exists():print('Client already registered. Issue a new app-scoped key in Access if needed.')
    else:
        if p.exists():raise SystemExit('Existing client key file without tenant; move it privately before registering.')
        x=request('POST','/api/admin/register',{'tenant':'AI Gateway','application':'AI Gateway'});tid=x['tenant_id'];aid=x['app_id']
        with p.open('x') as f:f.write(x['client']['api_key']+'\n')
        print('Client key saved privately in',p,'(gitignored).')
    existing={x['url'] for x in request('GET','/api/monitors') if x['app_id']==aid}
    for path in ('/health','/ready'):
        if HOST+path not in existing:request('POST','/api/monitors',{'app_id':aid,'name':'AI Gateway '+path[1:],'url':HOST+path,'interval':args.interval,'timeout':10,'retries':1})
    print('Actual AI Gateway tenant and two monitoring targets registered in PulseWatch. Live checks require running the worker.')
if __name__=='__main__':main()
