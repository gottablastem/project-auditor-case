# Project Auditor

Review budgets and compare forecasts with actual sales and costs in an offline desktop app. Trace a discrepancy to its inputs and assign a follow-up task.

**[Download for Windows x64 · 3.0.5 online setup](https://github.com/gottablastem/project-auditor-case/releases/download/v3.0.5/Project-Auditor-3.0.5-Windows-x64-Setup.exe)** · [Release notes](https://github.com/gottablastem/project-auditor-case/releases/tag/v3.0.5) · [SHA-256](https://github.com/gottablastem/project-auditor-case/releases/download/v3.0.5/SHA256SUMS)<br>
[Windows setup](#run-locally) · [macOS and Linux: run from source](#run-the-latest-source-instead) · [Source](source/) · [User guide](GUIDE.md) · [Case study](docs/case_study.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/revenue-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/revenue.png">
  <img src="docs/screenshots/revenue.png" alt="Financial Audit compares the submitted revenue of $15,000 with the calculated $14,400.">
</picture>

## The \$1,430 sales gap

**Team Workspace** is a fictional subscription business. First-month sales were \$13,570 against a target of \$15,000. A forecast error explains **\$600** of the gap. Lower volume and pricing explain the other **\$830**.

### Check the forecast

The plan lists 100 team seats and 60 personal subscriptions at \$90 each. That puts first-month revenue at **\$14,400**.

| USD | Plan − model | Gap |
|:---|---:|---:|
| Team | 9,500 − 9,000 | +500 |
| Personal | 5,100 − 5,400 | −300 |
| **Total** | **15,000 − 14,400** | **+600** |

The two entries add up to \$14,600, or \$200 above the model. **Revenue subtotal** flags the remaining \$400 between the entries and the stated total. Both differences are part of the same \$600 gap.

**Decision:** use \$14,400 as the working forecast. Ask Finance to confirm the price and subscription counts, then document any additional revenue or correct the total.

<details>
<summary>Try it in the sample project</summary>

1. Open the sample project.
2. In **Financial Audit**, select **Revenue · Month 1**. Here, *Actual* means the submitted figure and *Expected* means the calculated amount.
3. Choose **Edit related task** and assign it to Finance. The same finding ID appears in **Action Tracker**.

![Action Tracker shows the first-month revenue check assigned to Finance and marked In Progress.](docs/screenshots/action-tracker.png)

</details>

### Compare recorded sales

In **Plan vs actual**, select month **01**. Sales were 96 team seats at \$90 and 58 personal plans at \$85. Compare those sales against the corrected \$14,400 forecast.

| Driver | Calculation | Effect |
|:---|:---|---:|
| Fewer sales | 6 × \$90 | −\$540 |
| Lower price | 58 × \$5 | −\$290 |
| **Sales gap** | | **−\$830** |

Expenses reached \$17,200 against the planned \$16,880. The additional \$320 in costs and the \$830 sales gap increased the operating loss from \$2,480 to **\$3,630**. Review the cost overrun separately from the price and volume changes.

[All ten findings and recommendations](docs/case_study.md) · [Plan inputs](source/src/project_auditor/sample/project.json) · [Recorded figures](source/src/project_auditor/sample/actuals.json)

## Review workflow

### Build and test a plan

- Start with a blank plan, a subscription or manufacturing template, or one record from JSON, CSV or XLSX. Choose a forecast period of 1 to 60 months and set alert thresholds.
- Reconcile first-month revenue, expenses and gross margin. Compare first-month expenses with the ledger and total projected spending with the approved budget. Check suspected duplicate invoices against the originals.
- Compare three scenarios without changing the base plan. Adjust prices, volume or costs to see how profit, cash and break-even change.

The model estimates cash runway, payback, net present value and internal rate of return. It assumes immediate collections and payments, excluding taxes and financing costs. For subscriptions, enter acquisition spend, new accounts and churn to estimate acquisition cost and customer lifetime value. Only count first-month revenue as monthly recurring revenue (MRR) if each unit is a monthly subscription. In that case, annual recurring revenue (ARR) is 12 × MRR.

A manual exchange rate changes the reporting currency without altering the inputs or audit results.

### Review evidence and track decisions

- Compare labeled amounts in a PDF, DOCX or TXT brief with the plan. Matching is rule-based. Run OCR on scans first and confirm matches in the original document.
- Score probability and impact on five-point scales. Assign a risk owner and compare initial risk with the risk remaining after mitigation.
- Set task priorities, owners and due dates. Record a checkpoint before revising the plan, then compare findings and task status. Checkpoints do not replace a formal approval log.

### Share the results

Use the one-page PDF for a decision meeting, HTML or Excel for a detailed review, and CSV for findings. Import tasks into Jira by CSV. There is no live Jira connection.

The interface and reports support English and Russian. In **Settings**, choose a theme, change how the sidebar opens, reduce motion or start in restricted mode.

[User guide: imports, formulas and backups](GUIDE.md) · [Data handling](#data-handling)

## Run locally

### Windows x64 · 3.0.5

**Setup needs an internet connection.** Project Auditor works offline after installation. You do not need to install or select Python.

Use Windows 10 version 1809 or later, or Windows 11. Allow at least 3 GB of free space. The installer is unsigned.

**Upgrading from 3.0.4?** [Back up your project](GUIDE.md#4-save-back-up-and-restore) outside the installation folder and close the app. Uninstall the previous version in **Windows Settings → Apps** first. Setup will not overwrite an existing Start menu shortcut.

1. Check the installer’s SHA-256 against [SHA256SUMS](https://github.com/gottablastem/project-auditor-case/releases/download/v3.0.5/SHA256SUMS). Run `Project-Auditor-3.0.5-Windows-x64-Setup.exe` under your usual account. No administrator access is required.
2. Approve the one-time download of about 271 MiB from `www.python.org` and `files.pythonhosted.org`. Setup verifies each file against its SHA-256 checksum.
3. Select **Open Project Auditor** when Setup finishes. For later launches, use **Start → Project Auditor**.

### Run the latest source instead

Use this option on **macOS or Linux**, or if you prefer running from source on Windows. You need 64-bit Python 3.12 or later and a desktop supported by PySide6. On Linux, Qt WebEngine also needs the [Qt system libraries](https://doc.qt.io/qt-6/linux-requirements.html).

[Download the source ZIP](https://github.com/gottablastem/project-auditor-case/archive/refs/heads/main.zip) and extract it, or clone the repository. Open a terminal in the folder containing this README and the `source` directory. These commands use Python 3.12. The first installation normally downloads dependencies.

**macOS or Linux**

```sh
cd source
python3.12 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python app.py
```

**Windows PowerShell**

```powershell
cd source
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe app.py
```

If Windows cannot find Python 3.12, run `py -0p` to check installed versions. Substitute the version you have (for example, `py -3.13`) if it meets the requirement above.

For later launches, run the last command from inside `source` or use `Run.cmd` on Windows and `Run.command` on macOS. The app opens with the sample project. Choose **Project files → New project** to start with your own inputs.

## Data handling

During Windows setup, the download servers receive your IP address and file requests. Setup sends no project data.

The app runs locally for one user. It needs no account and does not upload documents or sync projects to a server. The app saves preferences such as language, theme and startup privacy mode in local Qt settings. File dialogs and the operating system may retain recent-file history.

- **Projects and backups** use AES-256-GCM encryption. There is no passphrase recovery. By default, copies omit extracted document text and the associated tasks. Original files stay outside the project.
- **Reports and data exports** are unencrypted. Review them before sharing. Restricted mode blocks these exports and excludes document text and related tasks from new copies.

Set `PROJECT_AUDITOR_RESTRICTED=1` before launch to enforce restricted mode for that session. Keep working documents and exports outside the repository. The ignore rules cover common file types and default export names, but cannot identify every sensitive file.

## Inside the application

[Python and PySide6](source/app.py) run the desktop window and native file dialogs. Qt WebEngine renders the [bundled HTML, CSS and JavaScript](source/frontend/). The [Python package](source/src/project_auditor/) validates inputs with Pydantic and calculates amounts with decimal arithmetic.

On Windows, [`ProjectAuditor.exe`](tools/windows/host.cs) uses the system .NET Framework to load the app’s private Python runtime in the same process. A [separate local process](source/src/project_auditor/import_worker.py) parses PDF, DOCX and XLSX files. During an import, you may briefly see `pythonw.exe`.

[Sample inputs](source/src/project_auditor/sample/) · [Calculation rules](source/src/project_auditor/financial_audit.py) · [Monthly comparisons](source/src/project_auditor/performance.py) · [Tests](source/tests/)

## Licenses

Project Auditor is available under the [MIT License](LICENSE). Third-party dependencies retain their own licenses.

The interface uses Onest under the [SIL Open Font License 1.1](source/frontend/fonts/OFL). Copyright 2021 [The Onest Project Authors](https://github.com/simpals/onest).

[Changelog](CHANGELOG.md) · [Report a bug or propose a change](CONTRIBUTING.md) · [Report a security issue privately](SECURITY.md)
