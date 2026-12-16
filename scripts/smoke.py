"""Live local API smoke check (no credentials printed). Registers real gateway targets.
A failed/unknown external check is reported, not turned into a synthetic success.
"""
import subprocess,sys,time
from pathlib import Path
import httpx
from pulsewatch.config import Config

def main():
    cfg=Config.load();base='http://127.0.0.1:8001'
    with httpx.Client(base_url=base,timeout=10,trust_env=False) as client:
        for path in ('/health','/ready'):
            r=client.get(path);r.raise_for_status();print(path,r.json(),flush=True)
        r=client.get('/');r.raise_for_status();assert '<div id="root">' in r.text, 'Frontend build not being served (restart API after build)';print('Dashboard index: served')
        subprocess.run([sys.executable,'-m','scripts.register_gateway','--interval','3600'],check=True)
        h={'Authorization':'Bearer '+cfg.admin_token}
        apps=client.get('/api/apps',headers=h);apps.raise_for_status();aid=next(a['id'] for a in apps.json() if a['name']=='AI Gateway')
        ms=client.get('/api/monitors',headers=h);ms.raise_for_status();targets=[x for x in ms.json() if x['app_id']==aid]
        assert len(targets)>=2
        p=Path('data/gateway-client-key.txt')
        if p.exists():
            hc={'Authorization':'Bearer '+p.read_text().strip()};r=client.get('/api/monitors',headers=hc)
            if r.status_code==401:print('Client key file stale: issue new key; client smoke pending')
            else:
                r.raise_for_status();assert all(m['app_id']==aid for m in r.json()) and len(r.json())>=2;print('AI Gateway client-scoped API: PASS')
        else:print('Client key file unavailable; client smoke pending')
        end=time.monotonic()+75
        while True:
            seen=0
            for m in targets:
                r=client.get(f"/api/monitors/{m['id']}/checks?limit=1",headers=h);r.raise_for_status();checks=r.json()
                if checks:seen+=1
            if seen==len(targets) or time.monotonic()>=end:break
            time.sleep(3)
        for m in targets:
            r=client.get(f"/api/monitors/{m['id']}/checks?limit=1",headers=h);r.raise_for_status();data=r.json()
            if data:
                v=data[0];print(m['name'], 'slot=',v['slot'],'outcome=',v['outcome'],'reason=',v['reason'],'HTTP=',v['http_status'],'latency_ms=',v['latency_ms'])
            else:print(m['name'], 'NO OBSERVATION (worker not running, missed slot or delayed)')
        print('Live observation persistence:', 'PASS' if seen==len(targets) else 'PENDING/FAIL: missing observation')
        print('External target availability is separate from local smoke test success.')
        if seen!=len(targets):raise SystemExit(2)
if __name__=='__main__':main()
