//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// "Save to ...": the one dialog the Digital Thread's tabs and the Explorer's
// "Export" menu save through (docs/design/export-and-render.md, 10.1).
//
// 1. The file types: every one the current context can write for what is
//    saved, from the daemon's 'output.formats' - built in, and from every
//    package the context has loaded - each '<nickname> (<package>)'. It opens
//    on what the tab shows, selected, and then lists the rest by what sort of
//    file each is - pictures and drawings, CAD data, models and documents,
//    videos last ('orderedEntries'). Typing narrows the list, and Enter takes
//    the first that is left; text that names no type listed is offered last,
//    and taken as the hidden 'pc render -t' takes a type, by whichever verb
//    declares it, so '<package>:<type>' reaches a package not loaded yet.
// 2. The file, made by the daemon and handed back as bytes - never a path on
//    its machine, in or out (specification 20): 'design.export' or
//    'design.render' with 'inline', or the record's 'cae.export|render' and
//    'qual.sim.export|render', which answer with the files themselves. A render
//    is saved as the tab shows it, as far as a render can carry it (what each
//    tab sends is said where it composes it: 'shown'); an export takes none of
//    that. A video is the type's own file, as the command line writes it - its
//    own size, rate and codec - of what the tab shows; what a tab plays is a
//    preview at its pane's size (the review of H6). Under a progress
//    notification whose Cancel stops the daemon's work, and which says so many
//    of so many frames drawn while a video is.
// 3. The place, asked once what came back is known: one file is saved where
//    the save dialog says, several (a type that writes files beside its own -
//    a glTF's '.bin' - a run's whole directory, or every scenario of an
//    analysis) under the folder chosen, by the names `pc` writes them under
//    ('exportedNames.ts'), after asking once before any file there is replaced.
//
// Every state is said: nothing to save yet, a type that cannot be written for
// this object and why (the daemon's sentence), saving under way and how to stop
// it, and a failure in the daemon's words.
//

import * as path from 'path';
import * as vscode from 'vscode';
import { activity } from './activity';
import { renderInlineRequest, SAVE_METHODS, SAVE_REQUEST_COMMAND } from './backend';
import { isCancellation } from './cancellation';
import { bytesOf } from './framing';
import * as names from './exportedNames';

/** What is saved: a design, an analysis's runs, or a simulation's runs. */
export type Subject = 'design' | 'cae' | 'simulation';

export { SAVE_METHODS, SAVE_REQUEST_COMMAND };

/** What a tab or the Explorer asks to save: the object, and what it shows of it. */
export interface SaveTarget {
    subject: Subject;
    package: string;
    object: string;
    /** part, assembly, scene or sketch. */
    kind?: string;
    /** For an analysis: which one ('fea', ...), its scenario and who runs it. */
    analysis?: string;
    scenario?: string;
    implementation?: string;
    /**
     * For an analysis: what the part is remade as before it is meshed, where the
     * tab says otherwise than the scenario - which is part of which run it is.
     */
    remesh?: string | false;
    /** For an analysis: the point of a sweep whose model the tab shows, a run of its own. */
    point?: string;
    /** For a simulation: the plugin, when the tab names another than the object's. */
    plugin?: string;
    /** The values an instance of a design is named by ('-p'), as the Explorer's row has them. */
    params?: Record<string, string>;
    /**
     * The types the list opens on, the first selected: what the tab shows,
     * then what is most often saved from it ('-t' each, as 'output.formats'
     * lists it).
     */
    preferred?: string[];
    /**
     * What the tab shows, as the request keys a render reads ('viewport_origin',
     * 'section', 'filter', 'with_ports', ...). Sent with a render; an export takes none.
     */
    shown?: Record<string, unknown>;
    /** Said instead of saving where there is nothing to save yet: a tab that has not run. */
    nothingYet?: string;
}

/** One entry of 'output.formats'. */
export interface FormatEntry {
    name: string;
    /** What '-t' takes: the name, or '<package>:<name>'. */
    type: string;
    nickname?: string | null;
    desc?: string | null;
    package?: string | null;
    verb: string;
    extension?: string;
    reads?: string[] | null;
    /** Left out of the package's own runs for this kind of object: marked, and saved all the same. */
    excluded?: boolean;
    /** What sort of file it is: picture, drawing, model, video, document or data. */
    kind?: string;
}

/**
 * The type chosen: an entry, or what was typed. A typed type that names no
 * entry is asked as 'either' verb, and the daemon takes it as the hidden 'pc
 * render -t' takes one - whichever verb declares it, the render where both do.
 */
export interface FormatChoice {
    type: string;
    verb: string;
    label: string;
    extension?: string;
    /** What sort of file it is, where the list said: a picture, a video, ... ('FormatEntry.kind'). */
    kind?: string;
}

/** A file the daemon made, by the name it is written under, and its bytes. */
export interface ProducedFile {
    name: string;
    data: Uint8Array;
}

