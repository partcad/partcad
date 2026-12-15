//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Selecting an object in the PartCAD Explorer from a link, which may mean
// listing and expanding the packages above it first (see
// `PartcadExplorer.reveal`), and what following each kind of link does: one in a
// `partcad.yaml` to the file an object is made from, and one in an ASSY file to
// the object it places (see `packageConfigNavigation.ts`). And what "View in
// Digital Thread" on the title bar of an editor holding either kind of file
// shows (see `viewInDigitalThread.ts`).
//

/* eslint-disable @typescript-eslint/naming-convention -- package names, and the daemon's names for fields. */

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';

import { removeTemporary } from './temporary';

import { PartcadExplorer } from '../../PartcadExplorer';
import { ITEM_TYPE_ASSEMBLY, ITEM_TYPE_PACKAGE, ITEM_TYPE_PART, ITEM_TYPE_SCENE } from '../../PartcadItem';
import { LinkHost, followObjectLink, followReference, followSourceLink } from '../../packageConfigNavigation';
import { FileObject, VIEW_IN_DIGITAL_THREAD, ThreadHost, viewInDigitalThread } from '../../viewInDigitalThread';

/** What a row runs when it is shown, in place of the real one: nothing here renders. */
const SHOW = 'partcad.test.showRow';

/** A package's listing, as the daemon sends it. */
function listing(name: string, contents: Record<string, unknown[]> = {}): Record<string, unknown> {
    return { name, dir: undefined, packages: [], sketches: [], interfaces: [], parts: [], assemblies: [], ...contents };
}

/**
 * A workspace package called '//pub/examples', as PartCAD names a root that
 * declares that name, with a subfolder package and the index as its 'pub'
 * dependency -- which PartCAD loads as '//pub/examples/pub', and finds
 * '//pub/std' in -- on disk under ``root``.
 */
function workspace(root: string) {
    const write = (relative: string, text: string) => {
        fs.mkdirSync(path.dirname(path.join(root, relative)), { recursive: true });
        fs.writeFileSync(path.join(root, relative), text);
        return path.join(root, relative);
    };
    const files = {
        root: write('partcad.yaml', 'name: //pub/examples\nparts:\n  nut:\n    type: step\n'),
        sub: write(
            'sub/partcad.yaml',
            'parts:\n  bolt:\n    type: cadquery\nassemblies:\n  robot:\n    type: assy\n    path: asm/robot.assy\n' +
                '  arm-short:\n    type: assy\n    path: asm/arm.assy\n' +
                '  arm-long:\n    type: assy\n    path: asm/arm.assy\n' +
                'scenes:\n  stage:\n    type: assy\n    path: asm/stage.assy\n',
        ),
        bolt: write('sub/bolt.py', ''),
        robot: write(
            'sub/asm/robot.assy',
            'links:\n  - part: bolt\n  - part: //pub/std:m3\n  - package: ..\n    part: nut\n  - part: gone\n',
        ),
        arm: write('sub/asm/arm.assy', 'links:\n  - part: bolt\n'),
        stage: write('sub/asm/stage.assy', 'links:\n  - assembly: robot\n'),
        // In the package's directory, and declared by nothing.
        loose: write('sub/asm/loose.assy', 'links:\n  - part: bolt\n'),
        index: write('index/partcad.yaml', 'name: //pub\n'),
        std: write(
            'index/std/partcad.yaml',
            'name: //pub/std\nparts:\n  washer:\n    type: step\n  m3:\n    type: step\n',
        ),
    };
    const pkg = (name: string, config: string) => ({ name, item_path: config, item_dir: path.dirname(config) });
    const listings: Record<string, Record<string, unknown>> = {
        '//pub/examples': listing('//pub/examples', {
            packages: [pkg('//pub/examples/sub', files.sub), pkg('//pub/examples/pub', files.index)],
            parts: [{ name: 'nut', type: 'step' }],
        }),
        '//pub/examples/sub': listing('//pub/examples/sub', {
            parts: [{ name: 'bolt', type: 'cadquery', item_path: files.bolt }],
            assemblies: [
                { name: 'robot', type: 'assy', item_path: files.robot },
                { name: 'arm-short', type: 'assy', item_path: files.arm },
                { name: 'arm-long', type: 'assy', item_path: files.arm },
                // An instance with parameters, as a daemon that has built one lists it.
                { name: 'arm-long;reach=2', type: 'assy', item_path: files.arm },
            ],
            scenes: [{ name: 'stage', type: 'assy', item_path: files.stage }],
        }),
        '//pub/examples/pub': listing('//pub/examples/pub', { packages: [pkg('//pub/examples/pub/std', files.std)] }),
        '//pub/examples/pub/std': listing('//pub/examples/pub/std', {
            parts: [
                { name: 'washer', type: 'step' },
                { name: 'm3', type: 'step' },
            ],
        }),
    };
    // Without its constructor, which registers the Explorer's commands: the
    // extension under test has registered them already.
    const explorer = Object.create(PartcadExplorer.prototype) as PartcadExplorer;
    const loaded: string[] = [];
    Object.assign(explorer, {
        packages: { '//pub/examples': listings['//pub/examples'] },
        root: '//pub/examples',
        home: '//pub/examples',
        rootConfig: { name: '//pub/examples', path: files.root },
    });
    // What 'partcad.loadPackageContents' does, without a daemon: a copy of
    // the listing, so that a change to 'listings' is seen only once the
    // package is listed again.
    explorer.ensureListed = async (name: string, again: boolean = false) => {
        if ((again || !(name in explorer.packages)) && name in listings) {
            (explorer.packages as Record<string, unknown>)[name] = JSON.parse(JSON.stringify(listings[name]));
            loaded.push(name);
        }
        return name in explorer.packages;
    };
    return { explorer, loaded, files, listings };
}

