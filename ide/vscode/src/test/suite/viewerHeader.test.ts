//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The object header of the Digital Thread, the two drawers under it, and what
// the Requirements tab opens with.
//
// What an object is, what it declares and what 'pc info' says of it are the
// daemon's ('describe.object', 'params.object', 'info.object'). What is pinned
// here is this side's: how the row spells the object, which toggle applies and
// what it says when it does not, that one drawer is open at a time and is
// remembered, which control a declaration is set with, that nothing is applied
// until Apply or Enter, and which groups each kind of thing has.
//

// The keys of what the daemon sends are the JSON-RPC's own.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';

import {
    ParameterDeclaration,
    assignments,
    controlOf,
    declaredName,
    differing,
    differingFields,
    objectReference,
    sameValue,
    typeLine,
    valueText,
    valueTexts,
} from '../../common/objectParams';
import {
    DescriptionEdit,
    DescriptionView,
    captionOf,
    imagePaths,
    thumbnailOf,
    withoutImage,
} from '../../webview/describe';
import { DESCRIBED_HERE, DetailsDrawer, propertiesOf, propertyRows } from '../../webview/detailsDrawer';
import { ICON_FILES, KIND_ICONS, KIND_LABELS } from '../../webview/kindIcons';
import {
    HEADER_IDS,
    ObjectDescription,
    REQUIRED_KINDS,
    isHeaderId,
    isSecondaryGroup,
    panelGroups,
} from '../../webview/messages';
import {
    Drawer,
    HeaderModel,
    ObjectHeader,
    PARAMETRIC_KINDS,
    afterClick,
    drawnDrawer,
    pathOf,
    referenceOf,
    toggleStates,
    valueChips,
} from '../../webview/objectHeader';
import { ParametersDrawer, isPending, statusLine } from '../../webview/parametersDrawer';
import { RequirementsView } from '../../webview/requirements';

/** Just enough of an element for 'dom.ts' and the header's modules. */
class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public id = '';
    public hidden = false;
    public disabled = false;
    public checked = false;
    public type = '';
    public value = '';
    public min = '';
    public max = '';
    public step = '';
    public src = '';
    public alt = '';
    public rows = 0;
    public tabIndex = -1;
    public spellcheck = true;
    public parent: FakeElement | undefined;
    public readonly attributes: Record<string, string> = {};
    public readonly listeners: Record<string, ((event: unknown) => void)[]> = {};
    public static active: FakeElement | undefined;

    public readonly classList = {
        add: (...names: string[]) => {
            const classes = new Set(this.className.split(' ').filter((name) => name.length > 0));
            names.forEach((name) => classes.add(name));
            this.className = Array.from(classes).join(' ');
        },
        remove: (...names: string[]) => {
            this.className = this.className
                .split(' ')
                .filter((name) => name.length > 0 && !names.includes(name))
                .join(' ');
        },
    };

    constructor(public readonly tagName: string) {}

    public addEventListener(event: string, listener: (event: unknown) => void): void {
        (this.listeners[event] ??= []).push(listener);
    }

    /** What a person does: a click, typing into a field, or a key. */
    public fire(event: string, details: Record<string, unknown> = {}): void {
        const said = { preventDefault: () => undefined, stopPropagation: () => undefined, ...details };
        (this.listeners[event] ?? []).forEach((listener) => listener(said));
    }

    public focus(): void {
        FakeElement.active = this;
    }

    public appendChild(child: FakeElement): FakeElement {
        child.parent = this;
        this.children.push(child);
        return child;
    }

    public replaceChildren(): void {
        this.children.length = 0;
    }

    public contains(node: FakeElement | undefined): boolean {
        for (let each = node; each !== undefined; each = each.parent) {
            if (each === this) {
                return true;
            }
        }
        return false;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }
}

function descendants(root: FakeElement): FakeElement[] {
    return root.children.flatMap((child) => [child, ...descendants(child)]);
}

/** Every element under 'root' whose class list holds 'className', in the order drawn. */
function find(root: FakeElement, className: string): FakeElement[] {
    return descendants(root).filter((node) => node.className.split(' ').includes(className));
}

function tagged(root: FakeElement, tag: string): FakeElement[] {
    return descendants(root).filter((node) => node.tagName === tag);
}

/** The text of an element and of everything in it. */
function said(node: FakeElement): string {
    return node.textContent + node.children.map(said).join('');
}

/** The element under 'root' that is called 'label' to whoever cannot see it. */
function labelled(root: FakeElement, label: string): FakeElement {
    const found = descendants(root).find((node) => node.attributes['aria-label'] === label);
    assert.ok(found, `nothing is called '${label}'`);
    return found;
}

function button(root: FakeElement, text: string): FakeElement {
    const found = tagged(root, 'button').find((node) => said(node) === text);
    assert.ok(found, `there is no button '${text}'`);
    return found;
}

const element = (tag = 'div') => new FakeElement(tag) as unknown as HTMLElement;
const fake = (node: HTMLElement) => node as unknown as FakeElement;

const DECLARED: ParameterDeclaration[] = [
    { name: 'thickness', type: 'float', default: 5.0, min: 1, max: 10, desc: 'How thick the plate is' },
    { name: 'flat', type: 'bool', default: false },
    { name: 'style', type: 'string', enum: ['plain', 'ribbed', 'boxed'], default: 'plain' },
    { name: 'finish', type: 'string', enum: ['raw', 'anodized', 'powder-coated', 'painted', 'zinc'], default: 'raw' },
    { name: 'holes', type: 'int', default: 2 },
    { name: 'ratio', type: 'float', default: 0.5 },
    { name: 'label', type: 'string', default: '' },
    { name: 'pattern', type: 'array', default: [10, 20] },
];