/** What a save made: its files, and what of it failed and why. */
export interface Produced {
    files: ProducedFile[];
    /** One file of a design, saved where the save dialog says; otherwise under a folder. */
    single: boolean;
    failed: string[];
    errors: string[];
    /**
     * What the type said beside the file - a drawing's sizes of hole it does
     * not dimension - which the answer carries for every client: said once the
     * file is saved, as the Draft tab says it under the drawing.
     */
    warnings: string[];
}

/** '<nickname> (<package>)': 'PNG (//builtin/render)', 'Drawing, PDF (//builtin/draft)'. */
export function labelOf(entry: FormatEntry): string {
    const nickname = entry.nickname || entry.name.toUpperCase();
    // A type PartCAD writes from a run's record itself ('vtu', a state's 'yaml')
    // is declared by no package.
    return `${nickname} (${entry.package || 'PartCAD'})`;
}

/** What 'output.formats' is asked for what 'target' is. */
export function formatsRequest(target: SaveTarget): Record<string, unknown> {
    const common = { package: target.package, object: target.object };
    if (target.subject === 'cae') {
        return {
            subject: 'cae',
            ...common,
            analyses: target.analysis ? [target.analysis] : [],
            scenario: target.scenario,
            implementation: target.implementation,
        };
    }
    if (target.subject === 'simulation') {
        return {
            subject: 'simulation',
            ...common,
            kind: target.kind,
            filter: target.scenario,
            exact: target.scenario ? true : undefined,
            plugin: target.plugin,
        };
    }
    return { subject: 'design', ...common, kind: target.kind };
}

/**
 * Of the entries listed under one '-t', the one the dialog takes: the render
 * where both verbs declare it - the picture a tab shows ('svg', 'dxf') - and
 * otherwise the one there is. One rule for the list's order, for what is typed
 * and for what Enter takes (the review of T, U2: the list preferred the render
 * and the text the export).
 */
function preferredOf(matches: FormatEntry[]): FormatEntry | undefined {
    return matches.find((e) => e.verb === 'render') ?? matches[0];
}

/**
 * The entry that 'text' IS - its '-t', or its label - whatever the case it is
 * typed in and whatever space is around it: of a '-t' both verbs list, the one
 * 'preferredOf' takes.
 */
export function named(text: string, entries: FormatEntry[]): FormatEntry | undefined {
    const trimmed = text.trim();
    const folded = trimmed.toLowerCase();
    return (
        preferredOf(entries.filter((e) => e.type === trimmed)) ??
        preferredOf(entries.filter((e) => e.type.toLowerCase() === folded)) ??
        preferredOf(entries.filter((e) => labelOf(e).toLowerCase() === folded))
    );
}

/**
 * What was chosen or typed, as a type and a verb.
 *
 * An entry's own, where the text names one (its '-t' or its label, in any
 * case). Text that names none is asked as 'either' verb: the daemon takes it as
 * the hidden 'pc render -t' takes a type, by whichever verb the package it
 * names declares it under - never by guessing from the names listed, which sent
 * '<package>:svg' as the export because '//builtin/export' lists an 'svg'
 * (review T4 of stage 8 part B1).
 */
export function chosenFormat(_subject: Subject, typed: string, entries: FormatEntry[]): FormatChoice | undefined {
    const text = typed.trim();
    if (!text) {
        return undefined;
    }
    const entry = named(text, entries);
    if (entry !== undefined) {
        return {
            type: entry.type,
            verb: entry.verb,
            label: labelOf(entry),
            extension: entry.extension,
            ...(entry.kind !== undefined ? { kind: entry.kind } : {}),
        };
    }
    return { type: text, verb: 'either', label: text };
}

/** The sorts of file the list groups by, in its order: what is looked at, then data, then the rest, videos last. */
const GROUPS: readonly { title: string; kinds: readonly string[] }[] = [
    { title: 'Pictures and drawings', kinds: ['picture', 'drawing'] },
    { title: 'CAD data', kinds: ['data'] },
    { title: 'Models and documents', kinds: ['model', 'document'] },
    { title: 'Videos', kinds: ['video'] },
];

/** Videos most often saved, first among the videos. */
const FIRST_VIDEOS = ['mp4', 'webm'];

/**
 * The list as the dialog shows it (review T7 of stage 8 part B1): the types
 * 'preferred' names, in its order, under no heading - what the tab shows, which
 * the list opens on - and then the rest grouped by what sort of file each is,
 * in 'output.formats' order within a group but for MP4 and WebM, first among
 * the videos. A sort the daemon does not say goes with the data.
 */