/** The host a link is followed with, around ``explorer``, recording what it selects and showing nothing. */
function hostOf(explorer: PartcadExplorer, revealed: string[]): LinkHost {
    return {
        editing: () => undefined,
        packageOfConfig: (file) => explorer.packageOfConfig(file),
        packageOfFile: (file) => explorer.packageOfFile(file),
        reveal: async (kind, pkg, name) => {
            const row = await explorer.reveal(kind, pkg, name);
            revealed.push(
                row === undefined ? `${kind} ${pkg}:${name} (none)` : `${row.itemType} ${row.pkg}:${row.name}`,
            );
            return row === undefined
                ? undefined
                : {
                      itemType: row.itemType,
                      name: row.name,
                      pkg: row.pkg,
                      config: row.config,
                      itemPath: row.itemPath,
                      open: { title: 'Show', command: SHOW, arguments: [row.name] },
                  };
        },
        configOf: (pkg) => explorer.packageConfigPath(pkg),
        keepEditor: () => undefined,
    };
}

/** The file the editor in front has open, if one does. */
function activeFile(): string | undefined {
    return vscode.window.activeTextEditor?.document.uri.fsPath;
}

/** Where the cursor is, and in which file. */
function cursor(): [string, number, number] {
    const editor = vscode.window.activeTextEditor;
    assert.ok(editor);
    return [editor.document.uri.fsPath, editor.selection.active.line, editor.selection.active.character];
}

