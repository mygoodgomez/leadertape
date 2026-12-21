// Safari (and so the Mac app's window) pulls the whole page past its edge and springs it back when it's scrolled,
// even when there's nothing to scroll. A Mac window doesn't move when its content fits; what does scroll still
// springs back at its ends. So <html data-fits> marks a page that fits the window, and index.css stops the pull
// there.

const root = document.documentElement;
const mark = () => root.toggleAttribute("data-fits", root.scrollHeight <= root.clientHeight);
const watch = new ResizeObserver(mark);
watch.observe(root);
addEventListener("DOMContentLoaded", () => watch.observe(document.body));
if (document.body) watch.observe(document.body);
mark();

export {};
