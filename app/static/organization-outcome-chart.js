document.querySelectorAll(".organization-outcome-pies").forEach(container => {
  const rows = JSON.parse(container.dataset.outcomeRows).filter(row => row.denominator !== null);
  const statusLabels = JSON.parse(container.dataset.statusLabels);
  const statuses = ["normal", "borderline", "abnormal"];
  const colors = {normal: "#39805a", borderline: "#e6ac13", abnormal: "#b72243"};
  const ns = "http://www.w3.org/2000/svg";
  const make = name => document.createElementNS(ns, name);

  rows.forEach(row => {
    const figure = document.createElement("figure");
    figure.className = "organization-outcome-pie-card";
    const heading = document.createElement("figcaption");
    heading.className = "organization-outcome-pie-heading";
    const name = document.createElement("strong");
    name.textContent = row.organization;
    const sample = document.createElement("span");
    sample.textContent = `n=${row.denominator}`;
    heading.append(name, sample);

    const svg = make("svg");
    svg.setAttribute("viewBox", "0 0 160 160");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", `${row.organization} · ${container.dataset.displayMetric} · ${container.dataset.transitionLabel}`);
    const title = make("title");
    title.textContent = `${row.organization} · ${container.dataset.displayMetric} · ${container.dataset.transitionLabel}`;
    svg.append(title);

    let angle = -Math.PI / 2;
    statuses.forEach(status => {
      const percentage = row[`${status}_percentage`];
      if (percentage <= 0) return;
      const nextAngle = angle + 2 * Math.PI * percentage / 100;
      let shape;
      if (percentage >= 100) {
        shape = make("circle");
        shape.setAttribute("cx", 80); shape.setAttribute("cy", 80); shape.setAttribute("r", 68);
      } else {
        const startX = 80 + 68 * Math.cos(angle);
        const startY = 80 + 68 * Math.sin(angle);
        const endX = 80 + 68 * Math.cos(nextAngle);
        const endY = 80 + 68 * Math.sin(nextAngle);
        shape = make("path");
        shape.setAttribute("d", `M 80 80 L ${startX} ${startY} A 68 68 0 ${percentage > 50 ? 1 : 0} 1 ${endX} ${endY} Z`);
      }
      shape.setAttribute("fill", colors[status]);
      shape.setAttribute("stroke", "#fff"); shape.setAttribute("stroke-width", "2");
      const sliceTitle = make("title");
      sliceTitle.textContent = `${statusLabels[status]}: ${percentage.toFixed(1)}% (${row[`${status}_count`]}/${row.denominator})`;
      shape.append(sliceTitle); svg.append(shape);
      angle = nextAngle;
    });

    const list = document.createElement("ul");
    list.className = "organization-outcome-pie-key";
    statuses.forEach(status => {
      const item = document.createElement("li");
      const swatch = document.createElement("span");
      swatch.className = `organization-outcome-swatch is-${status}`;
      swatch.setAttribute("aria-hidden", "true");
      const label = document.createElement("span");
      label.textContent = `${statusLabels[status]} · ${row[`${status}_percentage`].toFixed(1)}%`;
      item.append(swatch, label); list.append(item);
    });
    figure.append(heading, svg, list);
    container.append(figure);
  });
});
