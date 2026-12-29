//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// "Save to ...": what it asks the daemon, and what it says and writes in each
// state (docs/design/export-and-render.md, 10.1).
//
// The dialog is given a fake of the editor's own (the quick pick, the save and
// folder dialogs, the progress notification, the messages and the file system),
// and a fake daemon, so that every request is pinned as it is sent and every
// state as it is said: nothing to save yet, the list that could not be read, the
// list closed, a type the daemon refuses and its sentence, saving under way and
// stopped, one file saved where the save dialog says, several under a folder by
// the names `pc` writes them under, and part of it written.
//

// The daemon's request keys are its own spelling ('viewport_origin'), not this file's.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as vscode from 'vscode';

import { activity } from '../../common/activity';
import { checkedSaveRequest, SAVE_METHODS } from '../../common/backend';
import {
    chosenFormat,
    describe,
    designShown,
    editorUi,
    FormatChoice,
    FormatEntry,
    formatPick,
    formatsRequest,
    labelOf,
    orderedEntries,
    preferredTypes,
    producedOf,
    recordShown,
    SaveSend,
    SaveTarget,
    saveRequest,
    saveTo,
    SaveUi,
} from '../../common/saveTo';

const BRACKET: SaveTarget = { subject: 'design', package: '//p', object: 'bracket', kind: 'part' };
const FEA: SaveTarget = {
    subject: 'cae',
    package: '//p',
    object: 'bracket',
    kind: 'part',
    analysis: 'fea',
    scenario: 'loaded',
    implementation: '//pub/cae/calculix:fea',
};
const RUN: SaveTarget = { subject: 'simulation', package: '//p', object: 'arm', kind: 'assembly', scenario: 'drop' };

const ENTRIES: FormatEntry[] = [
    { name: 'png', type: 'png', nickname: 'PNG', package: '//builtin/render', verb: 'render', extension: 'png' },
    { name: 'svg', type: 'svg', nickname: 'SVG', package: '//builtin/render', verb: 'render', extension: 'svg' },
    { name: 'svg', type: 'svg', nickname: 'SVG', package: '//builtin/export', verb: 'export', extension: 'svg' },
    { name: 'step', type: 'step', package: '//builtin/export', verb: 'export', extension: 'step' },
    {
        name: 'pdf',
        type: '//builtin/draft:pdf',
        nickname: 'Drawing, PDF',
        package: '//builtin/draft',
        verb: 'render',
        extension: 'pdf',
    },
];

/** A drawing writing '.svg', as '//builtin/draft' lists one: its description holds 'svg'. */
const DRAWING_SVG: FormatEntry = {
    name: 'svg',
    type: '//builtin/draft:svg',
    nickname: 'Drawing',
    package: '//builtin/draft',
    verb: 'render',
    extension: 'svg',
    kind: 'drawing',
};

/** A render the package leaves out of its own runs. */
const EXCLUDED_DXF: FormatEntry = {
    name: 'dxf',
    type: 'dxf',
    nickname: 'DXF',
    package: '//builtin/render',
    verb: 'render',
    extension: 'dxf',
    excluded: true,
};

const bytes = (text: string) => new TextEncoder().encode(text);

/** What the fake editor was asked and said, in order. */
interface Seen {
    picked: { subject: string; title: string; preferred: string[] }[];
    asked: { text: string; action: string }[];
    files: { name: string; extension: string | undefined }[];
    folders: number[];
    progress: string[];
    written: { path: string; text: string }[];
    said: { level: 'info' | 'warning' | 'error'; text: string; title?: string }[];
}

interface FakeUiOptions {
    /** What the list is answered with: an entry's type, a typed text, or undefined for closed. */
    pick?: (entries: FormatEntry[]) => FormatChoice | undefined;
    file?: vscode.Uri | undefined;
    folder?: vscode.Uri | undefined;
    /** Cancel the progress while the daemon is asked. */
    cancel?: boolean;
    /** Fail the write of the file at this index. */
    failWrite?: number;
    /** What is at a place already, by its path. */
    existing?: string[];
    /** The answer to every question asked before something is done. */
    confirm?: boolean;
    /** The daemon is cancelled from inside the request, as Cancel does while it works. */
    cancelDuring?: boolean;
}

function fakeUi(options: FakeUiOptions = {}): { ui: SaveUi; seen: Seen } {
    const seen: Seen = { picked: [], asked: [], files: [], folders: [], progress: [], written: [], said: [] };
    const ui: SaveUi = {
        async pickFormat(subject, title, entries, preferred) {
            seen.picked.push({ subject, title, preferred });
            const listed = await entries;
            return options.pick ? options.pick(listed) : undefined;
        },
        async chooseFile(name, extension) {
            seen.files.push({ name, extension });
            return 'file' in options ? options.file : vscode.Uri.file(`/saved/${name}`);
        },
        async chooseFolder(count) {
            seen.folders.push(count);
            return 'folder' in options ? options.folder : vscode.Uri.file('/saved');
        },
        async progress(title, task) {
            seen.progress.push(title);
            const source = new vscode.CancellationTokenSource();
            if (options.cancel) {
                source.cancel();
            }
            return task(source.token);
        },
        async write(uri, data) {
            if (options.failWrite === seen.written.length) {
                throw new Error(`EACCES: permission denied, open '${uri.fsPath}'`);
            }
            seen.written.push({ path: uri.path, text: new TextDecoder().decode(data) });
        },
        async exists(uri) {
            return (options.existing ?? []).includes(uri.path);
        },
        async confirm(text, action) {
            seen.asked.push({ text, action });
            return options.confirm === true;
        },
        info: (text) => seen.said.push({ level: 'info', text }),
        warning: (text, title) => seen.said.push({ level: 'warning', text, title }),
        error: (text, title) => seen.said.push({ level: 'error', text, title }),
    };
    return { ui, seen };
}

/** A fake daemon: 'output.formats' answers 'formats', and the save method 'answer' (or throws it). */
function fakeDaemon(
    answer: unknown,
    formats: FormatEntry[] | Error = ENTRIES,
): { send: SaveSend; sent: { method: string; params: Record<string, unknown> }[] } {
    const sent: { method: string; params: Record<string, unknown> }[] = [];
    const send: SaveSend = async (method, params) => {
        sent.push({ method, params });
        if (method === 'output.formats') {
            if (formats instanceof Error) {
                throw formats;
            }
            return { formats };
        }
        if (answer instanceof Error) {
            throw answer;
        }
        return answer;
    };
    return { send, sent };
}

const pickType = (type: string) => (entries: FormatEntry[]) => chosenFormat('design', type, entries);

