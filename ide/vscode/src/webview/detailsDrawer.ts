//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Details drawer: what the object on screen is, as its declaration says it,
// and beside that what 'pc info' says about it as it is shown.
//
// The left column is a list of properties, drawn from the daemon's
// 'describe.object' -- the declaration as its package's listing describes it --
// so it is the same whether the object was opened from the Explorer or by name
// ('pc ide view', a link in Contents). Its Type row is the list of types the
// object can be converted into, or the type and why it cannot be: which is the
// host's to say ('conversions.ts'), and what a choice does is its too
// ('convertObject.ts').
//
// The right column is the text 'info.object' answers with 'data', under the
// command that prints it. Asked the first time the drawer is open for an
// object, and again when it is shown with other values.
//

import { Waiting, el, empty, waitingLine } from './dom';
import { ObjectDescription, ObjectInfo } from './messages';

/** The kinds that have no Requirements tab, and so say their description here. */
export const DESCRIBED_HERE = ['interface', 'color', 'material', 'finish'];

/** What each kind is called in the list. */
export const KIND_NAMES: Record<string, string> = {
    part: 'Part',
    assembly: 'Assembly',
    scene: 'Scene',
    sketch: 'Sketch',
    interface: 'Interface',
    software: 'Software',
    package: 'Package',
    color: 'Colour',
    material: 'Material',
    finish: 'Finish',
};

/** What a click on a row's value does. */
export type RowAction =
    { open: 'package'; package: string } | { open: 'source'; path: string } | { open: 'declaration' };

/** One row of the list. */
export interface PropertyRow {
    label: string;
    text: string;
    action?: RowAction;
    /** On the Type row: the types to choose from. */
    options?: string[];
    /** Under the value: why the type cannot be changed here. */
    note?: string;
    /** A long text, wrapped on lines of its own: a description. */
    wide?: boolean;
}

function text(value: unknown): string | undefined {
    if (typeof value === 'string') {
        return value.trim() || undefined;
    }
    return typeof value === 'number' ? String(value) : undefined;
}

/** The rows of the list for an object, in the order they are drawn. */
export function propertyRows(data: ObjectDescription): PropertyRow[] {
    const { kind, config } = data;
    const rows: PropertyRow[] = [{ label: 'Kind', text: KIND_NAMES[kind] ?? kind }];
    const type = text(data.type);
    const change = data.typeChange;
    if (change !== undefined && 'options' in change && type !== undefined) {
        rows.push({ label: 'Type', text: type, options: change.options });
    } else if (type !== undefined && kind !== 'interface') {
        const reason = change !== undefined && 'reason' in change ? change.reason : undefined;
        rows.push({ label: 'Type', text: type, note: reason || undefined });
    }
    if (kind === 'package') {
        const parent = text(data.package);
        if (parent !== undefined) {
            rows.push({ label: 'Parent', text: parent, action: { open: 'package', package: parent } });
        }
        const git = text(config.importUrl) ?? text(config.url);
        if (type === 'git' && git !== undefined) {
            rows.push({ label: 'Git', text: git });
        }
    } else if (data.package) {
        rows.push({ label: 'Package', text: data.package, action: { open: 'package', package: data.package } });
    }
    const file = text(config.item_path);
    if (kind === 'software') {
        // The file itself - a firmware image, a binary - and nothing an editor opens.
        const path = file ?? text(config.path);
        if (path !== undefined) {
            rows.push({ label: 'Path', text: path });
        }
        const hash = text(config.fileHash);
        if (hash !== undefined) {
            rows.push({ label: 'Hash', text: hash });
        }
    } else if (file !== undefined && kind !== 'package') {
        rows.push({ label: 'Source', text: file, action: { open: 'source', path: file } });
    }
    const declaredIn = text(data.declared_in);
    if (declaredIn !== undefined) {
        rows.push({ label: 'Declared in', text: declaredIn, action: { open: 'declaration' } });
    }
    if (type === 'alias' || type === 'enrich') {
        const target = text(config.target) ?? text(config.source_resolved) ?? text(config.source);
        if (target !== undefined) {
            rows.push({ label: 'Target', text: target });
        }
        const targetPackage = text(config.package);
        if (targetPackage !== undefined) {
            rows.push({ label: 'Target package', text: targetPackage });
        }
    }
    const display = text(config.display);
    if (display !== undefined) {
        rows.push({ label: 'Display', text: display });
    }
    if (['color', 'material', 'finish'].includes(kind) && typeof config.manufacturable === 'boolean') {
        rows.push({ label: 'Manufacturable', text: config.manufacturable ? 'yes' : 'no (display only)' });
    }
    const desc = text(data.desc) ?? text(config.desc);
    if (DESCRIBED_HERE.includes(kind) && desc !== undefined) {
        rows.push({ label: 'Description', text: desc, wide: true });
    }
    return rows;
}

