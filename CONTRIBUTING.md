# Contributing to collabroom

Thanks for helping. Read [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) first.

Look at [ROADMAP.md](ROADMAP.md) for `good first issue` and `help wanted` items, then open a GitHub Issue before large changes.

## Development setup

```bash
git clone https://github.com/jian-hong/collabroom.git
cd collabroom
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
npm ci
```

Author commits as **Jian Hong**.

## Local checks (same as CI)

```bash
ruff check .
ruff format --check .
mypy
pytest
npm run lint
python -m build
python scripts/smoke_quickstart.py
```

## Guidelines

- Keep the offline stub path working. CI and the README quickstart must run with zero API keys.
- Do not commit secrets, `.env` files, or customer data.
- Use ASCII punctuation in Markdown (`--`, `->`).
- If you add a number to the README (latency, coverage, test count), regenerate it from a committed script under `benchmarks/` or `scripts/` and check in the raw result file.
