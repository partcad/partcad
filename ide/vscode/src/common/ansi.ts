//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The ANSI escape sequences a log message can carry, read rather than shown as
// text.
//
// What PartCAD logs is mostly plain, but not all of it: a solver's or a tool's
// own output is passed on as it was written, colours and all, and the terminal
// view draws it so. Everywhere else the extension shows a message the codes would
// be noise - '\x1b[1;31m' in front of every line - so a message is read here into
// spans, each with the style the codes gave it, and each place shows what it can:
// the banners of the Digital Thread draw the colours and the weight
// ('src/webview/banners.ts'), and a notification, which can only show plain text,
// shows the text without them ('stripAnsi').
//
// Only SGR - select graphic rendition, 'ESC [ ... m' - styles anything: the
// weight (bold, dim), italic, underline, strike-through, inverse, and the colour
// of the text and of its background, as one of the 16 colours of the terminal's
// palette, one of xterm's 256, or red, green and blue. Every other sequence moves
// a cursor or names a window, which means nothing in a line of text, and is
// dropped; a hyperlink's ('OSC 8') text is kept, and its target dropped with it.
//
// No DOM and no 'vscode' here: the extension host and the webview both read it.
//

/** A colour the codes name: an index into xterm's 256 (the first 16 are the terminal's palette), or red, green and blue. */
export type AnsiColor = { index: number } | { rgb: [number, number, number] };

/** How a span of text is drawn: what the codes before it left in force. */
export interface AnsiStyle {
    bold?: boolean;
    dim?: boolean;
    italic?: boolean;
    underline?: boolean;
    strike?: boolean;
    inverse?: boolean;
    fg?: AnsiColor;
    bg?: AnsiColor;
}

/** A run of text drawn alike. */
export interface AnsiSpan {
    text: string;
    style: AnsiStyle;
}

