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

import { Banners, LOADING_ICON, WORKING_CLASS, bannerLines, onScreen } from '../../webview/banners';
import { placeholder, waitingLine, working } from '../../webview/dom';

class FakeElement {
    public children: FakeElement[] = [];
    public parentElement: FakeElement | null = null;
    public className = '';
    public hidden = false;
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
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
            createElementNS: (_namespace: string, tagName: string) => new FakeElement(tagName),
        };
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
});
