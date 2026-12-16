// leadertape.app's Worker. The home page is public/ (served before this runs, for any file that's there). This
// serves the update feed, /appcast.xml, from the FEED store (put there by publish-feed.sh, signed as release.sh made
// it: served byte for byte), and counts the checks: one a day for each copy, as Sparkle asks, so the day's count for a
// version is about how many copies of it are in use. Only the version and the day are kept, from Sparkle's
// User-Agent ("Leadertape/0.1.0 Sparkle/2.11.0"): no address, no ID, nothing else.
//
// And /download, the home page's Download: a redirect to the newest release's disk image, whose address
// publish-feed.sh puts in the same store as `download` when it publishes the feed. Before there's one (or if it isn't a
// disk image on this repo's releases), the latest release's page instead, so the link always goes somewhere. Not
// counted.

// A version is MAJOR.MINOR.PATCH and nothing else (mac/build-number.sh refuses any other): anything else isn't counted.
const SPARKLE = /^Leadertape\/((?:0|[1-9]\d{0,3})\.(?:0|[1-9]\d?)\.(?:0|[1-9]\d?)) Sparkle\//;

// mac/github-repo's (site/check.sh holds them to the same).
const REPO = "mygoodgomez/leadertape";
const LATEST = `https://github.com/${REPO}/releases/latest`;
const DISK_IMAGE = new RegExp(`^https://github\\.com/${REPO.replace(/\./g, "\\.")}/releases/download/v(\\d+\\.\\d+\\.\\d+)/Leadertape-\\1\\.dmg$`);

export default {
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    if (pathname !== "/appcast.xml" && pathname !== "/download") return text("Not found", 404);
    if (request.method !== "GET" && request.method !== "HEAD") return text("Not allowed", 405, { allow: "GET, HEAD" });
    if (pathname === "/download") return download(env);
    const feed = await env.FEED.get("appcast.xml", { type: "arrayBuffer", cacheTtl: 60 });
    if (feed === null) return text("No feed yet", 503, { "retry-after": "3600" });
    const version = request.method === "GET" && (request.headers.get("user-agent") ?? "").match(SPARKLE)?.[1];
    if (version) ctx.waitUntil(count(env, version));
    return new Response(request.method === "HEAD" ? null : feed, {
      headers: { "content-type": "application/xml; charset=utf-8", "cache-control": "no-cache" },
    });
  },
};

async function download(env) {
  const url = await env.FEED.get("download", { cacheTtl: 60 });
  return new Response(null, {
    status: 302,
    headers: { location: url !== null && DISK_IMAGE.test(url) ? url : LATEST, "cache-control": "no-store" },
  });
}

// One more check today for this version. A failure (the free plan's daily writes used up, say) loses the count,
// never the feed.
async function count(env, version) {
  const day = new Date().toISOString().slice(0, 10);              // UTC
  try {
    await env.COUNTS.prepare(
      "INSERT INTO checks (day, version, n) VALUES (?1, ?2, 1) ON CONFLICT (day, version) DO UPDATE SET n = n + 1",
    ).bind(day, version).run();
  } catch (e) {
    console.error(`not counted: ${e.message}`);
  }
}

function text(body, status, headers = {}) {
  return new Response(`${body}\n`, { status, headers: { "content-type": "text/plain; charset=utf-8", ...headers } });
}
