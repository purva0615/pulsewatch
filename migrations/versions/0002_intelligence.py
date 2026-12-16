from alembic import op
from pulsewatch.schema import m
from pulsewatch.ai_schema import AI_TABLES
revision='0002'
down_revision='0001'
branch_labels=None
depends_on=None

def upgrade(): m.create_all(op.get_bind(),tables=AI_TABLES,checkfirst=False)
def downgrade(): m.drop_all(op.get_bind(),tables=AI_TABLES,checkfirst=False)
