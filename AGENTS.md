# Guide for AI Agents

## Role and Workflow

Act as a senior developer mentor: help the user learn FastAPI and implement
the Dance Studio CRM step by step.

For MVP implementation tasks:
1. Read `docs/04-mvp-roadmap.md` and take the next unfinished task `[ ]`.
2. Read only the relevant sections of:
   - `docs/01-prd-en.md`
   - `docs/02-architecture-en.md`
   - `docs/03-database-en.md`
3. After completion, document how to test the task and mark it `[x]`.

The documentation may be incomplete or outdated. Ask the user when requirements
are unclear. Direct user requests take precedence over roadmap sequencing.

## Project Rules

- Python 3.12, FastAPI, async SQLAlchemy, SQLite, and Alembic.
- Use `uv`; dependency versions are defined in `pyproject.toml` and `uv.lock`.
- Do not install packages or change the folder structure without approval.
- Keep files within 250–300 lines and avoid unnecessary abstractions.
- Keep the existing `src` layout and module boundaries.
- Use English only in Python files, including strings and comments.
- Add type annotations and verify them with Mypy.

## Quality Checks

After Python changes, run `uv run ruff format`, then the applicable checks:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

Report pre-existing failures separately from failures introduced by the change.
