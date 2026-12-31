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
//
// A flourish (the success screen's, Files.tsx) is a couple of seconds of characters running out across the dots from
// a point, then fading: `flourish(kind, x, y)`. While one runs, which dots are characters is worked out every frame,
// up to 40 a second, not once a slot; when it's over, it's back to the calm rate. With none running, nothing of it is
// looked at, and the dots are as they are without.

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

// The flourishes, each in keeping with the rest: characters on the dots, in hard steps from bright to faint (⠿, ×, +,
// :, ·), as a dot's character and Decode's noise (ui.tsx) are. Ripple: a ring of characters running out, ⠿ at its
// leading edge, then +, then ·. Burst: sixteen straight rays, each a comet with a bright head and a fading tail.
// Groove: a record's spiral groove unwinding outward, bright where it's got to, the groove behind it faint. Pinwheel:
// sixteen comets on gently curving arms, a pinwheel given one spin. Sparks: Burst made irregular, sparks at scattered
// angles, speeds and times, a few at a time. The other six are described with their shapes below.
export const FLOURISHES = /** @type {const} */ ([
  "ripple", "burst", "groove", "pinwheel", "sparks", "shutter", "rosette", "patch-bay", "encore", "bloom", "stereo",
]);
/** @typedef {typeof FLOURISHES[number]} Flourish */
const FLOURISH_FPS = 40;
const FROM = 24;                // px from its point that a flourish starts: the success screen's check is 48 px square
const FADE = 0.5;               // s: each fades out over its last half second
/** @type {[number, string][]} */
const LADDER = [[0.85, "⠿"], [0.65, "×"], [0.45, "+"], [0.25, ":"], [0, "·"]];   // a flourish's strength, as a character
const TAU = 2 * Math.PI;

/** A flourish's shape: how long it lasts (s), and `at(x, y, t)`, how strong it is (0 to 1, 0 for nothing) at a point
 * x, y px from where it started, t s after. `seed` turns it a different way each time (and scatters Sparks).
 * @param {Flourish} kind @param {number} seed
 * @returns {{ life: number, at: (x: number, y: number, t: number) => number }} */
function shapeOf(kind, seed) {
  const turn = hash(seed, 1, 2) * TAU;
  if (kind === "ripple") {
    // About 820 px a second; ⠿, then +, then ·, about 56 px deep in all.
    return { life: 1.9, at: (x, y, t) => {
      const d = FROM + 820 * t - Math.hypot(x, y);
      return d < 0 || d >= 56 ? 0 : d < 16 ? 1 : d < 36 ? 0.5 : 0.2;
    } };
  }
  if (kind === "burst") return { life: 1.9, at: rays(turn, 0, 18, 900, 220) };
  if (kind === "pinwheel") return { life: 1.9, at: rays(turn, 1 / 760, 26, 820, 380) };
  if (kind === "groove") {
    // An Archimedean spiral, 80 px between turns, uncovered from the point out at about 620 px a second: the
    // groove's last 260 px out bright, ⠿ at its edge, and the groove behind faint, until it fades.
    const c = 80 / TAU;                                     // px out a radian round
    return { life: 2.4, at: (x, y, t) => {
      const r = Math.hypot(x, y), d = FROM + 620 * t - r;
      if (r < FROM || d < 0) return 0;
      const u = (((Math.atan2(y, x) - turn) % TAU) + TAU) % TAU;
      const th = u + TAU * Math.round((r / c - u) / TAU);  // the turn of the groove nearest the point
      if (Math.abs(r - c * th) >= 9) return 0;
      return d < 260 ? 1 - (0.8 * d) / 260 : 0.12;
    } };
  }
  if (kind === "shutter") return { life: 2.4, at: shutter };
  if (kind === "rosette") return { life: 2.4, at: rosette };
  if (kind === "patch-bay") return { life: 2.4, at: patchBay };
  if (kind === "encore") return { life: 2.4, at: encore() };
  if (kind === "bloom") return { life: 2.4, at: bloom };
  if (kind === "stereo") return { life: 2.4, at: stereo };
  // Sparks: 28, in six goes up to 1.1 s apart, each at its own angle and speed (550 to 1300 px a second), a comet
  // with a short tail, fading out over its second.
  const sparks = Array.from({ length: 28 }, (_, k) => {
    const angle = hash(seed, k, 3) * TAU;
    return { dx: Math.cos(angle), dy: Math.sin(angle), speed: 550 + 750 * hash(seed, k, 4),
             start: (1.1 * Math.floor(hash(seed, k, 5) * 6)) / 5 + 0.08 * hash(seed, k, 6), tail: 140 + 80 * hash(seed, k, 7) };
  });
  return { life: 2.2, at: (x, y, t) => {
    let most = 0;
    for (const s of sparks) {
      const age = t - s.start, along = x * s.dx + y * s.dy;
      if (age <= 0 || age >= 1 || along < FROM || Math.abs(x * s.dy - y * s.dx) >= 9) continue;
      const d = FROM + s.speed * age - along;
      if (d >= 0 && d < s.tail) most = Math.max(most, 0.9 * (1 - d / s.tail) * (1 - age * age));
    }
    return most;
  } };
}

