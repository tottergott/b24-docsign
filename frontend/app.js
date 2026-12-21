(() => {
  "use strict";

  const MAX_FILE_SIZE = 20 * 1024 * 1024;
  const MAX_FILE_COUNT = 20;
  const ALLOWED_EXTENSIONS = new Set(
    ".pdf,.doc,.docx,.odt,.rtf,.txt,.csv,.xls,.xlsx,.ods,.ppt,.pptx,.odp,.jpg,.jpeg,.png,.gif,.webp,.zip,.7z,.rar,.tar,.gz,.py,.js,.ts,.html,.css,.json,.md"
      .split(","),
  );
  const API_BASE = (window.INTAKE_API_BASE_URL || "").replace(/\/+$/, "");
  const form = document.querySelector("#submission-form");
  const steps = [...document.querySelectorAll(".form-step")];
  const progressItems = [...document.querySelectorAll(".progress-item")];
  const errorBox = document.querySelector("#form-error");
  const noticeBox = document.querySelector("#form-notice");
  const fileInput = document.querySelector("#file-input");
  const dropzone = document.querySelector("#dropzone");
  const fileList = document.querySelector("#file-list");
  const state = { step: 1, files: [], submissionId: null, accessToken: null, polling: null };
  let uploadLimits = {
    maxFileSizeBytes: MAX_FILE_SIZE,
    maxFilesPerSubmission: MAX_FILE_COUNT,
    allowedExtensions: [...ALLOWED_EXTENSIONS],
  };
  let requestKey = null;
  let requestPayload = null;
  const formatter = new Intl.NumberFormat("ru-RU");

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
    noticeBox.hidden = true;
    errorBox.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function clearMessages() {
    errorBox.hidden = true;
    errorBox.textContent = "";
    noticeBox.hidden = true;
    noticeBox.textContent = "";
  }

  function setFieldError(name, message) {
    const target = document.querySelector(`[data-error-for="${name}"]`);
    if (target) target.textContent = message;
  }

  function validateStep(step) {
    let valid = true;
    clearMessages();
    document.querySelectorAll(".field-error").forEach((node) => (node.textContent = ""));
    document.querySelectorAll("[aria-invalid='true']").forEach((node) => node.removeAttribute("aria-invalid"));

    if (step === 1) {
      const required = [
        ["name", "Введите имя."],
        ["email", "Введите корректный адрес электронной почты."],
        ["phone", "Введите номер телефона."],
        ["project", "Укажите название проекта."],
      ];
      for (const [name, message] of required) {
        const input = form.elements.namedItem(name);
        const okay = input.checkValidity() && input.value.trim().length > 0;
        if (!okay) {
          valid = false;
          input.setAttribute("aria-invalid", "true");
          setFieldError(name, message);
        }
      }
    } else if (step === 2) {
      const selected = form.querySelectorAll('input[name="documentTypes"]:checked').length;
      if (!selected) {
        valid = false;
        setFieldError("documents", "Выберите хотя бы один тип документа.");
      }
      if (!state.files.length) {
        valid = false;
        setFieldError("files", "Добавьте хотя бы один файл проекта.");
      }
    } else if (step === 3) {
      const personal = form.elements.namedItem("consentPersonal");
      const terms = form.elements.namedItem("consentTerms");
      if (!personal.checked || !terms.checked) {
        valid = false;
        if (!personal.checked) personal.setAttribute("aria-invalid", "true");
        if (!terms.checked) terms.setAttribute("aria-invalid", "true");
        setFieldError("consents", "Чтобы отправить заявку, подтвердите оба согласия.");
      }
    }

    if (!valid) {
      const firstInvalid = form.querySelector('[aria-invalid="true"]');
      firstInvalid?.focus({ preventScroll: true });
    }
    return valid;
  }

  function updateStep(next) {
    state.step = next;
    steps.forEach((element) => element.classList.toggle("is-visible", Number(element.dataset.step) === next));
    progressItems.forEach((item) => {
      const index = Number(item.dataset.progress);
      item.classList.toggle("is-active", index === next);
      item.classList.toggle("is-complete", index < next);
    });
    document.querySelector("#step-kicker").textContent = `Шаг ${next} из 3`;
    document.querySelector("#form-title").textContent = ["Контактные данные", "Материалы", "Проверка"][next - 1];
    document.querySelector("#form-subtitle").textContent = [
      "Укажите, как с вами связаться и к какому проекту относятся материалы.",
      "Выберите документы и прикрепите файлы.",
      "Проверьте заявку и подтвердите согласия.",
    ][next - 1];
    document.querySelector("#back-button").hidden = next === 1;
    document.querySelector("#next-button").hidden = next === 3;
    document.querySelector("#submit-button").hidden = next !== 3;
    if (next === 3) populateReview();
    document.querySelector(".form-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} Б`;
    if (bytes < 1024 * 1024) return `${formatter.format(Math.round(bytes / 1024))} КБ`;
    return `${(bytes / (1024 * 1024)).toLocaleString("ru-RU", { maximumFractionDigits: 1 })} МБ`;
  }

  function renderFiles() {
    fileList.replaceChildren();
    state.files.forEach((item, index) => {
      const row = document.createElement("div");
      row.className = "file-row";
      const type = document.createElement("span");
      type.className = "file-type-icon";
      type.textContent = item.file.name.split(".").pop().slice(0, 4);
      type.setAttribute("aria-hidden", "true");
      const info = document.createElement("span");
      info.className = "file-info";
      const name = document.createElement("span");
      name.className = "file-name";
      name.textContent = item.file.name;
      const meta = document.createElement("span");
      meta.className = "file-meta";
      meta.textContent = `${formatBytes(item.file.size)} · ${item.fileId ? "Загружен" : "Готов к отправке"}`;
      info.append(name, meta);

        const replace = document.createElement("button");
        replace.type = "button";
        replace.className = "file-remove";
        replace.title = `Заменить файл ${item.file.name}`;
        replace.setAttribute("aria-label", `Заменить файл ${item.file.name}`);
        replace.textContent = "↻";
        const replaceInput = document.createElement("input");
        replaceInput.type = "file";
        replaceInput.hidden = true;
        replaceInput.accept = uploadLimits.allowedExtensions.join(",");
        replace.addEventListener("click", () => replaceInput.click());
        replaceInput.addEventListener("change", async () => {
          const nextFile = replaceInput.files?.[0];
          if (nextFile) await replaceFile(index, nextFile);
        });

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "file-remove";
      remove.textContent = "×";
      remove.title = `Удалить файл ${item.file.name}`;
      remove.setAttribute("aria-label", `Удалить файл ${item.file.name}`);
      remove.addEventListener("click", async () => {
        if (item.fileId && state.submissionId) {
          try {
            await api(`/api/v1/submissions/${state.submissionId}/files/${item.fileId}`, {
              method: "DELETE",
              headers: authHeaders(),
            });
          } catch (error) {
            showError(`Не удалось удалить файл с сервера. ${error.message}`);
            return;
          }
        }
        state.files.splice(index, 1);
        renderFiles();
      });
      row.append(type, info, replace, replaceInput, remove);
      fileList.append(row);
    });
    const count = state.files.length;
    document.querySelector("#file-count").textContent = `${count} ${plural(count, ["файл", "файла", "файлов"])}`;
    document.querySelector("#file-guidance").textContent =
      `До ${formatBytes(uploadLimits.maxFileSizeBytes)} каждый · Документы, изображения, презентации, архивы и код`;
  }

  function plural(number, forms) {
    const mod100 = number % 100;
    if (mod100 >= 11 && mod100 <= 14) return forms[2];
    const mod10 = number % 10;
    return mod10 === 1 ? forms[0] : mod10 >= 2 && mod10 <= 4 ? forms[1] : forms[2];
  }

  function fileValidationError(file, count = state.files.length) {
      const extension = `.${file.name.split(".").pop().toLowerCase()}`;
      if (!uploadLimits.allowedExtensions.includes(extension)) {
        return `Формат файла «${file.name}» не поддерживается. Проверьте список разрешённых типов.`;
      }
      if (file.size === 0) {
        return `Файл «${file.name}» пустой. Выберите другой файл.`;
      }
      if (file.size > uploadLimits.maxFileSizeBytes) {
        return `Файл «${file.name}» больше ${formatBytes(uploadLimits.maxFileSizeBytes)}. Выберите файл меньшего размера.`;
      }
      if (count >= uploadLimits.maxFilesPerSubmission) {
        return `Можно прикрепить не более ${uploadLimits.maxFilesPerSubmission} файлов.`;
      }
      return null;
  }

  function addFiles(fileCollection) {
    clearMessages();
    const incoming = [...fileCollection];
    for (const file of incoming) {
      const validationError = fileValidationError(file);
      if (validationError) {
        showError(validationError);
        continue;
      }
      const duplicate = state.files.some((item) => item.file.name === file.name && item.file.size === file.size);
      if (!duplicate) state.files.push({ file, fileId: null });
    }
    renderFiles();
    fileInput.value = "";
  }

  async function replaceFile(index, nextFile) {
    clearMessages();
    const validationError = fileValidationError(nextFile, state.files.length - 1);
    if (validationError) {
      showError(validationError);
      return;
    }
    const previous = state.files[index];
    if (previous?.fileId && state.submissionId) {
      try {
        await api(`/api/v1/submissions/${state.submissionId}/files/${previous.fileId}`, {
          method: "DELETE",
          headers: authHeaders(),
        });
      } catch (error) {
        showError(`Не удалось заменить файл на сервере. ${error.message}`);
        return;
      }
    }
    state.files[index] = { file: nextFile, fileId: null };
    renderFiles();
  }

  function populateReview() {
    const selected = [...form.querySelectorAll('input[name="documentTypes"]:checked')]
      .map((input) => input.closest(".choice-card").querySelector("strong").textContent);
    const details = [
      ["Имя", form.elements.namedItem("name").value.trim()],
      ["Электронная почта", form.elements.namedItem("email").value.trim()],
      ["Телефон", form.elements.namedItem("phone").value.trim()],
      ["Проект", form.elements.namedItem("project").value.trim()],
      ["Документы", selected.join(", ")],
    ];
    const list = document.querySelector("#review-details");
    list.replaceChildren();
    for (const [label, value] of details) {
      const block = document.createElement("div");
      const term = document.createElement("dt");
      term.textContent = label;
      const description = document.createElement("dd");
      description.textContent = value || "—";
      block.append(term, description);
      list.append(block);
    }
    document.querySelector("#review-files").textContent =
      `${state.files.length} ${plural(state.files.length, ["файл приложен", "файла приложено", "файлов приложено"])}: ${state.files.map(({ file }) => file.name).join(", ")}`;
  }

  function authHeaders() {
    return { Authorization: `Bearer ${state.accessToken}` };
  }

  function lockSubmissionDetails() {
    for (const input of form.querySelectorAll(
      'input:not([type="file"]), input[name="documentTypes"]',
    )) {
      input.disabled = true;
    }
  }

  async function api(path, options = {}) {
    let response;
    try {
      response = await fetch(`${API_BASE}${path}`, options);
    } catch {
      throw new Error("Не удалось соединиться с сервером. Проверьте подключение и повторите попытку.");
    }
    if (response.status === 204) return null;
    let body;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    if (!response.ok) {
      const detail = body?.detail;
      throw new Error(typeof detail === "string" ? detail : "Проверьте данные и повторите попытку.");
    }
    return body;
  }

  function submissionPayload() {
    return {
      author: {
        name: form.elements.namedItem("name").value.trim(),
        email: form.elements.namedItem("email").value.trim(),
        phone: form.elements.namedItem("phone").value.trim(),
      },
      project: { title: form.elements.namedItem("project").value.trim() },
      documentTypes: [...form.querySelectorAll('input[name="documentTypes"]:checked')].map((input) => input.value),
      consents: [
        { type: "personal_data", accepted: true, version: "2026-12" },
        { type: "materials_terms", accepted: true, version: "2026-12" },
      ],
    };
  }

  async function sendSubmission(event) {
    event.preventDefault();
    if (!validateStep(3)) return;
    const submit = document.querySelector("#submit-button");
    submit.disabled = true;
    submit.querySelector(".button-label").textContent = "Отправляем…";
    clearMessages();
    try {
      if (!requestKey) {
        requestKey = crypto.randomUUID();
        requestPayload = submissionPayload();
        lockSubmissionDetails();
      }
      if (!state.submissionId) {
        const created = await api("/api/v1/submissions", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Idempotency-Key": requestKey },
          body: JSON.stringify(requestPayload),
        });
        state.submissionId = created.submissionId;
        state.accessToken = created.accessToken;
        noticeBox.textContent =
          "Черновик сохранён. Основные данные зафиксированы, но вы ещё можете заменить или удалить файлы.";
        noticeBox.hidden = false;
      }
      for (const item of state.files) {
        if (item.fileId) continue;
        const data = new FormData();
        data.append("file", item.file, item.file.name);
        const uploaded = await api(`/api/v1/submissions/${state.submissionId}/files`, {
          method: "POST",
          headers: authHeaders(),
          body: data,
        });
        item.fileId = uploaded.fileId;
      }
      await api(`/api/v1/submissions/${state.submissionId}/submit`, {
        method: "POST",
        headers: authHeaders(),
      });
      showSuccess();
      await refreshStatus();
      state.polling = window.setInterval(refreshStatus, 5000);
    } catch (error) {
      showError(error.message);
    } finally {
      submit.disabled = false;
      submit.querySelector(".button-label").textContent = "Отправить заявку";
    }
  }

  function showSuccess() {
    form.hidden = true;
    document.querySelector(".form-heading").hidden = true;
    document.querySelector("#success-screen").hidden = false;
    document.querySelector("#submission-reference").textContent = state.submissionId.slice(0, 8).toUpperCase();
    document.querySelector("#check-status").addEventListener("click", refreshStatus);
  }

  async function refreshStatus() {
    if (!state.submissionId || !state.accessToken) return;
    try {
      const data = await api(`/api/v1/submissions/${state.submissionId}`, { headers: authHeaders() });
      const title = document.querySelector("#success-status-title");
      const description = document.querySelector("#success-status-description");
      const labels = {
        processing: ["Отправляем материалы", "Заявка обрабатывается."],
        materials_received: ["Материалы получены", "Заявка сохранена в системе."],
        awaiting_signature: ["Документы готовы", "Откройте документы и проверьте их перед подписанием."],
        signing: ["Документы на подписании", "Ожидаем завершения подписания."],
        signed: ["Документы подписаны", "Подписанные документы сохранены."],
        completed: ["Готово", "Заявка оформлена."],
        failed: ["Не удалось обработать заявку", "Пожалуйста, свяжитесь с менеджером."],
      };
      const [headline, copy] = labels[data.status] || ["Заявка обрабатывается", "Статус обновится автоматически."];
      title.textContent = headline;
      description.textContent = copy;

      const previews = Array.isArray(data.documents) ? data.documents : [];
      const container = document.querySelector("#document-previews");
      container.replaceChildren();
      for (const doc of previews) {
        if (!doc.url || !/^https?:\/\//i.test(doc.url)) continue;
        const link = document.createElement("a");
        link.className = "document-link";
        link.href = doc.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = doc.name || "Документ для ознакомления";
        const open = document.createElement("span");
        open.textContent = "Открыть ↗";
        link.append(open);
        container.append(link);
      }
      document.querySelector("#preview-empty").hidden = previews.some((doc) => doc.url);
      if (["completed", "failed"].includes(data.status) && state.polling) {
        window.clearInterval(state.polling);
        state.polling = null;
      }
    } catch {
      document.querySelector("#success-status-description").textContent =
        "Не удалось обновить статус. Нажмите «Обновить статус» позже.";
    }
  }

  document.querySelector("#next-button").addEventListener("click", () => {
    if (validateStep(state.step)) updateStep(state.step + 1);
  });
  document.querySelector("#back-button").addEventListener("click", () => {
    clearMessages();
    updateStep(Math.max(1, state.step - 1));
  });
  document.querySelectorAll("[data-edit-step]").forEach((button) => {
    button.addEventListener("click", () => updateStep(Number(button.dataset.editStep)));
  });
  fileInput.addEventListener("change", () => addFiles(fileInput.files));
  form.addEventListener("submit", sendSubmission);
  for (const eventName of ["dragenter", "dragover"]) {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.add("is-dragging");
    });
  }
  for (const eventName of ["dragleave", "drop"]) {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.remove("is-dragging");
    });
  }
  dropzone.addEventListener("drop", (event) => addFiles(event.dataTransfer.files));

  api("/api/v1/config")
    .then((config) => {
      uploadLimits = {
        maxFileSizeBytes: Number(config.maxFileSizeBytes) || MAX_FILE_SIZE,
        maxFilesPerSubmission: Number(config.maxFilesPerSubmission) || MAX_FILE_COUNT,
        allowedExtensions: Array.isArray(config.allowedExtensions)
          ? config.allowedExtensions.map((ext) => ext.toLowerCase())
          : [...ALLOWED_EXTENSIONS],
      };
      fileInput.accept = uploadLimits.allowedExtensions.join(",");
      renderFiles();
    })
    .catch(() => {
      noticeBox.textContent = "Не удалось получить ограничения загрузки. Будут использованы стандартные настройки.";
      noticeBox.hidden = false;
    });
})();
