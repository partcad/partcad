//
// PartCAD, 2024
//
// Author: Roman Kuzmenko
// Created: 2024-12-28
//
// Licensed under Apache License, Version 2.0.
//

import * as vscode from 'vscode';
import * as path from 'path';

import { convertToTokens, isConvertKind } from './conversions';
import { EXPLORER_CLICK, rowKey } from './explorerClicks';
import { FIND_IN_TOKEN, orderedBy } from './findIn';

/**
 * An object type without the package that declares it.
 *
 * A file format a plugin package implements is written as a full resource path
 * -- `sim-gazebo:world`, `sim-mujoco:mjcf` -- because that is what resolves it,
 * and the engine scene formats are all of them now: PartCAD itself ships no
 * simulator and no simulator's scene format. The tree only ever asks *which
 * format* a scene is, never whose, so it compares the part after the last ':'.
 */
export function bareType(objectType: string | undefined): string {
    return (objectType ?? '').split(':').pop() ?? '';
}

/**
 * The 2D drawing formats an object can be held in: AutoCAD's two.
 *
 * A sketch PartCAD reads from a DXF is one, and so is a part or an assembly
 * whose type a plugin package implements for either format -- 'cadcraft:dwg',
 * 'cadcraft:dxf' -- which is why the type is compared bare. These are the
 * objects CADCraft, a drafting application, has anything to open: a solid
 * PartCAD would have to draw first, and an edit to a drawing of it would have
 * nowhere to go back to.
 */
export const DRAWING_TYPES = ['dwg', 'dxf'];

export function isDrawing(objectType: string | undefined): boolean {
    return DRAWING_TYPES.includes(bareType(objectType).toLowerCase());
}

/**
 * The sketch types PartCAD reads from a file, inlined from
 * `partcad.shape.SKETCH_EXTENSION_MAPPING`: every one of them is a sketch PartCAD
 * can draw as a DXF, and so one an application that opens drawings can be
 * handed -- as it is when it already is a DXF, and converted when it is an SVG
 * or a CadQuery or build123d script (`pc ide open --kind sketch`).
 */
export const CONVERTIBLE_SKETCH_TYPES = ['svg', 'dxf', 'cadquery', 'build123d'];

/** The sketch types that are scripts: a sketch PartCAD runs to draw, rather than a drawing it reads. */
const SKETCH_SCRIPT_TYPES = ['cadquery', 'build123d'];

export const ITEM_TYPE_NONE = 'none';
export const ITEM_TYPE_PACKAGE = 'package';
export const ITEM_TYPE_SKETCH = 'sketch';
export const ITEM_TYPE_INTERFACE = 'interface';
export const ITEM_TYPE_PART = 'part';
export const ITEM_TYPE_ASSEMBLY = 'assembly';
export const ITEM_TYPE_SOFTWARE = 'software';
/**
 * A placed arrangement of objects - a workcell, a table, a simulation world.
 *
 * Built out of the very same files an assembly is, and every operation that
 * works on an assembly works on one; what separates them is that a scene states
 * only where things are, never how they got there. See `partcad.scene`.
 */
export const ITEM_TYPE_SCENE = 'scene';
/**
 * A colour, a material and a finish the package declares ('colors:',
 * 'materials:', 'finishes:'): what its objects are made in, rather than objects.
 *
 * Listed beside the objects, because a package of vendor colours is a package
 * with something in it, and opened in a Digital Thread of their own - the Design
 * group alone, with its CMF tab - as an interface is (see docs/design/cmf.md).
 * The values are the kinds PartCAD calls them, which is what the panel and the
 * daemon are told.
 */
export const ITEM_TYPE_COLOR = 'color';
export const ITEM_TYPE_MATERIAL = 'material';
export const ITEM_TYPE_FINISH = 'finish';
export const DECLARATION_ITEM_TYPES = [ITEM_TYPE_COLOR, ITEM_TYPE_MATERIAL, ITEM_TYPE_FINISH];

/** What the context value of a row that is a tool ends with: a part or an assembly with a 'tool:' section. */
export const TOOL_TOKEN = ';tool';

