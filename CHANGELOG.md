# Changelog

## [3.0.6](https://github.com/gottablastem/project-auditor-case/releases/tag/v3.0.6) · Windows x64 · 2026-12-16

- The sidebar reverses more smoothly when you move the pointer in and out. Switching scenarios keeps the chart lines in place.
- HTML and Excel reports now mask common international email addresses, including those with Cyrillic domains, even when you include assignees.
- PDF and DOCX imports check text length as they read. The import process now has CPU and memory limits on Windows. On macOS, it has a CPU limit and stops if a memory check shows it is over budget.

## [3.0.5](https://github.com/gottablastem/project-auditor-case/releases/tag/v3.0.5) · Windows x64

- The installed Windows app now runs its main window in `ProjectAuditor.exe`. Document imports still use a separate process.
- One button at the top left switches between icons and a full sidebar. The app remembers the selection. **Auto-expand** remains available in **Settings**.
- **Edit plan** and **New project** reserve space for the right panel. The fields scroll separately from the heading and **Apply** button.
- Switching scenarios updates the monthly figures without rebuilding the entire page.

## 3.0.4 · Windows x64

- Online Setup installs Python and the required packages for your account. The app opens maximized and uses the Project Auditor icon for its window and Start menu shortcut.
- **Icons only** first appeared at the bottom of the sidebar. It keeps the menu compact on hover or keyboard focus.
- On slower devices, the workspace now moves with the sidebar instead of jumping to its final position.
- **Edit plan** opens an opaque panel over a steady backdrop.

## 3.0.3

- **Financial Audit** now checks whether the sales channels add up to the stated total. In the sample, a \$400 subtotal error and a \$200 difference in the channel figures explain the same \$600 gap against the forecast.
- Ledger checks report each mismatch once. Missing declarations appear as notes rather than follow-up tasks.
- Editing the forecast preserves recorded results. The forecast cannot end before the last reported month.
- The app validates encrypted project files more strictly and keeps decrypted values out of validation errors.

## 3.0.2

- Review a budget against prices, volumes and expenses. Compare three scenarios and track actual results by month.
- Assign findings, record review checkpoints and export reports. Save projects and backups as encrypted `.audit` files.
