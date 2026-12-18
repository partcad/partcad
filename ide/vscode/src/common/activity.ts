/*
 * PartCAD, 2026
 *
 * Licensed under Apache License, Version 2.0.
 */

/**
 * What PartCAD is doing, and what went wrong: one model, in the logging layer's
 * own terms.
 *
 * PartCAD's logging layer (`partcad_utils.logging`) has two kinds of work and the
 * usual levels. A *process* is the one thing a run is doing -- one at a time,
 * never nested ("Inspect //pkg:bracket"); an *action* is a step inside it, and
 * many run at once ("Render //pkg:bracket"). The CLI draws them as its progress
 * footer: the process with `[ running / total ]` actions and how long it has
 * run, and under it the running actions, longest-running first. The `PartCAD`
 * terminal view shows exactly that, drawn by the daemon.
 *
 * This model holds the same things for the rest of the editor: the daemon's
 * process and actions, from the structured events it forwards beside the drawing
 * (`log.mode {"events": true}`), the extension's own -- a download, a change
 * asked for in the Digital Thread, a model being read into the 3D view -- and
 * every message at WARNING or ERROR (and the INFO ones that are said to the user
 * on purpose). Two presenters read it, and only one at a time: the banners in
 * the middle of the Digital Thread while it is on screen, and notifications while
 * it is not (`activityNotifications.ts`). Both show the same: the process on top,
 * then the up to `MAX_ACTIONS` longest-running actions, then the messages.
 *
 * Messages age from the moment they are received, whether or not anything shows
 * them yet: at most `MAX_MESSAGES` are shown at once, the next is shown when an
 * earlier one expires (or is dismissed), and one that expires while it waits is
 * not shown at all -- it is in the terminal view and the log either way.
 *
 * Free of the VS Code API, and on an injected clock, so that it is tested
 * outside the editor.
 */

export type Level = 'error' | 'warning' | 'info';

/** The process shown on top: what it is doing, to what, since when, and how far through its actions it is. */
export interface ProcessView {
    id: string;
    op: string;
    target: string;
    /** When it started, in milliseconds since the epoch. */
    start: number;
    /** Its actions still running, and every one it has started: the footer's `[ running / total ]`. */
    running: number;
    total: number;
    /** How far through, from 0 to 100, where that is known. */
    percent?: number;
}

/** One action shown under the process. */
export interface ActionView {
    id: string;
    op: string;
    target: string;
    start: number;
    percent?: number;
}

/** How far a running action of the daemon's has got: a percentage, and the count it is of where it said one. */
export interface ActionProgress {
    percent?: number;
    /** So many ('done') of so many ('of'): frames of a video drawn. */
    done?: number;
    of?: number;
}

/** One message shown, until it expires. */
export interface MessageView {
    id: string;
    level: Level;
    text: string;
    title?: string;
    details?: string[];
    /** When it was received, and when it expires: it ages from the first, whether shown or not. */
    received: number;
    expires: number;
}

/** What the presenters show. */
export interface ActivitySnapshot {
    process?: ProcessView;
    actions: ActionView[];
    messages: MessageView[];
}

/** How many actions are shown under the process: the longest-running ones. */
export const MAX_ACTIONS = 4;
/** How many messages are shown at once; the next waits for one to expire. */
export const MAX_MESSAGES = 3;
/** How long a message lives, in milliseconds, from the moment it is received. */
export const MESSAGE_TTL_MS = 10_000;

/** A structured event the daemon forwards ('partcad_utils.logging_remote_server.record_to_event'). */
export interface DaemonEvent {
    kind?: string;
    op?: string | null;
    package?: string | null;
    item?: string | null;
    levelno?: number;
    levelname?: string;
    message?: string;
    /** An 'action_progress''s: how far, from 0 to 1, and of what count where it is one. */
    progress?: number;
    done?: number;
    of?: number;
}

/** The levels of Python's `logging`, as the daemon sends them. */
const WARNING_LEVEL = 30;
const ERROR_LEVEL = 40;

/** What a message says beyond its words. */
export interface MessageOptions {
    title?: string;
    details?: string[];
}

/** A process or an action the extension runs itself, until it is ended. */
export interface WorkHandle {
    /** How far through it is, from 0 to 100. */
    progress(percent: number): void;
    end(): void;
}

