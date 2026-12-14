//
// PartCAD, 2024
//
// Author: Roman Kuzmenko
// Created: 2024-12-28
//
// Licensed under Apache License, Version 2.0.
//

import * as vscode from 'vscode';

import { OpenOutcome, outcomeMessage, showEditingBanner } from './editingBanner';
import { pathKey } from './common/paths';
import {
    PartcadItem,
    PartConfig,
    ITEM_TYPE_NONE,
    ITEM_TYPE_ASSEMBLY,
    ITEM_TYPE_PACKAGE,
    ITEM_TYPE_SCENE,
    ITEM_TYPE_SKETCH,
    ITEM_TYPE_INTERFACE,
    ITEM_TYPE_PART,
    ITEM_TYPE_SOFTWARE,
    ITEM_TYPE_BROKEN,
    ITEM_TYPE_COLOR,
    ITEM_TYPE_MATERIAL,
    ITEM_TYPE_FINISH,
    bareType,
    sketchOrigin,
} from './PartcadItem';

/** An object the package declares that PartCAD could not create, and why. */
type BrokenItem = { kind: string; name: string; reason: string };

type ItemMetadata = {
    name: string;
    dir: string | undefined;
    packages: PartConfig[];
    sketches: PartConfig[];
    interfaces: PartConfig[];
    parts: PartConfig[];
    assemblies: PartConfig[];
    // Optional: an older PartCAD service does not report any of these.
    scenes?: PartConfig[];
    software?: PartConfig[];
    // Optional too: a PartCAD older than CMF declarations reports none.
    colors?: PartConfig[];
    materials?: PartConfig[];
    finishes?: PartConfig[];
    broken?: BrokenItem[];
};

/** The package sections of CMF declarations, in the order CMF names them, and the item each is listed as. */
const DECLARATION_SECTIONS: ['colors' | 'materials' | 'finishes', string][] = [
    ['colors', ITEM_TYPE_COLOR],
    ['materials', ITEM_TYPE_MATERIAL],
    ['finishes', ITEM_TYPE_FINISH],
];

/** The ASSY files an .assy-typed object of one kind points at. */
function assyPaths(items: PartConfig[] | undefined): string[] {
    return (items ?? [])
        .filter((item) => item.type === 'assy' && item.item_path !== undefined)
        .map((item) => item.item_path as string);
}

// What the applications behind the "Open in..." menu are called in a sentence.
// A tool a package declares and this table does not name is called by its name.
const APPLICATION_NAMES: { [tool: string]: string } = {
    freecad: 'FreeCAD',
    kicad: 'KiCad',
    blender: 'Blender',
    gazebo: 'Gazebo',
    mujoco: 'MuJoCo',
    solidcraft: 'SolidCraft',
    cadcraft: 'CADCraft',
};

export class PartcadExplorer implements vscode.TreeDataProvider<PartcadItem> {
    public static readonly viewType = 'partcadExplorer';

    packages: { [name: string]: ItemMetadata };
    root: string;
    // The object open in another application right now, if one is: `pc ide open`
    // waits for it to close, and a second one while it does is refused.
    editing: string | undefined = undefined;

    constructor() {
        let wsUri = undefined;
        if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
            wsUri = vscode.workspace.workspaceFolders[0].uri;
        }

        this.root = '//';
        this.packages = {};

        vscode.commands.registerCommand('partcad.inspectSource', (item) => this.inspectSource(item));

        vscode.commands.registerCommand(`partcad.exportToSVG`, (item) => this.exportToSVG(item));
        vscode.commands.registerCommand(`partcad.exportToPNG`, (item) => this.exportToPNG(item));
        vscode.commands.registerCommand(`partcad.exportToJPEG`, (item) => this.exportToJPEG(item));
        vscode.commands.registerCommand(`partcad.exportToSTEP`, (item) => this.exportToSTEP(item));
        vscode.commands.registerCommand(`partcad.exportToSTL`, (item) => this.exportToSTL(item));
        vscode.commands.registerCommand(`partcad.exportTo3MF`, (item) => this.exportTo3MF(item));
        vscode.commands.registerCommand(`partcad.exportToThreeJS`, (item) => this.exportToThreeJS(item));
        vscode.commands.registerCommand(`partcad.exportToOBJ`, (item) => this.exportToOBJ(item));
        vscode.commands.registerCommand(`partcad.exportToIGES`, (item) => this.exportToIGES(item));
        vscode.commands.registerCommand(`partcad.exportToGLTF`, (item) => this.exportToGLTF(item));

