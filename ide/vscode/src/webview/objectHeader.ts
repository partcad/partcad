//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The object header: the row at the very top of the Digital Thread that says
// what is on screen, and the drawer that opens under it.
//
// Left to right: the kind's chip, the path (the package, ':', the name), a
// button that copies the object as 'pc' takes it, a chip per parameter whose
// value is not its default, and at the right the two toggles, Parameters and
// Details. A toggle opens its drawer between this row and the tab strip; one
// drawer is open at a time, and which one is remembered from one object to the
// next, as a strip remembers its tab.
//
// What the row says comes from two places. The kind, the package and the name
// are the show's, so the row is there the moment anything is shown. The
// parameters are the daemon's ('params.object'), asked for on every show, and
// until they are in, the Parameters toggle is disabled and says it is asking.
//
// A toggle that does not apply is disabled and says why in its tooltip, never
// taken away: the row keeps its shape from one object to the next, as the
// strips do for their tabs.
//

import { ParameterDeclaration, differing, objectReference, declaredName } from '../common/objectParams';
import { el, empty } from './dom';
import { KIND_ICONS, KIND_LABELS, KindIcon } from './kindIcons';

/** The two drawers. */
export type Drawer = 'parameters' | 'details';

export const DRAWERS: readonly Drawer[] = ['parameters', 'details'];

/** The kinds of object that take parameters: what is built from a declaration with values. */
export const PARAMETRIC_KINDS = ['part', 'assembly', 'scene', 'sketch', 'interface'];

/** What the header is told about the object on screen. */
export interface HeaderModel {
    kind: string | null;
    package: string | null;
    name: string | null;
    /**
     * The parameters the object declares: undefined while the daemon has not
     * said, and a sentence when it could not.
     */
    declared?: ParameterDeclaration[] | string;
    /** The text of each parameter's value as the object on screen is built ('valueTexts'). */
    applied?: Record<string, string>;
}

/** One toggle as it is drawn: whether it can be pressed, and if not, why. */
export interface ToggleState {
    disabled: boolean;
    /** The tooltip: why it is disabled, or what it opens. */
    hint: string;
    /** On Parameters: how many the object declares, once known. */
    count?: number;
}

const NO_PACKAGE = 'This shape belongs to no package, so there is nothing to ask PartCAD about it';

/** 'A part', 'An assembly', 'Software': the kind as a sentence starts with it. */
export function aKind(kind: string | null | undefined): string {
    const name = kind ?? 'object';
    if (name === 'software') {
        return 'Software';
    }
    return `${/^[aeiou]/.test(name) ? 'An' : 'A'} ${name}`;
}

/** Whether a show is about something the daemon can be asked about: an object of a package, or a package. */
export function isAskable(model: Pick<HeaderModel, 'package' | 'name'>): boolean {
    return Boolean(model.package) && Boolean(model.name);
}

/** What each toggle is for the object on screen. */
export function toggleStates(model: HeaderModel): Record<Drawer, ToggleState> {
    if (!isAskable(model)) {
        return {
            parameters: { disabled: true, hint: NO_PACKAGE },
            details: { disabled: true, hint: NO_PACKAGE },
        };
    }
    const details: ToggleState = { disabled: false, hint: 'What this is, and what pc info says of it' };
    if (!PARAMETRIC_KINDS.includes(model.kind ?? '')) {
        return { parameters: { disabled: true, hint: `${aKind(model.kind)} takes no parameters` }, details };
    }
    const declared = model.declared;
    if (declared === undefined) {
        return { parameters: { disabled: true, hint: 'Asking PartCAD what parameters this declares…' }, details };
    }
    if (typeof declared === 'string') {
        return { parameters: { disabled: true, hint: declared }, details };
    }
    if (declared.length === 0) {
        return {
            parameters: { disabled: true, hint: `This ${model.kind} declares no parameters`, count: 0 },
            details,
        };
    }
    return {
        parameters: { disabled: false, hint: 'Set the parameters this is built with', count: declared.length },
        details,
    };
}

/** The drawer a click on a toggle leaves open: the one clicked, or none when it was the one open. */
export function afterClick(open: Drawer | undefined, clicked: Drawer): Drawer | undefined {
    return open === clicked ? undefined : clicked;
}

/**
 * The drawer drawn for this object: the one remembered, where its toggle
 * applies. One that does not apply is not drawn and stays remembered, so that
 * the next object that has it opens on it.
 */
export function drawnDrawer(remembered: Drawer | undefined, states: Record<Drawer, ToggleState>): Drawer | undefined {
    return remembered !== undefined && !states[remembered].disabled ? remembered : undefined;
}

