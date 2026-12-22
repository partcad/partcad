//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Qualification tabs drawn from 'qual.report' - Basic, Topology and Other:
// every test of the tab's subtype, with a mark, and the one selected - what it
// found, where it is (a topology finding), what its tool reported (an 'other'
// one), what it is.
//
// The verdicts and the text are the daemon's ('partcad.qual.report' and
// 'partcad.qual.catalog'). What is pinned here is that this side draws them as
// they are - a check still running is neither passed nor failed, one that does
// not apply says so - opens on the check worth reading, hands an artifact to
// whoever shows objects with what to single out in it, and draws a report as a
// table. And that the host asks the daemon what the tab asked, for its subtype.
//

import * as assert from 'assert';
import * as vscode from 'vscode';

import { TestArtifact, TestData, TestResult } from '../../webview/messages';
import { FindingCard } from '../../webview/finding';
import {
    TestView,
    columnsOf,
    commandOf,
    defaultSelection,
    findingOf,
    focusOf,
    inline,
    markOf,
    overlaid,
    severityOf,
    summaryOf,
    unknownOf,
} from '../../webview/test';
import { PartcadViewer } from '../../viewer/PartcadViewer';

/** Just enough of an element for 'dom.ts' and the Qualification tabs. */
class FakeElement {
    public readonly children: (FakeElement | string)[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public hidden = false;
    public disabled = false;
    public tabIndex = -1;
    public readonly attributes: Record<string, string> = {};
    public readonly listeners: Record<string, ((event: unknown) => void)[]> = {};
    public readonly classList = {
        add: (...names: string[]) => names.forEach((name) => this.toggleClass(name, true)),
        toggle: (name: string, on: boolean) => this.toggleClass(name, on),
        contains: (name: string) => this.className.split(' ').includes(name),
    };

    constructor(public readonly tagName: string) {}

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public append(...children: (FakeElement | string)[]): void {
        this.children.push(...children);
    }

    public replaceChildren(): void {
        this.children.length = 0;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public addEventListener(type: string, listener: (event: unknown) => void): void {
        (this.listeners[type] ??= []).push(listener);
    }

    public click(): void {
        (this.listeners.click ?? []).forEach((listener) => listener({}));
    }

    public focus(): void {}

    /** Everything this element says, its children's text included. */
    public get text(): string {
        return (
            this.textContent + this.children.map((child) => (typeof child === 'string' ? child : child.text)).join('')
        );
    }

    private toggleClass(name: string, on: boolean): void {
        const classes = new Set(this.className.split(' ').filter((existing) => existing.length > 0));
        if (on) {
            classes.add(name);
        } else {
            classes.delete(name);
        }
        this.className = Array.from(classes).join(' ');
    }
}

/** Every element under 'root' whose class list holds 'className', in the order drawn. */
function find(root: FakeElement, className: string): FakeElement[] {
    const found: FakeElement[] = [];
    const walk = (node: FakeElement | string) => {
        if (typeof node === 'string') {
            return;
        }
        if (node.className.split(' ').includes(className)) {
            found.push(node);
        }
        node.children.forEach(walk);
    };
    walk(root);
    return found;
}

function result(name: string, status: TestResult['status'], extra: Partial<TestResult> = {}): TestResult {
    return {
        name,
        status,
        findings: [],
        artifacts: [],
        doc: {
            title: `The ${name} check`,
            applies: 'parts',
            blocks: [
                { type: 'paragraph', text: `What \`${name}\` asks.` },
                { type: 'heading', text: 'When it fails' },
                { type: 'list', items: ['Move it.'] },
            ],
        },
        ...extra,
    };
}

const OVERLAP: TestArtifact = {
    kind: 'assembly',
    package: '//pkg',
    name: 'gearbox/interference/a+b',
    title: "'a' and 'b'",
    desc: 'Where they overlap',
    focus: 'interference',
};

const SAVED = { package: '//pkg', file: 'partcad-qual.yaml', details: false };

/** The list as the tab opens with it: one verdict from the receipt, one test that changed since. */
function opened(details = false): TestData {
    return {
        object: '//pkg:gearbox',
        kind: 'assembly',
        verified: false,
        tests: [
            result('cad', null),
            result('shell', 'not-applicable', { findings: [{ level: 'info', text: 'an assembly is checked...' }] }),
            result('interference', 'failed', {
                saved: { ...SAVED, details },
                findings: details ? [{ level: 'error', text: "'a' and 'b' share 5.000 mm^3" }] : [],
            }),
        ],
    };
}

function data(running = false): TestData {
    return {
        object: '//pkg:gearbox',
        kind: 'assembly',
        verified: !running,
        tests: [
            result('cad', running ? null : 'passed'),
            result('shell', 'not-applicable', { findings: [{ level: 'info', text: 'an assembly is checked...' }] }),
            result('interference', running ? null : 'failed', {
                findings: running ? [] : [{ level: 'error', text: "'a' and 'b' share 5.000 mm^3" }],
                artifacts: running ? [] : [OVERLAP],
            }),
        ],
    };
}

suite('The Qualification tabs', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a check is marked by its verdict, and neither passed nor failed while it runs', () => {
        assert.strictEqual(markOf(result('cad', 'failed'), false), 'failed');
        assert.strictEqual(markOf(result('cad', 'not-applicable'), true), 'not-applicable');
        assert.strictEqual(markOf(result('cad', null), true), 'pending');
        assert.strictEqual(markOf(result('cad', null), false), 'unknown');
    });