        // One command per application rather than one that asks which: a context
        // menu is where the user says what they want, and a picker on top of a
        // menu is the same question twice.
        vscode.commands.registerCommand(`partcad.openInFreeCAD`, (item) => this.openWith('freecad', item));
        vscode.commands.registerCommand(`partcad.openInGazebo`, (item) => this.openWith('gazebo', item));
        vscode.commands.registerCommand(`partcad.openInKiCad`, (item) => this.openWith('kicad', item));
        vscode.commands.registerCommand(`partcad.openInBlender`, (item) => this.openWith('blender', item));
        vscode.commands.registerCommand(`partcad.openInMuJoCo`, (item) => this.openWith('mujoco', item));
        vscode.commands.registerCommand(`partcad.openInSolidCraft`, (item) => this.openWith('solidcraft', item));
        vscode.commands.registerCommand(`partcad.openInCADCraft`, (item) => this.openWith('cadcraft', item));

        vscode.commands.registerCommand(`partcad.test`, (item) => this.test(item));

        vscode.commands.registerCommand(`partcad.addPartItem`, (item) => this.addPart(item));
        vscode.commands.registerCommand(`partcad.addAssemblyItem`, (item) => this.addAssembly(item));
        vscode.commands.registerCommand(`partcad.addSceneItem`, (item) => this.addScene(item));
    }

    public async test(item: PartcadItem) {
        if (item.itemType === ITEM_TYPE_PACKAGE) {
            await vscode.commands.executeCommand('partcad.testReal', {
                packageName: item.name,
                objectName: '',
            });
        } else {
            await vscode.commands.executeCommand('partcad.testReal', {
                packageName: item.pkg,
                objectName: item.name,
            });
        }
    }

    public async addPart(item: PartcadItem) {
        let packageName = this.root;
        if (item.itemType === ITEM_TYPE_PACKAGE) {
            packageName = item.name;
        } else if (item.itemType !== ITEM_TYPE_NONE) {
            packageName = item.pkg;
        }

        await vscode.commands.executeCommand('partcad.packagePath', {
            packageName: packageName,
            callback: 'partcad.addPart2',
        });
    }

    public async addAssembly(item: PartcadItem) {
        let packageName = this.root;
        if (item.itemType === ITEM_TYPE_PACKAGE) {
            packageName = item.name;
        } else if (item.itemType !== ITEM_TYPE_NONE) {
            packageName = item.pkg;
        }

        await vscode.commands.executeCommand('partcad.packagePath', {
            packageName: packageName,
            callback: 'partcad.addAssembly2',
        });
    }

    public async addScene(item: PartcadItem) {
        let packageName = this.root;
        if (item.itemType === ITEM_TYPE_PACKAGE) {
            packageName = item.name;
        } else if (item.itemType !== ITEM_TYPE_NONE) {
            packageName = item.pkg;
        }

        await vscode.commands.executeCommand('partcad.packagePath', {
            packageName: packageName,
            callback: 'partcad.addScene2',
        });
    }

    /**
     * Open the file an object is defined by in a third-party application
     * ("Open in..." in the context menu).
     *
     * It is the item's own source file that is handed over, not a rendering of
     * it: rendering is the daemon's work, and this deliberately has none in it.
     * `pc ide open` runs on the machine the user is sitting at, finds a locally
     * installed application or (when the setting allows it) a container, and
     * says what to install when it can find neither -- which is why the failure
     * is shown as it comes back rather than summarised.
     */
    public async openWith(tool: string, item: PartcadItem) {
        // `config.item_path` rather than `itemPath`: the latter is set only for
        // the types this editor can edit (scripts), and a STEP or BREP part --
        // exactly what another CAD application is for -- is not one of them.
        // A `kicad` part hands over the STEP KiCad's CLI writes; which file
        // KiCad is actually pointed at is `pc ide open`'s to decide, because that
        // is a fact about KiCad rather than about this tree.
        const path = item?.config?.item_path ?? item?.itemPath;
        if (path === undefined) {
            await vscode.window.showWarningMessage(
                `'${item?.name}' has no file of its own to open in another application.`,
            );
            return;
        }
        if (this.editing !== undefined) {
            await vscode.window.showWarningMessage(
                `'${this.editing}' is still open in another application. Close it there first.`,
            );
            return;
        }
        const application = APPLICATION_NAMES[tool] ?? tool;
        const stop = new AbortController();
        let banner: vscode.Disposable | undefined;
        this.editing = item.name;
        try {
            // `pc ide open` waits for the application to close, so that what was
            // done in it can be brought back -- and until it does, the banner
            // says so and every PartCAD command is paused (see editingBanner).
            banner = await showEditingBanner(item.name, application, () => stop.abort());
            const outcome = await vscode.window.withProgress(
                {
                    location: vscode.ProgressLocation.Notification,
                    title: `Editing ${item.name} in ${application}`,
                    cancellable: true,
                },
                async (progress, token) => {
                    token.onCancellationRequested(() => stop.abort());
                    // The first open of a containerised application downloads
                    // its image, which takes minutes and would otherwise look
                    // like nothing happening.
                    progress.report({ message: `close ${application} to continue` });
                    // The declared type travels with the path, because the path
                    // does not always say: a '.py' is a CadQuery script, a
                    // build123d one or an SDF one, and PartCAD has to know which
                    // before it can convert one. Everything that is decided from
                    // it is decided in `pc ide open`, not here.
                    return (await vscode.commands.executeCommand('partcad.openExternal', {
                        path: path,
                        tool: tool,
                        type: item?.config?.type,
                        // A sketch is converted between sketch formats, and its
                        // type does not say it is one: a 'cadquery' file is a
                        // part or a sketch depending on where it is declared.
                        kind: item?.itemType === ITEM_TYPE_SKETCH ? 'sketch' : undefined,
                        // And where an SVG sketch's (0, 0) is, as declared.
                        origin: item?.itemType === ITEM_TYPE_SKETCH ? sketchOrigin(item?.config) : undefined,
                        signal: stop.signal,
                    })) as OpenOutcome;
                },
            );
            if (outcome) {
                await vscode.window.showInformationMessage(outcomeMessage(item.name, application, outcome));
            }
        } catch (e) {
            if (stop.signal.aborted) {
                await vscode.window.showWarningMessage(
                    `Stopped waiting for ${application}. It is still open, and what you save there now is not ` +
                        `brought back into '${item.name}'.`,
                );
            } else {
                const reason = e instanceof Error ? e.message : `${e}`;
                await vscode.window.showErrorMessage(`Could not open '${item.name}'`, { modal: false, detail: reason });
            }
        } finally {
            banner?.dispose();
            this.editing = undefined;
        }
    }

    public async inspectSource(item: PartcadItem) {
        if (item.itemPath !== undefined) {
            await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(item.itemPath), 'default', {
                viewColumn: vscode.ViewColumn.One,
                preview: true,
            });
            await vscode.commands.executeCommand('partcad.inspectFile', item.itemPath);
        }
    }

    clearItems() {
        let wsUri = undefined;
        if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
            wsUri = vscode.workspace.workspaceFolders[0].uri;
        }

        // Keep 'this.root' as is?
        this.packages = {};
        this.refresh();
    }

    setRoot(root: string) {
        this.root = root;
        // The workspace's own: what 'openPackage' leaves for a while.
        this.home = root;
        this.refresh();
    }

    /**
     * The package the workspace loaded, while the tree lists another one in its
     * place ('openPackage'); undefined while it lists the workspace's own.
     */
    private home: string | undefined;

    /**
     * List 'name' at the top of the tree in place of the workspace's package,
     * with a row at the top that goes back.
     *
     * What the Digital Thread's Revisions tab does with a dependency it lists:
     * the dependency as the context has it, or at the commit a revision pins it
     * to ('<package>@<sha>', see 'partcad.package_versions') - which is no child
     * of anything in the workspace, so it cannot be revealed where it is, only
     * listed. Its contents are asked for the way any package's are.
     */
    openPackage(name: string): void {
        if (this.home === undefined) {
            this.home = this.root;
        }
        this.root = name;
        this.refresh();
        if (!(name in this.packages)) {
            void vscode.commands.executeCommand('partcad.loadPackageContents', name);
        }
    }

    /** Back to the workspace's own package, after 'openPackage'. */
    goHome(): void {
        if (this.home !== undefined && this.root !== this.home) {
            this.root = this.home;
            this.refresh();
        }
    }

    /** The row that goes back to the workspace's package, while another is listed in its place. */
    private homeRow(): PartcadItem | undefined {
        if (this.home === undefined || this.root === this.home) {
            return undefined;
        }
        const row = new PartcadItem(undefined, this.home, '', {} as any, undefined, ITEM_TYPE_PACKAGE);
        row.label = `Back to ${this.home}`;
        row.description = `showing ${this.root}`;
        row.tooltip = `The tree lists ${this.root}. Go back to ${this.home}, the package of this workspace.`;
        row.collapsibleState = vscode.TreeItemCollapsibleState.None;
        row.iconPath = new vscode.ThemeIcon('arrow-left');
        row.contextValue = 'explorerHome';
        row.command = { title: 'Back', command: 'partcad.explorerHome', arguments: [] };
        return row;
    }

    setItems(name: string, items: ItemMetadata) {
        this.packages[name] = items;
        this.listings[name] = (this.listings[name] ?? 0) + 1;
        this.refresh();
    }

    /** How many listings of each package the tree has been handed: see 'listed'. */
    private listings: Record<string, number> = {};

    /**
     * How many listings of 'pkg' the tree has been handed. What tells a read of
     * a package that listed it from one that did not: the daemon reports a
     * package it cannot load and answers the read all the same, and the rows
     * the tree has then are the ones from before (see 'convertObject').
     */
    listed(pkg: string): number {
        return this.listings[pkg] ?? 0;
    }

    /**
     * The object 'name' of the kind 'kind' ('part', 'sketch', 'assembly', ...)
     * of the package 'pkg' as the tree lists it, in the shape its row hands
     * 'partcad.inspectPart' and the others; undefined if the tree does not have
     * it.
     *
     * Built by 'expandItems', as the row is, so that the file the Inspector is
     * told about is decided in one place: the Inspector asks for it after a
     * conversion, when the object's type and file have just changed.
     */
    findObject<Kind extends string>(
        kind: Kind,
        pkg: string,
        name: string,
    ): { kind: Kind; name: string; pkg: string; config: PartConfig; itemPath?: string } | undefined {
        const items = this.packages[pkg];
        if (items === undefined) {
            return undefined;
        }
        const row = this.expandItems(items.dir, items).find((item) => item.itemType === kind && item.name === name);
        return row === undefined
            ? undefined
            : { kind, name: row.name, pkg: row.pkg, config: row.config, itemPath: row.itemPath };
    }

    /**
     * Which ASSY files the loaded packages say are scenes, and which assemblies.
     *
     * What the ASSY linter needs in order to pick a schema: a file only a scene
     * points at is checked without `how`, and one an assembly points at is
     * checked in full (see `PartcadLint`). This is a plain read of the package
     * contents the tree already holds - the declaration itself, not a guess at
     * it - which is why the extension answers this rather than leaving the
     * client to work it out from the files on disk.
     *
     * Absent from both sets means "unknown", not "assembly": a package that has
     * not loaded reports nothing, and a scene inside it must not be reported as
     * a broken assembly in the meantime.
     *
     * Both sets hold `pathKey`s, not paths: the caller looks a document up by
     * the editor's spelling of its path, which is not PartCAD's on Windows.
     */
    public assyFlavors(): { scenes: Set<string>; assemblies: Set<string> } {
        const scenes = new Set<string>();
        const assemblies = new Set<string>();
        for (const items of Object.values(this.packages)) {
            // Keyed rather than stored as they came: these are PartCAD's
            // spelling of the path and the caller has the editor's, which are
            // the same file spelled two ways on Windows (see `pathKey`).
            assyPaths(items.scenes).forEach((path) => scenes.add(pathKey(path)));
            assyPaths(items.assemblies).forEach((path) => assemblies.add(pathKey(path)));
        }
        return { scenes, assemblies };
    }

    getTreeItem(element: PartcadItem): vscode.TreeItem {
        return element;
    }

    async getPackageContents(name: string): Promise<PartcadItem[]> {
        const elements: PartcadItem[] = [];

        await vscode.commands.executeCommand('partcad.loadPackageContents', name);

        return elements;
    }

    expandItems(dir: string | undefined, items: ItemMetadata): PartcadItem[] {
        const elements: PartcadItem[] = [];

        items.packages = items.packages.sort((i1, i2) => {
            return i1['name'].localeCompare(i2['name']);
        });
        for (const pkg of items.packages) {
            let filepath = undefined;
            if (pkg.item_path !== undefined) {
                filepath = pkg.item_path;
            }
            elements.push(new PartcadItem(dir, pkg.name, items.name, pkg, filepath, ITEM_TYPE_PACKAGE));
        }

        items.assemblies = items.assemblies.sort((i1, i2) => {
            if (i1.type === 'alias' && i2.type !== 'alias') {
                return 1;
            }
            if (i1.type !== 'alias' && i2.type === 'alias') {
                return -1;
            }
            return i1['name'].localeCompare(i2['name']);
        });
        for (const assembly of items.assemblies) {
            let filepath = undefined;
            // The assembly types that *are* a file, so the tree can open one.
            if (assembly.type === 'assy' || assembly.type === 'urdf') {
                filepath = assembly.item_path;
            }
            elements.push(new PartcadItem(dir, assembly.name, items.name, assembly, filepath, ITEM_TYPE_ASSEMBLY));
        }

        items.parts = items.parts.sort((i1, i2) => {
            if (i1.type === 'alias' && i2.type !== 'alias') {
                return 1;
            }
            if (i1.type !== 'alias' && i2.type === 'alias') {
                return -1;
            }
            return i1['name'].localeCompare(i2['name']);
        });
        for (const part of items.parts) {
            let filepath = undefined;
            if (
                part.type === 'cadquery' ||
                part.type === 'build123d' ||
                part.type === 'chili3d' ||
                part.type === 'scad'
            ) {
                filepath = part.item_path;
            }
            elements.push(new PartcadItem(dir, part.name, items.name, part, filepath, ITEM_TYPE_PART));
        }

        items.interfaces = items.interfaces.sort((i1, i2) => {
            return i1['name'].localeCompare(i2['name']);
        });
        for (const intf of items.interfaces) {
            elements.push(new PartcadItem(dir, intf.name, items.name, intf, undefined, ITEM_TYPE_INTERFACE));
        }

        items.sketches = items.sketches.sort((i1, i2) => {
            if (i1.type === 'alias' && i2.type !== 'alias') {
                return 1;
            }
            if (i1.type !== 'alias' && i2.type === 'alias') {
                return -1;
            }
            return i1['name'].localeCompare(i2['name']);
        });
        for (const sketch of items.sketches) {
            let filepath = undefined;
            if (sketch.type === 'dxf' || sketch.type === 'svg') {
                filepath = sketch.item_path;
            }
            elements.push(new PartcadItem(dir, sketch.name, items.name, sketch, filepath, ITEM_TYPE_SKETCH));
        }

        // After the geometry, because a scene is an arrangement *of* it rather
        // than one more piece of it: the parts, assemblies and sketches a
        // package publishes come first, and what somebody put them into comes
        // at the end. Before the software for the same reason - software is not
        // geometry at all.
        const scenes = (items.scenes ?? []).slice().sort((i1, i2) => {
            if (i1.type === 'alias' && i2.type !== 'alias') {
                return 1;
            }
            if (i1.type !== 'alias' && i2.type === 'alias') {
                return -1;
            }
            return i1['name'].localeCompare(i2['name']);
        });
        for (const scene of scenes) {
            let filepath = undefined;
            // The scene types that *are* a file, so the tree can open one.
            // 'mjcf' belongs here for the same reason 'world' does: without a
            // path 'PartcadItem' cannot tell it from a scene with no source,
            // and "Open in > MuJoCo" has nothing to act on.
            //
            // Compared bare: both engine formats are declared through the
            // package that implements them ('sim-gazebo:world'), which is the
            // only spelling that resolves now that neither is in the wheel.
            if (['assy', 'world', 'mjcf'].includes(bareType(scene.type))) {
                filepath = scene.item_path;
            }
            elements.push(new PartcadItem(dir, scene.name, items.name, scene, filepath, ITEM_TYPE_SCENE));
        }

        // After the geometry, because software is what the product ships with
        // rather than what it is shaped like. No alias-last ordering as above:
        // software has no alias type to sort behind the rest.
        const software = (items.software ?? []).slice().sort((i1, i2) => i1['name'].localeCompare(i2['name']));
        for (const item of software) {
            // 'item_path' of a software object is the file itself - a firmware
            // image, a disk image, a binary - and not source anyone edits, so it
            // is not handed over as a file to open. The inspector shows it as
            // the path it is.
            elements.push(new PartcadItem(dir, item.name, items.name, item, undefined, ITEM_TYPE_SOFTWARE));
        }

        // After the objects, because these are what the objects are made in
        // rather than objects: the colours, materials and finishes the package
        // declares, each kind sorted by name, an alias after what it names as
        // above. They have no file of their own to open - a declaration is a
        // few lines of 'partcad.yaml' - and are opened in the Digital Thread.
        for (const [section, itemType] of DECLARATION_SECTIONS) {
            const declared = (items[section] ?? []).slice().sort((i1, i2) => {
                if (i1.type === 'alias' && i2.type !== 'alias') {
                    return 1;
                }
                if (i1.type !== 'alias' && i2.type === 'alias') {
                    return -1;
                }
                return i1['name'].localeCompare(i2['name']);
            });
            for (const declaration of declared) {
                elements.push(new PartcadItem(dir, declaration.name, items.name, declaration, undefined, itemType));
            }
        }

        // Last, so they never push the working objects out of view, and sorted
        // so the listing is stable between refreshes.
        const broken = (items.broken ?? []).slice().sort((i1, i2) => i1.name.localeCompare(i2.name));
        for (const item of broken) {
            elements.push(
                new PartcadItem(
                    dir,
                    item.name,
                    items.name,
                    { name: item.name, type: item.kind, desc: item.reason },
                    undefined,
                    ITEM_TYPE_BROKEN,
                ),
            );
        }

        return elements;
    }

    getChildren(element?: PartcadItem): Thenable<PartcadItem[]> {
        if (element) {
            if (element.name in this.packages) {
                return Promise.resolve(this.expandItems(element.dir, this.packages[element.name]));
            } else {
                return this.getPackageContents(element.name);
            }
        }

        const home = this.homeRow();
        if (!(this.root in this.packages)) {
            return Promise.resolve(home === undefined ? [] : [home]);
        }

        const items = this.expandItems(this.packages[this.root].dir, this.packages[this.root]);
        return Promise.resolve(home === undefined ? items : [home, ...items]);
    }

    private _onDidChangeTreeData: vscode.EventEmitter<PartcadItem | undefined | null> = new vscode.EventEmitter<
        PartcadItem | undefined | null
    >();
    readonly onDidChangeTreeData: vscode.Event<PartcadItem | undefined | null> = this._onDidChangeTreeData.event;

    refresh(): void {
        this._onDidChangeTreeData.fire(undefined);
    }

    public async exportToSVG(item: PartcadItem) {
        await this.doExportItem('svg', 'SVG files', 'svg', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToPNG(item: PartcadItem) {
        await this.doExportItem('png', 'PNG files', 'png', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToJPEG(item: PartcadItem) {
        await this.doExportItem('jpeg', 'JPEG files', 'jpg', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToSTEP(item: PartcadItem) {
        await this.doExportItem('step', 'STEP files', 'step', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToSTL(item: PartcadItem) {
        await this.doExportItem('stl', 'STL files', 'stl', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportTo3MF(item: PartcadItem) {
        await this.doExportItem('3mf', '3MF files', '3mf', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToThreeJS(item: PartcadItem) {
        await this.doExportItem('threejs', 'ThreeJS files', 'json', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToOBJ(item: PartcadItem) {
        await this.doExportItem('obj', 'OBJ files', 'obj', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToIGES(item: PartcadItem) {
        await this.doExportItem('iges', 'IGES files', 'iges', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async exportToGLTF(item: PartcadItem) {
        await this.doExportItem('gltf', 'glTF files', 'json', item);
        await vscode.commands.executeCommand('partcad.getStats');
    }

    public async doExportItem(exportType: string, displayString: string, fileExt: string, item: PartcadItem) {
        const itemType = item.itemType;
        const itemPkg = item.pkg;
        const itemName = item.name;
        const params = item.params;

        await vscode.window.withProgress(
            {
                location: vscode.ProgressLocation.Notification,
                title: `${itemName}`,
                cancellable: false,
            },
            (progress, _token) => {
                progress.report({ message: 'Exporting...', increment: 10 });

                const process = new Promise((resolve, reject) => {
                    if (this._exportResolve) {
                        this._exportResolve(undefined);
                    }
                    this._exportResolve = resolve;

                    // TODO(clairbee): use the package path, instead of the workspace root

                    let uri = undefined;
                    if (item.dir) {
                        uri = vscode.Uri.file(item.dir);
                    }

                    let filters: { [name: string]: string[] } = {};
                    filters[displayString] = [fileExt];
                    vscode.window
                        .showSaveDialog({
                            title: 'Select the output filename',
                            filters: filters,
                            defaultUri: uri,
                        })
                        .then(
                            (uri: vscode.Uri | undefined) => {
                                if (!uri) {
                                    // Do NOT wait for an outside call of this._showResolve()
                                    reject();

                                    return new Promise((_resolve, reject) => {
                                        reject();
                                    });
                                }

                                const path = uri.fsPath;
                                if (itemType === ITEM_TYPE_PART) {
                                    return vscode.commands.executeCommand(
                                        'partcad.exportPart',
                                        exportType,
                                        path,
                                        itemPkg,
                                        itemName,
                                        params,
                                    );
                                } else if (itemType === ITEM_TYPE_ASSEMBLY) {
                                    return vscode.commands.executeCommand(
                                        'partcad.exportAssembly',
                                        exportType,
                                        path,
                                        itemPkg,
                                        itemName,
                                        params,
                                    );
                                } else if (itemType === ITEM_TYPE_SCENE) {
                                    return vscode.commands.executeCommand(
                                        'partcad.exportScene',
                                        exportType,
                                        path,
                                        itemPkg,
                                        itemName,
                                        params,
                                    );
                                } else {
                                    // Do NOT wait for an outside call of this._showResolve()
                                    reject();

                                    return new Promise((_resolve, reject) => {
                                        reject();
                                    });
                                }
                            },
                            () => {},
                        )
                        .then(
                            () => {
                                // Wait for an outside call of this._showResolve()
                            },
                            () => {
                                reject();
                            },
                        );
                });

                return process;
            },
        );
    }

    private _exportResolve?: (value: any) => void;

    /**
     * exportDone is called when lsp_server tells the extension that the show command is complete
     */
    public exportDone() {
        if (this._exportResolve) {
            this._exportResolve(undefined);
        }
    }
}
