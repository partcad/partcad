//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Parameters drawer: a cell per parameter the object declares, each with
// the control its declaration calls for, and Apply.
//
// The declarations are the daemon's ('params.object': type, default, bounds,
// enum, desc), not a reading of the configuration made here, and the values a
// field starts from are the ones the object on screen was built with (the
// show's 'params').
//
// **Nothing is shown again until Apply is pressed, or Enter in a field.** Apply
// shows the object with the values in the fields, as the Explorer shows one,
// and the drawer stays open. Values are sent as typed and read by the daemon:
// nothing is parsed or held to its bounds here beyond what the controls
// themselves do.
//
// The grid is not rebuilt for an answer equal to the one on screen: every show
// asks again, and somebody may be typing.
//

import {
    ParameterControl,
    ParameterDeclaration,
    assignments,
    controlOf,
    defaultTexts,
    differingFields,
    sameValue,
    typeLine,
    valueText,
    valueTexts,
} from '../common/objectParams';
import { Waiting, el, empty, waitingLine } from './dom';

export interface ParametersCallbacks {
    /** Show the object again with these values: what differs from the defaults, each as typed. */
    onApply(values: Record<string, string | boolean | unknown[]>): void;
}

/** The line under the grid: how many fields are not at their defaults. */
export function statusLine(declared: readonly ParameterDeclaration[], texts: Readonly<Record<string, string>>): string {
    const settable = declared.filter((each) => each.type !== 'array').length;
    const changed = Object.keys(differingFields(declared, texts)).length;
    if (changed === 0) {
        return settable === 1 ? 'It is at its default' : `All ${settable} are at their defaults`;
    }
    return `${changed} of ${settable} ${changed === 1 ? 'differs' : 'differ'} from the defaults`;
}

/** Whether the fields hold anything other than what the object on screen was built with. */
export function isPending(
    declared: readonly ParameterDeclaration[],
    texts: Readonly<Record<string, string>>,
    applied: Readonly<Record<string, string>>,
): boolean {
    return declared.some(
        (each) => each.type !== 'array' && !sameValue(each.type, texts[each.name], applied[each.name]),
    );
}

/** The step of a number control: whole numbers for an 'int', anything for a 'float'. */
function stepOf(declaration: ParameterDeclaration): string {
    return declaration.type === 'int' ? '1' : 'any';
}

/** One field as the drawer keeps it: how its control is read and set. */
interface Field {
    declaration: ParameterDeclaration;
    control: ParameterControl;
    cell: HTMLElement;
    set(text: string): void;
    reset: HTMLButtonElement;
}

export class ParametersDrawer {
    private declared: ParameterDeclaration[] = [];
    private texts: Record<string, string> = {};
    private applied: Record<string, string> = {};
    /** The values the object on screen was built with, as the show carried them: an array's is sent back as it came. */
    private shownWith: Record<string, unknown> | undefined;
    private defaults: Record<string, string> = {};
    private grid: HTMLFieldSetElement | undefined;
    private fields: Field[] = [];
    private drawn: string | undefined;
    private applying = false;
    private status: HTMLElement | undefined;
    private applyButton: HTMLButtonElement | undefined;
    private resetAll: HTMLButtonElement | undefined;
    private failure: string | undefined;

    constructor(
        private readonly root: HTMLElement,
        private readonly callbacks: ParametersCallbacks,
    ) {}

    /** What each field holds now, by parameter: what 'pc ide state' reports, applied or not. */
    public get values(): Record<string, string> {
        return { ...this.texts };
    }

    public setBusy(text: Waiting): void {
        this.forget();
        this.root.appendChild(waitingLine(text));
    }

    public showError(text: string): void {
        this.forget();
        this.root.appendChild(el('p', 'error', text));
    }

    private forget(): void {
        empty(this.root);
        this.drawn = undefined;
        this.declared = [];
        this.fields = [];
        this.texts = {};
        this.applied = {};
        this.applying = false;
        this.failure = undefined;
    }

    /**
     * Draw the parameters of 'object' -- its declarations, and the values it is
     * built with. The same answer as the one on screen draws nothing, so that
     * what is being typed is not taken away; another one starts the fields from it.
     */
    public show(object: string, declared: ParameterDeclaration[], applied: Record<string, unknown> | undefined): void {
        const appliedTexts = valueTexts(declared, applied);
        const key = JSON.stringify([object, declared, appliedTexts]);
        // Kept even when nothing is drawn again: two lists can be written
        // alike, and the one Apply sends back is the one shown with now.
        this.shownWith = applied;
        if (key === this.drawn) {
            return;
        }
        this.drawn = key;
        this.declared = declared;
        this.applied = appliedTexts;
        this.defaults = defaultTexts(declared);
        this.texts = { ...appliedTexts };
        this.applying = false;
        this.failure = undefined;
        this.draw();
    }

