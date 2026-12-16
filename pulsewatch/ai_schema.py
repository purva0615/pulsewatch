"""Persistent intelligence state. Separate migration, no changes to existing rows."""
from .schema import *

def app_fk(): return ForeignKeyConstraint(['tenant_id','app_id'],['applications.tenant_id','applications.id'])
runbooks=table('runbooks',idcol(),tenantcol(),appcol(),Column('title',String(120),nullable=False),Column('created_at',Integer,nullable=False),Column('public_demo',Boolean,nullable=False),app_fk(),UniqueConstraint('tenant_id','app_id','id'))
chunks=table('runbook_chunks',idcol(),tenantcol(),appcol(),Column('runbook_id',String(36),nullable=False),Column('number',Integer,nullable=False),Column('text',Text,nullable=False),ForeignKeyConstraint(['tenant_id','app_id','runbook_id'],['runbooks.tenant_id','runbooks.app_id','runbooks.id'],ondelete='CASCADE'),UniqueConstraint('runbook_id','number'))
ai_jobs=table('ai_analysis_jobs',idcol(),tenantcol(),appcol(),Column('incident_id',String(36),nullable=False),Column('status',String(20),nullable=False),Column('available_at',Integer,nullable=False),Column('lease_until',Integer),Column('token',String(36)),Column('attempts',Integer,nullable=False),Column('error',String(80)),Column('created_at',Integer,nullable=False),incident_fk(),UniqueConstraint('incident_id'))
Index('ix_ai_queue',ai_jobs.c.status,ai_jobs.c.available_at)
analyses=table('incident_analyses',idcol(),tenantcol(),appcol(),Column('incident_id',String(36),nullable=False),Column('job_id',String(36),ForeignKey('ai_analysis_jobs.id'),nullable=False,unique=True),Column('created_at',Integer,nullable=False),Column('mode',String(20),nullable=False),Column('payload',Text,nullable=False),incident_fk())
tool_runs=table('diagnostic_tool_runs',idcol(),tenantcol(),appcol(),Column('job_id',String(36),ForeignKey('ai_analysis_jobs.id'),nullable=False),Column('tool',String(60),nullable=False),Column('at',Integer,nullable=False),Column('payload',Text,nullable=False),app_fk())
anomalies=table('anomalies',idcol(),tenantcol(),appcol(),monitorcol(),Column('slot',Integer,nullable=False),Column('kind',String(40),nullable=False),Column('value',Float,nullable=False),Column('threshold',Float,nullable=False),Column('created_at',Integer,nullable=False),monitor_fk(),UniqueConstraint('monitor_id','slot','kind'))
ai_cursor=table('ai_anomaly_cursor',Column('monitor_id',String(36),primary_key=True),tenantcol(),appcol(),Column('last_slot',Integer,nullable=False),monitor_fk())
ai_budget=table('ai_daily_budget',Column('day',Integer,primary_key=True),Column('calls',Integer,nullable=False))
ai_circuit=table('ai_circuit',Column('id',Integer,primary_key=True),Column('failures',Integer,nullable=False),Column('blocked_until',Integer,nullable=False))
AI_TABLES=[runbooks,chunks,ai_jobs,analyses,tool_runs,anomalies,ai_cursor,ai_budget,ai_circuit]
