//
// PartCAD, 2024
//
// Author: Roman Kuzmenko
// Created: 2024-12-28
//
// Licensed under Apache License, Version 2.0.
//

// Showing an object: asking PartCAD for its render, and knowing when it is done.
//
// What the "PartCAD Inspector" view did that was no view. The view is gone --
// what it said of an object is said where the object is shown, in the Digital
// Thread's header and its drawers ('webview/objectHeader.ts') -- and this is
// what is left of it: the render asked for and its completion counted, a
// superseded render cancelled, the object's source opened beside the viewer,
// 'keepEditor', and 'changeType'.

import * as vscode from 'vscode';
import { isCancellation } from './common/cancellation';
import { ShowMarks, showMarks } from './common/showMarks';
import { traceError } from './common/log/logging';
import { declaredName } from './common/objectParams';
import { ConvertKind } from './conversions';

export type ItemData = {
    pkg: string;
    name: string;
    itemPath: string | undefined;
    config?: {
        type?: string;
        // eslint-disable-next-line @typescript-eslint/naming-convention
        item_path?: string;
        parameters?: Record<string, Record<string, unknown>>;
        desc?: string;
        display?: string;
        manufacturable?: boolean;
    };
};

/** An object as it is on screen, kept so that `pc ide state` can say so without the webview. */
export interface Shown {
    kind: string;
    item: ItemData;
    params: Record<string, unknown>;
}

/** The kinds of item that are rendered, and how each is shown. */
const KINDS = {
    sketch: { command: 'partcad.showSketch', inspect: 'partcad.inspectSketch' },
    interface: { command: 'partcad.showInterface', inspect: 'partcad.inspectInterface' },
    part: { command: 'partcad.showPart', inspect: 'partcad.inspectPart' },
    assembly: { command: 'partcad.showAssembly', inspect: 'partcad.inspectAssembly' },
    scene: { command: 'partcad.showScene', inspect: 'partcad.inspectScene' },
} as const;

type ItemKind = keyof typeof KINDS;

/** How an object is shown, beside what it is. */
export interface InspectOptions {
    /**
     * Open none of the object's source beside the viewer: what shows it is
     * about to take the editor somewhere else (see `keepEditor`).
     */
    keepEditor?: boolean;
    /**
     * How many times the editor had been claimed (`keepEditor`) when this
     * inspection was asked for; one claim more since keeps the source closed.
     * Whatever asks takes it before anything it awaits, since a second click
     * can claim the editor during that wait; left out, the inspection takes it
     * itself as it starts.
     */
    claims?: number;
}

/** What is on screen, as far as a conversion needs to know: the Digital Thread. */
export interface Screen {
    /** Whether the panel shows this object now, with whatever values. */
    shows(kind: string, pkg: string, name: string): boolean;
    /** A type picked in the panel was not converted to: its list goes back to 'value'. */
    typeUnchanged(kind: string, pkg: string, name: string, value: string | undefined): void;
}

export class Inspection {
    private _showResolve?: (value: any) => void;

    /**
     * Renders asked for and not yet reported done.
     *
     * '?/partcad/showPartDone' carries no inspection identifier, so a
     * completion cannot be matched to its request by name. It can be matched by
     * count: PartCAD reports one completion per render it was asked for, so
     * only once every earlier render has reported in is the completion this
     * inspection's own. Without the count, a render superseded by a faster
     * click resolves the newer inspection instead of its own.
     */
    private _pendingShows: number = 0;

    /**
     * The render the current inspection asked for, while it is being made.
     *
     * Cancelled when a newer inspection supersedes it (see `cancellation.ts`):
     * the newer one is what the progress waits for and what the viewer will
     * show, and the daemon builds one thing at a time.
     */
    private _rendering?: vscode.CancellationTokenSource;

    /**
     * Counted up by `keepEditor`: an inspection opens its object's source only
     * if this is what it was when the inspection began.
     */
    private editorClaims = 0;

    /** What an inspection last asked to be shown; the panel may show something else since (`Screen.shows`). */
    private shown: Shown | undefined;

    /**
     * 'marks' is what tells the panel which show is still wanted: every
     * inspection begins a mark, and its render carries it (`showMarks.ts`).
     */
    constructor(
        private readonly screen?: Screen,
        private readonly marks: ShowMarks = showMarks,
    ) {}

    /** Nothing is inspected any more: the package went, or another one was loaded. */
    public clear(): void {
        this.shown = undefined;
    }

