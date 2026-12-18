//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the Analysis tabs let a reader choose of a result beside its model
// (docs/design/export-and-render.md, 10.2 item 4): which field is coloured,
// over which range, drawn deformed by how much, at which step or mode - and
// "Play", a mode swinging or the steps played, as a video.
//
// Each choice is a question to 'cae.render', never a run: the model is
// coloured again from the run's record, as 'pc cae render -t glb --field ...'
// colours it, and "Play" is its 'webm'. What there is to choose is the
// result's own ('choices', from the drawing process that read it), and each
// control is enabled by what its file type reads ('output.formats', 7.2): a
// 'glb' that reads no '--step' has no step to pick, and says so on the control
// rather than the tab deciding it.
//

import { el, empty } from './dom';
import { CaeChoices, CaeScale } from './messages';
import { Reading, TypeReads } from './reads';

/** What a choice asks 'cae.render' for: the file type, and the field, step, range and deformation to draw. */
/** What the deformation says it does, while it can be set. */
export const DEFORMATION_TITLE = "Drawn deformed: the displacement times this ('pc cae render --deformation')";

export interface CaeDrawAsk {
    format: string;
    field?: string;
    step?: number;
    range?: string;
    deformation?: number;
    /**
     * The section the result is cut to, as the view panel's sliders say it
     * ('sectionRequest'): a choice made while it is cut is drawn cut, keeping
     * the scale (review D9). Never with a video, which is of the whole result.
     */
    section?: Record<string, [number, number]>;
}

/** The type a choice is drawn as, and the one "Play" is. */
export const MODEL_TYPE = 'glb';
export const PLAY_TYPE = 'webm';

/** What a control says while what its type reads is not known. */
export const ASKING = 'Asking PartCAD what the model of a result can be drawn with…';

/** Whether 'option' can be chosen of a result drawn as 'type': true, or why not, in words. */
export function controlReading(reads: TypeReads | undefined, type: string, option: string): Reading {
    if (reads === undefined) {
        return ASKING;
    }
    if (reads.listed && reads.entry(type) === undefined) {
        // Listed are the result's render types, and this is none of them. An
        // answer that lists none is a daemon that could not say, which takes
        // nothing away (see 'TypeReads').
        return `No '${type}' render of an analysis's result is listed, so there is nothing to draw it with`;
    }
    return reads.reading(type, option);
}

/** The range as '--range' takes it: 'auto', 'allowable', or '<low>:<high>'. */
export function rangeOf(how: string, low: string, high: string): string | undefined {
    if (how === 'auto' || how === 'allowable') {
        return how;
    }
    const a = Number(low);
    const b = Number(high);
    if (low.trim() === '' || high.trim() === '' || !Number.isFinite(a) || !Number.isFinite(b) || b <= a) {
        return undefined;
    }
    return `${a}:${b}`;
}

/**
 * The controls, drawn into a host of their own: built for one result's
 * choices and scale, and asking through 'onAsk' whenever one of them is
 * changed - with every control's value, so that each answer is the whole
 * picture asked for.
 */
export class CaeControls {
    private readonly field = el('select', 'cae-control-field');
    private readonly step = el('select', 'cae-control-step');
    private readonly range = el('select', 'cae-control-range');
    private readonly low = el('input', 'cae-control-low');
    private readonly high = el('input', 'cae-control-high');
    private readonly deformation = el('input', 'cae-control-deformation');
    private readonly play = el('button', 'render-save cae-control-play');
    private readonly note = el('div', 'cae-control-note');
    private choices: CaeChoices | undefined;
    private reads: TypeReads | undefined;
    /** Whether "Play" is showing the video: it says "Stop" then. */
    private playing = false;

    constructor(
        private readonly host: HTMLElement,
        private readonly onAsk: (ask: CaeDrawAsk) => void,
        private readonly onStop: () => void,
    ) {}

    /** Draw the controls for a result's choices, set to its scale; nothing for a result that offers none. */
    public show(choices: CaeChoices | null | undefined, scale: CaeScale | null | undefined, reads?: TypeReads): void {
        empty(this.host);
        this.choices = choices && choices.fields.length > 0 ? choices : undefined;
        this.reads = reads;
        this.playing = false;
        this.host.hidden = this.choices === undefined;
        if (this.choices === undefined) {
            return;
        }
        const fields = this.choices.fields;
        empty(this.field);
        for (const found of fields) {
            const option = el('option', undefined, found.unit ? `${found.quantity} (${found.unit})` : found.quantity);
            option.value = found.field;
            this.field.appendChild(option);
        }
        this.field.value = scale?.field && fields.some((f) => f.field === scale.field) ? scale.field : fields[0].field;
        this.fillSteps(scale?.step);
        empty(this.range);
        for (const [value, label] of [
            ['auto', 'Its own range'],
            ['allowable', 'Up to its limit'],
            ['given', 'From … to …'],
        ]) {
            const option = el('option', undefined, label);
            option.value = value;
            this.range.appendChild(option);
        }
        this.range.value = scale?.range === 'allowable' || scale?.range === 'given' ? scale.range : 'auto';
        for (const [input, value, label] of [
            [this.low, scale?.low, 'From'],
            [this.high, scale?.high, 'To'],
        ] as const) {
            input.type = 'number';
            input.step = 'any';
            input.placeholder = label;
            input.value = typeof value === 'number' && Number.isFinite(value) ? String(value) : '';
        }
        this.deformation.type = 'number';
        this.deformation.step = 'any';
        this.deformation.min = '0';
        this.deformation.placeholder = 'Undeformed';
        this.deformation.title = DEFORMATION_TITLE;
        this.deformation.value = typeof scale?.deformation === 'number' ? String(scale.deformation) : '';

        const row = (label: string, ...controls: HTMLElement[]) => {
            const line = el('label', 'cae-control');
            line.appendChild(el('span', 'cae-control-label', label));
            for (const control of controls) {
                line.appendChild(control);
            }
            this.host.appendChild(line);
            return line;
        };
        this.host.appendChild(el('div', 'cae-side-heading', 'Draw'));
        row('Field', this.field);
        const stepRow = row('Step', this.step);
        stepRow.hidden = !this.manySteps();
        row('Range', this.range, this.low, this.high);
        const deformRow = row('Deformation', this.deformation);
        deformRow.hidden = !this.choices.deformable;
        this.play.textContent = 'Play';
        this.host.appendChild(this.play);
        this.host.appendChild(this.note);

        this.field.onchange = () => {
            this.fillSteps(undefined);
            stepRow.hidden = !this.manySteps();
            this.ask(MODEL_TYPE);
        };
        this.step.onchange = () => this.ask(MODEL_TYPE);
        this.range.onchange = () => {
            this.givenShown();
            if (this.range.value !== 'given' || this.asked().range !== undefined) {
                this.ask(MODEL_TYPE);
            }
        };
        for (const input of [this.low, this.high]) {
            input.onchange = () => {
                if (this.asked().range !== undefined) {
                    this.ask(MODEL_TYPE);
                }
            };
        }
        this.deformation.onchange = () => this.ask(MODEL_TYPE);
        this.play.onclick = () => {
            if (this.playing) {
                this.stopped();
                this.onStop();
            } else {
                // "Stop" from the moment it is pressed: what stops the video
                // being drawn as much as the video playing (review D8).
                this.started();
                this.ask(PLAY_TYPE);
            }
        };
        this.givenShown();
        this.enable();
    }