/** The icon of each: a palette, a substance, a sheen. Themed, so that they need no asset of their own. */
const DECLARATION_ICONS: Record<string, string> = {
    [ITEM_TYPE_COLOR]: 'symbol-color',
    [ITEM_TYPE_MATERIAL]: 'beaker',
    [ITEM_TYPE_FINISH]: 'sparkle',
};

/**
 * An object the package declares but PartCAD could not create.
 *
 * Shown rather than omitted: a package that lists nothing looks exactly like an
 * empty one, so silently dropping these leaves the user with no way to tell that
 * something is wrong, let alone what.
 */
export const ITEM_TYPE_BROKEN = 'broken';

/**
 * The object types whose file the Explorer opens for editing -- the rows
 * "Edit" is on, and the files a `partcad.yaml` links to -- by kind, each with
 * the extension it is stored in: an object declared without a `path:` is read
 * from `<name>.<extension>` (`SourceFile.locate_source`). A format a plugin
 * package implements declares its extension there, where a client cannot read
 * it, so it has none here and only the daemon's listing says what its file is.
 *
 * A scene's type is compared bare, for the reason `bareType` gives; every other
 * kind's as it is written. `packageConfigNavigation.test.ts` holds the extensions to
 * `PART_TYPE_CHOICES` and the conversion targets, which are held to PartCAD's
 * own tables in turn.
 */
export const EDITABLE_SOURCES: Record<string, Record<string, string | undefined>> = {
    [ITEM_TYPE_ASSEMBLY]: { assy: 'assy', urdf: 'urdf' },
    [ITEM_TYPE_PART]: { cadquery: 'py', build123d: 'py', chili3d: 'chili', scad: 'scad' },
    [ITEM_TYPE_SKETCH]: { dxf: 'dxf', svg: 'svg', cadquery: 'py', build123d: 'py' },
    [ITEM_TYPE_SCENE]: { assy: 'assy', world: undefined, mjcf: undefined },
};

/** The entry of `EDITABLE_SOURCES` an object of ``kind`` and ``objectType`` is, if any. */
function editableType(kind: string, objectType: string | undefined): string | undefined {
    const types = EDITABLE_SOURCES[kind];
    if (types === undefined || objectType === undefined) {
        return undefined;
    }
    const type = kind === ITEM_TYPE_SCENE ? bareType(objectType) : objectType;
    return Object.prototype.hasOwnProperty.call(types, type) ? type : undefined;
}

/** Whether an object of ``kind`` and ``objectType`` has a file the Explorer opens for editing. */
export function hasEditableSource(kind: string, objectType: string | undefined): boolean {
    return editableType(kind, objectType) !== undefined;
}

/**
 * The file an object of ``kind`` and ``objectType`` called ``name`` is read
 * from when its declaration names none, relative to its package; undefined
 * when it has no file to edit, or when only the daemon knows which.
 */
export function impliedSource(kind: string, objectType: string | undefined, name: string): string | undefined {
    const type = editableType(kind, objectType);
    const extension = type === undefined ? undefined : EDITABLE_SOURCES[kind][type];
    return extension === undefined ? undefined : `${name}.${extension}`;
}

export type PartConfig = {
    name: string;
    desc?: string;
    type: string;
    // eslint-disable-next-line @typescript-eslint/naming-convention
    item_path?: string;
    /** A package's directory: where its `partcad.yaml` is. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    item_dir?: string;
    /** A colour's, a material's or a finish's display as written, for its row. */
    display?: string;
    /** Whether a colour, a material or a finish is a claim, or only a picture. */
    manufacturable?: boolean;
    /** The parameters it declares, by name, each as PartCAD normalized it (`type`, `default`, ...). */
    parameters?: Record<string, Record<string, unknown>>;
    /** An SVG sketch's 'origin:': where its (0, 0) is, 'page' or 'drawing' (`partcad.sketch_factory_svg`). */
    origin?: string;
    /** What a part or an assembly is ordered by, where it says both: who sells it and their SKU, as written. */
    vendor?: string;
    sku?: string | number;
    /** What kind of tool it says it is, where it is one: what a shop may hold (see 'PartcadShops.ts'). */
    tool?: { type?: string };
};