    /** The show Apply asked for has been made, or could not be: the button is let go, and a failure said. */
    public applyDone(error?: string): void {
        if (!this.applying) {
            // Drawn again since, for another object or other values: nothing here waits for it.
            return;
        }
        this.applying = false;
        this.failure = error;
        this.update();
    }

    private draw(): void {
        empty(this.root);
        this.fields = [];
        // A fieldset, so that every control in it is disabled at once while a
        // show is on its way: what is typed then would be lost to its values.
        const grid = this.root.appendChild(el('fieldset', 'parameters-grid'));
        this.grid = grid;
        for (const declaration of this.declared) {
            const field = this.field(declaration);
            this.fields.push(field);
            grid.appendChild(field.cell);
        }
        const foot = this.root.appendChild(el('div', 'parameters-foot'));
        this.status = foot.appendChild(el('span', 'parameters-status'));
        this.status.setAttribute('role', 'status');
        this.resetAll = foot.appendChild(el('button', 'requirements-button small secondary', 'Reset all to defaults'));
        this.resetAll.type = 'button';
        this.resetAll.title = 'Put every field back to its default; Apply then shows the object with them';
        this.resetAll.addEventListener('click', () => {
            for (const field of this.fields) {
                if (field.control !== 'array') {
                    this.change(field, this.defaults[field.declaration.name], true);
                }
            }
        });
        this.applyButton = foot.appendChild(el('button', 'requirements-button small parameters-apply', 'Apply'));
        this.applyButton.type = 'button';
        this.applyButton.addEventListener('click', () => this.apply());
        this.update();
    }

    /** Show the object with what the fields hold, where that is not what it is shown with. */
    private apply(): void {
        if (this.applying || !isPending(this.declared, this.texts, this.applied)) {
            return;
        }
        this.applying = true;
        this.failure = undefined;
        this.update();
        this.callbacks.onApply(assignments(this.declared, this.texts, this.shownWith));
    }

    /** A field was set, by the reader or by a reset: keep it, and say what follows from it. */
    private change(field: Field, text: string, redraw = false): void {
        this.texts[field.declaration.name] = text;
        if (redraw) {
            field.set(text);
        }
        this.update();
    }

    /** The marks, the line and the buttons, as the fields now stand. */
    private update(): void {
        for (const field of this.fields) {
            const name = field.declaration.name;
            const modified =
                field.control !== 'array' && !sameValue(field.declaration.type, this.texts[name], this.defaults[name]);
            field.cell.className = `parameter${modified ? ' modified' : ''}`;
            field.reset.hidden = !modified;
        }
        const pending = isPending(this.declared, this.texts, this.applied);
        if (this.status !== undefined) {
            this.status.textContent = this.failure ?? statusLine(this.declared, this.texts);
            this.status.className = `parameters-status${this.failure ? ' error' : ''}`;
        }
        if (this.applyButton !== undefined) {
            this.applyButton.disabled = this.applying || !pending;
            this.applyButton.textContent = this.applying ? 'Applying…' : 'Apply';
            this.applyButton.title = pending
                ? 'Show the object with these values (Enter in a field does the same)'
                : 'Nothing differs from what is shown';
        }
        if (this.resetAll !== undefined) {
            this.resetAll.disabled =
                this.applying || Object.keys(differingFields(this.declared, this.texts)).length === 0;
        }
        if (this.grid !== undefined) {
            this.grid.disabled = this.applying;
        }
    }

    private field(declaration: ParameterDeclaration): Field {
        const control = controlOf(declaration);
        const cell = el('div', 'parameter');
        const head = cell.appendChild(el('div', 'parameter-head'));
        const dot = head.appendChild(el('span', 'object-modified parameter-dot'));
        dot.title = 'Not at its default';
        const name = head.appendChild(el('span', 'parameter-name', declaration.name));
        const reset = head.appendChild(el('button', 'parameter-reset', 'Reset'));
        reset.type = 'button';
        reset.hidden = true;
        reset.title = `Put ${declaration.name} back to ${valueText(declaration.type, declaration.default) || 'nothing'}`;
        reset.setAttribute('aria-label', `Reset ${declaration.name} to its default`);
        if (declaration.desc) {
            cell.title = declaration.desc;
            name.title = declaration.desc;
        }
        cell.appendChild(el('div', 'parameter-type', typeLine(declaration)));
        const field: Field = { declaration, control, cell, set: () => undefined, reset };
        reset.addEventListener('click', () => this.change(field, this.defaults[declaration.name], true));
        const body = cell.appendChild(el('div', `parameter-control ${control}`));
        field.set = this.control(field, body);
        field.set(this.texts[declaration.name] ?? '');
        return field;
    }

