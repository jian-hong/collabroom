# Contributing to collabroom

Contributions, bug reports, and small focused pull requests are welcome. Check [ROADMAP.md](ROADMAP.md) and open GitHub Issues for planned enhancements.

## Development Setup

1. Clone the repository and create a Python 3.11+ virtual environment:

```bash
git clone https://github.com/jian-hong/collabroom.git
cd collabroom
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

2. Install the front-end linter (Node.js 20+):

```bash
npm ci
```

## Running Checks Locally

Run all checks that execute in GitHub Actions CI before opening a pull request:

```bash
# Python lint and formatting
ruff check .
ruff format --check .

# Unit and live WebSocket integration tests (offline stub mode)
COLLABROOM_LLM_MODE=stub pytest -v

# Front-end JavaScript lint
npm run lint
```

## Guidelines

- **Zero secrets:** Never commit API keys, tokens, `.env` files, or private data. Tests must run offline using `StubChatBackend` or `httpx.MockTransport`.
- **Keep it small:** Prefer Python standard library modules (`sqlite3`, `hmac`, `ast`) and plain browser APIs before adding new dependencies.
- **Explicit state & validation:** Validate inputs at REST/WebSocket boundaries, keep upload and scratchpad size caps enforced, and add unit or integration tests for new behavior.
- **Plain ASCII docs:** Use standard ASCII punctuation (`--`, `->`) in Markdown documentation.
