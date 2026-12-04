from alembic import op
import sqlalchemy as sa

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('records', sa.Column('id', sa.String(100), primary_key=True),
        sa.Column('kind', sa.String(40), nullable=False), sa.Column('title', sa.String(240), nullable=False),
        sa.Column('data', sa.JSON, nullable=False), sa.Column('revision', sa.Integer, nullable=False),
        sa.Column('created', sa.Float, nullable=False), sa.Column('updated', sa.Float, nullable=False))
    op.create_index('ix_records_kind', 'records', ['kind'])
    op.create_table('revisions', sa.Column('id', sa.String(150), primary_key=True),
        sa.Column('record_id', sa.String(100), nullable=False), sa.Column('revision', sa.Integer, nullable=False),
        sa.Column('data', sa.JSON, nullable=False), sa.Column('title', sa.String(240), nullable=False))
    op.create_index('ix_revisions_record_id', 'revisions', ['record_id'])
    op.create_table('tasks', sa.Column('id', sa.String(80), primary_key=True),
        sa.Column('subject_id', sa.String(100), nullable=False), sa.Column('subject_revision', sa.Integer, nullable=False),
        sa.Column('goal', sa.String(4000), nullable=False), sa.Column('scope', sa.JSON, nullable=False),
        sa.Column('status', sa.String(40), nullable=False), sa.Column('checkpoint', sa.JSON, nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False), sa.Column('owner', sa.String(64), nullable=False),
        sa.Column('lease_until', sa.Float, nullable=False), sa.Column('calls', sa.Integer, nullable=False),
        sa.Column('attempts', sa.Integer, nullable=False), sa.Column('deadline', sa.Float, nullable=False),
        sa.Column('error', sa.String(3000), nullable=False), sa.Column('result_id', sa.String(100), nullable=False),
        sa.Column('created', sa.Float, nullable=False), sa.Column('version', sa.Integer, nullable=False),
        sa.Column('cancelled', sa.Boolean, nullable=False))


def downgrade():
    op.drop_table('tasks')
    op.drop_index('ix_revisions_record_id', 'revisions')
    op.drop_table('revisions')
    op.drop_index('ix_records_kind', 'records')
    op.drop_table('records')
