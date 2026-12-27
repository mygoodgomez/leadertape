// The Mac app, pretended: `leadertape serve --fake-host` (docs/mac-app.md, “The bridge”), as `--fake-input` pretends an
// audio interface. Everything the page shows only in the app can then be seen and tested in a browser.
//
// A script of its own in the build (vite.config.ts), served only under the flag, before the page's own: so
// `window.leadertapeHost` is there before the page starts, as the app sets it before the page loads.
//
// It plays the app's side of host.ts: it takes the page's messages, keeps the switches in memory, answers what the
// app would answer (a folder or a file: a path typed into a box, where the app shows the Mac's panel; whether macOS
// lets Leadertape notify: `window.leadertapeHost.answers.notifications`, "allowed" unless set; asked while "unasked",
// the person's answer is `answers.whenAsked`, "allowed" unless set; whether it lets Leadertape record:
// `answers.microphone`, "allowed" unless set), and sends the page what the app would send:
// `window.leadertapeHost.send(name, detail)`, from the console or a test. Every message is kept, in order, in
// `window.leadertapeHostCalls`.
//
// A recording dropped on the window: the app says where it was dropped from (`dropped`). Here, the paths in
// `answers.dropped` if a test has set them, else a path typed into the box.
//
// The microphone refused, from the console or a test: `window.leadertapeHost.refuseMicrophone()` (or with
// "restricted"), as if it had been switched off in System Settings and the window had come back to the front.
// "Ask for permission again" then pretends macOS asked and was answered `answers.microphoneAgain` ("allowed" unless
// set; "reopen" for a macOS that asks only once Leadertape opens again, whose "Open Leadertape again" is only kept).
//
// Another macOS, for System Settings' words (systemSettings.ts): those are the engine's, so it's the engine that
// pretends, started with LEADERTAPE_MACOS set (`LEADERTAPE_MACOS=14.6 leadertape serve --fake-host`), as the app
// starts it with the Mac's.

import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  APP_SWITCHES, HOST_EVENT, type HostMessage, type LeadertapeHost, type MicrophoneAllowed, type NotificationsAllowed,
} from "./host";
import { Modal } from "./Modal";
import { Button } from "./ui";

declare global {
  interface Window { leadertapeHostCalls?: HostMessage[] }
}

/** What the app would send the page. */
function send(name: string, detail: Record<string, unknown> = {}): void {
  window.dispatchEvent(new CustomEvent(HOST_EVENT, { detail: { ...detail, name } }));
}

function answer(id: number | undefined, value: unknown): void {
  if (id !== undefined) send("answer", { id, value });
}

/** A path to ask for, where the app shows the Mac's panel. */
interface Question { title: string; what: string; current: string; id?: number; many?: boolean }
let ask: (q: Question) => void = (q) => answer(q.id, null);

const calls: HostMessage[] = [];
const switches = { ...APP_SWITCHES };
/** What the pretend app answers that a test (or the console) may want otherwise: whether macOS lets Leadertape
 * notify, and record; and what the person answers when macOS asks them about notifying, or asks again about
 * recording. */
const answers: {
  notifications: NotificationsAllowed; whenAsked: "allowed" | "denied";
  microphone: MicrophoneAllowed; microphoneAgain: MicrophoneAllowed; dropped?: string[] | null;
} = { notifications: "allowed", whenAsked: "allowed", microphone: "allowed", microphoneAgain: "allowed" };

/** Whether macOS lets Leadertape record changed: the app tells the page. */
function microphoneIs(allowed: MicrophoneAllowed): void {
  answers.microphone = allowed;
  send("microphone", { allowed });
}

/** The app's side of each message, by name. Those not here are only kept in `leadertapeHostCalls`. */
const handlers: Record<string, (args: unknown[], id?: number) => void> = {
  setAppSwitch: ([name, on]) => { if (typeof name === "string" && name in switches) switches[name as keyof typeof switches] = !!on; },
  chooseFolder: ([current], id) => ask({ title: "Choose a folder", what: "folder", current: String(current ?? ""), id }),
  chooseFile: ([purpose, folder], id) => ask({
    title: purpose === "locate" ? "Locate the recording" : "Choose a recording", what: "recording",
    current: typeof folder === "string" && folder ? `${folder.replace(/\/$/, "")}/` : "", id,
  }),
  dropped: (_args, id) => answers.dropped !== undefined ? answer(id, answers.dropped)
    : ask({ title: "Where was it dropped from?", what: "recording", current: "", id, many: true }),
  notifications: ([what], id) => {
    if (what === "ask" && answers.notifications === "unasked") answers.notifications = answers.whenAsked;
    answer(id, answers.notifications);
  },
  microphone: (_args, id) => answer(id, answers.microphone),
  // The app forgets the refusal and macOS asks again: here, answered at once.
  askForMicrophone: () => { if (answers.microphone === "denied") microphoneIs(answers.microphoneAgain); },
};

const standIn: LeadertapeHost & { send: typeof send; answers: typeof answers; refuseMicrophone: typeof microphoneIs } = {
  version: "0.0.0 (pretend app)",
  switches,
  microphone: answers.microphone,
  answers,
  refuseMicrophone: (allowed: MicrophoneAllowed = "denied") => microphoneIs(allowed),
  post(message) {
    calls.push(message);
    handlers[message.name]?.(message.args ?? [], message.id);
  },
  send,
};
window.leadertapeHost = standIn;
window.leadertapeHostCalls = calls;

/** The box a path is typed into, where the app shows the Mac's folder or file panel. */
function Panel() {
  const [question, setQuestion] = useState<Question | null>(null);
  const [typed, setTyped] = useState("");
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    ask = (q) => {
      setQuestion((open) => { if (open) answer(open.id, null); return q; });     // the panel is one at a time
      setTyped(q.current);
    };
  }, []);
  // Once the box is open, which gives its first button the focus: the path, to type.
  useEffect(() => { if (question) field.current?.select(); }, [question]);
  const close = (value: string | null) => {
    if (question) answer(question.id, question.many && value !== null ? [value] : value);
    setQuestion(null);
  };
  return (
    <Modal open={!!question} onClose={() => close(null)} title={question?.title ?? ""} footer={<>
      <Button variant="quiet" onClick={() => close(null)}>Cancel</Button>
      <Button type="submit" form="fake-host-panel" variant="primary" disabled={!typed.trim()}>Choose</Button>
    </>}>
      <form id="fake-host-panel" className="space-y-3"
        onSubmit={(e) => { e.preventDefault(); if (typed.trim()) close(typed.trim()); }}>
        <p className="text-sm text-ink-2">
          The app shows the Mac's panel here. In this pretend app, type the {question?.what}'s whole path.
        </p>
        <input ref={field} value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Path" spellCheck={false}
          autoComplete="off" placeholder="~/Music/…"
          className="h-control w-full border border-ink bg-panel px-2.5 font-mono text-xs placeholder:text-mute focus:bg-paper focus:outline-none" />
      </form>
    </Modal>
  );
}

// A module script runs once the page is parsed, so the body is there.
const root = document.body.appendChild(document.createElement("div"));
root.id = "fake-host";
createRoot(root).render(<StrictMode><Panel /></StrictMode>);
