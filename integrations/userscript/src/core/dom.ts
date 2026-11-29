// DOM helpers shared by the reader, the page-state reporter, and the request manager.
//
// Why this module exists: `querySelector` matches an element that is present but
// invisible. Providers toggle their "generating" spinner and their error banners by
// adding a `hidden` attribute or a `display: none` class, so "the selector matches"
// and "the widget is showing" are different questions. Every state decision in the
// userscript must use the second question, or a page that hides its spinner instead
// of removing it would make the completion rules fire on the wrong frame.

const HIDDEN_CLASS_HINTS = /(^|\s)(hidden|hide|is-hidden|d-none|invisible)(\s|$)/;

/** Is this element actually showing to the user right now? */
export function isElementActive(element: Element | null | undefined): boolean {
  if (!element) return false;
  if (!element.isConnected) return false;
  if (element.hasAttribute('hidden')) return false;
  if (element.getAttribute('aria-hidden') === 'true') return false;
  const className = element.getAttribute('class');
  if (className && HIDDEN_CLASS_HINTS.test(className)) return false;

  // Inline style is the only styling a userscript can read reliably across browsers
  // (getComputedStyle is costly and reports `none` inconsistently inside sandboxes).
  const inline = (element as HTMLElement).style;
  if (inline) {
    if (inline.display === 'none') return false;
    if (inline.visibility === 'hidden') return false;
    if (inline.opacity === '0') return false;
  }
  return true;
}

/** First matching element that is also showing, or null. */
export function queryActive<T extends Element = Element>(
  selector: string | undefined,
  root: ParentNode = document,
): T | null {
  if (!selector) return null;
  const matches = root.querySelectorAll(selector);
  for (const element of Array.from(matches)) {
    if (isElementActive(element)) return element as T;
  }
  return null;
}

/** True when the selector matches at least one element that is showing. */
export function isPresent(selector: string | undefined, root: ParentNode = document): boolean {
  return queryActive(selector, root) !== null;
}
