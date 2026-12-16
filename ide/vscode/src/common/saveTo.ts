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
//    package the context has loaded - each '<nickname> (<package>)'. The list
//    is editable: what is typed is taken as '-t' takes it, so
//    '<package>:<type>' reaches a package that is not loaded yet.
// 2. The file, made by the daemon and handed back as bytes - never a path on
//    its machine, in or out (specification 20): 'design.export' or
//    'design.render' with 'inline', or the record's 'cae.export|render' and
//    'qual.sim.export|render', which answer with the files themselves. A render
//    is saved as the tab shows it (its viewpoint, section, links, callouts); an
//    export takes none of that. Under a progress notification that cancels.
// 3. The place, asked once what came back is known: one file is saved where
//    the save dialog says, several (a run's whole directory, or every scenario
//    of an analysis) under the folder chosen, by the names `pc` writes them
//    under ('exportedNames.ts').
//
// Every state is said: nothing to save yet, a type that cannot be written for
// this object and why (the daemon's sentence), saving under way and how to stop
// it, and a failure in the daemon's words.
//

import * as path from 'path';
import * as vscode from 'vscode';
import { activity } from './activity';
import { renderInlineRequest, SAVE_METHODS, SAVE_REQUEST_COMMAND } from './backend';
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
    /** For a simulation: the plugin, when the tab names another than the object's. */
    plugin?: string;
    /** The values an instance of a design is named by ('-p'), as the Explorer's row has them. */
    params?: Record<string, string>;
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
}

/** The type chosen: an entry, or what was typed, whose verb is then worked out ('chosenFormat'). */
export interface FormatChoice {
    type: string;
    verb: string;
    label: string;
    extension?: string;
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
        return { subject: 'simulation', ...common, kind: target.kind, filter: target.scenario, plugin: target.plugin };
    }
    return { subject: 'design', ...common, kind: target.kind };
}

/**
 * What was chosen or typed, as a type and a verb.
 *
 * An entry's own. Typed, the entry it names - by its '-t', by its label, or a
 * '<package>:<name>' whose name an entry has - else the verb a subject's types
 * mostly are: a picture of a design ('pc design render'), what a run kept of a
 * record ('pc cae export').
 */
export function chosenFormat(subject: Subject, typed: string, entries: FormatEntry[]): FormatChoice | undefined {
    const text = typed.trim();
    if (!text) {
        return undefined;
    }
    const entry =
        entries.find((e) => e.type === text) ??
        entries.find((e) => labelOf(e) === text) ??
        entries.find((e) => text.includes(':') && e.name === text.slice(text.lastIndexOf(':') + 1));
    if (entry !== undefined && (entry.type === text || labelOf(entry) === text)) {
        return { type: entry.type, verb: entry.verb, label: labelOf(entry), extension: entry.extension };
    }
    const verb = entry?.verb ?? (subject === 'design' ? 'render' : 'export');
    return { type: text, verb, label: text, extension: entry?.extension };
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
 * where its pictures are taken from, and what its result is cut to.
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
    };
    return Object.fromEntries(Object.entries(request).filter(([, value]) => value !== undefined && value !== null));
}

