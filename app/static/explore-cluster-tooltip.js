(() => {
  const padding = 8;
  let active;

  const position = () => {
    if (!active) return;
    const { member, tooltip } = active;
    tooltip.style.removeProperty("--tooltip-shift-x");
    tooltip.style.removeProperty("--tooltip-shift-y");
    const bounds = tooltip.getBoundingClientRect();
    if (!bounds.width) return;
    const viewport = document.documentElement;
    const left = Math.min(Math.max(bounds.left, padding), viewport.clientWidth - bounds.width - padding);
    const below = member.getBoundingClientRect().bottom + padding;
    const top = bounds.top >= padding ? bounds.top :
      Math.max(padding, Math.min(below, viewport.clientHeight - bounds.height - padding));
    tooltip.style.setProperty("--tooltip-shift-x", `${left - bounds.left}px`);
    tooltip.style.setProperty("--tooltip-shift-y", `${top - bounds.top}px`);
  };

  document.querySelectorAll(".explore-cluster-member").forEach(member => {
    const tooltip = member.querySelector("[role='tooltip']");
    const show = () => {
      active = { member, tooltip };
      position();
    };
    const hide = () => {
      if (active?.member === member && !member.matches(":hover, :focus-within")) active = undefined;
    };
    member.addEventListener("pointerenter", show);
    member.addEventListener("focusin", show);
    member.addEventListener("pointerleave", hide);
    member.addEventListener("focusout", () => requestAnimationFrame(hide));
  });
  document.querySelectorAll(".explore-cluster").forEach(cluster => {
    const tooltip = cluster.nextElementSibling;
    const show = event => {
      if (event.target.closest(".explore-cluster-member")) return;
      active = {member: cluster, tooltip};
      position();
    };
    const hide = () => {
      if (active?.member === cluster && !cluster.matches(":hover, :focus-visible")) active = undefined;
    };
    cluster.addEventListener("pointerover", show);
    cluster.addEventListener("focus", show);
    cluster.addEventListener("pointerleave", hide);
    cluster.addEventListener("blur", () => requestAnimationFrame(hide));
  });
  window.addEventListener("scroll", position, { passive: true });
  window.addEventListener("resize", position);
})();