/** The clock the model runs on: the real one in the editor, a hand-turned one in the tests. */
export interface Clock {
    now(): number;
    setTimeout(callback: () => void, ms: number): unknown;
    clearTimeout(handle: unknown): void;
}

const REAL_CLOCK: Clock = {
    now: () => Date.now(),
    setTimeout: (callback, ms) => setTimeout(callback, ms),
    clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
};

interface Work {
    id: string;
    op: string;
    target: string;
    start: number;
    percent?: number;
    done?: number;
    of?: number;
}

interface Process extends Work {
    running: number;
    total: number;
}

interface Message {
    id: string;
    level: Level;
    text: string;
    title?: string;
    details?: string[];
    received: number;
}

/** What a process or an action of the daemon is working on, as the CLI's footer writes it. */
export function targetOf(packageName: string | null | undefined, item: string | null | undefined): string {
    const pkg = packageName ?? '';
    return item === null || item === undefined ? pkg : `${pkg}:${item}`;
}

/** How the daemon's footer tells a running action apart ('logging_ansi_terminal.action_key'). */
function actionKey(op: string, packageName: string, item: string | null | undefined): string {
    return item === null || item === undefined ? `${op}-${packageName}` : `${op}-${packageName}:${item}`;
}

/** The level of a record of the daemon's, or none for one below WARNING. */
export function levelOf(levelno: number | undefined): Level | undefined {
    if (typeof levelno !== 'number') {
        return undefined;
    }
    if (levelno >= ERROR_LEVEL) {
        return 'error';
    }
    return levelno >= WARNING_LEVEL ? 'warning' : undefined;
}

export class Activity {
    /** The running processes, oldest first: the daemon's, which is one at most, and the extension's own. */
    private readonly processes: Process[] = [];
    /** The running actions, by id, in the order they started. */
    private readonly actions = new Map<string, Work>();
    /** The messages that have not expired, in the order they were received. */
    private messages: Message[] = [];
    private readonly listeners = new Set<() => void>();
    private lastId = 0;
    private expiry: unknown;

    constructor(private readonly clock: Clock = REAL_CLOCK) {}

    /** Be told whenever what the presenters show may have changed; the function returned stops it. */
    public onChange(listener: () => void): () => void {
        this.listeners.add(listener);
        return () => this.listeners.delete(listener);
    }

    /**
     * One structured event of the daemon's: a process or an action started or
     * ended, or a record -- a message when it is WARNING or worse.
     */
    public onDaemonEvent(event: DaemonEvent | null | undefined): void {
        if (!event || typeof event !== 'object') {
            return;
        }
        const op = event.op ?? '';
        const pkg = event.package ?? '';
        switch (event.kind) {
            case 'process_start': {
                // One at a time on the daemon: a start without the last one's end
                // means that end was lost, and the new one replaces it.
                this.removeProcess('daemon:process');
                this.processes.push({
                    id: 'daemon:process',
                    op,
                    target: targetOf(pkg, event.item),
                    start: this.clock.now(),
                    running: 0,
                    total: 0,
                });
                break;
            }
            case 'process_end':
                this.removeProcess('daemon:process');
                break;
            case 'action_start': {
                const id = `daemon:${actionKey(op, pkg, event.item)}`;
                this.actions.set(id, { id, op, target: targetOf(pkg, event.item), start: this.clock.now() });
                const process = this.daemonProcess();
                if (process !== undefined) {
                    process.running += 1;
                    process.total += 1;
                }
                break;
            }
            case 'action_progress': {
                // How far an action has got, and of what count, where it said one:
                // what "Save to ..." says while a video is drawn ('saveTo.ts').
                const action = this.actions.get(`daemon:${actionKey(op, pkg, event.item)}`);
                if (action === undefined || typeof event.progress !== 'number' || !Number.isFinite(event.progress)) {
                    return;
                }
                action.percent = Math.round(Math.min(1, Math.max(0, event.progress)) * 100);
                const counted =
                    Number.isInteger(event.done) && Number.isInteger(event.of) && event.of! > 0 && event.done! >= 0;
                action.done = counted ? Math.min(event.done!, event.of!) : undefined;
                action.of = counted ? event.of : undefined;
                break;
            }
            case 'action_end': {
                const id = `daemon:${actionKey(op, pkg, event.item)}`;
                if (this.actions.delete(id)) {
                    const process = this.daemonProcess();
                    if (process !== undefined && process.running > 0) {
                        process.running -= 1;
                    }
                }
                break;
            }
            case 'log': {
                const level = levelOf(event.levelno);
                if (level !== undefined && event.message) {
                    this.say(level, event.message);
                }
                return;
            }
            default:
                return;
        }
        this.changed();
    }

