//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The 2D and Draft tabs: the object rendered to a file, shown, and saved.
//
// Both are one pane of the same shape - what the object is made of down the left,
// the file beside it, and a Save button - because both are the same operation,
// 'pc design render' of one object. What differs is who draws it: the 2D tab asks
// PartCAD's own renderers for a projection, and the Draft tab asks PartCAD's own
// drawing, '//builtin/draft', for a dimensioned sheet. Neither offers a choice of
// file type or of package any more (docs/design/export-and-render.md, 10.1): a
// tab shows one thing, and which type and which package a file is written as is
// chosen where it is saved, in "Save to ..." ('common/saveTo.ts'), from what
// 'output.formats' lists for the object. So the 2D tab's Save floats over the
// picture, as the 3D view's does, and Draft's toolbar is Save alone (decision 22).
//
// The pane down the left is the one the 3D view has, built by the same 'Tree' and
// styled by the same rules, because it is answering the same question. What it
// cannot do here is switch something off on a stage: the picture is made by
// PartCAD and arrives as a file. So the boxes compose a *filter* instead, sent
// with the render, and - on the 2D tab, whose rows include the ports and the
// interfaces - which overlays to draw on top of the projection. This file owns
// the element the tree is drawn into and nothing else about it: who fills it in
// and what a change does are 'viewer.ts'. The 2D tab has the 3D view's callout
// boxes under its tree as well ('labels.ts'), which the picture is asked for
// with as the 'pc render' options they are.
//
// The file is shown the way the browser shows it: a picture through an <img>,
// which pans and zooms ('image.ts'), and which cannot run any script an SVG
// carries. A file type the browser cannot show - a PDF, a DXF - is still a file
// the user asked for, so it can be saved all the same; the pane says so rather
// than pretending there was nothing.
//
// The pane never holds a path. All it says is "save what this tab shows", with
// what it was rendered with; the host asks the daemon for the file, as bytes, and
// the user where to put it.
//

import { el, empty, placeholder, Waiting, waitingLine } from './dom';
import { IMAGE_TYPES, ImageView } from './image';
import { LabelBoxes, Labels, RENDER_LABEL_BOXES } from './labels';
import { RenderData } from './messages';

/** One entry of a drop-down: what is sent, and what the user reads. */
export interface Choice {
    value: string;
    label: string;
    title?: string;
}

export interface RenderViewOptions {
    /**
     * The file type the pane shows: one, picked by the pane - which type a file
     * is saved as is chosen in "Save to ..." (docs/design/export-and-render.md,
     * 10.1), not in a list on the tab. The 2D tab picks it by its style: the
     * SVG of the object's lines, or the PNG of its faces shaded (10.2).
     */
    format: string;
    /**
     * The package that draws it, for a pane drawn by one: PartCAD's own drawing
     * on the Draft tab. Not a choice on the tab: "Drawn by" went with 10.1, and
     * which package writes a file is chosen where the file is saved.
     */
    plugin?: string;
    /**
     * The callout boxes, for a pane whose picture writes them: under the tree,
     * as on the 3D view, and reading and writing the same answer ('labels.ts').
     * The 2D tab's; a drawing package lays out its own, and Draft has none.
     */
    labels?: Labels;
    /**
     * Save floats in the top right corner of the picture, as on the 3D view,
     * rather than in a toolbar: the 2D tab's, whose toolbar went with its
     * "Format" list. Draft's toolbar is Save alone (10.1, decision 22).
     */
    floatingSave?: boolean;
    /** Something the pane shows changed: render again. */
    onChange: () => void;
    /** "Save to ...": what the pane shows, as a file type and to a place the user chooses. */
    onSave: () => void;
}

