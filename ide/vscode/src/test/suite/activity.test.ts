//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What PartCAD is doing, and what went wrong: one model, in the logging layer's
// own terms, and the notifications that say it while the Digital Thread does not.
//
// The model reads the daemon's structured events - process and action markers,
// and records - and takes the extension's own work and messages. What it gives
// the presenters is the process on top, the four longest-running actions, and at
// most three messages, each aging from the moment it was received.
//

import * as assert from 'assert';

import { Activity, Clock, MAX_ACTIONS, MAX_MESSAGES, MESSAGE_TTL_MS, processPercent } from '../../common/activity';
import {
    ActivityNotifications,
    NOTIFY_AFTER_MS,
    NoticeLine,
    NotificationsSetting,
    Toast,
    noticeLines,
    notificationsSetting,
} from '../../common/activityNotifications';

/** A clock turned by hand: timers run as it passes their time. */
class HandClock implements Clock {
    public time = 1_000_000;
    private timers: { at: number; callback: () => void; id: number }[] = [];
    private lastId = 0;

    public now(): number {
        return this.time;
    }

    public setTimeout(callback: () => void, ms: number): unknown {
        const id = (this.lastId += 1);
        this.timers.push({ at: this.time + ms, callback, id });
        return id;
    }

    public clearTimeout(handle: unknown): void {
        this.timers = this.timers.filter((timer) => timer.id !== handle);
    }

    /** Move on by `ms`, running every timer that comes due on the way, in order. */
    public advance(ms: number): void {
        const end = this.time + ms;
        for (;;) {
            this.timers.sort((a, b) => a.at - b.at);
            const next = this.timers[0];
            if (next === undefined || next.at > end) {
                break;
            }
            this.timers.shift();
            this.time = next.at;
            next.callback();
        }
        this.time = end;
    }
}

const daemon = (kind: string, op: string, item?: string) => ({ kind, op, package: '//pkg', item: item ?? null });
const record = (levelno: number, message: string) => ({ kind: 'log', levelno, levelname: '', message });