    /**
     * showDone is called when lsp_server tells the extension that the show command is complete
     */
    public showDone() {
        if (this._pendingShows > 0) {
            this._pendingShows -= 1;
        }
        if (this._pendingShows === 0 && this._showResolve) {
            const resolve = this._showResolve;
            this._showResolve = undefined;
            resolve(undefined);
        }
    }

    /**
     * Leave the editor to what the user has just been taken to: an inspection
     * already under way opens no source over it.
     *
     * A double-click on an Explorer row is a click that has started an
     * inspection and then a second click that opens the object's declaration
     * (see `explorerClicks.ts`); the inspection opens the object's script once
     * the render has been asked for, which can be after the declaration has
     * opened, and would then put the script in front of it.
     */
    public keepEditor(): void {
        this.editorClaims += 1;
    }

    /** How many times `keepEditor` has been called: what `InspectOptions.claims` is taken from. */
    public claimsSoFar(): number {
        return this.editorClaims;
    }

    /**
     * Something with no render to ask for is on screen -- a package, software, a
     * colour, a material or a finish, each shown by the panel's host
     * (`PartcadViewer.showPackage`, `showSoftware`, `showDeclaration`).
     */
    public shownWithoutRender(kind: string, item: ItemData): void {
        // A render still under way is superseded, as by any newer inspection.
        // Cancelling it is not what keeps its show off the screen, though: one
        // past the last point it can be stopped at still shows what it built,
        // and the panel drops that by its mark, which whatever shows this
        // object has begun another of (`showMarks.ts`).
        this._rendering?.cancel();
        this.shown = { kind, item, params: {} };
    }

    public async inspectSketch(sketch: ItemData, params: Object, options?: InspectOptions) {
        await this.inspect('sketch', sketch, params, options);
    }

    public async inspectInterface(intf: ItemData, params: Object, options?: InspectOptions) {
        await this.inspect('interface', intf, params, options);
    }

    public async inspectPart(part: ItemData, params: Object, options?: InspectOptions) {
        await this.inspect('part', part, params, options);
    }

    public async inspectAssembly(assembly: ItemData, params: Object, options?: InspectOptions) {
        await this.inspect('assembly', assembly, params, options);
    }

    public async inspectScene(scene: ItemData, params: Object, options?: InspectOptions) {
        await this.inspect('scene', scene, params, options);
    }

