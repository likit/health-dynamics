const ageLimit = document.getElementById("bmi-age-limit");

if (ageLimit) {
  const chart = ageLimit.closest(".explore-age-chart");
  const output = chart.querySelector("[data-age-limit]");
  const rows = chart.querySelectorAll("[data-age-upper]");
  const data = JSON.parse(chart.querySelector("[data-age-chart-data]").textContent);
  const points = data.bands.flatMap(band => band.series.map(point => ({
    ...point,
    upper: band.upper,
    age_band: `${band.start}–${band.upper}`,
    year: String(point.year),
  })));
  const views = [];
  const update = () => {
    output.value = ageLimit.value;
    for (const row of rows) {
      row.hidden = Number(row.dataset.ageUpper) > ageLimit.valueAsNumber;
    }
    for (const view of views) view.signal("ageLimit", ageLimit.valueAsNumber).runAsync();
  };
  ageLimit.addEventListener("input", update);
  update();
  chart.querySelector("[data-age-controls]").hidden = false;

  if (window.vegaEmbed) {
    const thai = document.documentElement.lang === "th";
    const ageTitle = thai ? "ช่วงอายุ (ปี)" : "Age band (years)";
    const countTitle = thai ? "จำนวนคนสะสม" : "Cumulative people";
    const yearTitle = thai ? "ปีที่ตรวจ" : "Checkup year";
    const spec = {
      $schema: "https://vega.github.io/schema/vega-lite/v5.json",
      width: "container",
      height: 260,
      autosize: {type: "fit", contains: "padding", resize: true},
      data: {values: points},
      params: [{name: "ageLimit", value: ageLimit.valueAsNumber}],
      transform: [{filter: "datum.upper <= ageLimit"}],
      mark: {type: "line", point: true, strokeWidth: 2.5},
      encoding: {
        x: {field: "age_band", type: "ordinal", sort: {field: "upper", order: "ascending"},
          title: ageTitle, axis: {labelAngle: -35}},
        y: {field: "cumulative", type: "quantitative", title: countTitle,
          scale: {domain: [0, data.max_total]}, axis: {tickMinStep: 1}},
        color: {field: "year", type: "nominal", title: yearTitle,
          scale: {domain: data.years.map(String), range: ["#64748b", "#087b8e"]}},
        strokeDash: {field: "year", type: "nominal", legend: null,
          scale: {domain: data.years.map(String), range: [[5, 4], [1, 0]]}},
        tooltip: [
          {field: "year", title: yearTitle},
          {field: "age_band", title: ageTitle},
          {field: "cumulative", title: countTitle, format: "d"},
        ],
      },
      config: {
        font: "Noto Sans Thai, sans-serif",
        view: {stroke: null},
        axis: {labelFontSize: 14, titleFontSize: 15},
        legend: {orient: "top", labelFontSize: 14, titleFontSize: 15},
      },
    };
    const embed = (plot, chartSpec) => {
      if (!plot) return;
      window.vegaEmbed(plot, chartSpec, {actions: false, renderer: "svg"}).then(result => {
        views.push(result.view);
        update();
        chart.querySelector("[data-age-details]").open = false;
      }).catch(() => plot.replaceChildren());
    };
    embed(chart.querySelector("[data-age-line-chart]"), spec);
    const categories = data.risk_categories;
    const riskPoints = data.bands.flatMap(band => categories.map(({key, label}, order) => ({
      upper: band.upper,
      age_band: `${band.start}–${band.upper}`,
      outcome: label,
      order,
      count: band.risk_counts[key],
    })));
    const peopleTitle = thai ? "จำนวนคน" : "People";
    const outcomeTitle = thai ? "ผลลัพธ์" : "Outcome";
    embed(chart.querySelector("[data-age-risk-chart]"), {
      ...spec,
      data: {values: riskPoints},
      mark: {type: "bar", cornerRadiusTopLeft: 12, cornerRadiusTopRight: 12},
      encoding: {
        x: spec.encoding.x,
        y: {field: "count", type: "quantitative", title: peopleTitle, stack: "zero", axis: {tickMinStep: 1}},
        color: {field: "outcome", type: "nominal", title: outcomeTitle,
          scale: {domain: categories.map(item => item.label), range: categories.map(item => item.color)}},
        order: {field: "order", type: "ordinal"},
        tooltip: [
          {field: "age_band", title: ageTitle},
          {field: "outcome", title: outcomeTitle},
          {field: "count", title: peopleTitle, format: "d"},
        ],
      },
    });
  }
}
