//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The colour the fallback renderers lay the 3D view over ('background.ts'), as
// a computed style and VS Code's theme variables say it.
//

import * as assert from 'assert';

import { opaqueRgb, panelBackground } from '../../webview/background';

suite('The colour behind the 3D view', () => {
    test('a computed style is read, however the browser writes it', () => {
        assert.deepStrictEqual(opaqueRgb('rgb(30, 30, 30)'), [30, 30, 30]);
        assert.deepStrictEqual(opaqueRgb('rgba(255, 255, 255, 1)'), [255, 255, 255]);
        assert.deepStrictEqual(opaqueRgb('rgb(30 31 32)'), [30, 31, 32]);
        assert.deepStrictEqual(opaqueRgb('rgb(30 31 32 / 100%)'), [30, 31, 32]);
        assert.deepStrictEqual(opaqueRgb('rgb(100%, 0%, 50%)'), [255, 0, 128]);
        assert.deepStrictEqual(opaqueRgb('  RGB(1, 2, 3)  '), [1, 2, 3]);
    });

    test("a theme's colour is read as VS Code writes it", () => {
        assert.deepStrictEqual(opaqueRgb('#1e1e1e'), [30, 30, 30]);
        assert.deepStrictEqual(opaqueRgb('#1E1E1EFF'), [30, 30, 30]);
        assert.deepStrictEqual(opaqueRgb('#fff'), [255, 255, 255]);
        assert.deepStrictEqual(opaqueRgb('#fffF'), [255, 255, 255]);
    });

    test('a see-through colour, or none, is no background: the view is left transparent', () => {
        // What a webview's body computes to: VS Code leaves it transparent.
        assert.strictEqual(opaqueRgb('rgba(0, 0, 0, 0)'), undefined);
        assert.strictEqual(opaqueRgb('rgb(30 30 30 / 50%)'), undefined);
        assert.strictEqual(opaqueRgb('rgba(30, 30, 30, 0.5)'), undefined);
        assert.strictEqual(opaqueRgb('#1e1e1e80'), undefined);
        assert.strictEqual(opaqueRgb('#fff8'), undefined);
        assert.strictEqual(opaqueRgb('transparent'), undefined);
        assert.strictEqual(opaqueRgb('red'), undefined);
        assert.strictEqual(opaqueRgb('#12345'), undefined);
        assert.strictEqual(opaqueRgb('rgb(1, 2)'), undefined);
        assert.strictEqual(opaqueRgb(''), undefined);
        assert.strictEqual(opaqueRgb(undefined), undefined);
        assert.strictEqual(opaqueRgb(null), undefined);
    });

    test('with no page, there is no background to ask', () => {
        assert.strictEqual(panelBackground(), undefined);
    });
});
