"""Configuration: SQLite is local-only; PostgreSQL is required for deployment."""
from dataclasses import dataclass
import os
from dotenv import load_dotenv
from pathlib import Path

@dataclass(frozen=True)
class Config:
    db_url: str
    admin_token: str
    pepper: bytes
    allowed_hosts: tuple[str,...]
    allow_http: bool = False
    telegram_token: str = ''
    concurrency: int = 5
    poll: float = 2
    max_monitors: int = 20
    max_tenant_monitors: int = 5
    environment: str = 'local'

    @classmethod
    def load(cls):
        load_dotenv()
        url = os.getenv('PW_DATABASE_URL','sqlite:///data/pulsewatch.db')
        if url.startswith('postgres://'): url = 'postgresql+psycopg://' + url[len('postgres://'):]
        if url.startswith('postgresql://'): url = 'postgresql+psycopg://' + url[len('postgresql://'):]
        c = cls(url, os.getenv('PW_ADMIN_TOKEN',''), os.getenv('PW_KEY_PEPPER','').encode(),
            tuple(x.strip().lower() for x in os.getenv('PW_ALLOWED_HOSTS','').split(',') if x.strip()),
            os.getenv('PW_ALLOW_HTTP','false').lower()=='true', os.getenv('PW_TELEGRAM_TOKEN',''),
            int(os.getenv('PW_CONCURRENCY','5')), float(os.getenv('PW_WORKER_POLL','2')),
            int(os.getenv('PW_MAX_MONITORS','20')), int(os.getenv('PW_MAX_TENANT_MONITORS','5')),
            os.getenv('PW_ENV','local'))
        c.validate()
        if url.startswith('sqlite:///data/'): Path('data').mkdir(exist_ok=True)
        return c

    def validate(self):
        if len(self.admin_token)<32 or len(self.pepper)<32: raise ValueError('Run setup.cmd or configure secrets of at least 32 characters')
        if self.admin_token.encode()==self.pepper: raise ValueError('Use different secrets')
        if not 1<=self.concurrency<=20 or not 1<=self.poll<=60 or not 1<=self.max_tenant_monitors<=self.max_monitors<=100: raise ValueError('Invalid resource limits')
        if self.environment not in ('local','production'): raise ValueError('Invalid PW_ENV')
        if not self.db_url.startswith(('sqlite:','postgresql+psycopg:')): raise ValueError('Unsupported database')
        if self.environment=='production' and (not self.db_url.startswith('postgresql+psycopg:') or 'sslmode=verify-full' not in self.db_url or self.allow_http): raise ValueError('Production requires PostgreSQL with sslmode=verify-full and HTTPS-only probes')
