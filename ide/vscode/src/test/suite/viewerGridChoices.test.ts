//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Grid and Axes boxes kept between Digital Threads ('viewer/gridChoices.ts').
//

import * as assert from 'assert';
import * as vscode from 'vscode';

import {
    GRID_CHOICES_KEY,
    GRID_TABS,
    gridChoiceOf,
    readGridChoices,
    rememberGridChoice,
} from '../../viewer/gridChoices';
import { ANALYSIS_TABS } from '../../webview/messages';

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

const ONLY_XY = { planes: { xy: true, xz: false, yz: false }, axes: true };
const ONLY_YZ = { planes: { xy: false, xz: false, yz: true }, axes: false };

suite('Grid and Axes choices', () => {
    test('nothing kept reads as no choices', () => {
        assert.deepStrictEqual(readGridChoices(new FakeMemento()), {});
    });

    test("a tab's choice is kept, and read back beside the other tab's", async () => {
        const state = new FakeMemento();
        assert.strictEqual(await rememberGridChoice(state, '3d', ONLY_XY), true);
        assert.strictEqual(await rememberGridChoice(state, 'cam', ONLY_YZ), true);
        assert.deepStrictEqual(readGridChoices(state), { [THREE_D]: ONLY_XY, cam: ONLY_YZ });

        // Changing one leaves the other as it was.
        await rememberGridChoice(state, '3d', ONLY_YZ);
        assert.deepStrictEqual(readGridChoices(state), { [THREE_D]: ONLY_YZ, cam: ONLY_YZ });
    });

    test('a tab without the boxes, or something that is not a choice, is not kept', async () => {
        const state = new FakeMemento();
        assert.strictEqual(await rememberGridChoice(state, '2d', ONLY_XY), false);
        assert.strictEqual(await rememberGridChoice(state, '3d', { planes: { xy: true }, axes: true }), false);
        assert.strictEqual(await rememberGridChoice(state, '3d', { planes: ONLY_XY.planes, axes: 'yes' }), false);
        assert.strictEqual(await rememberGridChoice(state, '3d', null), false);
        assert.strictEqual(state.values.has(GRID_CHOICES_KEY), false);
    });

    test('only the planes and the axes are kept, whatever else comes with them', () => {
        assert.deepStrictEqual(
            gridChoiceOf({ planes: { xy: true, xz: true, yz: false, xw: true }, axes: false, colour: 'red' }),
            { planes: { xy: true, xz: true, yz: false }, axes: false },
        );
    });

    test("the tabs kept are the 3D view's two and every Analysis tab, as the renderer has them", async () => {
        assert.deepStrictEqual([...GRID_TABS], ['3d', 'cam', ...ANALYSIS_TABS]);
        const state = new FakeMemento();
        assert.strictEqual(await rememberGridChoice(state, 'fea', ONLY_XY), true);
        assert.deepStrictEqual(readGridChoices(state), { fea: ONLY_XY });
    });

    test('a damaged entry reads as nothing, and its good tabs as themselves', () => {
        const state = new FakeMemento();
        state.values.set(GRID_CHOICES_KEY, 'not an object');
        assert.deepStrictEqual(readGridChoices(state), {});
        state.values.set(GRID_CHOICES_KEY, { [THREE_D]: ONLY_XY, cam: { planes: 'all' }, sim: ONLY_YZ });
        assert.deepStrictEqual(readGridChoices(state), { [THREE_D]: ONLY_XY });
    });
});
