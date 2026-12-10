//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The colour behind the 3D view, for a renderer that has to paint it itself.
//
// The GPU renderers draw into a canvas that is transparent where nothing is,
// and the browser lays it over the editor's background. The painter
// ('painter.ts') cannot leave that to the browser: it multiplies what is behind
// a clear face by what the face lets through, and over a transparent pixel that
// product is the tint itself, opaque - clear glass with nothing behind it was
// painted white. So it starts each frame from this colour instead, and is
// opaque; where the page gives no opaque colour, it stays transparent as it
// was. Nothing is imported, so the extension host's tests can import it (see
// 'viewerBackground.test.ts').
//

/** A colour as three bytes, red, green and blue, 0-255. */
export type Rgb = [number, number, number];

/**
 * '[red, green, blue]' of a CSS colour, or undefined where it is not an opaque
 * one this reads.
 *
 * What a computed style gives ('rgb(30, 30, 30)', 'rgba(30, 30, 30, 1)', 'rgb(30
 * 30 30)') and what VS Code's theme variables are ('#1e1e1e', '#1e1e1eff',
 * '#111'). A colour that is see-through, or written any other way, is undefined:
 * the view is then left transparent rather than laid over a guess.
 */
export function opaqueRgb(css: string | null | undefined): Rgb | undefined {
    const text = (css ?? '').trim().toLowerCase();
    const hex = /^#([0-9a-f]{3,8})$/.exec(text);
    if (hex) {
        let digits = hex[1];
        if (digits.length === 3 || digits.length === 4) {
            digits = digits.replace(/./g, (digit) => digit + digit);
        }
        if (digits.length !== 6 && digits.length !== 8) {
            return undefined;
        }
        if (digits.length === 8 && digits.slice(6) !== 'ff') {
            return undefined;
        }
        return [0, 2, 4].map((at) => parseInt(digits.slice(at, at + 2), 16)) as Rgb;
    }
    const functional = /^rgba?\(([^)]*)\)$/.exec(text);
    if (!functional) {
        return undefined;
    }
    const parts = functional[1]
        .split(/[\s,/]+/)
        .filter((part) => part !== '')
        // A percentage is of 255 for a channel and of 1 for the alpha.
        .map((part, at) => (part.endsWith('%') ? (parseFloat(part) / 100) * (at < 3 ? 255 : 1) : parseFloat(part)));
    if (parts.length < 3 || parts.length > 4 || parts.some((part) => !Number.isFinite(part))) {
        return undefined;
    }
    if (parts.length === 4 && parts[3] < 1) {
        return undefined;
    }
    return parts.slice(0, 3).map((part) => Math.round(Math.min(255, Math.max(0, part)))) as Rgb;
}

/**
 * The colour the 3D view is drawn over, or undefined where the page says none.
 *
 * The page's own, where its body or its root has an opaque one; else the
 * editor's, which is what a webview panel - the Digital Thread is one - is laid
 * over, and which VS Code says as a variable on the page's root. Asked for every
 * frame, so that a change of theme is drawn with the next one.
 */
export function panelBackground(): Rgb | undefined {
    if (typeof document === 'undefined' || document.body === null) {
        return undefined;
    }
    const root = getComputedStyle(document.documentElement);
    return (
        opaqueRgb(getComputedStyle(document.body).backgroundColor) ??
        opaqueRgb(root.backgroundColor) ??
        opaqueRgb(root.getPropertyValue('--vscode-editor-background'))
    );
}

/**
 * '[red, green, blue]' of any opaque CSS colour as this page reads it - a name,
 * 'hsl()', 'lab()', whatever the browser knows - or undefined. A 2D canvas
 * takes a CSS colour as its fill style and gives back its own spelling of it,
 * '#rrggbb' for an opaque sRGB one; what it cannot read it ignores, which
 * leaves the fill style as it was. A colour of another space it spells in that
 * space ('lab(29 39 20)', 'color(display-p3 1 0 0)'), so that one is drawn, and
 * its pixel read back: in sRGB, and see-through if the colour was.
 */
export function pageRgb(css: string): Rgb | undefined {
    if (typeof document === 'undefined') {
        return undefined;
    }
    const canvas = document.createElement('canvas');
    canvas.width = 1;
    canvas.height = 1;
    const context = canvas.getContext('2d');
    if (context === null) {
        return undefined;
    }
    const sentinel = '#010203';
    context.fillStyle = sentinel;
    context.fillStyle = css;
    const read = String(context.fillStyle);
    if (read === sentinel && opaqueRgb(css)?.join() !== '1,2,3') {
        return undefined;
    }
    if (/^#[0-9a-f]{6}$/i.test(read) || /^rgba?\(/i.test(read)) {
        return opaqueRgb(read);
    }
    context.fillRect(0, 0, 1, 1);
    const [red, green, blue, alpha] = context.getImageData(0, 0, 1, 1).data;
    return alpha === 255 ? [red, green, blue] : undefined;
}
