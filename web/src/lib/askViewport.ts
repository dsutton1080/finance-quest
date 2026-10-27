/** Install only while Ask is mounted. CSS applies the lock only below md. */
export function installAskViewport() {
  const root = document.documentElement;
  const mobile = window.matchMedia("(max-width: 767px)");
  const viewport = window.visualViewport;
  const attributes = ["data-ask-mobile", "data-ask-keyboard"];
  const properties = ["--vv-top", "--vv-height"];
  const previousAttributes = attributes.map((name) => root.getAttribute(name));
  const previousProperties = properties.map((name) => [
    root.style.getPropertyValue(name), root.style.getPropertyPriority(name),
  ]);
  let frame = 0;

  function update() {
    frame = 0;
    root.toggleAttribute("data-ask-mobile", mobile.matches);
    // Do not subtract offsetTop: a panned viewport still has the keyboard open.
    root.toggleAttribute("data-ask-keyboard", mobile.matches &&
      window.innerHeight - (viewport?.height ?? window.innerHeight) > 120);
    if (mobile.matches) {
      // iOS may scroll the document on focus despite overflow:hidden. Never
      // measure main's position: its rect moves as the visual viewport pans.
      if (window.scrollX || window.scrollY) window.scrollTo(0, 0);
      root.style.setProperty("--vv-top", `${viewport?.offsetTop ?? 0}px`);
      root.style.setProperty("--vv-height", `${viewport?.height ?? window.innerHeight}px`);
    } else {
      properties.forEach((name) => root.style.removeProperty(name));
    }
  }
  function schedule() {
    if (!frame) frame = requestAnimationFrame(update);
  }

  update();
  viewport?.addEventListener("resize", schedule);
  viewport?.addEventListener("scroll", schedule);
  window.addEventListener("resize", schedule);
  window.addEventListener("scroll", schedule);
  document.addEventListener("focusin", schedule);
  mobile.addEventListener("change", schedule);
  return () => {
    cancelAnimationFrame(frame);
    viewport?.removeEventListener("resize", schedule);
    viewport?.removeEventListener("scroll", schedule);
    window.removeEventListener("resize", schedule);
    window.removeEventListener("scroll", schedule);
    document.removeEventListener("focusin", schedule);
    mobile.removeEventListener("change", schedule);
    attributes.forEach((name, i) => {
      const value = previousAttributes[i];
      if (value === null) root.removeAttribute(name);
      else root.setAttribute(name, value);
    });
    properties.forEach((name, i) => {
      const [value, priority] = previousProperties[i];
      if (value) root.style.setProperty(name, value, priority);
      else root.style.removeProperty(name);
    });
  };
}
