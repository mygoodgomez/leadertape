// Where the page is running: a browser, or (later, package M1) the Mac app, which shows this same page in a
// window of its own and says so by setting `window.vinylripHost` before the page loads. The one seam between the
// two: anything that only makes sense in the app is shown only when `native`.

declare global {
  interface Window { vinylripHost?: object }
}

/** What only the app can do, switched in Settings › General › The app: open at login, the recording in the menu
 * bar, progress on the Dock icon. */
export type AppSwitch = "open_at_login" | "menu_bar" | "dock_progress";
const APP_SWITCHES: Record<AppSwitch, boolean> = { open_at_login: false, menu_bar: true, dock_progress: true };

export const host = {
  /** True inside the Mac app. */
  native: typeof window !== "undefined" && !!window.vinylripHost,
  /** Whether one of the app's switches is on. (In a browser, never asked: its default.) */
  appSwitch: (name: AppSwitch): boolean => APP_SWITCHES[name],
  /** Turn one of the app's switches on or off. (In a browser, never asked: nothing. M1 does it.) */
  setAppSwitch: (_name: AppSwitch, _on: boolean): void => {},
};
