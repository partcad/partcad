//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The picture options of a tab PartCAD draws a picture for: how it is drawn,
// on what, how large, and the object turned how before it is looked at.
//
// The 2D tab's, in its view panel between the viewpoint and the section
// (docs/design/export-and-render.md, 10.2): Style, Background, Size and Turn,
// which are 'pc design render --style', '--background', '--size' and '--turn'
// and nothing else - the same four fields a 'render:' file type declares, and
// the same four the daemon's 'render.inline' takes.
//
// Style is the one that decides what is shown. Lines - what a picture is unless
// it says otherwise - is the SVG, which a browser draws at any size and which
// reads no size and no background; Shaded is the PNG. So the tab shows an SVG
// until Shaded is chosen, and each other control works where the type shown
// reads its option: which this group is told, as a sentence for each control
// that does not ('setReadings', from what 'output.formats' says each type reads -
// see 'reads.ts'). A control that does not work keeps what was chosen in it,
// and that is not sent: choosing Shaded again brings back the size chosen for
// the PNG.
//
// The group holds no opinion about what a change means. It reports that one was
// made ('onChange'), once it is settled - a list chosen, a colour picked, a
// field left or Entered - and whoever owns the tab asks for the picture again.
//

import { el } from './dom';
import { ASKING_READS, Reading, TypeReads } from './reads';

/** The four options, by the name of the field each sets. */
export type PictureOption = 'style' | 'background' | 'size' | 'turn';

export const PICTURE_OPTIONS: readonly PictureOption[] = ['style', 'background', 'size', 'turn'];

/** What a picture is asked with: each only where the group says something, and it is read. */
export interface Picture {
    style?: 'lines' | 'shaded';
    /** '#rrggbb'. */
    background?: string;
    /** '<width>x<height>', in pixels. */
    size?: string;
    /** Degrees about the object's own X, Y and Z. */
    turn?: [number, number, number];
}

/** The type a picture of a style is shown as: the SVG of an object's lines, or the PNG of its faces shaded. */
export function pictureFormat(style: 'lines' | 'shaded'): string {
    return style === 'shaded' ? 'png' : 'svg';
}

/**
 * Which of the picture options work on a picture of 'style', as 'reads' - what
 * 'output.formats' said the object's types read - says: every one waiting while
 * that is not known yet. Where the SVG is shown, the PNG is the shaded picture:
 * what reads a style, and - where the SVG does not - what reads a background or
 * a size, which a control that does not work says, with how to show it.
 */
export function pictureReadings(
    reads: TypeReads | undefined,
    style: 'lines' | 'shaded',
): Record<PictureOption, Reading> {
    if (reads === undefined) {
        return { style: ASKING_READS, background: ASKING_READS, size: ASKING_READS, turn: ASKING_READS };
    }
    const format = pictureFormat(style);
    const shaded = pictureFormat('shaded');
    const instead = format === shaded ? undefined : { type: shaded, how: 'choose Shaded to show it' };
    return {
        style: reads.reading(shaded, 'style'),
        background: reads.reading(format, 'background', instead),
        size: reads.reading(format, 'size', instead),
        turn: reads.reading(format, 'turn', instead),
    };
}

/** What each control says while it works: what it does. */
const TITLES: Readonly<Record<PictureOption, string>> = {
    style: "style: Lines, the object's edges - an SVG - or Shaded, its faces lit and coloured - a PNG",
    background: 'background: what the picture is drawn on',
    size: 'size: how many pixels wide and high the picture is',
    turn: "turn: degrees about the object's own X, Y and Z, before it is looked at",
};

/** The sizes offered by name, each as every reader of 'size' takes it: '<width>x<height>'. */
export const SIZES: readonly { value: string; label: string }[] = [
    { value: '', label: 'As its type says' },
    { value: '854x480', label: '480p, 854 × 480' },
    { value: '1280x720', label: '720p, 1280 × 720' },
    { value: '1920x1080', label: '1080p, 1920 × 1080' },
    { value: '1080x1080', label: 'Square, 1080 × 1080' },
    { value: '3840x2160', label: '4K, 3840 × 2160' },
];

/** The entry of the size list that takes a size typed in. */
const CUSTOM = 'custom';

