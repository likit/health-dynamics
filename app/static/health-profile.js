(() => {
  const render = () => {
    document.querySelectorAll("[data-insight-chart-card]").forEach(card => {
      const sankey = card.querySelector("[data-health-journeys-sankey]");
      const sankeySpec = card.querySelector("[data-health-journeys-sankey-spec]");
      const sankeyMessage = card.querySelector("[data-health-journeys-message]");
      const sankeySelection = card.querySelector("[data-health-journeys-selection]");
      const sankeyHeading = card.querySelector("[data-health-journeys-heading]");
      const boxplot = card.querySelector("[data-health-journeys-boxplot]");
      const boxplotMessage = card.querySelector("[data-health-journeys-boxplot-message]");
      const distributionHeading = card.querySelector("[data-health-journeys-distribution-heading]");
      const distributionCaption = card.querySelector("[data-health-journeys-distribution-caption]");
      const journeyData = sankeySpec ? JSON.parse(sankeySpec.textContent) : null;
      const updateBoxplot = (data, label) => {
        if (!boxplot) return;
        const distribution = data?.distribution;
        const thai = document.documentElement.lang === "th";
        if (!distribution) {
          boxplot.hidden = true;
          if (boxplotMessage) {
            boxplotMessage.textContent = thai
              ? "เลือกกลุ่มเส้นทางสุขภาพด้านบนเพื่อดูการกระจายค่ารายปี"
              : "Select a health journey group above to view its annual distribution.";
            boxplotMessage.hidden = false;
          }
          if (distributionCaption) distributionCaption.textContent = thai
            ? "เลือกกลุ่มเพื่อดูค่าตัวชี้วัดของกลุ่มนั้นในแต่ละปี"
            : "Choose a group to see its indicator values across years.";
          return;
        }
        if (distributionHeading) distributionHeading.textContent = `${thai ? "การกระจายค่ารายปี · " : "Annual Value Distribution · "}${label}`;
        if (distributionCaption) distributionCaption.textContent = thai
          ? `${distribution.indicatorLabel} · แสดงค่าต่ำสุด ควอไทล์ที่ 1 มัธยฐาน ควอไทล์ที่ 3 และค่าสูงสุด`
          : `${distribution.indicatorLabel} · Boxes show the 25th to 75th percentiles, with the median and full observed range.`;
        const visible = distribution.data.some(values => values !== null);
        boxplot.hidden = !visible;
        if (boxplotMessage) {
          const hasSuppressed = distribution.suppressedYears.length > 0;
          boxplotMessage.textContent = hasSuppressed
            ? (thai
              ? `ซ่อนบางปีเพื่อความเป็นส่วนตัว เนื่องจากมีผู้เข้าร่วมน้อยกว่า ${distribution.minimumCellSize} คน`
              : `Some years are hidden for privacy because fewer than ${distribution.minimumCellSize} participants have values.`)
            : "";
          boxplotMessage.hidden = !hasSuppressed;
        }
        if (!visible) return;
        const plottedYears = distribution.years.filter((_, index) => distribution.data[index] !== null);
        const plottedData = distribution.data.filter(values => values !== null);
        const chart = boxplot.chartInstance || window.echarts.init(boxplot);
        boxplot.chartInstance = chart;
        chart.setOption({
          animationDuration: 350,
          tooltip: { trigger: "item", formatter: item => {
            const values = item.data || [];
              return `${plottedYears[item.dataIndex]} · ${distribution.indicatorLabel}<br>` +
              `${thai ? "ต่ำสุด" : "Min"}: ${values[0]}<br>${thai ? "ควอไทล์ที่ 1" : "Q1"}: ${values[1]}<br>` +
              `${thai ? "มัธยฐาน" : "Median"}: ${values[2]}<br>${thai ? "ควอไทล์ที่ 3" : "Q3"}: ${values[3]}<br>` +
              `${thai ? "สูงสุด" : "Max"}: ${values[4]}`;
          }},
          grid: { left: 56, right: 24, top: 18, bottom: 36 },
          xAxis: { type: "category", data: plottedYears, name: thai ? "ปี" : "Year", nameLocation: "middle", nameGap: 26 },
          yAxis: { type: "value", name: distribution.indicatorLabel, nameLocation: "middle", nameGap: 42, scale: true },
          series: [{ type: "boxplot", data: plottedData, itemStyle: { color: "#d9e8e8", borderColor: "#0f766e" } }]
        }, { notMerge: true });
        chart.resize();
      };
      const updateSankey = data => {
        if (!sankey || !data) return;
        if (!data.available || !window.echarts) {
          sankey.hidden = true;
          if (sankeyMessage) {
            sankeyMessage.textContent = data.message || (document.documentElement.lang === "th"
              ? "มีข้อมูลไม่เพียงพอที่จะแสดงเส้นทางนี้อย่างปลอดภัย"
              : "There is not enough data to display this journey safely.");
            sankeyMessage.hidden = false;
          }
          return;
        }
        sankey.hidden = false;
        if (sankeyMessage) {
          sankeyMessage.textContent = data.message || "";
          sankeyMessage.hidden = !data.message;
        }
        const chart = sankey.chartInstance || window.echarts.init(sankey);
        sankey.chartInstance = chart;
        chart.setOption({
          animationDuration: 450,
          tooltip: { trigger: "item", triggerOn: "mousemove", formatter: item => {
            const datum = item.data || {};
            if (item.dataType === "edge") {
              return `${datum.sourceLabel || datum.source} → ${datum.targetLabel || datum.target}<br>${document.documentElement.lang === "th" ? "การเปลี่ยนแปลง" : "Participants"}: ${datum.value}`;
            }
            return datum.name || item.name;
          }},
          series: [{ type: "sankey", orient: "horizontal", left: 12, right: 150, top: 16, bottom: 16,
            nodeAlign: "justify", nodeSort: (a, b) => (a.sortOrder ?? 99) - (b.sortOrder ?? 99),
            nodeGap: 22, nodeWidth: 20, layoutIterations: 32,
            data: data.nodes, links: data.links,
            emphasis: { focus: "adjacency" },
            lineStyle: { color: "source", opacity: 0.32, curveness: 0.5 },
            label: { color: "#35434a", fontSize: 12, width: 135, overflow: "truncate",
              formatter: item => item.data?.label || item.name }
          }]
        }, { notMerge: true });
        sankey.chartInstance.resize();
      };
      card.updateJourneySelection = (archetype, label) => {
        if (!journeyData) return;
        const selecting = card.dataset.selectedJourneyArchetype !== archetype;
        card.dataset.selectedJourneyArchetype = selecting ? archetype : "";
        card.querySelectorAll("[data-health-journey-segment]").forEach(segment => {
          segment.setAttribute("aria-pressed", String(selecting && segment.dataset.archetype === archetype));
        });
        if (sankeySelection) {
          sankeySelection.textContent = selecting
            ? `${document.documentElement.lang === "th" ? "กำลังแสดงเส้นทาง:" : "Showing journey:"} ${label} · ${document.documentElement.lang === "th" ? "เลือกซ้ำเพื่อแสดงทุกกลุ่ม" : "select again to show all groups"}`
            : "";
        }
        if (sankeyHeading) sankeyHeading.textContent = selecting
          ? `${document.documentElement.lang === "th" ? "การเปลี่ยนแปลงระหว่างผลตรวจ · " : "Movement Between Checkups · "}${label}`
          : (document.documentElement.lang === "th" ? "การเปลี่ยนแปลงระหว่างผลตรวจ" : "Movement Between Checkups");
        const selectedData = selecting ? (journeyData.by_archetype?.[archetype] || { available: false }) : journeyData;
        updateSankey(selectedData);
        updateBoxplot(selectedData, selecting ? label : (document.documentElement.lang === "th" ? "ทุกกลุ่ม" : "All Journeys"));
      };
      const charts = [...card.querySelectorAll("[data-health-profile-chart], [data-health-profile-archetype-chart]")];
      charts.forEach(chart => {
      const spec = chart.matches("[data-health-profile-archetype-chart]")
        ? card.querySelector("[data-health-profile-archetype-spec]")
        : chart.parentElement.querySelector("[data-health-profile-spec]");
      if (!spec || chart.dataset.rendered) return;
      chart.dataset.rendered = "true";
      const failed = () => {
        const message = chart.parentElement.querySelector("[data-chart-error]");
        if (message) message.hidden = false;
      };
      if (!window.vegaEmbed) { failed(); return; }
      const chartSpec = JSON.parse(spec.textContent);
      const briefing = document.body.classList.contains("briefing-dashboard");
      const minimumWidth = chart.matches("[data-health-profile-archetype-chart]") ? 520 : (card.id === "health-profile-card" ? 300 : 460);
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
      if (sankey && sankeySpec && !sankey.dataset.rendered) {
        sankey.dataset.rendered = "true";
        if (window.echarts) {
          updateSankey(journeyData);
          updateBoxplot(journeyData, document.documentElement.lang === "th" ? "ทุกกลุ่ม" : "All Journeys");
          const resize = new ResizeObserver(() => sankey.chartInstance?.resize());
          resize.observe(sankey);
          sankey.resizeObserver = resize;
          if (boxplot) {
            const boxplotResize = new ResizeObserver(() => boxplot.chartInstance?.resize());
            boxplotResize.observe(boxplot);
            boxplot.resizeObserver = boxplotResize;
          }
        } else {
          sankey.dataset.rendered = "false";
        }
      }
    });
    document.querySelectorAll("[data-ncd-risk-count-chart]").forEach(chart => {
      const card = chart.closest(".section-card");
      const specNode = card?.querySelector("[data-ncd-risk-count-spec]");
      if (!specNode || chart.dataset.rendered || !window.echarts) return;
      const data = JSON.parse(specNode.textContent);
      if (!data.available) return;
      const thai = document.documentElement.lang === "th";
      const categories = thai ? ["1 รายการ", "2 รายการ", "3 รายการ"] : ["1 risk", "2 risks", "3 risks"];
      const instance = window.echarts.init(chart);
      chart.chartInstance = instance;
      chart.dataset.rendered = "true";
      instance.setOption({
        animationDuration: 350,
        color: ["#718096", "#0f766e"],
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, formatter: items => {
          const group = categories[items[0]?.dataIndex] || "";
          return `${group}<br>${items.map(item => `${item.marker}${item.seriesName}: ${Number(item.value).toFixed(1)}%`).join("<br>")}`;
        } },
        legend: { top: 4, data: data.series.map(row => row.name) },
        grid: { left: 64, right: 24, top: 42, bottom: 48, containLabel: true },
        xAxis: { type: "category", data: categories, name: thai ? "จำนวนความเสี่ยง" : "Number of risks", nameLocation: "middle", nameGap: 30 },
        yAxis: { type: "value", min: 0, max: 100, interval: 25, axisLabel: { formatter: "{value}%" }, name: thai ? "ร้อยละของผู้มีผลตรวจครบ" : "Share of complete cohort", nameLocation: "middle", nameGap: 48 },
        series: data.series.map(row => ({
          name: row.name, type: "bar", data: row.data, barMaxWidth: 48,
          label: { show: true, position: "top", formatter: item => `${Number(item.value).toFixed(1)}%` },
          emphasis: { focus: "series" },
        })),
      });
      const observer = new ResizeObserver(() => instance.resize());
      observer.observe(chart);
      chart.resizeObserver = observer;
    });
  };
  document.addEventListener("htmx:beforeCleanupElement", event => {
    const root = event.detail.elt;
    const cards = [...(root.matches?.("[data-insight-chart-card]") ? [root] : []),
      ...(root.querySelectorAll?.("[data-insight-chart-card]") || [])];
    cards.forEach(card => {
      card.chartResizeObserver?.disconnect();
      card.chartView?.finalize();
      card.querySelectorAll("[data-health-journeys-sankey]").forEach(chart => {
        chart.resizeObserver?.disconnect();
        chart.chartInstance?.dispose();
      });
      card.querySelectorAll("[data-health-journeys-boxplot]").forEach(chart => {
        chart.resizeObserver?.disconnect();
        chart.chartInstance?.dispose();
      });
    });
    const riskCharts = [
      ...(root.matches?.("[data-ncd-risk-count-chart]") ? [root] : []),
      ...(root.querySelectorAll?.("[data-ncd-risk-count-chart]") || []),
    ];
    riskCharts.forEach(chart => {
      chart.resizeObserver?.disconnect();
      chart.chartInstance?.dispose();
    });
  });
  document.addEventListener("htmx:afterSwap", render);
  document.addEventListener("click", event => {
    const segment = event.target.closest?.("[data-health-journey-segment]");
    if (!segment) return;
    const card = segment.closest("[data-insight-chart-card]");
    card?.updateJourneySelection?.(segment.dataset.archetype, segment.dataset.label);
  });
  document.addEventListener("change", event => {
    const source = event.target;
    if (!source?.matches?.("#health-profile-indicator, #health-journeys-indicator")) return;
    const otherId = source.id === "health-profile-indicator" ? "health-journeys-indicator" : "health-profile-indicator";
    const other = document.getElementById(otherId);
    if (other && other.value !== source.value) {
      other.value = source.value;
      window.htmx?.trigger(other, "change");
    }
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", render);
  else render();
})();
