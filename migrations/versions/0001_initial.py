"""Initial monitoring schema (frozen snapshot)."""
from alembic import op
from migrations.schema_0001 import m, settings
revision='0001'
down_revision=None
branch_labels=None
depends_on=None
def upgrade():
    m.create_all(op.get_bind(),checkfirst=False)
    op.bulk_insert(settings,[{'id':1}])
def downgrade():
    m.drop_all(op.get_bind(),checkfirst=False)
