//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The 3D tab's Explode slider: when PartCAD is asked how an assembly comes apart,
// and what the stage is told of the answer. The stage is a stand-in; that the
// items land where 'exploded=true' draws them is PartCAD's offsets, pinned in
// 'tests/partcad/unit/test_assembly_explode.py'.
//

import * as assert from 'assert';

import { Explosion, offsetsFrom, portItemsFrom } from '../../webview/explode';

const TWO = [
    [0, 0, 0],
    [0, 0, 5],
];
const APART = [
    [0, 0, 0],
    [0, 0, 8],
];

function harness() {
    const heard = {
        asked: [] as number[],
        applied: [] as [unknown, number, boolean][],
        settled: 0,
        failed: [] as string[],
    };
    const explosion = new Explosion({
        ask: (token) => heard.asked.push(token),
        apply: (offsets, fraction, moving) => heard.applied.push([offsets, fraction, moving]),
        onSettled: () => (heard.settled += 1),
        onFailed: (error) => heard.failed.push(error),
    });
    return { explosion, heard };
}

suite('The Explode slider', () => {
    test('asks once it is moved, once, and the items catch up with it', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.onStage();
        assert.deepStrictEqual(heard.asked, [], 'a show asks nothing');

        explosion.slide(0.2, false);
        explosion.slide(0.5, false);
        explosion.slide(0.6, true);
        assert.strictEqual(heard.asked.length, 1);
        assert.deepStrictEqual(heard.applied, []);
        assert.strictEqual(heard.settled, 0, 'nothing has been moved yet');

        explosion.answer(heard.asked[0], TWO);
        assert.deepStrictEqual(heard.applied, [[TWO, 0.6, false]]);
        assert.strictEqual(heard.settled, 1);

        explosion.slide(0.7, false);
        assert.strictEqual(heard.asked.length, 1);
        assert.deepStrictEqual(heard.applied[1], [TWO, 0.7, true]);
        assert.strictEqual(heard.settled, 1, 'not while it is dragged');
    });

    test('let go where it started, it asks nothing', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.onStage();
        explosion.slide(0, true);
        assert.deepStrictEqual([heard.asked, heard.applied], [[], []]);
    });

    test('an answer that beats the geometry waits for it', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.slide(1, true);
        explosion.answer(heard.asked[0], TWO);
        assert.deepStrictEqual(heard.applied, [], "what is on the stage is the last show's");
        explosion.onStage();
        assert.deepStrictEqual(heard.applied, [[TWO, 1, false]]);
    });

    test('the same assembly shown again stays apart, by what PartCAD says of it now', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.onStage();
        explosion.slide(0.5, true);
        explosion.answer(heard.asked[0], TWO);

        explosion.show(2, true);
        assert.strictEqual(explosion.fraction, 0.5);
        explosion.onStage();
        assert.deepStrictEqual(heard.applied[1], [TWO, 0.5, false], 'by the offsets it had, meanwhile');
        assert.strictEqual(heard.asked.length, 2);
        explosion.answer(heard.asked[0], TWO);
        assert.strictEqual(heard.applied.length, 2, 'an answer to an older question is dropped');
        explosion.answer(heard.asked[1], APART);
        assert.deepStrictEqual(heard.applied[2], [APART, 0.5, false]);
        assert.strictEqual(heard.settled, 2, 'they came to rest elsewhere: the view follows, if it is to');
    });

    test('the same assembly with an item more waits for the answer about it', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.onStage();
        explosion.slide(0.5, true);
        explosion.answer(heard.asked[0], TWO);
        explosion.show(3, true);
        explosion.onStage();
        assert.strictEqual(heard.applied.length, 1);
        explosion.answer(heard.asked[1], [...TWO, [0, 0, 9]]);
        assert.strictEqual(heard.applied.length, 2);
    });

    test('another object starts whole', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.onStage();
        explosion.slide(0.5, true);
        explosion.show(2, false);
        explosion.onStage();
        explosion.answer(heard.asked[0], TWO);
        assert.strictEqual(explosion.fraction, 0);
        assert.deepStrictEqual(heard.applied, []);
    });

    test('what PartCAD could not say puts the slider back and the items together', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.onStage();
        explosion.slide(0.5, true);
        explosion.answer(heard.asked[0], undefined, 'It is drawn exploded already');
        assert.deepStrictEqual(heard.failed, ['It is drawn exploded already']);
        assert.strictEqual(explosion.fraction, 0);

        // Moved again, it is asked again; an answer about another number of items is none.
        explosion.slide(0.5, true);
        explosion.answer(heard.asked[1], [[0, 0, 0]]);
        assert.match(heard.failed[1], /has changed/);
        assert.deepStrictEqual(heard.applied, []);

        explosion.slide(0.5, true);
        explosion.answer(heard.asked[2], TWO);
        explosion.show(2, true);
        explosion.onStage();
        explosion.answer(heard.asked[3], undefined, 'gone');
        assert.deepStrictEqual(heard.applied[heard.applied.length - 1], [TWO, 0, false]);
    });

    test('offsets are three finite numbers each, or no answer', () => {
        assert.deepStrictEqual(offsetsFrom(TWO), TWO);
        assert.strictEqual(offsetsFrom(undefined), undefined);
        assert.strictEqual(offsetsFrom([[0, 0]]), undefined);
        assert.strictEqual(offsetsFrom([[0, 0, null]]), undefined);
    });

    test('an edit that moves the items has the view fitted again, once it is known how far', () => {
        const { explosion, heard } = harness();
        explosion.show(2, false);
        explosion.onStage();
        explosion.slide(1, true);
        explosion.answer(heard.asked[0], TWO);
        assert.strictEqual(heard.settled, 1);

        explosion.show(2, true);
        explosion.onStage();
        explosion.answer(heard.asked[1], APART);
        assert.strictEqual(heard.settled, 2);

        // The same again - a cut, which keeps the camera still - moves nothing.
        explosion.show(2, true);
        explosion.onStage();
        explosion.answer(heard.asked[2], APART);
        assert.strictEqual(heard.settled, 2);
    });

    test('which port is on which item is read, and what is not that is left out', () => {
        assert.deepStrictEqual([...portItemsFrom({ top: 1, odd: 'x', half: 0.5 })], [['top', 1]]);
        assert.strictEqual(portItemsFrom(undefined).size, 0);
    });
});
