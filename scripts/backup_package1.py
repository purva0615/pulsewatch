from datetime import datetime,timezone
from pathlib import Path
import sqlite3,shutil
from pulsewatch.config import Config
from sqlalchemy.engine import make_url

def main():
    cfg=Config.load();d=Path('data')/('backup-before-p2-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f'));d.mkdir(parents=True)
    if not cfg.db_url.startswith('sqlite:'):raise SystemExit('Use verified PostgreSQL backup before upgrade; this script is local SQLite only.')
    src=Path(make_url(cfg.db_url).database or '')
    if not src.is_file():raise SystemExit('Existing database file not found; check .env.')
    with sqlite3.connect(str(src)) as a,sqlite3.connect(str(d/'pulsewatch.db')) as b:a.backup(b)
    shutil.copy2('.env',d/'.env'); print('Private SQLite and configuration backup saved under data/. Do not share it.')
if __name__=='__main__':main()
