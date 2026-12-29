/*
 * PartCAD, 2026
 *
 * Licensed under Apache License, Version 2.0.
 */

/**
 * The activity model (`activity.ts`) as notifications, for whoever cannot see
 * the Digital Thread.
 *
 * While the Digital Thread is on screen its banners say what PartCAD is doing,
 * and no notification says it as well. While it is not -- another editor in
 * front of it, or no panel at all -- the same is said here: a progress
 * notification for the process, one for each of the up to four longest-running
 * actions, each with how far through it is where that is known, and one for each
 * message shown. They are opened and closed as the model changes, and all closed
 * the moment the Digital Thread is on screen again, whose banners take over.
 *
 * Work is notified once it has run for `NOTIFY_AFTER_MS`: a run starts and ends
 * hundreds of actions a second, and a notification each would be a flicker in
 * the corner, not something to read.
 *
 * `partcad.showNotifications` says how much of it: `off` none, `onError` the
 * errors, `onWarning` the errors and the warnings, `always` (the default) all of
 * it. Work has no level, so only `always` notifies it.
 */

import * as vscode from 'vscode';

import { Activity, ActivitySnapshot, ActionView, MessageView, ProcessView, workLabel } from './activity';
import { stripAnsi } from './ansi';

/** How long a process or an action runs before it is notified, in milliseconds. */
export const NOTIFY_AFTER_MS = 1000;

/** How often what is notified is brought up to date: the seconds each has run, and what crossed `NOTIFY_AFTER_MS`. */
const TICK_MS = 1000;

/** One notification: what it says, how far through, and whether it is a message, whose bar stands full. */
export interface NoticeLine {
    id: string;
    text: string;
    percent?: number;
    message?: boolean;
}

/** How long something has run, as the footer of the terminal view says it. */
export function elapsed(start: number, now: number): string {
    return `${Math.max(0, Math.floor((now - start) / 1000))}s`;
}

/** What the process's notification says. */
export function processText(process: ProcessView, now: number): string {
    const through =
        process.percent !== undefined
            ? process.total > 0
                ? ` — ${process.percent}% (${process.total - process.running} of ${process.total} actions done)`
                : ` — ${process.percent}%`
            : '';
    return `${workLabel(process, false)}${through} · ${elapsed(process.start, now)}`;
}

/** What an action's notification says. */
export function actionText(action: ActionView, now: number): string {
    const through = action.percent !== undefined ? ` — ${action.percent}%` : '';
    return `${workLabel(action, true)}${through} · ${elapsed(action.start, now)}`;
}

const LEVEL_WORDS: Record<MessageView['level'], string> = { error: 'Error', warning: 'Warning', info: 'Info' };

/** What a message's notification says: its level, its title, its words and details, on one line. */
export function messageText(message: MessageView): string {
    const title = message.title ? `${message.title}: ` : '';
    const details = message.details && message.details.length > 0 ? ` (${message.details.join('; ')})` : '';
    // A notification is plain text: the colours and the weight a message's ANSI
    // codes give it are the banners' to draw, and here they would be noise.
    return stripAnsi(`${LEVEL_WORDS[message.level]}: ${title}${message.text}${details}`).replace(/\s*\n\s*/g, ' ');
}

/**
 * What `partcad.showNotifications` lets through: nothing, the errors, the errors
 * and the warnings, or everything - work, and what is said on purpose, included.
 */
export type NotificationsSetting = 'off' | 'onError' | 'onWarning' | 'always';

/** The levels each setting lets through as messages; work has none, and only 'always' lets it through. */
export const LEVELS_SHOWN: Record<NotificationsSetting, MessageView['level'][]> = {
    off: [],
    onError: ['error'],
    onWarning: ['error', 'warning'],
    always: ['error', 'warning', 'info'],
};

/** The setting as it is read: an unknown value is taken as the default, 'always'. */
export function notificationsSetting(value: unknown): NotificationsSetting {
    return value === 'off' || value === 'onError' || value === 'onWarning' ? value : 'always';
}

/**
 * What the notifications say for `snapshot` at `now`: the process, the actions,
 * the messages - work once it has run a while - as far as `setting` lets them.
 */
export function noticeLines(
    snapshot: ActivitySnapshot,
    now: number,
    setting: NotificationsSetting = 'always',
): NoticeLine[] {
    const lines: NoticeLine[] = [];
    if (setting === 'always') {
        const process = snapshot.process;
        if (process !== undefined && now - process.start >= NOTIFY_AFTER_MS) {
            lines.push({ id: process.id, text: processText(process, now), percent: process.percent });
        }
        for (const action of snapshot.actions) {
            if (now - action.start >= NOTIFY_AFTER_MS) {
                lines.push({ id: action.id, text: actionText(action, now), percent: action.percent });
            }
        }
    }
    for (const message of snapshot.messages) {
        if (LEVELS_SHOWN[setting].includes(message.level)) {
            lines.push({ id: message.id, text: messageText(message), message: true });
        }
    }
    return lines;
}

