# Contributing to Project Auditor

Use the **Team Workspace** sample or invented data. Issues and pull requests are public. Keep work files, private screenshots, logs with local paths, credentials and personal information out of them.

## Report a bug

Follow the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md). Include your operating system, app version, installation method, steps to reproduce the problem, and the expected and observed results. If you run from source, include the Python version. For a calculation issue, show the formula, units and rounding.

For security concerns, follow the [private reporting instructions](SECURITY.md). Do not post sensitive details publicly.

## Propose a change

1. Create a branch and follow the [source setup](README.md#run-the-latest-source-instead).
2. Keep the change focused. Use synthetic data for regression tests. Update both interface languages when changing visible text.
3. Run the [checks](#running-the-tests) and inspect the staged diff for local files.
4. In the [pull request](.github/pull_request_template.md), describe what changed and how you verified it. For financial changes, show a small before-and-after calculation.

## Running the tests

In `source`, activate your virtual environment with `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in Windows PowerShell. Then run:

```sh
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
python -m pytest -q --cov=project_auditor
```

The [GitHub Actions workflow](.github/workflows/ci.yml) runs these checks on Linux and Windows. The tests include launching the desktop app from outside the repository and loading the sample project.

[Desktop entry point](source/app.py) · [Calculation rules](source/src/project_auditor/) · [Interface](source/frontend/) · [Tests](source/tests/)
