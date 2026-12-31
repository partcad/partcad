//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// A show this window asked for and has moved on from is not drawn.
//
// A render cancelled past the last point the daemon could stop it at still
// shows what it built, after what replaced it. Over something the host shows
// itself - software, a package, a colour - nothing comes after, so the panel
// was left on the object the user had moved off. Every request that shows
// something carries a mark, the daemon puts it on the show, and the panel drops
// a mark of its own that is not the newest ('common/showMarks.ts').
//

import * as assert from 'assert';
import * as vscode from 'vscode';

import { SHOW_MARK_PARAM, ShowMarks, marked } from '../../common/showMarks';
import { Inspection } from '../../inspection';
import { PartcadViewer } from '../../viewer/PartcadViewer';
import { MSG_SHOW, ViewerMessage } from '../../viewer/protocol';

suite('Which of the shows this window asked for is still wanted', () => {
    test('what was asked for before the newest is stale, and the newest is not', () => {
        const marks = new ShowMarks('window');
        const first = marks.begin();
        assert.strictEqual(marks.stale(first), false);
        const second = marks.begin();
        assert.notStrictEqual(first, second);
        assert.strictEqual(marks.stale(first), true);
        assert.strictEqual(marks.stale(second), false);
        // The object on screen shown again - a section, "Extra details" - is
        // asked for under the mark it was shown in.
        assert.strictEqual(marks.current(), second);
    });

    test('a show nobody marked is never stale', () => {
        // 'pc ide view' in a terminal, a notebook, a daemon older than the key.
        const marks = new ShowMarks('window');
        marks.begin();
        for (const none of [undefined, null, '', 3, {}]) {
            assert.strictEqual(marks.stale(none), false);
        }
    });

    test("another window's mark is not this one's to judge", () => {
        // Two windows share the viewer port: a show of one's can reach the other.
        const here = new ShowMarks('here');
        const there = new ShowMarks('there');
        const theirs = there.begin();
        here.begin();
        here.begin();
        assert.strictEqual(here.stale(theirs), false);
        // Nor one that only begins like this window's.
        assert.strictEqual(new ShowMarks('win').stale(new ShowMarks('window').begin()), false);
        // Two windows do not come up with the same marks by themselves.
        assert.notStrictEqual(new ShowMarks().begin(), new ShowMarks().begin());
    });

    test('a request says its mark under the name the daemon reads, and only when it has one', () => {
        assert.strictEqual(SHOW_MARK_PARAM, 'showMark');
        assert.deepStrictEqual(marked({ package: '//pkg', name: 'arm' }, 'window/3'), {
            package: '//pkg',
            name: 'arm',
            showMark: 'window/3',
        });
        const asked = { package: '//pkg', name: 'arm' };
        assert.strictEqual(marked(asked, undefined), asked);
        assert.strictEqual(marked(asked, ''), asked);
    });
});