/** A size typed in, as '<width>x<height>', or undefined for one that is not one. */
export function sizeOf(text: string): string | undefined {
    const match = /^\s*(\d{1,5})\s*[x×*]\s*(\d{1,5})\s*$/i.exec(text);
    if (match === null) {
        return undefined;
    }
    const [width, height] = [Number(match[1]), Number(match[2])];
    return width > 0 && height > 0 ? `${width}x${height}` : undefined;
}

/** The picture's default background, as the colour control shows it while nothing is chosen: PartCAD's, white. */
const DEFAULT_SWATCH = '#ffffff';

export class PictureControls {
    public readonly element = el('div', 'view-group view-picture');
    private readonly reset = el('button', 'view-reset', 'Reset');
    private readonly rows = {} as Record<PictureOption, HTMLElement>;
    private readonly styleSelect = el('select', 'view-picture-style');
    private readonly swatch = el('input', 'view-picture-swatch');
    private readonly backgroundSaid = el('span', 'view-picture-said');
    private readonly backgroundReset = el('button', 'view-reset view-picture-default', 'Default');
    private readonly sizeSelect = el('select', 'view-picture-size');
    private readonly sizeTyped = el('input', 'view-picture-typed');
    private readonly turns: HTMLInputElement[] = [];
    private chosen: Picture = {};
    private readings: Record<PictureOption, Reading> = { style: true, background: true, size: true, turn: true };

    constructor(private readonly onChange: () => void) {
        const heading = el('div', 'view-heading');
        const start = el('span', 'view-heading-start');
        start.appendChild(el('span', 'view-title', 'Picture'));
        const end = el('span', 'view-buttons');
        this.reset.type = 'button';
        this.reset.title = 'Back to what the file type says: its style, its background, its size, and no turn';
        this.reset.addEventListener('click', () => {
            this.chosen = {};
            this.draw();
            this.onChange();
        });
        end.appendChild(this.reset);
        heading.append(start, end);
        this.element.appendChild(heading);

        // Style: Lines or Shaded, which is an SVG or a PNG.
        for (const [value, label] of [
            ['lines', 'Lines'],
            ['shaded', 'Shaded'],
        ] as const) {
            const option = el('option', undefined, label);
            option.value = value;
            this.styleSelect.appendChild(option);
        }
        this.styleSelect.setAttribute('aria-label', 'Style');
        this.styleSelect.addEventListener('change', () => {
            this.chosen.style = this.styleSelect.value === 'shaded' ? 'shaded' : undefined;
            this.onChange();
        });
        this.rows.style = this.row('Style', this.styleSelect);

        // Background: a colour, or the type's own.
        this.swatch.type = 'color';
        this.swatch.setAttribute('aria-label', 'Background');
        this.swatch.addEventListener('change', () => {
            this.chosen.background = this.swatch.value.toLowerCase();
            this.draw();
            this.onChange();
        });
        this.backgroundReset.type = 'button';
        this.backgroundReset.title = "The file type's own background";
        this.backgroundReset.addEventListener('click', () => {
            if (this.chosen.background !== undefined) {
                delete this.chosen.background;
                this.draw();
                this.onChange();
            }
        });
        this.rows.background = this.row('Background', this.swatch, this.backgroundSaid, this.backgroundReset);

        // Size: by name, or typed in.
        for (const size of [...SIZES, { value: CUSTOM, label: 'Typed in…' }]) {
            const option = el('option', undefined, size.label);
            option.value = size.value;
            this.sizeSelect.appendChild(option);
        }
        this.sizeSelect.setAttribute('aria-label', 'Size');
        this.sizeSelect.addEventListener('change', () => {
            if (this.sizeSelect.value === CUSTOM) {
                // Nothing changes until a size is typed.
                this.sizeTyped.hidden = false;
                this.sizeTyped.value = this.chosen.size ?? '';
                this.sizeTyped.focus?.();
                return;
            }
            this.chosen.size = this.sizeSelect.value || undefined;
            this.draw();
            this.onChange();
        });
        this.sizeTyped.type = 'text';
        this.sizeTyped.spellcheck = false;
        this.sizeTyped.placeholder = '1600x900';
        this.sizeTyped.setAttribute('aria-label', 'Size, typed in');
        this.sizeTyped.title = 'Width x height, in pixels';
        this.sizeTyped.addEventListener('change', () => {
            const size = sizeOf(this.sizeTyped.value);
            this.sizeTyped.classList.toggle('invalid', size === undefined);
            if (size === undefined || size === this.chosen.size) {
                return;
            }
            this.chosen.size = size;
            this.draw();
            this.onChange();
        });
        this.rows.size = this.row('Size', this.sizeSelect, this.sizeTyped);

        // Turn: degrees about X, Y and Z.
        const turn = el('span', 'view-picture-turn');
        for (const axis of ['X', 'Y', 'Z']) {
            const input = el('input', 'view-picture-degrees');
            input.type = 'number';
            input.step = '15';
            input.value = '0';
            input.setAttribute('aria-label', `Turn about ${axis}, in degrees`);
            input.title = `Degrees about the object's own ${axis}`;
            input.addEventListener('change', () => this.turned());
            this.turns.push(input);
            turn.append(el('span', 'view-picture-axis', axis), input);
        }
        this.rows.turn = this.row('Turn', turn);

        this.draw();
    }