/**
 * Where an SVG sketch's (0, 0) is, as its declaration says - what `pc ide open
 * --origin` takes, so that an application is handed the sketch at the
 * coordinates it has in PartCAD - or undefined where it says nothing usable.
 */
export function sketchOrigin(config: PartConfig | undefined): string | undefined {
    const origin = config?.origin;
    return origin === 'page' || origin === 'drawing' ? origin : undefined;
}

/** Whether ``file`` is in a folder of this window's workspace. */
function isInWorkspace(file: string): boolean {
    return vscode.workspace.getWorkspaceFolder(vscode.Uri.file(file)) !== undefined;
}

/**
 * A package's name as a row of the package ``parentName`` shows it: the part
 * after the parent's, which is the key it is declared under in the parent's
 * `dependencies:`, or the name of its subfolder.
 */
export function shortenName(name: string, parentName: string): string {
    if (name.startsWith(parentName)) {
        name = name.substring(parentName.length);
        while (name.startsWith('/')) {
            name = name.substring(1);
        }
    }
    return name;
}

export class PartcadItem extends vscode.TreeItem {
    params: { [id: string]: string };

    /**
     * What a click on the row does: shows the object (or says why it could not
     * be loaded). VS Code calls it opening the row.
     *
     * The row's own `command` is `partcad.explorerClick` with the row, which
     * runs this -- unless the click is the second of a double-click, which goes
     * to the object's declaration instead (see `explorerClicks.ts`). A tree
     * hands a command nothing to tell the two apart by.
     */
    open: vscode.Command | undefined;

