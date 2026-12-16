import os,pytest
from sqlalchemy import insert
from fastapi.testclient import TestClient
from pulsewatch.config import Config
from pulsewatch.db import DB
from pulsewatch.schema import m,settings
from pulsewatch.main import make_app

@pytest.fixture
def env(tmp_path):
    # Optional dedicated disposable PostgreSQL database, never use production.
    url=os.environ.get('PW_TEST_DATABASE_URL') or f'sqlite:///{tmp_path}/test.db'
    if not url.startswith('sqlite:'):
        from sqlalchemy.engine import make_url
        assert url.startswith('postgresql+psycopg:') and make_url(url).database.endswith('_test'), 'Use a dedicated database ending _test (destructive tests)'
    cfg=Config(url,'A'*43,b'B'*43,('example.com','portfolio-ai-gateway-h5g3.onrender.com'))
    db=DB(url)
    if not db.sqlite:
        from sqlalchemy import inspect
        assert not inspect(db.engine).get_table_names(), 'Test DB must initially be empty'
    m.create_all(db.engine)
    with db.tx(True) as c:c.execute(insert(settings).values(id=1))
    try:
        with TestClient(make_app(cfg,db)) as client:yield client,db,cfg
    finally:
        m.drop_all(db.engine);db.engine.dispose()

@pytest.fixture
def seeded(env):
    client,db,cfg=env
    admin={'Authorization':'Bearer '+cfg.admin_token}
    def reg(name):
        r=client.post('/api/admin/register',headers=admin,json={'tenant':name,'application':name,'telegram_chat':'12345'});assert r.status_code==201,r.text
        o=r.json();return o,{'Authorization':'Bearer '+o['client']['api_key']}
    a,ha=reg('A');b,hb=reg('B')
    r=client.post('/api/monitors',headers=ha,json={'app_id':a['app_id'],'name':'Health','url':'https://example.com/health'});assert r.status_code==201,r.text
    return client,db,cfg,admin,a,ha,b,hb,r.json()['id']
