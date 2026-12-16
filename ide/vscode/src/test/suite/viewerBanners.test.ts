//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The card in the middle of the Digital Thread: what PartCAD is doing, and what
// went wrong, as the extension's one model holds it.
//
// The host sends the model ('src/common/activity.ts'); this draws it as one
// notification: a heading and a progress bar while there is work, the process
// and the longest-running actions under it, then the messages, which are not
// modal - each has a '×', and goes when it expires - and which are drawn in the
// colours their ANSI codes give them. These are the rules that keep it
// readable: the order, what each row says, a row kept while its item is, and
// taken away with it, and the card gone when there is nothing to say. The
// renderer runs in the webview and this suite in the extension host, so it is
// given the handful of DOM things it uses.
//

import * as assert from 'assert';

import {
    ActivityBanners,
    BannerSnapshot,
    ERROR_ICON,
    LOADING_ICON,
    LogMessage,
    PROCESSING_TITLE,
    WARNING_ICON,
    WORKING_CLASS,
    actionMeta,
    processMeta,
    reportMessage,
    setMessageSink,
    styled,
    workLabel,
} from '../../webview/banners';
import { placeholder, waitingLine, working } from '../../webview/dom';

class FakeElement {
    public children: FakeElement[] = [];
    public parentElement: FakeElement | null = null;
    public className = '';
    public hidden = false;
    public readonly dataset: Record<string, string> = {};
    public readonly attributes: Record<string, string> = {};
    private text = '';
    /** Whether this is the document's root, which every connected element is under. */
    public root = false;

    constructor(public readonly tagName: string) {}

    public get textContent(): string {
        return this.text + this.children.map((child) => child.textContent).join('');
    }

    public set textContent(text: string) {
        this.children.forEach((child) => (child.parentElement = null));
        this.children = [];
        this.text = text;
    }

    public get isConnected(): boolean {
        return this.root || (this.parentElement?.isConnected ?? false);
    }

    public get firstElementChild(): FakeElement | null {
        return this.children[0] ?? null;
    }

    public get lastElementChild(): FakeElement | null {
        return this.children[this.children.length - 1] ?? null;
    }

    public get nextElementSibling(): FakeElement | null {
        const siblings = this.parentElement?.children ?? [];
        return siblings[siblings.indexOf(this) + 1] ?? null;
    }

    public appendChild(child: FakeElement): FakeElement {
        return this.insertBefore(child, null);
    }

    public append(...children: FakeElement[]): void {
        children.forEach((child) => this.appendChild(child));
    }

    public insertBefore(child: FakeElement, before: FakeElement | null): FakeElement {
        child.remove();
        const at = before === null ? this.children.length : this.children.indexOf(before);
        this.children.splice(at, 0, child);
        child.parentElement = this;
        return child;
    }

    public remove(): void {
        if (this.parentElement !== null) {
            this.parentElement.children = this.parentElement.children.filter((child) => child !== this);
            this.parentElement = null;
        }
    }

