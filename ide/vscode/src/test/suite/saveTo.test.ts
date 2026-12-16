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

import { checkedSaveRequest, SAVE_METHODS } from '../../common/backend';
import {
    chosenFormat,
    designShown,
    FormatChoice,
    FormatEntry,
    formatsRequest,
    labelOf,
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

const bytes = (text: string) => new TextEncoder().encode(text);

/** What the fake editor was asked and said, in order. */
interface Seen {
    picked: { subject: string; title: string }[];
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
}

function fakeUi(options: FakeUiOptions = {}): { ui: SaveUi; seen: Seen } {
    const seen: Seen = { picked: [], files: [], folders: [], progress: [], written: [], said: [] };
    const ui: SaveUi = {
        async pickFormat(subject, title, entries) {
            seen.picked.push({ subject, title });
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
            plugin: '//pub/sim/mujoco:sim',
        });
    });

    test("what is typed is taken as '-t' takes it", () => {
        // An entry, by its '-t' or by its label.
        assert.deepStrictEqual(chosenFormat('design', 'step', ENTRIES), {
            type: 'step',
            verb: 'export',
            label: 'STEP (//builtin/export)',
            extension: 'step',
        });
        assert.strictEqual(
            chosenFormat('design', 'Drawing, PDF (//builtin/draft)', ENTRIES)?.type,
            '//builtin/draft:pdf',
        );
        // '<package>:<type>' reaches a package that is not loaded: sent as typed,
        // with the verb of the type of that name the list has.
        assert.deepStrictEqual(chosenFormat('design', ' //pub/feature/render/draftwright:pdf ', ENTRIES), {
            type: '//pub/feature/render/draftwright:pdf',
            verb: 'render',
            label: '//pub/feature/render/draftwright:pdf',
            extension: 'pdf',
        });
        // Nothing like it listed: a design's is a picture, a record's what a run kept.
        assert.strictEqual(chosenFormat('design', '//mine/draw:dwg', [])?.verb, 'render');
        assert.strictEqual(chosenFormat('cae', 'frd', [])?.verb, 'export');
        assert.strictEqual(chosenFormat('simulation', 'mcap', [])?.verb, 'export');
        assert.strictEqual(chosenFormat('design', '   ', ENTRIES), undefined);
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
        assert.deepStrictEqual(video.params.viewport_origin, [1, 0, 0]);
        const kept = saveRequest({ ...RUN, kind: 'scene' }, { type: 'mcap', verb: 'export', label: 'mcap' });
        assert.strictEqual(kept.method, 'qual.sim.export');
        assert.strictEqual(kept.params.scene, true);
    });

    test("the backend sends only the dialog's methods, and nothing that names a place on the daemon's machine", () => {
        assert.deepStrictEqual([...SAVE_METHODS].sort(), [
            'cae.export',
            'cae.render',
            'design.export',
            'design.render',
            'output.formats',
            'qual.sim.export',
            'qual.sim.render',
        ]);
        assert.throws(
            () => checkedSaveRequest({ method: 'render.objects', params: {} }),
            /does not ask 'render.objects'/,
        );
        assert.throws(() => checkedSaveRequest({ method: 'package.add', params: {} }), /does not ask/);
        assert.throws(() => checkedSaveRequest({ params: {} }), /does not ask/);
        assert.throws(
            () => checkedSaveRequest({ method: 'design.export', params: { output_dir: '/tmp' } }),
            /sends no 'output_dir'/,
        );
        assert.throws(() => checkedSaveRequest({ method: 'cae.export', params: { path: '/x' } }), /sends no 'path'/);
        // A design's always comes back as bytes, whoever forgot to ask.
        assert.deepStrictEqual(checkedSaveRequest({ method: 'design.render', params: { format: 'png' } }), {
            method: 'design.render',
            params: { format: 'png', inline: true },
        });
        assert.deepStrictEqual(checkedSaveRequest({ method: 'output.formats' }), {
            method: 'output.formats',
            params: {},
        });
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
        assert.deepStrictEqual(seen.picked, [{ subject: 'design', title: 'Save //p:bracket to ...' }]);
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
        assert.strictEqual(sent[1].method, 'design.render');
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

    test('closing the save dialog writes nothing and says nothing', async () => {
        const { ui, seen } = fakeUi({ pick: pickType('png'), file: undefined });
        const { send } = fakeDaemon({ filename: 'bracket.png', content: bytes('picture') });
        assert.strictEqual(await saveTo(BRACKET, ui, send), undefined);
        assert.deepStrictEqual(seen.written, []);
        assert.deepStrictEqual(seen.said, []);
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
});
