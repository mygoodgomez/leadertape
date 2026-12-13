// Where the page is running: a browser, or (later: docs/mac-app-plan.md) the Mac app, which shows this same page in a
// window of its own and says so by setting `window.leadertapeHost` before the page loads. The one seam between the
// two: anything that only makes sense in the app is shown only when `native`.

declare global {
  interface Window { leadertapeHost?: object }
}

/** What only the app can do, switched in Settings › General › The app: open at login, the recording in the menu
 * bar, progress on the Dock icon. */
export type AppSwitch = "open_at_login" | "menu_bar" | "dock_progress";
const APP_SWITCHES: Record<AppSwitch, boolean> = { open_at_login: false, menu_bar: true, dock_progress: true };

/** What the server wrote into the page (index.html's meta tags), or null where it didn't (the dev server). */
function meta(name: string): string | null {
  const v = typeof document === "undefined" ? null : document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)?.content;
  return v && !v.startsWith("__") ? v : null;
}

export const host = {
  /** True inside the Mac app. */
  native: typeof window !== "undefined" && !!window.leadertapeHost,
  /** True when the page is open on the Mac Leadertape runs on, not on another device (`leadertape serve --lan`): only
   * then can it show a file in the Finder. */
  local: meta("leadertape-local") !== "0",
  /** The home folder of the Mac Leadertape runs on, which the page writes paths from (see `pathText`). */
  home: meta("leadertape-home"),
  /** Whether one of the app's switches is on. (In a browser, never asked: its default.) */
  appSwitch: (name: AppSwitch): boolean => APP_SWITCHES[name],
  /** Turn one of the app's switches on or off. (In a browser, never asked: nothing. The app will do it.) */
  setAppSwitch: (_name: AppSwitch, _on: boolean): void => {},
};
