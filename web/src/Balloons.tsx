// The help balloons: what `help` (ui.tsx) puts on an element, shown when it's pointed at or focused.

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const QUICK_MS = 300, SLOW_MS = 900, WARM_MS = 500;

/** Shows the help balloons (see `help`), one at a time, for the whole page: by the pointer resting on an element
 * with one, or by the keyboard's focus coming to it. It goes on leaving, pressing, Escape, the element scrolling or
 * the window changing size. Escape puts one the keyboard brought up away on its own, so a modal it's in stays. */
export function Balloons() {
  const [shown, setShown] = useState<{ el: HTMLElement; text: string; n: number; at: Point | null } | null>(null);
  useEffect(() => {
    let current: HTMLElement | null = null, pending: HTMLElement | null = null, pressed: HTMLElement | null = null;
    let pressedAt: Point | null = null, pointer: Point | null = null, downAt = -Infinity;
    let byKeyboard = false, timer = 0, closedAt = -Infinity, opened = 0;
    const tipped = (t: EventTarget | null) => (t instanceof Element ? t.closest<HTMLElement>("[data-tip]") : null);
    const open = (el: HTMLElement) => {
      pending = null;
      current = el;
      // A balloon of its own, not the last one moved; pointing where the pointer is, if it brought it up.
      setShown({ el, text: el.dataset.tip!, n: ++opened, at: byKeyboard ? null : pointer });
    };
    const close = () => {
      clearTimeout(timer);
      pending = null;
      if (!current) return;
      current = null;
      closedAt = performance.now();
      setShown(null);
    };
    const later = (el: HTMLElement, wait: number, keyboard: boolean) => {
      clearTimeout(timer);
      pending = el;
      byKeyboard = keyboard;
      if (wait <= 0) open(el);
      else timer = window.setTimeout(() => open(el), wait);
    };
    const quick = (el: HTMLElement) => "tipQuick" in el.dataset;
    const over = (e: PointerEvent) => {
      pointer = { x: e.clientX, y: e.clientY };
      const el = tipped(e.target);
      if (e.pointerType === "touch" || !el || el === current || el === pending || el === pressed || pressedAt) return;
      if (current) close();
      later(el, performance.now() - closedAt < WARM_MS ? 0 : quick(el) ? QUICK_MS : SLOW_MS, false);
    };
    const out = (e: PointerEvent) => {
      const el = tipped(e.target);
      if (!el || (e.relatedTarget instanceof Node && el.contains(e.relatedTarget))) return;
      if (el === pressed) pressed = null;
      if (el === pending && !byKeyboard) { clearTimeout(timer); pending = null; }
      if (el === current && !byKeyboard) close();
    };
    // A press puts it away, and none comes up (nor by the click's focus) until the pointer moves on: what was
    // pressed may be drawn afresh under it.
    const down = (e: PointerEvent) => {
      pressedAt = { x: e.clientX, y: e.clientY };
      downAt = performance.now();
      const el = tipped(e.target);
      if (!el) return;
      pressed = el;
      if (el === current || el === pending) close();
    };
    const move = (e: PointerEvent) => {
      pointer = { x: e.clientX, y: e.clientY };
      if (!pressedAt || Math.hypot(e.clientX - pressedAt.x, e.clientY - pressedAt.y) <= 3) return;
      pressedAt = null;
      over(e);                                                // what it's on now, as if just come to
    };
    // The keyboard's focus: not a click's, nor one a click brings about (a modal focusing its first button).
    const focusIn = (e: FocusEvent) => {
      const el = tipped(e.target);
      if (!el || el === pressed || performance.now() - downAt < 300) return;
      if (el === current) { byKeyboard = true; return; }
      if (current) close();
      later(el, quick(el) ? 0 : SLOW_MS, true);
    };
    const focusOut = (e: FocusEvent) => {
      const el = tipped(e.target);
      if (el && el === pressed) pressed = null;
      if (el && byKeyboard && (el === current || el === pending)) close();
    };
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || !(current || pending)) return;
      if (current && byKeyboard) { e.preventDefault(); e.stopPropagation(); }
      close();
    };
    // Only a scroll that moves it: a name scrolling inside something else's box leaves it be.
    const scroll = (e: Event) => {
      const el = current ?? pending;
      if (el && (e.target === document || (e.target instanceof Node && e.target.contains(el)))) close();
    };
    // Gone from the page (a re-render, another page), or its text changed or taken away while it showed.
    const watch = window.setInterval(() => {
      if (!current) return;
      if (!current.isConnected || !current.dataset.tip) close();
      else setShown((s) => (s && s.el === current && s.text !== current.dataset.tip ? { ...s, text: current.dataset.tip! } : s));
    }, 250);
    const on = [
      ["pointerover", over], ["pointerout", out], ["pointerdown", down], ["pointermove", move], ["focusin", focusIn],
      ["focusout", focusOut],
      ["keydown", key], ["scroll", scroll],
    ] as const;
    for (const [type, f] of on) document.addEventListener(type, f as EventListener, { capture: true, passive: type !== "keydown" });
    window.addEventListener("resize", close);
    return () => {
      clearTimeout(timer);
      clearInterval(watch);
      for (const [type, f] of on) document.removeEventListener(type, f as EventListener, { capture: true });
      window.removeEventListener("resize", close);
    };
  }, []);
  // In the modal it's for, if it's in one: outside it, the page is inert.
  return shown && createPortal(<Balloon key={shown.n} anchor={shown.el} at={shown.at}>{shown.text}</Balloon>, shown.el.closest("dialog") ?? document.body);
}

