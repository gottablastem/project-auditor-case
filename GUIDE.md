# Project Auditor user guide

[Install and run](README.md#run-locally) · [Sample files](source/src/project_auditor/sample/)

This guide follows the [current source](README.md#run-the-latest-source-instead). The examples use the synthetic **Team Workspace** project and USD. Use the built-in sample for the full review. Importing the project JSON alone loads the plan without the sample’s actuals, brief or risk register.

**Navigation.** Hover over the sidebar or tab to a section to see its name. The page moves aside as the menu opens. Select **Icons only** at the top left to keep it compact. Select the same button again to restore **Auto-expand**. For a permanently open menu, choose **Settings → Appearance → Sidebar → Always open**. The app remembers your choice. In a narrow window, use **Sections** instead.

## 1. Bring in a plan

To enter a plan by hand, choose **Project files → New project**. To revise one, choose **Edit plan** in **Overview** or **Financial Audit**. In the right panel, set the forecast period in **Profile**, prices and costs in **Model**, submitted figures in **Statements** and alert thresholds in **Rules**. Scroll through the fields without losing sight of **Apply**.

To import a plan, choose **Project files → Import JSON, CSV, XLSX**. Use [project.json](source/src/project_auditor/sample/project.json) as a template. Keep the field names unchanged, enter amounts without currency signs and use a decimal point.

| Format | Layout |
|:---|:---|
| JSON | One UTF-8 object with unique keys. |
| CSV | UTF-8, comma-separated. One header row and one data row. |
| XLSX | One header row and one data row on the active worksheet. Paste values, not formulas. |

CSV and XLSX accept up to 50 columns with unique names. JSON and CSV files must fit within 256,000 bytes. XLSX, PDF, DOCX and TXT files have a 5 MB limit.

**Keep assumptions and submitted totals separate.** `b2b`, `b2c` and `price` drive the calculation. The `revenue` field holds the total stated in the plan. Replacing it with your own calculation before importing would hide the discrepancy.

## 2. Check the first month

Open **Financial Audit**. In the **Revenue · Month 1** row, the difference is **submitted minus calculated**. Both sales channels use the same price and variable cost in the sample.

| Calculation | Month one (USD) |
|:---|---:|
| Revenue | (100 + 60) × 90 = 14,400 |
| Operating expenses | 160 × 18 + 10,500 + 1,500 + 2,000 = 16,880 |
| Operating profit | 14,400 − 16,880 = −2,480 |
| Net cash flow after the launch investment | −2,480 − 45,000 = −47,480 |
| Closing cash | 180,000 opening funds − 47,480 = 132,520 |

Operating expenses include variable costs, payroll, overhead and marketing. The launch investment reduces cash once, outside operating expenses.

**Revenue subtotal** compares the stated total with the two submitted lines: 15,000 − (9,500 + 5,100) = 400. This explains part of the 600 difference against the model. The remaining 200 comes from the two line items.

- **Rounding:** the app checks money to 0.01 in the plan currency before conversion. It rounds the gross margin once, half up, to the 0, 1 or 2 decimal places you supplied. For example, 66.7% matches a calculated 66.666…%, while 66.70% does not. Margin differences are in percentage points.
- **Ledger:** the app compares the ledger with declared expenses. If the declaration is missing or all three amounts differ, it also checks the ledger against the model. It reports each mismatch once. Missing declarations are informational and do not create tasks.

In **Plan vs actual**, the sign convention is **reported minus planned**. In [month 01](source/src/project_auditor/sample/actuals.json), revenue is 830 below plan and expenses are 320 above plan. Operating profit therefore falls short by 1,150.

Changing the plan keeps reported months intact. The sample has results through month 3, so you can shorten its 12-month forecast to 3 months, but not to 2.

## 3. Check supporting evidence

Open **Document Review** and inspect the [sample brief](source/src/project_auditor/sample/brief.txt). Line 8 states funding of 200,000. The plan uses 180,000. Ask for the funding agreement before changing either figure.

For another document, choose **Select PDF, DOCX or TXT**. Use searchable text and run OCR locally on scans first. Document Review accepts up to 500,000 characters of extracted text per file. PDFs are also limited to 100 pages. Line numbers refer to extracted text, so check matches against the original. Replacing or clearing the document removes assignments for its findings. Save a copy with document text and tasks first if you need to keep them.

In **Review history**, choose **Record review** before changing assumptions. A checkpoint lets you compare findings later. It cannot restore earlier inputs. Changes to a finding can reset its task assignment. For a resolved first-month check, look for its last saved assignment under **Action Tracker → Inactive assignments**. It is read-only and excluded from reports.

## 4. Save, back up and restore

- **Working file:** choose **Project files → Save encrypted copy** and use a unique passphrase of at least 12 characters. There is no password recovery. A project JSON export is not a backup.
- **Document content:** copies omit extracted text and related tasks by default. In standard mode, select **Include extracted text and document tasks** to keep them. If you omit document data, save under a new name. The original attachment is never embedded.
- **Backup:** open **Project files → Templates, procedures and backups → Create encrypted backup**. Save a new `.audit` file in a protected location outside the installation folder. To keep document findings, select **Include document text and tasks** in standard mode.
- **Recovery:** use **Restore from backup** in the same menu. Check the figures, review history and document settings, then save the restored project under another name. Test this with a sample before relying on a backup.

## 5. Share a report

Reports and data exports are unencrypted. HTML and Excel reports hide risk owners and task assignees by default. If you include them, the app still masks common email formats, including addresses with Cyrillic domains. Review the report for any addresses it missed.

Jira CSV leaves the assignee blank unless you opt in. If you include assignees, the CSV keeps their identifiers, including email addresses.

To block unencrypted exports, choose **Settings → Privacy → Restrict this session**. The restriction lasts until you quit. To apply it on each launch, turn on **Restricted mode at startup** in the same section. Restricted mode excludes document text and related tasks from new copies. It does not erase existing files or your operating system’s recent-file history.
