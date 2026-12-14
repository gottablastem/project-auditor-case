# Project Auditor

**Project Auditor is an offline desktop app for reviewing project budgets and tracking performance against the plan.**

The project grew out of a budget review question. When sales fall short, how much of the gap comes from the forecast itself?

In the synthetic example below, sales appear to miss the target by **\$1,430**. A calculation error accounts for **\$600**. The remaining **\$830** comes from lower volume and pricing.

[**Download 3.0.2 (Python wheel)**](https://github.com/gottablastem/project-auditor-case/releases/download/v3.0.2/project_auditor-3.0.2-py3-none-any.whl) · [Run locally](#run-locally) · [User guide](GUIDE.md) · [Case study](docs/case_study.md) · [Source code](source/) · [Data handling](#data-handling)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/revenue-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/revenue.png">
  <img src="docs/screenshots/revenue.png" alt="Financial Audit compares the submitted revenue of $15,000 with the calculated $14,400.">
</picture>

## A subscription forecast

The built-in **Team Workspace** example uses synthetic data. Its first-month revenue target is **\$15,000**. The plan lists 100 team seats and 60 personal subscriptions at \$90 each. That works out to **\$14,400**.

For the English interface, select **EN** in the top bar. Open **Financial Audit** and select **Revenue · Month 1**. In this view, *Actual* means the amount submitted in the plan. *Expected* is the figure calculated from the inputs.

| Month one (USD) | Submitted | Quantity × price | Difference |
|:---|---:|---:|---:|
| Team seats | 9,500 | 100 × 90 = 9,000 | +500 |
| Personal subscriptions | 5,100 | 60 × 90 = 5,400 | −300 |
| **Stated total** | **15,000** | **160 × 90 = 14,400** | **+600** |

The submitted lines add up to **\$14,600**, which is \$200 above the calculation and **\$400 below the stated total**. Checking the lines one at a time would miss that second gap.

**Recommendation:** use \$14,400 as the working forecast. Ask Finance to confirm the price and subscription counts, then document any additional revenue or correct the total.

<details>
<summary>See the linked task in Action Tracker</summary>

Select **Edit related task** to assign the finding to Finance. The same finding ID appears in the audit and the task list.

![Action Tracker shows the first-month revenue check assigned to Finance and marked In Progress.](docs/screenshots/action-tracker.png)

</details>

### What happened in month one

In **Plan vs actual**, select month **01**. The sample records 96 team seats at \$90 and 58 personal plans at \$85. Recorded sales total **\$13,570**, or **\$830 below the recalculated plan**.

| Revenue driver | Calculation | Effect |
|:---|:---|---:|
| Six fewer subscriptions | 6 × \$90 | −\$540 |
| Lower price on 58 personal plans | 58 × \$5 | −\$290 |

Using the original \$15,000 as the baseline would make the sales shortfall look like \$1,430. The first \$600 of that gap was already in the budget before a single sale.

Costs came in at \$17,200 against a plan of \$16,880. Together, the \$830 sales shortfall and \$320 in extra costs increased the operating loss from \$2,480 to **\$3,630**. Review the cost overrun separately from the price and volume changes.

[Plan inputs](source/src/project_auditor/sample/project.json) · [Recorded figures](source/src/project_auditor/sample/actuals.json)

## Review workflow

| Task | What to check |
|:---|:---|
| Prepare a plan | Start with a blank plan or a template for subscriptions or manufacturing. Enter figures or import one record from JSON, CSV or XLSX. Choose a forecast period of 1 to 60 months and set alert thresholds. |
| Check the budget | Reconcile first-month revenue, expenses and gross margin. Compare costs with the ledger and the approved budget. Check possible duplicate invoices against the originals. |
| Test assumptions | Compare three editable scenarios without changing the base plan. Adjust prices, volume or costs to see how profit, cash and break-even change. |
| Review documents | Compare labeled amounts in a text PDF, DOCX or TXT brief with the plan. Matching is rule-based. Check the original document and run OCR on scans before import. |
| Assess risks | Score probability and impact on five-point scales. Assign an owner and compare initial risk with the risk remaining after mitigation. |
| Revisit a decision | Set priorities, owners and due dates. Save a checkpoint before revising the plan, then compare findings and task status. Checkpoints are not a formal approval log. |

### Financial model

The model estimates cash runway, payback, net present value and internal rate of return. It assumes immediate collections and payments, excluding taxes and financing costs. For subscriptions, enter acquisition spend, new accounts and churn to estimate acquisition cost and customer lifetime value.

A manual exchange rate changes the reporting currency without altering the inputs or audit results.

### Reports

Use the one-page PDF for a decision meeting, HTML or Excel for a detailed review, and CSV for findings. Tasks can be imported into Jira by CSV. There is no live Jira connection.

The interface and reports support English and Russian. Settings include light and dark themes, sidebar behavior, reduced motion and privacy at startup.

## Run locally

Use **64-bit Python 3.12 or later** on a desktop supported by PySide6. The first install needs internet access to fetch dependencies. On Linux, Qt WebEngine needs a graphical desktop and the [Qt system libraries](https://doc.qt.io/qt-6/linux-requirements.html).

### Install version 3.0.2

[Download the Python wheel](https://github.com/gottablastem/project-auditor-case/releases/download/v3.0.2/project_auditor-3.0.2-py3-none-any.whl) from the [3.0.2 release](https://github.com/gottablastem/project-auditor-case/releases/tag/v3.0.2). The wheel is a Python package, not a standalone desktop installer. From the download folder, with a Python virtual environment active, run:

```sh
python -m pip install ./project_auditor-3.0.2-py3-none-any.whl
python -m project_auditor
```

For later launches in that environment, run `python -m project_auditor`.

### Run the latest source instead

[Download the source ZIP](https://github.com/gottablastem/project-auditor-case/archive/refs/heads/main.zip) and extract it, or clone the repository. Open a terminal in the folder containing this README and the `source` directory. The examples below use Python 3.12.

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

The app runs locally for one user. It needs no account and does not upload documents or sync projects to a server. The app saves preferences such as language, theme and startup privacy mode in local Qt settings. File dialogs and the operating system may retain recent-file history.

- **Projects and backups** use AES-256-GCM encryption. There is no passphrase recovery. By default, copies omit extracted document text and the associated tasks. Original files stay outside the project.
- **Reports and data exports** are unencrypted. Review them before sharing. Restricted mode blocks these exports and excludes document text and related tasks from new copies.

Set `PROJECT_AUDITOR_RESTRICTED=1` before launch to enforce restricted mode for that session. Keep working documents and exports outside the repository. The ignore rules cover common file types and default export names, but cannot identify every sensitive file.

## Inside the application

[Python and PySide6](source/app.py) run the desktop window and native file dialogs. Qt WebEngine renders the [bundled HTML, CSS and JavaScript](source/frontend/). The [Python package](source/src/project_auditor/) validates inputs with Pydantic and calculates amounts with decimal arithmetic. A separate local process parses PDF, DOCX and XLSX files.

[Sample inputs](source/src/project_auditor/sample/) · [Calculation rules](source/src/project_auditor/financial_audit.py) · [Monthly comparisons](source/src/project_auditor/performance.py) · [Tests](source/tests/)

## Contributing

See the [contribution guide](CONTRIBUTING.md) for reporting issues with synthetic data and preparing changes.

### Running the tests

From `source`, activate the environment created in [the source setup](#run-the-latest-source-instead) with `source .venv/bin/activate` (macOS or Linux) or `.\.venv\Scripts\Activate.ps1` (PowerShell). Then run:

```sh
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
python -m pytest -q --cov=project_auditor
```

The [GitHub Actions workflow](.github/workflows/ci.yml) runs these checks on Linux and Windows. The tests include launching the desktop app from outside the repository and loading the sample project.

## Licenses

Project Auditor is available under the [MIT License](LICENSE). Third-party dependencies retain their own licenses.

The interface uses Onest under the [SIL Open Font License 1.1](source/frontend/fonts/OFL). Copyright 2021 [The Onest Project Authors](https://github.com/simpals/onest).