function part(over: Partial<HeaderModel> = {}): HeaderModel {
    return {
        kind: 'part',
        package: '//pub/demo',
        name: 'bracket',
        declared: DECLARED,
        applied: valueTexts(DECLARED, undefined),
        ...over,
    };
}

function described(over: Partial<ObjectDescription> = {}): ObjectDescription {
    return {
        object: '//pub/demo:bracket',
        kind: 'part',
        name: 'bracket',
        package: '//pub/demo',
        type: 'cadquery',
        config: { type: 'cadquery', item_path: '/w/demo/bracket.py' },
        declared_in: '/w/demo/partcad.yaml',
        desc: 'Holds a shelf',
        images: [],
        editable: null,
        ...over,
    };
}

suite("The Digital Thread's object header", () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
            createElementNS: (_: string, tagName: string) => new FakeElement(tagName),
            createTextNode: (text: string) => Object.assign(new FakeElement('#text'), { textContent: text }),
            get activeElement() {
                return FakeElement.active;
            },
        };
    });

    setup(() => {
        FakeElement.active = undefined;
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    suite('how an object is spelled', () => {
        test('a value is written as its field holds it', () => {
            assert.strictEqual(valueText('float', 5), '5.0');
            assert.strictEqual(valueText('float', 6.5), '6.5');
            assert.strictEqual(valueText('float', '7'), '7.0');
            assert.strictEqual(valueText('int', 2), '2');
            assert.strictEqual(valueText('bool', true), 'true');
            assert.strictEqual(valueText('bool', 'false'), 'false');
            assert.strictEqual(valueText('array', [10, 20]), '10,20');
            assert.strictEqual(valueText('string', undefined), '');
            // What is typed and is no number is left as typed: the daemon reads it.
            assert.strictEqual(valueText('float', 'wide'), 'wide');
        });

        test('only what differs from its default is said', () => {
            const shownWith = { thickness: 6.5, flat: true, holes: 2, pattern: [1] };
            const texts = valueTexts(DECLARED, shownWith);
            assert.deepStrictEqual(differing(DECLARED, texts), { thickness: '6.5', flat: 'true', pattern: '1' });
            assert.deepStrictEqual(differingFields(DECLARED, texts), { thickness: '6.5', flat: 'true' });
            // As typed, and a flag as the boolean it is. An array is no field's to
            // set, so it is sent as the list the object was shown with: left
            // out, the object would be built again with its default.
            assert.deepStrictEqual(assignments(DECLARED, texts, shownWith), {
                thickness: '6.5',
                flat: true,
                pattern: [1],
            });
            assert.deepStrictEqual(assignments(DECLARED, valueTexts(DECLARED, undefined), {}), {});
        });

        test('an array is compared as the list it is, not as the text it is written with', () => {
            const declared = [{ name: 'tags', type: 'array', default: ['a,b'] }];
            const shownWith = { tags: ['a', 'b'] };
            // Both are written 'a,b', and they are two lists.
            const texts = valueTexts(declared, shownWith);
            assert.deepStrictEqual(assignments(declared, texts, shownWith), { tags: ['a', 'b'] });
            assert.deepStrictEqual(assignments(declared, texts, { tags: ['a,b'] }), {});
        });

        test('two spellings of one number are one value, and it is still sent as typed', () => {
            assert.ok(sameValue('float', '5', '5.0'));
            assert.ok(sameValue('int', '2', '2.0'));
            assert.ok(!sameValue('float', '5', '5.5'));
            assert.ok(!sameValue('string', '5', '5.0'));
            assert.ok(!sameValue('float', '', '0'));
            const texts = { ...valueTexts(DECLARED, undefined), thickness: '5' };
            assert.deepStrictEqual(differing(DECLARED, texts), {});
            assert.ok(!isPending(DECLARED, texts, valueTexts(DECLARED, undefined)));
            assert.deepStrictEqual(assignments(DECLARED, { ...texts, thickness: '6.50' }), { thickness: '6.50' });
        });

        test("the reference is what 'pc' takes, parameters included and sorted", () => {
            assert.strictEqual(objectReference('part', '//pub/demo', 'bracket', {}), '//pub/demo:bracket');
            // Until the daemon has said what is declared, the name is kept as it was shown.
            assert.strictEqual(objectReference('part', '//pub/demo', 'bracket;t=6.5'), '//pub/demo:bracket;t=6.5');
            assert.strictEqual(
                referenceOf(part({ name: 'bracket;thickness=6.5', declared: undefined, applied: undefined })),
                '//pub/demo:bracket;thickness=6.5',
            );
            assert.strictEqual(
                referenceOf(part({ applied: valueTexts(DECLARED, { pattern: [1, 2] }) })),
                '//pub/demo:bracket;pattern=1,2',
            );
            assert.strictEqual(
                objectReference('part', '//pub/demo', 'bracket;anything=1', { thickness: '6.5', flat: 'true' }),
                '//pub/demo:bracket;flat=true,thickness=6.5',
            );
            assert.strictEqual(objectReference('package', '//pub/demo', '//pub/demo'), '//pub/demo');
            assert.strictEqual(objectReference('part', null, 'shape', {}), 'shape');
            assert.strictEqual(declaredName('bracket;thickness=6.5'), 'bracket');
            assert.strictEqual(
                referenceOf(part({ applied: valueTexts(DECLARED, { thickness: 6.5 }) })),
                '//pub/demo:bracket;thickness=6.5',
            );
        });

        test('the path is the package and the name, and a package is its whole name', () => {
            assert.deepStrictEqual(pathOf(part({ name: 'bracket;thickness=6.5' })), {
                package: '//pub/demo',
                name: 'bracket',
            });
            assert.deepStrictEqual(pathOf({ kind: 'package', package: '//pub/demo', name: '//pub/demo' }), {
                package: undefined,
                name: '//pub/demo',
            });
        });

        test('a chip is drawn per value that is not its default', () => {
            assert.deepStrictEqual(valueChips(part()), []);
            assert.deepStrictEqual(valueChips(part({ applied: valueTexts(DECLARED, { thickness: 6.5 }) })), [
                { name: 'thickness', text: '6.5' },
            ]);
            // Nothing is known of the values until the daemon has said what is declared.
            assert.deepStrictEqual(valueChips(part({ declared: undefined, applied: undefined })), []);
        });
    });

    suite('the kind chip', () => {
        test('every kind the panel shows has a name and an icon', () => {
            const kinds = [...REQUIRED_KINDS, 'interface', 'color', 'material', 'finish'];
            for (const kind of kinds) {
                assert.ok(KIND_ICONS[kind], `${kind} has no icon`);
                assert.strictEqual(KIND_LABELS[kind], KIND_LABELS[kind]?.toUpperCase(), `${kind} is not in capitals`);
            }
            assert.deepStrictEqual(Object.keys(KIND_LABELS).sort(), kinds.slice().sort());
        });

        test("an icon the Explorer draws from a file is that file's", () => {
            const resources = path.join(__dirname, '..', '..', '..', 'resources');
            for (const [kind, file] of Object.entries(ICON_FILES)) {
                // The dark theme's file: the light one is the same picture, its path written out otherwise.
                const svg = fs.readFileSync(path.join(resources, 'dark', file), 'utf8');
                assert.ok(svg.includes(` d="${KIND_ICONS[kind].path}"`), `${kind} is not dark/${file}`);
                assert.ok(svg.includes(`viewBox="${KIND_ICONS[kind].viewBox}"`), `${kind}: the box of ${file}`);
                assert.strictEqual(svg.includes('fill-rule="evenodd"'), KIND_ICONS[kind].evenOdd === true, kind);
                assert.ok(fs.existsSync(path.join(resources, 'light', file)), `${kind}: no light/${file}`);
            }
        });
    });

    suite('the toggles', () => {
        test('a toggle that does not apply is disabled and says why', () => {
            const shape = toggleStates({ kind: 'part', package: null, name: 'shape' });
            assert.ok(shape.parameters.disabled && shape.details.disabled);
            assert.match(shape.parameters.hint, /belongs to no package/);
            assert.strictEqual(shape.details.hint, shape.parameters.hint);

            for (const kind of ['software', 'package', 'color', 'material', 'finish']) {
                const states = toggleStates({ kind, package: '//pub/demo', name: 'thing' });
                assert.ok(states.parameters.disabled, kind);
                assert.match(states.parameters.hint, /takes no parameters$/, kind);
                assert.ok(!states.details.disabled, kind);
            }
            assert.strictEqual(
                toggleStates({ kind: 'software', package: '//p', name: 'fw' }).parameters.hint,
                'Software takes no parameters',
            );

            const none = toggleStates(part({ declared: [] }));
            assert.ok(none.parameters.disabled);
            assert.strictEqual(none.parameters.hint, 'This part declares no parameters');

            const asking = toggleStates(part({ declared: undefined }));
            assert.ok(asking.parameters.disabled);
            assert.match(asking.parameters.hint, /^Asking PartCAD/);

            const failed = toggleStates(part({ declared: 'PartCAD is not connected.' }));
            assert.strictEqual(failed.parameters.hint, 'PartCAD is not connected.');
        });

        test('Parameters counts what the object declares', () => {
            const states = toggleStates(part());
            assert.ok(!states.parameters.disabled);
            assert.strictEqual(states.parameters.count, DECLARED.length);
            assert.deepStrictEqual(PARAMETRIC_KINDS, ['part', 'assembly', 'scene', 'sketch', 'interface']);
        });

        test('one drawer at a time, and the open one closes when it is clicked', () => {
            assert.strictEqual(afterClick(undefined, 'parameters'), 'parameters');
            assert.strictEqual(afterClick('parameters', 'details'), 'details');
            assert.strictEqual(afterClick('details', 'details'), undefined);
        });

        test('a drawer the object does not have is not drawn, and stays remembered', () => {
            const software = toggleStates({ kind: 'software', package: '//p', name: 'fw' });
            assert.strictEqual(drawnDrawer('parameters', software), undefined);
            assert.strictEqual(drawnDrawer('details', software), 'details');
            assert.strictEqual(drawnDrawer('parameters', toggleStates(part())), 'parameters');
        });
    });

    suite('the row', () => {
        function header(remembered?: Drawer) {
            const row = element();
            const drawer = element();
            const events: [Drawer | undefined, Drawer | undefined][] = [];
            const copied: string[] = [];
            const view = new ObjectHeader(
                row,
                drawer,
                { onCopy: (text) => copied.push(text), onDrawer: (kept, drawn) => events.push([kept, drawn]) },
                remembered,
            );
            return { view, row: fake(row), drawer: fake(drawer), events, copied };
        }

        test('nothing shown is no row; an object is its chip, its path, a copy button and two toggles', () => {
            const { view, row, drawer, copied } = header();
            assert.ok(row.hidden && drawer.hidden);

            view.show(part({ applied: valueTexts(DECLARED, { thickness: 6.5 }) }));
            assert.ok(!row.hidden);
            assert.strictEqual(said(find(row, 'object-kind-label')[0]), 'PART');
            assert.strictEqual(said(find(row, 'object-package')[0]), '//pub/demo');
            assert.strictEqual(said(find(row, 'object-name')[0]), 'bracket');
            assert.deepStrictEqual(
                find(row, 'object-value').map((chip) => said(chip)),
                ['thickness = 6.5'],
            );
            const toggles = find(row, 'object-toggle');
            assert.deepStrictEqual(
                toggles.map((toggle) => [toggle.attributes['aria-expanded'], toggle.disabled]),
                [
                    ['false', false],
                    ['false', false],
                ],
            );
            assert.strictEqual(said(find(row, 'object-badge')[0]), String(DECLARED.length));

            find(row, 'object-copy')[0].fire('click');
            assert.deepStrictEqual(copied, ['//pub/demo:bracket;thickness=6.5']);

            view.show(undefined);
            assert.ok(row.hidden);
        });

        test('a toggle opens its drawer, the other closes it, and the open one closes itself', () => {
            const { view, row, drawer, events } = header();
            view.show(part());
            const press = (name: Drawer) =>
                find(row, 'object-toggle')
                    .find((toggle) => toggle.id === `object-toggle-${name}`)!
                    .fire('click');

            press('parameters');
            assert.strictEqual(view.drawn, 'parameters');
            assert.ok(!drawer.hidden && !fake(view.paneOf('parameters')).hidden && fake(view.paneOf('details')).hidden);
            assert.strictEqual(find(row, 'object-toggle')[0].attributes['aria-expanded'], 'true');

            press('details');
            assert.strictEqual(view.drawn, 'details');
            assert.ok(fake(view.paneOf('parameters')).hidden && !fake(view.paneOf('details')).hidden);

            press('details');
            assert.strictEqual(view.drawn, undefined);
            assert.ok(drawer.hidden);
            assert.deepStrictEqual(events, [
                ['parameters', 'parameters'],
                ['details', 'details'],
                [undefined, undefined],
            ]);
        });

        test('the drawer is remembered from one object to the next, and across a reload', () => {
            const { view, drawer, events } = header('parameters');
            // What the webview kept: open again on the first object that has it.
            view.show(part());
            assert.strictEqual(view.drawn, 'parameters');

            // Software takes no parameters: nothing is drawn, and it is not forgotten.
            view.show({ kind: 'software', package: '//pub/demo', name: 'firmware' });
            assert.strictEqual(view.drawn, undefined);
            assert.strictEqual(view.open, 'parameters');
            assert.ok(drawer.hidden);

            view.show(part({ name: 'plate' }));
            assert.strictEqual(view.drawn, 'parameters');
            assert.deepStrictEqual(
                events.map(([, drawn]) => drawn),
                ['parameters', undefined, 'parameters'],
            );
        });

        test('a value chip opens the Parameters drawer', () => {
            const { view, row } = header();
            view.show(part({ applied: valueTexts(DECLARED, { thickness: 6.5 }) }));
            find(row, 'object-value')[0].fire('click');
            assert.strictEqual(view.drawn, 'parameters');
            // And leaves it open when it already is.
            find(row, 'object-value')[0].fire('click');
            assert.strictEqual(view.drawn, 'parameters');
        });

        test('a disabled toggle does nothing, and says why in its tooltip', () => {
            const { view, row } = header();
            view.show({ kind: 'part', package: null, name: 'shape' });
            const toggles = find(row, 'object-toggle');
            assert.ok(toggles.every((toggle) => toggle.disabled && /no package/.test(toggle.title)));
            toggles[0].fire('click');
            assert.strictEqual(view.drawn, undefined);
        });
    });

    suite('the Parameters drawer', () => {
        test('the control is chosen by the declaration', () => {
            const control = (name: string) => controlOf(DECLARED.find((each) => each.name === name)!);
            assert.strictEqual(control('flat'), 'checkbox');
            // Up to four short values are a segmented choice; more, or longer, a list.
            assert.strictEqual(control('style'), 'segmented');
            assert.strictEqual(control('finish'), 'select');
            assert.strictEqual(controlOf({ name: 'x', type: 'string', enum: ['a-rather-long-value', 'b'] }), 'select');
            // Both bounds make a slider; otherwise a number field or a decimal text field.
            assert.strictEqual(control('thickness'), 'slider');
            assert.strictEqual(controlOf({ name: 'x', type: 'float', min: 1 }), 'decimal');
            assert.strictEqual(control('holes'), 'number');
            assert.strictEqual(control('ratio'), 'decimal');
            assert.strictEqual(control('label'), 'text');
            assert.strictEqual(control('pattern'), 'array');
        });

        test('the muted line says the type and the bounds', () => {
            assert.strictEqual(typeLine(DECLARED[0]), 'float · 1 – 10');
            assert.strictEqual(typeLine({ name: 'x', type: 'int', min: 0 }), 'int · ≥ 0');
            assert.strictEqual(typeLine(DECLARED[2]), 'string · one of 3');
        });

        test('the status line counts what differs, and Apply waits for something to apply', () => {
            const defaults = valueTexts(DECLARED, undefined);
            assert.strictEqual(statusLine(DECLARED, defaults), 'All 7 are at their defaults');
            const changed = { ...defaults, thickness: '6.5', flat: 'true' };
            assert.strictEqual(statusLine(DECLARED, changed), '2 of 7 differ from the defaults');
            assert.ok(!isPending(DECLARED, defaults, defaults));
            assert.ok(isPending(DECLARED, changed, defaults));
            assert.ok(!isPending(DECLARED, changed, changed));
        });

        function drawer() {
            const root = element();
            const applied: Record<string, string | boolean | unknown[]>[] = [];
            const view = new ParametersDrawer(root, { onApply: (values) => applied.push(values) });
            return { view, root: fake(root), applied };
        }

        test('a list shown after one written the same way is the one Apply sends', () => {
            const declared = [
                { name: 'tags', type: 'array', default: ['a,b'] },
                { name: 'width', type: 'int', default: 1 },
            ];
            const { view, root, applied } = drawer();
            view.show('bracket', declared, { tags: ['a,b'], width: 1 });
            // Written 'a,b' as well, so nothing is drawn again -- and it is another list.
            view.show('bracket', declared, { tags: ['a', 'b'], width: 1 });
            const width = labelled(root, 'width');
            width.value = '2';
            width.fire('input');
            button(root, 'Apply').fire('click');
            assert.deepStrictEqual(applied, [{ width: '2', tags: ['a', 'b'] }]);
        });

        test('nothing is applied until Apply is pressed, and Apply sends what differs as typed', () => {
            const { view, root, applied } = drawer();
            view.show('bracket', DECLARED, undefined);
            const apply = button(root, 'Apply');
            assert.ok(apply.disabled, 'nothing differs from what is shown');

            const thickness = labelled(root, 'thickness');
            thickness.value = '6.50';
            thickness.fire('input');
            const flat = labelled(root, 'flat');
            flat.checked = true;
            flat.fire('change');
            assert.deepStrictEqual(applied, [], 'a field changed shows nothing again');
            assert.ok(!apply.disabled);
            assert.strictEqual(said(find(root, 'parameters-status')[0]), '2 of 7 differ from the defaults');
            assert.deepStrictEqual(
                find(root, 'modified').map((cell) => said(find(cell, 'parameter-name')[0])),
                ['thickness', 'flat'],
            );

            apply.fire('click');
            // Sent as typed, not as a number read here; a flag as the boolean it is.
            assert.deepStrictEqual(applied, [{ thickness: '6.50', flat: true }]);
            assert.ok(apply.disabled, 'while it is applied');
            assert.strictEqual(said(apply), 'Applying…');
            // The fields still hold what was typed: 'pc ide state' says so.
            assert.strictEqual(view.values.thickness, '6.50');
        });

        test('Enter in a field applies, and does nothing where nothing differs', () => {
            const { view, root, applied } = drawer();
            view.show('bracket', DECLARED, undefined);
            const holes = labelled(root, 'holes');
            holes.fire('keydown', { key: 'Enter' });
            assert.deepStrictEqual(applied, []);
            holes.value = '4';
            holes.fire('input');
            holes.fire('keydown', { key: 'a' });
            assert.deepStrictEqual(applied, []);
            holes.fire('keydown', { key: 'Enter' });
            assert.deepStrictEqual(applied, [{ holes: '4' }]);
        });

        test('a slider and its number field are kept in step', () => {
            const { view, root } = drawer();
            view.show('bracket', DECLARED, undefined);
            const slider = labelled(root, 'thickness, as a slider');
            const field = labelled(root, 'thickness');
            assert.deepStrictEqual([slider.type, slider.min, slider.max], ['range', '1', '10']);
            assert.strictEqual(field.value, '5.0');
            slider.value = '8';
            slider.fire('input');
            assert.strictEqual(field.value, '8.0');
            field.value = '3.5';
            field.fire('input');
            assert.strictEqual(slider.value, '3.5');
            assert.strictEqual(view.values.thickness, '3.5');
        });

        test('a segmented choice and a list each set their value', () => {
            const { view, root } = drawer();
            view.show('bracket', DECLARED, undefined);
            const ribbed = tagged(root, 'button').find((each) => said(each) === 'ribbed')!;
            ribbed.fire('click');
            assert.strictEqual(ribbed.attributes['aria-checked'], 'true');
            assert.strictEqual(view.values.style, 'ribbed');
            const finish = labelled(root, 'finish');
            assert.strictEqual(finish.tagName, 'select');
            finish.value = 'painted';
            finish.fire('change');
            assert.strictEqual(view.values.finish, 'painted');
        });

        test('a field that differs has a reset of its own, and Reset all puts every one back', () => {
            const { view, root, applied } = drawer();
            // Shown with a value that is not the default: applied, and still marked.
            view.show('bracket', DECLARED, { thickness: 6.5, style: 'boxed' });
            assert.ok(button(root, 'Apply').disabled);
            const reset = labelled(root, 'Reset thickness to its default');
            assert.ok(!reset.hidden);
            assert.ok(labelled(root, 'Reset holes to its default').hidden);

            reset.fire('click');
            assert.strictEqual(labelled(root, 'thickness').value, '5.0');
            assert.strictEqual(view.values.thickness, '5.0');
            assert.ok(!button(root, 'Apply').disabled, 'it now differs from what is applied');

            button(root, 'Reset all to defaults').fire('click');
            assert.strictEqual(view.values.style, 'plain');
            assert.strictEqual(said(find(root, 'parameters-status')[0]), 'All 7 are at their defaults');
            button(root, 'Apply').fire('click');
            // Nothing differs from the defaults, so the object is asked for with none.
            assert.deepStrictEqual(applied, [{}]);
        });

        test('an array is shown and not edited', () => {
            const { view, root } = drawer();
            view.show('bracket', DECLARED, undefined);
            const cell = find(root, 'parameter').find((each) => said(find(each, 'parameter-name')[0]) === 'pattern')!;
            assert.strictEqual(said(find(cell, 'parameter-array')[0]), '10,20');
            assert.match(said(find(cell, 'parameter-note')[0]), /edited in the declaration/);
            assert.strictEqual(tagged(cell, 'input').length, 0);
            assert.strictEqual(view.values.pattern, '10,20');
        });

        test('the grid is not rebuilt for an answer equal to the one on screen, and is for another', () => {
            const { view, root } = drawer();
            view.show('bracket', DECLARED, undefined);
            const field = labelled(root, 'label');
            field.value = 'typed';
            field.fire('input');

            // Every show asks again: the same answer leaves what is being typed.
            view.show('bracket', DECLARED, undefined);
            assert.strictEqual(labelled(root, 'label'), field);
            assert.strictEqual(view.values.label, 'typed');

            // Shown with other values, the fields start from those.
            view.show('bracket', DECLARED, { label: 'applied' });
            assert.strictEqual(view.values.label, 'applied');
            assert.ok(button(root, 'Apply').disabled);
        });

        test('an array the object was shown with is kept when another value is applied', () => {
            const { view, root, applied } = drawer();
            view.show('bracket', DECLARED, { pattern: [1, 2, 3] });
            const holes = labelled(root, 'holes');
            holes.value = '4';
            holes.fire('input');
            button(root, 'Apply').fire('click');
            assert.deepStrictEqual(applied, [{ holes: '4', pattern: [1, 2, 3] }]);
        });

        test('while a show is on its way the fields wait, and Enter that commits a composition applies nothing', () => {
            const { view, root, applied } = drawer();
            view.show('bracket', DECLARED, undefined);
            const label = labelled(root, 'label');
            label.value = 'か';
            label.fire('input');
            label.fire('keydown', { key: 'Enter', isComposing: true });
            assert.deepStrictEqual(applied, []);
            label.fire('keydown', { key: 'Enter' });
            assert.strictEqual(applied.length, 1);
            const grid = find(root, 'parameters-grid')[0];
            assert.ok(grid.disabled, 'the fields are disabled while it is applied');
            // The show arrives with what was applied, and then the word that it was made.
            view.show('bracket', DECLARED, { label: 'か' });
            view.applyDone();
            assert.ok(!find(root, 'parameters-grid')[0].disabled);
        });

        test('a value applied that the object already has lets go of Apply when the host says it was made', () => {
            const { view, root } = drawer();
            view.show('bracket', DECLARED, { thickness: 6.5 });
            const field = labelled(root, 'thickness');
            field.value = '6.25';
            field.fire('input');
            button(root, 'Apply').fire('click');
            // The same answer as the one on screen draws nothing again; the word that it was made lets go.
            view.show('bracket', DECLARED, { thickness: 6.5 });
            assert.strictEqual(said(button(root, 'Applying…')), 'Applying…');
            view.applyDone();
            assert.strictEqual(said(button(root, 'Apply')), 'Apply');
            // And a word for a show nothing waits for any more changes nothing.
            view.applyDone('late');
            assert.notStrictEqual(said(find(root, 'parameters-status')[0]), 'late');
        });

        test('a show that failed lets go of Apply and says why', () => {
            const { view, root } = drawer();
            view.show('bracket', DECLARED, undefined);
            const holes = labelled(root, 'holes');
            holes.value = '4';
            holes.fire('input');
            button(root, 'Apply').fire('click');
            view.applyDone('It did not build.');
            assert.ok(!button(root, 'Apply').disabled);
            assert.strictEqual(said(find(root, 'parameters-status')[0]), 'It did not build.');
        });
    });

    suite('the Details drawer', () => {
        test('a part says what it is, where it is declared, and offers its types', () => {
            const rows = propertyRows(described({ typeChange: { options: ['cadquery', 'step', 'stl'] } }));
            assert.deepStrictEqual(
                rows.map((row) => row.label),
                ['Kind', 'Type', 'Package', 'Source', 'Declared in'],
            );
            assert.deepStrictEqual(rows[1].options, ['cadquery', 'step', 'stl']);
            assert.deepStrictEqual(rows[2].action, { open: 'package', package: '//pub/demo' });
            assert.deepStrictEqual(rows[3].action, { open: 'source', path: '/w/demo/bracket.py' });
            assert.deepStrictEqual(rows[4].action, { open: 'declaration' });
            // A part has a Requirements tab, which is where its description is.
            assert.ok(!rows.some((row) => row.label === 'Description'));
            assert.strictEqual(propertiesOf(rows).Type, 'cadquery');
        });

        test('a type that cannot be changed here says why, as text', () => {
            const reason = 'It has no file to convert';
            const rows = propertyRows(described({ type: 'basic', typeChange: { reason } }));
            const type = rows.find((row) => row.label === 'Type')!;
            assert.strictEqual(type.options, undefined);
            assert.strictEqual(type.note, reason);
        });

        test('each kind says what the Inspector said of it', () => {
            const labels = (data: Partial<ObjectDescription>) => propertyRows(described(data)).map((row) => row.label);

            assert.deepStrictEqual(
                labels({
                    kind: 'part',
                    type: 'alias',
                    config: { type: 'alias', source: 'bolt', source_resolved: '//pub/std:bolt', package: '//pub/std' },
                }),
                ['Kind', 'Type', 'Package', 'Declared in', 'Target', 'Target package'],
            );
            assert.deepStrictEqual(
                labels({
                    kind: 'software',
                    type: 'raw',
                    config: { type: 'raw', item_path: '/w/demo/firmware.bin', fileHash: 'sha256:abc' },
                }),
                ['Kind', 'Type', 'Package', 'Path', 'Hash', 'Declared in'],
            );
            assert.deepStrictEqual(
                labels({
                    kind: 'package',
                    name: '//pub/demo',
                    package: '//pub',
                    type: 'git',
                    config: {
                        type: 'git',
                        importUrl: 'https://example.com/demo.git',
                        item_path: '/w/demo/partcad.yaml',
                    },
                }),
                ['Kind', 'Type', 'Parent', 'Git', 'Declared in'],
            );
            assert.deepStrictEqual(
                labels({
                    kind: 'color',
                    type: 'color',
                    desc: 'Signal red',
                    config: { type: 'color', display: '#C91A09', manufacturable: false, desc: 'Signal red' },
                }),
                ['Kind', 'Type', 'Package', 'Declared in', 'Display', 'Manufacturable', 'Description'],
            );
            // An interface has no type, and no Requirements tab: its description is here.
            assert.deepStrictEqual(labels({ kind: 'interface', type: null, config: {}, desc: 'A hole' }), [
                'Kind',
                'Package',
                'Declared in',
                'Description',
            ]);
            assert.deepStrictEqual(DESCRIBED_HERE, ['interface', 'color', 'material', 'finish']);
            assert.ok(DESCRIBED_HERE.every((kind) => !REQUIRED_KINDS.includes(kind)));
        });

        function details() {
            const root = element();
            const calls: string[] = [];
            const view = new DetailsDrawer(root, {
                onChangeType: (to) => calls.push(`type ${to}`),
                onOpenPackage: (name) => calls.push(`package ${name}`),
                onOpenSource: (file) => calls.push(`source ${file}`),
                onOpenDeclaration: () => calls.push('declaration'),
                onCopy: (text) => calls.push(`copy ${text}`),
            });
            return { view, root: fake(root), calls };
        }

        test('the Type list converts, waits for the host, and goes back when nothing was converted', () => {
            const { view, root, calls } = details();
            view.show(described({ typeChange: { options: ['cadquery', 'step', 'stl'] } }));
            const select = labelled(root, 'Type');
            assert.strictEqual(select.value, 'cadquery');

            select.value = 'cadquery';
            select.fire('change');
            assert.deepStrictEqual(calls, [], 'its own type is no conversion');

            select.value = 'step';
            select.fire('change');
            assert.deepStrictEqual(calls, ['type step']);
            assert.ok(select.disabled, 'until the host says how it ended');

            view.typeUnchanged(undefined);
            assert.strictEqual(select.value, 'cadquery');
            assert.ok(!select.disabled);
        });

        test('the rows that open something do, and the list is what the state reports', () => {
            const { view, root, calls } = details();
            view.show(described());
            for (const text of ['//pub/demo', '/w/demo/bracket.py', '/w/demo/partcad.yaml']) {
                button(root, text).fire('click');
            }
            assert.deepStrictEqual(calls, ['package //pub/demo', 'source /w/demo/bracket.py', 'declaration']);
            assert.deepStrictEqual(view.properties, {
                Kind: 'Part',
                Type: 'cadquery',
                Package: '//pub/demo',
                Source: '/w/demo/bracket.py',
                'Declared in': '/w/demo/partcad.yaml',
            });
        });

        test('what pc info says is drawn under the command that says it, with what went wrong', () => {
            const { view, root, calls } = details();
            const command = "pc info -P //pub/demo 'bracket;thickness=6.5'";
            view.showInfo({ text: 'CONFIGURATION: {}\nINFO: Volume: 1300.0', command, errors: [] });
            assert.strictEqual(said(tagged(root, 'code')[0]), command);
            assert.strictEqual(said(tagged(root, 'pre')[0]), 'CONFIGURATION: {}\nINFO: Volume: 1300.0');
            button(root, 'Copy').fire('click');
            assert.deepStrictEqual(calls, [`copy ${command}`]);

            view.showInfo({ text: '', command, errors: ['Object //pub/demo:bracket not found'] });
            assert.strictEqual(said(tagged(root, 'pre')[0]), 'Object //pub/demo:bracket not found');
        });
    });

    suite('the description and the images, at the top of the Requirements tab', () => {
        const image = { path: 'images/photo.png', mime: 'image/png', content: 'AAAA' };

        function view() {
            const edits: DescriptionEdit[] = [];
            const calls: string[] = [];
            const description = new DescriptionView({
                onEdit: (edit) => edits.push(edit),
                onAttach: (images) => calls.push(`attach ${images.join(',')}`),
                onOpen: (opened) => calls.push(`open ${opened.path}`),
            });
            return { description, root: fake(description.element), edits, calls };
        }

        test('an image is drawn from its bytes, and one that cannot be is still listed', () => {
            assert.strictEqual(thumbnailOf(image), 'data:image/png;base64,AAAA');
            assert.strictEqual(thumbnailOf({ path: 'docs/drawing.pdf', error: 'it is not a picture' }), undefined);
            assert.strictEqual(captionOf(image), 'photo.png');
            assert.strictEqual(captionOf({ path: 'https://example.com/a/drawing.png' }), 'drawing.png');
            const data = described({ images: [image, { path: 'b.png' }] });
            assert.deepStrictEqual(imagePaths(data), ['images/photo.png', 'b.png']);
            assert.deepStrictEqual(withoutImage(data, 'b.png'), ['images/photo.png']);
        });

        test('the description is edited in a form, saved by the daemon and closed when it is written', () => {
            const { description, root, edits } = view();
            assert.ok(root.hidden);
            description.show(described({ images: [image] }));
            assert.ok(!root.hidden);
            assert.strictEqual(said(find(root, 'describe-text')[0]), 'Holds a shelf');

            labelled(root, 'Edit the description').fire('click');
            const field = labelled(root, 'Description');
            assert.strictEqual(field.tagName, 'textarea');
            assert.strictEqual(field.value, 'Holds a shelf');
            assert.strictEqual(FakeElement.active, field);
            field.value = 'Holds two shelves';
            field.fire('input');
            button(root, 'Save').fire('click');
            assert.deepStrictEqual(edits, [{ desc: 'Holds two shelves' }]);
            assert.ok(button(root, 'Saving…').disabled);

            // Refused: the form stays as typed, saying why.
            description.editFailed('It is a Jinja2 template.');
            assert.strictEqual(labelled(root, 'Description').value, 'Holds two shelves');
            assert.strictEqual(said(find(root, 'requirements-problem')[0]), 'It is a Jinja2 template.');

            button(root, 'Save').fire('click');
            description.edited();
            assert.strictEqual(tagged(root, 'textarea').length, 0);
        });

        test('Cancel and Escape leave it as it was', () => {
            const { description, root, edits } = view();
            description.show(described());
            labelled(root, 'Edit the description').fire('click');
            labelled(root, 'Description').fire('keydown', { key: 'Escape' });
            assert.strictEqual(tagged(root, 'textarea').length, 0);
            labelled(root, 'Edit the description').fire('click');
            button(root, 'Cancel').fire('click');
            assert.strictEqual(tagged(root, 'textarea').length, 0);
            assert.deepStrictEqual(edits, []);
        });

        test('an image opens, is removed, and one is attached', () => {
            const { description, root, edits, calls } = view();
            description.show(described({ images: [image, { path: 'old.png', error: 'it cannot be read' }] }));
            labelled(root, 'Open photo.png').fire('click');
            button(root, 'Attach').fire('click');
            assert.deepStrictEqual(calls, ['open images/photo.png', 'attach images/photo.png,old.png']);
            labelled(root, 'Remove old.png').fire('click');
            assert.deepStrictEqual(edits, [{ images: ['images/photo.png'] }]);
        });

        test('what is drawn again while a change is on its way does not let a second one be sent', () => {
            const { description, root, edits } = view();
            const data = described({ images: [image, { path: 'old.png' }] });
            description.show(data);
            labelled(root, 'Remove old.png').fire('click');
            // Asked again meanwhile, and answered from before the change.
            description.show(data);
            assert.ok(labelled(root, 'Remove photo.png').disabled);
            labelled(root, 'Remove photo.png').fire('click');
            assert.strictEqual(edits.length, 1);
            description.edited();
            assert.ok(!labelled(root, 'Remove photo.png').disabled);
        });

        test('both are read-only, with the reason, where the requirements are', () => {
            const { description, root } = view();
            const reason = "it is an alias of '//pub/std:bolt', and its requirements are what that one requires";
            description.show(described({ editable: reason, images: [image] }));
            assert.strictEqual(tagged(root, 'button').filter((each) => /Edit|Attach|×/.test(said(each))).length, 0);
            const tags = find(root, 'describe-readonly');
            assert.strictEqual(tags.length, 2);
            assert.ok(tags.every((tag) => tag.title.includes(reason)));
        });

        test('software has a description and no images', () => {
            const { description, root } = view();
            description.show(described({ kind: 'software', images: null }));
            assert.deepStrictEqual(
                tagged(root, 'h2').map((heading) => said(heading)),
                ['Description'],
            );
        });

        test('it is above the summary of the tab, however the tab is drawn', () => {
            const pane = element();
            const requirements = new RequirementsView(pane);
            const { description } = view();
            requirements.setLead(description.element);
            description.show(described());

            requirements.setBusy('Asking…');
            assert.strictEqual(fake(pane).children[0], fake(description.element));
            requirements.showError('PartCAD is not connected.');
            assert.strictEqual(fake(pane).children[0], fake(description.element));
            requirements.show(
                {
                    object: '//pub/demo:bracket',
                    kind: 'part',
                    defined: false,
                    verified: false,
                    features: [],
                    requirements: [],
                },
                false,
            );
            assert.strictEqual(fake(pane).children[0], fake(description.element));
            assert.ok(fake(pane).children.length > 1);
        });
    });

    suite('which groups each kind has', () => {
        test('software is Requirements and Operations, and opens on Requirements', () => {
            assert.deepStrictEqual(panelGroups('software'), ['requirements', 'operations']);
            assert.ok(!isSecondaryGroup('software', 'requirements'));
            assert.ok(isSecondaryGroup('part', 'requirements'));
            assert.ok(!isSecondaryGroup('part', 'design'));
        });

        test('the other kinds have what they had', () => {
            const whole = ['requirements', 'design', 'analysis', 'manufacturing', 'qualification', 'operations'];
            assert.deepStrictEqual(panelGroups('part'), whole);
            assert.deepStrictEqual(panelGroups('assembly'), whole);
            assert.deepStrictEqual(panelGroups('scene'), whole);
            assert.deepStrictEqual(panelGroups('sketch'), ['requirements', 'design', 'operations']);
            assert.deepStrictEqual(panelGroups('interface'), ['design', 'operations']);
            assert.deepStrictEqual(panelGroups('package'), ['requirements', 'contents', 'operations']);
            for (const kind of ['color', 'material', 'finish']) {
                assert.deepStrictEqual(panelGroups(kind), ['design']);
            }
            // An empty panel has the strip of an object, with nothing to require.
            assert.deepStrictEqual(panelGroups(undefined), whole.slice(1));
        });

        test("the header's questions are no tab's", () => {
            assert.deepStrictEqual([...HEADER_IDS], ['header', 'parameters', 'details', 'description']);
            assert.ok(isHeaderId('details') && !isHeaderId('3d') && !isHeaderId('requirements'));
        });
    });
});