suite('"Save to ...": the file types', () => {
    test("each is '<nickname> (<package>)'", () => {
        assert.strictEqual(labelOf(ENTRIES[0]), 'PNG (//builtin/render)');
        assert.strictEqual(labelOf(ENTRIES[4]), 'Drawing, PDF (//builtin/draft)');
        // No nickname: the name, as '-t' takes it, in capitals.
        assert.strictEqual(labelOf(ENTRIES[3]), 'STEP (//builtin/export)');
        // A type PartCAD writes from a run's record itself is declared by no package.
        assert.strictEqual(labelOf({ name: 'vtu', type: 'vtu', verb: 'export' }), 'VTU (PartCAD)');
    });

    test('are asked for what is saved, as the command line resolves it', () => {
        assert.deepStrictEqual(formatsRequest(BRACKET), {
            subject: 'design',
            package: '//p',
            object: 'bracket',
            kind: 'part',
        });
        assert.deepStrictEqual(formatsRequest(FEA), {
            subject: 'cae',
            package: '//p',
            object: 'bracket',
            analyses: ['fea'],
            scenario: 'loaded',
            implementation: '//pub/cae/calculix:fea',
        });
        assert.deepStrictEqual(formatsRequest({ ...RUN, plugin: '//pub/sim/mujoco:sim' }), {
            subject: 'simulation',
            package: '//p',
            object: 'arm',
            kind: 'assembly',
            filter: 'drop',
            // The one simulation the tab shows (review T2 of stage 8 B1).
            exact: true,
            plugin: '//pub/sim/mujoco:sim',
        });
    });

    test("what is typed is an entry where it names one, in any case, and otherwise either verb, as '-t' takes it", () => {
        // An entry, by its '-t' or by its label, whatever the case it is typed in.
        assert.deepStrictEqual(chosenFormat('design', 'step', ENTRIES), {
            type: 'step',
            verb: 'export',
            label: 'STEP (//builtin/export)',
            extension: 'step',
        });
        assert.strictEqual(chosenFormat('design', 'STEP', ENTRIES)?.type, 'step');
        assert.strictEqual(chosenFormat('design', 'png (//builtin/render)', ENTRIES)?.verb, 'render');
        assert.strictEqual(
            chosenFormat('design', 'Drawing, PDF (//builtin/draft)', ENTRIES)?.type,
            '//builtin/draft:pdf',
        );
        // Review T4 of stage 8 B1: text that names no entry is asked as either
        // verb - never the verb of a listed type of the same bare name, which
        // sent '<package>:svg' as the export because '//builtin/export' lists one.
        for (const typed of ['//own/impl:svg', '//own/impl:dxf', '//pub/notloaded:step', '//pub/notloaded:sheet']) {
            assert.deepStrictEqual(chosenFormat('design', typed, ENTRIES), {
                type: typed,
                verb: 'either',
                label: typed,
            });
        }
        assert.strictEqual(chosenFormat('cae', 'png', [])?.verb, 'either');
        assert.strictEqual(chosenFormat('simulation', 'mcap', [])?.verb, 'either');
        assert.strictEqual(chosenFormat('design', '   ', ENTRIES), undefined);
    });

    test("a video saved from a tab is the type's own file, of what the tab shows (the review of H6)", () => {
        const WEBM: FormatChoice = { type: 'webm', verb: 'render', label: 'WebM', extension: 'webm', kind: 'video' };
        // What the Multibody tab shows of a run it watched at its pane's size
        // and rate: none of that reaches a save, which is not the preview.
        const shown = recordShown({ viewportOrigin: [0, -1, 0], at: 2.5, size: '640x360', fps: 14 });
        assert.ok(!('size' in shown) && !('fps' in shown));
        const webm = saveRequest({ ...RUN, shown }, WEBM).params;
        // No codec, size or rate of the tab's own, and as a stretch of the run:
        // what 'pc qual sim render -t webm' writes, from where the tab's
        // pictures are taken.
        for (const key of ['codec', 'size', 'fps', 'at']) {
            assert.ok(!(key in webm), `${key} in ${JSON.stringify(webm)}`);
        }
        assert.deepStrictEqual(webm.viewport_origin, [0, -1, 0]);
        assert.strictEqual(webm.format, 'webm');
        // Whatever a caller put beside what it shows, a save says no codec.
        const handed = saveRequest({ ...RUN, shown: { viewport_origin: [0, -1, 0], size: '640x360', fps: 14 } }, WEBM);
        assert.ok(!('codec' in handed.params));
        // Every other video, a 3D video and an export alike: no codec.
        for (const choice of [
            { type: 'mp4', verb: 'render', label: 'MP4', extension: 'mp4', kind: 'video' },
            { type: 'glb', verb: 'render', label: 'glTF', extension: 'glb', kind: 'model' },
            { type: 'webm', verb: 'export', label: 'WebM', extension: 'webm' },
        ] as FormatChoice[]) {
            assert.ok(!('codec' in saveRequest({ ...RUN, shown }, choice).params), JSON.stringify(choice));
        }
        // A picture keeps the moment the time slider shows, at the view's own size.
        const png = saveRequest(
            { ...RUN, shown },
            { type: 'png', verb: 'render', label: 'PNG', extension: 'png', kind: 'picture' },
        );
        assert.strictEqual(png.params.at, '2.5');
        assert.ok(!('codec' in png.params) && !('size' in png.params));
        assert.strictEqual(saveRequest({ ...RUN, shown }, chosenFormat('simulation', 'mcap', [])!).params.at, '2.5');
        // The Analysis tab's too: the field, the step, the range, the
        // deformation, the section and the remesh the tab shows, and no codec.
        const analysis = saveRequest(
            {
                ...FEA,
                remesh: 'fine',
                shown: recordShown({
                    viewportOrigin: [1, 0, 0],
                    field: 'von_mises',
                    step: 3,
                    range: [0, 10],
                    deformation: 50,
                    section: { axis: 'x', at: 0.5 },
                }),
            },
            WEBM,
        ).params;
        assert.ok(!('codec' in analysis) && !('size' in analysis) && !('fps' in analysis));
        assert.deepStrictEqual(
            [analysis.field, analysis.step, analysis.range, analysis.deformation, analysis.section, analysis.remesh],
            ['von_mises', 3, [0, 10], 50, { axis: 'x', at: 0.5 }, 'fine'],
        );
    });

    test('a video saved says so many of so many frames drawn as the daemon draws it, and nothing once it is done', async () => {
        const reported: string[] = [];
        const ui: SaveUi = {
            ...fakeUi().ui,
            pickFormat: async () => ({
                type: 'webm',
                verb: 'render',
                label: 'WebM',
                extension: 'webm',
                kind: 'video',
            }),
            progress: (_title, task) => task(new vscode.CancellationTokenSource().token, (m) => reported.push(m)),
        };
        const video = { op: 'Video', package: '//p', item: 'arm' };
        const send: SaveSend = async (method) => {
            if (method === 'output.formats') {
                return { formats: [] };
            }
            // The daemon's 'Video' action of the object, as it forwards it.
            activity.onDaemonEvent({ kind: 'action_start', ...video });
            activity.onDaemonEvent({ kind: 'action_progress', ...video, progress: 0.25, done: 30, of: 120 });
            activity.onDaemonEvent({ kind: 'action_progress', ...video, progress: 0.25, done: 30, of: 120 });
            // Another object's video is not this save's.
            activity.onDaemonEvent({ kind: 'action_start', op: 'Video', package: '//p', item: 'other' });
            activity.onDaemonEvent({
                kind: 'action_progress',
                op: 'Video',
                package: '//p',
                item: 'other',
                progress: 0.5,
                done: 1,
                of: 2,
            });
            activity.onDaemonEvent({ kind: 'action_progress', ...video, progress: 1, done: 120, of: 120 });
            activity.onDaemonEvent({ kind: 'action_end', ...video });
            activity.onDaemonEvent({ kind: 'action_end', op: 'Video', package: '//p', item: 'other' });
            return { files: [{ name: 'arm.webm', data: 'AAAA' }] };
        };
        await saveTo(RUN, ui, send);
        // Once each, in order; the other object's not at all.
        assert.deepStrictEqual(reported, ['30 of 120 frames drawn', '120 of 120 frames drawn']);
        // And the save stops listening once it is answered.
        activity.onDaemonEvent({ kind: 'action_start', ...video });
        activity.onDaemonEvent({ kind: 'action_progress', ...video, progress: 0.5, done: 60, of: 120 });
        activity.onDaemonEvent({ kind: 'action_end', ...video });
        assert.strictEqual(reported.length, 2);
    });

    test('the list opens on what the tab shows, then groups the rest by sort, videos last (review T7)', () => {
        const listed: FormatEntry[] = [
            { name: 'ogv', type: 'ogv', verb: 'render', kind: 'video' },
            { name: 'webm', type: 'webm', verb: 'render', kind: 'video' },
            { name: 'step', type: 'step', verb: 'export', kind: 'data' },
            { name: 'mp4', type: 'mp4', verb: 'render', kind: 'video' },
            { name: 'glb', type: 'glb', verb: 'render', kind: 'model' },
            { name: 'svg', type: 'svg', verb: 'render', kind: 'picture' },
            { name: 'png', type: 'png', verb: 'render', kind: 'picture' },
            { name: 'pdf', type: '//builtin/draft:pdf', verb: 'render', kind: 'drawing' },
            { name: 'readme', type: 'readme', verb: 'render', kind: 'document' },
            { name: 'stl', type: 'stl', verb: 'export', kind: 'data' },
            { name: 'odd', type: 'odd', verb: 'render' },
        ];
        const groups = orderedEntries(listed, preferredTypes('3d'));
        assert.deepStrictEqual(
            groups.map((group) => [group.title, group.entries.map((e) => e.type)]),
            [
                [undefined, ['png', 'step', 'stl']],
                ['Pictures and drawings', ['svg', '//builtin/draft:pdf']],
                ['CAD data', ['odd']],
                ['Models and documents', ['glb', 'readme']],
                // MP4 and WebM first among the videos, the rest as listed.
                ['Videos', ['mp4', 'webm', 'ogv']],
            ],
        );
        // Of a type of both verbs, the render is what a tab shows.
        const both: FormatEntry[] = [
            { name: 'svg', type: 'svg', verb: 'export', kind: 'data', nickname: 'SVG drawing' },
            { name: 'svg', type: 'svg', verb: 'render', kind: 'picture' },
        ];
        assert.deepStrictEqual(
            orderedEntries(both, preferredTypes('2d'))[0].entries.map((e) => e.verb),
            ['render'],
        );
        // What each tab opens on, the first selected.
        assert.deepStrictEqual(preferredTypes('2d'), ['svg', 'png']);
        assert.deepStrictEqual(preferredTypes('2d', { style: 'shaded' }), ['png', 'svg']);
        assert.strictEqual(preferredTypes('draft')[0], '//builtin/draft:svg');
        assert.deepStrictEqual(preferredTypes('fea'), ['png']);
        assert.deepStrictEqual(preferredTypes('qualification-multibody'), ['png', 'mp4', 'webm']);
        assert.deepStrictEqual(preferredTypes('analysis-multibody'), ['png', 'mp4', 'webm']);
        assert.deepStrictEqual(preferredTypes(undefined), ['png', 'step', 'stl']);
    });

    test("typed into the editor's list: narrows it, Enter takes the first left, 'As typed' last and only for text naming none (review T4)", async function () {
        this.timeout(20000);
        /** Wait until 'ready' holds, or fail saying what was waited for. */
        const until = async (what: string, ready: () => boolean) => {
            for (let tries = 0; tries < 200 && !ready(); tries++) {
                await new Promise((resolve) => setTimeout(resolve, 25));
            }
            assert.ok(ready(), what);
        };
        const create = formatPick.create;
        try {
            const typedAndEntered = async (typed: string, entries: FormatEntry[] = [...ENTRIES, EXCLUDED_DXF]) => {
                let pick: vscode.QuickPick<vscode.QuickPickItem & { choice?: FormatChoice }> | undefined;
                formatPick.create = () => (pick = create());
                const chosen = editorUi.pickFormat('design', 'Save', Promise.resolve(entries), preferredTypes('3d'));
                await until('the list is shown and listed', () => pick !== undefined && !pick.busy);
                const shown = pick!;
                // Opened on what the tab shows, selected.
                await until('PNG selected', () => shown.activeItems[0]?.choice?.type === 'png');
                const before = shown.items;
                shown.value = typed;
                // The list is made again for the text (the editor says it changed
                // asynchronously), the editor narrows it to what matches and
                // selects the first left - an item of the list made again.
                await until(`the list made again for '${typed}'`, () => typed === '' || shown.items !== before);
                await until(`an item selected for '${typed}'`, () => shown.items.includes(shown.activeItems[0]));
                const labels = shown.items.filter((item) => item.choice !== undefined).map((item) => item.label);
                const active = shown.activeItems[0].label;
                await vscode.commands.executeCommand('workbench.action.acceptSelectedQuickOpenItem');
                return { labels, active, choice: await chosen };
            };

            // 'pn' names no type: it narrows to PNG, which Enter takes; 'As
            // typed' is offered, last, and not what Enter takes.
            const pn = await typedAndEntered('pn');
            assert.strictEqual(pn.active, 'PNG (//builtin/render)');
            assert.strictEqual(pn.labels[pn.labels.length - 1], 'As typed');
            assert.deepStrictEqual([pn.choice?.type, pn.choice?.verb], ['png', 'render']);

            // 'PNG' names one, in any case: no 'As typed' at all.
            const png = await typedAndEntered('PNG');
            assert.ok(!png.labels.includes('As typed'), png.labels.join(', '));
            assert.deepStrictEqual([png.choice?.type, png.choice?.verb], ['png', 'render']);

            // Text that matches nothing listed is the one item left, and is
            // asked as '-t' asks it: by either verb.
            const other = await typedAndEntered('//pub/notloaded:sheet');
            assert.strictEqual(other.active, 'As typed');
            assert.deepStrictEqual([other.choice?.type, other.choice?.verb], ['//pub/notloaded:sheet', 'either']);

            // A type the package leaves out of its own runs is in the list, marked (review T5; the review of T, U6).
            const all = await typedAndEntered('');
            assert.ok(all.labels.includes('DXF (//builtin/render)'), all.labels.join(', '));

            // Text that IS a type's '-t' takes that type, before a type whose
            // description only holds it: on the 3D tab of a package that lists
            // a drawing writing '.svg' first, 'svg' is the SVG - and, as the
            // export lists one too, the render the tab shows (the review of T, U2).
            const drawingFirst: FormatEntry[] = [
                DRAWING_SVG,
                ...ENTRIES.filter((e) => !(e.type === 'svg' && e.verb === 'render')),
                ENTRIES.find((e) => e.type === 'svg' && e.verb === 'render')!,
            ];
            for (const typed of ['svg', 'SVG', ' svg ']) {
                const svg = await typedAndEntered(typed, drawingFirst);
                assert.strictEqual(svg.active, 'SVG (//builtin/render)', `${typed}: ${svg.labels.join(', ')}`);
                assert.deepStrictEqual([svg.choice?.type, svg.choice?.verb], ['svg', 'render'], typed);
            }
            // And the drawing is still there to take, by what it is called.
            const drawing = await typedAndEntered('//builtin/draft:svg', drawingFirst);
            assert.deepStrictEqual([drawing.choice?.type, drawing.choice?.verb], ['//builtin/draft:svg', 'render']);
        } finally {
            formatPick.create = create;
        }
    });

    test("one rule for a '-t' both verbs list: the render, in the list and as typed (the review of T, U2)", () => {
        const exportFirst = [...ENTRIES].sort(
            (a, b) => (a.verb === 'export' ? -1 : 0) - (b.verb === 'export' ? -1 : 0),
        );
        assert.strictEqual(exportFirst[0].verb, 'export');
        assert.strictEqual(chosenFormat('design', 'svg', exportFirst)?.verb, 'render');
        assert.strictEqual(chosenFormat('design', ' SVG ', exportFirst)?.verb, 'render');
        const listed = orderedEntries(exportFirst, ['svg'])[0].entries;
        assert.deepStrictEqual([listed[0].type, listed[0].verb], ['svg', 'render']);
        // A '-t' only the export lists is the export.
        assert.deepStrictEqual(
            [chosenFormat('design', 'step', exportFirst)?.verb, chosenFormat('design', 'STEP', exportFirst)?.type],
            ['export', 'step'],
        );
    });

    test('a type the package leaves out of its own runs is marked, and still offered (review T5)', () => {
        const dxf: FormatEntry = { name: 'dxf', type: 'dxf', verb: 'render', extension: 'dxf', excluded: true };
        assert.strictEqual(describe(dxf), ".dxf  render  -t dxf  (left out of this package's own runs)");
        assert.strictEqual(describe({ ...dxf, excluded: false }), '.dxf  render  -t dxf');
        assert.strictEqual(chosenFormat('design', 'dxf', [dxf])?.verb, 'render');
        // And in the list, where it is (the review of T, U6: dropping it from the list was a mutant nothing caught).
        const listed = orderedEntries([ENTRIES[0], dxf]).flatMap((group) => group.entries);
        assert.ok(listed.includes(dxf), listed.map((e) => e.type).join(', '));
        assert.ok(orderedEntries([ENTRIES[0], dxf], ['dxf'])[0].entries.includes(dxf));
    });
});

