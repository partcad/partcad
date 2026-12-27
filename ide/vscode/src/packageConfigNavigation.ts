//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

/**
 * Getting around a package's `partcad.yaml`: from an Explorer row to where it is
 * declared ("Go to Declaration", and a double-click on the row); from a
 * declaration to the file the object is made from (a link, followed with
 * Ctrl+click, that does what "Edit" does on the row); and from a `part:`, an
 * `assembly:` or a `scene:` of an ASSY file to the object it places (a link
 * that does what a double-click on the object's row does). A link selects the
 * object in the Explorer too, as the click on its row would have.
 *
 * All of it reads the editor's text, saved or not, through `declarations.ts`
 * and `assyReferences.ts`; none of it asks the daemon where anything is. Where
 * the text does not say what a link needs -- the file of a type a plugin
 * package implements, a path written as a template expression, the package an
 * ASSY file belongs to -- the Explorer's listings do.
 */

import * as fs from 'fs';
import * as path from 'path';
import * as vscode from 'vscode';

import { activity } from './common/activity';

import { AssyReference, assyReferences, referencePattern } from './assyReferences';
import { configReferences } from './configReferences';
import { traceError } from './common/log/logging';
import {
    DEPENDENCIES_SECTION,
    SECTION_OF,
    Span,
    findDeclaration,
    isTemplated,
    sectionsOf,
    spanWithin,
} from './declarations';
import {
    EDITABLE_SOURCES,
    ITEM_TYPE_BROKEN,
    ITEM_TYPE_PACKAGE,
    PartConfig,
    hasEditableSource,
    impliedSource,
    shortenName,
} from './PartcadItem';
import { normalizeResourcePath, resolveResourcePath } from './resourcePaths';

/** What a `partcad.yaml` link runs, with the file and the object: what "Edit" does on the object's row. */
export const EDIT_OBJECT_SOURCE = 'partcad.editObjectSource';

/** What a `partcad.yaml` link to an object runs, with the reference: what a click on the object's row does. */
export const SHOW_OBJECT = 'partcad.showObject';

/** What an ASSY file's link runs, with the reference: what a double-click on the object's row does. */
export const OPEN_REFERENCE = 'partcad.openReference';

/** The documents the reference links are offered in: ASSY files, whatever language they are shown as. */
export const ASSY_SELECTOR: vscode.DocumentSelector = [
    { scheme: 'file', language: 'partcad-assy' },
    { scheme: 'file', pattern: '**/*.assy' },
];

/** The documents the links are offered in: a package's `partcad.yaml`, whatever language it is shown as. */
export const PACKAGE_CONFIG_SELECTOR: vscode.DocumentSelector = [
    { scheme: 'file', language: 'partcad-yaml' },
    { scheme: 'file', pattern: '**/partcad.yaml' },
];

/** A row of the Explorer, as much of it as says where it is declared. */
export interface RowLike {
    itemType: string;
    name: string;
    pkg: string;
    config?: Partial<PartConfig>;
    /** The keys of its declaration to go to, outermost first: `['manufacturing', 'fff']`. The declaration, when absent. */
    within?: string[];
}

/** Where a row is declared: in which package's `partcad.yaml`, under which section, by which key. */
export interface DeclarationOf {
    pkg: string;
    section: string;
    name: string;
}

/**
 * Where the object or the package a row is is declared; undefined for a row
 * that is neither.
 *
 * An object is declared in its own package, in its kind's section. A package
 * is declared in the package it is listed under, as a dependency -- or not at
 * all, when it is a subfolder of that package, which the caller finds out by
 * not finding the key. An object that could not be loaded is declared like
 * any other of its kind; the row keeps the kind as its type.
 */
export function declarationOf(row: RowLike): DeclarationOf | undefined {
    if (!row.pkg) {
        return undefined;
    }
    if (row.itemType === ITEM_TYPE_PACKAGE) {
        return { pkg: row.pkg, section: DEPENDENCIES_SECTION, name: shortenName(row.name, row.pkg) };
    }
    const kind = row.itemType === ITEM_TYPE_BROKEN ? row.config?.type : row.itemType;
    const section = kind === undefined ? undefined : SECTION_OF[kind];
    return section === undefined ? undefined : { pkg: row.pkg, section, name: row.name };
}

/**
 * Open the file an object is made from for editing, and show the object: what
 * "Edit" does on its row in the Explorer, and what a link to the file in a
 * `partcad.yaml` does.
 */