    public replaceChildren(): void {
        this.textContent = '';
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public removeAttribute(name: string): void {
        delete this.attributes[name];
    }

    public readonly style: Record<string, string> = {};

    public inert = false;
    public type = '';
    private readonly listeners: Record<string, ((event: unknown) => void)[]> = {};

    public addEventListener(name: string, listener: (event: unknown) => void): void {
        (this.listeners[name] ??= []).push(listener);
    }

    /** An event raised here, and then on each element holding it, as a bubbling one is, until one stops it. */
    public dispatch(name: string, event: { stopped?: boolean; stopPropagation?: () => void } = {}): void {
        event.stopPropagation = () => (event.stopped = true);
        for (let node: FakeElement | null = this; node !== null && !event.stopped; node = node.parentElement) {
            (node.listeners[name] ?? []).forEach((listener) => listener(event));
        }
    }

    /** Every element under this one with the class 'selector' names, in document order. */
    public querySelectorAll(selector: string): FakeElement[] {
        const className = selector.replace(/^\./, '');
        const found: FakeElement[] = [];
        const walk = (element: FakeElement) => {
            if (element.className.split(' ').includes(className)) {
                found.push(element);
            }
            element.children.forEach(walk);
        };
        this.children.forEach(walk);
        return found;
    }
}

/** The document the banners are drawn into, as far as they read it. */
const fakeDocument = {
    createElement: (tagName: string) => new FakeElement(tagName),
    createElementNS: (_namespace: string, tagName: string) => new FakeElement(tagName),
};

/** The card's parts, in order: the heading, the progress bar, the work, the messages. */
function partsOf(layer: FakeElement): {
    heading: FakeElement;
    progress: FakeElement;
    work: FakeElement;
    messages: FakeElement;
} {
    const [heading, progress, work, messages] = layer.children;
    return { heading, progress, work, messages };
}

/** How many icons under 'element' turn: an icon's class is an attribute, as an SVG element's is. */
function turning(element: FakeElement): number {
    const here = (element.attributes.class ?? '').split(' ').includes('spinning') ? 1 : 0;
    return here + element.children.reduce((sum, child) => sum + turning(child), 0);
}

/** What each row of a section says, in order: its words, and after them what moves. */
function said(section: FakeElement): string[] {
    return section.children.map((row) => row.textContent);
}

/** A model with a process, two actions and one message, at a moment ten seconds into the process. */
const START = 1_000_000;
function snapshot(): BannerSnapshot {
    return {
        process: {
            id: 'daemon:process',
            op: 'Inspect',
            target: '//pkg:bracket',
            start: START,
            running: 1,
            total: 4,
            percent: 75,
        },
        actions: [
            { id: 'daemon:Render-//pkg:bracket', op: 'Render', target: '//pkg:bracket', start: START + 2000 },
            { id: 'local:7', op: 'Load', target: '//pkg:bracket (2.30 MB)', start: START + 5000, percent: 45 },
        ],
        messages: [
            {
                id: 'message:3',
                level: 'warning',
                title: 'The result was not cut (x 0 to 5 mm)',
                text: 'Nothing of the result lies inside this section',
                expires: START + 20_000,
            },
        ],
    };
}

suite('The banners in the middle of the Digital Thread', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = fakeDocument;
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a pane that waits keeps a working line, never drawn; anything else it says is an ordinary one', () => {
        const asking = working('Asking PartCAD…') as unknown as FakeElement;
        assert.strictEqual(asking.className, WORKING_CLASS);
        assert.strictEqual(asking.textContent, 'Asking PartCAD…');
        assert.strictEqual(waitingLine(asking as unknown as HTMLElement), asking as unknown as HTMLElement);
        const idle = waitingLine('Select this tab to render it.') as unknown as FakeElement;
        assert.strictEqual(idle.className, (placeholder('') as unknown as FakeElement).className);
        assert.strictEqual(idle.textContent, 'Select this tab to render it.');
    });

    test('a process says its name, how far through its actions and how long; an action, its op in brackets', () => {
        const model = snapshot();
        assert.strictEqual(workLabel(model.process!, false), 'Inspect //pkg:bracket');
        assert.strictEqual(processMeta(model.process!, START + 10_500), '75% (3 of 4) · 10s');
        assert.strictEqual(workLabel(model.actions[0], true), '[Render] //pkg:bracket');
        assert.strictEqual(actionMeta(model.actions[0], START + 10_500), '8s');
        assert.strictEqual(actionMeta(model.actions[1], START + 10_500), '45% · 5s');
        // Work of the extension's with nothing to name as a target is its op alone.
        assert.strictEqual(
            workLabel({ op: 'Converting bracket to STEP', target: '' }, true),
            'Converting bracket to STEP',
        );
        assert.strictEqual(
            processMeta({ ...model.process!, percent: undefined, total: 0, running: 0 }, START + 3000),
            '3s',
        );
    });

    test('one card: a heading that turns and a bar, the process, the actions under it, then the messages', () => {
        const layer = new FakeElement('div');
        const banners = new ActivityBanners(
            layer as unknown as HTMLElement,
            () => undefined,
            () => START + 10_500,
        );
        // Nothing to say, nothing drawn.
        assert.strictEqual(layer.hidden, true);
        banners.show(snapshot());

        assert.strictEqual(layer.hidden, false);
        const { heading, progress, work, messages } = partsOf(layer);
        assert.strictEqual(heading.textContent, PROCESSING_TITLE);
        assert.strictEqual(heading.hidden, false);
        // The heading's is the one icon that turns.
        assert.strictEqual(heading.firstElementChild?.attributes.class, 'activity-heading-icon spinning');
        assert.strictEqual(heading.firstElementChild?.firstElementChild?.attributes.d, LOADING_ICON);
        assert.strictEqual(turning(layer), 1);
        // The process is 75% through its actions, and the bar says so.
        assert.strictEqual(progress.dataset.mode, 'determinate');
        assert.strictEqual(progress.firstElementChild?.style.width, '75%');
        assert.strictEqual(progress.attributes['aria-valuenow'], '75');

        assert.deepStrictEqual(said(work), [
            'Inspect //pkg:bracket75% (3 of 4) · 10s',
            '[Render] //pkg:bracket8s',
            '[Load] //pkg:bracket (2.30 MB)45% · 5s',
        ]);
        assert.deepStrictEqual(
            work.children.map((row) => row.className),
            ['activity-banner process', 'activity-banner action', 'activity-banner action'],
        );
        assert.deepStrictEqual(said(messages), [
            'The result was not cut (x 0 to 5 mm)Nothing of the result lies inside this section×',
        ]);
        assert.strictEqual(messages.children[0].className, 'activity-banner message warning');
        assert.strictEqual(messages.children[0].firstElementChild?.firstElementChild?.attributes.d, WARNING_ICON);
        assert.strictEqual(layer.dataset.state, 'messages');

        banners.show({ actions: [], messages: [] });
        assert.strictEqual(layer.hidden, true);
        assert.deepStrictEqual(said(work), []);
        assert.deepStrictEqual(said(messages), []);
    });

    test('work of no known extent moves the bar; messages alone need neither heading nor bar', () => {
        const layer = new FakeElement('div');
        const banners = new ActivityBanners(
            layer as unknown as HTMLElement,
            () => undefined,
            () => START + 10_500,
        );
        const model = snapshot();
        banners.show({ actions: model.actions, messages: [] });
        const { heading, progress, work, messages } = partsOf(layer);
        assert.strictEqual(progress.dataset.mode, 'indeterminate');
        assert.strictEqual(progress.attributes['aria-valuenow'], undefined);
        assert.strictEqual(messages.hidden, true);
        // A card of work alone fades in a moment late, so that work over at once flashes nothing.
        assert.strictEqual(layer.dataset.state, 'working');

        banners.show({ actions: [], messages: model.messages });
        assert.strictEqual(layer.hidden, false);
        assert.strictEqual(heading.hidden, true);
        assert.strictEqual(progress.hidden, true);
        assert.strictEqual(work.hidden, true);
        assert.strictEqual(messages.hidden, false);
        assert.strictEqual(layer.dataset.state, 'messages');
        banners.show({ actions: [], messages: [] });
    });

    test('a row stays itself while its item does, and goes with it', () => {
        const layer = new FakeElement('div');
        let now = START + 10_500;
        const banners = new ActivityBanners(
            layer as unknown as HTMLElement,
            () => undefined,
            () => now,
        );
        banners.show(snapshot());
        const { work, messages } = partsOf(layer);
        const [process, render, load] = work.children;

        // Further on: the load is at 60%, the render is done, an error has arrived.
        now = START + 12_500;
        const later = snapshot();
        later.actions = [{ ...later.actions[1], percent: 60 }];
        later.messages = [
            ...later.messages,
            { id: 'message:4', level: 'error', text: 'PartCAD is not connected.', expires: START + 22_000 },
        ];
        banners.show(later);

        assert.strictEqual(work.children[0], process);
        assert.strictEqual(work.children[1], load);
        assert.ok(!work.children.includes(render));
        assert.deepStrictEqual(said(work), [
            'Inspect //pkg:bracket75% (3 of 4) · 12s',
            '[Load] //pkg:bracket (2.30 MB)60% · 7s',
        ]);
        assert.strictEqual(messages.children[1].className, 'activity-banner message error');
        assert.strictEqual(messages.children[1].firstElementChild?.firstElementChild?.attributes.d, ERROR_ICON);
        assert.strictEqual(messages.children[1].attributes.role, 'alert');
        banners.show({ actions: [], messages: [] });
    });

    test("a message's '×' tells the host which one to take away; nothing is modal", () => {
        const layer = new FakeElement('div');
        const dismissed: string[] = [];
        const banners = new ActivityBanners(layer as unknown as HTMLElement, (id) => dismissed.push(id));
        banners.show({
            actions: [],
            messages: [
                {
                    id: 'message:9',
                    level: 'warning',
                    title: 'The revision was not made',
                    text: 'Checks failed',
                    details: ['✗ lint: bad', '✓ //:bracket: passed'],
                    expires: START,
                },
            ],
        });
        const banner = partsOf(layer).messages.children[0];
        assert.strictEqual(
            banner.textContent,
            'The revision was not madeChecks failed✗ lint: bad✓ //:bracket: passed×',
        );
        banner.lastElementChild!.dispatch('click');
        assert.deepStrictEqual(dismissed, ['message:9']);
    });

    test('a message is drawn in the weight and the colours its ANSI codes give it, and without the codes', () => {
        const plain = styled(
            new FakeElement('div') as unknown as HTMLElement,
            'Nothing to colour',
        ) as unknown as FakeElement;
        assert.strictEqual(plain.textContent, 'Nothing to colour');
        assert.strictEqual(plain.children.length, 0);

        const line = styled(
            new FakeElement('div') as unknown as HTMLElement,
            'Solver: \x1b[1;31mdiverged\x1b[0m after \x1b[38;5;208m12\x1b[39m steps',
        ) as unknown as FakeElement;
        assert.strictEqual(line.textContent, 'Solver: diverged after 12 steps');
        const [before, diverged, after, twelve, rest] = line.children;
        assert.strictEqual(before.className, '');
        assert.strictEqual(diverged.textContent, 'diverged');
        assert.strictEqual(diverged.className, 'ansi-bold');
        assert.strictEqual(diverged.style.color, 'var(--vscode-terminal-ansiRed, #cd3131)');
        assert.strictEqual(after.style.color, undefined);
        assert.strictEqual(twelve.style.color, 'rgb(255, 135, 0)');
        assert.strictEqual(rest.textContent, ' steps');

        // In the card, a message's title, text and details alike.
        const layer = new FakeElement('div');
        const banners = new ActivityBanners(layer as unknown as HTMLElement, () => undefined);
        banners.show({
            actions: [],
            messages: [
                {
                    id: 'message:1',
                    level: 'error',
                    title: '\x1b[1mElmer\x1b[22m failed',
                    text: '\x1b[33mwarning\x1b[0m: mesh too coarse',
                    details: ['\x1b[2mstep 3\x1b[0m'],
                    expires: START,
                },
            ],
        });
        const message = partsOf(layer).messages.children[0];
        assert.strictEqual(message.textContent, 'Elmer failedwarning: mesh too coarsestep 3×');
        assert.strictEqual(message.querySelectorAll('.ansi-bold')[0].textContent, 'Elmer');
        assert.strictEqual(message.querySelectorAll('.ansi-dim')[0].textContent, 'step 3');
        banners.show({ actions: [], messages: [] });
    });

    test('a message a tab reports goes where it is sent, and nowhere before anything says where', () => {
        reportMessage({ level: 'error', text: 'dropped' });
        const told: LogMessage[] = [];
        const before = setMessageSink((message) => told.push(message));
        try {
            reportMessage({ level: 'error', title: 'Nothing was staged', text: 'git failed' });
        } finally {
            setMessageSink(before);
        }
        assert.deepStrictEqual(told, [{ level: 'error', title: 'Nothing was staged', text: 'git failed' }]);
    });
});