/** The daemon method and the request a save of 'target' as 'choice' sends. */
export function saveRequest(
    target: SaveTarget,
    choice: FormatChoice,
): { method: string; params: Record<string, unknown> } {
    const render = choice.verb !== 'export';
    const shown = render ? (target.shown ?? {}) : {};
    if (target.subject === 'cae') {
        return {
            method: render ? 'cae.render' : 'cae.export',
            params: {
                package: target.package,
                object: target.object,
                analyses: target.analysis ? [target.analysis] : [],
                scenario: target.scenario,
                implementation: target.implementation,
                format: choice.type,
                ...shown,
            },
        };
    }
    if (target.subject === 'simulation') {
        return {
            method: render ? 'qual.sim.render' : 'qual.sim.export',
            params: {
                package: target.package,
                object: target.object,
                assembly: target.kind === 'assembly',
                scene: target.kind === 'scene',
                filter: target.scenario,
                plugin: target.plugin,
                format: choice.type,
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
 * A design's: the one file, by its name ('render.inline'). A record's: each
 * run's files, '<stem>.<type>' or under '<stem>.<type>/' for a run's whole
 * directory, as 'pc cae export' writes them. A name that is absolute, climbs
 * out of the place chosen or that Windows cannot hold is refused, naming it.
 */
export function producedOf(subject: Subject, answer: any, choice: FormatChoice): Produced {
    const failed: string[] = Array.isArray(answer?.failed) ? answer.failed.map(String) : [];
    const errors: string[] = Array.isArray(answer?.errors) ? answer.errors.map(String) : [];
    if (subject === 'design') {
        const name = answer?.filename;
        const data = bytesOf(answer?.content);
        if (typeof name !== 'string' || data === undefined) {
            return { files: [], single: true, failed, errors };
        }
        const reason = names.problem(name, true);
        if (reason !== undefined) {
            throw new Error(`The daemon named the file '${name}': ${reason}.`);
        }
        return { files: [{ name, data }], single: true, failed, errors };
    }
    const kind = String(answer?.extension || choice.type.slice(choice.type.lastIndexOf(':') + 1));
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
            files.push({ name: written, data: bytesOf(entry.content) ?? new Uint8Array() });
        }
    }
    return { files, single: files.length === 1 && !whole, failed, errors };
}

/** What the dialog shows and asks: the editor's own dialogs, a fake in the tests. */
export interface SaveUi {
    /** The editable list, open while 'entries' is on its way; the choice, or undefined if it was closed. */
    pickFormat(subject: Subject, title: string, entries: Promise<FormatEntry[]>): Promise<FormatChoice | undefined>;
    /** Where one file goes. */
    chooseFile(name: string, extension: string | undefined, title: string): Promise<vscode.Uri | undefined>;
    /** The folder several files go under. */
    chooseFolder(count: number, title: string): Promise<vscode.Uri | undefined>;
    /** Saving under way, said with a way to stop it. */
    progress<T>(title: string, task: (token: vscode.CancellationToken) => Promise<T>): Promise<T>;
    write(uri: vscode.Uri, data: Uint8Array): Promise<void>;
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
        choice = await ui.pickFormat(target.subject, `Save ${subject} to ...`, listing);
    } catch (error) {
        ui.error(messageOf(error), `The file types of ${subject} could not be listed`);
        return undefined;
    }
    if (choice === undefined) {
        return undefined;
    }

    const { method, params } = saveRequest(target, choice);
    let cancelled = false;
    let answer: any;
    try {
        answer = await ui.progress(`Saving ${subject} as ${choice.label}`, async (token) => {
            const reply = await send(method, params, token);
            cancelled = token.isCancellationRequested;
            return reply;
        });
    } catch (error) {
        if (cancelled) {
            ui.info(`Saving ${subject} as ${choice.label} was stopped; nothing was written.`);
        } else {
            ui.error(messageOf(error), `${subject} was not saved as ${choice.label}`);
        }
        return undefined;
    }
    if (cancelled) {
        ui.info(`Saving ${subject} as ${choice.label} was stopped; nothing was written.`);
        return undefined;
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
    if (produced.single) {
        const file = produced.files[0];
        const uri = await ui.chooseFile(
            file.name,
            path.extname(file.name).slice(1) || choice.extension,
            `Save ${file.name}`,
        );
        if (uri === undefined) {
            return undefined;
        }
        places = [{ uri, data: file.data }];
    } else {
        const folder = await ui.chooseFolder(
            produced.files.length,
            `Save the ${produced.files.length} files of ${subject} under`,
        );
        if (folder === undefined) {
            return undefined;
        }
        places = produced.files.map((file) => ({
            uri: vscode.Uri.joinPath(folder, ...file.name.split(names.SEPARATOR)),
            data: file.data,
        }));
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
    ui.info(
        written.length === 1
            ? `Saved ${written[0]}`
            : `Saved ${written.length} files under ${path.dirname(written[0])}`,
    );
    if (produced.failed.length > 0) {
        ui.warning(
            [...produced.failed, ...produced.errors].join('\n'),
            `${produced.failed.length} of the runs of ${subject} made no ${choice.label}`,
        );
    }
    return written;
}

/** Where a dialog starts: the first workspace folder. */
function startFolder(): vscode.Uri | undefined {
    return vscode.workspace.workspaceFolders?.[0]?.uri;
}

/** The editor's own: a quick pick that takes what is typed, the save and open dialogs, a progress notification. */
export const editorUi: SaveUi = {
    pickFormat(subject, title, entries) {
        return new Promise((resolve) => {
            const pick = vscode.window.createQuickPick<vscode.QuickPickItem & { choice?: FormatChoice }>();
            pick.title = title;
            pick.placeholder = "A file type, or type one as '-t' takes it: <type>, or <package>:<type>";
            pick.matchOnDescription = true;
            pick.matchOnDetail = true;
            pick.busy = true;
            let listed: FormatEntry[] = [];
            const items = () => {
                const typed = pick.value.trim();
                const entries = listed.map((entry) => ({
                    label: labelOf(entry),
                    description: `.${entry.extension ?? entry.name}  ${entry.verb}  -t ${entry.type}`,
                    detail: entry.desc ?? undefined,
                    choice: { type: entry.type, verb: entry.verb, label: labelOf(entry), extension: entry.extension },
                }));
                const known = listed.some((entry) => entry.type === typed || labelOf(entry) === typed);
                if (typed && !known) {
                    const choice = chosenFormat(subject, typed, listed);
                    entries.unshift({
                        label: typed,
                        description: `as typed: -t ${typed}`,
                        detail: `Asked as '${choice?.verb ?? 'render'}', as '-t ${typed}' asks it`,
                        choice,
                    } as any);
                }
                pick.items = entries;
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
                const chosen = pick.selectedItems[0]?.choice ?? chosenFormat(subject, pick.value, listed);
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
                (_progress, token) => task(token),
            ),
        );
    },
    async write(uri, data) {
        await vscode.workspace.fs.createDirectory(vscode.Uri.joinPath(uri, '..'));
        await vscode.workspace.fs.writeFile(uri, data);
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
