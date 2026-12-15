// Where in macOS's System Settings the page sends the person, in the words of the macOS on the Mac Leadertape runs on
// (issue vinylrip#148): Apple renames panes between versions. The words are the engine's, from its one table
// (src/leadertape/system_settings.json, read by macos.py), for the macOS the Mac app gave it, or outside the app its
// own: /api/system's `macos`. Null on anything that isn't a Mac, where the page leaves System Settings out, and until
// the engine has answered. `leadertape serve --fake-host` with LEADERTAPE_MACOS set pretends another macOS.

import { useEffect, useState } from "react";
import { api } from "./api";
import type { SettingsPlaces } from "./api.gen";

export type { SettingsPlace, SettingsPlaces } from "./api.gen";

let asked: Promise<SettingsPlaces | null> | null = null;
let known: SettingsPlaces | null = null;

/** Asked of the engine once a page load: the Mac's macOS doesn't change while the page is open. */
function ask(): Promise<SettingsPlaces | null> {
  asked ??= api.system().then((s) => (known = s.macos)).catch(() => { asked = null; return null; });
  return asked;
}

/** System Settings' places on this Mac's macOS: null on anything that isn't a Mac, and until the engine has said. */
export function useSystemSettings(): SettingsPlaces | null {
  const [places, setPlaces] = useState<SettingsPlaces | null>(known);
  useEffect(() => {
    let live = true;
    ask().then((p) => live && setPlaces(p));
    return () => { live = false; };
  }, []);
  return places;
}
