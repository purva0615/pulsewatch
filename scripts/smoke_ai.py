import httpx
from pulsewatch.config import Config

def main():
    cfg=Config.load();h={'Authorization':'Bearer '+cfg.admin_token}
    with httpx.Client(base_url='http://127.0.0.1:8001',timeout=15,trust_env=False) as c:
        r=c.get('/health');r.raise_for_status();assert r.json()['stage']in ('package2','package3');print('Package 2 API health PASS')
        r=c.get('/ready');r.raise_for_status()
        r=c.get('/');r.raise_for_status();assert '<div id="root">' in r.text
        for k in ('status','jobs','analyses','anomalies','runbooks'):
            r=c.get('/api/intelligence/'+k,headers=h);r.raise_for_status();print(k,'PASS',len(r.json()))
        # Independent diagnostic: safe fixed endpoint, no retry or inference. Cold starts may still fail.
        try:
            r=httpx.get('https://portfolio-ai-gateway-h5g3.onrender.com/health',timeout=75,follow_redirects=False,trust_env=False);print('Gateway direct HTTPS health status:',r.status_code)
        except httpx.HTTPError as e:print('Gateway direct HTTPS diagnostic:',type(e).__name__)
        print('Direct diagnostic is not a successful PulseWatch probe or LLM call; inspect monitoring history separately.')
if __name__=='__main__':main()
