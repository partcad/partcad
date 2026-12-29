//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Design tab's 2D and Draft panes: what they show, and when there is
// something to save.
//
// The pane runs in the webview and this suite in the extension host, which has
// no DOM, so it is given the handful of things 'dom.ts' and the pane ask of an
// element. The picture itself is not drawn here ('image.ts' pans and zooms it,
// and is a browser's business); what is pinned is that a pane shows one thing,
// with no list of file types and no "Drawn by" (docs/design/export-and-render.md,
// 10.1: which type and which package a file is written as is chosen in "Save to
// ..."), where its Save is, and that Save is offered exactly while there is a
// picture to save - and says why not otherwise.
//

import * as assert from 'assert';

import { RenderData } from '../../webview/messages';
import { RenderView } from '../../webview/render';

class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public hidden = false;
    public disabled = false;
    public readonly attributes: Record<string, string> = {};
    public readonly classList = {
        add: (...names: string[]) => {
            this.className = [...this.className.split(' ').filter(Boolean), ...names].join(' ');
        },
        remove: (...names: string[]) => {
            this.className = this.className
                .split(' ')
                .filter((name) => name && !names.includes(name))
                .join(' ');
        },
    };
    private ownValue = '';
    private chosen: string | undefined;
    private readonly listeners: Record<string, (() => void)[]> = {};

    constructor(public readonly tagName: string) {}

    /** An <option>'s own value, or what a <select> has selected - the first option until told otherwise. */
    public get value(): string {
        if (this.tagName !== 'select') {
            return this.ownValue;
        }
        const values = this.children.map((option) => option.value);
        return this.chosen !== undefined && values.includes(this.chosen) ? this.chosen : (values[0] ?? '');
    }

    public set value(value: string) {
        if (this.tagName === 'select') {
            this.chosen = value;
        } else {
            this.ownValue = value;
        }
    }

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public replaceChildren(): void {
        this.children.length = 0;
        this.chosen = undefined;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public addEventListener(name: string, handler: () => void): void {
        (this.listeners[name] ??= []).push(handler);
    }

    /** Raise an event the way the user would. */
    public fire(name: string): void {
        (this.listeners[name] ?? []).forEach((handler) => handler());
    }

    /** Everything under this element with this class, in the order it is drawn. */
    public find(className: string): FakeElement[] {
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

    public text(): string {
        return this.textContent + this.children.map((child) => child.text()).join('');
    }
}

interface Calls {
    change: number;
    save: number;
}

function pane(options: { format: string; plugin?: string; floatingSave?: boolean }): {
    root: FakeElement;
    view: RenderView;
    calls: Calls;
} {
    const root = new FakeElement('div');
    const calls: Calls = { change: 0, save: 0 };
    const view = new RenderView(root as unknown as HTMLElement, {
        ...options,
        onChange: () => (calls.change += 1),
        onSave: () => (calls.save += 1),
    });
    return { root, view, calls };
}

/** The 2D tab, as 'viewer.ts' makes it. */
const PROJECTION = { format: 'svg', floatingSave: true };

/** The Draft tab, as 'viewer.ts' makes it. */
const DRAWING = { format: 'svg', plugin: '//builtin/draft' };

function saveButton(root: FakeElement): FakeElement {
    return root.find('render-save')[0];
}

function rendered(extension: string): RenderData {
    return {
        object: '//pkg:cube',
        format: extension,
        filename: `cube.${extension}`,
        extension,
        content: new Uint8Array(3),
    };
}

suite('The 2D and Draft tabs', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('the 2D tab shows its projection, with no list of file types, and its Save floats over the picture', () => {
        const { root, view } = pane(PROJECTION);
        // An SVG of its lines, and a PNG once its panel asks for it shaded
        // (docs/design/export-and-render.md, 10.2): picked by the tab, still one.
        assert.strictEqual(view.format, 'svg');
        view.format = 'png';
        assert.strictEqual(view.format, 'png');
        assert.strictEqual(view.plugin, undefined);

        // The "Format" list went with the toolbar: the type a file is written as
        // is chosen in "Save to ...".
        assert.deepStrictEqual(root.find('render-select'), []);
        assert.deepStrictEqual(root.find('render-header'), []);
        assert.doesNotMatch(root.text(), /Format/);

        // Save in the top right corner of the picture, as on the 3D view.
        const save = saveButton(root);
        assert.ok(save.className.split(' ').includes('view-save'));
        const main = root.find('render-main-floating');
        assert.strictEqual(main.length, 1);
        assert.ok(main[0].children.includes(save));
    });

    test('the Draft tab is drawn by the built-in drawing, with no "Drawn by", and its toolbar is Save alone', () => {
        const { root, view } = pane(DRAWING);
        assert.strictEqual(view.format, 'svg');
        assert.strictEqual(view.plugin, '//builtin/draft');

        // "Drawn by" went: which package writes a file is chosen where it is saved.
        assert.deepStrictEqual(root.find('package-picker-input'), []);
        assert.deepStrictEqual(root.find('render-select'), []);
        assert.doesNotMatch(root.text(), /Drawn by/);

        // Decision 22: the toolbar is Save, and nothing else.
        const header = root.find('render-header');
        assert.strictEqual(header.length, 1);
        assert.deepStrictEqual(header[0].children, [saveButton(root)]);
        assert.strictEqual(saveButton(root).textContent, 'Save');
        assert.ok(!saveButton(root).className.split(' ').includes('view-save'));
    });

    test('Save is offered while there is a picture, and only then - and says why not', () => {
        for (const options of [PROJECTION, DRAWING]) {
            const { root, view, calls } = pane(options);
            const save = saveButton(root);
            assert.strictEqual(save.disabled, true);
            assert.match(save.title, /^Nothing to save yet: there is no picture on screen/);
            assert.strictEqual(view.saveable, false);

            view.show(rendered('pdf'));
            assert.strictEqual(save.disabled, false);
            assert.strictEqual(view.saveable, true);
            assert.match(save.title, /^Save to \.\.\./);
            save.fire('click');
            assert.strictEqual(calls.save, 1);
            // Saving is no reason to render again.
            assert.strictEqual(calls.change, 0);

            view.setBusy('Rendering…');
            assert.strictEqual(save.disabled, true);
            assert.match(save.title, /^Nothing to save yet/);

            view.show(rendered('pdf'));
            view.showError('It did not draw.');
            assert.strictEqual(save.disabled, true);
            assert.strictEqual(view.saveable, false);
        }
    });

    test('a file the browser cannot show is still one to save, and the pane says so', () => {
        const { root, view } = pane(DRAWING);

        view.show(rendered('dxf'));

        const body = root.find('render-body')[0];
        assert.match(body.text(), /A \.dxf file can't be shown here\. Save it/);
        assert.strictEqual(saveButton(root).disabled, false);
    });

    test('what the drawing said beside it is shown over it, and goes with it', () => {
        // The answer 'render.inline' gives: a sheet that leaves sizes of hole
        // out says so in 'warnings', whatever the daemon's log is set to pass.
        const { root, view } = pane(DRAWING);
        const notes = root.find('render-notes')[0];
        assert.strictEqual(notes.hidden, true);

        const said = '2 more sizes of hole are not dimensioned, as the sheet says: ⌀4.5, ⌀4, past the 12 largest';
        view.show({ ...rendered('dxf'), warnings: [said] });
        assert.strictEqual(notes.hidden, false);
        assert.strictEqual(notes.text(), said);
        assert.ok(notes.children.every((child) => child.className.includes('warning')));

        view.show(rendered('dxf'));
        assert.strictEqual(notes.hidden, true);
        assert.strictEqual(notes.text(), '');
        view.show({ ...rendered('dxf'), warnings: [said] });
        view.setBusy('Rendering…');
        assert.strictEqual(notes.hidden, true);
    });
});