    test('the list says what came out, or how much is still running', () => {
        assert.strictEqual(summaryOf(data(), false), '1 failed, 1 passed, 1 not applicable');
        assert.strictEqual(summaryOf(data(true), true), 'Running 2 of 3 checks…');
    });

    test('it opens on the first failure, or else the first check that applies', () => {
        assert.strictEqual(defaultSelection(data().tests), 'interference');
        assert.strictEqual(defaultSelection([result('shell', 'not-applicable'), result('cad', 'passed')]), 'cad');
        assert.strictEqual(defaultSelection([]), undefined);
    });

    test('code in the text of a check is drawn as code', () => {
        const nodes = inline('Set `minVolume` lower.');
        assert.strictEqual(nodes[0], 'Set ');
        assert.strictEqual((nodes[1] as unknown as FakeElement).tagName, 'code');
        assert.strictEqual((nodes[1] as unknown as FakeElement).textContent, 'minVolume');
        assert.strictEqual(nodes[2], ' lower.');
    });

    test('every check is listed, the failure is opened, and where it is is offered', () => {
        const shown: TestArtifact[] = [];
        const of: string[] = [];
        const root = new FakeElement('div');
        const view = new TestView(
            root as unknown as HTMLElement,
            {
                onRun: () => {},
                onShow: (a, r) => {
                    shown.push(a);
                    of.push(r.name);
                },
            },
            { subtype: 'topology' },
        );

        view.show(data(), false);

        const rows = find(root, 'test-row');
        assert.deepStrictEqual(
            rows.map((row) => row.className),
            ['test-row passed', 'test-row not-applicable', 'test-row failed selected'],
        );
        assert.strictEqual(view.selected, 'interference');
        const page = find(root, 'test-page')[0];
        assert.ok(page.text.includes("'a' and 'b' share 5.000 mm^3"));
        assert.ok(page.text.includes('pc qual test --topology -f interference'));
        assert.ok(page.text.includes('When it fails'));
        assert.ok(page.text.includes('Where it is'));

        const button = find(root, 'test-artifact')[0].children.find(
            (child) => typeof child !== 'string' && child.tagName === 'button',
        ) as FakeElement;
        assert.strictEqual(button.textContent, 'Show');
        button.click();
        assert.deepStrictEqual(shown, [OVERLAP]);
        // With the check that left it, whose words go on being shown with it.
        assert.deepStrictEqual(of, ['interference']);
    });

