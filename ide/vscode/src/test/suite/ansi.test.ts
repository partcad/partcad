//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The ANSI escape sequences a log message can carry ('src/common/ansi.ts'): read
// into runs drawn alike, which the Digital Thread's card draws in their colours
// and weight, and taken out of the text a notification shows.
//

import * as assert from 'assert';

import { AnsiSpan, cssColor, hasAnsi, parseAnsi, stripAnsi } from '../../common/ansi';

suite('ANSI codes in a log message', () => {
    test('a text with no codes is one run of no style, and is left as it is', () => {
        assert.strictEqual(hasAnsi('plain'), false);
        assert.deepStrictEqual(parseAnsi('plain'), [{ text: 'plain', style: {} }]);
        assert.deepStrictEqual(parseAnsi(''), []);
        assert.strictEqual(stripAnsi('plain'), 'plain');
    });

    test('weight, italic, underline, strike-through and inverse are switched on and off', () => {
        const spans = parseAnsi(
            '\x1b[1mbold\x1b[22m \x1b[2;3mdim italic\x1b[0m \x1b[4;9mlined\x1b[24;29m \x1b[7mswapped\x1b[27m.',
        );
        assert.deepStrictEqual(spans, [
            { text: 'bold', style: { bold: true } },
            { text: ' ', style: {} },
            { text: 'dim italic', style: { dim: true, italic: true } },
            { text: ' ', style: {} },
            { text: 'lined', style: { underline: true, strike: true } },
            { text: ' ', style: {} },
            { text: 'swapped', style: { inverse: true } },
            { text: '.', style: {} },
        ] as AnsiSpan[]);
    });

    test('colours: the 16 of the palette, the 256, and red, green and blue, in either spelling', () => {
        const [red, brightGreen, background, orange, rgb, colon, colonSpace] = parseAnsi(
            '\x1b[31mr\x1b[92mg\x1b[39;44mb\x1b[49;38;5;208mo\x1b[38;2;10;20;30mx\x1b[38:2:1:2:3my\x1b[38:2::4:5:6mz',
        );
        assert.deepStrictEqual(red.style, { fg: { index: 1 } });
        assert.deepStrictEqual(brightGreen.style, { fg: { index: 10 } });
        assert.deepStrictEqual(background.style, { bg: { index: 4 } });
        assert.deepStrictEqual(orange.style, { fg: { index: 208 } });
        assert.deepStrictEqual(rgb.style, { fg: { rgb: [10, 20, 30] } });
        assert.deepStrictEqual(colon.style, { fg: { rgb: [1, 2, 3] } });
        assert.deepStrictEqual(colonSpace.style, { fg: { rgb: [4, 5, 6] } });
    });

    test("'ESC [ m' resets, and a run's style is what was in force when it was written", () => {
        assert.deepStrictEqual(parseAnsi('\x1b[1;31mA\x1b[mB'), [
            { text: 'A', style: { bold: true, fg: { index: 1 } } },
            { text: 'B', style: {} },
        ] as AnsiSpan[]);
        // Codes that change nothing in between do not split a run.
        assert.deepStrictEqual(parseAnsi('\x1b[1mA\x1b[1mB'), [{ text: 'AB', style: { bold: true } }]);
    });

    test("what moves a cursor or names a window is dropped; a hyperlink's text is kept", () => {
        const text =
            '\x1b[2K\x1b[1A\x1b[?25lDone\x1b]0;title\x07 see \x1b]8;;https://partcad.org\x1b\\the docs\x1b]8;;\x1b\\';
        assert.strictEqual(stripAnsi(text), 'Done see the docs');
        assert.deepStrictEqual(parseAnsi(text), [{ text: 'Done see the docs', style: {} }]);
    });

    test('a sequence is taken out whole: a charset, a device control string, a lone escape', () => {
        // 'tput sgr0' writes the charset before the reset, and both go.
        assert.deepStrictEqual(parseAnsi('\x1b[1mbold\x1b(B\x1b[m plain'), [
            { text: 'bold', style: { bold: true } },
            { text: ' plain', style: {} },
        ] as AnsiSpan[]);
        assert.strictEqual(stripAnsi('\x1b(Btext'), 'text');
        assert.strictEqual(stripAnsi('\x1b#8aligned'), 'aligned');
        assert.strictEqual(stripAnsi('\x1bPpayload\x1b\\text'), 'text');
        assert.strictEqual(stripAnsi('\x1b_app\x07after'), 'after');
        assert.strictEqual(stripAnsi('\x1b7saved\x1b8\x1bc'), 'saved');
        assert.strictEqual(stripAnsi('cut off\x1b'), 'cut off');
    });

    test('a colour is the theme terminal colour for the 16, and what it is for the rest', () => {
        assert.strictEqual(cssColor({ index: 1 }), 'var(--vscode-terminal-ansiRed, #cd3131)');
        assert.strictEqual(cssColor({ index: 15 }), 'var(--vscode-terminal-ansiBrightWhite, #e5e5e5)');
        assert.strictEqual(cssColor({ index: 16 }), 'rgb(0, 0, 0)');
        assert.strictEqual(cssColor({ index: 231 }), 'rgb(255, 255, 255)');
        assert.strictEqual(cssColor({ index: 232 }), 'rgb(8, 8, 8)');
        assert.strictEqual(cssColor({ index: 255 }), 'rgb(238, 238, 238)');
        assert.strictEqual(cssColor({ rgb: [1, 2, 3] }), 'rgb(1, 2, 3)');
    });
});
