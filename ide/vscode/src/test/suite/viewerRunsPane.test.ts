//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// One pane for a list of runs ('runsPane.ts', docs/design/export-and-render.md
// 10.2 item 5): what the Analysis tabs and the Simulation tab share, held to
// its own contract with a pane of nothing but rows - so that a change to it
// fails here, by name, as well as in the suites of the two tabs built on it.
//
// What is pinned: a row is run once for what its field says, the first time
// it is on screen; another name is another run and the first one's answer is
// kept, so choosing it back runs nothing; the button runs afresh with a name
// typed and not entered; whatever else a pane says makes a run another one is
// part of which run it is; an answer is kept by the run it is of; and "Save"
// is enabled by an answer, saying why where there is none.
//

import * as assert from 'assert';

import { PackageChoice, quickChoices } from '../../webview/packagePicker';
import { RunsPane } from '../../webview/runsPane';
import { ScenarioRow } from '../../webview/scenarioList';

class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public title = '';
    public hidden = false;
    public disabled = false;
    public tabIndex = -1;
    public type = '';
    public value = '';
    public checked = false;
    public placeholder = '';
    public spellcheck = true;
    public readonly dataset: Record<string, string> = {};
    public readonly attributes: Record<string, string> = {};
    public readonly classList = {
        add: (...names: string[]) => {
            this.className = [...this.className.split(' ').filter(Boolean), ...names].join(' ');
        },
        toggle: (name: string, on?: boolean) => {
            const names = this.className.split(' ').filter((existing) => existing && existing !== name);
            if (on ?? !this.className.split(' ').includes(name)) {
                names.push(name);
            }
            this.className = names.join(' ');
        },
    };
    private readonly listeners: Record<string, ((event?: unknown) => void)[]> = {};

    constructor(public readonly tagName: string) {}

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public append(...children: FakeElement[]): void {
        children.forEach((child) => this.appendChild(child));
    }

    public replaceChildren(): void {
        this.children.length = 0;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public addEventListener(name: string, handler: (event?: unknown) => void): void {
        (this.listeners[name] ??= []).push(handler);
    }

    /** Take the focus, as far as 'document.activeElement' says. */
    public focus(): void {
        (globalThis as unknown as { document: { activeElement: unknown } }).document.activeElement = this;
    }

    /** Raise an event the way the user would. */
    public fire(name: string, event?: unknown): void {
        (this.listeners[name] ?? []).forEach((handler) => handler(event));
    }

    /** Everything under this element with this class, in the order it is drawn. */
    public find(className: string): FakeElement[] {
        const found: FakeElement[] = [];
        const walk = (element: FakeElement) => {
            if (element.className.split(' ').includes(className)) {
                found.push(element);
            }
            element.children.forEach(walk);
        };
        this.children.forEach(walk);
        return found;
    }
}

type State = { state: 'running' } | { state: 'done'; said: string } | { state: 'failed'; error: string };

const OWN = '//pub/own:runner';
const OTHER = '//pub/other:runner';

/** A pane of rows 'a' and 'b', each run by OWN unasked, and by whatever 'extra' adds to which run it is. */
class Rows extends RunsPane<State> {
    public readonly asked: [string, string | undefined, string][] = [];
    public readonly saved: string[] = [];
    public readonly page = new FakeElement('div');
    public extra = '';

    constructor() {
        super({
            kind: 'cae',
            toolbarClass: 'rows-toolbar',
            label: 'Run by',
            pickerTitle: 'Who runs it',
            pickerClass: 'rows-runner',
            runText: 'Run',
            runTitle: 'Run it afresh',
            runClass: 'rows-run',
            saveClass: 'rows-save',
        });
        this.endToolbar();
    }

    public get element(): FakeElement {
        return this.toolbar as unknown as FakeElement;
    }

    public show(row: string): void {
        this.select(row);
    }

    public told(row: string, runner: string | undefined, extra: string, said: string): void {
        this.answer(row, `${row}\u0000${runner ?? ''}\u0000${extra}`, { state: 'done', said });
    }

    public settle(rows: string[]): void {
        this.selected = rows[0];
        this.drawList();
        this.showSelected();
    }

    protected isRun(row: string | undefined): row is string {
        return row === 'a' || row === 'b';
    }

    protected choices(_row: string): PackageChoice[] {
        return quickChoices([OWN, OTHER], OWN, (value, unasked) => value === unasked, 'its own');
    }

    protected runKey(row: string): string {
        return `${row}\u0000${this.override(row) ?? ''}\u0000${this.extra}`;
    }