/** The rows as 'pc ide state' reports them: label to the text in it. */
export function propertiesOf(rows: readonly PropertyRow[]): Record<string, string> {
    const said: Record<string, string> = {};
    for (const row of rows) {
        said[row.label] = row.text;
    }
    return said;
}

export interface DetailsCallbacks {
    /** Convert the object into another type: asked, and made, by the host. */
    onChangeType(to: string): void;
    onOpenPackage(name: string): void;
    onOpenSource(path: string): void;
    onOpenDeclaration(): void;
    onCopy(text: string): void;
}

export class DetailsDrawer {
    private readonly list: HTMLElement;
    private readonly info: HTMLElement;
    private rows: PropertyRow[] = [];
    private typeSelect: HTMLSelectElement | undefined;
    private type: string | undefined;

    constructor(
        root: HTMLElement,
        private readonly callbacks: DetailsCallbacks,
    ) {
        this.list = root.appendChild(el('div', 'details-properties'));
        this.info = root.appendChild(el('div', 'details-info'));
    }

    /** The rows of the list, label to text: what 'pc ide state' reports. */
    public get properties(): Record<string, string> {
        return propertiesOf(this.rows);
    }

    public setBusy(text: Waiting): void {
        this.rows = [];
        this.typeSelect = undefined;
        empty(this.list);
        this.list.appendChild(waitingLine(text));
    }

    public showError(text: string): void {
        this.rows = [];
        this.typeSelect = undefined;
        empty(this.list);
        this.list.appendChild(el('p', 'error', text));
    }

    /** Draw what the object is. */
    public show(data: ObjectDescription): void {
        this.rows = propertyRows(data);
        this.type = data.type ?? undefined;
        this.typeSelect = undefined;
        empty(this.list);
        const table = this.list.appendChild(el('dl', 'details-list'));
        for (const row of this.rows) {
            table.appendChild(el('dt', undefined, row.label));
            table.appendChild(this.value(row));
        }
    }

    /**
     * A type was picked from the list and nothing was converted -- declined,
     * refused or failed: the list goes back to the type the object has.
     */
    public typeUnchanged(value: string | undefined): void {
        if (this.typeSelect !== undefined) {
            this.typeSelect.value = value ?? this.type ?? this.typeSelect.value;
            this.typeSelect.disabled = false;
        }
    }

    private value(row: PropertyRow): HTMLElement {
        const cell = el('dd', row.wide ? 'wide' : undefined);
        if (row.options !== undefined) {
            const select = cell.appendChild(el('select', 'details-type'));
            select.title = 'Convert this into another type';
            select.setAttribute('aria-label', 'Type');
            for (const option of row.options) {
                const item = select.appendChild(el('option', undefined, option));
                item.value = option;
            }
            select.value = row.text;
            select.addEventListener('change', () => {
                if (select.value === this.type) {
                    return;
                }
                // Until the host says how it ended: converted, the object is
                // shown again; not, the list is put back ('typeUnchanged').
                select.disabled = true;
                this.callbacks.onChangeType(select.value);
            });
            this.typeSelect = select;
            return cell;
        }
        const action = row.action;
        if (action === undefined) {
            cell.appendChild(el('span', undefined, row.text));
        } else {
            const link = cell.appendChild(el('button', 'details-link', row.text));
            link.type = 'button';
            link.title =
                action.open === 'package'
                    ? `Open ${action.package}`
                    : action.open === 'source'
                      ? 'Open the file'
                      : 'Go to the declaration';
            link.addEventListener('click', () => {
                if (action.open === 'package') {
                    this.callbacks.onOpenPackage(action.package);
                } else if (action.open === 'source') {
                    this.callbacks.onOpenSource(action.path);
                } else {
                    this.callbacks.onOpenDeclaration();
                }
            });
        }
        if (row.note) {
            cell.appendChild(el('div', 'details-note', row.note));
        }
        return cell;
    }

    /** What the info box says while it has no answer: that it waits, or why there is none. */
    public setInfoBusy(text: Waiting): void {
        empty(this.info);
        this.info.appendChild(waitingLine(text));
    }

    public showInfoError(text: string): void {
        empty(this.info);
        this.info.appendChild(el('p', 'error', text));
    }

    /** Draw what 'pc info' says, under the command that says it. */
    public showInfo(data: ObjectInfo): void {
        empty(this.info);
        const head = this.info.appendChild(el('div', 'details-command'));
        head.appendChild(el('code', undefined, data.command));
        const copy = head.appendChild(el('button', 'requirements-button small secondary', 'Copy'));
        copy.type = 'button';
        copy.title = 'Copy the command';
        copy.addEventListener('click', () => this.callbacks.onCopy(data.command));
        const said = [data.text, ...(data.errors ?? [])].filter((part) => part).join('\n');
        const box = this.info.appendChild(el('pre', 'details-text', said || 'PartCAD says nothing about this.'));
        box.tabIndex = 0;
    }
}
