"""first tables"""

import sqlalchemy as sa
from alembic import op


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('companies',
    sa.Column('id', sa.String(length=120), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('normalized_name', sa.String(length=255), nullable=False),
    sa.Column('domain', sa.String(length=255), nullable=True),
    sa.Column('careers_url', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('found_through', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('candidate', 'verified', 'unavailable')", name=op.f('ck_companies_status')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_companies')),
    sa.UniqueConstraint('domain', name=op.f('uq_companies_domain'))
    )
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_companies_normalized_name'), ['normalized_name'], unique=False)

    op.create_table('sources',
    sa.Column('key', sa.String(length=40), nullable=False),
    sa.Column('label', sa.String(length=255), nullable=False),
    sa.Column('priority', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('access', sa.String(length=20), nullable=False),
    sa.Column('access_note', sa.Text(), nullable=True),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('last_success_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_failure_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('consecutive_failures', sa.Integer(), nullable=False),
    sa.Column('paused_until', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("access IN ('public_api', 'public_feed', 'public_page', 'unchecked', 'not_permitted')", name=op.f('ck_sources_access')),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_sources'))
    )
    op.create_table('company_boards',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.String(length=120), nullable=False),
    sa.Column('source_key', sa.String(length=40), nullable=False),
    sa.Column('token', sa.String(length=255), nullable=False),
    sa.Column('region', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('evidence', sa.Text(), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_success_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('consecutive_failures', sa.Integer(), nullable=False),
    sa.CheckConstraint("status IN ('unverified', 'active', 'unavailable')", name=op.f('ck_company_boards_status')),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], name=op.f('fk_company_boards_company_id_companies')),
    sa.ForeignKeyConstraint(['source_key'], ['sources.key'], name=op.f('fk_company_boards_source_key_sources')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_company_boards')),
    sa.UniqueConstraint('source_key', 'region', 'token', name=op.f('uq_company_boards_source_key'))
    )
    with op.batch_alter_table('company_boards', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_company_boards_company_id'), ['company_id'], unique=False)

    op.create_table('jobs',
    sa.Column('id', sa.String(length=400), nullable=False),
    sa.Column('company_id', sa.String(length=120), nullable=False),
    sa.Column('title', sa.String(length=500), nullable=False),
    sa.Column('normalized_title', sa.String(length=500), nullable=False),
    sa.Column('dedupe_key', sa.String(length=64), nullable=False),
    sa.Column('role_family', sa.String(length=60), nullable=True),
    sa.Column('team', sa.String(length=255), nullable=True),
    sa.Column('locations', sa.JSON(), nullable=False),
    sa.Column('country', sa.String(length=80), nullable=True),
    sa.Column('work_mode', sa.String(length=10), nullable=False),
    sa.Column('employment_type', sa.String(length=40), nullable=True),
    sa.Column('salary', sa.String(length=255), nullable=True),
    sa.Column('skills', sa.JSON(), nullable=False),
    sa.Column('experience_min', sa.Float(), nullable=True),
    sa.Column('experience_max', sa.Float(), nullable=True),
    sa.Column('experience_category', sa.String(length=20), nullable=False),
    sa.Column('experience_method', sa.String(length=10), nullable=False),
    sa.Column('experience_evidence', sa.Text(), nullable=True),
    sa.Column('experience_confidence', sa.Float(), nullable=False),
    sa.Column('apply_url', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('posted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('valid_through', sa.Date(), nullable=True),
    sa.Column('first_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("experience_method IN ('stated', 'inferred', 'unknown')", name=op.f('ck_jobs_experience_method')),
    sa.CheckConstraint("status IN ('open', 'closed', 'unknown')", name=op.f('ck_jobs_status')),
    sa.CheckConstraint("work_mode IN ('remote', 'hybrid', 'onsite', 'unknown')", name=op.f('ck_jobs_work_mode')),
    sa.CheckConstraint('experience_confidence BETWEEN 0 AND 1', name=op.f('ck_jobs_experience_confidence')),
    sa.CheckConstraint('experience_max IS NULL OR experience_min IS NULL OR experience_max >= experience_min', name=op.f('ck_jobs_experience_range')),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], name=op.f('fk_jobs_company_id_companies')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_jobs'))
    )
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_jobs_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_jobs_country'), ['country'], unique=False)
        batch_op.create_index(batch_op.f('ix_jobs_dedupe_key'), ['dedupe_key'], unique=False)
        batch_op.create_index('ix_jobs_status_posted', ['status', 'posted_at'], unique=False)
        batch_op.create_index('ix_jobs_status_role', ['status', 'role_family'], unique=False)

    op.create_table('acquisition_runs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('source_key', sa.String(length=40), nullable=False),
    sa.Column('board_id', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('found', sa.Integer(), nullable=False),
    sa.Column('added', sa.Integer(), nullable=False),
    sa.Column('closed', sa.Integer(), nullable=False),
    sa.Column('http_status', sa.Integer(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.CheckConstraint("status IN ('running', 'ok', 'failed', 'interrupted')", name=op.f('ck_acquisition_runs_status')),
    sa.ForeignKeyConstraint(['board_id'], ['company_boards.id'], name=op.f('fk_acquisition_runs_board_id_company_boards')),
    sa.ForeignKeyConstraint(['source_key'], ['sources.key'], name=op.f('fk_acquisition_runs_source_key_sources')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_acquisition_runs'))
    )
    with op.batch_alter_table('acquisition_runs', schema=None) as batch_op:
        batch_op.create_index('ix_acquisition_runs_source_started', ['source_key', 'started_at'], unique=False)

    op.create_table('dedupe_records',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.String(length=400), nullable=False),
    sa.Column('duplicate_external_id', sa.String(length=400), nullable=False),
    sa.Column('source_key', sa.String(length=40), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('score', sa.Float(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name=op.f('fk_dedupe_records_job_id_jobs')),
    sa.ForeignKeyConstraint(['source_key'], ['sources.key'], name=op.f('fk_dedupe_records_source_key_sources')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_dedupe_records'))
    )
    with op.batch_alter_table('dedupe_records', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_dedupe_records_job_id'), ['job_id'], unique=False)

    op.create_table('job_descriptions',
    sa.Column('job_id', sa.String(length=400), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('hash', sa.String(length=64), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name=op.f('fk_job_descriptions_job_id_jobs')),
    sa.PrimaryKeyConstraint('job_id', name=op.f('pk_job_descriptions'))
    )
    op.create_table('job_sources',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.String(length=400), nullable=False),
    sa.Column('source_key', sa.String(length=40), nullable=False),
    sa.Column('board_id', sa.Integer(), nullable=True),
    sa.Column('external_id', sa.String(length=400), nullable=False),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('first_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['board_id'], ['company_boards.id'], name=op.f('fk_job_sources_board_id_company_boards')),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name=op.f('fk_job_sources_job_id_jobs')),
    sa.ForeignKeyConstraint(['source_key'], ['sources.key'], name=op.f('fk_job_sources_source_key_sources')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_job_sources')),
    sa.UniqueConstraint('source_key', 'external_id', name=op.f('uq_job_sources_source_key'))
    )
    with op.batch_alter_table('job_sources', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_job_sources_board_id'), ['board_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_job_sources_job_id'), ['job_id'], unique=False)

    op.create_table('job_verifications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.String(length=400), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('detail', sa.Text(), nullable=True),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name=op.f('fk_job_verifications_job_id_jobs')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_job_verifications'))
    )
    with op.batch_alter_table('job_verifications', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_job_verifications_job_id'), ['job_id'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('job_verifications', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_job_verifications_job_id'))

    op.drop_table('job_verifications')
    with op.batch_alter_table('job_sources', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_job_sources_job_id'))
        batch_op.drop_index(batch_op.f('ix_job_sources_board_id'))

    op.drop_table('job_sources')
    op.drop_table('job_descriptions')
    with op.batch_alter_table('dedupe_records', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_dedupe_records_job_id'))

    op.drop_table('dedupe_records')
    with op.batch_alter_table('acquisition_runs', schema=None) as batch_op:
        batch_op.drop_index('ix_acquisition_runs_source_started')

    op.drop_table('acquisition_runs')
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_index('ix_jobs_status_role')
        batch_op.drop_index('ix_jobs_status_posted')
        batch_op.drop_index(batch_op.f('ix_jobs_dedupe_key'))
        batch_op.drop_index(batch_op.f('ix_jobs_country'))
        batch_op.drop_index(batch_op.f('ix_jobs_company_id'))

    op.drop_table('jobs')
    with op.batch_alter_table('company_boards', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_company_boards_company_id'))

    op.drop_table('company_boards')
    op.drop_table('sources')
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_companies_normalized_name'))

    op.drop_table('companies')
