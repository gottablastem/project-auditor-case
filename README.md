# Project Auditor

Business analysis case study · [На русском](README.ru.md)

Project Auditor is a desktop application for analysts reviewing a project budget. It recalculates the forecast from the assumptions behind it, flags discrepancies and tracks the follow-up. After launch, the same plan serves as the baseline for monthly reviews.

This repository documents the prototype with synthetic data and screenshots. It contains no source code or installers.

## A subscription forecast that doesn’t add up

The plan lists **\$15,000** in first-month revenue. At \$90 each, 160 subscriptions would bring in **\$14,400**. Checking each sales line against its inputs explains only \$200 of the \$600 gap.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="revenue-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="revenue.png">
  <img src="revenue.png" alt="Financial Audit compares the submitted revenue of $15,000 with the calculated $14,400.">
</picture>

In **Financial Audit**, the **Actual** column shows the figures submitted in the plan. Recorded sales appear separately in **Plan vs actual**.

| Month one (USD) | Submitted | Quantity × price | Difference |
|:---|---:|---:|---:|
| Team seats | 9,500 | 100 × 90 = 9,000 | +500 |
| Personal subscriptions | 5,100 | 60 × 90 = 5,400 | −300 |
| **Stated total** | **15,000** | **160 × 90 = 14,400** | **+600** |

The two lines add up to **\$14,600**. That is \$200 above the calculation and **\$400 below the total in the same plan**.

**Recommendation:** use \$14,400 as the working forecast. The [task for Finance](action-tracker.png) is to verify the price and subscription counts. If the extra \$400 comes from another revenue source, add it as a separate line. Otherwise, correct the total.

## How a review works

1. **Set up the plan.** Start a project from scratch or use a template for software subscriptions or manufacturing. Enter the inputs or import one record from JSON, CSV or XLSX. The model covers 1 to 60 months. Set the budget, opening cash, launch investment and thresholds for follow-up.
2. **Check the figures.** Compare first-month sales, expenses and gross margin with the underlying volumes, prices and costs. Look for discrepancies with the expense ledger, possible duplicate entries and spending above budget. Check the original invoices before treating a match as a duplicate.
3. **Test the assumptions.** Compare three editable scenarios without changing the base plan. Adjust prices, volume or costs to see the effect on profit and cash. The model also estimates break-even, cash runway, payback, NPV and IRR. For subscriptions, acquisition and churn inputs support estimates of acquisition cost and customer lifetime value.
4. **Review the evidence.** Compare figures in a text PDF, DOCX or TXT brief with the plan. The app uses rules to match labels and amounts. Scans need OCR first. Check each match against the original. In the risk register, rate probability and impact from 1 to 5, name an owner and compare risk before and after mitigation.
5. **Follow up.** Assign a priority, owner and due date in **Action Tracker**. Save a checkpoint before revising the plan. Review history shows which findings changed between checks. For months with reported results, **Plan vs actual** separates the combined effect of volume and sales mix from changes in pricing and expenses.

## Reports and data handling

Export a PDF decision brief, an HTML or Excel report, a CSV of findings, or a task list for manual CSV import into Jira. The app does not connect to Jira. English and Russian are available for the interface and reports. You can change the reporting currency at a manual exchange rate without changing the original inputs. Settings also cover the theme, sidebar, reduced motion and privacy at startup.

The app works offline for one user. It requires no account and does not sync projects to a server. Project files and backups use AES-256-GCM encryption. There is no passphrase recovery. By default, a copy omits extracted document text and related assignments. Original attachments stay outside the project.

**Reports and data exports are unencrypted.** Restricted mode blocks these exports and excludes document text and tasks from new copies. The operating system may still keep a recent-file history.

## Implementation and limits

Python handles input validation with Pydantic and financial calculations with Decimal. PySide6 embeds the HTML, CSS and JavaScript interface in Qt WebEngine. A separate local process parses PDF, DOCX and XLSX files.

The cash forecast assumes immediate payments and collections. It excludes taxes and financing costs. Checkpoints help compare reviews but do not constitute a formal approval record.

## Verification

Version 3.0.2 is a test candidate. On Linux x86-64, **243 tests passed**. One Windows launcher test was skipped. The unsigned Linux AppImage loaded the sample in an offscreen Qt session. The final Windows and macOS packages remain unverified. These checks do not establish readiness for company-wide use.

## Credits

**Andrei Zhalybin (@gottablastem)** is the project author and lead developer.

Development assistance: ChatGPT (OpenAI).
