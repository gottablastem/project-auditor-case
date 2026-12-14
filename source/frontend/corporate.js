// All file paths, passwords and the effective export policy remain native.
function corporateAction(cmd, arg) {
  const title = L("Templates and review", "Шаблоны и проверка");
  const rules = L("Audit procedure", "Регламент проверки");
  const backup = L("Create encrypted backup", "Создать резервную копию");
  const restore = L("Restore from backup", "Восстановить из копии");
  const restrict = L("Restrict this session", "Ограничить сеанс");
  const presets = Object.entries(state.presets);
  const links = (action, field) =>
    presets.map(([id, preset]) => btn(action, preset[field], id)).join("");
  const group = (name, buttons) =>
    "<h3>" + esc(name) + '</h3><div class="files">' + buttons + "</div>";
  const paragraph = (value) => "<p>" + esc(value) + "</p>";
  switch (cmd) {
    case "corporate":
      dialog(title,
        group(L("Start a project", "Новый проект"), links("startTemplate", "sector")) +
        group(L("Current project", "Текущий проект"),
          btn("reviewRules", rules) + btn("backup", backup) + btn("restore", restore) +
          (state.restricted ? btn("privacy", L("Restricted mode", "Ограниченный режим"))
            : btn("restrictSession", restrict))) +
        group(L("Synthetic examples", "Демопроекты"), links("training", "sector")));
      break;
    case "training":
      run("template", { sector: arg, mode: "demo" });
      break;
    case "startTemplate": {
      const preset = state.presets[arg];
      dialog(preset.sector,
        paragraph(L(
          "Start with a 12-month plan, zero amounts, one example risk and a review procedure. Replace the risk ratings and enter your figures before using the results.",
          "В шаблоне план на 12 месяцев, нулевые суммы, пример риска и регламент. До анализа заполните план и уточните оценки риска.",
        )) +
        '<input type="hidden" name="mode" value="new">' +
        '<input type="hidden" name="sector" value="' + esc(arg) + '">' +
        input("name", "", "text", true) +
        "<label>" + L("Input currency", "Валюта данных") +
        select("currency", state.codes, ru ? "RUB" : "USD", (v) => v) + "</label>",
        "template");
      break;
    }
    case "reviewRules": {
      const plan = state.project;
      const current = state.procedure || state.presets.subscriptions;
      const item = arg ? state.presets[arg] : {
        ...current,
        growth_limit: plan.growth_limit,
        variance_limit: plan.variance_limit,
      };
      const field = (key, label) =>
        "<label>" + esc(label) + '<input required maxlength="500" name="' +
        key + '" value="' + esc(item[key]) + '"></label>';
      const step = (key, label) =>
        "<label>" + esc(label) + '<textarea required rows="3" maxlength="500" name="' +
        key + '">' + esc(item[key]) + "</textarea></label>";
      dialog(rules,
        group(L("Fill from a preset", "Заполнить по образцу"), links("reviewRules", "title")) +
        (!arg && !state.procedure ? paragraph(L(
          "Sample steps. Edit them to create your procedure.",
          "Пример шагов регламента. Их можно изменить.",
        )) : "") +
        field("title", L("Procedure name", "Название регламента")) +
        '<div class="fields">' +
        field("growth_limit", L("Monthly growth limit, %", "Порог роста в месяц, %")) +
        field("variance_limit", L("Plan variance limit, %", "Порог отклонения от плана, %")) +
        "</div>" +
        step("prepare", L("1. Prepare evidence", "1. Подготовка данных")) +
        step("check", L("2. Reconcile", "2. Сверка")) +
        step("close", L("3. Follow up", "3. Контроль исполнения")) +
        paragraph(L(
          "Applying replaces the procedure and recalculates findings. Changed or removed findings lose their assignments. Other limits stay unchanged. Save an encrypted copy to keep the procedure.",
          "Регламент заменится, замечания пересчитаются. Назначения по изменённым и снятым замечаниям сбросятся. Другие пороги не изменятся. Чтобы сохранить регламент, создайте зашифрованную копию.",
        )), "procedure");
      break;
    }
    case "backup":
      dialog(backup,
        paragraph(L(
          "Choose a new .audit file in approved storage. Use a unique password of at least 12 characters. It cannot be recovered. The working copy stays unchanged.",
          "Выберите новый файл .audit в разрешённой папке. Задайте уникальный пароль от 12 символов. Восстановить пароль нельзя. Рабочая копия не изменится.",
        )) +
        (state.brief && !state.restricted
          ? '<label class="privacyOption"><input type="checkbox" name="includeDocument"><span>' +
            L("Include document text and tasks", "Включить текст и задачи документа") + "</span></label>"
          : paragraph(L("Document text and tasks are excluded.", "Без текста и задач документа."))) +
        btn("confirmBackup", L("Choose a new file", "Выбрать новый файл"), "", "primary"));
      break;
    case "confirmBackup":
      run("backup", { includeDocument: !!modal.querySelector("[name=includeDocument]:checked") });
      break;
    case "restore":
      dialog(restore,
        paragraph(L(
          "Open a password-protected .audit backup in memory. The app will not overwrite the backup. Save your restored work under another name.",
          "Откройте копию .audit по паролю. При восстановлении исходный файл не изменится. Сохраните рабочую копию под другим именем.",
        )) + btn("confirmRestore", L("Select backup", "Выбрать копию"), "", "primary"));
      break;
    case "confirmRestore":
      run("restore");
      break;
    case "restrictSession":
      dialog(restrict,
        paragraph(L(
          "Until you exit the app, all projects will allow only encrypted saves and backups without document text or document tasks. Existing files are unchanged.",
          "До выхода из приложения для всех проектов доступны только зашифрованные файлы и копии без текста и задач документа. Ранее сохранённые файлы не изменятся.",
        )) + btn("confirmRestriction", restrict, "", "primary"));
      break;
    case "confirmRestriction":
      run("lock_session");
      break;
  }
}