    /**
     * Render an item and show it in the Digital Thread.
     *
     * PartCAD renders the item in its own process and pushes the result to the
     * viewer over the PartCAD IDE socket; the viewer tab opens itself when that
     * arrives. So there is nothing to launch and nothing to wait for here beyond
     * the render itself - which is what the '?/partcad/showPartDone'
     * notification, and so 'showDone()', resolves.
     */
    private async inspect(kind: ItemKind, item: ItemData, params: Object, options?: InspectOptions) {
        const { command } = KINDS[kind];
        const itemName = item['name'];
        const packageName = item['pkg'];
        const itemPath = item['itemPath'];
        const claims = options?.claims ?? this.editorClaims;
        const opensSource = !options?.keepEditor;
        this.shown = { kind, item, params: { ...(params as Record<string, unknown>) } };

        // What it is doing is the daemon's Inspect process, which the activity
        // model shows - a banner of the Digital Thread, or with that off screen
        // a notification ('common/activity.ts') - and nothing here says it again.
        await (async () => {
            // Assigned before the render is asked for, because the
            // '?/partcad/showPartDone' that resolves it can arrive as soon as
            // the command below returns.
            const done = new Promise((resolve) => {
                // A previous inspection that is still pending is superseded
                // by this one rather than left to hang. Its render is still
                // running, though, so it is still owed a completion, which
                // '_pendingShows' keeps this one from taking for its own.
                if (this._showResolve) {
                    this._showResolve(undefined);
                }
                this._showResolve = resolve;
                this._pendingShows += 1;
            });

            this._rendering?.cancel();
            const rendering = (this._rendering = new vscode.CancellationTokenSource());
            // Begun here, as the render is asked for, and handed over with it:
            // a show of anything asked for before this is one the panel drops,
            // the superseded render's included when it could not be stopped.
            const mark = this.marks.begin();
            const rendered = (async () => {
                try {
                    await vscode.commands.executeCommand(command, {
                        pkg: packageName,
                        name: itemName,
                        params,
                        cancellation: rendering.token,
                        mark,
                    });
                } catch (error) {
                    // A render that never started will never be reported
                    // done; drop its share of the count so it cannot leave
                    // a later inspection waiting forever.
                    this.showDone();
                    if (isCancellation(error)) {
                        // Superseded by a newer inspection, which resolved
                        // this one's wait when it began: nothing failed.
                        return;
                    }
                    throw error;
                } finally {
                    if (this._rendering === rendering) {
                        this._rendering = undefined;
                    }
                    rendering.dispose();
                }
                // Wait for an outside call of this._showResolve()
                await done;
            })();

            // An item defined in the root package has a file of its own; open
            // it beside the viewer so the user sees the source they are
            // inspecting. Not for items pulled in from a dependency, whose
            // files are not the user's to edit. Started after the render is
            // already under way so it costs no latency - the render is the
            // slow half, and nothing about it depends on the editor. Not
            // once the user has been taken elsewhere since (`keepEditor`).
            if (opensSource && itemPath !== undefined && packageName === '//' && claims === this.editorClaims) {
                await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(itemPath), 'default', {
                    viewColumn: vscode.ViewColumn.One,
                    preview: true,
                });
            }

            await rendered;
        })();
    }

    /**
     * An object's type changed, picked from the Details drawer's list or from
     * the Explorer's "Convert to" menu: convert it, and show it again as it is
     * afterwards if it is the object on screen.
     *
     * The list is put back to the type the object has when nothing was
     * converted -- declined, refused, or failed -- which is the webview's to do,
     * since it moved and disabled it. It is told which object that is about,
     * because by then it may be showing another one.
     */
    public async changeType(kind: ConvertKind, item: ItemData, to: string): Promise<void> {
        let converted: ItemData | undefined;
        try {
            converted = await vscode.commands.executeCommand<ItemData | undefined>(
                'partcad.changeType',
                { ...item, kind },
                to,
            );
        } catch (e) {
            // 'convertObject' reports what it can; this is anything else, and
            // nobody awaits this to see it.
            traceError(`PartCAD: changing the type of ${item.pkg}:${item.name} to ${to} failed: ${e}`);
        }
        // Only if it is still the object on screen: the user may have moved on
        // while it was being converted, and taking the view back would be
        // showing them something they did not ask for. What is on screen is the
        // panel's to say, which shows objects nothing was inspected for ('pc ide
        // view', a link in Contents); with no panel to ask, what was inspected last.
        const inspected =
            this.shown?.kind === kind &&
            this.shown.item.pkg === item.pkg &&
            declaredName(this.shown.item.name) === declaredName(item.name);
        const onScreen = this.screen !== undefined ? this.screen.shows(kind, item.pkg, item.name) : inspected;
        if (converted === undefined) {
            if (onScreen) {
                // The type that is shown, not the one this conversion started
                // from: another one, finished meanwhile, may have changed it.
                this.screen?.typeUnchanged(
                    kind,
                    item.pkg,
                    item.name,
                    (inspected ? this.shown?.item.config?.type : undefined) ?? item.config?.type,
                );
            }
            return;
        }
        if (!onScreen) {
            return;
        }
        await vscode.commands.executeCommand(KINDS[kind].inspect, converted, {});
    }
}

/** What the panel's drawers say about themselves when asked. */
export interface InspectorReply {
    /** The rows of the Details drawer's list, label to the text in it. */
    properties?: Record<string, string>;
    /** Each field of the Parameters drawer, by parameter name, as it holds now. */
    values?: Record<string, string>;
}

/**
 * The `inspector` entry of `pc ide state`. Pure, so that it is tested without a window.
 *
 * The entry outlived the view it was named after: scripts and agents read it.
 * It is filled from the Digital Thread's header -- the object on screen, its
 * Details drawer's rows and its Parameters drawer's fields. 'reply' is
 * undefined when the webview did not answer; the values are then the applied
 * ones, and `live` says so.
 */
export function inspectorState(shown: Shown, reply: InspectorReply | undefined): Record<string, unknown> {
    const { kind, item, params } = shown;
    const isPackage = kind === 'package';
    const declared = item.config?.parameters ?? {};
    const parameters: Record<string, unknown> = {};
    for (const [name, spec] of Object.entries(declared)) {
        const value = reply?.values?.[name] ?? params[name] ?? spec.value ?? spec.default ?? null;
        parameters[name] = { ...spec, value };
    }
    return {
        kind,
        path: isPackage ? item.name : `${item.pkg}:${item.name}`,
        package: isPackage ? item.name : item.pkg,
        name: item.name,
        type: item.config?.type ?? null,
        file: item.itemPath ?? null,
        properties: reply?.properties ?? null,
        parameters,
        applied: params,
        live: reply !== undefined,
    };
}
