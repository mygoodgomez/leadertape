// The paper, alive: the same grid of faint dots as the page draws still, moving, in two layers. Haze: each dot's
// brightness drifts in large, soft patches that slide slowly across the page, three slow waves running different ways
// at different speeds, so it never visibly repeats. Static: now and then a single dot turns into a character for
// under a second, as a terminal's noise, a little more often where the haze is bright. At a glance it's the dotted
// page; watched for a while, it's moving.
//
// One file for the app's page (Paper.tsx) and leadertape.app (site/public/index.html, which gets this file and
// moving-paper.css as they are, copied by wrangler's build: site/README.md), so the two are one thing. Plain
// JavaScript, checked by TypeScript from its JSDoc, as the site has no build of its own.
//
// How it's drawn costs next to nothing, as redrawing a window-sized canvas every frame doesn't. The CSS draws the dots,
// still, at their brightest (`--dot-loud`, on <html> while <html> has `paper-moving`: moving-paper.css). Over them,
// behind everything else, a canvas of one pixel a dot, in the paper's colour, scaled up by the browser to the window:
// each pixel's alpha dims its dot to the haze's brightness for it, and between the dots it's paper over paper, which
// changes nothing. The scaling blends between pixels, but at a pixel's centre, where its dot is, it's that pixel. So a
// frame is a few thousand pixels, not millions. The characters are a few dozen small elements over that, their dots
// hidden under paper, changing six times a second; each is a pseudo-element's content, which isn't the page's text (as
// Decode's noise in ui.tsx), so nothing reads or matches it.
//
// It starts lively, as the Mac app's launch screen is (Screens.swift draws the same grid with the same sums, with
// `energy` at 1), and settles to the calm version within a couple of seconds, so the launch screen hands over to the
// page without a jump in how the dots move. While the page is hidden, nothing is drawn. The page using it leaves it
// out under the system's Reduce motion, and the CSS's still dots stay.

const STEP = 16;                // CSS px between dots, across and down (moving-paper.css), the first at 0, 0
const FPS = [6, 24];            // frames a second, calm and lively: calm, a frame a character change, as a dot's
                                // brightness changes by under 2/255 in that time, too little for more frames to show
const SLOT = 1 / 6;             // s: a character can change once a slot
const MOMENT = 5;               // slots a character lasts (about 0.83 s)
const OFFSET = 0x7fffffff;      // the hash's third number for a dot's offset: never a moment, never a ~slot
const CHARS = ["·", ":", "+", "×", "⠿", "∙", "⠂", "⠒"];
const SETTLE = 2.2;             // s from lively to calm, from when the page opened

// Lively (energy 1) against calm (0): the haze runs faster and swings further. The static is the same either way.
// Brighter than its own, a dot goes less far than it does fainter, so the brightest patches stay quiet: at most
// 1.344 × its own calm, 1.92 × lively. `--dot-loud` is --dot at 1 + the lively BRIGHTER: a dot at its brightest.
const SPEED = [1, 3];           // the haze's clock, against real time
const SWING = [1.1, 2];         // how far the haze takes a dot's brightness from its own, fainter
const BRIGHTER = [0.344, 0.92]; // and brighter
const STATIC = 0.003;           // the chance a dot is a character in a moment, at average haze
/** @param {number[]} range calm and lively @param {number} energy */
const mix = ([calm, lively], energy) => calm + (lively - calm) * energy;

/** A steady pseudo-random number in [0, 1) for three whole numbers (Screens.swift's `hash` is the same).
 * @param {number} i @param {number} j @param {number} k */
