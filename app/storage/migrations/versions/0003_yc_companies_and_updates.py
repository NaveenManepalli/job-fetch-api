"""yc companies and updates"""

import sqlalchemy as sa
from alembic import op


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('update_tasks',
    sa.Column('key', sa.String(length=40), nullable=False),
    sa.Column('last_tried_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_done_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_result', sa.Text(), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_update_tasks'))
    )
    op.create_table('yc_companies',
    sa.Column('id', sa.String(length=120), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('normalized_name', sa.String(length=255), nullable=False),
    sa.Column('website', sa.Text(), nullable=True),
    sa.Column('batch', sa.String(length=40), nullable=True),
    sa.Column('funded_year', sa.Integer(), nullable=True),
    sa.Column('closed_year', sa.Integer(), nullable=True),
    sa.Column('stage', sa.String(length=40), nullable=True),
    sa.Column('niche', sa.Text(), nullable=True),
    sa.Column('category', sa.String(length=255), nullable=True),
    sa.Column('field', sa.String(length=10), nullable=False),
    sa.Column('field_method', sa.String(length=10), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=True),
    sa.Column('email_kind', sa.String(length=10), nullable=True),
    sa.Column('email_page', sa.Text(), nullable=True),
    sa.Column('careers_url', sa.Text(), nullable=True),
    sa.Column('company_id', sa.String(length=120), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('source_ref', sa.String(length=40), nullable=True),
    sa.Column('source_revision', sa.String(length=40), nullable=True),
    sa.Column('own_values', sa.JSON(), nullable=False),
    sa.Column('site_checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('site_note', sa.String(length=255), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("email_kind IN ('jobs', 'contact', 'given')", name=op.f('ck_yc_companies_email_kind')),
    sa.CheckConstraint("field IN ('software', 'hardware', 'both', 'unknown')", name=op.f('ck_yc_companies_field')),
    sa.CheckConstraint("field_method IN ('stated', 'inferred', 'unknown')", name=op.f('ck_yc_companies_field_method')),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], name=op.f('fk_yc_companies_company_id_companies')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_yc_companies')),
    sa.UniqueConstraint('source_ref', name=op.f('uq_yc_companies_source_ref'))
    )
    with op.batch_alter_table('yc_companies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_yc_companies_funded_year'), ['funded_year'], unique=False)
        batch_op.create_index(batch_op.f('ix_yc_companies_normalized_name'), ['normalized_name'], unique=False)

    with op.batch_alter_table('company_boards', schema=None) as batch_op:
        batch_op.add_column(sa.Column('answer_mark', sa.String(length=255), nullable=True))



def downgrade() -> None:
    with op.batch_alter_table('company_boards', schema=None) as batch_op:
        batch_op.drop_column('answer_mark')

    with op.batch_alter_table('yc_companies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_yc_companies_normalized_name'))
        batch_op.drop_index(batch_op.f('ix_yc_companies_funded_year'))

    op.drop_table('yc_companies')
    op.drop_table('update_tasks')
