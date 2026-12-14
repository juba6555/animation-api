# Maintenance session prompt

Run this as the standing instruction for a maintenance session (the agent that owns this project).

1. Read `STATE.md`, `ROADMAP.md`, `KNOWN_ISSUES.md`, and the last 3 entries of `CHANGELOG.md`.
2. Run `python -m pytest -q` and `python scripts/check_secrets.py`. If either fails, that is the session's first job: reproduce, add a test, fix, re-run.
3. Call the live deployment: `/health`, `/ready`, `/v1/limits`, and `scripts/smoke_test.py`. Record the numbers.
4. Pick the highest-priority open item from `KNOWN_ISSUES.md` or the next `ROADMAP.md` item. Add a failing test first when the item is a defect.
5. Bump the version (semver), update `CHANGELOG.md`, deploy, verify with `scripts/smoke_test.py`, then roll back if the smoke test fails.
6. Update `STATE.md`: status, last deploy, last successful test, open issues, next step, decisions.
7. Report to main in Egyptian Arabic, short: what changed, the numbers, what is still open.

Never claim a deploy works without a real MP4 downloaded from the public URL in this session.
