// A window over the page, for a question or a report.

import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { cx, Label, TitleBar } from "./ui";

/** A window over the page, which dims behind it, for something to read or decide before going back to the
 * page: the × or Esc closes it, and so does a click on the page around it. It's the browser's own <dialog>,
 * opened as a modal, so it sits above everything (the menu bar, the bar at the foot, the waveforms), keeps
 * focus inside it and leaves the page behind inert. Narrow for an explainer, wide for a report; on a phone it
 * fills the screen.
 *
 * It's only there while it's open, at the end of the body, so it can be opened from anywhere (even inside a
 * paragraph), and its clicks and keys stop at it rather than reaching whatever it was opened from. Window-wide
 * shortcuts should leave alone keys from inside a dialog. */
export function Modal({ open, ...props }: ModalProps & { open: boolean }) {
  return open ? createPortal(<OpenModal {...props} />, document.body) : null;
}

type ModalProps = { onClose: () => void; title: string; width?: "narrow" | "medium" | "wide"; footer?: ReactNode; children: ReactNode };

function OpenModal({ onClose, title, width = "narrow", footer, children }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const pressed = useRef<EventTarget | null>(null);
  const [opener] = useState(() => document.activeElement as HTMLElement | null);   // before it takes focus
  // Repeatable, as StrictMode runs it twice: taken away, the dialog closes with it.
  useLayoutEffect(() => {
    const dialog = ref.current!;
    if (!dialog.open) dialog.showModal();
    // It gives its first button the focus. Opened by a click, that has no focus ring: Safari draws one, and only
    // losing the focus and getting it back takes it off.
    const first = document.activeElement as HTMLElement | null;
    if (opener && !opener.matches(":focus-visible") && first?.matches(":focus-visible")) {
      first.blur();
      first.focus({ focusVisible: false } as FocusOptions);
    }
    const root = document.documentElement;
    const overflow = root.style.overflow;
    root.style.overflow = "hidden";       // the page behind doesn't scroll under a trackpad either
    return () => {
      root.style.overflow = overflow;
      // Back to what opened it, once the dialog is gone: until then, the page behind is inert. (Not every
      // browser does this for a dialog taken away while open.)
      queueMicrotask(() => { if (opener?.isConnected) opener.focus(); });
    };
  }, [opener]);
  return (
    <dialog ref={ref} aria-label={title}
      onClose={onClose}       // Esc: the browser closes it, and the page takes it away
      // A click on the dimmed page around it lands on the dialog itself, as its box has no padding. Only if the
      // press started there too: selecting text inside and letting go outside isn't a click outside.
      onMouseDown={(e) => { pressed.current = e.target; }}
      onClick={(e) => {
        e.stopPropagation();
        if (e.target === e.currentTarget && pressed.current === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => e.stopPropagation()}
      className={cx("m-auto max-h-[calc(100dvh-3rem)] max-w-none border border-ink bg-panel p-0 text-ink open:flex open:flex-col",
        width === "wide" ? "w-[min(68rem,calc(100vw-3rem))]" : width === "medium" ? "w-[min(52rem,calc(100vw-3rem))]"
          : "w-[min(38rem,calc(100vw-3rem))]",
        "max-sm:h-dvh max-sm:max-h-none max-sm:w-screen max-sm:border-0")}>
      <TitleBar title={title} className="shrink-0" onClose={onClose} />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-4 pb-5 sm:px-5">{children}</div>
      {footer && (
        <div className="mx-4 flex shrink-0 flex-wrap items-center justify-end gap-x-4 gap-y-2 border-t border-line py-4 sm:mx-5">
          {footer}
        </div>
      )}
    </dialog>
  );
}

/** A part of a modal, under a small spaced-out heading. */
export function Part({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section className={className}>
      <Label className="mb-2"><h3>{title}</h3></Label>
      {children}
    </section>
  );
}
