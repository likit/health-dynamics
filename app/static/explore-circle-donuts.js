(() => {
  const svgNS = "http://www.w3.org/2000/svg";
  const groups = [
    ["persistent_normal_pct", "returned_normal_pct", "improving_pct"],
    ["deteriorating_pct", "persistent_borderline_pct", "persistent_abnormal_pct"],
  ];
  const radius = 42;
  const capRadius = 6;
  const groupGap = 2 * radius * Math.asin(capRadius / radius);
  const startAngle = -Math.PI / 2;

  function point(distance) {
    const angle = startAngle + distance / radius;
    return [50 + radius * Math.cos(angle), 50 + radius * Math.sin(angle)];
  }

  function makeCap(distance, color) {
    const [x, y] = point(distance);
    const cap = document.createElementNS(svgNS, "circle");
    cap.setAttribute("cx", x);
    cap.setAttribute("cy", y);
    cap.setAttribute("r", capRadius);
    cap.setAttribute("fill", color);
    return cap;
  }

  function render(svg) {
    if (svg.dataset.rendered === "true") return;
    let outcomes;
    let colors;
    try {
      outcomes = JSON.parse(svg.dataset.outcomes || "{}");
      colors = JSON.parse(svg.dataset.colors || "{}");
    } catch {
      return;
    }
    const total = Number(svg.dataset.total);
    if (!Number.isFinite(total) || total <= 0) return;

    let distance = 0;
    groups.forEach((group, groupIndex) => {
      const entries = group
        .map((key) => ({ key, share: (Number(outcomes[key]) || 0) / total, color: colors[key] }))
        .filter((entry) => entry.share > 0 && entry.color);
      const groupLength = entries.reduce((sum, entry) => sum + entry.share * 2 * Math.PI * radius, 0);
      if (!entries.length || groupLength <= 0) return;

      const groupStart = distance;
      let groupDistance = 0;
      const opacity = 1;
      const visibleGroupLength = groupLength - groupGap;

      entries.forEach((entry, index) => {
        const length = visibleGroupLength * entry.share * 2 * Math.PI * radius / groupLength;
        const joinOverlap = 0.35;
        const start = groupStart + groupGap / 2 + groupDistance - (index === 0 ? 0 : joinOverlap);
        const end = groupStart + groupGap / 2 + groupDistance + length + (index === entries.length - 1 ? 0 : joinOverlap);
        const segmentOpacity = opacity;
        if (end > start) {
          const [x1, y1] = point(start);
          const [x2, y2] = point(end);
          const span = end - start;
          const path = document.createElementNS(svgNS, "path");
          path.setAttribute("d", `M ${x1} ${y1} A ${radius} ${radius} 0 ${span > Math.PI * radius ? 1 : 0} 1 ${x2} ${y2}`);
          path.setAttribute("fill", "none");
          path.setAttribute("stroke", entry.color);
          path.setAttribute("stroke-width", "12");
          path.setAttribute("stroke-linecap", "round");
          if (segmentOpacity < 1) path.setAttribute("opacity", segmentOpacity);
          svg.append(path);
        }
        groupDistance += length;
      });

      svg.append(makeCap(groupStart + groupGap / 2, entries[0].color));
      svg.append(makeCap(groupStart + groupGap / 2 + visibleGroupLength, entries[entries.length - 1].color));
      distance += groupLength;
    });
    svg.dataset.rendered = "true";
  }

  function renderAll(root = document) {
    root.querySelectorAll("svg.explore-transition-donut[data-outcomes]").forEach(render);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => renderAll(), { once: true });
  } else {
    renderAll();
  }
  document.body.addEventListener("htmx:afterSwap", (event) => renderAll(event.target));
})();
