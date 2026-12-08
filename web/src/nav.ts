// Hash routes: #/ (home, #/?recording=<name> to choose a recording), #/rip/<id>, #/record and #/settings.

import { useEffect, useState } from "react";

export function go(path: string) {
  location.hash = path;
}

export function useRoute() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const on = () => {
      setHash(location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const m = hash.match(/^#\/rip\/([\w-]+)/);
  if (m) return { page: "rip" as const, id: m[1] };
  if (hash.startsWith("#/settings")) return { page: "settings" as const };
  if (hash.startsWith("#/record")) return { page: "record" as const };
  return { page: "home" as const };
}