export class RenderView {
    private readonly save = el('button', 'render-save', 'Save');
    private readonly body = el('div', 'render-body');
    /** What the implementation said beside the file, over it; hidden when it said nothing. */
    private readonly notes = el('div', 'render-notes');
    private readonly controls = el('div', 'controls');
    /**
     * Where the control pane's tree is drawn. Owned here because the pane is
     * part of this one's layout; filled in by 'viewer.ts', which is what knows
     * the object and what a change to a box should do.
     */
    public readonly treeHost = el('div', 'tree');
    /** The callout boxes under the tree, on a pane that has them. */
    public readonly labelBoxes: LabelBoxes | undefined;
    private image: ImageView | undefined;
    private shownFormat: string;
    private readonly drawnBy: string | undefined;

    constructor(pane: HTMLElement, options: RenderViewOptions) {
        this.shownFormat = options.format;
        this.drawnBy = options.plugin;
        pane.classList.add('render');
        this.treeHost.setAttribute('role', 'tree');
        this.controls.appendChild(this.treeHost);
        if (options.labels !== undefined) {
            const host = el('div');
            this.controls.appendChild(host);
            this.labelBoxes = new LabelBoxes(host, options.labels, RENDER_LABEL_BOXES);
        }
        // Hidden until there is an object to list, the way the 3D view's is:
        // with nothing shown it would be an empty list beside an empty picture.
        this.controls.hidden = true;
        pane.appendChild(this.controls);

        const main = el('div', 'render-main');
        this.save.type = 'button';
        this.offerSave(false);
        this.save.addEventListener('click', () => options.onSave());
        if (options.floatingSave) {
            this.save.classList.add('view-save');
            main.classList.add('render-main-floating');
            main.appendChild(this.save);
        } else {
            const header = el('div', 'render-header');
            header.appendChild(this.save);
            main.appendChild(header);
        }
        this.notes.hidden = true;
        main.appendChild(this.notes);
        main.appendChild(this.body);
        pane.appendChild(main);
    }

    /** Show or hide the control pane: there is nothing to list without an object. */
    public offerControls(shown: boolean): void {
        this.controls.hidden = !shown;
    }

    /** The file type the pane shows. */
    public get format(): string {
        return this.shownFormat;
    }

    /**
     * Show another type from the next render on: the 2D tab's SVG, or its PNG
     * where the picture is shaded (10.2). Still one thing, picked by the tab.
     */
    public set format(format: string) {
        this.shownFormat = format;
    }

    /** The package that draws it, on a pane drawn by one. */
    public get plugin(): string | undefined {
        return this.drawnBy;
    }

    /** Whether there is something on screen to save. */
    public get saveable(): boolean {
        return !this.save.disabled;
    }

    /** While a render is on its way, which can be a while. */
    public setBusy(text: Waiting): void {
        this.clear();
        this.body.appendChild(waitingLine(text));
    }

    public showError(message: string): void {
        this.clear();
        this.body.appendChild(el('p', 'error', message));
    }

    public show(data: RenderData): void {
        this.clear();
        this.offerSave(true);
        const warnings = Array.isArray(data.warnings) ? data.warnings.filter((w) => typeof w === 'string' && w) : [];
        for (const warning of warnings) {
            this.notes.appendChild(el('p', 'warning', warning));
        }
        this.notes.hidden = warnings.length === 0;
        const type = IMAGE_TYPES[data.extension];
        if (type !== undefined) {
            this.image = new ImageView(this.body);
            this.image.show(data.content, type, `${data.object} as ${data.format}`);
            return;
        }
        this.body.appendChild(
            placeholder(
                `A .${data.extension} file can't be shown here. Save it, and open it in a program that reads ` +
                    `${data.extension.toUpperCase()} files.`,
            ),
        );
    }

    /** Take the file away, and the Save button with it. */
    private clear(): void {
        this.image?.dispose();
        this.image = undefined;
        empty(this.body);
        empty(this.notes);
        this.notes.hidden = true;
        this.offerSave(false);
    }

    /** Save is there to press once a file is on screen, and says why not until then. */
    private offerSave(ready: boolean): void {
        this.save.disabled = !ready;
        this.save.title = ready
            ? 'Save to ...: what this shows, as a file type and to a place of your choosing'
            : 'Nothing to save yet: there is no picture on screen';
    }
}