export function orderedEntries(
    entries: FormatEntry[],
    preferred: string[] = [],
): { title: string | undefined; entries: FormatEntry[] }[] {
    // A tab shows a picture: of a type of both verbs ('svg', 'dxf') the render
    // is the one it shows, not the export listed under the same '-t'.
    const first = preferred
        .map((type) => preferredOf(entries.filter((e) => e.type === type)))
        .filter((e): e is FormatEntry => e !== undefined);
    const rest = entries.filter((e) => !first.includes(e));
    const groups = GROUPS.map((group) => ({
        title: group.title as string | undefined,
        entries: rest.filter((e) => group.kinds.includes(e.kind ?? 'data') || (group.title === 'CAD data' && !e.kind)),
    }));
    const videos = groups[groups.length - 1].entries;
    videos.sort((a, b) => rank(a) - rank(b));
    const listed = new Set(groups.flatMap((group) => group.entries));
    const unsorted = rest.filter((e) => !listed.has(e));
    if (unsorted.length > 0) {
        groups[1].entries.push(...unsorted);
    }
    return [{ title: undefined, entries: first }, ...groups].filter((group) => group.entries.length > 0);
}

/** Where a video goes among the videos: MP4 and WebM first, the rest as listed. */
function rank(entry: FormatEntry): number {
    const at = FIRST_VIDEOS.indexOf(entry.name);
    return at < 0 ? FIRST_VIDEOS.length : at;
}

/** What an entry's line says beside its label: its extension, its verb, its '-t', and whether its package leaves it out. */
export function describe(entry: FormatEntry): string {
    const said = `.${entry.extension ?? entry.name}  ${entry.verb}  -t ${entry.type}`;
    // Marked, and saved all the same: a tab saves what it is asked (review T5).
    return entry.excluded ? `${said}  (left out of this package's own runs)` : said;
}

/**
 * The types the list opens on for a tab, the first selected (review T7 of
 * stage 8 part B1): what the tab shows, then what is most often saved from it.
 * The Explorer's "Export..." opens as the 3D tab does.
 */
export function preferredTypes(tab: string | undefined, shown?: Record<string, unknown>): string[] {
    switch (tab) {
        case '2d':
            // The SVG of its lines, or the PNG where it is shaded (10.2).
            return shown?.style === 'shaded' ? ['png', 'svg'] : ['svg', 'png'];
        case 'draft':
            return ['//builtin/draft:svg', '//builtin/draft:pdf', '//builtin/draft:png', '//builtin/draft:dxf'];
        case 'analysis-multibody':
        case 'qualification-multibody':
            // The sheet, then the recording.
            return ['png', 'mp4', 'webm'];
        case 'fea':
        case 'dynamic':
        case 'thermal':
        case 'cfd':
            return ['png'];
        default:
            return ['png', 'step', 'stl'];
    }
}

/** The design keys a render tab shows - its viewpoint, section, links, overlays, callouts - as 'render.inline' reads them. */
export function designShown(shown: Record<string, unknown> | undefined): Record<string, unknown> {
    if (shown === undefined) {
        return {};
    }
    const request = renderInlineRequest(shown);
    // What names the object and the type is the save's own, not the tab's.
    for (const key of ['package', 'object', 'kind', 'format', 'options_package']) {
        delete request[key];
    }
    return Object.fromEntries(Object.entries(request).filter(([, value]) => value !== undefined));
}

/**
 * What an analysis or a simulation tab shows, as the record's render reads it:
 * where its pictures are taken from, what its result is cut to, and what of it
 * is drawn - an analysis's field, step, range and deformation, a run's moment.
 */
export function recordShown(shown: Record<string, unknown> | undefined): Record<string, unknown> {
    if (shown === undefined) {
        return {};
    }
    const request: Record<string, unknown> = {
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_origin: shown.viewportOrigin,
        // eslint-disable-next-line @typescript-eslint/naming-convention
        viewport_up: shown.viewportUp,
        section: shown.section,
        // What of an analysis's result the tab draws, where its controls say
        // otherwise than the run drew it: the field, the step or mode, the range
        // and the deformation (10.2 item 4).
        field: shown.field,
        step: shown.step,
        range: shown.range,
        deformation: shown.deformation,
        // And of a simulation's run, the moment its time slider shows (10.2 item 3).
        // Not the size or the rate a video was watched at: a video saved is the
        // type's own file (the review of H6).
        at: typeof shown.at === 'number' ? String(shown.at) : shown.at,
    };
    return Object.fromEntries(Object.entries(request).filter(([, value]) => value !== undefined && value !== null));
}

