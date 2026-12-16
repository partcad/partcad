//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The banners in the middle of the Digital Thread: what PartCAD is doing, and
// what went wrong, as the extension's one model holds it.
//
// The host sends the model ('src/common/activity.ts'); this draws it: the
// process on top, the longest-running actions under it, then the messages,
// which are not modal - each has a '×', and goes when it expires. These are the
// rules that keep it readable: the order, what each banner says, a banner kept
// while its item is (so its icon goes on turning), and taken away with it. The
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
    WARNING_ICON,
    WORKING_CLASS,
    actionMeta,
    processMeta,
    reportMessage,
    setMessageSink,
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

/** What each banner says, in order: its words, and after them what moves. */
function said(layer: FakeElement): string[] {
    return layer.children.map((banner) => banner.textContent);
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

    test('the process on top, the actions under it, the messages last; each with its icon', () => {
        const layer = new FakeElement('div');
        const banners = new ActivityBanners(
            layer as unknown as HTMLElement,
            () => undefined,
            () => START + 10_500,
        );
        banners.show(snapshot());

        assert.deepStrictEqual(said(layer), [
            'Inspect //pkg:bracket75% (3 of 4) · 10s',
            '[Render] //pkg:bracket8s',
            '[Load] //pkg:bracket (2.30 MB)45% · 5s',
            'The result was not cut (x 0 to 5 mm)Nothing of the result lies inside this section×',
        ]);
        assert.deepStrictEqual(
            layer.children.map((banner) => banner.className),
            [
                'activity-banner process',
                'activity-banner action',
                'activity-banner action',
                'activity-banner message warning',
            ],
        );
        const iconOf = (banner: FakeElement) => banner.firstElementChild?.firstElementChild?.attributes.d;
        assert.strictEqual(iconOf(layer.children[0]), LOADING_ICON);
        assert.strictEqual(layer.children[0].firstElementChild?.attributes.class, 'activity-banner-icon spinning');
        assert.strictEqual(iconOf(layer.children[3]), WARNING_ICON);

        banners.show({ actions: [], messages: [] });
        assert.deepStrictEqual(said(layer), []);
    });

    test('a banner stays itself while its item does - its icon goes on turning - and goes with it', () => {
        const layer = new FakeElement('div');
        let now = START + 10_500;
        const banners = new ActivityBanners(
            layer as unknown as HTMLElement,
            () => undefined,
            () => now,
        );
        banners.show(snapshot());
        const [process, render, load] = layer.children;

        // Further on: the load is at 60%, the render is done, an error has arrived.
        now = START + 12_500;
        const later = snapshot();
        later.actions = [{ ...later.actions[1], percent: 60 }];
        later.messages = [
            ...later.messages,
            { id: 'message:4', level: 'error', text: 'PartCAD is not connected.', expires: START + 22_000 },
        ];
        banners.show(later);

        assert.strictEqual(layer.children[0], process);
        assert.strictEqual(layer.children[1], load);
        assert.ok(!layer.children.includes(render));
        assert.deepStrictEqual(said(layer).slice(0, 2), [
            'Inspect //pkg:bracket75% (3 of 4) · 12s',
            '[Load] //pkg:bracket (2.30 MB)60% · 7s',
        ]);
        assert.strictEqual(layer.children[3].className, 'activity-banner message error');
        assert.strictEqual(layer.children[3].firstElementChild?.firstElementChild?.attributes.d, ERROR_ICON);
        assert.strictEqual(layer.children[3].attributes.role, 'alert');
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
        const banner = layer.children[0];
        assert.strictEqual(
            banner.textContent,
            'The revision was not madeChecks failed✗ lint: bad✓ //:bracket: passed×',
        );
        banner.lastElementChild!.dispatch('click');
        assert.deepStrictEqual(dismissed, ['message:9']);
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
