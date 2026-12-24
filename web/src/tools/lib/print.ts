/**
 * Prints an HTML page in a window of its own ("Save as PDF" in the browser's dialog). The window
 * inherits the CSP of the app, which refuses a <style> element; a constructed style sheet is
 * allowed. False when the browser blocked the window.
 */
export function printPage(html: string, css: string): boolean {
  const w = window.open("", "_blank") as (Window & typeof globalThis) | null;
  if (!w) return false;
  w.document.open();
  w.document.write(html);
  w.document.close();
  const sheet = new w.CSSStyleSheet();
  sheet.replaceSync(css);
  w.document.adoptedStyleSheets = [sheet];
  w.focus();
  w.print();
  return true;
}
