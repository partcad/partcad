//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The host's half of the Digital Thread's object header ('viewer/header.ts'),
// the inspection that is left of the Inspector ('inspection.ts'), and the
// `inspector` entry of `pc ide state` as it is filled from the panel.
//

// The keys of what the daemon sends are the JSON-RPC's own.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';
import * as vscode from 'vscode';

import { kindFlag } from '../../common/backend';
import { Inspection, inspectorState } from '../../inspection';
import { itemOf, packageFile, sameTarget, shownForState, typeChangeOf, withinPackage } from '../../viewer/header';

const DESCRIBED = {
    object: '//pub/demo:bracket',
    kind: 'part',
    name: 'bracket',
    package: '//pub/demo',
    type: 'cadquery',
    config: { type: 'cadquery', item_path: path.join(path.sep, 'w', 'demo', 'bracket.py') },
    declared_in: path.join(path.sep, 'w', 'demo', 'partcad.yaml'),
};

const DECLARED = {
    parameters: [
        { name: 'thickness', type: 'float', default: 5.0, min: 1, max: 10 },
        { name: 'flat', type: 'bool', default: false },
    ],
};

suite("The Digital Thread's object header: the host", () => {
    test('a change is made only on the object it was drawn for', () => {
        const target = { package: '//pub/demo', name: 'bracket;thickness=6.5', kind: 'part' };
        assert.ok(sameTarget({ ...target }, target));
        assert.ok(!sameTarget({ ...target, name: 'bracket' }, target));
        assert.ok(!sameTarget({ ...target, kind: 'assembly' }, target));
        assert.ok(!sameTarget(undefined, target));
        assert.ok(!sameTarget({ ...target }, undefined));
    });

    test('the object is handed to an inspect command as the Explorer hands one', () => {
        const item = itemOf({ package: '//pub/demo', name: 'bracket;thickness=6.5', kind: 'part' }, DESCRIBED);
        assert.strictEqual(item.pkg, '//pub/demo');
        // By the name it is declared under: the values travel beside it.
        assert.strictEqual(item.name, 'bracket');
        assert.strictEqual(item.itemPath, DESCRIBED.config.item_path);
        assert.strictEqual(item.config?.type, 'cadquery');

        // A file that is no source to edit is not handed over as one, as on a row.
        const step = { ...DESCRIBED, config: { type: 'step', item_path: '/w/demo/bracket.step' } };
        const stepItem = itemOf({ package: '//pub/demo', name: 'bracket', kind: 'part' }, step);
        assert.strictEqual(stepItem.itemPath, undefined);
        // Shown by name, before the daemon has said what it is: its name and its package.
        assert.deepStrictEqual(itemOf({ package: '//pub/demo', name: 'bracket', kind: 'part' }, undefined), {
            pkg: '//pub/demo',
            name: 'bracket',
            itemPath: undefined,
            config: undefined,
        });
    });

    test('the Type row offers the types a convertible object can become, or says why not', () => {
        const inWorkspace = () => true;
        const offered = typeChangeOf(DESCRIBED, inWorkspace);
        assert.ok(offered !== undefined && 'options' in offered);
        assert.ok(offered.options.includes('cadquery') && offered.options.includes('step'));

        // A part with no file is refused by the conversion, and says so here.
        const basic = typeChangeOf({ ...DESCRIBED, type: 'basic', config: { type: 'basic' } }, inWorkspace);
        assert.ok(basic !== undefined && 'reason' in basic && basic.reason.length > 0);

        // One of a package the workspace imports is not this window's to rewrite.
        const imported = typeChangeOf(DESCRIBED, () => false);
        assert.ok(imported !== undefined && 'reason' in imported && imported.reason.length > 0);

        // A scene, software and a package are not converted: no row to draw a list in.
        for (const kind of ['scene', 'software', 'package', 'interface', 'color']) {
            assert.strictEqual(typeChangeOf({ ...DESCRIBED, kind }, inWorkspace), undefined, kind);
        }
    });

    // On each platform's own paths, whichever one the tests run on: a path is
    // rooted, joined and compared differently on Windows.
    for (const [platform, paths, declaredIn, root, elsewhere] of [
        ['POSIX', path.posix, '/w/demo/partcad.yaml', '/w/demo', '/elsewhere/photo.png'],
        ['Windows', path.win32, 'C:\\w\\demo\\partcad.yaml', 'C:\\w\\demo', 'D:\\elsewhere\\photo.png'],
    ] as const) {
        test(`a file of the package is found beside its partcad.yaml, and nothing outside it is (${platform})`, () => {
            const inside = paths.join(root, 'images', 'photo.png');
            assert.strictEqual(packageFile(declaredIn, 'images/photo.png', paths), inside);
            assert.strictEqual(packageFile(declaredIn, '../outside.png', paths), undefined);
            assert.strictEqual(packageFile(declaredIn, 'images/../../outside.png', paths), undefined);
            assert.strictEqual(packageFile(declaredIn, '/etc/passwd', paths), undefined);
            assert.strictEqual(packageFile(declaredIn, elsewhere, paths), undefined);
            assert.strictEqual(packageFile(undefined, 'images/photo.png', paths), undefined);
            // A name that only begins with two dots is a file of the package.
            assert.strictEqual(packageFile(declaredIn, '..photo.png', paths), paths.join(root, '..photo.png'));

            // As the declaration names a file on every platform: with '/'.
            assert.strictEqual(withinPackage(declaredIn, inside, paths), 'images/photo.png');
            assert.strictEqual(withinPackage(declaredIn, elsewhere, paths), undefined);
            assert.strictEqual(withinPackage(declaredIn, root, paths), undefined);
            assert.strictEqual(
                withinPackage(declaredIn, paths.join(root, '..hidden', 'p.png'), paths),
                '..hidden/p.png',
            );
            assert.strictEqual(withinPackage(declaredIn, paths.join(root, '..', 'p.png'), paths), undefined);
            assert.strictEqual(withinPackage(null, inside, paths), undefined);
        });
    }

    test("a kind is said to the daemon with the flag 'pc' says it with", () => {
        assert.deepStrictEqual(kindFlag('assembly'), { assembly: true });
        assert.deepStrictEqual(kindFlag('software'), { software: true });
        assert.deepStrictEqual(kindFlag('material'), { material: true });
        // A part is said with none, and a package names no object.
        assert.deepStrictEqual(kindFlag('part'), {});
        assert.deepStrictEqual(kindFlag('package'), {});
        assert.deepStrictEqual(kindFlag(undefined), {});
    });

    suite('pc ide state keeps its inspector entry, filled from the panel', () => {
        const target = {
            package: '//pub/demo',
            name: 'bracket;thickness=6.5',
            kind: 'part',
            params: { thickness: 6.5, flat: false },
        };

        test('the entry has the fields it had, of the object on screen', () => {
            const shown = shownForState(target, DESCRIBED, DECLARED);
            const state = inspectorState(shown, {
                properties: { Kind: 'Part', Type: 'cadquery' },
                values: { thickness: '7.5', flat: 'false' },
            });
            assert.deepStrictEqual(Object.keys(state), [
                'kind',
                'path',
                'package',
                'name',
                'type',
                'file',
                'properties',
                'parameters',
                'applied',
                'live',
            ]);
            assert.strictEqual(state.kind, 'part');
            assert.strictEqual(state.path, '//pub/demo:bracket');
            assert.strictEqual(state.type, 'cadquery');
            assert.strictEqual(state.file, DESCRIBED.config.item_path);
            assert.deepStrictEqual(state.properties, { Kind: 'Part', Type: 'cadquery' });
            // What it is shown with, and what the field holds now - typed, and not yet applied.
            assert.deepStrictEqual(state.applied, { thickness: '6.5' });
            assert.deepStrictEqual((state.parameters as Record<string, { value: unknown }>).thickness.value, '7.5');
            assert.strictEqual(state.live, true);
        });

        test('without the webview the values are the applied ones, and live says so', () => {
            const state = inspectorState(shownForState(target, DESCRIBED, DECLARED), undefined);
            assert.strictEqual(state.live, false);
            assert.strictEqual(state.properties, null);
            assert.deepStrictEqual((state.parameters as Record<string, { value: unknown }>).thickness.value, '6.5');
            assert.deepStrictEqual((state.parameters as Record<string, { value: unknown }>).flat.value, false);
        });

        test('an object shown by name, of which the daemon has said nothing yet, is still reported', () => {
            const state = inspectorState(shownForState(target, undefined, undefined), undefined);
            assert.strictEqual(state.path, '//pub/demo:bracket');
            assert.strictEqual(state.type, null);
            assert.deepStrictEqual(state.parameters, {});
        });

        test('a package and software are reported by what they are', () => {
            const pkg = shownForState(
                { package: '//pub/demo', name: '//pub/demo', kind: 'package' },
                undefined,
                undefined,
            );
            assert.strictEqual(inspectorState(pkg, undefined).path, '//pub/demo');
            const firmware = shownForState(
                { package: '//pub/demo', name: 'firmware', kind: 'software' },
                { kind: 'software', config: { type: 'raw', item_path: '/w/demo/firmware.bin' } },
                undefined,
            );
            const state = inspectorState(firmware, undefined);
            assert.strictEqual(state.kind, 'software');
            assert.strictEqual(state.file, '/w/demo/firmware.bin');
        });
    });

    suite('what is left of the Inspector', () => {
        test('an inspection that began before the editor was claimed is told so by the count', () => {
            const inspection = new Inspection();
            const before = inspection.claimsSoFar();
            inspection.keepEditor();
            assert.strictEqual(inspection.claimsSoFar(), before + 1);
        });

        test('a completion with no render waiting is not counted against the next one', async () => {
            const inspection = new Inspection();
            // Nothing is waiting: neither may be taken off the next render's count.
            inspection.showDone();
            inspection.showDone();
            const commands = vscode.commands as { executeCommand: typeof vscode.commands.executeCommand };
            const execute = commands.executeCommand;
            // The render is asked for and returns at once; its completion is the daemon's to report.
            commands.executeCommand = (async () => undefined) as typeof execute;
            let settled = false;
            try {
                const waiting = inspection
                    .inspectPart({ name: 'bracket', pkg: '//demo', itemPath: '' }, {}, { keepEditor: true })
                    .then(() => {
                        settled = true;
                    });
                await new Promise((resolve) => setTimeout(resolve, 20));
                assert.strictEqual(settled, false);
                inspection.showDone();
                await waiting;
                assert.strictEqual(settled, true);
            } finally {
                commands.executeCommand = execute;
            }
        });

        test('the view, its script and its entries in the manifest are gone', () => {
            const root = path.join(__dirname, '..', '..', '..');
            const manifest = fs.readFileSync(path.join(root, 'package.json'), 'utf8');
            assert.ok(!/partcadInspector/.test(manifest));
            const views = JSON.parse(manifest).contributes.views['partcad-container'].map(
                (view: { id: string }) => view.id,
            );
            assert.deepStrictEqual(views, ['partcadContext', 'partcadExplorer', 'partcadShops']);
            assert.ok(!fs.existsSync(path.join(root, 'resources', 'js', 'inspector.js')));
            assert.ok(!fs.existsSync(path.join(root, 'src', 'PartcadInspector.ts')));
        });
    });
});
