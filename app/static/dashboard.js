(() => {
  const configNode = document.getElementById("dashboard-config");
  if (!configNode) return;
  const config = JSON.parse(configNode.textContent);

  // Initialize only tables actually present, once, including after an HTMX swap.
  const initTables = () => {
    if (document.querySelector('#dashboard-executive[data-section-state="loaded"]')) {
      document.body.classList.add("briefing-ready");
    }
    const $ = window.jQuery;
    if (!$?.fn?.DataTable) return;
    const definitions = {
      "burden-table": { paging: false, searching: false, info: false, ordering: false },
      "high-risk-table": { pageLength: 20, order: [[7, "desc"], [0, "asc"]], language: { search: config.tableSearch.people } },
      "movement-summary-table": { paging: false, searching: false, info: false, ordering: false },
      "department-movement-table": { pageLength: 10, order: [[4, "desc"], [5, "desc"]], language: { search: config.tableSearch.departments } },
      "measure-movement-table": { paging: false, info: false, order: [[0, "asc"]], language: { search: config.tableSearch.measures } },
      "priority-department-table": { paging: false, info: false, order: [[1, "desc"], [2, "desc"], [3, "desc"]], language: { search: config.tableSearch.priorities } }
    };
    Object.entries(definitions).forEach(([id, options]) => {
      const table = document.getElementById(id);
      if (table && !$.fn.dataTable.isDataTable(table)) $(table).DataTable(options);
    });
  };

  const sectionFailure = event => {
    const target = event.detail?.target || event.detail?.elt;
    const section = target?.closest?.("[data-dashboard-section]");
    if (!section) return;
    section.setAttribute("aria-busy", "false");
    section.dataset.sectionState = "error";
    const skeleton = section.querySelector("[data-section-skeleton]");
    if (skeleton) skeleton.hidden = true;
    const message = section.querySelector("[data-section-error]");
    if (message) message.hidden = false;
  };
  ["htmx:responseError", "htmx:sendError", "htmx:timeout", "htmx:swapError"].forEach(name => {
    document.addEventListener(name, sectionFailure);
  });
  document.addEventListener("htmx:beforeRequest", event => {
    const section = event.detail?.target?.closest?.("[data-dashboard-section]");
    if (!section) return;
    section.setAttribute("aria-busy", "true");
    const message = section.querySelector("[data-section-error]");
    if (message) message.hidden = true;
    const skeleton = section.querySelector("[data-section-skeleton]");
    if (skeleton) skeleton.hidden = false;
  });
  document.addEventListener("htmx:afterSwap", initTables);
  document.addEventListener("htmx:beforeCleanupElement", event => {
    const element = event.detail.elt;
    const $ = window.jQuery;
    if (element.tagName === "TABLE" && $?.fn?.dataTable?.isDataTable(element)) $(element).DataTable().destroy();
  });

  document.addEventListener("click", async event => {
    const placeholder = event.target.closest("[data-placeholder-question]");
    const input = document.getElementById("ask-ai-question");
    if (placeholder && input) { input.value = placeholder.dataset.placeholderQuestion; input.focus(); }
    const button = event.target.closest("#ask-ai-button");
    if (!button || !input) return;
    const status = document.getElementById("ask-ai-status");
    const error = document.getElementById("ask-ai-error");
    const output = document.getElementById("ask-ai-output");
    error.classList.add("is-hidden"); output.classList.add("is-hidden");
    const question = input.value.trim();
    if (!question) {
      error.textContent = config.messages.empty_question;
      error.classList.remove("is-hidden");
      return;
    }
    button.disabled = true; status.textContent = config.messages.generating;
    try {
      const response = await fetch(config.askUrl, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || config.unavailable);
      output.textContent = payload.answer; output.classList.remove("is-hidden");
      status.textContent = `${config.messages.generated} ${payload.model || ""} ${payload.generated_at || ""}`;
    } catch (failure) {
      error.textContent = failure.message || config.unavailable; error.classList.remove("is-hidden"); status.textContent = "";
    } finally { button.disabled = false; }
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initTables);
  else initTables();
})();