/** The daemon method and the request a save of 'target' as 'choice' sends. */
export function saveRequest(
    target: SaveTarget,
    choice: FormatChoice,
): { method: string; params: Record<string, unknown> } {
    const render = choice.verb !== 'export';
    // A type typed in that names none listed: as a render that falls back on
    // the export where no render declares it ('either'), the daemon's call.
    const either = choice.verb === 'either';
    const shown = render ? (target.shown ?? {}) : {};
    if (target.subject === 'cae') {
        // A video is the type's own file, in its own codec, as 'pc cae render
        // -t <type>' writes it, of what the tab shows: what the tab plays is a
        // preview (the review of H6, which took H6 back).
        return {
            method: render ? 'cae.render' : 'cae.export',
            params: {
                package: target.package,
                object: target.object,
                analyses: target.analysis ? [target.analysis] : [],
                scenario: target.scenario,
                implementation: target.implementation,
                // The run the tab shows, which its remesh is part of.
                ...(target.remesh !== undefined ? { remesh: target.remesh } : {}),
                ...(target.point !== undefined ? { point: target.point } : {}),
                format: choice.type,
                ...(either ? { either: true } : {}),
                ...shown,
            },
        };
    }
    if (target.subject === 'simulation') {
        // A run's video is the type's own file - its own size, rate and codec -
        // as 'pc qual sim render -t <type>' writes it, from where the tab's
        // pictures are taken: not the preview the tab plays, at its pane's size
        // (the review of H6, which took G3's "saved as the tab plays it" back).
        // And a moment is a picture's: a video or a 3D video is the stretch of
        // the run, which the time slider's place is no part of.
        const moment = choice.kind === undefined || choice.kind === 'picture';
        const { at, ...stretch } = shown;
        const picture = { ...stretch, at };
        return {
            method: render ? 'qual.sim.render' : 'qual.sim.export',
            params: {
                package: target.package,
                object: target.object,
                assembly: target.kind === 'assembly',
                scene: target.kind === 'scene',
                filter: target.scenario,
                // The one simulation the tab shows, not every one whose name
                // begins with it (review T2 of stage 8 part B1).
                exact: target.scenario ? true : undefined,
                plugin: target.plugin,
                format: choice.type,
                ...(either ? { either: true } : {}),
                ...(moment ? picture : stretch),
            },
        };
    }
    if (either) {
        // 'render.inline' with no verb: the daemon's own rule for '-t', either
        // verb, whichever the named package declares it under.
        return {
            method: 'render.inline',
            params: {
                package: target.package,
                object: target.object,
                kind: target.kind,
                ...(target.params !== undefined && Object.keys(target.params).length > 0
                    ? { params: target.params }
                    : {}),
                format: choice.type,
                reproducible: false,
                ...shown,
            },
        };
    }
    return {
        method: render ? 'design.render' : 'design.export',
        params: {
            package: target.package,
            object: target.object,
            kind: target.kind,
            ...(target.params !== undefined && Object.keys(target.params).length > 0 ? { params: target.params } : {}),
            format: choice.type,
            // The bytes, handed back, rather than a file on the daemon's machine.
            inline: true,
            // A tab draws the fast way, and a render saved from it is the picture
            // it shows (review P7); the package's reproducible file is the command line's.
            ...(render ? { reproducible: false, ...shown } : {}),
        },
    };
}

/**
 * The files an answer holds, by the names they are written under.
 *
 * A design's: its file, by its name ('render.inline'), and every file the type
 * wrote beside it ('beside': a glTF's '.bin', a URDF's meshes), by the names
 * it refers to them by - all of them under a folder then. A record's: each
 * run's files, '<stem>.<type>' or under '<stem>.<type>/' for a run's whole
 * directory, as 'pc cae export' writes them. A name that is absolute, climbs
 * out of the place chosen or that Windows cannot hold is refused, naming it,
 * and so is an answer naming two files one file system takes for one.
 */
