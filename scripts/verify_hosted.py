"""Read-only hosted evidence, plus an explicitly approved single gateway inference.
No secrets in reports; never print provider body. No automatic retries.
"""
from getpass import getpass
from pathlib import Path
from datetime import datetime, timezone
import re, httpx, json
GATEWAY='https://portfolio-ai-gateway-h5g3.onrender.com'

def main():
    path=Path.home()/'Downloads'/'PulseWatch-Package-3-verification.txt'
    lines=[]
    def report(*parts):
        s=' '.join(map(str,parts)); print(s);lines.append(s)
    base=input('Hosted PulseWatch URL (Enter to skip): ').strip().rstrip('/')
    report('Hosted verification UTC',datetime.now(timezone.utc).isoformat())
    if base:
        if not re.fullmatch(r'https://[a-z0-9-]+\.onrender\.com',base):raise SystemExit('Invalid hosted URL')
        admin=getpass('Hosted PulseWatch admin token: ')
        keyfile=Path('data/hosted-gateway-client-key.txt');key=keyfile.read_text().strip() if keyfile.exists() else getpass('Hosted AI Gateway tenant key (Enter if not registered): ')
        with httpx.Client(base_url=base,timeout=75,trust_env=False,follow_redirects=False) as c:
            def get(p,token=''):
                try:
                    r=c.get(p,headers={'Authorization':'Bearer '+token} if token else {});return r.status_code,r.json() if r.headers.get('content-type','').startswith('application/json') else None
                except (httpx.HTTPError,ValueError) as e:return type(e).__name__,None
            for p in ('/health','/ready','/'):
                code,obj=get(p);report(p,code,'PASS' if code==200 else 'FAIL')
            code,ms=get('/api/monitors',admin);report('Admin monitors',code,len(ms) if isinstance(ms,list) else 0)
            if key:
                code,own=get('/api/monitors',key);report('Client monitors',code,len(own) if isinstance(own,list) else 0)
                if isinstance(own,list):
                    for m in own:
                        if m.get('url') not in (GATEWAY+'/health',GATEWAY+'/ready'):continue
                        code,checks=get('/api/monitors/'+m['id']+'/checks',key)
                        report(m['url'].rsplit('/',1)[-1],code,'observations',len(checks) if isinstance(checks,list) else 0)
                        if isinstance(checks,list) and checks:
                            x=checks[0];report('Latest observation',x.get('outcome'),x.get('reason'),x.get('http_status'),x.get('latency_ms'))
                    if isinstance(ms,list):
                        other=[m for m in ms if m['id'] not in {x['id'] for x in own}]
                        if other:report('Cross-tenant denial',get('/api/monitors/'+other[0]['id']+'/checks',key)[0])
                        else:report('Cross-tenant hosted check PENDING: register second real client later')
            for p in ('jobs','analyses','runbooks','anomalies'):
                code,x=get('/api/intelligence/'+p,admin);report('Intelligence',p,code,len(x) if isinstance(x,list) else 0)
                if p=='analyses' and isinstance(x,list):report('Gateway-mode analyses',sum(y.get('mode')=='gateway' for y in x))
            code,x=get('/api/alert-deliveries',admin);report('Telegram sent deliveries',sum(y.get('status')=='sent' for y in x) if isinstance(x,list) else 'UNKNOWN',code)
            report('Unauthenticated scheduler denial', end_status(c))
    else:report('Hosted checks PENDING')
    try:
        r=httpx.get(GATEWAY+'/health',timeout=75,trust_env=False,follow_redirects=False);report('Direct gateway health',r.status_code)
    except httpx.HTTPError as e:report('Direct gateway health',type(e).__name__)
    report('Direct health does not prove a PulseWatch check succeeded.')
    # Separate direct API contract smoke, not agent evidence. Counts against gateway quotas.
    if input('After checking free-only policy and budget, type FREE to spend one direct gateway call (or Enter to skip): ')=='FREE':
        key=getpass('Dedicated PulseWatch AI Gateway key: ')
        try:
            r=httpx.post(GATEWAY+'/v1/chat/completions',headers={'Authorization':'Bearer '+key},json={'model':'auto','messages':[{'role':'user','content':'Synthetic smoke test: respond with OK.'}],'max_tokens':16,'stream':False},timeout=75,trust_env=False,follow_redirects=False)
            valid=r.status_code==200 and bool(r.json().get('choices'))
            report('Direct gateway API inference',r.status_code,'PASS (check provider identity in gateway telemetry)' if valid else 'FAIL')
        except (httpx.HTTPError,ValueError) as e:report('Direct gateway API inference',type(e).__name__)
    else:report('Direct inference PENDING')
    report('Review CI, scheduler logs, gateway telemetry and actual delivery separately. No automatic success claim.')
    with path.open('a',encoding='utf-8') as f:f.write('\n'+'\n'.join(lines)+'\n')
    print('Report appended to Downloads.')

def end_status(c):
    try:return c.post('/internal/batch/monitor').status_code
    except httpx.HTTPError as e:return type(e).__name__
if __name__=='__main__':main()
