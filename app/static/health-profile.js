(() => {
  const render = () => {
    const card = document.getElementById("health-profile-card");
    const chart = card?.querySelector("[data-health-profile-chart]");
    const spec = card?.querySelector("[data-health-profile-spec]");
    if (!chart || !spec || chart.dataset.rendered) return;
    chart.dataset.rendered = "true";
    const failed = () => {
      const message = card.querySelector("[data-chart-error]");
      if (message) message.hidden = false;
    };
    if (!window.vegaEmbed) { failed(); return; }
    window.vegaEmbed(chart, JSON.parse(spec.textContent), { actions: false, renderer: "svg" })
      .then(result => {
        if (card.isConnected) card.chartView = result;
        else result.finalize();
      }).catch(failed);
  };
  document.addEventListener("htmx:beforeCleanupElement", event => {
    if (event.detail.elt.id === "health-profile-card") event.detail.elt.chartView?.finalize();
  });
  document.addEventListener("htmx:afterSwap", render);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", render);
  else render();
})();