export async function editSource(file: string): Promise<void> {
    await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(file), 'default', {
        viewColumn: vscode.ViewColumn.One,
        preview: true,
    });
    await vscode.commands.executeCommand('partcad.inspectFile', file);
}

/** What the status bar says when the cursor could not be put on the declaration itself. */
function notFound(where: DeclarationOf, how: 'template' | 'section' | undefined): string {
    if (where.section === DEPENDENCIES_SECTION) {
        return `'${where.name}' is a subfolder of ${where.pkg}, not a dependency it declares.`;
    }
    if (how === 'template') {
        return `'${where.name}' is made by a template here rather than declared by name.`;
    }
    return `'${where.name}' is not declared by name under '${where.section}:' in this file.`;
}

/**
 * Open the `partcad.yaml` that declares a row, with the cursor at the start of
 * the declaration.
 *
 * In the editor "Edit" opens a package's `partcad.yaml` in, kept open rather
 * than in preview, as a double-click keeps a file open elsewhere in VS Code.
 * Where the file declares the name only through a template, the cursor goes to
 * the entry the template is written as; where it does not declare it at all,
 * to the section it would be in -- except for a package, which is then a
 * subfolder, and the file opens as it is. The status bar says which.
 *
 * A row that says which key of the declaration it is about (`within`) puts the
 * cursor there, or on the last of the keys leading to it that is written.
 *
 * ``configOf`` is where each package's `partcad.yaml` is
 * (`PartcadExplorer.packageConfigPath`).
 */
export async function goToDeclaration(row: RowLike, configOf: (pkg: string) => string | undefined): Promise<void> {
    const where = declarationOf(row);
    if (where === undefined) {
        return;
    }
    const file = configOf(where.pkg);
    if (file === undefined) {
        activity.warning(`It is not known where the partcad.yaml of ${where.pkg} is.`);
        return;
    }
    if (!fs.existsSync(file)) {
        activity.warning(
            `${file} is not on this machine (it is where the PartCAD daemon runs), so it cannot be opened here.`,
        );
        return;
    }
    // The open document, unsaved edits and all, if it is open: what is
    // searched is what the cursor is put into.
    const document = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
    let found = findDeclaration(document.getText(), where.section, where.name);
    if (found?.how === 'section' && where.section === DEPENDENCIES_SECTION) {
        found = undefined;
    }
    const editor = await vscode.window.showTextDocument(document, {
        viewColumn: vscode.ViewColumn.One,
        preview: false,
    });
    if (found !== undefined) {
        const span =
            (found.how === 'declaration' && row.within !== undefined
                ? spanWithin(document.getText(), where.section, where.name, row.within)
                : undefined) ?? found.span;
        const at = new vscode.Position(span.line, span.start);
        editor.selection = new vscode.Selection(at, at);
        editor.revealRange(new vscode.Range(at, at), vscode.TextEditorRevealType.InCenterIfOutsideViewport);
    }
    if (found?.how !== 'declaration') {
        activity.info(notFound(where, found?.how));
    }
}

/** An object as the Explorer's listing has it, for what the text does not say. */
export interface Listed {
    type?: string;
    /** The file "Edit" opens: set only for an object that has one. */
    itemPath?: string;
}

/** A link from a declaration to the file its object is made from. */
export interface SourceLink {
    /** The `path:` value, or the name when the declaration has no `path:`. */
    span: Span;
    file: string;
    kind: string;
    name: string;
}

/**
 * The links in the text of a `partcad.yaml` in the directory ``dir``: one per
 * declaration of an object whose file "Edit" opens (`EDITABLE_SOURCES`), on its
 * `path:` value where it has one and on its name where the name is what the
 * file is called.
 *
 * The type and the path are read from the text, so a link follows an edit
 * before it is saved; ``lookup`` answers from the Explorer's listing for what
 * the text leaves open -- a type written as an expression, a path written as
 * one, the file of a format a plugin implements. Whether the file is there is
 * the caller's to ask.
 */