    /**
     * How far the daemon's running action 'op' on 'target' has got, or
     * undefined while none is running: for the one notification that says it
     * of its own request ("Save to ..." drawing a video).
     */
    public daemonAction(op: string, target: string): ActionProgress | undefined {
        for (const action of this.actions.values()) {
            if (action.id.startsWith('daemon:') && action.op === op && action.target === target) {
                return { percent: action.percent, done: action.done, of: action.of };
            }
        }
        return undefined;
    }

    /** The daemon went away, or this window moved to another: whatever it was doing is no longer known. */
    public resetDaemon(): void {
        this.removeProcess('daemon:process');
        for (const id of [...this.actions.keys()]) {
            if (id.startsWith('daemon:')) {
                this.actions.delete(id);
            }
        }
        this.changed();
    }

    /** A process of the extension's own, shown as the daemon's are, until it is ended. */
    public beginProcess(op: string, target: string): WorkHandle {
        const process: Process = {
            id: `local:${(this.lastId += 1)}`,
            op,
            target,
            start: this.clock.now(),
            running: 0,
            total: 0,
        };
        this.processes.push(process);
        this.changed();
        return {
            progress: (percent) => this.setPercent(process, percent),
            end: () => {
                this.removeProcess(process.id);
                this.changed();
            },
        };
    }

    /** An action of the extension's own, shown as the daemon's are, until it is ended. */
    public beginAction(op: string, target: string): WorkHandle {
        const action: Work = { id: `local:${(this.lastId += 1)}`, op, target, start: this.clock.now() };
        this.actions.set(action.id, action);
        this.changed();
        return {
            progress: (percent) => this.setPercent(action, percent),
            end: () => {
                if (this.actions.delete(action.id)) {
                    this.changed();
                }
            },
        };
    }

    /** Run `task` as an action of the extension's own: shown while it runs, whatever it comes to. */
    public async action<T>(
        op: string,
        target: string,
        task: (progress: (percent: number) => void) => Thenable<T> | T,
    ): Promise<T> {
        const handle = this.beginAction(op, target);
        try {
            return await task((percent) => handle.progress(percent));
        } finally {
            handle.end();
        }
    }

    /** Run `task` as a process of the extension's own. */
    public async process<T>(
        op: string,
        target: string,
        task: (progress: (percent: number) => void) => Thenable<T> | T,
    ): Promise<T> {
        const handle = this.beginProcess(op, target);
        try {
            return await task((percent) => handle.progress(percent));
        } finally {
            handle.end();
        }
    }

    /**
     * A reporter shaped like `vscode.Progress`, for work that says which stage it
     * is at ("downloading...", "extracting..."): each stage an action, the one
     * before ended. `end` ends the last.
     */
    public stages(target: string): { report(value: { message?: string }): void; end(): void } {
        let current: WorkHandle | undefined;
        return {
            report: ({ message }) => {
                if (!message) {
                    return;
                }
                current?.end();
                current = this.beginAction(message.replace(/\.{3}$|…$/, ''), target);
            },
            end: () => {
                current?.end();
                current = undefined;
            },
        };
    }

    public error(text: string, options: MessageOptions = {}): void {
        this.say('error', text, options);
    }

    public warning(text: string, options: MessageOptions = {}): void {
        this.say('warning', text, options);
    }

    /** Something said to the user on purpose that is neither: a file saved, text copied. */
    public info(text: string, options: MessageOptions = {}): void {
        this.say('info', text, options);
    }

    /**
     * A message, aging from now. The same message - level, title, words and
     * details - while it is still waiting or shown is said once: a warning
     * repeated by every object of a run would take every place and keep the rest
     * out. One reason given for two different things ("Could not open 'bracket'",
     * "Could not open 'cover'") is two messages.
     */
    public say(level: Level, text: string, options: MessageOptions = {}): void {
        this.prune();
        const same = (message: Message) =>
            message.level === level &&
            message.text === text &&
            message.title === options.title &&
            JSON.stringify(message.details ?? []) === JSON.stringify(options.details ?? []);
        if (this.messages.some(same)) {
            return;
        }
        this.messages.push({
            id: `message:${(this.lastId += 1)}`,
            level,
            text,
            title: options.title,
            details: options.details,
            received: this.clock.now(),
        });
        this.changed();
    }