    test('a finding shown in 3D keeps what the check said, where its pieces are, and the way back', () => {
        const check = result('interference', 'failed', {
            findings: [{ level: 'error', text: "'a' and 'b' share 5.000 mm^3" }],
        });
        const artifact: TestArtifact = {
            ...OVERLAP,
            features: [
                { at: [1, 2, 3], label: 'volume 1: 5.000 mm^3' },
                { at: [1, Number.NaN, 3], label: 'nowhere' },
            ],
        };
        const subject = { package: '//pkg', name: 'gearbox', kind: 'assembly' };
        const finding = findingOf(artifact, check, 'topology', subject);
        assert.ok(finding !== undefined);
        assert.strictEqual(finding.title, 'The interference check');
        assert.strictEqual(finding.check, 'interference');
        assert.strictEqual(finding.status, 'failed');
        assert.deepStrictEqual(finding.findings, check.findings);
        assert.deepStrictEqual(finding.features, [{ at: [1, 2, 3], label: 'volume 1: 5.000 mm^3' }]);
        assert.deepStrictEqual(finding.subject, subject);
        assert.strictEqual(findingOf({ ...OVERLAP, focus: undefined }, check, 'topology', subject), undefined);

        const host = new FakeElement('div');
        const backs: string[] = [];
        let closed = 0;
        const card = new FindingCard(host as unknown as HTMLElement, {
            onClose: () => (closed += 1),
            onBack: (shown) => backs.push(shown.check),
        });
        const root = find(host, 'finding-card')[0];
        assert.strictEqual(root.hidden, true);

        card.show(finding);
        assert.strictEqual(root.hidden, false);
        // The words the Topology tab said, said over the view.
        assert.ok(root.text.includes("'a' and 'b' share 5.000 mm^3"));
        assert.ok(root.text.includes('The interference check'));
        assert.ok(root.text.includes('pc qual test --topology -f interference'));
        assert.ok(root.text.includes('Where they overlap'));
        assert.strictEqual(find(root, 'finding-mark')[0].className, 'finding-mark failed');

        // Folded to its title, and back.
        const body = find(root, 'finding-body')[0];
        find(root, 'finding-fold')[0].click();
        assert.strictEqual(body.hidden, true);
        find(root, 'finding-fold')[0].click();
        assert.strictEqual(body.hidden, false);

        find(root, 'finding-back')[0].click();
        assert.deepStrictEqual(backs, ['interference']);
        find(root, 'finding-close')[0].click();
        assert.strictEqual(closed, 1);
        card.hide();
        assert.strictEqual(root.hidden, true);
        assert.strictEqual(card.finding, undefined);
    });

    test('"Back" opens the check the finding was of, once the object it is on is listed again', () => {
        const root = new FakeElement('div');
        const view = new TestView(
            root as unknown as HTMLElement,
            { onRun: () => {}, onShow: () => {} },
            { subtype: 'topology' },
        );
        view.prefer('cad');
        // The show of the object comes first, and takes every choice back - but not this one.
        view.setBusy('Select this tab to run the tests.');
        view.show(data(), false);
        assert.strictEqual(view.selected, 'cad');
        // Once: the next object opens on what is worth reading, as ever.
        view.setBusy('Select this tab to run the tests.');
        view.show(data(), false);
        assert.strictEqual(view.selected, 'interference');
    });

    test('a topology finding is singled out by the node its focus names', () => {
        assert.deepStrictEqual(focusOf(OVERLAP), {
            object: '//pkg:gearbox/interference/a+b',
            item: '//pkg:gearbox/interference/a+b/interference',
            label: "'a' and 'b'",
        });
        assert.strictEqual(focusOf({ ...OVERLAP, focus: undefined }), undefined);
    });

    test('a test is run alone with its subtype selected', () => {
        assert.strictEqual(commandOf('basic', 'cad'), 'pc qual test --basic -f cad');
        assert.strictEqual(commandOf('sim', 'sim'), 'pc qual test --simulation -f sim');
    });

    test("an 'other' test's report is drawn as a table, its rows marked by severity", () => {
        const root = new FakeElement('div');
        const view = new TestView(
            root as unknown as HTMLElement,
            { onRun: () => {}, onShow: () => {} },
            { subtype: 'other' },
        );
        const report = {
            title: 'Lockwire',
            verdict: 'NO-GO',
            columns: [
                { key: 'severity', title: 'Severity' },
                { key: 'quantity', title: 'What' },
            ],
            rows: [
                { severity: 'violation', quantity: 'budgets/bud.power.servo-5v' },
                { severity: 'not_scored', quantity: 'budgets/bud.mass' },
            ],
        };
        view.show(
            {
                object: '//pkg:rover',
                kind: 'assembly',
                verified: true,
                tests: [result('budgets', 'failed', { subtype: 'other', reports: [report] })],
            },
            false,
        );
        const table = find(root, 'test-report-table')[0];
        assert.ok(table.text.includes('Severity'));
        assert.ok(table.text.includes('budgets/bud.power.servo-5v'));
        assert.deepStrictEqual(
            find(root, 'test-report').map((node) => node.text.includes('NO-GO')),
            [true],
        );
        assert.strictEqual(severityOf(report.rows[0]), 'error');
        assert.strictEqual(severityOf(report.rows[1]), 'warning');
        assert.deepStrictEqual(
            columnsOf({ rows: [{ a: 1 }, { b: 2, a: 3 }] }).map((column) => column.key),
            ['a', 'b'],
        );
    });