export function sourceLinks(
    text: string,
    dir: string,
    lookup: (kind: string, name: string) => Listed | undefined,
): SourceLink[] {
    const links: SourceLink[] = [];
    const sections = sectionsOf(text);
    for (const kind of Object.keys(EDITABLE_SOURCES)) {
        for (const declaration of sections.get(SECTION_OF[kind])?.declarations ?? []) {
            const written = declaration.fields.path;
            const literal = written !== undefined && !isTemplated(written.value);
            // A key a loop makes is several objects, or one whose name only
            // rendering knows: nothing but a path written out names its file.
            if (declaration.templated && !literal) {
                continue;
            }
            const listed = declaration.templated ? undefined : lookup(kind, declaration.name);
            const typed = declaration.fields.type;
            const type = typed !== undefined && !isTemplated(typed.value) ? typed.value : listed?.type;
            if (!hasEditableSource(kind, type)) {
                continue;
            }
            let file: string | undefined;
            if (written !== undefined) {
                file = literal ? path.resolve(dir, written.value) : listed?.itemPath;
            } else {
                const implied = impliedSource(kind, type, declaration.name);
                file = implied !== undefined ? path.join(dir, implied) : listed?.itemPath;
            }
            if (file !== undefined) {
                links.push({
                    span: written !== undefined ? written.span : declaration.nameSpan,
                    file,
                    kind,
                    name: declaration.name,
                });
            }
        }
    }
    return links;
}

/** Whether ``file`` is a file that is there. */
async function isFile(file: string): Promise<boolean> {
    try {
        return (await fs.promises.stat(file)).isFile();
    } catch {
        return false;
    }
}

/** What the links in a `partcad.yaml` are worked out with, beside its text: the Explorer, as far as it goes. */
export interface ConfigLinkSource {
    /**
     * The objects of the package with that `partcad.yaml`, as the Explorer lists
     * them (`PartcadExplorer.packageWithConfig`); undefined for a package it has
     * not listed, whose file links are then the ones the text alone gives.
     */
    listing(file: string): { itemType: string; name: string; config: PartConfig; itemPath?: string }[] | undefined;
    /**
     * The package with that `partcad.yaml`, where it is already known
     * (`PartcadExplorer.nameOfConfig`): what a reference's tooltip says it
     * resolves to.
     */
    packageOf(file: string): string | undefined;
}

/**
 * The links in a `partcad.yaml`: from each declaration to the file its object
 * is made from (`sourceLinks`), for the files that are there, running
 * `EDIT_OBJECT_SOURCE`; and from every other name of an object -- each object
 * and dependency declared, and each object a declaration points at
 * (`configReferences`) -- to that object, running `SHOW_OBJECT`.
 *
 * A document link is underlined as a link always is, and followed with
 * Ctrl+click (Cmd+click on macOS, or Alt+click where `editor.multiCursorModifier`
 * gives Ctrl to the cursors). An object's name that is the name of its file
 * too is the file's link, which shows and selects the object as well.
 */
export class PackageConfigLinks implements vscode.DocumentLinkProvider {
    constructor(private readonly source: ConfigLinkSource) {}

    async provideDocumentLinks(document: vscode.TextDocument): Promise<vscode.DocumentLink[]> {
        if (document.uri.scheme !== 'file') {
            return [];
        }
        const config = document.uri.fsPath;
        const text = document.getText();
        const rows = this.source.listing(config);
        const candidates = sourceLinks(text, path.dirname(config), (kind, name) => {
            const row = rows?.find((item) => item.itemType === kind && item.name === name);
            return row === undefined ? undefined : { type: row.config?.type, itemPath: row.itemPath };
        });
        const present = await Promise.all(candidates.map((candidate) => isFile(candidate.file)));
        const links = candidates
            .filter((_candidate, index) => present[index])
            .map((candidate) => {
                const { line, start, end } = candidate.span;
                const object: SourceObject = { kind: candidate.kind, name: candidate.name, config };
                const link = new vscode.DocumentLink(
                    new vscode.Range(line, start, line, end),
                    commandUri(EDIT_OBJECT_SOURCE, [candidate.file, object]),
                );
                link.tooltip = `Edit ${path.basename(candidate.file)}`;
                return link;
            });
        const taken = new Set(links.map((link) => `${link.range.start.line}:${link.range.start.character}`));
        const current = this.source.packageOf(config);
        for (const reference of configReferences(text)) {
            const { line, start, end } = reference.span;
            if (taken.has(`${line}:${start}`)) {
                continue;
            }
            taken.add(`${line}:${start}`);
            const args: ObjectLink = { kind: reference.kind, pattern: reference.pattern, config };
            const link = new vscode.DocumentLink(
                new vscode.Range(line, start, line, end),
                commandUri(SHOW_OBJECT, [args]),
            );
            link.tooltip = `Show ${describeTarget(reference, current)}`;
            links.push(link);
        }
        return links;
    }
}

