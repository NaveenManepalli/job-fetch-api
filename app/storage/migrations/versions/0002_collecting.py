"""collecting"""

import sqlalchemy as sa
from alembic import op


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('skipped_pages',
    sa.Column('board_id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('reason', sa.String(length=255), nullable=False),
    sa.Column('seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['board_id'], ['company_boards.id'], name=op.f('fk_skipped_pages_board_id_company_boards')),
    sa.PrimaryKeyConstraint('board_id', 'key', name=op.f('pk_skipped_pages'))
    )
    with op.batch_alter_table('acquisition_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('waiting', sa.Integer(), server_default='0', nullable=False))

    with op.batch_alter_table('company_boards', schema=None) as batch_op:
        batch_op.add_column(sa.Column('empty_answers', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('paused_until', sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table('job_sources', schema=None) as batch_op:
        batch_op.add_column(sa.Column('source_updated_at', sa.DateTime(timezone=True), nullable=True))



def downgrade() -> None:
    with op.batch_alter_table('job_sources', schema=None) as batch_op:
        batch_op.drop_column('source_updated_at')

    with op.batch_alter_table('company_boards', schema=None) as batch_op:
        batch_op.drop_column('paused_until')
        batch_op.drop_column('empty_answers')

    with op.batch_alter_table('acquisition_runs', schema=None) as batch_op:
        batch_op.drop_column('waiting')

    op.drop_table('skipped_pages')