// One escape sequence of any kind, whole: CSI ('ESC [' parameters,
// intermediates, a final byte); OSC ('ESC ]'), and DCS, SOS, PM and APC ('ESC P',
// 'ESC X', 'ESC ^', 'ESC _'), each a string up to BEL or 'ESC \'; one with
// intermediates before its final byte ('ESC ( B', the charset 'tput sgr0' ends
// with); and any other two-byte one ('ESC 7', 'ESC c'). Taking only the 'ESC'
// of one would leave the rest of it in the text, as '(B' or a DCS's payload.
const ESCAPE = /\x1b\[([0-?]*)[ -/]*([@-~])|\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[ -/]+[0-~]?|\x1b[0-~]?/g;

/** Whether a text carries any escape sequence at all: most do not, and are shown as they are. */
export function hasAnsi(text: string): boolean {
    return text.includes('\x1b');
}

/** The text without its escape sequences: what a place that cannot draw them shows. */
export function stripAnsi(text: string): string {
    return hasAnsi(text) ? text.replace(ESCAPE, '') : text;
}

/** The text as runs drawn alike, in order; a text with no codes is one run of no style. */
export function parseAnsi(text: string): AnsiSpan[] {
    if (!hasAnsi(text)) {
        return text ? [{ text, style: {} }] : [];
    }
    const spans: AnsiSpan[] = [];
    let style: AnsiStyle = {};
    let at = 0;
    const push = (chunk: string) => {
        if (!chunk) {
            return;
        }
        const last = spans[spans.length - 1];
        if (last !== undefined && sameStyle(last.style, style)) {
            last.text += chunk;
        } else {
            spans.push({ text: chunk, style: { ...style } });
        }
    };
    ESCAPE.lastIndex = 0;
    for (let match = ESCAPE.exec(text); match !== null; match = ESCAPE.exec(text)) {
        push(text.slice(at, match.index));
        at = match.index + match[0].length;
        if (match[2] === 'm') {
            style = applySgr(style, match[1]);
        }
    }
    push(text.slice(at));
    return spans;
}

/** What one SGR sequence's parameters do to the style in force. */
function applySgr(before: AnsiStyle, parameters: string): AnsiStyle {
    const style: AnsiStyle = { ...before };
    // 'ESC [ m' is 'ESC [ 0 m'.
    const codes = parameters === '' ? ['0'] : parameters.split(';');
    for (let i = 0; i < codes.length; i++) {
        const code = codes[i];
        if (code.includes(':')) {
            // The colon form keeps a colour's numbers inside one parameter:
            // '38:2::255:0:0' (a colour space id, often empty) or '38:5:208';
            // and '4:3', a curly underline, which is drawn as an underline.
            const parts = code.split(':');
            const head = Number(parts[0]);
            if (head === 38 || head === 48 || head === 58) {
                const color = colorOf(parts.slice(1), true);
                if (head !== 58 && color !== undefined) {
                    style[head === 38 ? 'fg' : 'bg'] = color;
                }
            } else if (head === 4) {
                style.underline = parts[1] !== '0';
            }
            continue;
        }
        const n = code === '' ? 0 : Number(code);
        if (n === 38 || n === 48 || n === 58) {
            // ';' form: '38;5;208', '38;2;255;0;0' -- the colour's numbers are
            // the parameters that follow, which this one consumes.
            const kind = codes[i + 1];
            const take = kind === '5' ? 2 : kind === '2' ? 4 : 1;
            const color = colorOf(codes.slice(i + 1, i + 1 + take), false);
            i += take;
            if (n !== 58 && color !== undefined) {
                style[n === 38 ? 'fg' : 'bg'] = color;
            }
            continue;
        }
        apply(style, n);
    }
    return style;
}

/** One numeric SGR code, applied in place. */
function apply(style: AnsiStyle, n: number): void {
    if (n === 0) {
        for (const key of Object.keys(style) as (keyof AnsiStyle)[]) {
            delete style[key];
        }
    } else if (n === 1) {
        style.bold = true;
    } else if (n === 2) {
        style.dim = true;
    } else if (n === 3) {
        style.italic = true;
    } else if (n === 4 || n === 21) {
        style.underline = true;
    } else if (n === 7) {
        style.inverse = true;
    } else if (n === 9) {
        style.strike = true;
    } else if (n === 22) {
        delete style.bold;
        delete style.dim;
    } else if (n === 23) {
        delete style.italic;
    } else if (n === 24) {
        delete style.underline;
    } else if (n === 27) {
        delete style.inverse;
    } else if (n === 29) {
        delete style.strike;
    } else if (n >= 30 && n <= 37) {
        style.fg = { index: n - 30 };
    } else if (n === 39) {
        delete style.fg;
    } else if (n >= 40 && n <= 47) {
        style.bg = { index: n - 40 };
    } else if (n === 49) {
        delete style.bg;
    } else if (n >= 90 && n <= 97) {
        style.fg = { index: n - 90 + 8 };
    } else if (n >= 100 && n <= 107) {
        style.bg = { index: n - 100 + 8 };
    }
    // Anything else - blinking, fonts, frames - is not drawn here.
}

/** The colour after a '38'/'48': '5;n' or '2;r;g;b' (with the colon form's colour space id before r, when there). */
function colorOf(parts: string[], colon: boolean): AnsiColor | undefined {
    const [kind, ...rest] = parts;
    if (kind === '5') {
        const index = Number(rest[0]);
        return Number.isInteger(index) && index >= 0 && index <= 255 ? { index } : undefined;
    }
    if (kind === '2') {
        const numbers = colon && rest.length >= 4 ? rest.slice(rest.length - 3) : rest.slice(0, 3);
        const rgb = numbers.map((part) => Number(part));
        if (rgb.length === 3 && rgb.every((value) => Number.isInteger(value) && value >= 0 && value <= 255)) {
            return { rgb: rgb as [number, number, number] };
        }
    }
    return undefined;
}

function sameStyle(a: AnsiStyle, b: AnsiStyle): boolean {
    return JSON.stringify(a) === JSON.stringify(b);
}

/** The names VS Code gives the terminal's 16 colours, which a webview reads as '--vscode-terminal-<name>'. */
const PALETTE_NAMES = [
    'ansiBlack',
    'ansiRed',
    'ansiGreen',
    'ansiYellow',
    'ansiBlue',
    'ansiMagenta',
    'ansiCyan',
    'ansiWhite',
    'ansiBrightBlack',
    'ansiBrightRed',
    'ansiBrightGreen',
    'ansiBrightYellow',
    'ansiBrightBlue',
    'ansiBrightMagenta',
    'ansiBrightCyan',
    'ansiBrightWhite',
];

/** VS Code's own defaults for them (its dark theme), for a page that has no theme's. */
const PALETTE_DEFAULTS = [
    '#000000',
    '#cd3131',
    '#0dbc79',
    '#e5e510',
    '#2472c8',
    '#bc3fbc',
    '#11a8cd',
    '#e5e5e5',
    '#666666',
    '#f14c4c',
    '#23d18b',
    '#f5f543',
    '#3b8eea',
    '#d670d6',
    '#29b8db',
    '#e5e5e5',
];

/**
 * A colour as CSS: the first 16 as the theme's terminal colours, so that a
 * message reads as the terminal view draws it; the rest of xterm's 256 and red,
 * green and blue as what they are.
 */
export function cssColor(color: AnsiColor): string {
    if ('rgb' in color) {
        return `rgb(${color.rgb.join(', ')})`;
    }
    const { index } = color;
    if (index < 16) {
        return `var(--vscode-terminal-${PALETTE_NAMES[index]}, ${PALETTE_DEFAULTS[index]})`;
    }
    if (index < 232) {
        // The 6 x 6 x 6 cube: each step 0, 95, 135, 175, 215, 255.
        const step = (value: number) => (value === 0 ? 0 : 55 + value * 40);
        const cube = index - 16;
        return `rgb(${step(Math.floor(cube / 36))}, ${step(Math.floor(cube / 6) % 6)}, ${step(cube % 6)})`;
    }
    // The greys, from 8 to 238.
    const grey = 8 + (index - 232) * 10;
    return `rgb(${grey}, ${grey}, ${grey})`;
}
