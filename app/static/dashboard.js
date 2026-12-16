(() => {
  const sectionFailure = event => {
    const target = event.detail?.target || event.detail?.elt;
    const section = target?.closest?.("[data-dashboard-section]");
    if (!section) return;
    section.setAttribute("aria-busy", "false");
    section.dataset.sectionState = "error";
    const loading = section.querySelector("[data-section-loading]");
    if (loading) loading.hidden = true;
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
    const loading = section.querySelector("[data-section-loading]");
    if (loading) loading.hidden = false;
  });

  const configNode = document.getElementById("dashboard-config");
  if (!configNode) return;
  const config = JSON.parse(configNode.textContent);

  const initExecutiveStream = section => {
    const streamUrl = section.dataset.executiveStreamUrl;
    if (!streamUrl || section.dataset.streamStarted === "true") return;
    section.dataset.streamStarted = "true";
    const locale = new URL(streamUrl, window.location.href).searchParams.get("lang") || "en";
    const loader = section.querySelector("[data-section-loading]");
    const error = section.querySelector("[data-section-error]");
    let preview = null;
    const showPreview = summary => {
      if (!preview) {
        preview = document.createElement("div");
        preview.className = "notification is-light mb-5";
        preview.setAttribute("aria-live", "polite");
        const label = document.createElement("p");
        label.className = "has-text-weight-semibold mb-2";
        label.dataset.previewLabel = "true";
        label.textContent = locale === "th" ? "สรุปจากหลักฐานที่ตรวจสอบแล้ว · AI กำลังปรับปรุง" : "Evidence-based summary · AI is refining";
        const content = document.createElement("p");
        content.dataset.previewContent = "true";
        content.style.whiteSpace = "pre-line";
        preview.append(label, content);
        section.insertBefore(preview, section.querySelector("[data-section-error]"));
        if (loader) loader.hidden = true;
      }
      preview.querySelector("[data-preview-content]").textContent = summary;
    };
    const fail = () => {
      if (loader) loader.hidden = true;
      if (preview) preview.remove();
      section.setAttribute("aria-busy", "false");
      section.dataset.sectionState = "error";
      if (error) error.hidden = false;
    };
    fetch(streamUrl, { headers: { Accept: "text/event-stream" } }).then(async response => {
      if (!response.ok || !response.body) throw new Error("Executive summary stream unavailable");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = "";
      let complete = false;
      while (true) {
        const { value, done } = await reader.read();
        pending += decoder.decode(value || new Uint8Array(), { stream: !done });
        const events = pending.split("\n\n");
        pending = events.pop() || "";
        for (const block of events) {
          const eventName = block.match(/^event:\s*(.+)$/m)?.[1]?.trim();
          const dataLine = block.split("\n").find(line => line.startsWith("data:"));
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine.slice(5).trim());
          if (eventName === "preview") {
            showPreview(payload);
          } else if (eventName === "progress") {
            const label = preview?.querySelector("[data-preview-label]");
            if (label) label.textContent = locale === "th" ? "สรุปจากหลักฐานที่ตรวจสอบแล้ว · กำลังรับและตรวจสอบคำตอบจาก AI" : "Evidence-based summary · receiving and validating the AI response";
          } else if (eventName === "complete") {
            const parsed = new DOMParser().parseFromString(payload, "text/html");
            parsed.querySelectorAll("[hx-swap-oob]").forEach(node => {
              const target = document.getElementById(node.id);
              if (target) {
                target.innerHTML = node.innerHTML;
                window.htmx?.process(target);
              }
              node.remove();
            });
            const replacement = parsed.querySelector("#dashboard-executive");
            if (!replacement) throw new Error("Executive summary response was incomplete");
            section.replaceWith(replacement);
            window.htmx?.process(replacement);
            document.body.classList.add("briefing-ready");
            initTables();
            complete = true;
            break;
          } else if (eventName === "error") {
            throw new Error(String(payload || "Executive summary generation failed"));
          }
        }
        if (complete || done) break;
      }
      if (!complete) fail();
    }).catch(() => fail());
  };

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
  const startExecutiveStreams = () => document.querySelectorAll("[data-executive-stream-url]").forEach(initExecutiveStream);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", startExecutiveStreams);
  else startExecutiveStreams();
})();