suite('"Save to ...": what the daemon is asked', () => {
    test('a render of a design is the picture the tab shows, as bytes', () => {
        const shown = designShown({
            pkg: '//elsewhere',
            name: 'other',
            format: 'jpeg',
            plugin: '//builtin/draft',
            viewportOrigin: [1, 2, 3],
            viewportUp: [0, 0, 1],
            section: { x: [0, 0.5] },
            filter: { exclude: ['bolt'] },
            withPorts: true,
            withComponentNames: true,
            singleView: 'top',
        });
        // What names the object and the type is the save's own, not the tab's.
        for (const key of ['package', 'object', 'kind', 'format', 'options_package']) {
            assert.ok(!(key in shown), key);
        }
        assert.deepStrictEqual(shown.viewport_origin, [1, 2, 3]);
        assert.deepStrictEqual(shown.section, { x: [0, 0.5] });
        assert.strictEqual(shown.with_ports, true);
        assert.strictEqual(shown.with_component_names, true);
        assert.strictEqual(shown.single_view, 'top');
        assert.ok(Object.values(shown).every((value) => value !== undefined));

        const { method, params } = saveRequest({ ...BRACKET, shown }, chosenFormat('design', 'png', ENTRIES)!);
        assert.strictEqual(method, 'design.render');
        assert.strictEqual(params.inline, true);
        assert.strictEqual(params.reproducible, false);
        assert.strictEqual(params.package, '//p');
        assert.strictEqual(params.object, 'bracket');
        assert.strictEqual(params.format, 'png');
        assert.deepStrictEqual(params.viewport_origin, [1, 2, 3]);
        assert.deepStrictEqual(params.filter, { exclude: ['bolt'] });
    });

    test('an export of a design takes none of what the tab shows', () => {
        const shown = designShown({ viewportOrigin: [1, 2, 3], section: { x: [0, 0.5] }, withPorts: true });
        const { method, params } = saveRequest(
            { ...BRACKET, shown, params: { length: '10' } },
            chosenFormat('design', 'step', ENTRIES)!,
        );
        assert.strictEqual(method, 'design.export');
        assert.deepStrictEqual(params, {
            package: '//p',
            object: 'bracket',
            kind: 'part',
            params: { length: '10' },
            format: 'step',
            inline: true,
        });
    });

    test("an analysis's and a simulation's go to their records", () => {
        const shown = recordShown({ viewportOrigin: [1, 0, 0], viewportUp: undefined, section: { z: [0, 1] } });
        assert.deepStrictEqual(shown, { viewport_origin: [1, 0, 0], section: { z: [0, 1] } });

        const render = saveRequest({ ...FEA, shown }, { type: 'png', verb: 'render', label: 'PNG' });
        assert.deepStrictEqual(render, {
            method: 'cae.render',
            params: {
                package: '//p',
                object: 'bracket',
                analyses: ['fea'],
                scenario: 'loaded',
                implementation: '//pub/cae/calculix:fea',
                format: 'png',
                viewport_origin: [1, 0, 0],
                section: { z: [0, 1] },
            },
        });
        const exported = saveRequest({ ...FEA, shown }, { type: 'frd', verb: 'export', label: 'frd' });
        assert.strictEqual(exported.method, 'cae.export');
        assert.ok(!('section' in exported.params) && !('viewport_origin' in exported.params));

        const video = saveRequest({ ...RUN, shown }, { type: 'mp4', verb: 'render', label: 'MP4' });
        assert.strictEqual(video.method, 'qual.sim.render');
        assert.strictEqual(video.params.assembly, true);
        assert.strictEqual(video.params.scene, false);
        assert.strictEqual(video.params.filter, 'drop');
        assert.strictEqual(video.params.exact, true);
        assert.deepStrictEqual(video.params.viewport_origin, [1, 0, 0]);
        const kept = saveRequest({ ...RUN, kind: 'scene' }, { type: 'mcap', verb: 'export', label: 'mcap' });
        assert.strictEqual(kept.method, 'qual.sim.export');
        assert.strictEqual(kept.params.scene, true);
    });

    test("an analysis's run is saved remeshed as the tab shows it, and coloured as its controls drew it", () => {
        // The remesh is part of which run it is: an export of the run on screen
        // is of that run as much as a picture of it is.
        const remeshed = { ...FEA, remesh: false as const };
        assert.strictEqual(saveRequest(remeshed, { type: 'png', verb: 'render', label: 'PNG' }).params.remesh, false);
        assert.strictEqual(saveRequest(remeshed, { type: 'frd', verb: 'export', label: 'frd' }).params.remesh, false);
        // And so is the point of a sweep whose model is on screen.
        const at = { ...FEA, point: 'yaw=45' };
        assert.strictEqual(saveRequest(at, { type: 'frd', verb: 'export', label: 'frd' }).params.point, 'yaw=45');
        assert.ok(!('point' in saveRequest(FEA, { type: 'png', verb: 'render', label: 'PNG' }).params));
        assert.ok(!('remesh' in saveRequest(FEA, { type: 'png', verb: 'render', label: 'PNG' }).params));

        const shown = recordShown({ field: 'von_mises', step: 3, range: '0:250', deformation: 20 });
        assert.deepStrictEqual(shown, { field: 'von_mises', step: 3, range: '0:250', deformation: 20 });
        const render = saveRequest({ ...FEA, shown }, { type: 'png', verb: 'render', label: 'PNG' });
        assert.strictEqual(render.params.field, 'von_mises');
        assert.strictEqual(render.params.step, 3);
        const exported = saveRequest({ ...FEA, shown }, { type: 'frd', verb: 'export', label: 'frd' });
        assert.ok(!('field' in exported.params) && !('step' in exported.params));
    });

    test("a simulation's run is saved at the moment its time slider shows, as '--at' takes it", () => {
        const shown = recordShown({ viewportOrigin: [1, 0, 0], at: 2.5 });
        assert.deepStrictEqual(shown, { viewport_origin: [1, 0, 0], at: '2.5' });
        const picture = saveRequest({ ...RUN, shown }, { type: 'png', verb: 'render', label: 'PNG' });
        assert.strictEqual(picture.method, 'qual.sim.render');
        assert.strictEqual(picture.params.at, '2.5');
        assert.doesNotThrow(() => checkedSaveRequest(picture));
        // Not moved: no moment, and the sheet of the run.
        assert.ok(!('at' in recordShown({ viewportOrigin: [1, 0, 0] })));
    });

    test("the backend sends only the dialog's methods, and only the keys each takes (review T11)", () => {
        assert.deepStrictEqual([...SAVE_METHODS].sort(), [
            'cae.export',
            'cae.render',
            'design.export',
            'design.render',
            'output.formats',
            'qual.sim.export',
            'qual.sim.render',
            'render.inline',
        ]);
        assert.throws(
            () => checkedSaveRequest({ method: 'render.objects', params: {} }),
            /does not ask 'render.objects'/,
        );
        assert.throws(() => checkedSaveRequest({ method: 'package.add', params: {} }), /does not ask/);
        assert.throws(() => checkedSaveRequest({ params: {} }), /does not ask/);
        // Whatever spelling names a place on the daemon's machine, and anything
        // else the method is not sent by the dialog: an allow-list, not a deny-list.
        for (const [method, key] of [
            ['design.export', 'output_dir'],
            ['design.export', 'outputDir'],
            ['design.render', 'O'],
            ['design.render', 'prefix'],
            ['cae.export', 'append'],
            ['cae.export', 'path'],
            ['qual.sim.export', 'materialize'],
            ['cae.render', 'options'],
            ['render.inline', 'output'],
        ]) {
            assert.throws(
                () => checkedSaveRequest({ method, params: { format: 'png', [key]: '/tmp' } }),
                new RegExp(`sends '${method.replace('.', '\\.')}' no '${key}'`),
                `${method} ${key}`,
            );
        }
        // An object of parameters, not a string spread into one.
        assert.throws(() => checkedSaveRequest({ method: 'design.render', params: 'str' }), /an object of parameters/);
        assert.throws(() => checkedSaveRequest({ method: 'design.render', params: ['a'] }), /an object of parameters/);
        // A design's always comes back as bytes, whoever forgot to ask, or asked otherwise.
        assert.deepStrictEqual(checkedSaveRequest({ method: 'design.render', params: { format: 'png' } }), {
            method: 'design.render',
            params: { format: 'png', inline: true },
        });
        assert.deepStrictEqual(
            checkedSaveRequest({ method: 'design.export', params: { format: 'step', inline: false } }).params.inline,
            true,
        );
        assert.deepStrictEqual(checkedSaveRequest({ method: 'output.formats' }), {
            method: 'output.formats',
            params: {},
        });
        // Every request the dialog itself composes passes the list.
        for (const [target, choice] of [
            [
                { ...BRACKET, shown: designShown({ viewportOrigin: [1, 0, 0], style: 'shaded', size: '640x480' }) },
                'png',
            ],
            [BRACKET, 'step'],
            [BRACKET, '//own/impl:svg'],
            [{ ...FEA, shown: recordShown({ viewportOrigin: [1, 0, 0], section: { z: [0, 1] } }) }, 'png'],
            [{ ...FEA, remesh: false, shown: recordShown({ field: 'von_mises', step: 3, range: '0:1' }) }, 'png'],
            [{ ...FEA, remesh: '//pub/feature/remesh/quadwild-bimdf:quadmesh' }, 'frd'],
            [{ ...FEA, point: 'yaw=45' }, 'png'],
            [{ ...RUN, shown: recordShown({ viewportOrigin: [1, 0, 0] }) }, 'mp4'],
            [RUN, 'mcap'],
        ] as [SaveTarget, string][]) {
            const asked = saveRequest(target, chosenFormat(target.subject, choice, ENTRIES)!);
            assert.doesNotThrow(() => checkedSaveRequest(asked), JSON.stringify(asked));
            assert.doesNotThrow(() => checkedSaveRequest({ method: 'output.formats', params: formatsRequest(target) }));
        }
    });
});