    /** What its types read is known now (or, undefined, still being asked): each control enabled by it. */
    public setReads(reads: TypeReads | undefined): void {
        this.reads = reads;
        this.enable();
    }

    /** Say what is being drawn, or what came of it; nothing clears it. */
    public say(text: string | undefined): void {
        this.note.textContent = text ?? '';
        this.note.hidden = !text;
    }

    /** The video is asked for, or on screen: "Play" says "Stop". */
    public started(): void {
        this.playing = true;
        this.play.textContent = 'Stop';
    }

    /** The model is on screen again, or the video asked for will not come. */
    public stopped(): void {
        this.playing = false;
        this.play.textContent = 'Play';
    }

    /** Every control's value, as 'cae.render' takes it. */
    public asked(): Omit<CaeDrawAsk, 'format'> {
        const field = this.field.value || undefined;
        const step = this.step.value === '' ? undefined : Number(this.step.value);
        const range = rangeOf(this.range.value, this.low.value, this.high.value);
        const deformed = Number(this.deformation.value);
        return {
            field,
            step: step !== undefined && Number.isInteger(step) ? step : undefined,
            range: range === 'auto' ? undefined : range,
            deformation:
                this.deformation.value.trim() !== '' && Number.isFinite(deformed) && deformed > 0
                    ? deformed
                    : undefined,
        };
    }

    private ask(format: string): void {
        const asked = this.asked();
        // Only what its type reads is sent: an option it does not read would
        // be said and left out by the daemon, and the picture is the same.
        const sent: CaeDrawAsk = { format };
        for (const [option, value] of Object.entries(asked)) {
            if (value !== undefined && controlReading(this.reads, format, option) === true) {
                (sent as unknown as Record<string, unknown>)[option] = value;
            }
        }
        this.onAsk(sent);
    }

    private fillSteps(said: string | undefined): void {
        empty(this.step);
        const found = this.choices?.fields.find((f) => f.field === this.field.value);
        const steps = found?.steps ?? [];
        if (steps.length > 1 && !steps.some((step) => step.said !== null && step.said === said)) {
            // The step drawn is none listed - or, of another field, none asked
            // yet: the type's own choice, which '--step' left out is.
            const unasked = el('option', undefined, said ? `${said} (as drawn)` : 'As the run drew it');
            unasked.value = '';
            this.step.appendChild(unasked);
        }
        for (const step of steps) {
            const option = el('option', undefined, step.said ?? `Step ${step.number}`);
            option.value = String(step.number);
            this.step.appendChild(option);
        }
        const chosen = found?.steps.find((step) => step.said !== null && step.said === said);
        if (chosen !== undefined) {
            this.step.value = String(chosen.number);
        }
    }

    /** Whether the field chosen has more than one step to pick from. */
    private manySteps(): boolean {
        return (this.choices?.fields.find((f) => f.field === this.field.value)?.steps.length ?? 0) > 1;
    }

    private givenShown(): void {
        const given = this.range.value === 'given';
        this.low.hidden = !given;
        this.high.hidden = !given;
    }

    private enable(): void {
        for (const [control, option] of [
            [this.field, 'field'],
            [this.step, 'step'],
            [this.range, 'range'],
            [this.low, 'range'],
            [this.high, 'range'],
            [this.deformation, 'deformation'],
        ] as const) {
            const reading = controlReading(this.reads, MODEL_TYPE, option);
            control.disabled = reading !== true;
            // Enabled, a control says what it does, where it says anything
            // (review D14: the deformation's was erased here); disabled, why.
            control.title = reading === true ? (control === this.deformation ? DEFORMATION_TITLE : '') : reading;
        }
        const playing =
            this.reads === undefined
                ? ASKING
                : !this.reads.listed || this.reads.entry(PLAY_TYPE) !== undefined
                  ? true
                  : undefined;
        this.play.disabled = playing !== true;
        this.play.title =
            playing === true
                ? 'The mode swinging, or the steps played, drawn by PartCAD as a video'
                : (playing ?? `No '${PLAY_TYPE}' render of an analysis's result is listed`);
    }
}