/** What a reference names, for a person: resolved where the package it is written in is known. */
function describeTarget(reference: Pick<ObjectLink, 'kind' | 'pattern'>, current: string | undefined): string {
    if (current === undefined) {
        const written = reference.kind === ITEM_TYPE_PACKAGE ? reference.pattern.slice(0, -1) : reference.pattern;
        return `the ${reference.kind} '${written.replace(/^:/, '')}'`;
    }
    const [pkg, item] = resolveResourcePath(current, reference.pattern);
    return reference.kind === ITEM_TYPE_PACKAGE ? `the package ${pkg}` : `${pkg}:${item}`;
}

/** What a `partcad.yaml` link to an object is about: its kind, the reference, and the file it is written in. */
export interface ObjectLink {
    kind: string;
    /** As `ConfigReference.pattern`. */
    pattern: string;
    /** The `partcad.yaml` it is written in, which says what it is relative to. */
    config: string;
}

/**
 * Follow a `partcad.yaml` link to an object: select its row, and do what "Edit"
 * does on it where it has a file to edit (`itemPath`) -- open the file and show
 * the object, as a link to the file does -- and otherwise only show it, as a
 * click on the row would: a STEP part, an interface, a colour has no file to
 * open. A package's file is its `partcad.yaml`, which "Edit" opens too; it is
 * shown by its row's own command, since the daemon shows nothing for a
 * `partcad.yaml` it is asked about.
 *
 * The reference is resolved the way PartCAD resolves it, against the package
 * the file belongs to, and what is selected and shown is the object, not the
 * instance its parameters, if it names any, would make.
 */
export async function followObjectLink(host: LinkHost, link: ObjectLink): Promise<void> {
    if (refusedWhileEditing(host)) {
        return;
    }
    const current = await host.packageOfConfig(link.config);
    if (current === undefined) {
        activity.warning(`No package PartCAD lists has ${link.config}, so what it names cannot be found.`);
        return;
    }
    const [pkg, item] = resolveResourcePath(current, link.pattern);
    const name = item.split(';', 1)[0];
    const row =
        link.kind === ITEM_TYPE_PACKAGE
            ? await host.reveal(link.kind, '', pkg)
            : await host.reveal(link.kind, pkg, name);
    if (row === undefined) {
        activity.warning(
            link.kind === ITEM_TYPE_PACKAGE
                ? `PartCAD does not list the package ${pkg}.`
                : `PartCAD does not list the ${link.kind} '${name}' in ${pkg}.`,
        );
        return;
    }
    if (row.itemPath !== undefined) {
        await editSource(row.itemPath);
        if (row.itemType !== ITEM_TYPE_PACKAGE) {
            return;
        }
    }
    showRow(row, `${pkg}:${name}`);
}

/** Run what a click on ``row`` runs, leaving the editor as it is. */
export function showRow(row: RevealedRow, what: string): void {
    if (row.open !== undefined) {
        vscode.commands
            .executeCommand(row.open.command, ...(row.open.arguments ?? []), false, { keepEditor: true })
            .then(undefined, (error) => traceError(`PartCAD: showing ${what} failed: ${error}`));
    }
}

/** A link that runs ``command`` with ``args``: what an editor's link opener runs a command with. */
function commandUri(command: string, args: unknown[]): vscode.Uri {
    return vscode.Uri.parse(`command:${command}?${encodeURIComponent(JSON.stringify(args))}`);
}

/** The object a `partcad.yaml` link is about: which, and the `partcad.yaml` that says so. */
export interface SourceObject {
    kind: string;
    name: string;
    config: string;
}

/** A reference an ASSY file's link is about, and the file. */
export interface ReferenceLink extends Pick<AssyReference, 'kind' | 'value' | 'package'> {
    file: string;
}

/** A row a link selected, with what a click on it runs and the file "Edit" opens on it, if it has one. */
export type RevealedRow = RowLike & { open?: vscode.Command; itemPath?: string };

/** What following a link needs from the rest of the extension: the Explorer, as far as it goes. */
export interface LinkHost {
    /** The object being edited in another application while one is (`PartcadExplorer.editing`). */
    editing(): string | undefined;
    /** `PartcadExplorer.packageOfConfig`. */
    packageOfConfig(file: string): Promise<string | undefined>;
    /** `PartcadExplorer.packageOfFile`. */
    packageOfFile(file: string): Promise<string | undefined>;
    /** `PartcadExplorer.reveal`: the row, selected; a package's by its name, with `pkg` empty. */
    reveal(kind: string, pkg: string, name: string): Promise<RevealedRow | undefined>;
    /** `PartcadExplorer.packageConfigPath`. */
    configOf(pkg: string): string | undefined;
    /** `PartcadInspector.keepEditor`: no inspection on its way opens a source over what follows. */
    keepEditor(): void;
}