suite('Selecting an object in the Explorer from a link', () => {
    let directory: string;
    let shown: unknown[][];
    let registrations: vscode.Disposable[];

    setup(async () => {
        directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pc-reveal-'));
        shown = [];
        registrations = [vscode.commands.registerCommand(SHOW, (...args: unknown[]) => shown.push(args))];
        // "Edit" asks the daemon to show the object too; there is no daemon here.
        if (!(await vscode.commands.getCommands(true)).includes('partcad.inspectFile')) {
            registrations.push(vscode.commands.registerCommand('partcad.inspectFile', () => undefined));
        }
    });

    teardown(async () => {
        registrations.forEach((registration) => registration.dispose());
        await vscode.commands.executeCommand('workbench.action.closeAllEditors');
        removeTemporary(directory);
    });

    test('a package is found the way PartCAD finds it, listing each package on the way', async () => {
        const { explorer, loaded } = workspace(directory);
        assert.strictEqual(await explorer.listTo('//pub/std'), '//pub/examples/pub/std');
        assert.deepStrictEqual(loaded, ['//pub/examples/pub', '//pub/examples/pub/std']);
        assert.strictEqual(await explorer.listTo('//pub/examples/sub'), '//pub/examples/sub');
        assert.strictEqual(await explorer.listTo('//pub/examples'), '//pub/examples');
        assert.strictEqual(await explorer.listTo('//elsewhere/std'), undefined);
    });

    test('a row climbs to the top of the tree through the rows of the packages above it', async () => {
        const { explorer } = workspace(directory);
        const m3 = await explorer.locate(ITEM_TYPE_PART, '//pub/std', 'm3');
        assert.ok(m3);
        assert.strictEqual(m3.pkg, '//pub/examples/pub/std');
        const std = explorer.getParent(m3);
        assert.deepStrictEqual([std?.itemType, std?.name], [ITEM_TYPE_PACKAGE, '//pub/examples/pub/std']);
        const pub = explorer.getParent(std!);
        assert.deepStrictEqual([pub?.itemType, pub?.name], [ITEM_TYPE_PACKAGE, '//pub/examples/pub']);
        assert.strictEqual(explorer.getParent(pub!), undefined);
        // A row is the same row whenever it is made: what the tree finds it by.
        assert.strictEqual((await explorer.locate(ITEM_TYPE_PART, '//pub/std', 'm3'))?.id, m3.id);
        assert.notStrictEqual(m3.id, std?.id);
    });

    test("a package's partcad.yaml is found by going down into the package directory that holds it", async () => {
        const { explorer, loaded, files } = workspace(directory);
        assert.strictEqual(await explorer.packageOfConfig(files.root), '//pub/examples');
        assert.strictEqual(await explorer.packageOfConfig(files.sub), '//pub/examples/sub');
        assert.deepStrictEqual(loaded, []);
        assert.strictEqual(await explorer.packageOfConfig(files.std), '//pub/examples/pub/std');
        assert.deepStrictEqual(loaded, ['//pub/examples/pub']);
        assert.strictEqual(await explorer.packageOfConfig(path.join(directory, 'nowhere', 'partcad.yaml')), undefined);
    });

    test('an ASSY file belongs to the package that declares it, or to the nearest one above it', async () => {
        const { explorer, files } = workspace(directory);
        assert.strictEqual(explorer.declaringPackage(files.robot), undefined);
        assert.strictEqual(await explorer.packageOfFile(files.robot), '//pub/examples/sub');
        await explorer.ensureListed('//pub/examples/sub');
        assert.strictEqual(explorer.declaringPackage(files.robot), '//pub/examples/sub');
    });

    test('a reference in an ASSY file selects the object, shows it, and opens its declaration', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const host = hostOf(explorer, revealed);

        await followReference(host, { file: files.robot, kind: 'part', value: '//pub/std:m3' });
        assert.deepStrictEqual(revealed, ['part //pub/examples/pub/std:m3']);
        // Shown as a click shows it, leaving the editor to the declaration.
        assert.deepStrictEqual(shown, [['m3', false, { keepEditor: true }]]);
        assert.deepStrictEqual(cursor(), [vscode.Uri.file(files.std).fsPath, 4, 2]);

        // '..' from the package the file belongs to.
        await followReference(host, { file: files.robot, kind: 'part', value: 'nut', package: '..' });
        assert.strictEqual(revealed[1], 'part //pub/examples:nut');
        assert.deepStrictEqual(cursor(), [vscode.Uri.file(files.root).fsPath, 2, 2]);

        await followReference(host, { file: files.robot, kind: 'part', value: 'bolt' });
        assert.strictEqual(revealed[2], 'part //pub/examples/sub:bolt');
        assert.deepStrictEqual(cursor(), [vscode.Uri.file(files.sub).fsPath, 1, 2]);
    });

    test('a reference to nothing PartCAD lists selects nothing and opens nothing', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        await followReference(hostOf(explorer, revealed), { file: files.robot, kind: 'part', value: 'gone' });
        assert.deepStrictEqual(revealed, ['part //pub/examples/sub:gone (none)']);
        assert.deepStrictEqual(shown, []);
        assert.strictEqual(vscode.window.activeTextEditor, undefined);
    });

    test("a partcad.yaml link opens the object's file, as Edit does, and selects the object", async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        await followSourceLink(hostOf(explorer, revealed), files.bolt, {
            kind: ITEM_TYPE_PART,
            name: 'bolt',
            config: files.sub,
        });
        assert.strictEqual(vscode.window.activeTextEditor?.document.uri.fsPath, vscode.Uri.file(files.bolt).fsPath);
        assert.deepStrictEqual(revealed, ['part //pub/examples/sub:bolt']);
    });

    test('a partcad.yaml link to an object selects it and shows it, opening a file only where it has one to edit', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const host = hostOf(explorer, revealed);

        // A declaration's own name, of a part read from a STEP file: nothing to edit.
        await followObjectLink(host, { kind: ITEM_TYPE_PART, pattern: ':nut', config: files.root });
        // A reference into the index, from a sub-package, with parameters, which name an instance of the object.
        await followObjectLink(host, { kind: ITEM_TYPE_PART, pattern: '//pub/std:m3;length=10', config: files.sub });
        assert.deepStrictEqual(revealed, ['part //pub/examples:nut', 'part //pub/examples/pub/std:m3']);
        assert.deepStrictEqual(shown, [
            ['nut', false, { keepEditor: true }],
            ['m3', false, { keepEditor: true }],
        ]);
        assert.strictEqual(vscode.window.activeTextEditor, undefined);

        // A part written as a script: its file opens, and "Edit" shows it, as a link to the file does.
        await followObjectLink(host, { kind: ITEM_TYPE_PART, pattern: '//pub/examples/sub:bolt', config: files.root });
        assert.strictEqual(revealed[2], 'part //pub/examples/sub:bolt');
        assert.strictEqual(activeFile(), vscode.Uri.file(files.bolt).fsPath);
        assert.strictEqual(shown.length, 2);

        // A dependency, which is a package's row: its partcad.yaml opens, as "Edit" opens it, and it is shown.
        await followObjectLink(host, { kind: ITEM_TYPE_PACKAGE, pattern: 'pub:', config: files.root });
        assert.strictEqual(revealed[3], 'package //pub/examples://pub/examples/pub');
        assert.strictEqual(activeFile(), vscode.Uri.file(files.index).fsPath);
        assert.deepStrictEqual(shown[2], ['//pub/examples/pub', false, { keepEditor: true }]);

        await followObjectLink(host, { kind: ITEM_TYPE_PART, pattern: ':gone', config: files.root });
        assert.strictEqual(revealed[4], 'part //pub/examples:gone (none)');
        assert.strictEqual(shown.length, 3);
    });

    test('no kind of link is followed while another application has the package', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const host = { ...hostOf(explorer, revealed), editing: () => 'bracket' };
        await followSourceLink(host, files.bolt, { kind: ITEM_TYPE_PART, name: 'bolt', config: files.sub });
        await followReference(host, { file: files.robot, kind: 'part', value: 'bolt' });
        await followObjectLink(host, { kind: ITEM_TYPE_PART, pattern: ':nut', config: files.root });
        assert.deepStrictEqual(revealed, []);
        assert.strictEqual(vscode.window.activeTextEditor, undefined);
    });
});

