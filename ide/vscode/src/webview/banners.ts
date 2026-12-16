//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What PartCAD is doing, and what went wrong: banners in the middle of the panel.
//
// The extension keeps one model of it, in the terms of PartCAD's logging layer
// ('src/common/activity.ts'): the process - one at a time, never nested - and
// the actions running inside it, from the daemon and from the extension itself,
// and every warning and error. While this panel is on screen it shows that model
// here, and nothing else in the editor says it; while it is not, notifications
// do instead. So this is a renderer of what the host sends, and nothing more:
//
//   * the process on top, with how far it is through the actions it started
//     and how long it has run - the first line of the terminal view's footer;
//   * under it the up to four longest-running actions, each with how long it has
//     run, and how far through where that is known (a model read into the 3D view);
//   * under those the messages, at most three at once: errors and warnings, and
//     what is said to the user on purpose. They are not modal: each ages from the
//     moment it was received and goes when it expires, and '×' takes it away at
//     once; the host shows the next one waiting in its place.
//
// The banners are drawn again as the host sends the model, and the seconds tick
// here in between. A banner already up is kept, so its icon goes on turning.
//
// A pane that waits for its answer still puts a 'working' line where the answer
// will go ('working' in 'dom.ts'): never drawn, it is there for what reads the
// pane - a test, 'pc ide state', the IDE's end-to-end probe. What the user is
// shown of the wait is the daemon's process and actions, above.
//
// Free of three.js, and driven through the few DOM members it uses, so that it is
// tested outside a browser.
//

/** The id of the element the banners are drawn into (see 'PartcadViewer.html'). */
export const BANNER_LAYER_ID = 'activity-banners';

/** The class of a line saying that a pane waits for its answer: never drawn (see above). */
export const WORKING_CLASS = 'working';

/** A message's level: the logging layer's own. */
export type Level = 'error' | 'warning' | 'info';

/** A message a tab says: an action taken in the panel that failed, or was refused, at the level of the logging layer. */
export interface LogMessage {
    level: Level;
    text: string;
    /** A few words above it: what was not done ("The settings were not saved"). */
    title?: string;
    /** Lines under it: the checks that failed, say. */
    details?: string[];
}

/** The model as the host sends it ('ActivitySnapshot' in 'src/common/activity.ts'). */
export interface BannerSnapshot {
    process?: {
        id: string;
        op: string;
        target: string;
        start: number;
        running: number;
        total: number;
        percent?: number;
    };
    actions: { id: string; op: string; target: string; start: number; percent?: number }[];
    messages: (LogMessage & { id: string; expires: number })[];
}

/** Where 'reportMessage' sends a message: to the host, which puts it in the model; or a test's recorder. */
export type MessageSink = (message: LogMessage) => void;

let messageSink: MessageSink | undefined;

/**
 * Say that an action taken in the panel failed or was refused. It goes into the
 * extension's one model, and is shown here or in a notification as the model's
 * messages are. Where nothing has said where messages go - a test that does not
 * ask - it is dropped.
 */
export function reportMessage(message: LogMessage): void {
    messageSink?.(message);
}

/** Send messages to 'sink' from now on (undefined drops them); the sink that was in place is returned. */
export function setMessageSink(sink: MessageSink | undefined): MessageSink | undefined {
    const before = messageSink;
    messageSink = sink;
    return before;
}

/**
 * The codicons the banners are drawn with, from '@vscode/codicons' ('src/icons/',
 * CC BY 4.0): 'loading', turned as '$(loading~spin)' is, and 'error', 'warning'
 * and 'info'. Inlined as paths because the panel loads nothing it does not
 * carry, and a font would need a 'font-src' and a file in the package.
 */
export const LOADING_ICON =
    'M13.5 8.5C13.224 8.5 13 8.276 13 8C13 5.243 10.757 3 8 3C5.243 3 3 5.243 3 8C3 8.276 2.776 8.5 2.5 8.5' +
    'C2.224 8.5 2 8.276 2 8C2 4.691 4.691 2 8 2C11.309 2 14 4.691 14 8C14 8.276 13.776 8.5 13.5 8.5Z';

export const ERROR_ICON =
    'M8 1C4.14 1 1 4.14 1 8C1 11.86 4.14 15 8 15C11.86 15 15 11.86 15 8C15 4.14 11.86 1 8 1ZM8 14C4.691 14 2 11.309 ' +
    '2 8C2 4.691 4.691 2 8 2C11.309 2 14 4.691 14 8C14 11.309 11.309 14 8 14ZM10.854 5.854L8.708 8L10.854 10.146C11.049 ' +
    '10.341 11.049 10.658 10.854 10.853C10.756 10.951 10.628 10.999 10.5 10.999C10.372 10.999 10.244 10.95 10.146 ' +
    '10.853L8 8.707L5.854 10.853C5.756 10.951 5.628 10.999 5.5 10.999C5.372 10.999 5.244 10.95 5.146 10.853C4.951 ' +
    '10.658 4.951 10.341 5.146 10.146L7.292 8L5.146 5.854C4.951 5.659 4.951 5.342 5.146 5.147C5.341 4.952 5.658 4.952 ' +
    '5.853 5.147L7.999 7.293L10.145 5.147C10.34 4.952 10.657 4.952 10.852 5.147C11.047 5.342 11.047 5.659 10.852 ' +
    '5.854H10.854Z';