suite('What PartCAD is doing: the activity model', () => {
    test("the daemon's process counts its actions, and the longest-running ones are shown under it", () => {
        const clock = new HandClock();
        const activity = new Activity(clock);
        activity.onDaemonEvent(daemon('process_start', 'Inspect', 'bracket'));
        for (const item of ['a', 'b', 'c', 'd', 'e']) {
            clock.advance(100);
            activity.onDaemonEvent(daemon('action_start', 'Render', item));
        }
        activity.onDaemonEvent(daemon('action_end', 'Render', 'b'));

        const shown = activity.snapshot();
        assert.strictEqual(shown.process?.op, 'Inspect');
        assert.strictEqual(shown.process?.target, '//pkg:bracket');
        assert.deepStrictEqual([shown.process?.running, shown.process?.total, shown.process?.percent], [4, 5, 20]);
        // Oldest first, and no more than four.
        assert.strictEqual(shown.actions.length, MAX_ACTIONS);
        assert.deepStrictEqual(
            shown.actions.map((action) => action.target),
            ['//pkg:a', '//pkg:c', '//pkg:d', '//pkg:e'],
        );

        activity.onDaemonEvent(daemon('process_end', 'Inspect', 'bracket'));
        assert.strictEqual(activity.snapshot().process, undefined);
        activity.resetDaemon();
        assert.deepStrictEqual(activity.snapshot().actions, []);
    });

    test("the extension's own work is shown as the daemon's is, with how far through it is", async () => {
        const clock = new HandClock();
        const activity = new Activity(clock);
        const load = activity.beginAction('Load', '//pkg:bracket');
        load.progress(45.4);
        assert.deepStrictEqual(
            activity.snapshot().actions.map(({ op, percent }) => [op, percent]),
            [['Load', 45]],
        );
        load.end();

        const done = await activity.process('Download', 'PartCAD', (progress) => {
            progress(30);
            const stages = activity.stages('PartCAD');
            stages.report({ message: 'downloading partcad.tar.gz...' });
            stages.report({ message: 'extracting...' });
            const shown = activity.snapshot();
            assert.deepStrictEqual([shown.process?.op, shown.process?.percent], ['Download', 30]);
            assert.deepStrictEqual(
                shown.actions.map((action) => action.op),
                ['extracting'],
            );
            stages.end();
            return 'done';
        });
        assert.strictEqual(done, 'done');
        assert.deepStrictEqual(activity.snapshot(), { process: undefined, actions: [], messages: [] });
    });

    test('every warning and error the daemon logs is a message; what is below is not', () => {
        const activity = new Activity(new HandClock());
        activity.onDaemonEvent(record(10, 'debug'));
        activity.onDaemonEvent(record(20, 'DONE: Inspect: //pkg: 1.00s'));
        activity.onDaemonEvent(record(30, 'deprecated key'));
        activity.onDaemonEvent(record(40, 'failed to render'));
        activity.onDaemonEvent(record(50, 'critical'));
        assert.deepStrictEqual(
            activity.snapshot().messages.map(({ level, text }) => [level, text]),
            [
                ['warning', 'deprecated key'],
                ['error', 'failed to render'],
                ['error', 'critical'],
            ],
        );
    });

    test('at most three messages at once, each aging from when it was received; the next waits its turn', () => {
        const clock = new HandClock();
        const activity = new Activity(clock);
        let told = 0;
        activity.onChange(() => (told += 1));
        for (const text of ['one', 'two', 'three', 'four', 'five']) {
            activity.error(text);
            clock.advance(1000);
        }
        // The same words again, while they wait or are shown, are said once.
        activity.error('two');
        const texts = () => activity.snapshot().messages.map((message) => message.text);
        assert.strictEqual(MAX_MESSAGES, 3);
        assert.deepStrictEqual(texts(), ['one', 'two', 'three']);
        assert.strictEqual(activity.snapshot().messages[0].expires, 1_000_000 + MESSAGE_TTL_MS);

        // 'one' expires: 'four' is shown, having aged while it waited.
        const before = told;
        clock.advance(MESSAGE_TTL_MS - 5000 + 1);
        assert.ok(told > before, 'the presenters are told when a message expires');
        assert.deepStrictEqual(texts(), ['two', 'three', 'four']);

        // Dismissed, it makes room at once.
        activity.dismiss(activity.snapshot().messages[0].id);
        assert.deepStrictEqual(texts(), ['three', 'four', 'five']);

        // Long enough, and every one has expired, shown or not.
        clock.advance(MESSAGE_TTL_MS);
        assert.deepStrictEqual(texts(), []);
    });

    test('the same message twice is said once; one reason for two things is two messages', () => {
        const activity = new Activity(new HandClock());
        activity.error('pc is too old to say', { title: "Could not open 'bracket'" });
        activity.error('pc is too old to say', { title: "Could not open 'bracket'" });
        activity.error('pc is too old to say', { title: "Could not open 'cover'" });
        activity.error('pc is too old to say', { title: "Could not open 'cover'", details: ['tried FreeCAD'] });
        assert.deepStrictEqual(
            activity.snapshot().messages.map(({ title, details }) => [title, details]),
            [
                ["Could not open 'bracket'", undefined],
                ["Could not open 'cover'", undefined],
                ["Could not open 'cover'", ['tried FreeCAD']],
            ],
        );
    });

    test('a process is as far through as the actions it started that have ended', () => {
        assert.strictEqual(processPercent({ running: 0, total: 0 }), undefined);
        assert.strictEqual(processPercent({ running: 1, total: 4 }), 75);
        assert.strictEqual(processPercent({ running: 0, total: 3 }), 100);
    });
});