    constructor(
        public readonly dir: string | undefined,
        public readonly name: string,
        public pkg: string,
        public config: PartConfig,
        public itemPath: string | undefined,
        public itemType: string,
    ) {
        super(
            itemType === ITEM_TYPE_PACKAGE ? shortenName(name, pkg) : name,
            itemType === ITEM_TYPE_PACKAGE
                ? vscode.TreeItemCollapsibleState.Collapsed
                : vscode.TreeItemCollapsibleState.None,
        );
        this.params = {};
        this.config = config;
        // What the tree knows a row by across refreshes, and what 'reveal'
        // finds a row by: the tree makes new rows every time it is asked, so a
        // row handed to 'reveal' is never one the tree has seen.
        this.id = rowKey({ itemType, pkg, name, of: itemType === ITEM_TYPE_BROKEN ? config.type : undefined });
        if (itemType === ITEM_TYPE_PACKAGE) {
            this.tooltip = name;
            if (config.desc !== undefined && config.desc !== 'undefined') {
                this.tooltip += `\n${config.desc}`;
            }
        } else if (config.desc !== undefined && config.desc !== 'undefined') {
            this.tooltip = `${config.desc}`;
        }
        // this.description = `${config.desc}`;

        if (DECLARATION_ITEM_TYPES.includes(itemType)) {
            this.iconPath = new vscode.ThemeIcon(DECLARATION_ICONS[itemType]);
            // Greyed beside the name, as a broken item's reason is: what it is
            // drawn in, and that it is only a picture, are what tell one colour
            // from the next without opening it.
            const marks = [config.display, config.manufacturable === false ? 'display only' : undefined];
            this.description = marks.filter((mark) => mark).join(' · ') || undefined;
            // One value for the three: the same command opens each, and nothing
            // in the context menu is about one kind and not the others.
            this.contextValue = 'cmf';
            this.open = {
                title: 'Display',
                command: 'partcad.inspectCmf',
                arguments: [{ name, pkg, config, itemPath, kind: itemType }],
            };
        } else if (itemType === ITEM_TYPE_BROKEN) {
            // Themed rather than one of the bundled SVGs, so it reads as an
            // error in both light and dark themes without a second asset.
            this.iconPath = new vscode.ThemeIcon('warning', new vscode.ThemeColor('problemsWarningIcon.foreground'));
            // The reason is put in 'description' as well as the tooltip: it
            // shows greyed out next to the name, which is what makes the problem
            // visible without hovering over every row.
            this.description = config.desc;
            this.tooltip = `${name}\n\n${config.desc ?? 'This object could not be loaded.'}`;
            this.contextValue = 'brokenItem';
            this.open = {
                title: 'Why can this not be loaded?',
                command: 'partcad.showBrokenItem',
                arguments: [{ name, pkg, reason: config.desc }],
            };
        } else if (itemType === ITEM_TYPE_PACKAGE) {
            this.iconPath = {
                light: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'light', 'file-submodule.svg')),
                dark: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'dark', 'file-submodule.svg')),
            };
            this.contextValue = itemPath === undefined ? 'package' : 'packageWithCode';
            this.open = {
                title: 'Inspect',
                command: 'partcad.inspectPackage',
                arguments: [{ name, pkg, config, itemPath }, {/*params*/}],
            };
        } else if (itemType === ITEM_TYPE_SKETCH) {
            this.iconPath = {
                light: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'light', 'misc.svg')),
                dark: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'dark', 'misc.svg')),
            };
            // Every sketch PartCAD reads from a file can be opened in an
            // application that edits drawings ("Edit in... > CADCraft"): a DXF as it
            // is, an SVG or a script converted into one. A DXF gets a value of its
            // own, as a 'kicad' part does below, and so does a CadQuery or
            // build123d script, which is converted on the way rather than handed
            // over; a sketch with no file of its own -- 'basic', an alias -- has
            // nothing to open and stays 'sketch'. All three with a file are
            // opened for editing ("Edit"), as the script a part is written in is.
            const script = SKETCH_SCRIPT_TYPES.includes(bareType(config.type));
            if (itemPath !== undefined) {
                this.contextValue = isDrawing(config.type)
                    ? 'sketchDrawing'
                    : script
                      ? 'sketchScript'
                      : 'sketchWithCode';
            } else if (config?.item_path && CONVERTIBLE_SKETCH_TYPES.includes(bareType(config.type))) {
                this.contextValue = 'sketchScript';
            } else {
                this.contextValue = 'sketch';
            }
            this.open = {
                title: 'Inspect',
                command: 'partcad.inspectSketch',
                arguments: [{ name, pkg, config, itemPath }, {/*params*/}],
            };
        } else if (itemType === ITEM_TYPE_INTERFACE) {
            this.iconPath = {
                light: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'light', 'interface.svg')),
                dark: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'dark', 'interface.svg')),
            };
            this.contextValue = itemPath === undefined ? 'interface' : 'interfaceWithCode';
            this.open = {
                title: 'Inspect',
                command: 'partcad.inspectInterface',
                arguments: [{ name, pkg, config, itemPath }, {/*params*/}],
            };
        } else if (itemType === ITEM_TYPE_SCENE) {
            this.iconPath = {
                light: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'light', 'globe.svg')),
                dark: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'dark', 'globe.svg')),
            };
            // A scene held in a simulator's own format gets a context value of
            // its own: those are the scenes another application can open,
            // because a '.world' file *is* what Gazebo reads and an MJCF model
            // *is* what MuJoCo reads. An ASSY scene is PartCAD's own format and
            // is nothing but references to the parts of a package, so there is
            // nothing to hand over. Only once there is a file, though - the
            // value is what puts "Edit in..." and "Open source" on the row,
            // and neither has anything to act on without one.
            //
            // Each takes only its own format. Nothing converts between them
            // here: an engine's scene format is implemented by that engine's
            // plugin package, and `pc ide open` is handed a file with no package
            // around it to reach either implementation through.
            //
            // The type is compared bare, because a scene declares one of these
            // as 'sim-gazebo:world' or 'sim-mujoco:mjcf' -- through the package
            // that implements it, which is the only spelling that resolves.
            this.contextValue =
                itemPath === undefined
                    ? 'scene'
                    : bareType(config.type) === 'world'
                      ? 'sceneWorld'
                      : bareType(config.type) === 'mjcf'
                        ? 'sceneMjcf'
                        : 'sceneWithCode';
            this.open = {
                title: 'Inspect',
                command: 'partcad.inspectScene',
                arguments: [{ name, pkg, config, itemPath }, {/*params*/}],
            };
        } else if (itemType === ITEM_TYPE_ASSEMBLY) {
            this.iconPath = {
                light: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'light', 'extensions.svg')),
                dark: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'dark', 'extensions.svg')),
            };
            // An assembly read from a drawing (an 'import:' reader for DWG or DXF)
            // is one CADCraft can be pointed at, so it is told apart like a
            // drawing sketch above and a drawing part below.
            this.contextValue =
                itemPath !== undefined ? 'assemblyWithCode' : isDrawing(config.type) ? 'assemblyDrawing' : 'assembly';
            this.open = {
                title: 'Inspect',
                command: 'partcad.inspectAssembly',
                arguments: [{ name, pkg, config, itemPath }, {/*params*/}],
            };
        } else if (itemType === ITEM_TYPE_SOFTWARE) {
            // The icon parts used before they moved to 'database': software is a
            // file the package ships rather than geometry, which is what this
            // icon said about a part and says about software just as well.
            this.iconPath = {
                light: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'light', 'file-binary.svg')),
                dark: vscode.Uri.file(path.join(__filename, '..', '..', 'resources', 'dark', 'file-binary.svg')),
            };
            // No 'WithCode' variant: a software object's file is a firmware or
            // disk image rather than source, so the explorer hands over no path
            // for it and there is nothing for the 'Edit' actions to open.
            this.contextValue = 'software';
            this.open = {
                title: 'Inspect',
                command: 'partcad.inspectSoftware',
                arguments: [{ name, pkg, config, itemPath }, {/*params*/}],
            };
        } else {
            if (config.type === 'alias') {
                this.iconPath = {
                    light: vscode.Uri.file(
                        path.join(__filename, '..', '..', 'resources', 'light', 'file-symlink-file.svg'),
                    ),
                    dark: vscode.Uri.file(
                        path.join(__filename, '..', '..', 'resources', 'dark', 'file-symlink-file.svg'),
                    ),
                };
            } else {
                this.iconPath = new vscode.ThemeIcon('database');
            }
            // As with a world scene above: a 'kicad' part is the one kind of
            // part KiCad can be pointed at, because the board it is generated
            // from is a file beside it (see the 'kicad' entry of 'builtin/open/partcad.yaml' and
            // 'partcad_client.external'). 'itemPath' stays undefined for it -
            // what the tree would open is the STEP KiCad writes, not source.
            //
            // A part read from a drawing ('cadcraft:dwg') is told apart the same
            // way, for CADCraft: what it is handed is the DWG or the DXF itself.
            this.contextValue =
                config.type === 'kicad'
                    ? 'partKicad'
                    : isDrawing(config.type)
                      ? 'partDrawing'
                      : itemPath === undefined
                        ? 'part'
                        : 'partWithCode';
            this.open = {
                title: 'Inspect',
                command: 'partcad.inspectPart',
                arguments: [{ name, pkg, config, itemPath }, {/*params*/}],
            };
        }
        if (this.open !== undefined) {
            this.command = { title: this.open.title, command: EXPLORER_CLICK, arguments: [this] };
        }
        // The types the Explorer's "Convert to" menu offers, after the value
        // every other menu compares: each of its entries shows on the rows
        // whose value carries ';convertTo:<its type>', so that a menu, which
        // VS Code declares once for every row, lists only the types this object
        // can become (see 'conversions.ts'). Every clause naming a value matches
        // it as a prefix (`viewItem =~ /^part(;|$)/`), which the tokens leave
        // as it was.
        if (isConvertKind(itemType) && this.contextValue !== undefined) {
            this.contextValue += convertToTokens(itemType, { pkg, itemPath, config }, isInWorkspace);
        }
        // And so does what is ordered by a vendor's SKU, for "Find in...". Only
        // that it can be looked for: at whom is asked when it is (see 'findIn.ts').
        if ((itemType === ITEM_TYPE_PART || itemType === ITEM_TYPE_ASSEMBLY) && orderedBy(config) !== undefined) {
            this.contextValue += FIND_IN_TOKEN;
        }
        // And what is a tool, for "Add to My Shop".
        if ((itemType === ITEM_TYPE_PART || itemType === ITEM_TYPE_ASSEMBLY) && config.tool !== undefined) {
            this.contextValue += TOOL_TOKEN;
        }
    }
}