export const WARNING_ICON =
    'M14.831 11.965L9.206 1.714C8.965 1.274 8.503 1 8 1C7.497 1 7.035 1.274 6.794 1.714L1.169 11.965C1.059 12.167 1 ' +
    '12.395 1 12.625C1 13.383 1.617 14 2.375 14H13.625C14.383 14 15 13.383 15 12.625C15 12.395 14.941 12.167 14.831 ' +
    '11.965ZM13.625 13H2.375C2.168 13 2 12.832 2 12.625C2 12.561 2.016 12.5 2.046 12.445L7.671 2.195C7.736 2.075 ' +
    '7.863 2 8 2C8.137 2 8.264 2.075 8.329 2.195L13.954 12.445C13.984 12.501 14 12.561 14 12.625C14 12.832 13.832 13 ' +
    '13.625 13ZM8.75 11.25C8.75 11.664 8.414 12 8 12C7.586 12 7.25 11.664 7.25 11.25C7.25 10.836 7.586 10.5 8 ' +
    '10.5C8.414 10.5 8.75 10.836 8.75 11.25ZM7.5 9V5.5C7.5 5.224 7.724 5 8 5C8.276 5 8.5 5.224 8.5 5.5V9C8.5 9.276 ' +
    '8.276 9.5 8 9.5C7.724 9.5 7.5 9.276 7.5 9Z';

export const INFO_ICON =
    'M8.49902 7.49998C8.49902 7.22384 8.27517 6.99998 7.99902 6.99998C7.72288 6.99998 7.49902 7.22384 7.49902 ' +
    '7.49998V10.5C7.49902 10.7761 7.72288 11 7.99902 11C8.27517 11 8.49902 10.7761 8.49902 10.5V7.49998ZM8.74807 ' +
    '5.50001C8.74807 5.91369 8.41271 6.24905 7.99903 6.24905C7.58535 6.24905 7.25 5.91369 7.25 5.50001C7.25 5.08633 ' +
    '7.58535 4.75098 7.99903 4.75098C8.41271 4.75098 8.74807 5.08633 8.74807 5.50001ZM8 1C4.13401 1 1 4.13401 1 8C1 ' +
    '11.866 4.13401 15 8 15C11.866 15 15 11.866 15 8C15 4.13401 11.866 1 8 1ZM2 8C2 4.68629 4.68629 2 8 2C11.3137 2 ' +
    '14 4.68629 14 8C14 11.3137 11.3137 14 8 14C4.68629 14 2 11.3137 2 8Z';

const LEVEL_ICONS: Record<Level, string> = { error: ERROR_ICON, warning: WARNING_ICON, info: INFO_ICON };

const SVG = 'http://www.w3.org/2000/svg';

/** What a process or an action is called: `[op] target` as the terminal view's footer says an action, or the op alone. */
export function workLabel(work: { op: string; target: string }, bracketed: boolean): string {
    if (!work.target) {
        return work.op;
    }
    return bracketed ? `[${work.op}] ${work.target}` : `${work.op} ${work.target}`;
}

/** How long something has run, as the terminal view's footer says it. */
export function elapsed(start: number, now: number): string {
    return `${Math.max(0, Math.floor((now - start) / 1000))}s`;
}

/** What a process's banner says after its name: how far through its actions, and how long it has run. */
export function processMeta(process: NonNullable<BannerSnapshot['process']>, now: number): string {
    const through =
        process.percent !== undefined
            ? process.total > 0
                ? `${process.percent}% (${process.total - process.running} of ${process.total}) · `
                : `${process.percent}% · `
            : '';
    return `${through}${elapsed(process.start, now)}`;
}

/** What an action's banner says after its name. */
export function actionMeta(action: BannerSnapshot['actions'][number], now: number): string {
    return `${action.percent !== undefined ? `${action.percent}% · ` : ''}${elapsed(action.start, now)}`;
}

/** One banner up, and how to bring what it says up to date. */
interface Drawn {
    element: HTMLElement;
    refresh(now: number): void;
}

/**
 * The banners: drawn again from each snapshot the host sends, in its order -
 * the process, the actions, the messages - keeping each banner already up.
 */
export class ActivityBanners {
    private readonly drawn = new Map<string, Drawn>();
    private snapshot: BannerSnapshot = { actions: [], messages: [] };
    private ticker: ReturnType<typeof setInterval> | undefined;

