# Contributing to Project Auditor

## Report an issue

Start with the built-in Team Workspace example or a minimal synthetic input. Include the operating system, Python version, steps, expected result and observed result. For a calculation issue, include the formula, units and rounding you expected.

Issues and pull requests are public. Keep original documents, project files, logs with local paths, credentials and personal information out of them. For a security concern, use GitHub’s private vulnerability reporting option if available. Avoid posting sensitive details publicly.

## Propose a change

1. Create a branch and follow the [local setup](README.md#run-locally).
2. Keep the change focused. Use synthetic fixtures for regression tests. Update both interface languages when changing visible text.
3. Run the [checks](README.md#running-the-tests) and inspect the staged diff for local files.
4. Describe the user-visible effect and how you verified it. For financial changes, show a small before-and-after calculation.

The desktop entry point is in `source/app.py`. Calculation rules live in `source/src/project_auditor/`, interface files in `source/frontend/` and tests in `source/tests/`.
