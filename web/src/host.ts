// Where the page is running: a browser, or (later: docs/mac-app-plan.md) the Mac app, which shows this same page in a
// window of its own and says so by setting `window.leadertapeHost` before the page loads. The one seam between the
// two: anything that only makes sense in the app is shown only when `native`.
//
// `leadertape serve --fake-host` sets a stand-in for it (fakehost.tsx), so all of this can be seen in a browser.

/** What the app puts on `window` before the page loads. */
export interface LeadertapeHost {
  /** The switches' values as the app has them now. */
  switches?: Partial<Record<AppSwitch, boolean>>;
  /** Takes a message to the app: in the app, on to `window.webkit.messageHandlers.leadertape`. Without it, the app
   * is told nothing. */
  post?(message: HostMessage): void;
}

/** A message from the page to the app. One the app answers carries an `id`, and the answer comes back as a
 * `leadertape:host` event, `{name: "answer", id, value}`. */
export interface HostMessage {
  name: string;
  args: unknown[];
  id?: number;
}

/** What the app sends the page: a `leadertape:host` event on `window`, its detail `{name, …}`. */
export const HOST_EVENT = "leadertape:host";

declare global {
  interface Window { leadertapeHost?: LeadertapeHost }
}

/** What only the app can do, switched in Settings › General › The app: open at login, the recording in the menu
 * bar, progress on the Dock icon. */
export type AppSwitch = "open_at_login" | "menu_bar" | "dock_progress";
export const APP_SWITCHES: Record<AppSwitch, boolean> = { open_at_login: false, menu_bar: true, dock_progress: true };

/** What the server wrote into the page (index.html's meta tags), or null where it didn't (the dev server). */
function meta(name: string): string | null {
  const v = typeof document === "undefined" ? null : document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)?.content;
  return v && !v.startsWith("__") ? v : null;
}

function shell(): LeadertapeHost | undefined {
  return typeof window === "undefined" ? undefined : window.leadertapeHost;
}

/** The switches as this page last set them, over what the app said when the page loaded. */
const switched: Partial<Record<AppSwitch, boolean>> = {};

export const host = {
  /** True inside the Mac app. Looked at when asked, not when this file loads: the stand-in of `--fake-host` is
   * set by a script of its own, which may load this file first. */
  get native(): boolean { return !!shell(); },
  /** True when the page is open on the Mac Leadertape runs on, not on another device (`leadertape serve --lan`): only
   * then can it show a file in the Finder. */
  local: meta("leadertape-local") !== "0",
  /** The home folder of the Mac Leadertape runs on, which the page writes paths from (see `pathText`). */
  home: meta("leadertape-home"),
  /** Whether one of the app's switches is on. (In a browser, never asked: its default.) */
  appSwitch: (name: AppSwitch): boolean => switched[name] ?? shell()?.switches?.[name] ?? APP_SWITCHES[name],
  /** Turn one of the app's switches on or off. (In a browser, never asked: nothing.) */
  setAppSwitch: (name: AppSwitch, on: boolean): void => {
    const app = shell();
    if (!app) return;
    switched[name] = on;
    app.post?.({ name: "setAppSwitch", args: [name, on] });
  },
};