export function hash(i, j, k) {
  let h = Math.imul(i, 0x27d4eb2d) ^ Math.imul(j, 0x165667b1) ^ Math.imul(k, 0x9e3779b1);
  h = Math.imul(h ^ (h >>> 15), 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

/** A colour variable of the page's, as red, green, blue (0–255) and alpha (0–1), read back from a canvas in a form
 * it always gives: `rgba(r, g, b, a)` for a colour with an alpha of its own, `#rrggbb` for one without.
 * @param {CanvasRenderingContext2D} ctx @param {string} name */
function colourOf(ctx, name) {
  ctx.fillStyle = "#000";
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const read = String(ctx.fillStyle);
  if (read.startsWith("#")) {
    const n = parseInt(read.slice(1), 16);
    return [n >> 16, (n >> 8) & 255, n & 255, 1];
  }
  return (read.match(/[\d.]+/g) ?? []).map(Number);
}

/** Moves the dots on `canvas` (`.paper`) and `noise` (`.paper-static`), moving-paper.css's: behind everything.
 * `characters()` says, each frame, whether the static is wanted too, not the haze alone.
 * `recolour()` after the page's colours change (light and dark); `stop()` to end it.
 * @param {HTMLCanvasElement} canvas @param {HTMLElement} noise @param {() => boolean} characters
 * @returns {{ recolour: () => void, stop: () => void }} */
export function movingPaper(canvas, noise, characters) {
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  const root = document.documentElement;

  // A pixel a dot: dot (i, j) is pixel (i, j), its centre at (16i, 16j), so the canvas starts half a step out.
  let nx = 0, ny = 0, image = new ImageData(1, 1);
  let cols = new Float64Array(0), rows = new Float64Array(0), diagonals = new Float64Array(0);
  let isStatic = new Uint8Array(0);                       // which dots are characters, this slot

  // Lively from when the page opened (performance.now()'s zero), not from when this began: Reduce motion
  // switched off later brings back the calm dots, not the start's.
  let last = performance.now(), clock = 0, timer = 0, lastSlot = -1, lastCharacters = false;
  /** @type {HTMLSpanElement[]} */
  const spans = [];

  // The paper's colour (the canvas's), a dot's own alpha and its brightest; the characters in the dots' colour.
  let paper = [0, 0, 0], base = 0.14, loud = 0.42;
  const colours = () => {
    const dot = colourOf(ctx, "--dot");
    paper = colourOf(ctx, "--paper");
    base = dot[3];
    loud = colourOf(ctx, "--dot-loud")[3];
    noise.style.color = `rgb(${dot[0]} ${dot[1]} ${dot[2]})`;
    lastSlot = -1;                                        // the characters again, in the new colour
  };

  const size = () => {
    nx = Math.floor(window.innerWidth / STEP) + 2;
    ny = Math.floor(window.innerHeight / STEP) + 2;
    canvas.width = nx;
    canvas.height = ny;
    canvas.style.width = `${nx * STEP}px`;
    canvas.style.height = `${ny * STEP}px`;
    image = new ImageData(nx, ny);
    cols = new Float64Array(nx);
    rows = new Float64Array(ny);
    diagonals = new Float64Array(nx + ny);
    isStatic = new Uint8Array(nx * ny);
    lastSlot = -1;
  };

  // On a timer at the frame rate, not on every refresh of the screen: a callback 60 or 120 times a second, even
  // one that draws nothing, keeps the browser's drawing busy.
  const draw = () => {
    const now = performance.now();
    timer = window.setTimeout(draw, 1000 / (now < SETTLE * 1000 ? FPS[1] : FPS[0]));
    if (document.hidden) return;
    const elapsed = now / 1000;
    const settle = Math.min(1, elapsed / SETTLE);
    const energy = (1 - settle) * (1 - settle);          // eased out: quick at first, then gently down to calm
    clock += Math.min(0.25, (now - last) / 1000) * mix(SPEED, energy);   // (no leap after the page was hidden)
    last = now;

    // Each wave is along x, along y or along x − y, so each is worked out once a column, row or diagonal.
    for (let i = 0; i < nx; i++) cols[i] = Math.sin(0.009 * i * STEP + 0.33 * clock);
    for (let j = 0; j < ny; j++) rows[j] = Math.sin(0.012 * j * STEP - 0.27 * clock);
    for (let d = 0; d < nx + ny; d++) diagonals[d] = Math.sin(0.006 * (d - ny) * STEP + 0.19 * clock + 1.3);
    /** @param {number} i @param {number} j */
    const haze = (i, j) => (cols[i] + rows[j] + diagonals[i - j + ny]) / 3;

    // The characters, once a slot (and at once when the page changes to one with them, or without): which dots,
    // which characters, how bright.
    const slot = Math.floor(elapsed / SLOT), wanted = characters();
    if (slot !== lastSlot || wanted !== lastCharacters) {
      lastSlot = slot;
      lastCharacters = wanted;
      let used = 0;
      for (let j = 0; j < ny; j++) {
        for (let i = 0; i < nx; i++) {
          // Each dot's moments start at a slot of its own, so the characters come and go a few at a time, not
          // all together on the same slot.
          const own = slot + Math.floor(hash(i, j, OFFSET) * MOMENT);
          const moment = Math.floor(own / MOMENT), age = own % MOMENT;
          const n = haze(i, j);
          const on = wanted && hash(i, j, moment) < STATIC * (1 + n);
          isStatic[j * nx + i] = on ? 1 : 0;
          if (!on) continue;
          let span = spans[used++];
          if (!span) {
            span = document.createElement("span");
            spans.push(span);
            noise.append(span);
          }
          span.hidden = false;
          span.style.transform = `translate(${i * STEP}px, ${j * STEP}px) translate(-50%, -50%)`;
          span.style.opacity = String(Math.min(0.9, base * 3 * (1 - age / 6) * (1 + 0.5 * n)));
          // (~slot: below every moment, so which character is never tied to whether there is one)
          span.dataset.c = CHARS[Math.floor(hash(i, j, ~slot) * CHARS.length)];
        }
      }
      for (let k = used; k < spans.length; k++) spans[k].hidden = true;
    }

    // The haze: each dot dimmed from its brightest to its brightness now, or hidden under a character.
    const swing = mix(SWING, energy), brighter = mix(BRIGHTER, energy), data = image.data;
    for (let j = 0, p = 0; j < ny; j++) {
      for (let i = 0; i < nx; i++, p += 4) {
        const n = haze(i, j);
        const alpha = isStatic[j * nx + i] ? 0 : Math.max(0, base * (1 + (n > 0 ? brighter : swing) * n));
        data[p] = paper[0];
        data[p + 1] = paper[1];
        data[p + 2] = paper[2];
        data[p + 3] = Math.round(255 * Math.max(0, 1 - alpha / loud));
      }
    }
    ctx.putImageData(image, 0, 0);
    root.classList.add("paper-moving");                  // once drawn: the CSS's dots are the loud ones
  };

  colours();
  size();
  window.addEventListener("resize", size);
  draw();

  return {
    recolour: colours,
    stop() {
      clearTimeout(timer);
      window.removeEventListener("resize", size);
      root.classList.remove("paper-moving");
      noise.replaceChildren();
    },
  };
}