suite('"Save to ...": the files the answer holds', () => {
    const PNG = { type: 'png', verb: 'render', label: 'PNG' };

    test("a design's is its one file, by its name", () => {
        const produced = producedOf(
            'design',
            { object: '//p:bracket', filename: 'bracket.png', content: bytes('picture') },
            PNG,
        );
        assert.strictEqual(produced.single, true);
        assert.deepStrictEqual(
            produced.files.map((f) => f.name),
            ['bracket.png'],
        );
        // The same bytes as base64, from a daemon that writes no attachments.
        const old = producedOf(
            'design',
            { filename: 'bracket.png', content: Buffer.from('picture').toString('base64') },
            PNG,
        );
        assert.strictEqual(new TextDecoder().decode(old.files[0].data), 'picture');
        assert.throws(() => producedOf('design', { filename: '..', content: bytes('x') }, PNG), /'\.\.' part/);
        // One file of a design is one part: a '/' is refused before what is in it.
        assert.throws(
            () => producedOf('design', { filename: '../bracket.png', content: bytes('x') }, PNG),
            /holds a '\/'/,
        );
        assert.throws(() => producedOf('design', { filename: 'a/b.png', content: bytes('x') }, PNG), /holds a '\/'/);
    });

    test("a record's are written as `pc cae export` writes them", () => {
        const produced = producedOf(
            'cae',
            {
                extension: 'inp',
                exports: [
                    { stem: 'bracket.fea.loaded', whole: false, files: [{ name: 'job.inp', content: bytes('a') }] },
                    {
                        stem: 'bracket.fea.hot',
                        whole: true,
                        files: [
                            { name: 'job.inp', content: bytes('b') },
                            { name: 'mesh/part.msh', content: bytes('c') },
                        ],
                    },
                ],
                failed: ['bracket.fea.cold'],
                errors: ['bracket.fea.cold: the run kept no inp'],
            },
            { type: 'inp', verb: 'export', label: 'inp' },
        );
        assert.strictEqual(produced.single, false);
        assert.deepStrictEqual(
            produced.files.map((f) => f.name),
            ['bracket.fea.loaded.inp', 'bracket.fea.hot.inp/job.inp', 'bracket.fea.hot.inp/mesh/part.msh'],
        );
        assert.deepStrictEqual(produced.failed, ['bracket.fea.cold']);
        assert.deepStrictEqual(produced.errors, ['bracket.fea.cold: the run kept no inp']);
    });

    test('an answer naming two files one file system takes for one is refused by name (review T10)', () => {
        const INP = { type: 'inp', verb: 'export', label: 'inp' };
        const runs = (...files: string[]) => ({
            exports: [{ stem: 's', whole: true, files: files.map((name) => ({ name, content: bytes('x') })) }],
        });
        assert.throws(() => producedOf('cae', runs('job.inp', 'job.inp'), INP), /names 's\.inp\/job\.inp' twice/);
        assert.throws(
            () => producedOf('cae', runs('job.inp', 'Job.inp'), INP),
            /one file where case is not told apart/,
        );
        assert.throws(
            () =>
                producedOf(
                    'design',
                    {
                        filename: 'cube.json',
                        content: bytes('{}'),
                        beside: [{ name: 'CUBE.JSON', content: bytes('x') }],
                    },
                    INP,
                ),
            /cannot be written: it names 'cube\.json' and 'CUBE\.JSON'/,
        );
        // A type the daemon names is a type, or nothing is composed from it.
        assert.throws(
            () => producedOf('cae', { extension: '../x', exports: [] }, INP),
            /named the type of the files '\.\.\/x'/,
        );
    });

    test('a name that could lead anywhere else is refused before anything is written', () => {
        const answer = (stem: unknown, name: unknown, whole = false) => ({
            exports: [{ stem, whole, files: [{ name, content: bytes('x') }] }],
        });
        const INP = { type: 'inp', verb: 'export', label: 'inp' };
        assert.throws(() => producedOf('cae', answer('../up', 'job.inp'), INP), /named a run '\.\.\/up'/);
        assert.throws(() => producedOf('cae', answer('s', '/etc/passwd', true), INP), /absolute/);
        assert.throws(() => producedOf('cae', answer('s', 'a/../../b', true), INP), /'\.\.' part/);
        assert.throws(() => producedOf('cae', answer('s', 'nul.inp'), INP), /device on Windows/);
        assert.throws(() => producedOf('cae', answer('s', 'two\nlines'), INP), /U\+000A/);
        // One file of a run is one part; a directory's may be several.
        assert.throws(() => producedOf('cae', answer('s', 'a/b.inp'), INP), /holds a '\/'/);
        assert.doesNotThrow(() => producedOf('cae', answer('s', 'a/b.inp', true), INP));
    });
});

