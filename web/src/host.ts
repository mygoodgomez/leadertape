// Where the page is running: a browser, or (later, package M1) the Mac app, which shows this same page in a
// window of its own. The one seam between the two. In a browser `native` is false and the functions do
// nothing; the app fills them in. Anything that only makes sense in the app is shown only when `native`.

export const host = {
  /** True inside the Mac app. */
  native: false,
};
