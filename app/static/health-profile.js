(() => {
  const render = () => {
    document.querySelectorAll("[data-insight-chart-card]").forEach(card => {
      const chart = card.querySelector("[data-health-profile-chart]");
      const spec = card.querySelector("[data-health-profile-spec]");
      if (!chart || !spec || chart.dataset.rendered) return;
      chart.dataset.rendered = "true";
      const failed = () => {
        const message = card.querySelector("[data-chart-error]");
        if (message) message.hidden = false;
      };
      if (!window.vegaEmbed) { failed(); return; }
      const chartSpec = JSON.parse(spec.textContent);
      const briefing = document.body.classList.contains("briefing-dashboard");
      const minimumWidth = card.id === "health-profile-card" ? 300 : 460;
      if (briefing) {
        // Presentation only: keep source values, scales, sorting and tooltips intact.
        chartSpec.background = "transparent";
        chartSpec.width = Math.max(minimumWidth, chart.clientWidth);
        chartSpec.autosize = { type: "fit", contains: "padding", resize: true };
        chartSpec.config = {
          ...chartSpec.config,
          font: '"Noto Sans Thai", "Leelawadee UI", Thonburi, sans-serif',
          axis: { ...chartSpec.config?.axis, labelColor: "#35434a", titleColor: "#4d5b61",
            domainColor: "#829095", tickColor: "#829095", gridColor: "#d7dcdd",
            labelFontSize: 13, titleFontSize: 12, labelPadding: 9, titlePadding: 14 },
          legend: { ...chartSpec.config?.legend, labelColor: "#35434a", titleColor: "#35434a" },
          title: { ...chartSpec.config?.title, color: "#172126" },
        };
        // Same semantic hues: normal teal, borderline amber, abnormal red, missing gray.
        const colors = chartSpec.encoding?.color?.scale;
        if (colors?.range) colors.range = colors.range.map(color => ({
          "#0f766e": "#40b9a5", "#b7791f": "#e6b55c", "#c2414b": "#ed7a87", "#94a3b8": "#a4b2c0"
        }[color] || color));
        if (chartSpec.mark?.color === "#0f766e") chartSpec.mark.color = "#40b9a5";
      }
      window.vegaEmbed(chart, chartSpec, { actions: false, renderer: "svg" })
        .then(result => {
          if (card.isConnected) {
            card.chartView = result;
            if (briefing) {
              result.view.addEventListener("click", (event, item) => {
                if (!item?.datum || !item.mark || item.mark.marktype !== "rect") return;
                if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
                chart.classList.remove("chart-selection-flash");
                void chart.offsetWidth;
                chart.classList.add("chart-selection-flash");
                const mark = event.target;
                if (mark?.classList) {
                  mark.classList.add("briefing-selected-mark");
                  mark.addEventListener("animationend", () => mark.classList.remove("briefing-selected-mark"), { once: true });
                }
              });
              chart.addEventListener("animationend", () => chart.classList.remove("chart-selection-flash"));
              // Keep the full label budget on phones; horizontal scrolling stays inside the card.
              const observer = new ResizeObserver(() => {
                if (card.isConnected) result.view.width(Math.max(minimumWidth, chart.clientWidth)).resize().runAsync().then(() => {
                  const overflow = chart.scrollWidth > chart.clientWidth + 1;
                  chart.tabIndex = overflow ? 0 : -1;
                  if (overflow && !card.querySelector(".chart-overflow-note")) {
                    const note = document.createElement("p");
                    note.className = "chart-overflow-note is-size-7 has-text-grey";
                    note.textContent = document.documentElement.lang === "th" ? "เลื่อนกราฟในแนวนอนเพื่อดูรายละเอียดทั้งหมด" : "Scroll within the chart to see all details.";
                    chart.after(note);
                  }
                  const note = card.querySelector(".chart-overflow-note");
                  if (note) note.hidden = !overflow;
                });
              });
              observer.observe(chart);
              card.chartResizeObserver = observer;
            }
          }
          else result.finalize();
        }).catch(failed);
    });
  };
  document.addEventListener("htmx:beforeCleanupElement", event => {
    if (event.detail.elt.hasAttribute?.("data-insight-chart-card")) {
      event.detail.elt.chartResizeObserver?.disconnect();
      event.detail.elt.chartView?.finalize();
    }
  });
  document.addEventListener("htmx:afterSwap", render);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", render);
  else render();
})();