    test('a tab with no test of its subtype says how to declare one', () => {
        const root = new FakeElement('div');
        const view = new TestView(
            root as unknown as HTMLElement,
            { onRun: () => {}, onShow: () => {} },
            { subtype: 'other', none: 'This declares no tests of other tools.' },
        );
        view.show({ object: '//pkg:rover', kind: 'assembly', verified: true, tests: [] }, false);
        assert.ok(root.text.includes('This declares no tests of other tools.'));
    });

    test('while the checks run, the reader keeps the check they chose', () => {
        const root = new FakeElement('div');
        const view = new TestView(root as unknown as HTMLElement, { onRun: () => {}, onShow: () => {} });

        view.show(data(true), true);
        view.select('cad');
        // Said by a banner, as the list says it: one run, one banner.
        const running = find(find(root, 'test-page')[0], 'working');
        assert.strictEqual(running.length, 1);
        assert.ok(running[0].text.startsWith('Running 2 of 3 checks…'), running[0].text);
        assert.strictEqual(find(find(root, 'test-list')[0], 'working')[0].text, running[0].text);
        assert.strictEqual((find(root, 'test-run')[0] as FakeElement).disabled, true);

        view.show(data(), false);
        assert.strictEqual(view.selected, 'cad');
        assert.strictEqual((find(root, 'test-run')[0] as FakeElement).disabled, false);
    });

    test('running the checks again takes back every verdict but "not applicable"', () => {
        const root = new FakeElement('div');
        const view = new TestView(root as unknown as HTMLElement, { onRun: () => {}, onShow: () => {} });
        view.show(data(), false);

        view.markRunning();

        assert.deepStrictEqual(
            find(root, 'test-row').map((row) => row.className.replace(' selected', '')),
            ['test-row pending', 'test-row not-applicable', 'test-row pending'],
        );
        assert.strictEqual(find(root, 'test-artifact').length, 0);
    });

    test('a verdict saved in the receipt says where it is from, and is reached again when asked', () => {
        const runs: (string[] | undefined)[] = [];
        const root = new FakeElement('div');
        const view = new TestView(
            root as unknown as HTMLElement,
            { onRun: (tests) => runs.push(tests), onShow: () => {} },
            { subtype: 'topology' },
        );
        // Everything stands: there is nothing to run, and the page says so without its words.
        const whole = { ...opened(), tests: opened().tests.filter((one) => one.name !== 'cad') };
        assert.deepStrictEqual(unknownOf(whole), []);
        view.show(whole, false);
        assert.strictEqual(
            find(root, 'test-summary')[0].text,
            '1 failed, 1 not applicable. Saved in partcad-qual.yaml',
        );
        assert.ok(find(root, 'test-row')[1].title.endsWith('(saved in partcad-qual.yaml)'));
        const saved = find(root, 'test-saved')[0];
        assert.ok(saved.text.includes('Neither the object nor the test has changed since.'), saved.text);
        assert.ok(saved.text.includes('run it to see that'), saved.text);
        const button = saved.children.find(
            (child) => typeof child !== 'string' && child.tagName === 'button',
        ) as FakeElement;
        assert.strictEqual(button.disabled, false);
        button.click();
        assert.deepStrictEqual(runs, [['interference']]);

        // With its words, where the daemon has them.
        view.show(opened(true), false);
        view.select('interference');
        const page = find(root, 'test-page')[0];
        assert.ok(page.text.includes("'a' and 'b' share 5.000 mm^3"));
        assert.ok(!page.text.includes('run it to see that'));
        assert.ok(!page.text.includes('Run this test'), 'it would come from the cache these words are from');
        // And a verdict just reached is from nowhere.
        view.show(data(), false);
        assert.strictEqual(find(root, 'test-saved').length, 0);
        assert.ok(!find(root, 'test-summary')[0].text.includes('saved'));
    });