suite('"Save to ...": every state is said', () => {
    test('nothing to save yet is said, and nothing is asked', async () => {
        const { ui, seen } = fakeUi();
        const { send, sent } = fakeDaemon({});
        const written = await saveTo({ ...FEA, nothingYet: "Nothing to save yet: analyse 'loaded' first." }, ui, send);
        assert.strictEqual(written, undefined);
        assert.deepStrictEqual(sent, []);
        assert.deepStrictEqual(seen.picked, []);
        assert.deepStrictEqual(seen.said, [{ level: 'info', text: "Nothing to save yet: analyse 'loaded' first." }]);
    });

    test('the list is of what is saved, and closing it saves nothing and says nothing', async () => {
        const { ui, seen } = fakeUi({ pick: () => undefined });
        const { send, sent } = fakeDaemon({});
        assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
        assert.deepStrictEqual(sent, [{ method: 'output.formats', params: formatsRequest(BRACKET) }]);
        assert.deepStrictEqual(seen.picked, [{ subject: 'design', title: 'Save //p:bracket to ...', preferred: [] }]);
        assert.deepStrictEqual(seen.said, []);
    });

    test("a list that could not be read is said, in the daemon's words", async () => {
        const { ui, seen } = fakeUi({ pick: () => ({ type: 'png', verb: 'render', label: 'PNG' }) });
        const { send } = fakeDaemon({}, new Error('No package //p is in this workspace.'));
        assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
        assert.deepStrictEqual(seen.said, [
            {
                level: 'error',
                text: 'No package //p is in this workspace.',
                title: 'The file types of //p:bracket could not be listed',
            },
        ]);
    });

    test("a type that cannot be written is said with the daemon's sentence", async () => {
        const { ui, seen } = fakeUi({ pick: pickType('//mine/draw:dwg') });
        const refusal = "'//mine/draw' declares no file type 'dwg': it renders pdf and svg";
        const { send, sent } = fakeDaemon(new Error(refusal));
        assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
        // A type typed in that names none listed: either verb, the daemon's call.
        assert.strictEqual(sent[1].method, 'render.inline');
        assert.strictEqual(sent[1].params.format, '//mine/draw:dwg');
        assert.deepStrictEqual(seen.progress, ['Saving //p:bracket as //mine/draw:dwg']);
        assert.deepStrictEqual(seen.said, [
            { level: 'error', text: refusal, title: '//p:bracket was not saved as //mine/draw:dwg' },
        ]);
        assert.deepStrictEqual(seen.files, []);
    });

    test('saving can be stopped, and nothing is written then', async () => {
        const { ui, seen } = fakeUi({ pick: pickType('png'), cancel: true });
        const { send } = fakeDaemon({ filename: 'bracket.png', content: bytes('picture') });
        assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
        assert.deepStrictEqual(seen.files, []);
        assert.deepStrictEqual(seen.written, []);
        assert.deepStrictEqual(seen.said, [
            { level: 'info', text: 'Saving //p:bracket as PNG (//builtin/render) was stopped; nothing was written.' },
        ]);
    });

    test('one file is saved where the save dialog says', async () => {
        const { ui, seen } = fakeUi({ pick: pickType('png'), file: vscode.Uri.file('/mine/look.png') });
        const { send, sent } = fakeDaemon({ filename: 'bracket.png', content: bytes('picture') });
        const written = await saveTo(BRACKET, ui, send);
        assert.deepStrictEqual(sent[1].params.inline, true);
        assert.deepStrictEqual(seen.files, [{ name: 'bracket.png', extension: 'png' }]);
        assert.deepStrictEqual(seen.written, [{ path: '/mine/look.png', text: 'picture' }]);
        assert.deepStrictEqual(written, [vscode.Uri.file('/mine/look.png').fsPath]);
        assert.deepStrictEqual(seen.said, [
            { level: 'info', text: `Saved ${vscode.Uri.file('/mine/look.png').fsPath}` },
        ]);
    });

    test('closing the save dialog writes nothing, and says the file made was not saved (review T15)', async () => {
        const { ui, seen } = fakeUi({ pick: pickType('png'), file: undefined });
        const { send } = fakeDaemon({ filename: 'bracket.png', content: bytes('picture') });
        assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
        assert.deepStrictEqual(seen.written, []);
        assert.deepStrictEqual(seen.said, [
            { level: 'info', text: '//p:bracket was not saved: no place was chosen for bracket.png.' },
        ]);
        const folder = fakeUi({ pick: () => ({ type: 'case', verb: 'export', label: 'case' }), folder: undefined });
        const several = fakeDaemon({
            exports: [
                {
                    stem: 's',
                    whole: true,
                    files: [
                        { name: 'a', content: bytes('a') },
                        { name: 'b', content: bytes('b') },
                    ],
                },
            ],
        });
        assert.strictEqual(await saveTo(FEA, folder.ui, several.send), undefined);
        assert.match(folder.seen.said[0].text, /was not saved: no folder was chosen for its 2 files\.$/);
    });

    test('stopped while the daemon works, which rejects the request as the real backend does, is a stop (review T3)', async () => {
        const { ui, seen } = fakeUi({ pick: pickType('png'), cancel: true });
        const send: SaveSend = async (method, _params, token) => {
            if (method === 'output.formats') {
                return { formats: ENTRIES };
            }
            if (token?.isCancellationRequested) {
                throw Object.assign(new Error('Request cancelled'), { code: -32800 });
            }
            return { filename: 'bracket.png', content: bytes('picture') };
        };
        assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
        assert.deepStrictEqual(seen.written, []);
        assert.deepStrictEqual(seen.said, [
            { level: 'info', text: 'Saving //p:bracket as PNG (//builtin/render) was stopped; nothing was written.' },
        ]);
        // A rejection that is a cancellation, whatever the token says, is one too.
        const other = fakeUi({ pick: pickType('png') });
        const rejecting: SaveSend = async (method) => {
            if (method === 'output.formats') {
                return { formats: ENTRIES };
            }
            throw Object.assign(new Error('Request cancelled'), { code: -32800 });
        };
        await saveTo(BRACKET, other.ui, rejecting);
        assert.match(other.seen.said[0].text, /was stopped; nothing was written\.$/);
        assert.strictEqual(other.seen.said[0].level, 'info');
    });

    test('a type that writes files beside its own is saved whole, under a folder (review T1)', async () => {
        for (const [type, answer, names] of [
            [
                'gltf',
                { filename: 'cube.json', content: bytes('{}'), beside: [{ name: 'cube.bin', content: bytes('b') }] },
                ['cube.json', 'cube.bin'],
            ],
            [
                'urdf',
                {
                    filename: 'cube.urdf',
                    content: bytes('<robot/>'),
                    beside: [{ name: 'cube_meshes/cube.stl', content: bytes('solid') }],
                },
                ['cube.urdf', 'cube_meshes/cube.stl'],
            ],
            [
                '//pub/feature/simulate/mujoco:mjcf',
                {
                    filename: 'cube.xml',
                    content: bytes('<mujoco/>'),
                    beside: [
                        { name: 'meshes/cube.stl', content: bytes('solid') },
                        { name: 'cube.names.json', content: bytes('{}') },
                    ],
                },
                ['cube.xml', 'meshes/cube.stl', 'cube.names.json'],
            ],
        ] as [string, unknown, string[]][]) {
            const { ui, seen } = fakeUi({ pick: pickType(type) });
            const { send } = fakeDaemon(answer);
            const written = await saveTo(BRACKET, ui, send);
            assert.deepStrictEqual(seen.files, [], type);
            assert.deepStrictEqual(seen.folders, [names.length], type);
            assert.deepStrictEqual(
                seen.written.map((w) => w.path),
                names.map((name) => `/saved/${name}`),
                type,
            );
            assert.strictEqual(written?.length, names.length, type);
            assert.deepStrictEqual(seen.said, [
                { level: 'info', text: `Saved ${names.length} files under ${vscode.Uri.file('/saved').fsPath}` },
            ]);
        }
    });

    test('files already in the folder are not replaced until asked once, and a no writes nothing (review T10)', async () => {
        const answer = {
            exports: [
                {
                    stem: 's',
                    whole: true,
                    files: [
                        { name: 'a', content: bytes('a') },
                        { name: 'b', content: bytes('b') },
                    ],
                },
            ],
        };
        const declined = fakeUi({
            pick: () => ({ type: 'case', verb: 'export', label: 'case' }),
            existing: ['/saved/s.case/b'],
            confirm: false,
        });
        assert.strictEqual(await saveTo(RUN, declined.ui, fakeDaemon(answer).send), undefined);
        assert.deepStrictEqual(declined.seen.asked, [
            { text: '1 of the 2 files are there already: s.case/b. Replace them?', action: 'Replace' },
        ]);
        assert.deepStrictEqual(declined.seen.written, []);
        assert.match(declined.seen.said[0].text, /was not saved: nothing under .* was replaced\.$/);

        const accepted = fakeUi({
            pick: () => ({ type: 'case', verb: 'export', label: 'case' }),
            existing: ['/saved/s.case/b'],
            confirm: true,
        });
        assert.strictEqual((await saveTo(RUN, accepted.ui, fakeDaemon(answer).send))?.length, 2);
        assert.strictEqual(accepted.seen.asked.length, 1);
        // Nothing there: nothing asked.
        const fresh = fakeUi({ pick: () => ({ type: 'case', verb: 'export', label: 'case' }) });
        await saveTo(RUN, fresh.ui, fakeDaemon(answer).send);
        assert.deepStrictEqual(fresh.seen.asked, []);
    });

    test('instructions refused as not manufacturable can be saved all the same, asked (review T15)', async () => {
        const refusal =
            "Assembly //p:frame is not manufacturable: 'bolt' cannot be bought or made. Pass " +
            "'--ignore-manufacturability' to write the instructions anyway";
        const pdf = { type: 'pdf', verb: 'render', label: 'Assembly instructions, PDF (PartCAD)' };
        const frame: SaveTarget = { ...BRACKET, object: 'frame', kind: 'assembly' };
        const asking = (confirm: boolean) => {
            const sent: Record<string, unknown>[] = [];
            const send: SaveSend = async (method, params) => {
                if (method === 'output.formats') {
                    return { formats: [] };
                }
                sent.push(params);
                if (!params.ignore_manufacturability) {
                    throw new Error(refusal);
                }
                return { filename: 'frame.pdf', content: bytes('%PDF') };
            };
            return { send, sent, ...fakeUi({ pick: () => pdf, confirm }) };
        };
        const no = asking(false);
        assert.strictEqual(await saveTo(frame, no.ui, no.send), undefined);
        assert.strictEqual(no.sent.length, 1);
        assert.strictEqual(no.seen.asked[0].action, 'Save it all the same');
        assert.deepStrictEqual(no.seen.said, [
            { level: 'info', text: '//p:frame was not saved as Assembly instructions, PDF (PartCAD).' },
        ]);
        const yes = asking(true);
        assert.strictEqual((await saveTo(frame, yes.ui, yes.send))?.length, 1);
        assert.deepStrictEqual(
            yes.sent.map((params) => params.ignore_manufacturability),
            [undefined, true],
        );
    });

    test('several files go under the folder chosen, and a run that made none is said', async () => {
        const { ui, seen } = fakeUi({ pick: () => ({ type: 'case', verb: 'export', label: 'case' }) });
        const { send, sent } = fakeDaemon({
            extension: 'case',
            exports: [
                {
                    stem: 'bracket.cfd.flow',
                    whole: true,
                    files: [
                        { name: 'system/controlDict', content: bytes('dict') },
                        { name: '0/U', content: bytes('u') },
                    ],
                },
            ],
            failed: ['bracket.cfd.still'],
            errors: ['bracket.cfd.still: the solver stopped'],
        });
        const target: SaveTarget = { ...FEA, analysis: 'cfd', scenario: undefined };
        const written = await saveTo(target, ui, send);
        assert.strictEqual(sent[1].method, 'cae.export');
        assert.deepStrictEqual(seen.files, []);
        assert.deepStrictEqual(seen.folders, [2]);
        assert.deepStrictEqual(seen.written, [
            { path: '/saved/bracket.cfd.flow.case/system/controlDict', text: 'dict' },
            { path: '/saved/bracket.cfd.flow.case/0/U', text: 'u' },
        ]);
        assert.strictEqual(written?.length, 2);
        assert.strictEqual(seen.said[0].level, 'info');
        assert.match(seen.said[0].text, /^Saved 2 files under /);
        assert.deepStrictEqual(seen.said[1], {
            level: 'warning',
            text: 'bracket.cfd.still\nbracket.cfd.still: the solver stopped',
            title: '1 of the runs of the CFD of //p:bracket made no case',
        });
    });

    test('an answer with no file says why', async () => {
        const { ui, seen } = fakeUi({ pick: () => ({ type: 'frd', verb: 'export', label: 'frd' }) });
        const { send } = fakeDaemon({ exports: [], failed: ['bracket.fea.loaded'], errors: ['the run kept no frd'] });
        assert.strictEqual(await saveTo(FEA, ui, send), undefined);
        assert.deepStrictEqual(seen.said, [
            { level: 'error', text: 'the run kept no frd', title: 'the FEA of //p:bracket was not saved as frd' },
        ]);
    });

    test('a name the daemon should not have sent is said, and nothing is written', async () => {
        const { ui, seen } = fakeUi({ pick: () => ({ type: 'inp', verb: 'export', label: 'inp' }) });
        const { send } = fakeDaemon({ exports: [{ stem: '..', files: [{ name: 'job.inp', content: bytes('x') }] }] });
        assert.strictEqual(await saveTo(FEA, ui, send), undefined);
        assert.deepStrictEqual(seen.folders, []);
        assert.strictEqual(seen.said.length, 1);
        assert.match(seen.said[0].text, /^The daemon named a run '\.\.': it has a '\.\.' part\.$/);
    });

    test('a write that fails part of the way says what was saved', async () => {
        const { ui, seen } = fakeUi({ pick: () => ({ type: 'case', verb: 'export', label: 'case' }), failWrite: 1 });
        const { send } = fakeDaemon({
            exports: [
                {
                    stem: 's',
                    whole: true,
                    files: [
                        { name: 'a', content: bytes('a') },
                        { name: 'b', content: bytes('b') },
                    ],
                },
            ],
        });
        const written = await saveTo({ ...RUN }, ui, send);
        assert.strictEqual(written?.length, 1);
        assert.strictEqual(seen.said.length, 1);
        assert.strictEqual(seen.said[0].level, 'error');
        assert.strictEqual(seen.said[0].title, 'Only part of the simulation of //p:arm was saved');
        assert.match(seen.said[0].text, /EACCES/);
    });

    test('what the type said of the file is said once it is saved, as the Draft tab says it (the review of T, U7)', async () => {
        const { ui, seen } = fakeUi({
            pick: pickType('//builtin/draft:pdf'),
            file: vscode.Uri.file('/mine/sheet.pdf'),
        });
        const { send } = fakeDaemon({
            filename: 'bracket.drawing.pdf',
            content: bytes('%PDF'),
            warnings: ['2 sizes of hole are not dimensioned: 3.2 mm, 6.5 mm'],
        });
        await saveTo(BRACKET, ui, send);
        assert.deepStrictEqual(seen.said, [
            { level: 'info', text: `Saved ${vscode.Uri.file('/mine/sheet.pdf').fsPath}` },
            {
                level: 'warning',
                text: '2 sizes of hole are not dimensioned: 3.2 mm, 6.5 mm',
                title: 'Drawing, PDF (//builtin/draft) said of //p:bracket',
            },
        ]);
    });

    test("what a run's type said is said once it is saved, as a design's is (review V3 of stage 9)", async () => {
        const { ui, seen } = fakeUi({
            pick: () => ({ type: 'meshseq', verb: 'render', label: 'Mesh sequence (//p)' }),
            file: vscode.Uri.file('/mine/arm.json'),
        });
        const said = "//p:arm: the simulation 'drop': 11 frames were handed over";
        const { send } = fakeDaemon({
            exports: [{ stem: 'arm.drop', whole: false, files: [{ name: 'render.json', content: bytes('{}') }] }],
            warnings: [said],
        });
        await saveTo(RUN, ui, send);
        assert.deepStrictEqual(
            seen.said.filter((one) => one.level === 'warning'),
            [{ level: 'warning', text: said, title: 'Mesh sequence (//p) said of the simulation of //p:arm' }],
        );
    });

    test('a file named beside another and not sent is refused, not written empty and counted (the review of T, U7)', async () => {
        for (const answer of [
            { filename: 'cube.json', content: bytes('{}'), beside: [{ name: 'cube.bin' }] },
            { filename: 'cube.json', content: bytes('{}'), beside: [{ name: 'cube.bin', content: null }] },
        ]) {
            const { ui, seen } = fakeUi({ pick: pickType('png') });
            const { send } = fakeDaemon(answer);
            assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
            assert.deepStrictEqual(seen.written, []);
            assert.deepStrictEqual(
                seen.said.map((one) => one.text),
                ["The daemon named a file beside 'cube.json' 'cube.bin' and sent nothing of it."],
            );
        }
        const { ui, seen } = fakeUi({ pick: () => ({ type: 'inp', verb: 'export', label: 'inp' }) });
        const { send } = fakeDaemon({ exports: [{ stem: 'bracket.fea.loaded', files: [{ name: 'job.inp' }] }] });
        assert.strictEqual(await saveTo(FEA, ui, send), undefined);
        assert.deepStrictEqual(seen.written, []);
        assert.match(
            seen.said[0].text,
            /^The daemon named a file of 'bracket.fea.loaded' 'job.inp' and sent nothing of it\.$/,
        );
        // An empty file sent is a file, and is written.
        const empty = fakeUi({ pick: () => ({ type: 'inp', verb: 'export', label: 'inp' }) });
        const sentEmpty = fakeDaemon({
            exports: [{ stem: 'bracket.fea.loaded', files: [{ name: 'job.inp', content: bytes('') }] }],
        });
        assert.strictEqual((await saveTo(FEA, empty.ui, sentEmpty.send))?.length, 1);
    });
});
