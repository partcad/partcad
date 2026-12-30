//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The panel's tab strips: which tab one opens on, as the object under it changes.
//
// Every group shows all its tabs always and disables the ones
// that do not apply, and a strip rebuilt for a new object has to land on a tab
// that can be opened: the one the user last opened while it still can be, and
// the first one that can otherwise. The strip runs in the webview and this suite
// in the extension host, so it is given the handful of DOM things it uses.
//

import * as assert from 'assert';

import {
    ANALYSES,
    ANALYSIS_LEAVES,
    ANALYSIS_ON,
    ANALYSIS_TABS,
    ANALYSIS_TAB_LABELS,
    STUDY_TABS,
    STUDY_TITLES,
    TabId,
} from '../../webview/messages';
import { TabSpec, Tabs } from '../../webview/tabs';

class FakeElement {
    public readonly children: FakeElement[] = [];
    public className = '';
    public textContent = '';
    public hidden = false;
    public title = '';
    public readonly dataset: Record<string, string> = {};
    public readonly attributes: Record<string, string> = {};
    public readonly classList = {
        toggle: (name: string, on: boolean) => {
            const names = this.className.split(' ').filter((n) => n && n !== name);
            this.className = (on ? [...names, name] : names).join(' ');
        },
    };
    private readonly listeners: Record<string, (() => void)[]> = {};

    constructor(public readonly tagName: string) {}

    public appendChild(child: FakeElement): FakeElement {
        this.children.push(child);
        return child;
    }

    public replaceChildren(): void {
        this.children.length = 0;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }

    public addEventListener(name: string, handler: () => void): void {
        (this.listeners[name] ??= []).push(handler);
    }

    /**
     * What a click does. A tab that does not apply is not a disabled button -
     * that would take its tooltip away - so the click arrives, and the strip is
     * what refuses it.
     */
    public click(): void {
        (this.listeners.click ?? []).forEach((handler) => handler());
    }
}

/**
 * A strip of two of the Analysis tabs, FEA and CFD, and everything it announced.
 * Two is all the behaviour below needs; what the real strip holds is the last test.
 */
function strip(): { tabs: Tabs; bar: FakeElement; panes: Record<string, FakeElement>; opened: TabId[] } {
    const bar = new FakeElement('div');
    const opened: TabId[] = [];
    const tabs = new Tabs(bar as unknown as HTMLElement, (id) => opened.push(id));
    return { tabs, bar, panes: { fea: new FakeElement('div'), cfd: new FakeElement('div') }, opened };
}

function specs(panes: Record<string, FakeElement>, enabled: { fea: boolean; cfd: boolean }): TabSpec[] {
    return [
        { id: 'analysis-fea', label: 'FEA', pane: panes.fea as unknown as HTMLElement, disabled: !enabled.fea },
        {
            id: 'analysis-cfd',
            label: 'CFD',
            pane: panes.cfd as unknown as HTMLElement,
            disabled: !enabled.cfd,
            hint: 'No CFD here',
        },
    ];
}

function button(bar: FakeElement, label: string): FakeElement {
    return bar.children.find((child) => child.textContent === label) as FakeElement;
}

