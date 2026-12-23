//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The callout boxes at the bottom of the 3D and 2D tabs' control pane: which of
// six things are written on the object as callouts.
//
// * "Component names" and "Component prices" put one callout on every component -
//   every part, wherever the object places it - with a row for each of the two
//   that is ticked: its name over its price.
// * "Materials" puts one on every cluster of a material, naming it: the faces of
//   one material, of one part or of several, that touch or are closer than the
//   user's 'materialClusterDistance' (ten millimetres unless it says otherwise).
//   One per cluster rather than one per face or per part, so that a frame of
//   twelve steel tubes says "steel" once.
// * "Port names" and "Interface names" write the names of the ports and of the
//   interface instances that are drawn. On by default, because a port drawn with
//   no name is a frame nobody can find in an ASSY file, and the 2D tab's picture
//   always wrote them.
// * "Comments" puts one on every thread of comments the objects drawn carry -
//   on the face or the edge of a part it is about, on the link of an assembly -
//   and makes a click on the model start a thread there, and a click on a
//   thread answer it (see 'comments.ts'). The 3D view's alone: a comment is
//   something to read and to answer, and the 2D tab's picture is a file PartCAD
//   made, which nobody clicks into ('RENDER_LABEL_BOXES').
//
// None of the five puts anything on a thing the tree above does not draw: a
// callout belongs to what it is pinned to, so the box that hides a part hides its
// callout and a port that is not drawn has no name written beside it - and a
// cluster of a material is called out while the tree draws any part of it. The
// boxes say *what* is written; the tree says *on what*.
//
// The answer is one for the two tabs, for the reason the tree's is ('Selection'):
// how somebody wants the object annotated is the same question on both, and a box
// cleared on one is cleared on the other. Unlike the tree's, it is kept from one
// object to the next - it says nothing about any one object - the way the
// Metadata box is.
//
// What a box does differs between the tabs exactly as the tree's boxes do. The 3D
// view writes the callouts itself ('scene.ts'); the 2D tab's picture is made by
// PartCAD, so the boxes are sent with the render as the 'pc render' options they
// are ('renderOptions'). The two write a component's name by one rule
// ('componentName' in 'callouts.ts', and its Python twin in 'render_svg.py').
//
// Free of three.js, so that it can be tested outside a browser.
//

import { el, empty, Waiting } from './dom';

/** The five boxes, as what they say. */
export interface LabelChoices {
    componentNames: boolean;
    componentPrices: boolean;
    materials: boolean;
    portNames: boolean;
    interfaceNames: boolean;
    comments: boolean;
}

export type LabelKey = keyof LabelChoices;

/** What the boxes start out as: the names of what is drawn, and nothing about the components. */
export const LABEL_DEFAULTS: Readonly<LabelChoices> = {
    componentNames: false,
    componentPrices: false,
    materials: false,
    portNames: true,
    interfaceNames: true,
    comments: false,
};

/** The boxes, in the order they are listed, with what each one is called and what it does. */
export const LABEL_BOXES: readonly { key: LabelKey; label: string; title: string }[] = [
    {
        key: 'componentNames',
        label: 'Component names',
        title: 'A callout on every component that is drawn, with its name (pc design render --with-component-names)',
    },
    {
        key: 'componentPrices',
        label: 'Component prices',
        title:
            'A callout on every component that is drawn, with its share of what the object costs to buy - the ' +
            'cheapest quote of each thing to order, as the Buy tab finds it (pc design render --with-component-prices)',
    },
    {
        key: 'materials',
        label: 'Materials',
        title:
            'A callout on every cluster of a material that is drawn, naming it: the faces of one material that ' +
            'touch or are closer than materialClusterDistance in the user configuration, 10 mm unless it says ' +
            'otherwise (pc design render --with-materials)',
    },
    {
        key: 'portNames',
        label: 'Port names',
        title: 'The name of every port that is drawn (pc design render --without-port-names to leave them off)',
    },
    {
        key: 'interfaceNames',
        label: 'Interface names',
        title: 'The name of every interface that is drawn (pc design render --without-interface-names to leave them off)',
    },
    {
        key: 'comments',
        label: 'Comments',
        title:
            'A callout on every thread of comments the objects drawn carry (pc comment list). While ticked, click ' +
            'a face or an edge of a part, or a part of an assembly, to start a thread about it, and click a thread ' +
            'to answer it - written into partcad.yaml, signed with git config user.name',
    },
];

/** The boxes the 2D tab's control pane has: every one but Comments, which is the 3D view's alone. */
export const RENDER_LABEL_BOXES: readonly { key: LabelKey; label: string; title: string }[] = LABEL_BOXES.filter(
    ({ key }) => key !== 'comments',
);

/**
 * What the boxes say, for both tabs.
 *
 * A store the widgets consult rather than something each of them owns, for the
 * reason 'Selection' is one: the two tabs show one answer.
 */