    test('only the tests nothing is known of are run, and the others stay as they are', () => {
        const root = new FakeElement('div');
        const view = new TestView(root as unknown as HTMLElement, { onRun: () => {}, onShow: () => {} });
        assert.strictEqual(view.listed, false);
        assert.deepStrictEqual(unknownOf(opened()), ['cad']);

        view.show(opened(), true);
        assert.strictEqual(view.listed, true);
        view.markRunning(unknownOf(opened()));
        const marks = () => find(root, 'test-row').map((row) => row.className.replace(' selected', ''));
        assert.deepStrictEqual(marks(), ['test-row pending', 'test-row not-applicable', 'test-row failed']);
        assert.ok(find(root, 'test-summary')[0].text.startsWith('Running 1 of 3 checks…'));
        // One run at a time: the page of the saved one offers none while this one is under way.
        assert.strictEqual(view.selected, 'interference');
        const button = find(root, 'test-saved')[0].children.find(
            (child) => typeof child !== 'string' && child.tagName === 'button',
        ) as FakeElement;
        assert.strictEqual(button.disabled, true);

        // The answer is of the one test asked for, and is laid over the list.
        view.showRun({ ...opened(), verified: true, tests: [result('cad', 'passed')] });
        assert.deepStrictEqual(marks(), ['test-row passed', 'test-row not-applicable', 'test-row failed']);
        assert.strictEqual(
            find(root, 'test-summary')[0].text,
            '1 failed, 1 passed, 1 not applicable. 1 saved in partcad-qual.yaml',
        );

        // "Run again" is of all of them, the saved one included, and its answer is the whole list.
        view.markRunning();
        assert.deepStrictEqual(marks(), ['test-row pending', 'test-row not-applicable', 'test-row pending']);
        view.showRun({ ...opened(), verified: true, tests: [result('cad', 'passed'), result('new', 'passed')] });
        assert.deepStrictEqual(marks(), ['test-row passed', 'test-row passed']);
    });

    test('a daemon that runs them all, asked for some, is taken at its word', () => {
        // One of before 'tests' was asked for: every verdict is new, the saved ones included.
        const all = data();
        assert.deepStrictEqual(overlaid(opened(), all).tests, all.tests);
    });

    test('a failure before anything was listed can be tried again', () => {
        let runs = 0;
        const root = new FakeElement('div');
        const view = new TestView(root as unknown as HTMLElement, { onRun: () => (runs += 1), onShow: () => {} });

        view.showError('PartCAD is not connected');

        const button = find(root, 'test-run')[0];
        assert.strictEqual(button.hidden, false);
        assert.strictEqual(button.disabled, false);
        assert.strictEqual(button.textContent, 'Try again');
        button.click();
        assert.strictEqual(runs, 1);
    });

    test('a failure to run keeps the list and says why', () => {
        const root = new FakeElement('div');
        const view = new TestView(root as unknown as HTMLElement, { onRun: () => {}, onShow: () => {} });
        view.show(data(true), true);
        view.showError('PartCAD is not connected');
        assert.strictEqual(find(root, 'test-row').length, 3);
        assert.ok(find(root, 'test-page')[0].text.includes('PartCAD is not connected'));
    });
});

suite('The Digital Thread host, asked for a Qualification tab', () => {
    const sent: Record<string, unknown>[] = [];
    let registration: vscode.Disposable | undefined;

    suiteSetup(() => {
        registration = vscode.commands.registerCommand('partcad.qualReport', (args: Record<string, unknown>) => {
            sent.push(args);
            return { object: '//pkg:gearbox', kind: 'assembly', verified: args.verify, tests: [] };
        });
    });

    suiteTeardown(() => registration?.dispose());

    test('asks the daemon about the object on screen, for the subtype of the tab, and whether to run the checks', async () => {
        const viewer = new PartcadViewer(vscode.Uri.file(__dirname));
        const host = viewer as unknown as {
            lastShow: unknown;
            fetchTab(message: Record<string, unknown>): Promise<void>;
        };
        host.lastShow = { type: 'show', name: 'gearbox', kind: 'assembly', package: '//pkg' };

        await host.fetchTab({ tab: 'basic', token: 1, verify: false, saved: true });
        await host.fetchTab({ tab: 'topology', token: 2, verify: true, tests: ['interference'] });
        await host.fetchTab({ tab: 'other', token: 3, verify: true });

        assert.deepStrictEqual(
            sent.map((args) => [args.pkg, args.name, args.kind, args.verify, args.subtypes, args.saved, args.tests]),
            [
                ['//pkg', 'gearbox', 'assembly', false, ['basic'], true, undefined],
                ['//pkg', 'gearbox', 'assembly', true, ['topology'], false, ['interference']],
                ['//pkg', 'gearbox', 'assembly', true, ['other'], false, undefined],
            ],
        );
        viewer.dispose();
    });
});