/** A notification that is up: its words and its bar brought up to date, or closed. */
export interface Toast {
    update(line: NoticeLine): void;
    close(): void;
}

/** A progress notification saying `line`, until it is closed. */
function progressToast(first: NoticeLine): Toast {
    let report: ((value: { message?: string; increment?: number }) => void) | undefined;
    let finish: (() => void) | undefined;
    let closed = false;
    let shown = 0;
    let latest = first;
    const apply = () => {
        if (report === undefined) {
            return;
        }
        // The bar only goes forward: a process whose total grows says the
        // lower percentage in its words, and keeps the bar where it was.
        const target = latest.message ? 100 : (latest.percent ?? 0);
        const increment = target > shown ? target - shown : undefined;
        shown = Math.max(shown, target);
        report({ message: latest.text, ...(increment !== undefined ? { increment } : {}) });
    };
    void vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: 'PartCAD' },
        (progress) => {
            report = (value) => progress.report(value);
            apply();
            return new Promise<void>((resolve) => {
                finish = resolve;
                if (closed) {
                    resolve();
                }
            });
        },
    );
    return {
        update: (line) => {
            const changed = line.text !== latest.text || line.percent !== latest.percent;
            latest = line;
            if (changed) {
                apply();
            }
        },
        close: () => {
            closed = true;
            finish?.();
        },
    };
}

export class ActivityNotifications implements vscode.Disposable {
    private readonly open = new Map<string, Toast>();
    private ticker: ReturnType<typeof setInterval> | undefined;
    private readonly stop: () => void;

    /** `threadVisible` says whether the Digital Thread is on screen, whose banners say all this instead. */
    /**
     * `threadVisible` says whether the Digital Thread is on screen, whose banners
     * say all this instead; `setting` is `partcad.showNotifications`, which the
     * banners do not heed - they are the panel's own, and not notifications.
     */
    constructor(
        private readonly activity: Activity,
        private readonly threadVisible: () => boolean,
        private readonly openToast: (line: NoticeLine) => Toast = progressToast,
        private readonly now: () => number = Date.now,
        private readonly setting: () => NotificationsSetting = () =>
            notificationsSetting(vscode.workspace.getConfiguration('partcad').get('showNotifications')),
    ) {
        const stopActivity = activity.onChange(() => this.refresh());
        const watching = vscode.workspace.onDidChangeConfiguration((event) => {
            if (event.affectsConfiguration('partcad.showNotifications')) {
                this.refresh();
            }
        });
        this.stop = () => {
            stopActivity();
            watching.dispose();
        };
        // What was said before there was anybody to say it: a backend that
        // failed to start while the extension was activating.
        this.refresh();
    }

    /** Bring the notifications in step with the model and with whether the Digital Thread is on screen. */
    public refresh(): void {
        const setting = this.setting();
        // The messages the setting lets through, chosen before the places are:
        // three infos must not keep an error out of an `onError` window.
        const snapshot = this.activity.snapshot(LEVELS_SHOWN[setting]);
        const lines = this.threadVisible() ? [] : noticeLines(snapshot, this.now(), setting);
        const wanted = new Set(lines.map((line) => line.id));
        for (const [id, toast] of this.open) {
            if (!wanted.has(id)) {
                toast.close();
                this.open.delete(id);
            }
        }
        for (const line of lines) {
            const toast = this.open.get(line.id);
            if (toast !== undefined) {
                toast.update(line);
            } else {
                this.open.set(line.id, this.openToast(line));
            }
        }
        // Ticking while there is work the Digital Thread does not show: the
        // seconds move, and work crosses NOTIFY_AFTER_MS without any event.
        const working = snapshot.process !== undefined || snapshot.actions.length > 0;
        if (working && !this.threadVisible() && setting === 'always') {
            this.ticker ??= setInterval(() => this.refresh(), TICK_MS);
        } else if (this.ticker !== undefined) {
            clearInterval(this.ticker);
            this.ticker = undefined;
        }
    }

    public dispose(): void {
        this.stop();
        if (this.ticker !== undefined) {
            clearInterval(this.ticker);
            this.ticker = undefined;
        }
        for (const toast of this.open.values()) {
            toast.close();
        }
        this.open.clear();
    }
}
