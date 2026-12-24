"""Paper comparison matrix: matrices, their columns and papers, and cells with evidence."""

from alembic import op

revision = "paper_comparison_matrix_01"
down_revision = "0001"

TABLES = ("matrices", "columns", "papers", "cells")


def upgrade() -> None:
    op.execute("""
    CREATE TABLE paper_comparison_matrix_matrices (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        name text NOT NULL,
        created_by text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ON paper_comparison_matrix_matrices (org_id, id DESC);

    CREATE TABLE paper_comparison_matrix_columns (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        matrix_id uuid NOT NULL REFERENCES paper_comparison_matrix_matrices ON DELETE CASCADE,
        name text NOT NULL,
        instruction text NOT NULL,
        rule text CHECK (rule IN ('method', 'sample', 'result', 'limitation'))
    );
    CREATE INDEX ON paper_comparison_matrix_columns (matrix_id, id);
    CREATE INDEX ON paper_comparison_matrix_columns (org_id);

    -- `upload` holds the file only until its text is read.
    CREATE TABLE paper_comparison_matrix_papers (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        matrix_id uuid NOT NULL REFERENCES paper_comparison_matrix_matrices ON DELETE CASCADE,
        filename text NOT NULL,
        title text NOT NULL,
        sha256 text NOT NULL,
        upload bytea,
        content text NOT NULL DEFAULT '',
        status text NOT NULL DEFAULT 'reading' CHECK (status IN ('reading', 'ready', 'failed')),
        note text,
        fill_status text NOT NULL DEFAULT 'none' CHECK (fill_status IN ('none', 'working', 'done', 'failed')),
        fill_run int NOT NULL DEFAULT 0,
        fill_note text,
        added_by text NOT NULL
    );
    CREATE UNIQUE INDEX ON paper_comparison_matrix_papers (matrix_id, sha256) WHERE status <> 'failed';
    CREATE INDEX ON paper_comparison_matrix_papers (matrix_id, id);
    CREATE INDEX ON paper_comparison_matrix_papers (org_id);

    CREATE TABLE paper_comparison_matrix_cells (
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        paper_id uuid NOT NULL REFERENCES paper_comparison_matrix_papers ON DELETE CASCADE,
        column_id uuid NOT NULL REFERENCES paper_comparison_matrix_columns ON DELETE CASCADE,
        value text NOT NULL,
        quote text NOT NULL,
        quote_start int,
        quote_end int,
        status text NOT NULL CHECK (status IN ('verified', 'unverified', 'not_reported', 'not_found')),
        note text NOT NULL,
        origin text NOT NULL CHECK (origin IN ('rules', 'ai', 'person')),
        revision int NOT NULL DEFAULT 1,
        edited_by text,
        approved_by text,
        PRIMARY KEY (paper_id, column_id)
    );
    CREATE INDEX ON paper_comparison_matrix_cells (column_id);
    CREATE INDEX ON paper_comparison_matrix_cells (org_id);
    """)
    for table in TABLES:
        op.execute(f"""
        ALTER TABLE paper_comparison_matrix_{table} ENABLE ROW LEVEL SECURITY;
        CREATE POLICY own_organization ON paper_comparison_matrix_{table} TO app
            USING (org_id = nullif(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = nullif(current_setting('app.org_id', true), '')::uuid);
        """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE paper_comparison_matrix_cells, paper_comparison_matrix_papers, paper_comparison_matrix_columns,
        paper_comparison_matrix_matrices
    """)
