//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The view panels' boxes kept between Digital Threads ('viewer/panelChoices.ts').
//

import * as assert from 'assert';
import * as vscode from 'vscode';

import {
    PANEL_CHOICES_KEY,
    PANEL_TABS,
    panelChoiceOf,
    readPanelChoices,
    rememberPanelChoice,
} from '../../viewer/panelChoices';
import { SOLVED_TABS } from '../../webview/messages';

/** A 'globalState' that keeps what it is given in a map. */
class FakeMemento implements vscode.Memento {
    public readonly values = new Map<string, unknown>();

    public keys(): readonly string[] {
        return [...this.values.keys()];
    }

    public get<T>(key: string, defaultValue?: T): T | undefined {
        return this.values.has(key) ? (this.values.get(key) as T) : defaultValue;
    }

    public update(key: string, value: unknown): Thenable<void> {
        this.values.set(key, value);
        return Promise.resolve();
    }
}

/** The 3D tab's id, as a key: a literal '3d' is not a camelCase property name. */
const THREE_D = '3d';

/** The FEA Static study's tab id, as a key, for the same reason. */
const FEA_STATIC = 'analysis-fea-static';

const ONLY_XY = { planes: { xy: true, xz: false, yz: false }, axes: true };
const ONLY_YZ = { planes: { xy: false, xz: false, yz: true }, axes: false };

suite('View panel choices', () => {
    test('nothing kept reads as no choices', () => {
        assert.deepStrictEqual(readPanelChoices(new FakeMemento()), {});
    });

    test("a tab's choice is kept, and read back beside the other tab's", async () => {
        const state = new FakeMemento();
        assert.strictEqual(await rememberPanelChoice(state, '3d', ONLY_XY), true);
        assert.strictEqual(await rememberPanelChoice(state, 'cam', ONLY_YZ), true);
        assert.deepStrictEqual(readPanelChoices(state), { [THREE_D]: ONLY_XY, cam: ONLY_YZ });

        // Changing one leaves the other as it was.
        await rememberPanelChoice(state, '3d', ONLY_YZ);
        assert.deepStrictEqual(readPanelChoices(state), { [THREE_D]: ONLY_YZ, cam: ONLY_YZ });
    });

    test('a tab without the boxes, or something that is not a choice, is not kept', async () => {
        const state = new FakeMemento();
        assert.strictEqual(await rememberPanelChoice(state, '2d', ONLY_XY), false);
        assert.strictEqual(await rememberPanelChoice(state, '3d', { planes: { xy: true }, axes: true }), false);
        assert.strictEqual(await rememberPanelChoice(state, '3d', { planes: ONLY_XY.planes, axes: 'yes' }), false);
        assert.strictEqual(await rememberPanelChoice(state, '3d', null), false);
        assert.strictEqual(state.values.has(PANEL_CHOICES_KEY), false);
    });

    test('Animate, Auto-fit, Opacity and the marks are kept where they are valid, and left out otherwise', async () => {
        const choice = { ...ONLY_XY, animate: false, autoFit: true, opacity: 0.4, marks: false };
        assert.deepStrictEqual(panelChoiceOf(choice), choice);
        assert.deepStrictEqual(panelChoiceOf({ ...ONLY_XY, animate: 'no', autoFit: null, marks: 1 }), ONLY_XY);
        assert.deepStrictEqual(panelChoiceOf({ ...ONLY_XY, opacity: 1.5 }), ONLY_XY);
        assert.deepStrictEqual(panelChoiceOf({ ...ONLY_XY, opacity: '0.5' }), ONLY_XY);
        assert.deepStrictEqual(panelChoiceOf({ ...ONLY_XY, opacity: 0 }), { ...ONLY_XY, opacity: 0 });
        const state = new FakeMemento();
        assert.strictEqual(await rememberPanelChoice(state, FEA_STATIC, { ...ONLY_YZ, marks: false }), true);
        assert.deepStrictEqual(readPanelChoices(state), { [FEA_STATIC]: { ...ONLY_YZ, marks: false } });
    });

    test('only the boxes are kept, whatever else comes with them', () => {
        assert.deepStrictEqual(
            panelChoiceOf({ planes: { xy: true, xz: true, yz: false, xw: true }, axes: false, colour: 'red' }),
            { planes: { xy: true, xz: true, yz: false }, axes: false },
        );
    });

    test("the tabs kept are the 3D view's two and every solved Analysis study, as the renderer has them", async () => {
        assert.deepStrictEqual([...PANEL_TABS], ['3d', 'cam', ...SOLVED_TABS]);
        const state = new FakeMemento();
        assert.strictEqual(await rememberPanelChoice(state, FEA_STATIC, ONLY_XY), true);
        assert.deepStrictEqual(readPanelChoices(state), { [FEA_STATIC]: ONLY_XY });
        // A tab id from before the studies had tabs of their own is not one.
        assert.strictEqual(await rememberPanelChoice(state, 'fea', ONLY_XY), false);
    });

    test('a damaged entry reads as nothing, and its good tabs as themselves', () => {
        const state = new FakeMemento();
        state.values.set(PANEL_CHOICES_KEY, 'not an object');
        assert.deepStrictEqual(readPanelChoices(state), {});
        state.values.set(PANEL_CHOICES_KEY, { [THREE_D]: ONLY_XY, cam: { planes: 'all' }, sim: ONLY_YZ });
        assert.deepStrictEqual(readPanelChoices(state), { [THREE_D]: ONLY_XY });
    });
});