export function producedOf(subject: Subject, answer: any, choice: FormatChoice): Produced {
    const failed: string[] = Array.isArray(answer?.failed) ? answer.failed.map(String) : [];
    const errors: string[] = Array.isArray(answer?.errors) ? answer.errors.map(String) : [];
    const warnings: string[] = Array.isArray(answer?.warnings) ? answer.warnings.map(String) : [];
    if (subject === 'design') {
        const name = answer?.filename;
        const data = bytesOf(answer?.content);
        if (typeof name !== 'string' || data === undefined) {
            return { files: [], single: true, failed, errors, warnings };
        }
        const reason = names.problem(name, true);
        if (reason !== undefined) {
            throw new Error(`The daemon named the file '${name}': ${reason}.`);
        }
        const files: ProducedFile[] = [{ name, data }];
        // Every file the type wrote: one dropped was a glTF without its
        // buffers, saved as "Saved cube.json" (review T1 of stage 8 part B1).
        for (const entry of Array.isArray(answer?.beside) ? answer.beside : []) {
            const besideName = entry?.name;
            const besideProblem = names.problem(besideName);
            if (besideProblem !== undefined) {
                throw new Error(`The daemon named a file beside '${name}' '${besideName}': ${besideProblem}.`);
            }
            // A file named and not sent is not an empty file: written as one, it
            // was counted among those saved (the review of T, U7).
            const besideData = bytesOf(entry.content);
            if (besideData === undefined) {
                throw new Error(`The daemon named a file beside '${name}' '${besideName}' and sent nothing of it.`);
            }
            files.push({ name: besideName, data: besideData });
        }
        refuseCollisions(files);
        return { files, single: files.length === 1, failed, errors, warnings };
    }
    const kind = String(answer?.extension || choice.type.slice(choice.type.lastIndexOf(':') + 1));
    const kindProblem = names.kindProblem(kind);
    if (kindProblem !== undefined) {
        throw new Error(`The daemon named the type of the files '${kind}': ${kindProblem}.`);
    }
    const files: ProducedFile[] = [];
    let whole = false;
    for (const run of Array.isArray(answer?.exports) ? answer.exports : []) {
        const stem = run?.stem;
        const stemProblem = names.problem(stem);
        if (stemProblem !== undefined) {
            throw new Error(`The daemon named a run '${stem}': ${stemProblem}.`);
        }
        whole = whole || run.whole === true;
        for (const entry of Array.isArray(run.files) ? run.files : []) {
            const name = entry?.name;
            const reason = names.problem(name, run.whole !== true);
            if (reason !== undefined) {
                throw new Error(`The daemon named a file of '${stem}' '${name}': ${reason}.`);
            }
            const written = run.whole === true ? names.whole(stem, kind, name) : names.single(stem, kind, name);
            const writtenProblem = names.problem(written);
            if (writtenProblem !== undefined) {
                throw new Error(`A file of '${stem}' cannot be saved as '${written}': ${writtenProblem}.`);
            }
            const data = bytesOf(entry.content);
            if (data === undefined) {
                throw new Error(`The daemon named a file of '${stem}' '${name}' and sent nothing of it.`);
            }
            files.push({ name: written, data });
        }
    }
    refuseCollisions(files);
    return { files, single: files.length === 1 && !whole, failed, errors, warnings };
}

/** Refuse, by name, an answer two of whose files one file system takes for one (review T10 of stage 8 part B1). */
function refuseCollisions(files: ProducedFile[]): void {
    const reason = names.collision(files.map((file) => file.name));
    if (reason !== undefined) {
        throw new Error(`The daemon's answer cannot be written: ${reason}.`);
    }
}

/** What the dialog shows and asks: the editor's own dialogs, a fake in the tests. */
export interface SaveUi {
    /**
     * The editable list, open while 'entries' is on its way, on 'preferred'
     * first ('orderedEntries'); the choice, or undefined if it was closed.
     */
    pickFormat(
        subject: Subject,
        title: string,
        entries: Promise<FormatEntry[]>,
        preferred: string[],
    ): Promise<FormatChoice | undefined>;
    /** Where one file goes. */
    chooseFile(name: string, extension: string | undefined, title: string): Promise<vscode.Uri | undefined>;
    /** The folder several files go under. */
    chooseFolder(count: number, title: string): Promise<vscode.Uri | undefined>;
    /** Saving under way, said with a way to stop it, and how far it has got where 'report' is told. */
    progress<T>(
        title: string,
        task: (token: vscode.CancellationToken, report?: (message: string) => void) => Promise<T>,
    ): Promise<T>;
    write(uri: vscode.Uri, data: Uint8Array): Promise<void>;
    /** Whether something is at 'uri' already. */
    exists(uri: vscode.Uri): Promise<boolean>;
    /** Ask before doing 'action': true when it was chosen. */
    confirm(text: string, action: string): Promise<boolean>;
    info(text: string): void;
    warning(text: string, title?: string): void;
    error(text: string, title: string): void;
}

/** How a request of this dialog reaches the daemon. */
export type SaveSend = (
    method: string,
    params: Record<string, unknown>,
    token?: vscode.CancellationToken,
) => Promise<any>;

/** A request through the backend's 'partcad.saveRequest', said plainly when no PartCAD is connected. */
export const sendThroughBackend: SaveSend = async (method, params, token) => {
    if (!(await vscode.commands.getCommands(true)).includes(SAVE_REQUEST_COMMAND)) {
        throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
    }
    return vscode.commands.executeCommand(SAVE_REQUEST_COMMAND, { method, params, cancellation: token });
};

/** What is saved, in a sentence: "//pkg:bracket", "the FEA of //pkg:bracket". */
function what(target: SaveTarget): string {
    const object = `${target.package}:${target.object}`;
    if (target.subject === 'cae') {
        return `the ${(target.analysis ?? 'analysis').toUpperCase()} of ${object}`;
    }
    if (target.subject === 'simulation') {
        return `the simulation of ${object}`;
    }
    return object;
}

function messageOf(error: unknown): string {
    return String((error as any)?.message ?? error);
}

/**
 * Save 'target': the type chosen, made by the daemon, written where the user says.
 *
 * Answers the paths written, or undefined where nothing was - closed, cancelled,
 * refused or failed, each said.
 */