suite('The Digital Thread host, sent a show it has moved on from', () => {
    /** A host with no panel to open, which says what it would have posted. */
    function host(marks: ShowMarks) {
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname), undefined, marks);
        const posted: ViewerMessage[] = [];
        const inside = viewer as unknown as {
            create(): void;
            post(message: ViewerMessage): void;
            lastShow: ViewerMessage | undefined;
        };
        inside.create = () => undefined;
        inside.post = (message) => void posted.push(message);
        return { viewer, posted, inside };
    }

    const part = (name: string, extra: Partial<ViewerMessage> = {}): ViewerMessage => ({
        type: MSG_SHOW,
        name,
        kind: 'part',
        package: '//pkg',
        object: null,
        ...extra,
    });

    test('a render superseded by software does not take the panel back', () => {
        const marks = new ShowMarks('window');
        const { viewer, posted, inside } = host(marks);
        // A part is asked for, and is still being built when software is clicked.
        const rendering = marks.begin();
        viewer.showSoftware('//pkg', 'firmware');
        assert.deepStrictEqual(
            posted.map((message) => message.name),
            ['firmware'],
        );
        // The render could not be stopped any more, and shows what it built.
        viewer.handle(part('bracket', { mark: rendering }));
        assert.deepStrictEqual(
            posted.map((message) => message.name),
            ['firmware'],
        );
        assert.strictEqual(inside.lastShow?.name, 'firmware');
        viewer.dispose();
    });

    test('nor one superseded by a package, a colour or a newer render', () => {
        const marks = new ShowMarks('window');
        const { viewer, posted } = host(marks);
        const first = marks.begin();
        viewer.showPackage('//pkg');
        viewer.handle(part('bracket', { mark: first }));
        const second = marks.begin();
        viewer.showDeclaration('//pkg', 'red', 'color');
        viewer.handle(part('bracket', { mark: second }));
        // A newer inspection, whose render is the one that lands.
        const third = marks.begin();
        const fourth = marks.begin();
        viewer.handle(part('bracket', { mark: third }));
        viewer.handle(part('plate', { mark: fourth }));
        assert.deepStrictEqual(
            posted.map((message) => message.name),
            ['//pkg', 'red', 'plate'],
        );
        viewer.dispose();
    });

    test('the object on screen shown again is drawn: it carries the mark it was shown in', () => {
        const marks = new ShowMarks('window');
        const { viewer, posted } = host(marks);
        const mark = marks.begin();
        viewer.handle(part('bracket', { mark }));
        // Its section sliders, "Extra details", the CAM tab's drawing.
        viewer.handle(part('bracket', { mark: marks.current(), keepCamera: true }));
        assert.strictEqual(posted.length, 2);
        assert.strictEqual(posted[1].keepCamera, true);
        viewer.dispose();
    });

    test('a show nobody marked, and one of another window, are drawn as they come', () => {
        const marks = new ShowMarks('window');
        const { viewer, posted } = host(marks);
        marks.begin();
        viewer.showSoftware('//pkg', 'firmware');
        viewer.handle(part('from-a-terminal'));
        viewer.handle(part('from-another-window', { mark: new ShowMarks('other').begin() }));
        assert.deepStrictEqual(
            posted.map((message) => message.name),
            ['firmware', 'from-a-terminal', 'from-another-window'],
        );
        viewer.dispose();
    });

    test('"the same object again" is kept only for the object the panel shows', () => {
        // Whoever sends a show says so by what it showed last, which a show
        // dropped here, or one this host made since, has made another object.
        const marks = new ShowMarks('window');
        const { viewer, posted } = host(marks);
        const first = marks.begin();
        viewer.showSoftware('//pkg', 'firmware');
        viewer.handle(part('bracket', { mark: first }));
        // The bracket again: the daemon thinks it is on screen, and it is not.
        viewer.handle(part('bracket', { mark: marks.begin(), keepCamera: true }));
        assert.strictEqual(posted[posted.length - 1].name, 'bracket');
        assert.strictEqual(posted[posted.length - 1].keepCamera, false);
        // And now it is.
        viewer.handle(part('bracket', { mark: marks.current(), keepCamera: true }));
        assert.strictEqual(posted[posted.length - 1].keepCamera, true);
        // The same name in another package is another object.
        viewer.handle(part('bracket', { mark: marks.current(), keepCamera: true, package: '//other' }));
        assert.strictEqual(posted[posted.length - 1].keepCamera, false);
        viewer.dispose();
    });
});

suite('An inspection, asking for its render', () => {
    test('marks it, and a newer one makes that mark stale', async () => {
        const marks = new ShowMarks('window');
        const inspection = new Inspection(undefined, marks);
        const asked: { name: string; mark: unknown }[] = [];
        const commands = vscode.commands as { executeCommand: typeof vscode.commands.executeCommand };
        const execute = commands.executeCommand;
        commands.executeCommand = (async (_command: string, args: { name: string; mark: unknown }) => {
            asked.push({ name: args.name, mark: args.mark });
            return undefined;
        }) as unknown as typeof execute;
        try {
            const first = inspection.inspectPart(
                { name: 'bracket', pkg: '//demo', itemPath: '' },
                {},
                { keepEditor: true },
            );
            const second = inspection.inspectPart(
                { name: 'plate', pkg: '//demo', itemPath: '' },
                {},
                { keepEditor: true },
            );
            await new Promise((resolve) => setTimeout(resolve, 20));
            // One completion per render asked for, as the daemon reports them.
            inspection.showDone();
            inspection.showDone();
            await Promise.all([first, second]);
        } finally {
            commands.executeCommand = execute;
        }
        assert.deepStrictEqual(
            asked.map((one) => one.name),
            ['bracket', 'plate'],
        );
        assert.strictEqual(typeof asked[0].mark, 'string');
        assert.strictEqual(marks.stale(asked[0].mark), true);
        assert.strictEqual(marks.stale(asked[1].mark), false);
        assert.strictEqual(asked[1].mark, marks.current());
    });
});
