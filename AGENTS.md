# Contributor instructions

Use structured models and fixed Adobe templates. Never add arbitrary JSX/shell tools or modify existing user documents. Ordinary tests must not launch Adobe. Native smoke tests require explicit, scoped fixtures and must preserve existing documents. Keep credentials, runtime workspaces, customer artwork and private context outside this repository. Document implemented capabilities separately from experiments and native validation. Run `uv run pytest -q` and `uv run ruff check src tests scripts integrations --exclude skill_data --select F`.