    /**
     * What the picture is asked with: what was chosen in each control that
     * works on what is shown, and nothing of one that does not.
     */
    public get current(): Picture {
        const picture: Picture = {};
        for (const option of PICTURE_OPTIONS) {
            const value = this.chosen[option];
            if (value !== undefined && this.readings[option] === true) {
                (picture as Record<string, unknown>)[option] = value;
            }
        }
        return picture;
    }

    /** The style chosen, whether or not anything shown reads it: what decides the type shown. */
    public get style(): 'lines' | 'shaded' {
        return this.chosen.style ?? 'lines';
    }

    /** Which controls work on what is shown; one that does not says why. */
    public setReadings(readings: Record<PictureOption, Reading>): void {
        this.readings = { ...readings };
        this.draw();
    }

    /** The object changed: a turn is of the object it was chosen for. The rest is how pictures are drawn, and stays. */
    public forgetTurn(): void {
        delete this.chosen.turn;
        this.draw();
    }

    private row(label: string, ...controls: HTMLElement[]): HTMLElement {
        const row = el('div', 'view-field view-picture-row');
        const holder = el('span', 'view-picture-controls');
        holder.append(...controls);
        row.append(el('span', 'view-field-label', label), holder);
        this.element.appendChild(row);
        return row;
    }

    private turned(): void {
        const degrees = this.turns.map((input) => Number(input.value));
        const valid = degrees.every((value) => Number.isFinite(value));
        this.turns.forEach((input, i) => input.classList.toggle('invalid', !Number.isFinite(degrees[i])));
        if (!valid) {
            return;
        }
        const turn = degrees.every((value) => value === 0) ? undefined : (degrees as [number, number, number]);
        if (JSON.stringify(turn) === JSON.stringify(this.chosen.turn)) {
            return;
        }
        if (turn === undefined) {
            delete this.chosen.turn;
        } else {
            this.chosen.turn = turn;
        }
        this.onChange();
    }

    /** Every control as what is chosen says, enabled where it works, and saying why where it does not. */
    private draw(): void {
        this.styleSelect.value = this.style;
        this.swatch.value = this.chosen.background ?? DEFAULT_SWATCH;
        this.backgroundSaid.textContent = this.chosen.background ?? 'Its own';
        const named = SIZES.find((size) => size.value === (this.chosen.size ?? ''));
        this.sizeSelect.value = named !== undefined ? named.value : CUSTOM;
        this.sizeTyped.hidden = named !== undefined;
        if (named === undefined) {
            this.sizeTyped.value = this.chosen.size ?? '';
        }
        this.sizeTyped.classList.remove('invalid');
        this.turns.forEach((input, i) => {
            input.value = String(this.chosen.turn?.[i] ?? 0);
            input.classList.remove('invalid');
        });
        const controls: Record<PictureOption, HTMLElement[]> = {
            style: [this.styleSelect],
            background: [this.swatch, this.backgroundReset],
            size: [this.sizeSelect, this.sizeTyped],
            turn: this.turns,
        };
        for (const option of PICTURE_OPTIONS) {
            const reading = this.readings[option];
            const works = reading === true;
            for (const control of controls[option]) {
                // Default has nothing to put back while nothing is chosen.
                const idle = control === this.backgroundReset && this.chosen.background === undefined;
                (control as HTMLInputElement).disabled = !works || idle;
            }
            this.rows[option].classList.toggle('disabled', !works);
            this.rows[option].title = works ? TITLES[option] : reading;
        }
        this.reset.disabled = Object.keys(this.chosen).length === 0;
    }
}
