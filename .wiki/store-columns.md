---
scope: project
severity: contract
triggers: ["(?i)column|컬럼|칼럼|열 추가|table|테이블|schema|스키마|sqlite|studio\\.db|SQLModel|migration|마이그레이션|DB|데이터베이스|database"]
slots: []
sources: [backend/studio/jobs/store.py#L201-L240, commit:f2c5e76]
links: []
---

# There are no migrations: a new column on an existing table is added by hand in `Store.__init__`

Rule. When a SQLModel table in `backend/studio/jobs/` gains a field, add a guarded
`ALTER TABLE ... ADD COLUMN` for it beside the existing ones in `Store.__init__`
(`backend/studio/jobs/store.py:236-240`), and a `CREATE INDEX IF NOT EXISTS` for a new index. A
change a column add cannot express (a key, a constraint) rebuilds the table inside one explicit
transaction that keeps every row, as `_rebuild_sheet_tables` does
(`backend/studio/jobs/store.py:201-215`). Never ask the user to delete `studio.db`, and test the
change against a database file created before it.

Why. `SQLModel.metadata.create_all` creates missing tables but adds no column or index to a table
that already exists (`backend/studio/jobs/store.py:236`). The user's `studio.db` has held the
whole gallery since phase 1; the `adherence` and `timings` columns and the tag-search index were
each added this way when their phases landed (phase 10 in `f2c5e76` introduced the pattern). The
sheet-table rebuild uses a plain `sqlite3` connection because pysqlite would commit each DDL
statement on its own (`backend/studio/jobs/store.py:202-205`).

What goes wrong. Fresh test databases have the column, so the suite passes; the user's existing
database does not, and every query naming the column fails at startup or on the first job.
