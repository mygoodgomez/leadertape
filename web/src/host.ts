// Where the page is running: a browser, or the Mac app (docs/mac-app.md), which shows this same page in a window
// of its own and says so by setting `window.leadertapeHost` before the page loads. The one seam between the two:
// anything that only makes sense in the app is shown only when `native`, and everything the page and the app say to
// each other goes through here. The whole contract, both ways, is here; docs/mac-app.md, “The bridge”, says what each
// is for.
//
// `leadertape serve --fake-host` sets a stand-in for the app (fakehost.tsx), so all of this can be seen in a browser.

import { useEffect, useRef } from "react";

/** What the app puts on `window` before the page loads. */
export interface LeadertapeHost {
  /** The app's version, as About shows it. */
  version?: string;
  /** The switches' values as the app has them now. */
  switches?: Partial<Record<AppSwitch, boolean>>;
  /** Whether macOS lets Leadertape record, as it was when the page loaded (see `MicrophoneAllowed`). */
  microphone?: MicrophoneAllowed;
  /** The engine's token, which every request that changes something sends. In the app it isn't written into the page
   * (anything on the Mac could load the page and read it there): the shell gives it here, and puts it in the web
   * view's cookies, for what can't send a header (an <audio> element, an event stream, an image, a download). */
  token?: string;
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

/** The events the app sends, by name, and what each carries besides its name. */
export interface HostEvents {
  /** Go to a page of the app: `#/settings`, `#/`, `#/rips`, a rip (from a notification or an opened file). */
  navigate: { hash: string };
  /** View › Show / Hide Sidebar (⌃⌘S). */
  toggleSidebar: Record<string, never>;
  /** Edit › Undo (⌘Z), when the page didn't take ⌘Z itself. */
  undo: Record<string, never>;
  /** The window went full screen, or came back: in full screen the window's buttons are gone. */
  window: { fullscreen: boolean };
  /** File › Show in Finder: only while the success screen is up (see `menus`). */
  showInFinder: Record<string, never>;
  /** Help › Keyboard Shortcuts: what `?` does (on Review, its shortcuts shown). */
  shortcuts: Record<string, never>;
  /** Whether macOS lets Leadertape record changed (the app checks each time it comes to the front). */
  microphone: { allowed: MicrophoneAllowed };
  /** One of the app's switches, set by the app itself: "Check for updates automatically", by the answer to the
   * question the updater asks at the second launch. */
  appSwitch: { switch: AppSwitch; on: boolean };
}
export type HostEventName = keyof HostEvents;

/** What only the app can do, switched in Settings › General › The app: the recording in the menu bar, progress on
 * the Dock icon, checking for updates by itself. The app keeps them, and what each is until it's switched is here and
 * in the app's Switches.swift. (Open at login was one until 13 December 2026. Decision: taken out, as there's no need
 * for it and it could only complicate things. Not to be added back.) */
export type AppSwitch = "menu_bar" | "dock_progress" | "check_for_updates";
export const APP_SWITCHES: Record<AppSwitch, boolean> = { menu_bar: true, dock_progress: true, check_for_updates: true };

/** Whether macOS lets Leadertape show notifications. */
export type NotificationsAllowed = "allowed" | "denied" | "unasked";

/** Whether macOS lets Leadertape record. Its Microphone permission covers every audio input, the interface too:
 * refused (`denied`), or not the person's to give (`restricted`), a recording is silent and nothing else says why.
 * `unasked` while macOS's question is still to come or on the screen. `reopen`: refused, and the answer forgotten
 * ("Ask for permission again"), but macOS asks only once Leadertape opens again (macOS 14 keeps a running app's
 * answer as it was: issue #52). */
export type MicrophoneAllowed = "allowed" | "denied" | "unasked" | "restricted" | "reopen";

/** Where the page's title bar is, and where in it the things to click are, in CSS pixels from the window's top
 * left: the app moves the window on a press anywhere else in the bar, and zooms it on a double-click, deciding as
 * the mouse goes down (a message from the page would come too late for that). Each hole is `[x, y, width, height]`. */
export interface TitleBarPlace {
  height: number;
  holes: [number, number, number, number][];
}

/** What the server wrote into the page (index.html's meta tags), or null where it didn't (the dev server): the tag
 * still holds its own placeholder ("leadertape-token": "__LEADERTAPE_TOKEN__"). Only that one: a token can start with
 * "__" too. */
function meta(name: string): string | null {
  const v = typeof document === "undefined" ? null : document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)?.content;
  return v && v !== `__${name.toUpperCase().replaceAll("-", "_")}__` ? v : null;
}

function shell(): LeadertapeHost | undefined {
  return typeof window === "undefined" ? undefined : window.leadertapeHost;
}

/** Tell the app something. In a browser, nothing. */
function post(name: string, ...args: unknown[]): void {
  shell()?.post?.({ name, args });
}

// --- asking: a message with an id, its answer an event ---------------------------------------------------

let lastId = 0;
const waiting = new Map<number, (value: unknown) => void>();

/** Ask the app, and wait for its answer. In a browser, or an app that can't answer, null at once. */
function ask<T>(name: string, ...args: unknown[]): Promise<T | null> {
  const app = shell();
  if (!app?.post) return Promise.resolve(null);
  const id = ++lastId;
  return new Promise((resolve) => {
    waiting.set(id, resolve as (value: unknown) => void);
    app.post!({ name, args, id });
  });
}

// --- what the app sends -------------------------------------------------------------------------------

type Listener = (detail: Record<string, unknown>) => void;
const listeners = new Map<string, Set<Listener>>();