/** The parameters whose applied value is not the default, as chips say them: 'thickness = 6.5'. */
export function valueChips(model: HeaderModel): { name: string; text: string }[] {
    if (!Array.isArray(model.declared) || model.applied === undefined) {
        return [];
    }
    return Object.entries(differing(model.declared, model.applied)).map(([name, text]) => ({ name, text }));
}

/** The object as 'pc' would take it, parameters included. */
export function referenceOf(model: HeaderModel): string {
    const changed =
        Array.isArray(model.declared) && model.applied !== undefined
            ? differing(model.declared, model.applied)
            : undefined;
    return objectReference(model.kind, model.package, model.name, changed);
}

/** The two halves of the path as the row writes them: the package, muted, and the name, bold. */
export function pathOf(model: HeaderModel): { package: string | undefined; name: string } {
    if (model.kind === 'package') {
        return { package: undefined, name: model.name ?? model.package ?? '' };
    }
    return { package: model.package ?? undefined, name: declaredName(model.name ?? '') };
}

const SVG = 'http://www.w3.org/2000/svg';

/** A kind's icon, drawn in the colour of the text around it. */
export function kindIcon(icon: KindIcon, className: string): Element {
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('class', className);
    svg.setAttribute('viewBox', icon.viewBox);
    svg.setAttribute('aria-hidden', 'true');
    const shape = document.createElementNS(SVG, 'path');
    shape.setAttribute('d', icon.path);
    if (icon.evenOdd) {
        shape.setAttribute('fill-rule', 'evenodd');
        shape.setAttribute('clip-rule', 'evenodd');
    }
    svg.appendChild(shape);
    return svg;
}

/** The codicon 'copy', as the row's copy button draws it. */
export const COPY_ICON: KindIcon = {
    viewBox: '0 0 16 16',
    path: 'M4 4V2.5A1.5 1.5 0 0 1 5.5 1h7A1.5 1.5 0 0 1 14 2.5v8a1.5 1.5 0 0 1-1.5 1.5H12v1.5a1.5 1.5 0 0 1-1.5 1.5h-7A1.5 1.5 0 0 1 2 13.500v-8A1.5 1.5 0 0 1 3.5 4H4Zm1 0h5.500A1.5 1.5 0 0 1 12 5.500V11h.5a.5.5 0 0 0 .5-.5v-8a.5.5 0 0 0-.5-.5h-7a.5.5 0 0 0-.5.5V4ZM3.500 5a.5.5 0 0 0-.5.5v8a.5.5 0 0 0 .5.5h7a.5.5 0 0 0 .5-.5v-8a.5.5 0 0 0-.5-.5h-7Z',
    evenOdd: true,
};

/** The codicon 'chevron-down': a toggle's, turned up while its drawer is open. */
export const CHEVRON_ICON: KindIcon = {
    viewBox: '0 0 16 16',
    path: 'M3.150 5.650a.5.5 0 0 1 .7 0L8 9.790l4.150-4.140a.5.5 0 0 1 .7.7l-4.500 4.500a.5.5 0 0 1-.7 0l-4.500-4.500a.5.5 0 0 1 0-.7Z',
};

export interface HeaderCallbacks {
    /** Put the object on the clipboard, as 'pc' takes it. */
    onCopy(reference: string): void;
    /** The drawer on screen changed: which one is remembered now, and which is drawn. */
    onDrawer(remembered: Drawer | undefined, drawn: Drawer | undefined): void;
}

const LABELS: Record<Drawer, string> = { parameters: 'Parameters', details: 'Details' };

/**
 * The header row, and which drawer is open under it.
 *
 * 'row' is the row's element and 'drawer' the element between it and the tab
 * strip, which holds a pane per drawer ('paneOf'); this shows the pane of the
 * drawer that is open and hides the element when none is.
 */
export class ObjectHeader {
    private model: HeaderModel | undefined;
    private remembered: Drawer | undefined;
    private readonly panes: Record<Drawer, HTMLElement>;
    private readonly toggles = new Map<Drawer, HTMLButtonElement>();

    constructor(
        private readonly row: HTMLElement,
        private readonly drawer: HTMLElement,
        private readonly callbacks: HeaderCallbacks,
        remembered?: Drawer,
    ) {
        this.remembered = remembered;
        this.panes = {
            parameters: drawer.appendChild(el('div', 'object-drawer-pane parameters-drawer')),
            details: drawer.appendChild(el('div', 'object-drawer-pane details-drawer')),
        };
        for (const name of DRAWERS) {
            this.panes[name].hidden = true;
            this.panes[name].id = `object-drawer-${name}`;
        }
        row.hidden = true;
        drawer.hidden = true;
    }

    /** The element a drawer draws itself into. */
    public paneOf(drawer: Drawer): HTMLElement {
        return this.panes[drawer];
    }