    /** 'onDismiss' is told the id of a message whose '×' was pressed. */
    constructor(
        private readonly layer: HTMLElement,
        private readonly onDismiss: (id: string) => void,
        private readonly now: () => number = () => Date.now(),
    ) {}

    /** Show what the host sent. */
    public show(snapshot: BannerSnapshot): void {
        this.snapshot = snapshot;
        const items: { id: string; make: () => Drawn }[] = [];
        if (snapshot.process !== undefined) {
            const process = snapshot.process;
            items.push({
                id: process.id,
                make: () => this.work('process', workLabel(process, false), () => this.processOf(process.id)),
            });
        }
        for (const action of snapshot.actions) {
            items.push({
                id: action.id,
                make: () => this.work('action', workLabel(action, true), () => this.actionOf(action.id)),
            });
        }
        for (const message of snapshot.messages) {
            items.push({ id: message.id, make: () => this.message(message) });
        }
        const wanted = new Set(items.map((item) => item.id));
        for (const [id, drawn] of this.drawn) {
            if (!wanted.has(id)) {
                drawn.element.remove();
                this.drawn.delete(id);
            }
        }
        const now = this.now();
        let next = this.layer.firstElementChild;
        for (const item of items) {
            let drawn = this.drawn.get(item.id);
            if (drawn === undefined) {
                drawn = item.make();
                this.drawn.set(item.id, drawn);
            }
            drawn.refresh(now);
            if (drawn.element === next) {
                next = next.nextElementSibling;
                continue;
            }
            this.layer.insertBefore(drawn.element, next);
        }
        const working = snapshot.process !== undefined || snapshot.actions.length > 0;
        if (working) {
            this.ticker ??= setInterval(() => this.tick(), 1000);
        } else if (this.ticker !== undefined) {
            clearInterval(this.ticker);
            this.ticker = undefined;
        }
    }

    /** The seconds move between snapshots. */
    private tick(): void {
        const now = this.now();
        for (const drawn of this.drawn.values()) {
            drawn.refresh(now);
        }
    }

    private processOf(id: string): NonNullable<BannerSnapshot['process']> | undefined {
        return this.snapshot.process?.id === id ? this.snapshot.process : undefined;
    }

    private actionOf(id: string): BannerSnapshot['actions'][number] | undefined {
        return this.snapshot.actions.find((action) => action.id === id);
    }

    /** A banner for the process or an action: the turning icon, what it is, and how far and how long. */
    private work(kind: 'process' | 'action', label: string, current: () => unknown): Drawn {
        const element = document.createElement('div');
        element.className = `activity-banner ${kind}`;
        const text = document.createElement('span');
        text.className = 'activity-banner-text';
        text.textContent = label;
        const meta = document.createElement('span');
        meta.className = 'activity-banner-meta';
        element.append(icon(LOADING_ICON, 'activity-banner-icon spinning'), text, meta);
        return {
            element,
            refresh: (now) => {
                const item = current();
                if (item === undefined) {
                    return;
                }
                const said =
                    kind === 'process'
                        ? processMeta(item as NonNullable<BannerSnapshot['process']>, now)
                        : actionMeta(item as BannerSnapshot['actions'][number], now);
                if (meta.textContent !== said) {
                    meta.textContent = said;
                }
            },
        };
    }

    /** A banner for a message: the icon of its level, what it says, and '×'. */
    private message(message: BannerSnapshot['messages'][number]): Drawn {
        const element = document.createElement('div');
        element.className = `activity-banner message ${message.level}`;
        element.setAttribute('role', message.level === 'error' ? 'alert' : 'status');
        const body = document.createElement('div');
        body.className = 'activity-banner-body';
        if (message.title) {
            const title = document.createElement('div');
            title.className = 'activity-banner-title';
            title.textContent = message.title;
            body.appendChild(title);
        }
        const text = document.createElement('div');
        text.className = 'activity-banner-text';
        text.textContent = message.text;
        body.appendChild(text);
        if (message.details !== undefined && message.details.length > 0) {
            const list = document.createElement('ul');
            list.className = 'activity-banner-details';
            for (const detail of message.details) {
                const item = document.createElement('li');
                item.textContent = detail;
                list.appendChild(item);
            }
            body.appendChild(list);
        }
        const close = document.createElement('button');
        close.className = 'activity-banner-close';
        close.type = 'button';
        close.title = 'Dismiss';
        close.setAttribute('aria-label', 'Dismiss');
        close.textContent = '×';
        close.addEventListener('click', () => this.onDismiss(message.id));
        element.append(icon(LEVEL_ICONS[message.level], 'activity-banner-icon'), body, close);
        return { element, refresh: () => undefined };
    }
}

/** A codicon, drawn from its path. */
function icon(path: string, className: string): Element {
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('class', className);
    svg.setAttribute('viewBox', '0 0 16 16');
    svg.setAttribute('aria-hidden', 'true');
    const shape = document.createElementNS(SVG, 'path');
    shape.setAttribute('d', path);
    svg.appendChild(shape);
    return svg;
}
