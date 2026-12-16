"""Bounded synthetic concurrency benchmark (no network or production DB)."""
import tempfile,time,statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from sqlalchemy import insert,select
from pulsewatch.db import DB
from pulsewatch.schema import m,settings
from pulsewatch.hosted import admit

def main():
    with tempfile.TemporaryDirectory() as d:
        db=DB('sqlite:///'+str(Path(d)/'bench.db'));m.create_all(db.engine)
        with db.tx(True) as c:c.execute(insert(settings).values(id=1))
        def task(i):
            s=time.perf_counter();v=admit(db,'monitor',3600);return v,(time.perf_counter()-s)*1000
        start=time.perf_counter()
        with ThreadPoolExecutor(max_workers=8) as pool:out=list(pool.map(task,range(64)))
        elapsed=time.perf_counter()-start;lat=sorted(x[1] for x in out)
        assert sum(x[0] for x in out)==1
        print(f'Synthetic SQLite admission: 64 contenders / 8 threads, admitted=1, rejected=63, elapsed={elapsed:.3f}s, p50={statistics.median(lat):.2f}ms, p95={lat[60]:.2f}ms. Not production throughput.')
        db.engine.dispose()
if __name__=='__main__':main()
