# Should Finance approve the subscription forecast?

**Recommendation — return the plan for revision.** The proposed spending exceeds the annual budget by USD 7,501.24. The revenue target also lacks support in the subscription schedule. Resolve both before using the plan to evaluate sales.

## Business context

Team Workspace is a fictional productivity software pilot. It sells team seats and personal plans and targets 500 active seats by month 12. All figures below are synthetic and in USD. The recommendations describe a worked example. There was no client deployment.

## Problem and objectives

A sales lead sees 13,570 in receipts against a target of 15,000. Attributing the entire difference to sales would hold the team responsible for a planning error. Finance needs a defensible baseline, a breakdown of the operating loss and a list of decisions that require evidence.

## Scope and requirements

The review covers the [12-month plan](../source/src/project_auditor/sample/project.json), the first month of [recorded results](../source/src/project_auditor/sample/actuals.json) and the [project brief](../source/src/project_auditor/sample/brief.txt).

| ID | Requirement | Acceptance criterion |
|---|---|---|
| R1 | Validate the submitted plan | Recalculate both sales lines, total revenue, expenses and gross margin. Compare the stated total with the sum of the submitted lines. |
| R2 | Explain operating performance | Volume and price effects add up to the sales variance. Subtracting the cost variance explains the profit variance. |
| R3 | Check spending authority | Compare the full horizon of operating expenses with the approved budget, keeping launch investment separate. |
| R4 | Preserve evidence | Each finding links to a task. Possible duplicates and text matches require human review. |

## Analytical approach and findings

The [current source](../README.md#run-the-latest-source-instead) shows nine findings in **Financial Audit** and one in **Document Review**. **Action Tracker** includes all ten. The [five arithmetic checks](../source/src/project_auditor/financial_audit.py) below use submitted minus recalculated values.

| Month one | Submitted | Calculation | Difference |
|---|---:|---:|---:|
| Team revenue | 9,500 | 100 × 90 = 9,000 | +500 |
| Personal revenue | 5,100 | 60 × 90 = 5,400 | −300 |
| Total revenue | 15,000 | 160 × 90 = 14,400 | +600 |
| Operating expenses | 17,000 | 10,500 + 1,500 + 2,000 + 160 × 18 = 16,880 | +120 |
| Gross margin | 75% | (90 − 18) / 90 = 80% | −5 pp |

The **Revenue subtotal** check compares the declared total with the two submitted lines. They add up to 14,600, leaving 400 of the 15,000 unexplained. The lines themselves exceed the model by 200 (500 − 300). The full correction is **400 + 200 = 600**. Counting the subtotal gap again would overstate the error.

The remaining four findings call for different responses.

| Finding | Evidence | Recommended action and owner |
|---|---|---|
| Budget overrun | 237,501.24 projected against 230,000 approved | Finance should identify reductions or request approval for the excess. |
| Possible duplicate | Two entries for DEV-42 at 1,200 each | Accounts payable should match both entries to invoices and payments before reversing anything. |
| Growth assumption | 12% monthly growth exceeds the 10% review threshold | Sales should supply pipeline evidence and run a lower-growth scenario. The threshold is a review policy. |
| Funding discrepancy | The brief says 200,000 and the plan says 180,000 | The project lead should check the signed funding decision and update the outdated source. |

## Month-one decision

The [variance calculation](../source/src/project_auditor/performance.py) values lost volume at the planned price and price changes at actual volume. Six fewer subscriptions cost 540. A discount of 5 on 58 personal plans cost another 290. Spending exceeded the recalculated plan by 320.

| Operating result | USD |
|---|---:|
| Recalculated plan (14,400 − 16,880) | −2,480 |
| Volume effect | −540 |
| Price effect | −290 |
| Cost effect | −320 |
| Recorded result (13,570 − 17,200) | −3,630 |

Ask Sales to explain the discount and missed subscriptions separately. Ask Finance to reconcile the 320 overrun. Save an encrypted copy of the original plan. Record a review checkpoint, assign the findings in Action Tracker and repeat the review after corrections.

## Limitations

One month cannot establish a trend. Matching invoice references do not establish duplicate payment. Document checks rely on labels and extractable text. The model assumes immediate settlement and excludes taxes and financing costs.

[Back to Project Auditor](../README.md)
