from contextlib import contextmanager
from sqlalchemy import create_engine,event,select,insert
from sqlalchemy.pool import StaticPool
from .schema import settings

class DB:
    def __init__(self,url):
        self.sqlite=url.startswith('sqlite:')
        kw={'connect_args':{'check_same_thread':False,'timeout':15}} if self.sqlite else {'pool_pre_ping':True,'pool_size':5,'max_overflow':3,'connect_args':{'connect_timeout':10,'options':'-c statement_timeout=15000 -c lock_timeout=10000'}}
        if url=='sqlite:///:memory:': kw['poolclass']=StaticPool
        self.engine=create_engine(url,**kw)
        if self.sqlite:
            @event.listens_for(self.engine,'connect')
            def configure(conn, _):
                cur=conn.cursor(); cur.execute('PRAGMA foreign_keys=ON'); cur.execute('PRAGMA busy_timeout=15000'); cur.close()
    @contextmanager
    def tx(self,write=False):
        with self.engine.connect() as c:
            if write and self.sqlite: c.exec_driver_sql('BEGIN IMMEDIATE')
            else: c.begin()
            try: yield c; c.commit()
            except BaseException: c.rollback(); raise
    def locked(self,stmt,skip=False):
        return stmt if self.sqlite else stmt.with_for_update(skip_locked=skip)
    def insert_once(self,c,table,values,cols):
        if self.sqlite: from sqlalchemy.dialects.sqlite import insert as upsert
        else: from sqlalchemy.dialects.postgresql import insert as upsert
        stmt=upsert(table).values(**values).on_conflict_do_nothing(index_elements=cols).returning(table.c[cols[0]])
        # Some drivers report -1 for INSERT rowcount; the returned row proves admission.
        return int(c.execute(stmt).first() is not None)
    def platform_lock(self,c):
        c.execute(self.locked(select(settings).where(settings.c.id==1))).one()
