//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// When a WebGL context that was lost is not coming back.
//
// A browser takes a context away for reasons that pass - a laptop woken from
// sleep, a graphics driver that was reset once - and gives it back a moment
// later, and the pane then draws on as if nothing had happened. It also takes one
// away for good: VS Code's GPU process crashed, crashed again as it was started
// again, and Chromium stopped using the graphics card for as long as the program
// runs. Nothing says which of the two a loss is, so it is told by what follows:
//
//   * a context not given back within RESTORE_MS is gone;
//   * one lost again within AGAIN_MS of being given back is gone too, at once:
//     what draws the pane is what takes it down, and giving it a third try is how
//     the GPU process is crashed until Chromium gives up on it for every window.
//     Lost again later than that, it is another loss, waited for like the first.
//
// A shader that does not link is reported here as a loss as well. It is how a GPU
// process that died in the middle of a frame looks before anything says so - no
// message from the compiler, and nothing drawn - and a pane whose shaders do not
// link shows nothing either way.
//
// Free of three.js and of the DOM, so that it is tested outside a browser.
//

/** How long a lost context is waited for, in milliseconds. Chromium asks for a new one at once, then every second. */
export const RESTORE_MS = 3000;

/** How soon after it was given back a loss says that the context will not last, in milliseconds. */
export const AGAIN_MS = 5000;

/** What the time is told by: the window's own, or a test's. */
export interface Clock {
    now(): number;
    after(ms: number, callback: () => void): () => void;
}

const windowClock: Clock = {
    now: () => performance.now(),
    after: (ms, callback) => {
        const timer = setTimeout(callback, ms);
        return () => clearTimeout(timer);
    },
};

/** Watches one context, and says once - with the reason - that it is gone for good. */
export class ContextWatch {
    /** Stops the wait for a context to be given back; undefined while none is lost. */
    private stopWaiting: (() => void) | undefined;
    /** When it was last given back. */
    private restoredAt: number | undefined;
    private reason = '';
    private over = false;

    constructor(
        private readonly gone: (reason: string) => void,
        private readonly clock: Clock = windowClock,
    ) {}

    /** The context was lost, or draws nothing, for 'reason'. */
    public lost(reason: string): void {
        if (this.over) {
            return;
        }
        this.reason = reason;
        if (this.stopWaiting !== undefined) {
            // The same loss, said another way: a shader that did not link, and
            // then the context it was linked in.
            return;
        }
        if (this.restoredAt !== undefined && this.clock.now() - this.restoredAt < AGAIN_MS) {
            this.end();
            return;
        }
        this.stopWaiting = this.clock.after(RESTORE_MS, () => this.end());
    }

    /** The context was given back. */
    public restored(): void {
        this.restoredAt = this.clock.now();
        this.stop();
    }

    /** Stop watching: the pane is done with the context. */
    public dispose(): void {
        this.over = true;
        this.stop();
    }

    private stop(): void {
        this.stopWaiting?.();
        this.stopWaiting = undefined;
    }

    private end(): void {
        this.dispose();
        this.gone(this.reason);
    }
}