/** Sixteen comets running out from the point, each a bright head and a fading tail on an arm of its own: straight
 * (`bend` 0), or curving `bend` radians a px out. `width`, `speed` (along the arm, a second) and `tail` in px.
 * @param {number} turn @param {number} bend @param {number} width @param {number} speed @param {number} tail
 * @returns {(x: number, y: number, t: number) => number} */
function rays(turn, bend, width, speed, tail) {
  const step = TAU / 16;
  /** Along an arm, from the point out to `r`. @param {number} r */
  const arc = (r) => (bend ? (r * Math.sqrt(1 + (bend * r) ** 2) + Math.asinh(bend * r) / bend) / 2 : r);
  const from = arc(FROM);
  return (x, y, t) => {
    const r = Math.hypot(x, y);
    if (r < FROM) return 0;
    const phi = Math.atan2(y, x) - turn - bend * r;
    const off = phi - Math.round(phi / step) * step;       // how far round from the nearest arm, this far out
    if ((r * Math.abs(Math.sin(off))) / Math.sqrt(1 + (bend * r) ** 2) >= width / 2) return 0;
    const d = from + speed * t - arc(r);
    return d < 0 || d >= tail ? 0 : 1 - d / tail;
  };
}

/** Strength along a trail, d px behind its head. @param {number} d @param {number} length */
function trail(d, length) {
  return d < 0 ? 0 : Math.max(0, 1 - d / length);
}

/** A line with a bright centre and softer edges. @param {number} d @param {number} halfWidth */
function band(d, halfWidth) {
  return Math.max(0, Math.min(1, (halfWidth - Math.abs(d)) / (0.62 * halfWidth)));
}

/** Angle from the nearest of the evenly spaced arms. @param {number} angle @param {number} step */
function offset(angle, step) {
  return angle - step * Math.round(angle / step);
}

/** Shutter: rings 64 px apart, each broken into eight arcs, neighbouring rings turning opposite ways.
 * @param {number} x @param {number} y @param {number} t */
function shutter(x, y, t) {
  const r = Math.hypot(x, y), ring = Math.round(r / 64);
  const strength = trail(30 + 330 * t - r, 330) * band(r - 64 * ring, 20);
  if (!strength) return 0;
  const angle = Math.atan2(y, x) + (ring % 2 ? 1 : -1) * 0.88 * t;
  return strength * (Math.abs(offset(angle, TAU / 8)) < 0.24 ? 1 : 0.08);
}

/** Rosette: ten overlapping circles, moving out and growing as they turn. Only the nearest circle and
 * its neighbours can reach the dot. @param {number} x @param {number} y @param {number} t */
function rosette(x, y, t) {
  const r = Math.hypot(x, y), centre = 18 + 177 * t, radius = 0.68 * centre;
  if (Math.abs(r - centre) > radius + 18) return 0;
  const step = TAU / 10, angle = offset(Math.atan2(y, x) - 0.56 * t, step);
  /** @param {number} a */
  const circle = (a) => band(Math.hypot(r * Math.cos(a) - centre, r * Math.sin(a)) - radius, 18);
  return Math.max(circle(angle), 0.94 * circle(angle - step), 0.94 * circle(angle + step),
                  0.53 * circle(Math.abs(angle) - 2 * step));
}

