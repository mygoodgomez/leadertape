// A menu of commands, from a "More" button or a right-click.

import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type MouseEvent as ReactMouseEvent } from "react";
import { createPortal } from "react-dom";
import { cx, Icon, type IconName } from "./ui";

/** A command in a `Menu`: its words, and a small icon before them. Or, in a menu that says which of several something is,
 * one of those: `now` is whether it's that one, which has a tick. `apart`: a line over it. */
export type MenuItem = { label: string; run: () => void; apart?: boolean } & ({ icon: IconName } | { now: boolean });

/** A menu of commands, as a Mac's: opened by a "More" button (⋯) or by a right-click, over everything else.
 * `useMenu(label, items)` gives the button's props (`button`, for a `<button>` that says what it's for with an
 * aria-label), `onContextMenu` for what a right-click opens it on, whether it's `open`, and the `element` to put
 * on the page. The first item takes the focus; the arrow keys, Home and End move along them, Enter (or a click)
 * runs one, and Escape, Tab, a click outside, scrolling or resizing the window close it. Space closes it too, and
 * is the page's (on Review, play and pause), never a click on an item. Closed by the keyboard or
 * by running an item, the focus goes back to what opened it. */
export function useMenu(label: string, items: MenuItem[]) {
  const [at, setAt] = useState<{ x: number; y: number; under: DOMRect | null; from: HTMLElement | null } | null>(null);
  const close = (refocus: boolean) => {
    if (refocus && at?.from?.isConnected) at.from.focus();
    setAt(null);
  };
  const button = {
    type: "button" as const, "aria-haspopup": "menu" as const, "aria-expanded": at !== null,
    onClick: (e: ReactMouseEvent<HTMLElement>) => {
      if (at) return close(false);
      const r = e.currentTarget.getBoundingClientRect();
      setAt({ x: r.right, y: r.bottom, under: r, from: e.currentTarget });
    },
  };
  const onContextMenu = (e: ReactMouseEvent<HTMLElement>) => {
    e.preventDefault();
    setAt({ x: e.clientX, y: e.clientY, under: null, from: document.activeElement as HTMLElement | null });
  };
  const element = at && createPortal(
    <MenuList label={label} items={items} at={at} onClose={close} />,
    at.from?.closest("dialog") ?? document.body);
  return { open: at !== null, button, onContextMenu, element };
}

function MenuList({ label, items, at, onClose }: {
  label: string; items: MenuItem[]; at: { x: number; y: number; under: DOMRect | null; from: HTMLElement | null };
  onClose: (refocus: boolean) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const shut = useRef(onClose);
  shut.current = onClose;
  // In the top layer, so no box's overflow clips it; under its button, its right edge on the button's (or at
  // the pointer), moved to stay in the window, above the button if there's no room below.
  useLayoutEffect(() => {
    const el = ref.current!;
    if (el.showPopover && !el.matches(":popover-open")) el.showPopover();
    const { width, height } = el.getBoundingClientRect();
    const margin = 6;
    let left = at.under ? at.x - width : at.x, top = at.y + (at.under ? 2 : 0);
    if (top + height > window.innerHeight - margin) top = at.under ? at.under.top - 2 - height : at.y - height;
    left = Math.max(margin, Math.min(left, window.innerWidth - margin - width));
    el.style.left = `${Math.round(left)}px`;
    el.style.top = `${Math.round(Math.max(margin, top))}px`;
    const first = el.querySelector<HTMLElement>('[aria-checked="true"]') ?? el.querySelector<HTMLElement>('[role^="menuitem"]');
    first?.focus();
  }, [at]);
  useEffect(() => {
    const outside = (e: Event) => {
      const t = e.target as Node;
      if (ref.current?.contains(t)) return;
      if (at.under && at.from?.contains(t)) return;      // its button opens and closes it itself (a right-click's
                                                         // `from` is only where the focus was: maybe the whole page)
      shut.current(false);
    };
    const gone = () => shut.current(false);
    const scrolled = (e: Event) => {
      const t = e.target as Node;
      if (ref.current?.contains(t)) return;            // a long menu scrolls itself
      // Scrolling the button into view can send its scroll event after the click that opened the menu.
      // If the button is still where it was clicked, the menu is still in place.
      if (at.under && at.from?.isConnected && t.contains(at.from)) {
        const r = at.from.getBoundingClientRect();
        if (r.right === at.x && r.bottom === at.y && r.top === at.under.top) return;
      }
      gone();
    };
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("scroll", scrolled, true);
    window.addEventListener("resize", gone);
    window.addEventListener("blur", gone);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("scroll", scrolled, true);
      window.removeEventListener("resize", gone);
      window.removeEventListener("blur", gone);
    };
  }, [at]);
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const all = [...ref.current!.querySelectorAll<HTMLElement>('[role^="menuitem"]')];
    const i = all.indexOf(document.activeElement as HTMLElement);
    const to = e.key === "ArrowDown" ? (i + 1) % all.length : e.key === "ArrowUp" ? (i - 1 + all.length) % all.length
      : e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : null;
    if (e.key === " ") {          // not a click on the item: Space is the page's (play and pause), so it closes the
      e.preventDefault();         // menu and goes on to the page
      onClose(true);
      return;
    }
    e.stopPropagation();          // the page's own shortcuts leave the menu's keys alone
    if (to !== null) {
      e.preventDefault();
      all[to]?.focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose(true);
    } else if (e.key === "Tab") {
      e.preventDefault();
      onClose(true);
    }
  };
  return (
    <div ref={ref} role="menu" aria-label={label} popover="manual" onKeyDown={onKeyDown}
      className="fixed inset-auto m-0 max-h-80 max-w-md min-w-44 overflow-y-auto border border-ink bg-panel p-0 py-1 text-sm text-ink shadow-[2px_2px_0_var(--ink)]">
      {items.map((item, i) => (
        <div key={i} role="none" className={cx(item.apart && "mt-1 border-t border-line pt-1")}>
          <button type="button" tabIndex={-1} {...("now" in item ? { role: "menuitemradio", "aria-checked": item.now } : { role: "menuitem" })}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left whitespace-nowrap outline-none hover:bg-ink hover:text-paper focus:bg-ink focus:text-paper"
            onClick={() => { onClose(true); item.run(); }}>
            {"icon" in item ? <Icon name={item.icon} className="size-3.5 shrink-0" />
              : item.now ? <Icon name="check" className="size-3.5 shrink-0" /> : <span aria-hidden className="size-3.5 shrink-0" />}
            <span className="min-w-0 truncate">{item.label}</span>
          </button>
        </div>
      ))}
    </div>
  );
}