    /** The drawer remembered, whether or not the object on screen has it. */
    public get open(): Drawer | undefined {
        return this.remembered;
    }

    /** The drawer drawn: the one remembered, where the object on screen has it. */
    public get drawn(): Drawer | undefined {
        return this.model === undefined ? undefined : drawnDrawer(this.remembered, toggleStates(this.model));
    }

    /** Say what is on screen; nothing, for an empty panel, which has no row. */
    public show(model: HeaderModel | undefined): void {
        const before = this.drawn;
        this.model = model;
        this.render();
        if (this.drawn !== before) {
            this.callbacks.onDrawer(this.remembered, this.drawn);
        }
    }

    /** Open a drawer, as a click on its toggle does when it is closed: what a value chip does. */
    public openDrawer(drawer: Drawer): void {
        if (this.model === undefined || toggleStates(this.model)[drawer].disabled || this.remembered === drawer) {
            return;
        }
        this.press(drawer);
    }

    private press(drawer: Drawer): void {
        this.remembered = afterClick(this.remembered, drawer);
        this.render();
        this.callbacks.onDrawer(this.remembered, this.drawn);
        this.toggles.get(drawer)?.focus();
    }

    private render(): void {
        const model = this.model;
        empty(this.row);
        this.toggles.clear();
        this.row.hidden = model === undefined;
        const drawn = this.drawn;
        for (const name of DRAWERS) {
            this.panes[name].hidden = name !== drawn;
        }
        this.drawer.hidden = drawn === undefined;
        if (model === undefined) {
            return;
        }
        this.row.appendChild(this.chip(model.kind));
        this.row.appendChild(this.path(model));
        const reference = referenceOf(model);
        if (reference) {
            this.row.appendChild(this.copy(reference));
        }
        const chips = this.row.appendChild(el('span', 'object-values'));
        const states = toggleStates(model);
        for (const { name, text } of valueChips(model)) {
            chips.appendChild(this.valueChip(name, text));
        }
        const toggles = this.row.appendChild(el('span', 'object-toggles'));
        for (const name of DRAWERS) {
            toggles.appendChild(this.toggle(name, states[name], drawn === name));
        }
    }

    private chip(kind: string | null): HTMLElement {
        const name = kind ?? '';
        const label = KIND_LABELS[name] ?? name.toUpperCase();
        const chip = el('span', 'object-kind');
        chip.title = label;
        const icon = KIND_ICONS[name];
        if (icon !== undefined) {
            chip.appendChild(kindIcon(icon, 'object-kind-icon'));
        }
        chip.appendChild(el('span', 'object-kind-label', label));
        return chip;
    }

    private path(model: HeaderModel): HTMLElement {
        const said = pathOf(model);
        const path = el('span', 'object-path');
        path.title = said.package === undefined ? said.name : `${said.package}:${said.name}`;
        if (said.package !== undefined) {
            path.appendChild(el('span', 'object-package', said.package));
            path.appendChild(el('span', 'object-colon', ':'));
        }
        path.appendChild(el('span', 'object-name', said.name));
        return path;
    }

    private copy(reference: string): HTMLElement {
        const button = el('button', 'object-copy');
        button.type = 'button';
        button.title = `Copy ${reference}`;
        button.setAttribute('aria-label', `Copy ${reference}`);
        button.appendChild(kindIcon(COPY_ICON, 'object-glyph'));
        button.addEventListener('click', () => this.callbacks.onCopy(reference));
        return button;
    }

    private valueChip(name: string, text: string): HTMLElement {
        const chip = el('button', 'object-value');
        chip.type = 'button';
        chip.title = `${name} is not at its default: open Parameters`;
        chip.appendChild(el('span', 'object-modified'));
        chip.appendChild(el('span', undefined, `${name} = ${text}`));
        chip.addEventListener('click', () => this.openDrawer('parameters'));
        return chip;
    }

    private toggle(drawer: Drawer, state: ToggleState, open: boolean): HTMLElement {
        const button = el('button', `object-toggle${open ? ' open' : ''}`);
        button.type = 'button';
        button.id = `object-toggle-${drawer}`;
        button.title = state.hint;
        button.disabled = state.disabled;
        button.setAttribute('aria-expanded', String(open));
        button.setAttribute('aria-controls', `object-drawer-${drawer}`);
        button.appendChild(el('span', undefined, LABELS[drawer]));
        if (state.count !== undefined && state.count > 0) {
            const badge = button.appendChild(el('span', 'object-badge', String(state.count)));
            badge.title = `${state.count} declared`;
        }
        button.appendChild(kindIcon(CHEVRON_ICON, 'object-chevron'));
        button.addEventListener('click', () => {
            if (!button.disabled) {
                this.press(drawer);
            }
        });
        this.toggles.set(drawer, button);
        return button;
    }
}
