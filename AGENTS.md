# Pasaley Project Rules

## PostgreSQL RLS Tests in Git Worktrees

When working in a separate git worktree for Pasaley, tests in `backend/tests/test_postgres_rls.py` must **never** be skipped due to a missing `DATABASE_URL` in the worktree's `backend/.env`.

1. `backend/tests/test_postgres_rls.py` automatically falls back to the main repository's `backend/.env` via `git rev-parse --git-common-dir`.
2. If you are on a branch or worktree without that fallback (or if another test or command needs `backend/.env`), configure `PG_TEST_DATABASE_URL` or copy/symlink `backend/.env` from the main worktree before running tests.
3. Verify that all tests in `backend/tests/test_postgres_rls.py` execute and pass (`0 skipped`) before reporting test verification as complete.
