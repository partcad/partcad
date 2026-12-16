//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The 2D tab's picture options (docs/design/export-and-render.md, 10.2), and
// what enables them: what the file type shown reads, as 'output.formats' says
// it (7.2, last paragraph) - not a reason written into the webview.
//
// Pinned here: that a type's 'reads' is expanded with the groups the daemon's
// answer gives; that a type the answer says nothing of reads everything; that a
// control that does not work says which type does not read which option, as
// 'pc design render' names it, and which type does; that what a control holds
// is sent only while it works, and comes back when it works again; and that
// each control reports a change once it is settled, and only a real one.
//
// The controls are exercised through a stand-in DOM, as the view panel's are
// ('viewerViewPanel.test.ts'): this suite runs in the extension host, which has
// none.
//

import * as assert from 'assert';

import { PictureControls, PictureOption, pictureFormat, pictureReadings, sizeOf } from '../../webview/picture';
import { ASKING_READS, TypeReads, typed } from '../../webview/reads';

class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public hidden = false;
    public disabled = false;
    public type = '';
    public step = '';
    public placeholder = '';
    public spellcheck = true;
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
        toggle: (name: string, on: boolean) => {
            if (on) {
                this.classList.add(name);
            } else {
                this.classList.remove(name);
            }
        },
        contains: (name: string) => this.className.split(' ').includes(name),
    };
    private ownValue = '';
    private chosen: string | undefined;
    private readonly listeners: Record<string, (() => void)[]> = {};

    constructor(public readonly tagName: string) {}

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

    public append(...children: FakeElement[]): void {
        this.children.push(...children);
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public focus(): void {}

    public addEventListener(name: string, handler: () => void): void {
        (this.listeners[name] ??= []).push(handler);
    }

    /** Raise an event the way the user would. */
    public fire(name: string): void {
        (this.listeners[name] ?? []).forEach((handler) => handler());
    }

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

/** What 'output.formats' answers for a part of a package that changes nothing: PartCAD's own two pictures. */
const BUILT_IN = {
    subject: 'design',
    formats: [
        {
            name: 'svg',
            type: 'svg',
            nickname: 'SVG',
            package: '//builtin/render',
            verb: 'render',
            reads: ['camera', 'visuals', 'reproducible', 'credit', 'overlays'],
        },
        {
            name: 'png',
            type: 'png',
            nickname: 'PNG',
            package: '//builtin/render',
            verb: 'render',
            reads: ['camera', 'look', 'size', 'reproducible', 'credit', 'overlays'],
        },
        { name: 'svg', type: 'svg', nickname: 'SVG', package: '//builtin/export', verb: 'export', reads: [] },
    ],
    groups: {
        camera: ['viewport_origin', 'viewport_up', 'turn'],
        look: ['style', 'background', 'visuals'],
        canvas: ['size', 'quality', 'reproducible', 'credit'],
        overlays: ['with_ports', 'with_interfaces'],
    },
};

suite('What a file type reads, as the daemon says it', () => {
    test("a type's reads are expanded with the answer's groups, and fields outside a group are read as named", () => {
        const reads = new TypeReads(BUILT_IN);
        assert.ok(reads.reads('png', 'style'));
        assert.ok(reads.reads('png', 'background'));
        assert.ok(reads.reads('png', 'size'));
        assert.ok(reads.reads('png', 'turn'));
        assert.ok(reads.reads('svg', 'turn'));
        assert.ok(!reads.reads('svg', 'size'));
        assert.ok(!reads.reads('svg', 'background'));
        assert.ok(!reads.reads('svg', 'style'));
    });

    test("only the verb asked is read: the SVG export's empty reads is not the picture's", () => {
        assert.deepStrictEqual(new TypeReads(BUILT_IN, 'export').fields('svg'), new Set());
        assert.ok(new TypeReads(BUILT_IN).reads('svg', 'turn'));
    });

    test('a type that says nothing, a type not listed and a daemon that could not say read everything', () => {
        const silent = {
            formats: [{ name: 'png', type: 'png', verb: 'render', reads: null }],
            groups: BUILT_IN.groups,
        };
        assert.ok(new TypeReads(silent).reads('png', 'size'));
        assert.ok(new TypeReads(BUILT_IN).reads('jpeg', 'size'));
        assert.ok(new TypeReads(undefined).reads('svg', 'size'));
        assert.strictEqual(new TypeReads(undefined).reading('svg', 'background'), true);
    });

    test('a daemon that sends no groups leaves a group name meaning only itself', () => {
        // Nothing is invented on this side: without the answer's groups 'look'
        // is not taken to hold 'style'.
        const old = { formats: BUILT_IN.formats };
        assert.ok(!new TypeReads(old).reads('png', 'style'));
        assert.ok(new TypeReads(old).reads('png', 'size'));
    });

    test('a control that does not work says which type does not read which option, and which does', () => {
        const reads = new TypeReads(BUILT_IN);
        assert.strictEqual(reads.reading('png', 'size'), true);
        assert.strictEqual(reads.reading('svg', 'size'), 'SVG (//builtin/render) does not read --size');
        assert.strictEqual(
            reads.reading('svg', 'background', { type: 'png', how: 'choose Shaded to show it' }),
            'SVG (//builtin/render) does not read --background; PNG (//builtin/render) does: choose Shaded to show it',
        );
        // Where the other does not read it either, nothing is suggested.
        const neither = new TypeReads({
            formats: [
                { name: 'svg', type: 'svg', package: '//pkg', verb: 'render', reads: [] },
                { name: 'png', type: 'png', package: '//pkg', verb: 'render', reads: [] },
            ],
            groups: {},
        });
        assert.strictEqual(
            neither.reading('svg', 'size', { type: 'png', how: 'choose Shaded' }),
            'SVG (//pkg) does not read --size',
        );
    });

    test('an option is named as it is typed, a switch by its --no- half', () => {
        assert.strictEqual(typed('size'), '--size');
        assert.strictEqual(typed('viewport_origin'), '--viewport-origin');
        assert.strictEqual(typed('visuals'), '--no-visuals');
        assert.strictEqual(typed('credit'), '--no-credit');
        assert.strictEqual(typed('legend'), '--no-legend');
    });
});

suite('Which picture options work, and what is shown', () => {
    test('Lines is the SVG and Shaded the PNG', () => {
        assert.strictEqual(pictureFormat('lines'), 'svg');
        assert.strictEqual(pictureFormat('shaded'), 'png');
    });

    test("over PartCAD's own SVG: a turn and a style, and no size or background - which the PNG reads", () => {
        const readings = pictureReadings(new TypeReads(BUILT_IN), 'lines');
        assert.strictEqual(readings.style, true);
        assert.strictEqual(readings.turn, true);
        assert.strictEqual(
            readings.size,
            'SVG (//builtin/render) does not read --size; PNG (//builtin/render) does: choose Shaded to show it',
        );
        assert.match(String(readings.background), /^SVG \(\/\/builtin\/render\) does not read --background; PNG/);
    });

    test("over PartCAD's own PNG: all four", () => {
        assert.deepStrictEqual(pictureReadings(new TypeReads(BUILT_IN), 'shaded'), {
            style: true,
            background: true,
            size: true,
            turn: true,
        });
    });

    test('a package whose PNG reads no style has no Shaded to offer, and says why', () => {
        const flat = {
            formats: [
                { name: 'svg', type: 'svg', package: '//pkg', verb: 'render', reads: ['camera'] },
                { name: 'png', type: 'png', package: '//pkg', verb: 'render', reads: ['camera', 'size'] },
            ],
            groups: BUILT_IN.groups,
        };
        const readings = pictureReadings(new TypeReads(flat), 'lines');
        assert.strictEqual(readings.style, 'PNG (//pkg) does not read --style');
        assert.strictEqual(readings.turn, true);
    });

    test('until the daemon has said, every option waits', () => {
        const readings = pictureReadings(undefined, 'shaded');
        assert.deepStrictEqual(Object.values(readings), [ASKING_READS, ASKING_READS, ASKING_READS, ASKING_READS]);
    });
});

suite('The picture options of the 2D tab', () => {
    let saved: unknown;

    suiteSetup(() => {
        saved = (globalThis as unknown as { document?: unknown }).document;
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
        };
    });

    suiteTeardown(() => {
        (globalThis as unknown as { document?: unknown }).document = saved;
    });

    const ALL: Record<PictureOption, true> = { style: true, background: true, size: true, turn: true };

    function controls() {
        let changes = 0;
        const picture = new PictureControls(() => (changes += 1));
        const root = picture.element as unknown as FakeElement;
        return {
            picture,
            root,
            changes: () => changes,
            style: root.find('view-picture-style')[0],
            swatch: root.find('view-picture-swatch')[0],
            backgroundDefault: root.find('view-picture-default')[0],
            size: root.find('view-picture-size')[0],
            typedSize: root.find('view-picture-typed')[0],
            degrees: root.find('view-picture-degrees'),
            rows: root.find('view-picture-row'),
            reset: root.find('view-reset')[0],
        };
    }

    test('the four rows, in order, under one heading', () => {
        const { root, rows } = controls();
        assert.ok(root.text().startsWith('Picture'));
        assert.deepStrictEqual(
            rows.map((row) => row.children[0].textContent),
            ['Style', 'Background', 'Size', 'Turn'],
        );
    });

    test("it starts out saying nothing: Lines, the type's own background and size, and no turn", () => {
        const { picture, style, size, degrees } = controls();
        picture.setReadings(ALL);
        assert.strictEqual(picture.style, 'lines');
        assert.strictEqual(style.value, 'lines');
        assert.strictEqual(size.value, '');
        assert.deepStrictEqual(
            degrees.map((input) => input.value),
            ['0', '0', '0'],
        );
        assert.deepStrictEqual(picture.current, {});
    });

    test('each control reports once it is settled, and a picture is asked with what it holds', () => {
        const c = controls();
        c.picture.setReadings(ALL);
        c.style.value = 'shaded';
        c.style.fire('change');
        c.swatch.value = '#AABBCC';
        c.swatch.fire('change');
        c.size.value = '1280x720';
        c.size.fire('change');
        c.degrees[2].value = '90';
        c.degrees[2].fire('change');
        assert.strictEqual(c.changes(), 4);
        assert.deepStrictEqual(c.picture.current, {
            style: 'shaded',
            background: '#aabbcc',
            size: '1280x720',
            turn: [0, 0, 90],
        });
        // Lines is what a picture is unless it says otherwise, so it is not sent.
        c.style.value = 'lines';
        c.style.fire('change');
        assert.strictEqual(c.picture.current.style, undefined);
        assert.strictEqual(c.picture.style, 'lines');
    });

    test('a size typed in is sent once it is one, and one that is not is marked and not sent', () => {
        const c = controls();
        c.picture.setReadings(ALL);
        c.size.value = 'custom';
        c.size.fire('change');
        assert.strictEqual(c.typedSize.hidden, false);
        assert.strictEqual(c.changes(), 0, 'nothing changes until a size is typed');
        c.typedSize.value = 'wide';
        c.typedSize.fire('change');
        assert.ok(c.typedSize.classList.contains('invalid'));
        assert.strictEqual(c.changes(), 0);
        c.typedSize.value = ' 1600 × 900 ';
        c.typedSize.fire('change');
        assert.strictEqual(c.changes(), 1);
        assert.strictEqual(c.picture.current.size, '1600x900');
        assert.strictEqual(c.size.value, 'custom');
        // The same size again is no change.
        c.typedSize.value = '1600x900';
        c.typedSize.fire('change');
        assert.strictEqual(c.changes(), 1);
        assert.strictEqual(sizeOf('0x10'), undefined);
        assert.strictEqual(sizeOf('640X480'), '640x480');
    });

    test('a turn back to nothing is reported as no turn, and one that is not a number is not sent', () => {
        const c = controls();
        c.picture.setReadings(ALL);
        c.degrees[0].value = '45';
        c.degrees[0].fire('change');
        assert.deepStrictEqual(c.picture.current.turn, [45, 0, 0]);
        c.degrees[0].value = 'x';
        c.degrees[0].fire('change');
        assert.ok(c.degrees[0].classList.contains('invalid'));
        assert.strictEqual(c.changes(), 1);
        c.degrees[0].value = '0';
        c.degrees[0].fire('change');
        assert.strictEqual(c.changes(), 2);
        assert.strictEqual(c.picture.current.turn, undefined);
    });

    test('a control that does not work is disabled, says why, and what it holds is kept but not sent', () => {
        const c = controls();
        const reads = new TypeReads(BUILT_IN);
        c.picture.setReadings(ALL);
        c.size.value = '854x480';
        c.size.fire('change');
        c.swatch.value = '#000000';
        c.swatch.fire('change');
        // The SVG is shown: it reads a turn, and no size or background.
        const instead = { type: 'png', how: 'choose Shaded to show it' };
        c.picture.setReadings({
            style: reads.reading('png', 'style'),
            background: reads.reading('svg', 'background', instead),
            size: reads.reading('svg', 'size', instead),
            turn: reads.reading('svg', 'turn', instead),
        });
        assert.strictEqual(c.size.disabled, true);
        assert.strictEqual(c.swatch.disabled, true);
        assert.strictEqual(c.degrees[0].disabled, false);
        assert.strictEqual(c.style.disabled, false);
        assert.strictEqual(
            c.rows[2].title,
            'SVG (//builtin/render) does not read --size; PNG (//builtin/render) does: choose Shaded to show it',
        );
        assert.ok(c.rows[2].classList.contains('disabled'));
        assert.deepStrictEqual(c.picture.current, {});
        // Shown as a PNG again, the size and the background chosen come back.
        c.picture.setReadings(ALL);
        assert.deepStrictEqual(c.picture.current, { background: '#000000', size: '854x480' });
        assert.strictEqual(c.size.value, '854x480');
    });

    test('until the daemon has said what the type reads, every control says so', () => {
        const c = controls();
        c.picture.setReadings({
            style: ASKING_READS,
            background: ASKING_READS,
            size: ASKING_READS,
            turn: ASKING_READS,
        });
        for (const row of c.rows) {
            assert.strictEqual(row.title, ASKING_READS);
        }
        assert.strictEqual(c.style.disabled, true);
    });

    test("Default puts back the type's background, Reset everything, and a new object forgets only its turn", () => {
        const c = controls();
        c.picture.setReadings(ALL);
        assert.strictEqual(c.backgroundDefault.disabled, true, 'nothing to put back yet');
        assert.strictEqual(c.reset.disabled, true);
        c.swatch.value = '#123456';
        c.swatch.fire('change');
        assert.strictEqual(c.backgroundDefault.disabled, false);
        c.backgroundDefault.fire('click');
        assert.strictEqual(c.picture.current.background, undefined);
        assert.strictEqual(c.changes(), 2);

        c.style.value = 'shaded';
        c.style.fire('change');
        c.degrees[1].value = '30';
        c.degrees[1].fire('change');
        c.picture.forgetTurn();
        assert.deepStrictEqual(c.picture.current, { style: 'shaded' });
        assert.strictEqual(c.degrees[1].value, '0');

        c.reset.fire('click');
        assert.deepStrictEqual(c.picture.current, {});
        assert.strictEqual(c.style.value, 'lines');
    });
});
