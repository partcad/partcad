//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// When a lost WebGL context is taken to be gone for good ('contextLoss.ts'). That a
// pane then draws on without it is checked in a browser ('tests/ide').
//

import * as assert from 'assert';

import { AGAIN_MS, Clock, ContextWatch, RESTORE_MS } from '../../webview/contextLoss';

/** Time that passes when it is told to. */
class FakeClock implements Clock {
    private time = 0;
    private waiting: { at: number; callback: () => void }[] = [];

    public now(): number {
        return this.time;
    }

    public after(ms: number, callback: () => void): () => void {
        const entry = { at: this.time + ms, callback };
        this.waiting.push(entry);
        return () => {
            this.waiting = this.waiting.filter((other) => other !== entry);
        };
    }

    public pass(ms: number): void {
        this.time += ms;
        const due = this.waiting.filter((entry) => entry.at <= this.time);
        this.waiting = this.waiting.filter((entry) => entry.at > this.time);
        due.forEach((entry) => entry.callback());
    }
}

suite('A WebGL context that is lost', () => {
    let clock: FakeClock;
    let gone: string[];
    let watch: ContextWatch;

    setup(() => {
        clock = new FakeClock();
        gone = [];
        watch = new ContextWatch((reason) => gone.push(reason), clock);
    });

    test('is gone once it was not given back in time, and that is said once', () => {
        watch.lost('crashed');
        clock.pass(RESTORE_MS - 1);
        assert.deepStrictEqual(gone, []);
        clock.pass(1);
        assert.deepStrictEqual(gone, ['crashed']);
        watch.lost('crashed');
        clock.pass(RESTORE_MS);
        assert.deepStrictEqual(gone, ['crashed']);
    });

    test('is not gone when it is given back in time', () => {
        watch.lost('asleep');
        clock.pass(RESTORE_MS / 2);
        watch.restored();
        clock.pass(RESTORE_MS * 2);
        assert.deepStrictEqual(gone, []);
    });

    test('is gone at once when it is lost again soon after it was given back', () => {
        watch.lost('crashed');
        clock.pass(RESTORE_MS - 1);
        watch.restored();
        clock.pass(AGAIN_MS - 1);
        watch.lost('crashed again');
        assert.deepStrictEqual(gone, ['crashed again']);
    });

    test('is waited for again when it was given back a while ago', () => {
        watch.lost('asleep');
        watch.restored();
        clock.pass(AGAIN_MS);
        watch.lost('asleep again');
        assert.deepStrictEqual(gone, []);
        watch.restored();
        clock.pass(RESTORE_MS);
        assert.deepStrictEqual(gone, []);
    });

    test('said twice of one loss is one loss: a shader that did not link, and then the context it was linked in', () => {
        watch.lost('a shader');
        watch.lost('the context');
        assert.deepStrictEqual(gone, []);
        clock.pass(RESTORE_MS);
        assert.deepStrictEqual(gone, ['the context']);
    });

    test('is not reported once the pane is done with it', () => {
        watch.lost('crashed');
        watch.dispose();
        clock.pass(RESTORE_MS);
        watch.lost('crashed');
        clock.pass(RESTORE_MS);
        assert.deepStrictEqual(gone, []);
    });
});
