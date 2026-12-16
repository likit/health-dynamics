(() => {
  const selector = ".hd-loader canvas";
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const size = 68;
  const center = size / 2;
  const cycle = 1400;
  const traces = [
    { radius: 21, amplitude: 2.5, offset: 1.1, color: "#78b7b2", weight: 1.15 },
    { radius: 24, amplitude: 3, offset: -0.9, color: "#488d9d", weight: 1.25 },
    { radius: 27, amplitude: 3.5, offset: 0, color: "#087e75", weight: 1.65 }
  ];

  function initialize(canvas) {
    if (canvas.dataset.loaderReady) return;
    const context = canvas.getContext("2d");
    if (!context) return;
    canvas.dataset.loaderReady = "true";
    context.scale(canvas.width / size, canvas.height / size);
    context.lineCap = "round";
    context.lineJoin = "round";

    function draw(elapsed) {
      const phase = (elapsed % cycle) / cycle * 2 * Math.PI;
      context.clearRect(0, 0, size, size);
      for (const trace of traces) {
        context.beginPath();
        context.strokeStyle = trace.color;
        context.lineWidth = trace.weight;
        for (let step = 0; step < 144; step += 1) {
          const angle = step / 144 * 2 * Math.PI;
          const travelingWave = Math.sin(4 * angle - 2 * phase + trace.offset);
          const crossingWave = Math.sin(3 * angle + phase - trace.offset);
          const envelope = 0.55 + 0.45 * Math.cos(angle - phase + trace.offset);
          const pulse = 1.8 * Math.sin(2 * phase - trace.radius * 0.38);
          const ripple = trace.amplitude * (envelope * travelingWave + 0.45 * crossingWave);
          const radius = trace.radius + pulse + ripple;
          const x = center + radius * Math.cos(angle);
          const y = center + radius * Math.sin(angle);
          if (step === 0) context.moveTo(x, y);
          else context.lineTo(x, y);
        }
        context.closePath();
        context.stroke();
      }
    }

    let frame;
    let active = false;
    function animate(time) {
      if (!active || !canvas.isConnected) return;
      draw(time);
      frame = requestAnimationFrame(animate);
    }
    function updateMotion() {
      cancelAnimationFrame(frame);
      active = canvas.isConnected;
      draw(0);
      if (active && !reducedMotion.matches) frame = requestAnimationFrame(animate);
    }
    reducedMotion.addEventListener("change", updateMotion);
    const observer = new MutationObserver(() => {
      if (!canvas.isConnected) {
        active = false;
        cancelAnimationFrame(frame);
        observer.disconnect();
        reducedMotion.removeEventListener("change", updateMotion);
      }
    });
    observer.observe(document.documentElement, { childList: true, subtree: true });
    updateMotion();
  }

  function initializeAll(root = document) {
    if (root.matches?.(selector)) initialize(root);
    root.querySelectorAll?.(selector).forEach(initialize);
  }

  document.addEventListener("DOMContentLoaded", () => initializeAll());
  // HTMX can replace the target node itself. Initialize against the live
  // document so canvases in newly swapped outerHTML fragments are included.
  document.addEventListener("htmx:afterSwap", () => initializeAll(document));
  document.addEventListener("htmx:beforeRequest", event => {
    const target = event.detail?.target;
    if (!target) return;
    const loader = target.querySelector("[data-section-loading], [data-insight-loading]");
    if (loader) loader.hidden = false;
    target.setAttribute("aria-busy", "true");
  });
  document.addEventListener("htmx:afterRequest", event => {
    const target = event.detail?.target;
    if (!target || !target.isConnected) return;
    target.setAttribute("aria-busy", "false");
    const loader = target.querySelector("[data-section-loading], [data-insight-loading]");
    if (loader && !event.detail.failed) loader.hidden = true;
  });
})();