    protected rows(): ScenarioRow[] {
        return ['a', 'b'].map((name) => ({
            name,
            verdict: { state: this.runState(name)?.state === 'done' ? 'passed' : 'unrun', mark: '', label: '' },
        }));
    }

    protected showSelected(): void {
        if (this.selected !== undefined) {
            this.drawActions(this.selected, { save: 'Save this', nothingYet: 'Nothing yet' });
            const state = this.runState(this.selected);
            this.page.textContent = state?.state === 'done' ? state.said : (state?.state ?? 'nothing');
        }
    }

    protected ask(row: string): void {
        this.asked.push([row, this.override(row), this.extra]);
    }

    protected save(): void {
        this.saved.push(this.selected ?? '');
    }
}

function button(pane: Rows, className: string): FakeElement {
    return pane.element.find(className)[0];
}

suite('One pane for a list of runs', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tag: string) => new FakeElement(tag),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a row is run once for what its field says, the first time it is on screen', () => {
        const pane = new Rows();
        pane.settle(['a', 'b']);
        pane.start();
        pane.start();
        assert.deepStrictEqual(pane.asked, [['a', undefined, '']]);
        pane.show('b');
        pane.show('a');
        assert.deepStrictEqual(pane.asked, [
            ['a', undefined, ''],
            ['b', undefined, ''],
        ]);
    });

    test("another name is another run, and choosing the first back shows the first's answer, running nothing", () => {
        const pane = new Rows();
        pane.settle(['a']);
        pane.start();
        pane.told('a', undefined, '', 'first');
        assert.strictEqual(pane.page.textContent, 'first');
        const field = pane.element.find('rows-runner')[0];
        field.value = OTHER;
        field.fire('blur');
        assert.deepStrictEqual(pane.asked.at(-1), ['a', OTHER, '']);
        assert.strictEqual(pane.page.textContent, 'running');
        field.value = OWN;
        field.fire('blur');
        assert.strictEqual(pane.asked.length, 2);
        assert.strictEqual(pane.page.textContent, 'first');
    });

    test('the button runs afresh, with a name typed and not entered', () => {
        const pane = new Rows();
        pane.settle(['a']);
        pane.start();
        pane.told('a', undefined, '', 'first');
        const field = pane.element.find('rows-runner')[0];
        field.value = OTHER;
        button(pane, 'rows-run').fire('click');
        assert.deepStrictEqual(pane.asked.at(-1), ['a', OTHER, '']);
        // And again: afresh means asked again, whatever is kept.
        button(pane, 'rows-run').fire('click');
        assert.strictEqual(pane.asked.length, 3);
    });

    test('whatever else a pane says makes a run another one is part of which run it is', () => {
        const pane = new Rows();
        pane.settle(['a']);
        pane.start();
        pane.told('a', undefined, '', 'plain');
        pane.extra = 'remeshed';
        pane.start();
        assert.deepStrictEqual(pane.asked.at(-1), ['a', undefined, 'remeshed']);
        // An answer is kept by the run it is of: the plain one is not this one.
        pane.told('a', undefined, '', 'plain again');
        pane.show('a');
        assert.strictEqual(pane.page.textContent, 'running');
        pane.told('a', undefined, 'remeshed', 'remeshed');
        assert.strictEqual(pane.page.textContent, 'remeshed');
    });

    test('Save is enabled by an answer, says why where there is none, and saves the row on screen', () => {
        const pane = new Rows();
        pane.settle(['a']);
        pane.start();
        const save = button(pane, 'rows-save');
        assert.strictEqual(save.disabled, true);
        assert.strictEqual(save.title, 'Nothing yet');
        assert.strictEqual(button(pane, 'rows-run').disabled, true, 'running: nothing to run again yet');
        pane.told('a', undefined, '', 'done');
        assert.strictEqual(save.disabled, false);
        assert.strictEqual(save.title, 'Save this');
        assert.strictEqual(button(pane, 'rows-run').disabled, false);
        save.fire('click');
        assert.deepStrictEqual(pane.saved, ['a']);
    });

    test('the buttons are one group after the field, Save after the button that runs', () => {
        const pane = new Rows();
        const children = pane.element.children;
        assert.deepStrictEqual(
            children.map((child) => child.className),
            ['render-label', children[1].className, 'render-actions'],
        );
        assert.deepStrictEqual(
            children[2].children.map((child) => child.className),
            ['render-save rows-run', 'render-save rows-save'],
        );
    });
});