export class Labels {
    private choices: LabelChoices = { ...LABEL_DEFAULTS };
    private readonly listeners: ((key: LabelKey) => void)[] = [];

    /** A copy of what the boxes say. */
    public get current(): LabelChoices {
        return { ...this.choices };
    }

    public get(key: LabelKey): boolean {
        return this.choices[key];
    }

    /** Record one box, and tell everybody showing it - unless it said that already. */
    public set(key: LabelKey, value: boolean): void {
        if (this.choices[key] === value) {
            return;
        }
        this.choices[key] = value;
        this.listeners.forEach((listener) => listener(key));
    }

    /**
     * Be told when a box changes, and which.
     *
     * The listener re-reads the store; it must not write to it, or two widgets
     * would answer each other forever.
     */
    public onChange(listener: (key: LabelKey) => void): void {
        this.listeners.push(listener);
    }
}

/**
 * The boxes, drawn into one tab's control pane under its tree: 'boxes' says which.
 *
 * Every tab's boxes read and write the one 'Labels', so ticking one on the 3D
 * view ticks it on the 2D tab as well; and a line under them says what came of
 * the prices, the materials and the comments, on the tab that asks for them
 * itself ('setNote'), one line for each. While one is being asked for, the
 * line is a 'working' one, which is never drawn: what PartCAD is doing is said
 * by the banners of the panel.
 */
export class LabelBoxes {
    private readonly boxes = new Map<LabelKey, HTMLInputElement>();
    private readonly note: HTMLElement;
    /** Where the boxes' 'working' lines are put, apart from the note, which hides when it has nothing to say. */
    private readonly working: HTMLElement;
    private readonly notes = new Map<LabelKey, Waiting>();

    constructor(
        host: HTMLElement,
        labels: Labels,
        private readonly drawnBoxes: readonly { key: LabelKey; label: string; title: string }[] = LABEL_BOXES,
    ) {
        host.classList.add('viewer-controls', 'label-controls');
        host.setAttribute('role', 'group');
        host.setAttribute('aria-label', 'Callouts');
        for (const { key, label, title } of drawnBoxes) {
            const row = el('label', 'control-label');
            row.title = title;
            const box = el('input');
            box.type = 'checkbox';
            box.checked = labels.get(key);
            box.addEventListener('change', () => labels.set(key, box.checked));
            row.append(box, document.createTextNode(` ${label}`));
            host.appendChild(row);
            this.boxes.set(key, box);
        }
        this.note = el('div', 'label-note');
        this.note.hidden = true;
        host.appendChild(this.note);
        // Not inside the note, which is hidden while it has nothing to say.
        this.working = el('div', 'label-working');
        host.appendChild(this.working);
        // Another tab changed one: show it. Reading only, so this cannot loop
        // back into the store.
        labels.onChange((key) => {
            const box = this.boxes.get(key);
            if (box !== undefined) {
                box.checked = labels.get(key);
            }
        });
    }

    /**
     * Say what one box's answer is doing - being asked for ('working'), or why
     * there is none - or nothing. A line per box, in the order the boxes are
     * listed, so that the prices and the materials, asked at once, do not write
     * over each other.
     */
    public setNote(text: Waiting | undefined, key: LabelKey = 'componentPrices'): void {
        if (text === undefined) {
            this.notes.delete(key);
        } else {
            this.notes.set(key, text);
        }
        const said = this.drawnBoxes.map((box) => this.notes.get(box.key)).filter((line) => line !== undefined);
        const lines = said.filter((line) => typeof line === 'string');
        this.note.textContent = lines.join('\n');
        this.note.hidden = lines.length === 0;
        empty(this.working);
        for (const line of said) {
            if (typeof line !== 'string') {
                this.working.appendChild(line);
            }
        }
    }
}

/**
 * The boxes as a render request carries them: the 'pc render' options they are.
 *
 * The two components' boxes and the materials' are sent when ticked and the two
 * names' boxes when cleared, which is when each says something a render does
 * not do anyway - so a picture asked for with the boxes as they start is asked
 * for in exactly the words it always was, and a daemon from before them is
 * asked nothing it does not know.
 */
export function renderOptions(choices: LabelChoices): {
    withComponentNames?: boolean;
    withComponentPrices?: boolean;
    withMaterials?: boolean;
    withPortNames?: boolean;
    withInterfaceNames?: boolean;
} {
    return {
        ...(choices.componentNames ? { withComponentNames: true } : {}),
        ...(choices.componentPrices ? { withComponentPrices: true } : {}),
        ...(choices.materials ? { withMaterials: true } : {}),
        ...(choices.portNames ? {} : { withPortNames: false }),
        ...(choices.interfaceNames ? {} : { withInterfaceNames: false }),
    };
}