suite('What PartCAD is doing: the notifications, while the Digital Thread is off screen', () => {
    /** Every notification opened, with what it said in turn, and whether it is closed. */
    function toasts(): { opened: { lines: NoticeLine[]; closed: boolean }[]; open: (line: NoticeLine) => Toast } {
        const opened: { lines: NoticeLine[]; closed: boolean }[] = [];
        return {
            opened,
            open: (line) => {
                const toast = { lines: [line], closed: false };
                opened.push(toast);
                return { update: (next) => toast.lines.push(next), close: () => (toast.closed = true) };
            },
        };
    }

    test('the process, each action and each message, work once it has run a while', () => {
        const clock = new HandClock();
        const activity = new Activity(clock);
        activity.onDaemonEvent(daemon('process_start', 'Inspect', 'bracket'));
        activity.onDaemonEvent(daemon('action_start', 'Render', 'bracket'));
        activity.warning('deprecated key', { title: 'In //pkg' });
        assert.deepStrictEqual(
            noticeLines(activity.snapshot(), clock.now()).map((line) => line.text),
            ['Warning: In //pkg: deprecated key'],
        );

        clock.advance(NOTIFY_AFTER_MS + 2000);
        activity.onDaemonEvent(daemon('action_start', 'Tessellate', 'bracket'));
        assert.deepStrictEqual(
            noticeLines(activity.snapshot(), clock.now()).map((line) => line.text),
            [
                'Inspect //pkg:bracket — 0% (0 of 2 actions done) · 3s',
                '[Render] //pkg:bracket · 3s',
                'Warning: In //pkg: deprecated key',
            ],
        );
    });

    test('a notification is plain text: a message is said without its ANSI codes', () => {
        const clock = new HandClock();
        const activity = new Activity(clock);
        activity.error('\x1b[1;31mdiverged\x1b[0m after 12 steps', {
            title: '\x1b[1mElmer\x1b[22m failed',
            details: ['\x1b[2mstep 3\x1b[0m'],
        });
        assert.deepStrictEqual(
            noticeLines(activity.snapshot(), clock.now()).map((line) => line.text),
            ['Error: Elmer failed: diverged after 12 steps (step 3)'],
        );
    });

    test('partcad.showNotifications says how much is notified: work only with "always"', () => {
        const clock = new HandClock();
        const activity = new Activity(clock);
        activity.onDaemonEvent(daemon('process_start', 'Inspect', 'bracket'));
        activity.info('Saved /work/bracket.svg');
        activity.warning('deprecated key');
        activity.error('failed to render');
        clock.advance(NOTIFY_AFTER_MS);
        const said = (setting: NotificationsSetting) =>
            noticeLines(activity.snapshot(), clock.now(), setting).map((line) => line.text.split(':')[0]);
        assert.deepStrictEqual(said('off'), []);
        assert.deepStrictEqual(said('onError'), ['Error']);
        assert.deepStrictEqual(said('onWarning'), ['Warning', 'Error']);
        assert.deepStrictEqual(said('always'), ['Inspect //pkg', 'Info', 'Warning', 'Error']);
        assert.strictEqual(notificationsSetting('nonsense'), 'always');
        assert.strictEqual(notificationsSetting('onWarning'), 'onWarning');
    });

    test('what the setting lets through is chosen before the places: infos cannot keep an error out', () => {
        const activity = new Activity(new HandClock());
        for (const text of ['saved', 'copied', 'declared']) {
            activity.info(text);
        }
        activity.error('failed to render');
        const { opened, open } = toasts();
        const notifications = new ActivityNotifications(
            activity,
            () => false,
            open,
            () => 0,
            () => 'onError',
        );
        try {
            assert.deepStrictEqual(
                opened.map((toast) => toast.lines[0].text),
                ['Error: failed to render'],
            );
            // The banners choose among all of them, as ever.
            assert.deepStrictEqual(
                activity.snapshot().messages.map((message) => message.text),
                ['saved', 'copied', 'declared'],
            );
        } finally {
            notifications.dispose();
        }
    });

    test('notifications follow the model while the Digital Thread is off screen, and close when it is on', () => {
        const clock = new HandClock();
        const activity = new Activity(clock);
        let visible = false;
        const { opened, open } = toasts();
        const notifications = new ActivityNotifications(
            activity,
            () => visible,
            open,
            () => clock.now(),
            () => 'always',
        );
        try {
            activity.error('PartCAD is not connected.');
            assert.deepStrictEqual(
                opened.map((toast) => [toast.lines[0].text, toast.lines[0].message, toast.closed]),
                [['Error: PartCAD is not connected.', true, false]],
            );

            const load = activity.beginAction('Load', '//pkg:bracket');
            clock.advance(NOTIFY_AFTER_MS);
            load.progress(40);
            assert.strictEqual(opened.length, 2);
            assert.deepStrictEqual(
                [opened[1].lines[0].text, opened[1].lines[0].percent],
                ['[Load] //pkg:bracket — 40% · 1s', 40],
            );

            // The Digital Thread on screen: its banners say it, and nothing here does.
            visible = true;
            notifications.refresh();
            assert.deepStrictEqual(
                opened.map((toast) => toast.closed),
                [true, true],
            );

            // Off screen again, with the load still going: notified afresh.
            visible = false;
            notifications.refresh();
            assert.strictEqual(opened.length, 4);
            // The action before the message, as the banners have them.
            assert.match(opened[2].lines[0].text, /^\[Load\]/);
            load.end();
            assert.deepStrictEqual(
                opened.slice(2).map((toast) => toast.closed),
                [true, false],
            );
        } finally {
            notifications.dispose();
        }
    });
});