/**
 * The host "View in Digital Thread" is run with, around ``explorer``: what it
 * selects goes to ``revealed`` as ``hostOf`` records it, a package shown with no
 * row to ``packages``, and a choice between objects to ``asked``, answered with
 * the object ``pick`` names (none, if it names nothing).
 */
function threadHostOf(
    explorer: PartcadExplorer,
    revealed: string[],
    packages: string[],
    asked: string[][],
    pick?: string,
): ThreadHost {
    const links = hostOf(explorer, revealed);
    return {
        editing: links.editing,
        packageOfConfig: links.packageOfConfig,
        reveal: links.reveal,
        objectsReadFrom: (file) => explorer.objectsReadFrom(file),
        choose: async (objects: FileObject[]) => {
            asked.push(objects.map((object) => `${object.kind} ${object.pkg}:${object.name}`));
            return objects.find((object) => object.name === pick);
        },
        showPackage: (name) => packages.push(name),
    };
}

type MenuEntry = { command?: string; when?: string; group?: string };

suite('Opening what an editor has open in the Digital Thread', () => {
    let directory: string;
    let shown: unknown[][];
    let registrations: vscode.Disposable[];

    setup(() => {
        directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pc-thread-'));
        shown = [];
        registrations = [vscode.commands.registerCommand(SHOW, (...args: unknown[]) => shown.push(args))];
    });

    teardown(async () => {
        registrations.forEach((registration) => registration.dispose());
        await vscode.commands.executeCommand('workbench.action.closeAllEditors');
        removeTemporary(directory);
    });

    test('an ASSY file is the scenes and assemblies its package declares with it as their path', async () => {
        const { explorer, loaded, files } = workspace(directory);
        assert.deepStrictEqual(await explorer.objectsReadFrom(files.robot), [
            { kind: ITEM_TYPE_ASSEMBLY, pkg: '//pub/examples/sub', name: 'robot' },
        ]);
        // The package listed on the way: nothing had opened it.
        assert.deepStrictEqual(loaded, ['//pub/examples/sub']);
        assert.deepStrictEqual(await explorer.objectsReadFrom(files.stage), [
            { kind: ITEM_TYPE_SCENE, pkg: '//pub/examples/sub', name: 'stage' },
        ]);
        // Both declarations of one file, and not the instance one of them has made.
        assert.deepStrictEqual((await explorer.objectsReadFrom(files.arm)).map((object) => object.name).sort(), [
            'arm-long',
            'arm-short',
        ]);
        assert.deepStrictEqual(await explorer.objectsReadFrom(files.loose), []);
        assert.deepStrictEqual(await explorer.objectsReadFrom(path.join(directory, 'elsewhere.assy')), []);
    });

    test('an ASSY file is looked up in what its package declares now, not in what the tree listed', async () => {
        const { explorer, files, listings } = workspace(directory);
        const sub = listings['//pub/examples/sub'] as { assemblies: { name: string; item_path?: string }[] };
        assert.deepStrictEqual(await explorer.objectsReadFrom(files.loose), []);
        // Declared and saved since: the daemon lists the package as its partcad.yaml says now.
        sub.assemblies.push({ name: 'loose', item_path: files.loose });
        assert.deepStrictEqual(await explorer.objectsReadFrom(files.loose), [
            { kind: ITEM_TYPE_ASSEMBLY, pkg: '//pub/examples/sub', name: 'loose' },
        ]);
        // And edited: 'robot' read from another file is no longer this file's.
        sub.assemblies[0].item_path = files.arm;
        assert.deepStrictEqual(await explorer.objectsReadFrom(files.robot), []);
    });

    test('an ASSY file shows its object as a click on the row does, and leaves the editor be', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const packages: string[] = [];
        const asked: string[][] = [];
        const host = threadHostOf(explorer, revealed, packages, asked);

        await viewInDigitalThread(host, files.robot);
        assert.deepStrictEqual(revealed, ['assembly //pub/examples/sub:robot']);
        assert.deepStrictEqual(shown, [['robot', false, { keepEditor: true }]]);

        await viewInDigitalThread(host, files.stage);
        assert.deepStrictEqual(revealed[1], 'scene //pub/examples/sub:stage');
        assert.deepStrictEqual(shown[1], ['stage', false, { keepEditor: true }]);

        assert.deepStrictEqual(asked, []);
        assert.deepStrictEqual(packages, []);
        assert.strictEqual(vscode.window.activeTextEditor, undefined);
    });

    test('an ASSY file several objects are read from shows the one chosen, and nothing if none is', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const asked: string[][] = [];

        await viewInDigitalThread(threadHostOf(explorer, revealed, [], asked), files.arm);
        assert.strictEqual(asked.length, 1);
        assert.deepStrictEqual(asked[0].slice().sort(), [
            'assembly //pub/examples/sub:arm-long',
            'assembly //pub/examples/sub:arm-short',
        ]);
        assert.deepStrictEqual(revealed, []);
        assert.deepStrictEqual(shown, []);

        await viewInDigitalThread(threadHostOf(explorer, revealed, [], asked, 'arm-long'), files.arm);
        assert.deepStrictEqual(revealed, ['assembly //pub/examples/sub:arm-long']);
        assert.deepStrictEqual(shown, [['arm-long', false, { keepEditor: true }]]);
    });

    test("a partcad.yaml shows its package: the row's, or the Digital Thread alone for the workspace's own", async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const packages: string[] = [];
        const host = threadHostOf(explorer, revealed, packages, []);

        await viewInDigitalThread(host, files.sub);
        assert.deepStrictEqual(revealed, ['package //pub/examples://pub/examples/sub']);
        assert.deepStrictEqual(shown, [['//pub/examples/sub', false, { keepEditor: true }]]);

        // A dependency's, found by going down into the directory that holds it.
        await viewInDigitalThread(host, files.std);
        assert.strictEqual(revealed[1], 'package //pub/examples/pub://pub/examples/pub/std');
        assert.deepStrictEqual(shown[1], ['//pub/examples/pub/std', false, { keepEditor: true }]);

        // The workspace's own has no row: the tree lists what is in it.
        await viewInDigitalThread(host, files.root);
        assert.strictEqual(revealed[2], 'package ://pub/examples (none)');
        assert.strictEqual(shown.length, 2);
        assert.deepStrictEqual(packages, ['//pub/examples']);
        assert.strictEqual(vscode.window.activeTextEditor, undefined);
    });

    test('a file nothing PartCAD lists is read from shows nothing', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const packages: string[] = [];
        const host = threadHostOf(explorer, revealed, packages, []);
        await viewInDigitalThread(host, files.loose);
        await viewInDigitalThread(host, path.join(directory, 'nowhere', 'partcad.yaml'));
        assert.deepStrictEqual(revealed, []);
        assert.deepStrictEqual(shown, []);
        assert.deepStrictEqual(packages, []);
    });

    test('nothing is shown while another application has the package', async () => {
        const { explorer, files } = workspace(directory);
        const revealed: string[] = [];
        const packages: string[] = [];
        const host = { ...threadHostOf(explorer, revealed, packages, []), editing: () => 'bracket' };
        await viewInDigitalThread(host, files.robot);
        await viewInDigitalThread(host, files.root);
        assert.deepStrictEqual(revealed, []);
        assert.deepStrictEqual(shown, []);
        assert.deepStrictEqual(packages, []);
    });

    test('is the leftmost action on the title bar of a partcad.yaml or an ASSY file, with the PartCAD icon', () => {
        const root = path.join(__dirname, '..', '..', '..');
        const manifest = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
        const command = manifest.contributes.commands.find(
            (entry: { command: string }) => entry.command === VIEW_IN_DIGITAL_THREAD,
        );
        assert.strictEqual(command?.title, 'View in Digital Thread');
        assert.deepStrictEqual(command?.icon, { light: 'resources/logo.svg', dark: 'resources/logo.svg' });
        assert.ok(fs.existsSync(path.join(root, 'resources', 'logo.svg')));
        // Paused, as every PartCAD command is, while another application has the package.
        assert.strictEqual(command?.enablement, '!partcad.editingExternally');

        const menus: Record<string, MenuEntry[]> = manifest.contributes.menus;
        const entries = menus['editor/title'].filter((entry) => entry.command === VIEW_IN_DIGITAL_THREAD);
        assert.strictEqual(entries.length, 1);
        const [entry] = entries;
        // An icon on the bar rather than an item under "...", and before every
        // action that states no order of its own (0) or a later one.
        const [group, order] = (entry.group ?? '').split('@');
        assert.strictEqual(group, 'navigation');
        assert.ok(Number(order) < 0, entry.group);
        // On no other action of this extension's on that bar.
        for (const other of menus['editor/title']) {
            if (other !== entry && other.group?.startsWith('navigation')) {
                assert.ok(Number(other.group.split('@')[1] ?? 0) > Number(order), other.command);
            }
        }
        for (const clause of [
            'resourceScheme == file',
            'resourceFilename == partcad.yaml',
            'resourceExtname == .assy',
            'partcad.packageLoaded',
        ]) {
            assert.ok(entry.when?.includes(clause), `${clause} in ${entry.when}`);
        }
        // In the Command Palette where it is on the bar, and nowhere else.
        const palette = menus.commandPalette.find((other) => other.command === VIEW_IN_DIGITAL_THREAD);
        assert.strictEqual(palette?.when, entry.when);
    });
});