suite('The tab strips', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a strip opened the first time opens on its first enabled tab', () => {
        const { tabs, panes, opened } = strip();

        tabs.setTabs(specs(panes, { fea: false, cfd: true }));

        assert.strictEqual(tabs.current, 'analysis-cfd');
        assert.deepStrictEqual(opened, ['analysis-cfd']);
        assert.strictEqual(panes.fea.hidden, true);
        assert.strictEqual(panes.cfd.hidden, false);
    });

    test('every tab is shown, and the ones that do not apply cannot be opened', () => {
        const { tabs, bar, panes, opened } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: false }));

        assert.deepStrictEqual(
            bar.children.map((child) => [child.textContent, child.attributes['aria-disabled']]),
            [
                ['FEA', 'false'],
                ['CFD', 'true'],
            ],
        );
        assert.match(button(bar, 'CFD').className, /\bdisabled\b/);
        button(bar, 'CFD').click();
        tabs.select('analysis-cfd');
        assert.strictEqual(tabs.current, 'analysis-fea');
        assert.deepStrictEqual(opened, ['analysis-fea']);
    });

    test('a tab that does not apply says why when hovered, and one that does says nothing', () => {
        const { tabs, bar, panes } = strip();

        tabs.setTabs(specs(panes, { fea: true, cfd: false }));
        assert.strictEqual(button(bar, 'CFD').title, 'No CFD here');

        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(button(bar, 'CFD').title, '');
    });

    test('the tab last opened is opened again while it can be', () => {
        const { tabs, bar, panes, opened } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        button(bar, 'CFD').click();

        tabs.setTabs(specs(panes, { fea: true, cfd: true }));

        assert.strictEqual(tabs.current, 'analysis-cfd');
        // Announced again: a rebuilt strip is a new object, to be asked about anew.
        assert.deepStrictEqual(opened, ['analysis-fea', 'analysis-cfd', 'analysis-cfd']);
    });

    test('when the tab last opened no longer applies, the first one that does is opened', () => {
        const { tabs, bar, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        button(bar, 'CFD').click();

        tabs.setTabs(specs(panes, { fea: true, cfd: false }));

        assert.strictEqual(tabs.current, 'analysis-fea');
        assert.strictEqual(panes.fea.hidden, false);
        assert.strictEqual(panes.cfd.hidden, true);
    });

    test('a strip where nothing applies opens nothing, and remembers what was open', () => {
        const { tabs, bar, panes, opened } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        button(bar, 'CFD').click();
        opened.length = 0;

        tabs.setTabs(specs(panes, { fea: false, cfd: false }));
        assert.strictEqual(tabs.current, undefined);
        assert.deepStrictEqual(opened, []);
        assert.strictEqual(panes.fea.hidden, true);
        assert.strictEqual(panes.cfd.hidden, true);

        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('the tab clicked is opened again once it applies again, whatever was fallen back to meanwhile', () => {
        // The Manufacturing strip disables Buy for the moment it takes to learn
        // what is bought; a reader who was on Buy lands on Buy again.
        const { tabs, bar, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        button(bar, 'CFD').click();

        tabs.setTabs(specs(panes, { fea: true, cfd: false }));
        assert.strictEqual(tabs.current, 'analysis-fea');
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('a secondary tab is never opened for the user, only by a click', () => {
        const { tabs, bar, panes } = strip();
        const secondary = (fea: boolean) =>
            specs(panes, { fea: true, cfd: true }).map((spec) => ({
                ...spec,
                secondary: spec.id === 'analysis-fea' && fea,
            }));

        tabs.setTabs(secondary(true));
        assert.strictEqual(tabs.current, 'analysis-cfd');

        // Clicked, it opens - and the next object it is not secondary for opens
        // on it, because that is the tab the user chose.
        button(bar, 'FEA').click();
        assert.strictEqual(tabs.current, 'analysis-fea');
        tabs.setTabs(secondary(true));
        assert.strictEqual(tabs.current, 'analysis-cfd');
        tabs.setTabs(secondary(false));
        assert.strictEqual(tabs.current, 'analysis-fea');
    });

    test('a package opens on the tab last opened when it has that tab, and on Contents otherwise', () => {
        // The panel's own strip, as 'tabsFor' builds it for a part and for a
        // package: Requirements in front of both, secondary.
        const bar = new FakeElement('div');
        const tabs = new Tabs(bar as unknown as HTMLElement, () => undefined);
        const pane = (id: string) => ({ [id]: new FakeElement('div') });
        const panes: Record<string, FakeElement> = {
            ...pane('requirements'),
            ...pane('design'),
            ...pane('contents'),
            ...pane('operations'),
        };
        const tab = (id: TabId, label: string, extra: Partial<TabSpec> = {}): TabSpec => ({
            id,
            label,
            pane: panes[id] as unknown as HTMLElement,
            ...extra,
        });
        const part = () => [
            tab('requirements', 'Requirements', { secondary: true }),
            tab('design', 'Design'),
            tab('operations', 'Operations'),
        ];
        const pkg = (operations = true) => [
            tab('requirements', 'Requirements', { secondary: true }),
            tab('contents', 'Contents'),
            tab('operations', 'Operations', { disabled: !operations }),
        ];

        // Nothing opened before: Contents, not Requirements in front of it.
        tabs.setTabs(pkg());
        assert.strictEqual(tabs.current, 'contents');

        // A part on its design, then a package, which has no Design.
        tabs.setTabs(part());
        assert.strictEqual(tabs.current, 'design');
        tabs.setTabs(pkg());
        assert.strictEqual(tabs.current, 'contents');

        // The history of a part, then a package: its history too.
        tabs.setTabs(part());
        button(bar, 'Operations').click();
        tabs.setTabs(pkg());
        assert.strictEqual(tabs.current, 'operations');
        // ... unless it has none to show.
        tabs.setTabs(pkg(false));
        assert.strictEqual(tabs.current, 'contents');

        // Requirements, clicked, is not chosen for the next one either.
        tabs.setTabs(part());
        button(bar, 'Requirements').click();
        tabs.setTabs(pkg());
        assert.strictEqual(tabs.current, 'contents');
    });

    test('a rebuild for the same object keeps the tab on screen, secondary or not', () => {
        const { tabs, bar, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        button(bar, 'FEA').click();

        tabs.setTabs(
            specs(panes, { fea: true, cfd: true }).map((spec) => ({ ...spec, secondary: spec.id === 'analysis-fea' })),
            { keepCurrent: true },
        );
        assert.strictEqual(tabs.current, 'analysis-fea');
    });

    test('a group is enabled while any of its tabs is', () => {
        const panes = { fea: new FakeElement('div'), cfd: new FakeElement('div') };
        assert.strictEqual(Tabs.anyEnabled(specs(panes, { fea: false, cfd: true })), true);
        assert.strictEqual(Tabs.anyEnabled(specs(panes, { fea: false, cfd: false })), false);
    });
    test('a tab asked for from outside is opened on the next rebuild, and then forgotten', () => {
        // 'pc ide view --analysis-cfd': the show carries the tab, and the strip
        // is rebuilt for the object it brought.
        const { tabs, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-fea');

        tabs.request('analysis-cfd');
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('a tab asked for waits through a rebuild that does not offer it', () => {
        // The Manufacturing strip disables Buy until it knows what is bought: a
        // request for Buy lands on Buy when that answer arrives.
        const { tabs, panes } = strip();
        tabs.request('analysis-cfd');
        tabs.setTabs(specs(panes, { fea: true, cfd: false }));
        assert.strictEqual(tabs.current, 'analysis-fea');

        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('a tab asked for is opened even when it is secondary', () => {
        const { tabs, panes } = strip();
        const secondaryFea = specs(panes, { fea: true, cfd: true }).map((spec) => ({
            ...spec,
            secondary: spec.id === 'analysis-fea',
        }));
        tabs.request('analysis-fea');
        tabs.setTabs(secondaryFea);
        assert.strictEqual(tabs.current, 'analysis-fea');
    });

    test('a withdrawn request leaves behind what a click would have', () => {
        const { tabs, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: false }));
        tabs.request('analysis-cfd');
        tabs.request(undefined);
        tabs.setTabs(specs(panes, { fea: true, cfd: false }));
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        // Still what the user is taken to want, as a click would be.
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('a click withdraws a request that is still waiting', () => {
        const { tabs, bar, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: false }));
        tabs.request('analysis-cfd');
        button(bar, 'FEA').click();

        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-fea');
    });

    test('a rebuild the user caused keeps them where they are, and withdraws the request', () => {
        // Moving a switch on Build vs Buy rebuilds the strip with 'keepCurrent',
        // and can enable the tab a request is waiting for: the user is working
        // on the tab they are on, and stays there.
        const { tabs, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: false }));
        tabs.request('analysis-cfd');

        tabs.setTabs(specs(panes, { fea: true, cfd: true }), { keepCurrent: true });
        assert.strictEqual(tabs.current, 'analysis-fea');
        // What was asked for is still the preference -- a request is taken as
        // a click would be -- so the next object opens on it, by the ordinary
        // rule rather than by the request.
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('a strip shown in passing leaves the next object on the tab that was open before it', () => {
        // A colour opened from the explorer gives the Design strip one tab, which
        // it opens on for want of another; the part after it is not a part the
        // user asked to see that tab of.
        const { tabs, panes, opened } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-fea');

        tabs.setTabs([{ id: 'analysis-cfd', label: 'CFD', pane: panes.cfd as unknown as HTMLElement }], {
            transient: true,
        });
        assert.strictEqual(tabs.current, 'analysis-cfd');
        // Two in a row are still in passing, and still remember the one before.
        tabs.setTabs([{ id: 'analysis-cfd', label: 'CFD', pane: panes.cfd as unknown as HTMLElement }], {
            transient: true,
        });

        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-fea');
        // Every rebuild announces what it opens: each is a new object.
        assert.deepStrictEqual(opened, ['analysis-fea', 'analysis-cfd', 'analysis-cfd', 'analysis-fea']);
    });

    test('a tab clicked before something shown in passing is still the one opened after it', () => {
        const { tabs, bar, panes } = strip();
        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        button(bar, 'CFD').click();

        tabs.setTabs([{ id: 'analysis-fea', label: 'FEA', pane: panes.fea as unknown as HTMLElement }], {
            transient: true,
        });
        assert.strictEqual(tabs.current, 'analysis-fea');

        tabs.setTabs(specs(panes, { fea: true, cfd: true }));
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('a strip that keeps them apart goes back to the tab last opened for that kind of object', () => {
        const { tabs, bar, panes } = strip();
        const both = { fea: true, cfd: true };

        tabs.setTabs(specs(panes, both), { of: 'part' });
        button(bar, 'CFD').click();
        // Nothing was opened for an assembly yet: its first, not the part's.
        tabs.setTabs(specs(panes, both), { of: 'assembly' });
        assert.strictEqual(tabs.current, 'analysis-fea');
        tabs.setTabs(specs(panes, both), { of: 'part' });
        assert.strictEqual(tabs.current, 'analysis-cfd');
        // The same kind shown again keeps it, and through a spell of being disabled.
        tabs.setTabs(specs(panes, { fea: true, cfd: false }), { of: 'part' });
        assert.strictEqual(tabs.current, 'analysis-fea');
        tabs.setTabs(specs(panes, both), { of: 'part' });
        assert.strictEqual(tabs.current, 'analysis-cfd');
        // A tab asked for from outside is the choice of the kind it was asked for of.
        tabs.request('analysis-cfd');
        tabs.setTabs(specs(panes, both), { of: 'assembly' });
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('the Analysis strip is a tab per discipline, and FEA and CFD hold a strip of studies each', () => {
        // The id is what the tab is opened by; the label is what the strip says.
        const labels = (tabs: readonly (keyof typeof ANALYSIS_TAB_LABELS)[]) =>
            tabs.map((id) => [id, ANALYSIS_TAB_LABELS[id]]);
        assert.deepStrictEqual(labels(ANALYSIS_TABS), [
            ['analysis-fea', 'FEA'],
            ['analysis-cfd', 'CFD'],
            ['analysis-multibody', 'Multibody'],
            ['analysis-warpage', 'Warpage'],
        ]);
        assert.deepStrictEqual(labels(STUDY_TABS['analysis-fea']), [
            ['analysis-fea-static', 'Static'],
            ['analysis-fea-dynamic', 'Dynamic'],
            ['analysis-fea-thermal', 'Thermal'],
        ]);
        assert.deepStrictEqual(labels(STUDY_TABS['analysis-cfd']), [
            ['analysis-cfd-internal', 'Internal'],
            ['analysis-cfd-external', 'External'],
        ]);
        // Every analysis is listed somewhere, in the order there is, and each study is called something of its own.
        assert.deepStrictEqual([...new Set(ANALYSIS_LEAVES.map((id) => ANALYSIS_ON[id]))], ANALYSES);
        assert.deepStrictEqual(
            ANALYSIS_LEAVES.map((id) => STUDY_TITLES[id]),
            ['Static FEA', 'Dynamic FEA', 'Thermal FEA', 'Internal CFD', 'External CFD', 'Multibody', 'Warpage'],
        );

        // Built into a strip the way the panel builds it, every one is a tab of
        // its own, under its label, opening on the first.
        const bar = new FakeElement('div');
        const tabs = new Tabs(bar as unknown as HTMLElement, () => undefined);
        tabs.setTabs(
            ANALYSIS_TABS.map((id) => ({
                id,
                label: ANALYSIS_TAB_LABELS[id],
                pane: new FakeElement('div') as unknown as HTMLElement,
            })),
        );
        assert.deepStrictEqual(
            bar.children.map((child) => child.textContent),
            ['FEA', 'CFD', 'Multibody', 'Warpage'],
        );
        assert.strictEqual(tabs.current, 'analysis-fea');
        button(bar, 'CFD').click();
        assert.strictEqual(tabs.current, 'analysis-cfd');
    });

    test('a tab says how many things in it need looking at, through a rebuild, until there are none', () => {
        const { bar, tabs, panes } = strip();
        const both = specs(panes, { fea: true, cfd: true });
        tabs.setTabs(both);
        const said = () =>
            bar.children.map((each) =>
                [each.textContent, ...each.children.map((badge) => badge.textContent)].join(' '),
            );
        assert.deepStrictEqual(said(), ['FEA', 'CFD']);
        tabs.setCount(both[1].id, 2, '2 requirements are not met');
        const counted = ['FEA', 'CFD 2'];
        assert.deepStrictEqual(said(), counted);
        tabs.setTabs(both);
        assert.deepStrictEqual(said(), counted);
        tabs.setCount(both[1].id, 0, '');
        assert.deepStrictEqual(said(), ['FEA', 'CFD']);
    });
});