export async function saveTo(
    target: SaveTarget,
    ui: SaveUi = editorUi,
    send: SaveSend = sendThroughBackend,
): Promise<string[] | undefined> {
    const subject = what(target);
    if (target.nothingYet) {
        ui.info(target.nothingYet);
        return undefined;
    }
    const listing: Promise<FormatEntry[]> = send('output.formats', formatsRequest(target)).then((answer) =>
        Array.isArray(answer?.formats) ? (answer.formats as FormatEntry[]) : [],
    );
    // Said by the list itself, which still takes a typed type when it fails: not
    // an unhandled rejection where the list is closed before it answers.
    listing.catch(() => undefined);
    let choice: FormatChoice | undefined;
    try {
        choice = await ui.pickFormat(target.subject, `Save ${subject} to ...`, listing, target.preferred ?? []);
    } catch (error) {
        ui.error(messageOf(error), `The file types of ${subject} could not be listed`);
        return undefined;
    }
    if (choice === undefined) {
        return undefined;
    }

    const { method, params } = saveRequest(target, choice);
    let answer: any;
    try {
        answer = await asked(ui, send, `Saving ${subject} as ${choice.label}`, method, params);
    } catch (error) {
        if (error === STOPPED) {
            ui.info(`Saving ${subject} as ${choice.label} was stopped; nothing was written.`);
            return undefined;
        }
        if (unmanufacturable(error) && (method === 'design.render' || method === 'render.inline')) {
            // The command line's sentence names '--ignore-manufacturability',
            // which the dialog cannot be typed into: what it can do is ask.
            const anyway = await ui.confirm(
                `${messageOf(error)}\nThe instructions can be written all the same, marked as not manufacturable.`,
                'Save it all the same',
            );
            if (!anyway) {
                ui.info(`${subject} was not saved as ${choice.label}.`);
                return undefined;
            }
            try {
                answer = await asked(ui, send, `Saving ${subject} as ${choice.label}`, method, {
                    ...params,
                    // eslint-disable-next-line @typescript-eslint/naming-convention
                    ignore_manufacturability: true,
                });
            } catch (again) {
                return said(ui, again, subject, choice);
            }
        } else {
            return said(ui, error, subject, choice);
        }
    }

    let produced: Produced;
    try {
        produced = producedOf(target.subject, answer, choice);
    } catch (error) {
        ui.error(messageOf(error), `${subject} was not saved as ${choice.label}`);
        return undefined;
    }
    if (produced.files.length === 0) {
        const why = produced.errors.length > 0 ? produced.errors.join('\n') : `It made no ${choice.label} file.`;
        ui.error(why, `${subject} was not saved as ${choice.label}`);
        return undefined;
    }

    let places: { uri: vscode.Uri; data: Uint8Array }[];
    let under: vscode.Uri | undefined;
    if (produced.single) {
        const file = produced.files[0];
        const uri = await ui.chooseFile(
            file.name,
            path.extname(file.name).slice(1) || choice.extension,
            `Save ${file.name}`,
        );
        if (uri === undefined) {
            // The file was made and is let go of: said, rather than gone with
            // nothing to show for it (review T15 of stage 8 part B1).
            ui.info(`${subject} was not saved: no place was chosen for ${file.name}.`);
            return undefined;
        }
        // The save dialog asks itself before it replaces a file.
        places = [{ uri, data: file.data }];
    } else {
        const folder = await ui.chooseFolder(
            produced.files.length,
            `Save the ${produced.files.length} files of ${subject} under`,
        );
        if (folder === undefined) {
            ui.info(`${subject} was not saved: no folder was chosen for its ${produced.files.length} files.`);
            return undefined;
        }
        under = folder;
        places = produced.files.map((file) => ({
            uri: vscode.Uri.joinPath(folder, ...file.name.split(names.SEPARATOR)),
            data: file.data,
        }));
        // A folder picker asks nothing about what is in it: asked here, once,
        // before anything there is replaced (review T10 of stage 8 part B1).
        const there: string[] = [];
        for (const place of places) {
            if (await ui.exists(place.uri)) {
                there.push(path.posix.relative(folder.path, place.uri.path));
            }
        }
        if (there.length > 0) {
            const listed = there.slice(0, 5).join(', ') + (there.length > 5 ? `, and ${there.length - 5} more` : '');
            const replace = await ui.confirm(
                `${there.length} of the ${places.length} files are there already: ${listed}. Replace them?`,
                'Replace',
            );
            if (!replace) {
                ui.info(`${subject} was not saved: nothing under ${folder.fsPath} was replaced.`);
                return undefined;
            }
        }
    }
    const written: string[] = [];
    try {
        for (const place of places) {
            await ui.write(place.uri, place.data);
            written.push(place.uri.fsPath);
        }
    } catch (error) {
        ui.error(messageOf(error), written.length ? `Only part of ${subject} was saved` : `${subject} was not saved`);
        return written.length ? written : undefined;
    }
    ui.info(under === undefined ? `Saved ${written[0]}` : `Saved ${written.length} files under ${under.fsPath}`);
    if (produced.warnings.length > 0) {
        // Saved, and what it left out said beside it, as the Draft tab says it.
        ui.warning(produced.warnings.join('\n'), `${choice.label} said of ${subject}`);
    }
    if (produced.failed.length > 0) {
        ui.warning(
            [...produced.failed, ...produced.errors].join('\n'),
            `${produced.failed.length} of the runs of ${subject} made no ${choice.label}`,
        );
    }
    return written;
}

