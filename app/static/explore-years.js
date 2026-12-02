(() => {
  const reporting = document.getElementById("explore-reporting-year");
  const comparison = document.getElementById("explore-comparison-year");
  if (!reporting || !comparison) return;

  const update = () => {
    let latestEarlierYear;
    for (const option of comparison.options) {
      const isEarlier = Number(option.value) < Number(reporting.value);
      option.hidden = option.disabled = !isEarlier;
      if (isEarlier) latestEarlierYear = option.value;
    }
    if (!comparison.value || comparison.selectedOptions[0].disabled) {
      comparison.value = latestEarlierYear ?? "";
    }
  };
  reporting.addEventListener("change", update);
  update();
})();