    /** Take a message away before it expires: the next one waiting is shown in its place. */
    public dismiss(id: string): void {
        const before = this.messages.length;
        this.messages = this.messages.filter((message) => message.id !== id);
        if (this.messages.length !== before) {
            this.changed();
        }
    }

    /**
     * What the presenters show now. `levels` keeps only the messages of those
     * levels before the `MAX_MESSAGES` are chosen: what notifications let
     * through (`partcad.showNotifications`) is chosen among those, so that
     * messages it does not show cannot keep one it does out of the places.
     */
    public snapshot(levels?: readonly Level[]): ActivitySnapshot {
        this.prune();
        const [top, ...others] = this.processes;
        const process: ProcessView | undefined =
            top === undefined
                ? undefined
                : {
                      id: top.id,
                      op: top.op,
                      target: top.target,
                      start: top.start,
                      running: top.running,
                      total: top.total,
                      percent: top.percent ?? processPercent(top),
                  };
        // A second process -- the extension's beside the daemon's -- is shown
        // among the actions rather than not at all; then the longest-running.
        const work: Work[] = [...others, ...this.actions.values()];
        work.sort((a, b) => a.start - b.start);
        const actions = work
            .slice(0, MAX_ACTIONS)
            .map(({ id, op, target, start, percent }) => ({ id, op, target, start, percent }));
        const eligible = levels === undefined ? this.messages : this.messages.filter((m) => levels.includes(m.level));
        const messages = eligible.slice(0, MAX_MESSAGES).map((message) => ({
            ...message,
            expires: message.received + MESSAGE_TTL_MS,
        }));
        return { process, actions, messages };
    }

    private daemonProcess(): Process | undefined {
        return this.processes.find((process) => process.id === 'daemon:process');
    }

    private removeProcess(id: string): void {
        const at = this.processes.findIndex((process) => process.id === id);
        if (at >= 0) {
            this.processes.splice(at, 1);
        }
    }

    private setPercent(work: Work, percent: number): void {
        const clamped = Math.max(0, Math.min(100, Math.round(percent)));
        if (work.percent !== clamped) {
            work.percent = clamped;
            this.changed();
        }
    }

    /** Forget the messages that have expired; the timer set by 'scheduleExpiry' says so to the listeners. */
    private prune(): void {
        const now = this.clock.now();
        this.messages = this.messages.filter((message) => message.received + MESSAGE_TTL_MS > now);
    }

    private changed(): void {
        this.scheduleExpiry();
        for (const listener of [...this.listeners]) {
            try {
                listener();
            } catch {
                // A presenter that failed is not the model's to take down with it.
            }
        }
    }

    /** Wake when the oldest message expires, so that the next one is shown in its place. */
    private scheduleExpiry(): void {
        if (this.expiry !== undefined) {
            this.clock.clearTimeout(this.expiry);
            this.expiry = undefined;
        }
        const first = this.messages[0];
        if (first === undefined) {
            return;
        }
        const wait = Math.max(0, first.received + MESSAGE_TTL_MS - this.clock.now());
        this.expiry = this.clock.setTimeout(() => {
            this.expiry = undefined;
            this.prune();
            this.changed();
        }, wait + 1);
    }
}

/** How far a process is through the actions it has started: the footer's `[ running / total ]`, as a percentage. */
export function processPercent(process: { running: number; total: number }): number | undefined {
    if (process.total <= 0) {
        return undefined;
    }
    return Math.round(((process.total - process.running) / process.total) * 100);
}

/** What a process or an action is called on a banner or a notification: `[op] target`, or the op alone with no target. */
export function workLabel(work: { op: string; target: string }, bracketed: boolean): string {
    if (!work.target) {
        return work.op;
    }
    return bracketed ? `[${work.op}] ${work.target}` : `${work.op} ${work.target}`;
}

/** The model the extension's presenters read: one per window. */
export const activity = new Activity();
