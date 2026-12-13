// Covers as the page shows them: a low-resolution dither of each, in four colours picked from the cover itself,
// so a list of them reads as one 1-bit screen and orange stays the colour of what's live. Display only: the
// files are tagged with the real image, and pointing at a cover shows it (ui.tsx's Cover).

type RGB = [number, number, number];

/** A cover's dither at a size, `w` by `h` cells: what's put on its canvas. */
export type Dither = ImageData;

// The cover's colours are picked from a small copy of it, the same whatever size it's shown at, so a cover has
// the same four colours in the sidebar as in the grid.
const PICK_FROM = 32;
const COLOURS = 4;

// What's been worked out, by cover (and size). A cover's link names its image (cover_url), so a changed cover is
// a new entry, not a stale one. Bounded, the oldest going first: a few hundred small images at most.
const palettes = new Map<string, RGB[]>();
const dithers = new Map<string, Dither>();
const KEEP = 300;

function remember<T>(cache: Map<string, T>, key: string, value: T) {
  cache.set(key, value);
  if (cache.size > KEEP) cache.delete(cache.keys().next().value!);
  return value;
}

/** A cover's pixels to dither: the image, or a bitmap of it (see ui.tsx's DitheredCover). */
export type CoverPixels = HTMLImageElement | ImageBitmap;

/** The image, cropped to fill `w` by `h` as `object-fit: cover` crops it, scaled down to that many pixels. */
function sample(img: CoverPixels, w: number, h: number): Uint8ClampedArray {
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const g = canvas.getContext("2d", { willReadFrequently: true })!;
  g.imageSmoothingEnabled = true;
  g.imageSmoothingQuality = "high";
  const [iw, ih] = img instanceof HTMLImageElement ? [img.naturalWidth, img.naturalHeight] : [img.width, img.height];
  const scale = Math.max(w / iw, h / ih);
  const sw = w / scale, sh = h / scale;
  g.drawImage(img, (iw - sw) / 2, (ih - sh) / 2, sw, sh, 0, 0, w, h);
  return g.getImageData(0, 0, w, h).data;     // throws for an image from another site without CORS
}

const distance = (r: number, g: number, b: number, c: RGB) => (r - c[0]) ** 2 + (g - c[1]) ** 2 + (b - c[2]) ** 2;

function nearest(r: number, g: number, b: number, palette: RGB[]) {
  let best = 0, bestD = Infinity;
  for (let i = 0; i < palette.length; i++) {
    const d = distance(r, g, b, palette[i]);
    if (d < bestD) { best = i; bestD = d; }
  }
  return best;
}

/** `k` colours that stand for the pixels (RGBA), by k-means. Deterministic, so a cover always gets the same ones:
 * it starts from the pixels at even steps through them sorted dark to light, rather than from random ones. */
export function pickColours(pixels: Uint8ClampedArray, k = COLOURS): RGB[] {
  const px: RGB[] = [];
  for (let i = 0; i < pixels.length; i += 4) px.push([pixels[i], pixels[i + 1], pixels[i + 2]]);
  const light = (c: RGB) => 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2];
  const sorted = [...px].sort((a, b) => light(a) - light(b));
  let centres: RGB[] = Array.from({ length: k }, (_, i) => [...sorted[Math.floor(((i + 0.5) / k) * sorted.length)]] as RGB);
  for (let round = 0; round < 12; round++) {
    const sums = centres.map(() => [0, 0, 0, 0]);
    for (const p of px) {
      const s = sums[nearest(p[0], p[1], p[2], centres)];
      s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; s[3]++;
    }
    // A centre that no pixel is nearest stays where it is.
    const next = centres.map((c, i) => (sums[i][3] ? sums[i].slice(0, 3).map((v) => v / sums[i][3]) : c) as RGB);
    const moved = next.some((c, i) => distance(c[0], c[1], c[2], centres[i]) > 0.25);
    centres = next;
    if (!moved) break;
  }
  return centres.map((c) => c.map(Math.round) as RGB).sort((a, b) => light(a) - light(b));
}

/** Atkinson's error diffusion (as on the first Macs) of the pixels (RGBA, `w` by `h`) onto the palette: each
 * pixel takes its nearest colour and passes six eighths of what it missed by to the six pixels after it. Only
 * three quarters of the error is passed on, which keeps flat areas clean and contrast high. */
export function atkinson(pixels: Uint8ClampedArray, w: number, h: number, palette: RGB[]): Uint8ClampedArray<ArrayBuffer> {
  const work = Float32Array.from(pixels);
  const out = new Uint8ClampedArray(w * h * 4);
  const spread = [[1, 0], [2, 0], [-1, 1], [0, 1], [1, 1], [0, 2]];
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = (y * w + x) * 4;
      const c = palette[nearest(work[i], work[i + 1], work[i + 2], palette)];
      out[i] = c[0]; out[i + 1] = c[1]; out[i + 2] = c[2]; out[i + 3] = 255;
      const e = [(work[i] - c[0]) / 8, (work[i + 1] - c[1]) / 8, (work[i + 2] - c[2]) / 8];
      for (const [dx, dy] of spread) {
        const nx = x + dx, ny = y + dy;
        if (nx < 0 || nx >= w || ny >= h) continue;
        const j = (ny * w + nx) * 4;
        work[j] += e[0]; work[j + 1] += e[1]; work[j + 2] += e[2];
      }
    }
  }
  return out;
}

/** The dither of the cover at `url` (loaded in `img`), `w` by `h` cells in `colours` of its own colours (four, as
 * it's shown; more on the way to the image itself, when it's pointed at), worked out once for each. Throws if its
 * pixels can't be read. */
export function ditherCover(img: CoverPixels, url: string, w: number, h: number, colours = COLOURS): Dither {
  const key = `${w}x${h} ${colours} ${url}`;
  const known = dithers.get(key);
  if (known) return known;
  const pick = `${colours} ${url}`;
  const palette = palettes.get(pick) ?? remember(palettes, pick, pickColours(sample(img, PICK_FROM, PICK_FROM), colours));
  return remember(dithers, key, new ImageData(atkinson(sample(img, w, h), w, h, palette), w, h));
}
