//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The banners in the middle of the Digital Thread: work under way, said in one
// place.
//
// A pane that waits puts a 'working' line where its answer will go, and the
// banners say every such line that is on screen. These are the rules that make
// that one place rather than a sixth: a line in a pane that is not on screen
// says nothing, a line says it once however many panes wait for the same thing,
// a banner goes when its line goes, and a banner stays put - its icon turning on
// - while what its line says changes. The layer runs in the webview and this
// suite in the extension host, so it is given the handful of DOM things it uses.
//

import * as assert from 'assert';

import {
    BannerItem,
    Banners,
    CHECK_ICON,
    ERROR_ICON,
    LOADING_ICON,
    ModalBanners,
    Notice,
    WARNING_ICON,
    WORKING_CLASS,
    bannerLines,
    modalBanner,
    noticeKey,
    onScreen,
    setNoticeSink,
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

    public focus(): void {
        fakeDocument.activeElement = this;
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

/** The document the banners are drawn into, as far as they read it: what makes elements, and what has the focus. */
const fakeDocument: {
    activeElement: FakeElement | null;
    createElement: (tagName: string) => FakeElement;
    createElementNS: (namespace: string, tagName: string) => FakeElement;
} = {
    activeElement: null,
    createElement: (tagName: string) => new FakeElement(tagName),
    createElementNS: (_namespace: string, tagName: string) => new FakeElement(tagName),
};

/** A body holding two panes, the second hidden, and the banner layer. */
function page(): { body: FakeElement; first: FakeElement; second: FakeElement; layer: FakeElement } {
    const body = new FakeElement('body');
    body.root = true;
    const first = body.appendChild(new FakeElement('div'));
    const second = body.appendChild(new FakeElement('div'));
    second.hidden = true;
    const layer = body.appendChild(new FakeElement('div'));
    return { body, first, second, layer };
}

/** What the banners say, in order: the text of each banner in the layer. */
function said(layer: FakeElement): string[] {
    return layer.children.map((banner) => banner.lastElementChild?.textContent ?? '');
}

function line(text: string): FakeElement {
    return working(text) as unknown as FakeElement;
}

suite('The banners in the middle of the Digital Thread', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = fakeDocument;
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('work under way is a line of its own kind, and anything else a pane says is an ordinary one', () => {
        const asking = working('Asking PartCAD…') as unknown as FakeElement;
        assert.strictEqual(asking.className, WORKING_CLASS);
        assert.strictEqual(asking.textContent, 'Asking PartCAD…');
        // What a pane is handed to say while it waits: either, and each as it is.
        assert.strictEqual(waitingLine(asking as unknown as HTMLElement), asking as unknown as HTMLElement);
        const idle = waitingLine('Select this tab to render it.') as unknown as FakeElement;
        assert.strictEqual(idle.className, (placeholder('') as unknown as FakeElement).className);
        assert.strictEqual(idle.textContent, 'Select this tab to render it.');
    });

    test('a line is on screen while it is in the document and nothing holding it is hidden', () => {
        const { first, second } = page();
        const shown = first.appendChild(line('Rendering…'));
        const inHidden = second.appendChild(line('Asking PartCAD what this is made of…'));
        const nested = first.appendChild(new FakeElement('div')).appendChild(line('Comparing…'));
        const loose = line('Running the analysis…');

        assert.strictEqual(onScreen(shown), true);
        assert.strictEqual(onScreen(inHidden), false);
        assert.strictEqual(onScreen(nested), true);
        assert.strictEqual(onScreen(loose), false);

        // A tab opened: its pane is no longer hidden, and its line is on screen.
        second.hidden = false;
        assert.strictEqual(onScreen(inHidden), true);
        // Folded away inside a pane on screen is off screen too.
        nested.parentElement!.hidden = true;
        assert.strictEqual(onScreen(nested), false);
    });

    test('each line on screen, in document order, says what it says once, and an empty one nothing', () => {
        const { first, second } = page();
        const drawing = first.appendChild(line('Drawing the object again…'));
        const materials = first.appendChild(line('Finding where each material is…'));
        first.appendChild(line('Drawing the object again…'));
        first.appendChild(line('   '));
        second.appendChild(line('Asking PartCAD…'));

        assert.deepStrictEqual(bannerLines([...first.querySelectorAll('.working'), ...second.children]), [
            drawing,
            materials,
        ]);
    });

    test('the layer draws a banner per line, with the turning icon, and takes it away with its line', () => {
        const { body, first, second, layer } = page();
        const banners = new Banners(layer as unknown as HTMLElement, body as unknown as HTMLElement);
        const drawing = first.appendChild(line('Drawing the object again…'));
        second.appendChild(line('Asking PartCAD how this is made…'));

        banners.update();
        assert.deepStrictEqual(said(layer), ['Drawing the object again…']);
        const icon = layer.children[0].firstElementChild!;
        assert.strictEqual(icon.attributes.class, 'progress-banner-icon');
        assert.strictEqual(icon.firstElementChild?.attributes.d, LOADING_ICON);

        // The other pane opened while it still waits: its banner joins, after.
        second.hidden = false;
        banners.update();
        assert.deepStrictEqual(said(layer), ['Drawing the object again…', 'Asking PartCAD how this is made…']);

        // The answer drawn over the line: its banner goes, and only it.
        drawing.remove();
        banners.update();
        assert.deepStrictEqual(said(layer), ['Asking PartCAD how this is made…']);

        second.textContent = '';
        banners.update();
        assert.deepStrictEqual(said(layer), []);
    });

    test('a banner stays itself while its line says more, so that its icon goes on turning', () => {
        const { body, first, layer } = page();
        const banners = new Banners(layer as unknown as HTMLElement, body as unknown as HTMLElement);
        const loading = first.appendChild(line('Loading the model (2.30 MB): 0%…'));
        banners.update();
        const banner = layer.children[0];

        loading.textContent = 'Loading the model (2.30 MB): 45%…';
        first.insertBefore(line('Finding where each material is…'), loading);
        banners.update();

        assert.deepStrictEqual(said(layer), ['Finding where each material is…', 'Loading the model (2.30 MB): 45%…']);
        assert.strictEqual(layer.children[1], banner);
    });

    test('an error or a refusal is said modally: the panel blocked, OK focused, and given back once OK is pressed', async () => {
        const body = new FakeElement('body');
        body.root = true;
        const panel = body.appendChild(new FakeElement('div'));
        const field = panel.appendChild(new FakeElement('input'));
        const dialog = body.appendChild(new FakeElement('div'));
        const backdrop = body.appendChild(new FakeElement('div'));
        backdrop.hidden = true;
        const stack = body.appendChild(new FakeElement('div'));
        const layer = stack.appendChild(new FakeElement('div'));
        const modal = new ModalBanners(
            layer as unknown as HTMLElement,
            backdrop as unknown as HTMLElement,
            body as unknown as HTMLElement,
            [stack as unknown as HTMLElement],
        );
        field.focus();
        let closed = false;

        const shown = modal.show({ title: 'The settings were not saved', text: 'PartCAD is not connected.' });
        void shown.then(() => (closed = true));

        // Blocked: the backdrop takes the pointer, and everything but the banners is inert.
        assert.strictEqual(modal.blocking, true);
        assert.strictEqual(backdrop.hidden, false);
        assert.deepStrictEqual([panel.inert, dialog.inert, stack.inert], [true, true, false]);
        const banner = layer.children[0];
        assert.strictEqual(banner.className, 'modal-banner error');
        assert.strictEqual(banner.attributes.role, 'alertdialog');
        assert.strictEqual(banner.firstElementChild?.firstElementChild?.attributes.d, ERROR_ICON);
        assert.strictEqual(banner.textContent, 'The settings were not savedPartCAD is not connected.OK');
        const ok = banner.lastElementChild!;
        assert.strictEqual(fakeDocument.activeElement, ok);

        // The same words again are said once; a refusal has the warning icon, and waits its turn.
        void modal.show({ title: 'The settings were not saved', text: 'PartCAD is not connected.' });
        void modal.show({ text: 'Nothing of the result lies inside this section', tone: 'refusal' });
        assert.strictEqual(layer.children.length, 2);
        assert.strictEqual(layer.children[1].className, 'modal-banner refusal');
        assert.strictEqual(layer.children[1].firstElementChild?.firstElementChild?.attributes.d, WARNING_ICON);
        assert.strictEqual(fakeDocument.activeElement, ok);

        // Tab goes round the OKs, and no key gets past the banners to the panel's own handlers.
        let reached = 0;
        body.addEventListener('keydown', () => (reached += 1));
        let prevented = false;
        ok.dispatch('keydown', { key: 'Tab', shiftKey: false, preventDefault: () => (prevented = true) } as never);
        assert.strictEqual(fakeDocument.activeElement, layer.children[1].lastElementChild);
        assert.strictEqual(prevented, true);
        ok.dispatch('keydown', { key: 'Escape', preventDefault: () => undefined } as never);
        assert.strictEqual(reached, 0);
        assert.strictEqual(layer.children.length, 2);

        // OK: that banner goes; the block lasts while the other is up, and goes with it.
        ok.dispatch('click');
        await shown;
        assert.strictEqual(closed, true);
        assert.strictEqual(layer.children.length, 1);
        assert.strictEqual(panel.inert, true);
        layer.children[0].lastElementChild!.dispatch('click');
        assert.strictEqual(modal.blocking, false);
        assert.strictEqual(backdrop.hidden, true);
        assert.deepStrictEqual([panel.inert, dialog.inert], [false, false]);
        assert.strictEqual(fakeDocument.activeElement, field);
    });

    test('a notice goes where it is sent, and nowhere before anything says where', async () => {
        await modalBanner({ text: 'dropped' });
        const told: Notice[] = [];
        const before = setNoticeSink((notice) => {
            told.push(notice);
            return Promise.resolve();
        });
        try {
            await modalBanner({ title: 'Nothing was staged', text: 'git failed' });
        } finally {
            setNoticeSink(before);
        }
        assert.deepStrictEqual(told, [{ title: 'Nothing was staged', text: 'git failed' }]);
        assert.notStrictEqual(noticeKey({ text: 'a' }), noticeKey({ text: 'a', tone: 'refusal' }));
        assert.strictEqual(noticeKey({ text: 'a' }), noticeKey({ text: 'a', tone: 'error' }));
    });

    test('the host is told each banner it does not say itself, by an id that lasts as long as its line', () => {
        const { body, first, layer } = page();
        const told: BannerItem[][] = [];
        const banners = new Banners(layer as unknown as HTMLElement, body as unknown as HTMLElement, (items) =>
            told.push(items),
        );
        const loading = first.appendChild(line('Loading the model (2.30 MB): 0%…'));
        const inspecting = body.appendChild(line('bracket: Inspecting the part…'));
        inspecting.dataset.notified = 'host';
        banners.update();
        // Both drawn; only the panel's own told, since the host says the other in its own notification.
        assert.deepStrictEqual(said(layer), ['Loading the model (2.30 MB): 0%…', 'bracket: Inspecting the part…']);
        assert.strictEqual(told.length, 1);
        assert.strictEqual(told[0].length, 1);
        const id = told[0][0].id;
        assert.deepStrictEqual(told[0], [{ id, text: 'Loading the model (2.30 MB): 0%…' }]);

        // Nothing changed: nothing told. Its words changed: told, under the same id.
        banners.update();
        assert.strictEqual(told.length, 1);
        loading.textContent = 'Loading the model (2.30 MB): 45%…';
        banners.update();
        assert.deepStrictEqual(told[1], [{ id, text: 'Loading the model (2.30 MB): 45%…' }]);

        // Another line is another id; a line gone is gone from what is told.
        const materials = first.appendChild(line('Finding where each material is…'));
        banners.update();
        assert.strictEqual(told[2].length, 2);
        assert.notStrictEqual(told[2][1].id, id);
        materials.remove();
        loading.remove();
        banners.update();
        assert.deepStrictEqual(told[3], []);
    });

    test('a confirmation is a banner with a check that does not turn', () => {
        const { body, layer } = page();
        const banners = new Banners(layer as unknown as HTMLElement, body as unknown as HTMLElement);
        const saved = body.appendChild(line('Saved /work/bracket.svg'));
        saved.dataset.notified = 'host';
        saved.dataset.icon = 'check';
        banners.update();
        assert.strictEqual(layer.children[0].className, 'progress-banner done');
        assert.strictEqual(layer.children[0].firstElementChild?.firstElementChild?.attributes.d, CHECK_ICON);
    });

    test('a modal banner is told to the host to notify, unless the host said it already', () => {
        const body = new FakeElement('body');
        body.root = true;
        const backdrop = body.appendChild(new FakeElement('div'));
        const stack = body.appendChild(new FakeElement('div'));
        const layer = stack.appendChild(new FakeElement('div'));
        const shown: Notice[] = [];
        const modal = new ModalBanners(
            layer as unknown as HTMLElement,
            backdrop as unknown as HTMLElement,
            body as unknown as HTMLElement,
            [stack as unknown as HTMLElement],
            (notice) => shown.push(notice),
        );
        void modal.show({ title: 'Nothing was staged', text: 'git failed' });
        void modal.show({ title: 'Nothing was staged', text: 'git failed' });
        void modal.show({ text: 'Not a file of this package', tone: 'refusal' }, true);
        assert.strictEqual(layer.children.length, 2);
        assert.deepStrictEqual(shown, [{ title: 'Nothing was staged', text: 'git failed' }]);
    });
});
