(() => {
  const chart = document.getElementById("forecast-population");
  if (!chart) return;

  const modelData = chart.querySelector("[data-population-model]");
  if (!modelData) return;
  const model = JSON.parse(modelData.textContent);
  const matrix = model.matrix.map(row => {
    // Stored transition probabilities are rounded to four decimal places.
    const sum = row.reduce((total, probability) => total + probability, 0);
    return row.map(probability => probability / sum);
  });
  const grids = [...chart.querySelectorAll("[data-population-icons]")];
  const motionLayer = chart.querySelector("[data-population-motion]");
  const circles = [...chart.querySelectorAll("[data-population-circle]")].map(element => ({
    element, key: element.dataset.populationCircle, x: Number(element.getAttribute("cx")),
    y: Number(element.getAttribute("cy")), radius: Number(element.getAttribute("r")),
  }));
  const edges = [...chart.querySelectorAll("[data-transition] > path")].map(path => {
    const [source, target] = path.parentElement.dataset.transition.split("-to-")
      .map(key => circles.find(circle => circle.key === key));
    const [x1, y1, ...points] = path.getAttribute("d").match(/-?\d+(?:\.\d+)?/g).map(Number);
    return {path, source, target, start: [x1, y1], end: points.slice(-2), controls: points.slice(0, -2)};
  });
  const labels = [...chart.querySelectorAll("[data-population-count]")];
  const yearLabel = chart.querySelector("[data-population-year]");
  const outcomeNote = chart.querySelector("[data-forecast-outcomes-note]");
  const riskGroup = chart.querySelector("[data-forecast-risk-group]");
  const outcomeLabels = [...chart.querySelectorAll("[data-forecast-outcome-count]")];
  const outcomeBars = [...chart.querySelectorAll("[data-forecast-outcome-bar]")];
  const timeline = [...chart.querySelectorAll("[data-population-tick]")];
  const play = chart.querySelector("[data-population-play]");
  const step = chart.querySelector("[data-population-step]");
  const reset = chart.querySelector("[data-population-reset]");
  const icon = chart.querySelector("[data-population-icon]").content.firstElementChild;
  const population = model.counts.reduce((sum, count) => sum + count, 0);
  const iconCount = Math.min(population, 72);
  const maxYears = timeline.length;
  const crossingDuration = 2200;
  const estimates = new Intl.NumberFormat(document.documentElement.lang, {maximumFractionDigits: 1});
  const percentages = new Intl.NumberFormat(document.documentElement.lang, {style: "percent", maximumFractionDigits: 1});
  let counts = model.counts;
  let outcomes;
  let elapsed = 0;
  let timer;
  let frame;
  let flights = [];

  const apportion = (shares, total) => {
    const targets = shares.map(Math.floor);
    const remaining = total - targets.reduce((sum, count) => sum + count, 0);
    const order = shares.map((share, index) => ({index, remainder: share - targets[index]}))
      .sort((a, b) => b.remainder - a.remainder);
    for (const {index} of order.slice(0, remaining)) targets[index]++;
    return targets;
  };

  const initialGroups = apportion(counts.map(count => count / population * iconCount), iconCount)
    .map(size => Array.from({length: size}, () => icon.cloneNode(true)));
  let groups = initialGroups;
  const lattice = [];
  for (let row = -8; row <= 8; row++) {
    for (let col = -8; col <= 8; col++) {
      const x = col + Math.abs(row % 2) / 2;
      const y = row * 1.05;
      lattice.push({x, y, radius: Math.hypot(x, y)});
    }
  }
  lattice.sort((a, b) => a.radius - b.radius);

  const moveIcons = () => {
    const destinations = groups.map(() => []);
    groups.forEach((people, source) => {
      const amounts = apportion(matrix[source].map(probability => probability * people.length), people.length);
      // Keep the stayers in the first slots so only the outgoing icons change circles.
      destinations[source].push(...people.slice(0, amounts[source]));
      let offset = amounts[source];
      amounts.forEach((amount, destination) => {
        if (destination === source) return;
        destinations[destination].push(...people.slice(offset, offset + amount));
        offset += amount;
      });
    });
    return destinations;
  };

  const edgePoint = ([x, y], circle) => {
    const dx = x - circle.x;
    const dy = y - circle.y;
    const scale = (circle.radius + 2) / Math.hypot(dx, dy);
    return `${circle.x + dx * scale} ${circle.y + dy * scale}`;
  };

  const position = person => {
    const width = Number(person.getAttribute("width"));
    return {
      x: Number(person.getAttribute("x")) + width / 2,
      y: Number(person.getAttribute("y")) + Number(person.getAttribute("height")) / 2,
      width,
    };
  };

  const place = (person, x, y, width) => {
    const height = width * 22 / 16;
    person.setAttribute("x", x - width / 2);
    person.setAttribute("y", y - height / 2);
    person.setAttribute("width", width);
    person.setAttribute("height", height);
  };

  const finishFlights = () => {
    cancelAnimationFrame(frame);
    for (const {person, destination, end} of flights) {
      place(person, end.x, end.y, end.width);
      person.removeAttribute("color");
      destination.append(person);
    }
    flights = [];
  };

  const animateFlights = () => {
    const started = performance.now();
    const tick = now => {
      const progress = Math.min(1, (now - started) / crossingDuration);
      const eased = progress * progress * (3 - 2 * progress);
      const midFlight = Math.sin(Math.PI * eased);
      for (const {person, start, end, bendX, bendY} of flights) {
        place(person,
          start.x + (end.x - start.x) * eased + bendX * midFlight,
          start.y + (end.y - start.y) * eased + bendY * midFlight,
          start.width + (end.width - start.width) * eased + 12 * midFlight);
      }
      if (progress < 1) frame = requestAnimationFrame(tick);
      else finishFlights();
    };
    frame = requestAnimationFrame(tick);
  };

  const render = (animate) => {
    finishFlights();
    const priorPositions = new Map();
    if (animate) {
      for (const person of groups.flat()) {
        priorPositions.set(person, {start: position(person), source: person.parentElement});
      }
    }
    grids.forEach((grid, index) => {
      const people = groups[index];
      const circle = circles[index];
      const radius = circle.radius = 60 * Math.sqrt(counts[index] / population);
      circle.element.setAttribute("r", radius);
      if (people.length) {
        const spacing = .86 * radius / (lattice[people.length - 1].radius + .75);
        const width = Math.min(18, .74 * spacing);
        people.forEach((person, slot) => {
          const {x, y} = lattice[slot];
          place(person, circle.x + x * spacing, circle.y + y * spacing, width);
          grid.append(person);
        });
      }
      labels[index].textContent = estimates.format(counts[index]);
    });
    for (const {path, source, target, start, end, controls} of edges) {
      const command = controls.length ? `C${controls.join(" ")} ` : "L";
      path.setAttribute("d", `M${edgePoint(start, source)} ${command}${edgePoint(end, target)}`);
    }
    for (const [person, {start, source}] of priorPositions) {
      const destination = person.parentElement;
      if (destination === source) continue;
      const end = position(person);
      const dx = end.x - start.x;
      const dy = end.y - start.y;
      const curve = 18 / Math.hypot(dx, dy);
      flights.push({person, start, end, destination, bendX: -dy * curve, bendY: dx * curve});
      person.setAttribute("color", source.getAttribute("color"));
      place(person, start.x, start.y, start.width);
      motionLayer.append(person);
    }
    if (flights.length) animateFlights();
    yearLabel.textContent = elapsed === 0
      ? (model.base_year ? `Base year ${model.base_year}` : "Base year")
      : `Projected ${model.base_year ? model.base_year + elapsed : `year ${elapsed}`}`;
    timeline.forEach((tick, index) => {
      if (index + 1 === elapsed) tick.setAttribute("aria-current", "step");
      else tick.removeAttribute("aria-current");
    });
    outcomeNote.textContent = outcomes
      ? `${model.base_year ? `Projected ${model.base_year + elapsed}` : `Projection year ${elapsed}`} · Share of the full population`
      : "Advance to the first projected year to see outcomes.";
    if (riskGroup) {
      const atRiskCount = counts[1] + counts[2];
      const riskShare = atRiskCount / population;
      const level = riskShare > 0.7 ? "high" : riskShare >= 0.6 ? "moderate" : "low";
      const label = level === "high" ? "High risk (>70%)" : level === "moderate" ? "Moderate risk (60–70%)" : "Low risk (<60%)";
      riskGroup.textContent = outcomes
        ? `${model.base_year ? model.base_year + elapsed : `Year ${elapsed}`} · ${label} · ${percentages.format(riskShare)} at risk`
        : "Risk group: Advance to the first projected year";
      if (outcomes) riskGroup.dataset.riskLevel = level;
      else delete riskGroup.dataset.riskLevel;
    }
    outcomeLabels.forEach((label, index) => {
      const count = outcomes?.[index];
      label.textContent = count === undefined ? "—" : `${estimates.format(count)} (${percentages.format(count / population)})`;
      outcomeBars[index].style.width = `${100 * (count ?? 0) / population}%`;
    });
    step.disabled = play.disabled = elapsed === maxYears;
  };

  const pause = () => {
    clearInterval(timer);
    timer = undefined;
    play.textContent = "Play";
  };

  const advance = () => {
    if (elapsed >= maxYears) return;
    const nextCounts = [0, 0, 0];
    outcomes = [0, 0, 0, 0, 0];
    counts.forEach((count, source) => {
      matrix[source].forEach((probability, destination) => {
        const flow = count * probability;
        nextCounts[destination] += flow;
        const outcome = destination === source ? 2 * source : destination < source ? 1 : 3;
        outcomes[outcome] += flow;
      });
    });
    counts = nextCounts;
    groups = moveIcons();
    elapsed++;
    render(true);
    if (elapsed === maxYears) pause();
  };

  play.addEventListener("click", () => {
    if (timer !== undefined) {
      pause();
    } else {
      advance();
      if (elapsed < maxYears) {
        play.textContent = "Pause";
        timer = setInterval(advance, crossingDuration + 700);
      }
    }
  });
  step.addEventListener("click", () => {
    pause();
    advance();
  });
  reset.addEventListener("click", () => {
    pause();
    counts = model.counts;
    outcomes = undefined;
    elapsed = 0;
    groups = initialGroups;
    render(true);
  });
  render(false);
  chart.querySelector("[data-population-controls]").hidden = false;
})();