/** Thrown out of 'asked' for a request that was cancelled, however the daemon answered it. */
const STOPPED = Symbol('stopped');

/**
 * Ask the daemon under the progress notification, and tell a stop from a
 * failure: the backend rejects a cancelled request (-32800), which used to be
 * said as "was not saved ... Request cancelled" (review T3 of stage 8 part B1).
 */
async function asked(
    ui: SaveUi,
    send: SaveSend,
    title: string,
    method: string,
    params: Record<string, unknown>,
): Promise<any> {
    let stopped = false;
    let reply: any;
    try {
        reply = await ui.progress(title, async (token, report) => {
            const unwatch = report !== undefined ? framesDrawn(params, report) : undefined;
            try {
                const answered = await send(method, params, token);
                stopped = token.isCancellationRequested;
                return answered;
            } catch (error) {
                stopped = token.isCancellationRequested || isCancellation(error);
                throw error;
            } finally {
                unwatch?.();
            }
        });
    } catch (error) {
        throw stopped || isCancellation(error) ? STOPPED : error;
    }
    if (stopped) {
        // Answered after it was stopped: nothing of it is written.
        throw STOPPED;
    }
    return reply;
}

/**
 * Say, as the daemon draws a video of what is saved, so many of so many frames
 * drawn: its 'Video' action of the object, which says its count with its
 * progress ('record_render._drawn_watched'). The function answered stops it.
 */
function framesDrawn(params: Record<string, unknown>, report: (message: string) => void): () => void {
    if (typeof params.package !== 'string' || typeof params.object !== 'string') {
        return () => undefined;
    }
    const target = `${params.package}:${params.object}`;
    let said = '';
    return activity.onChange(() => {
        const drawing = activity.daemonAction('Video', target);
        const message =
            drawing?.of !== undefined && drawing.done !== undefined
                ? `${drawing.done} of ${drawing.of} frames drawn`
                : '';
        if (message !== '' && message !== said) {
            said = message;
            report(message);
        }
    });
}

/** A failure, said in the daemon's words. */
function said(ui: SaveUi, error: unknown, subject: string, choice: FormatChoice): undefined {
    if (error === STOPPED) {
        ui.info(`Saving ${subject} as ${choice.label} was stopped; nothing was written.`);
    } else {
        ui.error(messageOf(error), `${subject} was not saved as ${choice.label}`);
    }
    return undefined;
}

/** Whether the daemon refused an assembly's instructions as not manufacturable, naming the command line's way past it. */
function unmanufacturable(error: unknown): boolean {
    return error !== STOPPED && messageOf(error).includes('--ignore-manufacturability');
}

/** Where a dialog starts: the first workspace folder. */
function startFolder(): vscode.Uri | undefined {
    return vscode.workspace.workspaceFolders?.[0]?.uri;
}

/** An item of the file type list: an entry, the text as typed, or a separator. */
type FormatItem = vscode.QuickPickItem & { choice?: FormatChoice };

/**
 * Where the file type list's quick pick comes from: the editor's, always. A
 * test wraps it to hold the real one and type into it, which is how typing to
 * narrow the list and Enter taking the first type left are tested in the
 * editor rather than in a copy of its matching (review T4 of stage 8 part B1).
 */
export const formatPick = {
    create: (): vscode.QuickPick<FormatItem> => vscode.window.createQuickPick<FormatItem>(),
};

