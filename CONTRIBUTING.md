# Contributing to Agentic Council

Thanks for your interest! Contributions of all sizes are welcome.

## Getting started
1. Fork the repo and clone your fork.
2. Create a virtual environment and install dependencies:
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
3. Copy `.env.example` to `.env`. Set `LLM_PROVIDER=mock` to develop without an API key.
4. Run the app with `python run.py` and open http://localhost:3000.

## Making changes
- Create a branch: `git checkout -b feature/short-description`
- Keep changes focused; one concern per pull request.
- Add or update tests in `tests/` for any behavior change.
- Run the suite before pushing: `python -m pytest tests/ -v`

## Good first contributions
- New state personas or improved persona accuracy
- Additional LLM provider drivers
- Better sentiment/impact analysis (replacing keyword matching)
- UI and accessibility improvements

## Pull requests
Describe what changed and why, link any related issue, and confirm tests pass.

## Reporting bugs
Open an issue using the bug report template. Never include API keys or secrets.