/**
 * Whether a link must not be followed now: while another application has the
 * package, every PartCAD command is paused, and the editor's link opener runs
 * a command with no regard to its `enablement`. Asked by "View in Digital
 * Thread" too (`viewInDigitalThread.ts`), which `executeCommand` can run
 * whatever its `enablement` says.
 */
export function refusedWhileEditing(host: Pick<LinkHost, 'editing'>): boolean {
    const editing = host.editing();
    if (editing !== undefined) {
        activity.warning(`'${editing}' is still being edited in another application. Close it there first.`);
    }
    return editing !== undefined;
}

/**
 * Follow a `partcad.yaml` link to the file an object is made from: open it and
 * show the object, as "Edit" does on its row, and select the row, as the click
 * that "Edit" is would have. The file opens first; finding the row may mean
 * listing the packages above it.
 */
export async function followSourceLink(host: LinkHost, file: string, object?: SourceObject): Promise<void> {
    if (refusedWhileEditing(host)) {
        return;
    }
    await editSource(file);
    if (object !== undefined) {
        const pkg = await host.packageOfConfig(object.config);
        if (pkg !== undefined) {
            await host.reveal(object.kind, pkg, object.name);
        }
    }
}

/**
 * Follow an ASSY file's link to the object it places, as a double-click on the
 * object's row would: select the row, show the object, and open the
 * `partcad.yaml` that declares it at the declaration.
 *
 * The reference is resolved the way PartCAD resolves it (`resolveResourcePath`)
 * against the package the file belongs to, and its parameters, if it has any,
 * are left out: what is selected and declared is the object, not one instance
 * of it. Shown with `keepEditor`, since the declaration is what the editor goes
 * to, and the object's own source opening beside the viewer would cover it.
 */
export async function followReference(host: LinkHost, reference: ReferenceLink): Promise<void> {
    if (refusedWhileEditing(host)) {
        return;
    }
    const current = await host.packageOfFile(reference.file);
    if (current === undefined) {
        activity.warning(
            `No package PartCAD lists has ${path.basename(reference.file)}, so '${reference.value}' cannot be found.`,
        );
        return;
    }
    const [pkg, item] = resolveResourcePath(current, referencePattern(reference));
    const name = item.split(';', 1)[0];
    const row = await host.reveal(reference.kind, pkg, name);
    if (row === undefined) {
        activity.warning(`PartCAD does not list the ${reference.kind} '${name}' in ${pkg}.`);
        return;
    }
    host.keepEditor();
    showRow(row, `${pkg}:${name}`);
    await goToDeclaration(row, (of) => host.configOf(of));
}

/**
 * The links in an ASSY file from each `part:`, `assembly:` and `scene:` to the
 * object it places (`assyReferences`), each running `OPEN_REFERENCE`.
 *
 * Every reference the text names one object by is linked, whether or not its
 * package is listed yet: which object it is is worked out when it is
 * followed, listing what has to be listed then. ``packageOf`` is the package
 * the file belongs to where it is already known (`PartcadExplorer.declaringPackage`),
 * which only says, in the link's tooltip, what the reference resolves to.
 */
export class AssyReferenceLinks implements vscode.DocumentLinkProvider {
    constructor(private readonly packageOf: (file: string) => string | undefined) {}

    provideDocumentLinks(document: vscode.TextDocument): vscode.DocumentLink[] {
        if (document.uri.scheme !== 'file') {
            return [];
        }
        const file = document.uri.fsPath;
        const current = this.packageOf(file);
        return assyReferences(document.getText()).map((reference) => {
            const { line, start, end } = reference.span;
            const args: ReferenceLink = {
                file,
                kind: reference.kind,
                value: reference.value,
                ...(reference.package !== undefined ? { package: reference.package } : {}),
            };
            const link = new vscode.DocumentLink(
                new vscode.Range(line, start, line, end),
                commandUri(OPEN_REFERENCE, [args]),
            );
            link.tooltip =
                current === undefined
                    ? `Go to the ${reference.kind} '${reference.value}'`
                    : `Go to ${normalizeResourcePath(current, referencePattern(reference))}`;
            return link;
        });
    }
}
