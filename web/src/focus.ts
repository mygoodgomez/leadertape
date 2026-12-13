// Safari (and so the Mac app's window) doesn't give a button the focus when it's clicked, as other browsers do. The
// page goes by it: a modal or a menu, closed, gives the focus back to the button that opened it. So there, a
// clicked button is given the focus before anything hears of the click; without a focus ring, as it's the pointer's.

window.addEventListener("click", (e) => {
  const button = e.detail > 0 && e.target instanceof Element ? e.target.closest("button") : null;
  if (button && document.activeElement !== button) {
    button.focus({ preventScroll: true, focusVisible: false } as FocusOptions);
  }
}, true);

export {};
