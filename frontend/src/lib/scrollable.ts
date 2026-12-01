const REGIONS = "table, .table-scroll, .live-fleet-table, .fuel-chart-scroll";
const FOCUSABLE = "a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex='0']";

/**
 * Rend atteignables au clavier les zones qui débordent réellement (WCAG 2.1.1), sans ajouter d'arrêt de
 * tabulation à celles qui tiennent dans l'écran ou contiennent déjà un élément atteignable.
 */
export function markScrollable(root: HTMLElement): void {
  for (const el of root.querySelectorAll<HTMLElement>(REGIONS)) {
    const overflows = el.scrollWidth > el.clientWidth && ["auto", "scroll"].includes(getComputedStyle(el).overflowX);
    if (overflows && !el.querySelector(FOCUSABLE)) el.tabIndex = 0;
    // Zone en cours de lecture : ne pas lui retirer le focus.
    else if (el !== document.activeElement) el.removeAttribute("tabindex");
  }
}

/** Référence React : suit le contenu et la taille de la page, au plus une mesure par image. */
export function watchScrollable(root: HTMLElement | null): (() => void) | undefined {
  if (!root) return undefined;
  let frame = 0;
  const schedule = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => markScrollable(root));
  };
  const observer = new MutationObserver(schedule);
  observer.observe(root, { childList: true, subtree: true, characterData: true });
  window.addEventListener("resize", schedule);
  schedule();
  return () => {
    cancelAnimationFrame(frame);
    observer.disconnect();
    window.removeEventListener("resize", schedule);
  };
}