if (typeof window !== "undefined") {
  window.addEventListener(HOST_EVENT, (e) => {
    const detail = (e as CustomEvent).detail as Record<string, unknown> | null;
    if (!detail || typeof detail.name !== "string") return;
    if (detail.name === "answer") {
      const id = Number(detail.id);
      waiting.get(id)?.(detail.value ?? null);
      waiting.delete(id);
      return;
    }
    listeners.get(detail.name)?.forEach((l) => l(detail));
  });
}

/** Listen to one of the app's events; returns how to stop. */
export function onHost<N extends HostEventName>(name: N, fn: (detail: HostEvents[N]) => void): () => void {
  const set = listeners.get(name) ?? new Set();
  listeners.set(name, set);
  const l = fn as Listener;
  set.add(l);
  return () => set.delete(l);
}

/** `onHost`, for as long as a component is there, calling whatever `fn` is now. */
export function useHostEvent<N extends HostEventName>(name: N, fn: (detail: HostEvents[N]) => void): void {
  const latest = useRef(fn);
  latest.current = fn;
  useEffect(() => onHost(name, (d) => latest.current(d)), [name]);
}

/** The switches as this page or the app last set them, over what the app said when the page loaded. */
const switched: Partial<Record<AppSwitch, boolean>> = {};
onHost("appSwitch", ({ switch: name, on }) => { switched[name] = on; });

export const host = {
  /** True inside the Mac app. Looked at when asked, not when this file loads: the stand-in of `--fake-host` is
   * set by a script of its own, which may load this file first. */
  get native(): boolean { return !!shell(); },
  /** The home folder of the Mac Leadertape runs on, which the page writes paths from (see `pathText`). */
  home: meta("leadertape-home"),
  /** The token a change is sent with: the app's (`LeadertapeHost.token`), or in a browser the one written into the
   * page. Looked at when asked, as `native` is. */
  get token(): string { return shell()?.token ?? meta("leadertape-token") ?? ""; },
  /** The app's version; null in a browser. */
  get version(): string | null { return shell()?.version ?? null; },
  /** Whether one of the app's switches is on. (In a browser, never asked: its default.) */
  appSwitch: (name: AppSwitch): boolean => switched[name] ?? shell()?.switches?.[name] ?? APP_SWITCHES[name],
  /** Turn one of the app's switches on or off. (In a browser, never asked: nothing.) */
  setAppSwitch: (name: AppSwitch, on: boolean): void => {
    if (!shell()) return;
    switched[name] = on;
    post("setAppSwitch", name, on);
  },
  /** The page has drawn: the app takes its launch screen away. */
  ready: (): void => post("ready"),
  /** Where the title bar is, and the things to click in it (see `TitleBarPlace`). */
  titleBar: (place: TitleBarPlace): void => post("titleBar", place),
  /** The Mac's folder panel, opened at `current`: the folder chosen, or null. */
  chooseFolder: (current: string): Promise<string | null> => ask<string>("chooseFolder", current),
  /** The Mac's file panel, for a recording: to use one (`open`), or to find one that's moved (`locate`, opened at
   * the folder it was in). The file chosen, or null. */
  chooseFile: (purpose: "open" | "locate", folder?: string): Promise<string | null> =>
    ask<string>("chooseFile", purpose, ...(folder ? [folder] : [])),
  /** The paths of the files just dropped on the window, which the page gets as their bytes: the app takes them from
   * the drop as it lets it through to the page, so a recording dropped on New rip is used where it is. Null in a
   * browser, or if the app has none. */
  dropped: (): Promise<string[] | null> => ask<string[]>("dropped"),
  /** What the menus can do now: File › Show in Finder only while the success screen is up. */
  menus: (state: { showInFinder: boolean }): void => post("menus", state),
  /** The theme chosen: the window's own parts follow it. */
  themeChanged: (theme: "light" | "dark" | "system"): void => post("themeChanged", theme),
  /** Whether macOS lets Leadertape notify; null in a browser. With `askFirst` (Show system notifications, switched on),
   * macOS asks the person first if it hasn't yet, and the answer is theirs. */
  notifications: (askFirst = false): Promise<NotificationsAllowed | null> =>
    askFirst ? ask<NotificationsAllowed>("notifications", "ask") : ask<NotificationsAllowed>("notifications"),
  /** System Settings, at Leadertape's notifications. (Each "Open System Settings" opens where the engine's table says
   * for this Mac's macOS, or System Settings itself where it knows no address: see systemSettings.ts.) */
  openNotificationSettings: (): void => post("openNotificationSettings"),
  /** System Settings, at Files and Folders (in Privacy & Security): where a folder macOS refused Leadertape is allowed. */
  openFilesAndFoldersSettings: (): void => post("openFilesAndFoldersSettings"),
  /** Whether macOS lets Leadertape record, as the app said when the page loaded; null in a browser. */
  get microphoneAtLoad(): MicrophoneAllowed | null { return shell()?.microphone ?? null; },
  /** Whether macOS lets Leadertape record now; null in a browser. A change comes as the `microphone` event. */
  microphone: (): Promise<MicrophoneAllowed | null> => ask<MicrophoneAllowed>("microphone"),
  /** Refused, macOS doesn't ask a second time: the app forgets the answer and has macOS ask again, or, if it
   * can't, opens System Settings at Microphone. What's answered comes as the `microphone` event. */
  askForMicrophone: (): void => post("askForMicrophone"),
  /** Leadertape quits (asking first, as quitting does, if something's running) and opens again: for macOS's question
   * about the microphone, once its answer's forgotten (`reopen`). */
  openAgain: (): void => post("openAgain"),
};

/** In a text field, the field's own undo, for Edit › Undo; anywhere else, false, for the page to undo there. */
export function undoInField(): boolean {
  const el = document.activeElement as HTMLElement | null;
  if (!el?.matches("input, textarea, [contenteditable]")) return false;
  document.execCommand("undo");
  return true;
}