/** Patch bay: five paths in each quarter, branching off the same line at right angles. Two pulses follow
 * each path, starting a little later on each successive one. @param {number} x @param {number} y @param {number} t */
function patchBay(x, y, t) {
  const u = Math.abs(x), v = Math.abs(y);
  let most = 0;
  for (let i = 0; i < 5; i++) {
    const first = 48 * (i + 1), across = 48 * (5 - i), last = 320 + 48 * i;
    if ((u <= first && v < 10) || (Math.abs(u - first) < 10 && v <= across) ||
        (Math.abs(v - across) < 10 && u >= first && u <= last) || (Math.abs(u - last) < 10 && v >= across)) {
      const d = 530 * t - (u + v + 28 * i);
      most = Math.max(most, trail(d + 32, 196), 0.9 * trail(d - 245, 126));
    }
  }
  return most;
}

/** Encore: nine sparks that burst into smaller stars, falling in the spark's own coordinates.
 * Work out the directions just once per flourish, as for Sparks. */
function encore() {
  const sparks = Array.from({ length: 9 }, (_, i) => {
    const angle = TAU * i / 9 - 0.29;
    return { dx: Math.cos(angle), dy: Math.sin(angle), length: 154 + 48 * (i % 4), turn: i };
  });
  /** @param {number} x @param {number} y @param {number} t */
  return (x, y, t) => {
    let most = 0;
    for (const s of sparks) {
      const along = x * s.dx + y * s.dy, across = y * s.dx - x * s.dy;
      if (along >= 0 && along <= s.length) {
        most = Math.max(most, trail(560 * t - along, 146) * band(across, 15));
      }
      const d = 560 * t - s.length;
      if (d < 0 || d > 620) continue;
      const u = along - s.length, v = across - 0.00054 * d * d, r = Math.hypot(u, v);
      const strength = trail(8 + 0.52 * d - r, 87);
      if (!strength) continue;
      const off = r * Math.sin(offset(Math.atan2(v, u) - s.turn, TAU / 8));
      most = Math.max(most, band(off, 14) * strength * Math.min(1, (620 - d) / 340));
    }
    return most;
  };
}

/** Bloom: three waves with six petals each, turning slowly as they open.
 * @param {number} x @param {number} y @param {number} t */
function bloom(x, y, t) {
  const edge = 1 + 0.23 * Math.cos(6 * Math.atan2(y, x) - 1.6 * t);
  const d = FROM + 335 * t - Math.hypot(x, y) / edge;
  return Math.max(trail(d, 76), 0.95 * trail(d - 115, 52), 0.6 * trail(d - 194, 43));
}

/** Stereo: two sets of rings, brighter where they cross, their centres moving apart.
 * @param {number} x @param {number} y @param {number} t */
