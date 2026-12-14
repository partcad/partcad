//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// From an Explorer row to its declaration in `partcad.yaml` (a double-click, or
// "Go to Declaration"), and from a declaration to the file its object is made
// from (a link, followed with Ctrl+click, that does what "Edit" does).
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';

import { removeTemporary } from './temporary';

import { CONVERT_TARGETS } from '../../conversions';
import { DOUBLE_CLICK_MS, DoubleClicks, EXPLORER_CLICK, rowKey } from '../../explorerClicks';
import {
    EDIT_OBJECT_SOURCE,
    PackageConfigLinks,
    SHOW_OBJECT,
    declarationOf,
    goToDeclaration,
    sourceLinks,
} from '../../packageConfigNavigation';
import {
    EDITABLE_SOURCES,
    ITEM_TYPE_ASSEMBLY,
    ITEM_TYPE_BROKEN,
    ITEM_TYPE_COLOR,
    ITEM_TYPE_PACKAGE,
    ITEM_TYPE_PART,
    ITEM_TYPE_SCENE,
    ITEM_TYPE_SKETCH,
    PartcadItem,
} from '../../PartcadItem';
import { PART_TYPE_CHOICES } from '../../partTypes';

const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'package.json'), 'utf8'));

/** The lines of a file, joined as a file is. */
function file(...lines: string[]): string {
    return lines.join('\n');
}

const PACKAGE = file(
    'name: //pub/example',
    'dependencies:',
    '  pub:',
    '    type: git',
    '    url: https://github.com/partcad/partcad-index.git',
    'parts:',
    '  cube:',
    '    type: cadquery',
    '  bracket:',
    '    type: build123d',
    '    path: src/bracket.py',
    '  housing:',
    '    type: step',
    '  knob:',
    '    type: scad',
    '    path: "{{ knob_file }}"',
    'sketches:',
    '  outline:',
    '    type: build123d',
    '  logo:',
    '    type: svg',
    '    path: art/logo.svg',
    '  circle:',
    '    type: basic',
    'assemblies:',
    '  robot:',
    '    type: assy',
    'scenes:',
    '  world:',
    '    type: sim-gazebo:world',
    'colors:',
    '  red:',
    '    display: "#C91A09"',
);

