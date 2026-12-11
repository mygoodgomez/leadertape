// Where the page is running: a browser, or (later, package M1) the Mac app, which shows this same page in a
// window of its own and says so by setting `window.vinylripHost` before the page loads. The one seam between the
// two: anything that only makes sense in the app is shown only when `native`.

declare global {
  interface Window { vinylripHost?: object }
}

export const host = {
  /** True inside the Mac app. */
  native: typeof window !== "undefined" && !!window.vinylripHost,
};