type Point = { x: number; y: number };

/** A help balloon: shown below what it's for (above it, where there's no room below), with its tail's point just
 * under the start of it, or, on something wide or wrapped over lines, under where the pointer is (`at`), on the
 * line it's on. Shifted along to stay in the window, the tail still pointing there. It's a popover, in the top
 * layer, so no box's overflow clips it and it shows over a modal. Placed once it's showing, as its size is only
 * known then. */
function Balloon({ anchor, at: pointer, children }: { anchor: HTMLElement; at: Point | null; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const tail = useRef<SVGSVGElement>(null);
  useLayoutEffect(() => {
    const el = ref.current!;
    if (!el.showPopover) return;
    if (!el.matches(":popover-open")) el.showPopover();
    const lines = [...anchor.getClientRects()];
    const at = (pointer && lines.find((r) => pointer.y >= r.top - 1 && pointer.y <= r.bottom + 1)) || anchor.getBoundingClientRect();
    const box = el.getBoundingClientRect(), width = Math.ceil(box.width), height = box.height;   // whole px: `margin` holds
    const margin = 6, gap = 2, inset = 14;                    // the tail's point is `inset` in from the balloon's left
    const point = pointer && (at.width > 48 || lines.length > 1)
      ? Math.max(at.left + 4, Math.min(pointer.x, at.right - 4)) : at.left + Math.min(at.width / 2, 10);
    const left = Math.max(margin, Math.min(point - inset, window.innerWidth - margin - width));
    const below = at.bottom + gap + height <= window.innerHeight - margin || at.top - gap - height < margin;
    el.dataset.side = below ? "below" : "above";
    el.style.left = `${Math.round(left)}px`;
    el.style.top = `${Math.round(below ? at.bottom + gap : at.top - gap - height)}px`;
    tail.current!.style.marginLeft = `${Math.round(Math.max(2, Math.min(point - left, width - 18)))}px`;
  });
  return (
    <div ref={ref} role="tooltip" popover="manual"
      className="group pointer-events-none fixed inset-auto m-0 hidden flex-col overflow-visible border-0 bg-transparent p-0 text-left text-xs font-normal tracking-normal whitespace-pre-line text-ink normal-case data-[side=above]:flex-col-reverse [&:popover-open]:flex">
      {/* The tail, in whole steps: a staircase from the box up to a point, upside down above the label. */}
      <svg ref={tail} aria-hidden width="22" height="14" viewBox="0 0 11 7" shapeRendering="crispEdges"
        className="relative -mb-px block shrink-0 fill-ink group-data-[side=above]:mt-[-1px] group-data-[side=above]:mb-0 group-data-[side=above]:-scale-y-100">
        <path d="M0 0h1v1h1v1h1v1h1v1h1v1h1v1H4V6H3V4H2V3H1V1H0z" />
      </svg>
      <div className="w-max max-w-[46ch] border border-ink bg-panel px-2.5 py-2 leading-snug [overflow-wrap:anywhere] shadow-[2px_2px_0_var(--ink)]">{children}</div>
    </div>
  );
}