suite('Getting around partcad.yaml', () => {
    test('an object is declared in its package, in the section of its kind', () => {
        assert.deepStrictEqual(declarationOf({ itemType: ITEM_TYPE_PART, name: 'cube', pkg: '//' }), {
            pkg: '//',
            section: 'parts',
            name: 'cube',
        });
        assert.deepStrictEqual(
            declarationOf({ itemType: ITEM_TYPE_COLOR, name: 'red', pkg: '//pub/x' })?.section,
            'colors',
        );
        // One that could not be loaded keeps its kind as its type.
        assert.deepStrictEqual(
            declarationOf({ itemType: ITEM_TYPE_BROKEN, name: 'gone', pkg: '//', config: { type: 'assembly' } })
                ?.section,
            'assemblies',
        );
    });

    test('a package is declared in the package it is listed under, as a dependency', () => {
        assert.deepStrictEqual(declarationOf({ itemType: ITEM_TYPE_PACKAGE, name: '//pub', pkg: '//' }), {
            pkg: '//',
            section: 'dependencies',
            name: 'pub',
        });
        assert.deepStrictEqual(
            declarationOf({ itemType: ITEM_TYPE_PACKAGE, name: '//pub/std/metric', pkg: '//pub/std' })?.name,
            'metric',
        );
        // The row that goes back to the workspace's package is listed under nothing.
        assert.strictEqual(declarationOf({ itemType: ITEM_TYPE_PACKAGE, name: '//', pkg: '' }), undefined);
    });

    test('every row is clicked through one command that hands it the row, and the row keeps what it does', () => {
        const part = new PartcadItem(
            undefined,
            'cube',
            '//',
            { name: 'cube', type: 'step' },
            undefined,
            ITEM_TYPE_PART,
        );
        assert.strictEqual(part.command?.command, EXPLORER_CLICK);
        assert.strictEqual(part.command?.arguments?.[0], part);
        assert.strictEqual(part.open?.command, 'partcad.inspectPart');
        const broken = new PartcadItem(
            undefined,
            'gone',
            '//',
            { name: 'gone', type: 'part', desc: 'no such type' },
            undefined,
            ITEM_TYPE_BROKEN,
        );
        assert.strictEqual(broken.open?.command, 'partcad.showBrokenItem');
    });

    test('every row has an id of its own, a name broken as two kinds included', () => {
        const row = (name: string, type: string, itemType: string) =>
            new PartcadItem(undefined, name, '//', { name, type }, undefined, itemType);
        const ids = [
            row('body', 'part', ITEM_TYPE_BROKEN).id,
            row('body', 'assembly', ITEM_TYPE_BROKEN).id,
            row('body', 'step', ITEM_TYPE_PART).id,
        ];
        assert.strictEqual(new Set(ids).size, ids.length);
        // And the same row made again is the same row: what 'reveal' finds it by.
        assert.strictEqual(row('body', 'part', ITEM_TYPE_BROKEN).id, ids[0]);
    });

    test('a double-click is a second click on the same row soon enough after the first', () => {
        let now = 0;
        const clicks = new DoubleClicks(DOUBLE_CLICK_MS, () => now);
        const cube = rowKey({ itemType: ITEM_TYPE_PART, pkg: '//', name: 'cube' });
        const plate = rowKey({ itemType: ITEM_TYPE_PART, pkg: '//', name: 'plate' });
        assert.ok(!clicks.second(cube));
        now += DOUBLE_CLICK_MS - 100;
        assert.ok(clicks.second(cube));
        // A third click starts over.
        now += 50;
        assert.ok(!clicks.second(cube));
        // Another row is a click of its own.
        now += 50;
        assert.ok(!clicks.second(plate));
        // Too late is two clicks.
        now += DOUBLE_CLICK_MS + 1;
        assert.ok(!clicks.second(plate));
        // The same name in another package is another row.
        now += 10;
        assert.ok(!clicks.second(rowKey({ itemType: ITEM_TYPE_PART, pkg: '//other', name: 'plate' })));
    });

    test('the click and the way to a declaration are paused while another application has the package', () => {
        const commands: { command: string; enablement?: string }[] = manifest.contributes.commands;
        for (const command of [EXPLORER_CLICK, 'partcad.goToDeclaration']) {
            assert.strictEqual(
                commands.find((entry) => entry.command === command)?.enablement,
                '!partcad.editingExternally',
                command,
            );
            // Neither has anything to act on without a row.
            assert.ok(
                manifest.contributes.menus.commandPalette.some(
                    (entry: { command: string; when?: string }) => entry.command === command && entry.when === 'false',
                ),
                command,
            );
        }
    });

    test('a link is on the path a declaration writes, or on its name when that is what the file is called', () => {
        const links = sourceLinks(PACKAGE, '/w', () => undefined);
        assert.deepStrictEqual(
            links.map((link) => [link.kind, link.name, link.file, link.span.line, link.span.start, link.span.end]),
            [
                [ITEM_TYPE_ASSEMBLY, 'robot', path.join('/w', 'robot.assy'), 25, 2, 7],
                [ITEM_TYPE_PART, 'cube', path.join('/w', 'cube.py'), 6, 2, 6],
                [ITEM_TYPE_PART, 'bracket', path.resolve('/w', 'src/bracket.py'), 10, 10, 24],
                // A build123d sketch is edited as a part's script is.
                [ITEM_TYPE_SKETCH, 'outline', path.join('/w', 'outline.py'), 17, 2, 9],
                [ITEM_TYPE_SKETCH, 'logo', path.resolve('/w', 'art/logo.svg'), 21, 10, 22],
            ],
        );
    });

    test("the Explorer's listing says what the text cannot", () => {
        const listing = new Map<string, { type?: string; itemPath?: string }>([
            ['part:knob', { type: 'scad', itemPath: '/w/knobs/knob.scad' }],
            ['scene:world', { type: 'sim-gazebo:world', itemPath: '/w/world.sdf' }],
        ]);
        const links = sourceLinks(PACKAGE, '/w', (kind, name) => listing.get(`${kind}:${name}`));
        const byName = Object.fromEntries(links.map((link) => [link.name, link]));
        // A path written as an expression is the file PartCAD rendered it to,
        // and still on the path as written.
        assert.strictEqual(byName.knob.file, '/w/knobs/knob.scad');
        assert.strictEqual(byName.knob.span.line, 15);
        // A format a plugin implements has its extension declared there.
        assert.strictEqual(byName.world.file, '/w/world.sdf');
        assert.strictEqual(byName.world.kind, ITEM_TYPE_SCENE);
        // Nothing "Edit" would not open.
        assert.ok(!('housing' in byName) && !('circle' in byName) && !('red' in byName));
    });

    test('the type comes from the listing where the text writes it as an expression', () => {
        const text = file('parts:', '  cube:', '    type: "{{ kind }}"');
        assert.deepStrictEqual(
            sourceLinks(text, '/w', () => undefined),
            [],
        );
        assert.strictEqual(sourceLinks(text, '/w', () => ({ type: 'cadquery' }))[0]?.file, path.join('/w', 'cube.py'));
    });

    test('a file an object is read from by default has the extension PartCAD gives its type', () => {
        // Each copy of an extension here against the copy PartCAD's own tables
        // are held to: the part types, and what the conversions write.
        const partExtension = (type: string) => PART_TYPE_CHOICES.find((choice) => choice.kind === type)?.extensions[0];
        for (const [type, extension] of Object.entries(EDITABLE_SOURCES[ITEM_TYPE_PART])) {
            assert.strictEqual(extension, partExtension(type), type);
        }
        for (const [type, extension] of Object.entries(EDITABLE_SOURCES[ITEM_TYPE_SKETCH])) {
            const written = CONVERT_TARGETS.sketch.find((target) => target.type === type)?.extension;
            assert.strictEqual(extension, written ?? partExtension(type), type);
        }
        for (const kind of [ITEM_TYPE_ASSEMBLY, ITEM_TYPE_SCENE]) {
            for (const [type, extension] of Object.entries(EDITABLE_SOURCES[kind])) {
                if (extension !== undefined) {
                    assert.strictEqual(
                        extension,
                        CONVERT_TARGETS.assembly.find((target) => target.type === type)?.extension,
                        `${kind} ${type}`,
                    );
                }
            }
        }
    });

    test('a link in an open partcad.yaml is to a file that is there, and does what "Edit" does', async () => {
        const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pc-config-links-'));
        try {
            const config = path.join(directory, 'partcad.yaml');
            fs.writeFileSync(config, PACKAGE);
            fs.mkdirSync(path.join(directory, 'src'));
            fs.writeFileSync(path.join(directory, 'src', 'bracket.py'), '');
            fs.writeFileSync(path.join(directory, 'cube.py'), '');
            const document = await vscode.workspace.openTextDocument(vscode.Uri.file(config));
            const all = await new PackageConfigLinks({
                listing: () => undefined,
                packageOf: () => undefined,
            }).provideDocumentLinks(document);
            const links = all.filter((link) => link.target?.path === EDIT_OBJECT_SOURCE);
            assert.deepStrictEqual(
                links.map((link) => document.getText(link.range)),
                ['cube', 'src/bracket.py'],
                'robot.assy, outline.py and art/logo.svg are not there',
            );
            const target = links[1].target!;
            assert.strictEqual(target.scheme, 'command');
            // The file, and the object, for the link to select it in the Explorer.
            assert.deepStrictEqual(JSON.parse(decodeURIComponent(target.query)), [
                // Spelled as the editor spells a path, which is not as 'path' does on Windows.
                vscode.Uri.file(path.join(directory, 'src', 'bracket.py')).fsPath,
                { kind: ITEM_TYPE_PART, name: 'bracket', config: document.uri.fsPath },
            ]);
            assert.strictEqual(links[1].tooltip, 'Edit bracket.py');
            // Every other object's name is a link that shows it, and no name has two.
            const shown = all.filter((link) => link.target?.path === SHOW_OBJECT);
            assert.deepStrictEqual(
                shown.map((link) => document.getText(link.range)),
                ['pub', 'bracket', 'housing', 'knob', 'outline', 'logo', 'circle', 'robot', 'world', 'red'],
            );
            assert.strictEqual(
                new Set(all.map((link) => `${link.range.start.line}:${link.range.start.character}`)).size,
                all.length,
            );
            assert.deepStrictEqual(JSON.parse(decodeURIComponent(shown[2].target!.query)), [
                { kind: ITEM_TYPE_PART, pattern: ':housing', config: document.uri.fsPath },
            ]);
            assert.strictEqual(shown[2].tooltip, "Show the part 'housing'");
        } finally {
            removeTemporary(directory);
        }
    });

    test('a double-click opens the partcad.yaml that declares the row, at the declaration', async () => {
        const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pc-declaration-'));
        try {
            const config = path.join(directory, 'partcad.yaml');
            fs.writeFileSync(config, PACKAGE);
            const configOf = (pkg: string) => (pkg === '//' ? config : undefined);
            const cursor = () => {
                const editor = vscode.window.activeTextEditor;
                assert.strictEqual(editor?.document.uri.fsPath, vscode.Uri.file(config).fsPath);
                return [editor!.selection.active.line, editor!.selection.active.character];
            };

            await goToDeclaration({ itemType: ITEM_TYPE_SKETCH, name: 'logo', pkg: '//' }, configOf);
            assert.deepStrictEqual(cursor(), [19, 2]);
            await goToDeclaration({ itemType: ITEM_TYPE_PACKAGE, name: '//pub', pkg: '//' }, configOf);
            assert.deepStrictEqual(cursor(), [2, 2]);
            // A subfolder is no dependency: the file opens, and the cursor stays.
            await goToDeclaration({ itemType: ITEM_TYPE_PACKAGE, name: '//local', pkg: '//' }, configOf);
            assert.deepStrictEqual(cursor(), [2, 2]);
            // An object it does not declare by name: the section it would be in.
            await goToDeclaration({ itemType: ITEM_TYPE_PART, name: 'gear', pkg: '//' }, configOf);
            assert.deepStrictEqual(cursor(), [5, 0]);
        } finally {
            await vscode.commands.executeCommand('workbench.action.closeAllEditors');
            removeTemporary(directory);
        }
    });

    test('Edit is offered on every sketch with a file, and the way to a declaration on every row', () => {
        type MenuEntry = { command?: string; group?: string; when?: string };
        const menu: MenuEntry[] = manifest.contributes.menus['view/item/context'];
        for (const group of ['inline', 'navigation']) {
            const when = menu.find((entry) => entry.command === 'partcad.inspectSource' && entry.group === group)?.when;
            for (const value of ['sketchDrawing', 'sketchWithCode', 'sketchScript']) {
                assert.ok(when?.includes(`viewItem =~ /^${value}(;|$)/`), `${group}: ${value}`);
            }
        }
        const declaration = menu.find((entry) => entry.command === 'partcad.goToDeclaration');
        assert.strictEqual(declaration?.when, 'view == partcadExplorer && !(viewItem =~ /^explorerHome(;|$)/)');
        // A script sketch the tree now opens is still told apart from a drawing.
        const sketch = (type: string, file: string) => {
            // eslint-disable-next-line @typescript-eslint/naming-convention -- the daemon's spelling of the field.
            const config = { name: 's', type, item_path: file };
            return new PartcadItem(undefined, 's', '//', config, file, ITEM_TYPE_SKETCH).contextValue?.split(';')[0];
        };
        assert.strictEqual(sketch('build123d', '/w/s.py'), 'sketchScript');
        assert.strictEqual(sketch('cadquery', '/w/s.py'), 'sketchScript');
        assert.strictEqual(sketch('dxf', '/w/s.dxf'), 'sketchDrawing');
        assert.strictEqual(sketch('svg', '/w/s.svg'), 'sketchWithCode');
    });
});