/** The editor's own: a quick pick that takes what is typed, the save and open dialogs, a progress notification. */
export const editorUi: SaveUi = {
    pickFormat(subject, title, entries, preferred) {
        return new Promise((resolve) => {
            type Item = FormatItem;
            const pick = formatPick.create();
            pick.title = title;
            pick.placeholder = "A file type, or type one as '-t' takes it: <type>, or <package>:<type>";
            pick.matchOnDescription = true;
            pick.matchOnDetail = false;
            // The order is the dialog's (review T7 of stage 8 part B1), not the
            // match's: what the tab shows first, then by what sort of file. Not
            // in every editor's API; where it is not, a match sorts first.
            (pick as { sortByLabel?: boolean }).sortByLabel = false;
            pick.busy = true;
            let listed: FormatEntry[] = [];
            const itemOf = (entry: FormatEntry, alwaysShow = false): Item => ({
                label: labelOf(entry),
                description: describe(entry),
                detail: entry.desc ?? undefined,
                alwaysShow,
                choice: {
                    type: entry.type,
                    verb: entry.verb,
                    label: labelOf(entry),
                    extension: entry.extension,
                    kind: entry.kind,
                },
            });
            const items = () => {
                const typed = pick.value.trim();
                const shown: Item[] = [];
                // Text that IS a type's '-t' or label takes that type: first,
                // and kept whatever the editor's match makes of the text, before
                // any type the text is only part of - 'svg' took a drawing whose
                // description holds '.svg' (the review of T, U2).
                const exact = typed ? named(typed, listed) : undefined;
                if (exact !== undefined) {
                    shown.push(itemOf(exact, true));
                }
                for (const group of orderedEntries(listed, preferred)) {
                    const rest = group.entries.filter((entry) => entry !== exact);
                    if (rest.length === 0) {
                        continue;
                    }
                    if (group.title !== undefined) {
                        shown.push({ label: group.title, kind: vscode.QuickPickItemKind.Separator });
                    }
                    for (const entry of rest) {
                        shown.push(itemOf(entry));
                    }
                }
                // Text that names no type listed, offered last: typing narrows
                // the list, and Enter takes the first type left (review T4).
                if (typed && exact === undefined) {
                    // Labelled so that a type the text matches sorts before it
                    // wherever the editor sorts by the label's match.
                    shown.push({
                        label: 'As typed',
                        description: `-t ${typed}`,
                        detail: "Asked as '-t' asks a type: by whichever verb its package declares it under",
                        alwaysShow: true,
                        choice: chosenFormat(subject, typed, listed),
                    });
                }
                const active = pick.activeItems[0]?.choice?.type;
                pick.items = shown;
                if (!typed) {
                    // What the tab shows, selected - the first of the list, which
                    // opens on it - or what was, before the list changed.
                    const opened =
                        (active !== undefined ? shown.find((item) => item.choice?.type === active) : undefined) ??
                        (preferred.length > 0 ? shown.find((item) => item.choice !== undefined) : undefined);
                    if (opened !== undefined) {
                        pick.activeItems = [opened];
                    }
                }
            };
            entries.then(
                (found) => {
                    listed = found;
                    pick.busy = false;
                    if (found.length === 0) {
                        pick.placeholder = "No file type is listed for it; type one as '-t' takes it";
                    }
                    items();
                },
                (error) => {
                    pick.busy = false;
                    pick.placeholder = `The file types could not be listed (${messageOf(error)}); type one as '-t' takes it`;
                    items();
                },
            );
            let done = false;
            pick.onDidChangeValue(() => items());
            pick.onDidAccept(() => {
                const chosen =
                    pick.activeItems[0]?.choice ??
                    pick.selectedItems[0]?.choice ??
                    chosenFormat(subject, pick.value, listed);
                done = true;
                pick.hide();
                resolve(chosen);
            });
            pick.onDidHide(() => {
                pick.dispose();
                if (!done) {
                    resolve(undefined);
                }
            });
            pick.show();
        });
    },
    async chooseFile(name, extension, title) {
        const folder = startFolder();
        return vscode.window.showSaveDialog({
            defaultUri: folder ? vscode.Uri.joinPath(folder, name) : undefined,
            filters: extension ? { [`${extension.toUpperCase()} files`]: [extension] } : undefined,
            saveLabel: 'Save',
            title,
        });
    },
    async chooseFolder(_count, title) {
        const picked = await vscode.window.showOpenDialog({
            defaultUri: startFolder(),
            canSelectFiles: false,
            canSelectFolders: true,
            canSelectMany: false,
            openLabel: 'Save here',
            title,
        });
        return picked?.[0];
    },
    progress(title, task) {
        return Promise.resolve(
            vscode.window.withProgress(
                { location: vscode.ProgressLocation.Notification, title: `${title}...`, cancellable: true },
                (progress, token) => task(token, (message) => progress.report({ message })),
            ),
        );
    },
    async write(uri, data) {
        await vscode.workspace.fs.createDirectory(vscode.Uri.joinPath(uri, '..'));
        await vscode.workspace.fs.writeFile(uri, data);
    },
    async exists(uri) {
        try {
            await vscode.workspace.fs.stat(uri);
            return true;
        } catch {
            return false;
        }
    },
    async confirm(text, action) {
        return (await vscode.window.showWarningMessage(text, { modal: true }, action)) === action;
    },
    // Said through the activity model, as everything the Digital Thread does is:
    // a banner over the tab, and a notification when the window is elsewhere.
    info(text) {
        activity.info(text);
    },
    warning(text, title) {
        activity.warning(text, title ? { title } : {});
    },
    error(text, title) {
        activity.error(text, { title });
    },
};