    /** Build a field's control in 'body', and answer what sets it to a text. */
    private control(field: Field, body: HTMLElement): (text: string) => void {
        const { declaration, control } = field;
        const label = declaration.name;
        const onEnter = (input: HTMLElement) =>
            input.addEventListener('keydown', (event) => {
                // Not while a text is being composed: Enter then commits the composition.
                if ((event as KeyboardEvent).key === 'Enter' && !(event as KeyboardEvent).isComposing) {
                    event.preventDefault();
                    this.apply();
                }
            });
        if (control === 'array') {
            const shown = body.appendChild(el('span', 'parameter-array'));
            body.appendChild(el('span', 'parameter-note', 'A list: edited in the declaration'));
            return (text) => (shown.textContent = text || '(empty)');
        }
        if (control === 'checkbox') {
            const wrap = body.appendChild(el('label', 'parameter-check'));
            const box = wrap.appendChild(el('input'));
            box.type = 'checkbox';
            box.setAttribute('aria-label', label);
            const said = wrap.appendChild(el('span'));
            const say = () => (said.textContent = box.checked ? 'true' : 'false');
            box.addEventListener('change', () => {
                say();
                this.change(field, box.checked ? 'true' : 'false');
            });
            onEnter(box);
            return (text) => {
                box.checked = text === 'true';
                say();
            };
        }
        if (control === 'segmented') {
            const group = body.appendChild(el('div', 'parameter-segments'));
            group.setAttribute('role', 'radiogroup');
            group.setAttribute('aria-label', label);
            const buttons = (declaration.enum ?? []).map((value) => {
                const text = valueText(declaration.type, value);
                const button = group.appendChild(el('button', 'parameter-segment', text));
                button.type = 'button';
                button.setAttribute('role', 'radio');
                button.addEventListener('click', () => {
                    choose(text);
                    this.change(field, text);
                });
                onEnter(button);
                return { text, button };
            });
            const choose = (text: string) => {
                for (const each of buttons) {
                    const chosen = each.text === text;
                    each.button.className = `parameter-segment${chosen ? ' chosen' : ''}`;
                    each.button.setAttribute('aria-checked', String(chosen));
                }
            };
            return choose;
        }
        if (control === 'select') {
            const select = body.appendChild(el('select'));
            select.setAttribute('aria-label', label);
            for (const value of declaration.enum ?? []) {
                const text = valueText(declaration.type, value);
                const option = select.appendChild(el('option', undefined, text));
                option.value = text;
            }
            select.addEventListener('change', () => this.change(field, select.value));
            onEnter(select);
            return (text) => (select.value = text);
        }
        const input = el('input');
        input.setAttribute('aria-label', label);
        input.spellcheck = false;
        onEnter(input);
        if (control === 'slider') {
            const slider = body.appendChild(el('input'));
            slider.type = 'range';
            slider.min = String(declaration.min);
            slider.max = String(declaration.max);
            slider.step = stepOf(declaration);
            slider.setAttribute('aria-label', `${label}, as a slider`);
            input.type = 'number';
            input.min = String(declaration.min);
            input.max = String(declaration.max);
            input.step = stepOf(declaration);
            body.appendChild(input);
            // Kept in step: each says what the other was set to.
            slider.addEventListener('input', () => {
                input.value = valueText(declaration.type, slider.value);
                this.change(field, input.value);
            });
            input.addEventListener('input', () => {
                slider.value = input.value;
                this.change(field, input.value);
            });
            onEnter(slider);
            return (text) => {
                input.value = text;
                slider.value = text;
            };
        }
        if (control === 'number') {
            input.type = 'number';
            input.step = '1';
            if (typeof declaration.min === 'number') {
                input.min = String(declaration.min);
            }
            if (typeof declaration.max === 'number') {
                input.max = String(declaration.max);
            }
        } else {
            input.type = 'text';
            if (control === 'decimal') {
                input.setAttribute('inputmode', 'decimal');
                input.setAttribute('pattern', '-?[0-9]*[.,]?[0-9]*');
            }
        }
        body.appendChild(input);
        input.addEventListener('input', () => this.change(field, input.value));
        return (text) => (input.value = text);
    }
}