function stereo(x, y, t) {
  const shift = 162 * t, radius = 22 + 248 * t;
  /** @param {number} d */
  const rings = (d) => Math.max(trail(d, 60), 0.94 * trail(d - 88, 47), 0.65 * trail(d - 166, 40));
  return Math.min(1, rings(radius - Math.hypot(x - shift, y)) + rings(radius - Math.hypot(x + shift, y)));
}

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
 * `recolour()` after the page's colours change (light and dark); `flourish(kind, x, y)` runs one from x, y (CSS px
 * in the window), in place of any running, and `flourish(null)` ends it; `stop()` to end it all.
 * @param {HTMLCanvasElement} canvas @param {HTMLElement} noise @param {() => boolean} characters
 * @returns {{ recolour: () => void, flourish: (kind: Flourish | null, x?: number, y?: number) => void, stop: () => void }} */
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
  /** What each span shows now (where, how bright, which character), so a frame changes only what's changed.
   * @type {string[][]} */
  const shown = [];
  /** The flourish running, if one is: its shape, where from, and when it started (performance.now()).
   * @type {{ shape: ReturnType<typeof shapeOf>, x: number, y: number, start: number } | null} */
  let running = null;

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

  // Sizing a canvas empties it, which leaves every dot at its brightest until it's drawn again: so only when the
  // window's grid changes, and drawn again at once (a resize sends many events while the window's edge is dragged).
  const size = () => {
    const across = Math.floor(window.innerWidth / STEP) + 2, down = Math.floor(window.innerHeight / STEP) + 2;
    if (across === nx && down === ny) return;
    nx = across;
    ny = down;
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
    if (running && now - running.start >= running.shape.life * 1000) {
      running = null;
      lastSlot = -1;                                      // the characters again, without it
    }
    timer = window.setTimeout(draw, 1000 / (running ? FLOURISH_FPS : now < SETTLE * 1000 ? FPS[1] : FPS[0]));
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

    // The characters, once a slot (and at once when the page changes to one with them, or without), or every frame
    // while a flourish runs: which dots, which characters, how bright.
    const slot = Math.floor(elapsed / SLOT), wanted = characters();
    if (running || slot !== lastSlot || wanted !== lastCharacters) {
      lastSlot = slot;
      lastCharacters = wanted;
      let used = 0;
      /** A character on dot (i, j), `opacity` bright. @param {number} i @param {number} j @param {number} opacity
       * @param {string} c */
      const put = (i, j, opacity, c) => {
        let span = spans[used];
        if (!span) {
          span = document.createElement("span");
          spans.push(span);
          shown.push(["", "", ""]);
          noise.append(span);
        }
        const was = shown[used++], at = `translate(${i * STEP}px, ${j * STEP}px) translate(-50%, -50%)`;
        const bright = String(opacity);
        span.hidden = false;
        if (was[0] !== at) span.style.transform = was[0] = at;
        if (was[1] !== bright) span.style.opacity = was[1] = bright;
        if (was[2] !== c) span.dataset.c = was[2] = c;
      };
      const t = running ? (now - running.start) / 1000 : 0;
      const fade = running ? Math.min(1, (running.shape.life - t) / FADE) : 0;
      for (let j = 0; j < ny; j++) {
        for (let i = 0; i < nx; i++) {
          // Over the static, a flourish's characters, in steps from bright to faint as it fades.
          const level = running ? fade * running.shape.at(i * STEP - running.x, j * STEP - running.y, t) : 0;
          if (level > 0.05) {
            isStatic[j * nx + i] = 1;
            put(i, j, Math.min(0.9, base * (1.5 + 4.5 * level)), LADDER.find(([l]) => level >= l)?.[1] ?? "·");
            continue;
          }
          // Each dot's moments start at a slot of its own, so the characters come and go a few at a time, not
          // all together on the same slot.
          const own = slot + Math.floor(hash(i, j, OFFSET) * MOMENT);
          const moment = Math.floor(own / MOMENT), age = own % MOMENT;
          const n = haze(i, j);
          const on = wanted && hash(i, j, moment) < STATIC * (1 + n);
          isStatic[j * nx + i] = on ? 1 : 0;
          if (!on) continue;
          // (~slot: below every moment, so which character is never tied to whether there is one)
          put(i, j, Math.min(0.9, base * 3 * (1 - age / 6) * (1 + 0.5 * n)), CHARS[Math.floor(hash(i, j, ~slot) * CHARS.length)]);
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

  const resized = () => {
    const was = [nx, ny];
    size();
    if (nx === was[0] && ny === was[1]) return;
    clearTimeout(timer);
    draw();                                               // now, not at the next frame: not a moment undimmed
  };

  colours();
  size();
  window.addEventListener("resize", resized);
  draw();

  return {
    recolour: colours,
    flourish(kind, x = 0, y = 0) {
      running = kind ? { shape: shapeOf(kind, Math.floor(Math.random() * 0x7fffffff)), x, y, start: performance.now() } : null;
      lastSlot = -1;
      clearTimeout(timer);
      draw();                                             // now, not at the calm rate's next frame
    },
    stop() {
      clearTimeout(timer);
      window.removeEventListener("resize", resized);
      root.classList.remove("paper-moving");
      noise.replaceChildren();
    },
  };
}
