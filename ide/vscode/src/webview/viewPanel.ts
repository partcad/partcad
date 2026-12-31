//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The view panel: how the object on a tab is looked at, down the right of every
// tab that shows one - 3D, 2D and Draft, each analysis, and Simulation.
//
// Top to bottom:
//
//   * the orientation gizmo ('gizmo.ts'), which turns the view;
//   * a button per axis view - X, -X, Y, -Y, Z, -Z - each looking along that
//     axis from that end, as 'pc render --view' names them (see 'viewpoint.ts');
//   * where the view is looked at from, as the three vectors a 'render:' section
//     says it with - Origin, Up and, where the view has one to move, Target -
//     each a field that can be typed into, copied out of and pasted into; with
//     Reset, back to the view the tab starts with, and - on a view with a camera
//     of its own to move, which says so with 'onFit' - Fit, which brings the
//     whole model into view from where it is looked at now. Beside its heading,
//     how the view is drawn: Orthographic, Isometric or Perspective ('Projection'
//     in 'viewpoint.ts'). Isometric is a corner as well as a projection, so
//     choosing it turns the view there, and turning the view off it makes it
//     Orthographic again - which is what it is still drawn in;
//   * on a tab whose picture PartCAD draws to options of its own, those options
//     ('picture.ts': the 2D tab's style, background, size and turn);
//   * a section slider per axis, X, Y and Z, each two-ended: its ends start at
//     the two faces of the object's bounding box, and moving one inwards cuts
//     that much off from that side. PartCAD does the cutting (see 'section.ts');
//   * Animate and Opacity, which used to be at the bottom of the 3D view's tree,
//     and - on a view that says what it does with 'onAutoFit', the 3D view's -
//     Auto-fit between them: whether showing the same object again fits it;
//   * for an assembly, on the 3D tab, Explode: its items drawn apart, as far as
//     the slider says ('explode.ts').
//   * on a panel that offers it - the 3D views' and the Analysis tabs' - Grid: a box per plane of
//     PartCAD's frame - XY, XZ, YZ - each drawing a coordinate grid on it, through
//     the origin, and how big its cells are (see 'grid.ts'); and Axes, the three
//     axes through the origin, with ticks and numbers in millimetres.
//
// One widget for every tab, and the tabs differ in what each part of it can do
// there: a picture PartCAD renders has a viewpoint but nothing to animate, an
// analysis's result is the solver's mesh and not something PartCAD can cut, and
// so on. So a part that does not apply on a tab is not taken away - the panel
// keeps its shape from tab to tab - it is disabled, and says why ('Capability').
//
// The panel holds no opinion about what a change means. It reports what was
// asked for ('ViewPanelCallbacks'), and whoever owns the tab decides: the 3D view
// moves its camera, the 2D tab renders again. Sliders and fields report once a
// change is settled - a slider let go, a field left or Entered - because on most
// tabs a change is a round trip to the daemon; the gizmo reports as it is
// dragged, saying when the drag is over, so that a camera can follow it. The
// projection is reported as soon as it is chosen: no tab that offers it has a
// daemon to ask.
//
// Everything is built node by node through 'dom.ts', as every pane is.
//

import { el, empty, Waiting } from './dom';
import { Gizmo } from './gizmo';
import { GRID_PLANES, GridPlane, GridPlanes, NO_GRID, formatGridLength } from './grid';
import type { PanelChoice } from './messages';
import {
    Bounds,
    Range,
    SECTION_AXES,
    Section,
    SectionAxis,
    formatLength,
    previewRange,
    rangeOf,
    sameSection,
    sectionOf,
} from './section';
import { SidePanel } from './sidePanel';
import {
    AXIS_DIRECTIONS,
    AXIS_VIEWS,
    AxisView,
    DEFAULT_VIEWPOINT,
    PROJECTIONS,
    Pole,
    Projection,
    Viewpoint,
    Z_POLE,
    axisView,
    formatVector,
    isIsometric,
    isometricView,
    orbit,
    parseVector,
    problemWith,
} from './viewpoint';

/** Whether a part of the panel works on a tab: true, or the sentence saying why it does not. */
export type Capability = true | string;

export interface ViewCapabilities {
    /** The gizmo, the axis buttons and the viewpoint fields. */
    viewpoint: Capability;
    /**
     * The projection beside the viewpoint's heading. Isometric also turns the
     * view, and is offered only where the viewpoint can be moved.
     */
    projection: Capability;
    /** The section sliders. */
    section: Capability;
    animate: Capability;
    opacity: Capability;
    /**
     * The Explode slider, which is there for an assembly on the 3D tab and
     * nowhere else: left out, the row is not drawn at all, since nothing else has
     * items to pull apart.
     */
    explode?: Capability;
    /**
     * The "Extra details" box, on the one panel that offers it (the 3D tab's):
     * the object as it is, finely, rather than each part drawn as its visual.
     * Left out, the box says nothing works about it.
     */
    extraDetails?: Capability;
    /** The Grid boxes, on a panel that offers them. Left out, they say nothing works about them. */
    grid?: Capability;
}

export interface ViewPanelCallbacks {
    /** The view was turned, an axis chosen or a field changed; 'final' once it is to be kept. */
    onViewpoint: (viewpoint: Viewpoint, final: boolean) => void;
    /** "Reset": back to the view the tab starts out with. */
    onResetView: () => void;
    /**
     * "Fit": the whole model into view, from where it is looked at now. Only a
     * view with a camera of its own to move says what it does; on any other the
     * button is not there.
     */
    onFit?: () => void;
    /**
     * How the view is to be drawn: in perspective, or without it. Isometric is
     * without it, and the turn to its corner is reported as a viewpoint, after
     * this; a view turned off that corner is reported here again, as
     * orthographic.
     */
    onProjection?: (projection: Projection) => void;
    /** The section was changed - a slider let go - or reset (null). */
    onSection: (section: Section | null) => void;
    onAnimate?: (animate: boolean) => void;
    /**
     * "Auto-fit": whether showing the same object again fits the view to it, as
     * showing another object always does. Only a view that fits on a show says
     * what it does; on any other the box is not there.
     */
    onAutoFit?: (autoFit: boolean) => void;
    /** From 0 to 1. */
    onOpacity?: (opacity: number) => void;
    /**
     * How far apart the assembly's items are to be drawn, from 0 - where it puts
     * them - to 1; 'final' once the slider is let go.
     */
    onExplode?: (fraction: number, final: boolean) => void;
    /**
     * "Extra details" was ticked or cleared: the object as it is, finely, or
     * each part drawn as its visual. Only a panel that offers the box says it.
     */
    onExtraDetails?: (on: boolean) => void;
    /** The Axes box was ticked or cleared: whether the three axes are now to be drawn. */
    onAxes?: (on: boolean) => void;
    /** A Grid box was ticked or cleared: the planes the grid is now to be drawn on. */
    onGrid?: (planes: GridPlanes) => void;
    /**
     * A section slider is being moved, and has not been let go: what the three
     * ranges say now, for a view that can cut what it already holds while the
     * daemon is not asked ('onSection' is, once it is let go); null once there
     * is nothing to preview any more - let go where it was, or reset.
     */
    onSectionPreview?: (ranges: Partial<Record<SectionAxis, Range>> | null) => void;
}

export interface ViewPanelOptions {
    /** Whether the view has a point it looks at that can be moved: the 3D views do, a rendered picture does not. */
    target: boolean;
    /** Whether the model starts out turning on its own, which the Animate box then says. */
    animate?: boolean;
    /** Whether showing the same object again starts out fitting it, which the Auto-fit box then says. */
    autoFit?: boolean;
    /** Whether the panel offers the "Extra details" box, after everything else: the 3D tab's does. */
    extraDetails?: boolean;
    /** Whether the panel offers the Grid boxes: the 3D views' do. */
    grid?: boolean;
    /**
     * A group of the tab's own between the viewpoint and the section: the 2D
     * tab's picture options ('picture.ts'), which are how its picture is drawn
     * as the viewpoint is where it is drawn from.
     */
    picture?: HTMLElement;
    /**
     * How the view starts out drawn, which the projection then says: in
     * perspective unless this says otherwise. A tab that cannot change it says
     * here what it draws in.
     */
    projection?: Projection;
    /**
     * Ids for the Animate box, the Opacity and Explode sliders, the viewpoint's Reset and the
     * projection, for the one panel that is driven from outside the webview (the
     * 3D tab's, by the screenshot script).
     */
    ids?: {
        animate?: string;
        autoFit?: string;
        opacity?: string;
        opacityValue?: string;
        explode?: string;
        explodeValue?: string;
        reset?: string;
        projection?: string;
        extraDetails?: string;
        axes?: string;
        /** Prefixes the plane, as 'grid-' gives 'grid-xy'. */
        grid?: string;
    };
}

/** What the projection calls each one, and what hovering over it says. */
const PROJECTION_LABELS: Readonly<Record<Projection, { label: string; title: string }>> = {
    orthographic: {
        label: 'Orthographic',
        title: 'Without perspective, from wherever the view looks: a length is drawn the same size however far away',
    },
    isometric: {
        label: 'Isometric',
        title: 'Without perspective, from the nearest corner: all three axes foreshortened alike',
    },
    perspective: {
        label: 'Perspective',
        title: 'In perspective: what is nearer is drawn larger, as an eye sees it',
    },
};

/** The ends of one section slider, and what they say. */
interface SliderRow {
    low: HTMLInputElement;
    high: HTMLInputElement;
    readout: HTMLElement;
    track: HTMLElement;
}

/** How many steps a section slider has from one face of the object to the other. */
const SLIDER_STEPS = 1000;

export class ViewPanel {
    public readonly side: SidePanel;
    private readonly gizmo: Gizmo;
    private readonly axisButtons = new Map<AxisView, HTMLButtonElement>();
    private readonly sliders = new Map<SectionAxis, SliderRow>();
    private readonly sectionReset = el('button', 'view-reset', 'Reset');
    private readonly sectionNote = el('div', 'view-note');
    /**
     * Where a cut under way is put ('working', never drawn): apart from the
     * note under the sliders, which says only what came of a cut.
     */
    private readonly sectionWorking = el('div', 'view-working');
    private sectionWorkingLine: HTMLElement | undefined;
    private readonly viewReset = el('button', 'view-reset', 'Reset');
    private readonly viewFit = el('button', 'view-reset view-fit', 'Fit');
    private readonly viewNote = el('div', 'view-note');
    private readonly projectionSelect = el('select', 'view-projection');
    private readonly projectionOptions = new Map<Projection, HTMLOptionElement>();
    private readonly fields: { origin: HTMLInputElement; up: HTMLInputElement; target: HTMLInputElement };
    private readonly targetRow: HTMLElement;
    private readonly animate: HTMLInputElement;
    private readonly autoFit: HTMLInputElement;
    private readonly opacity: HTMLInputElement;
    private readonly opacityValue: HTMLElement;
    private readonly groups: Record<'viewpoint' | 'section' | 'display', HTMLElement>;
    private readonly animateRow: HTMLElement;
    private readonly autoFitRow: HTMLElement;
    private readonly opacityRow: HTMLElement;
    private readonly explode: HTMLInputElement;
    private readonly explodeValue: HTMLElement;
    private readonly explodeRow: HTMLElement;
    private readonly extraDetailsBox: HTMLInputElement;
    private readonly extraDetailsRow: HTMLElement;
    private readonly axesBox: HTMLInputElement;
    private readonly axesRow: HTMLElement;
    private readonly gridBoxes = new Map<GridPlane, HTMLInputElement>();
    private readonly gridRow: HTMLElement;
    private readonly gridValue: HTMLElement;

    private capabilities: ViewCapabilities = {
        viewpoint: true,
        projection: true,
        section: true,
        animate: true,
        opacity: true,
    };
    /** What the projection says the view is drawn in. */
    private chosen: Projection;
    /**
     * What each field was last given, so that one somebody is typing into is
     * left alone and one they have finished with - Entered, with the cursor
     * still in it - goes on following the view.
     */
    private readonly written: Record<'origin' | 'up' | 'target', string> = { origin: '', up: '', target: '' };
    /**
     * What the line under the viewpoint and the one under the sliders say while
     * their part of the panel works: kept apart from why it does not work, which
     * replaces them while it does not and gives them back once it does.
     */
    private readonly notes: Record<'view' | 'section', { text?: Waiting; error: boolean }> = {
        view: { error: false },
        section: { error: false },
    };
    private viewpoint: Viewpoint | undefined;
    private pole: Pole = Z_POLE;
    private bounds: Bounds | undefined;
    private section: Section | null = null;
    /** What the section sliders are showing while one is being moved, before it is let go. */
    private ranges: Partial<Record<SectionAxis, Range>> = {};
    /**
     * A preview was reported and not yet ended: a slider moved and not let go.
     * A slider disabled under the pointer is never let go - no 'change' - so
     * 'apply' ends it then, or what was previewed would stay drawn ('endPreview').
     */
    private previewing = false;

    constructor(
        private readonly callbacks: ViewPanelCallbacks,
        private readonly options: ViewPanelOptions,
    ) {
        this.side = new SidePanel('right', 'the view panel');
        const body = this.side.body;
        body.classList.add('view-panel');
        this.side.element.appendChild(this.sectionWorking);

        // The gizmo, at the top in the middle.
        this.gizmo = new Gizmo({
            onOrbit: (azimuth, polar, final) => this.turn(azimuth, polar, final),
            onPick: (axis) => this.pick(axis),
        });
        const gizmoRow = el('div', 'view-gizmo-row');
        gizmoRow.appendChild(this.gizmo.element);

        // A button per axis view, in the order the gizmo's axes are named.
        const buttons = el('div', 'view-axes');
        buttons.setAttribute('role', 'group');
        buttons.setAttribute('aria-label', 'Look along an axis');
        for (const axis of AXIS_VIEWS) {
            const button = el('button', `view-axis view-axis-${axis.replace('-', 'minus-')}`, axis.toUpperCase());
            button.type = 'button';
            const from = axis.startsWith('-') ? `-${axis.slice(1).toUpperCase()}` : `+${axis.toUpperCase()}`;
            button.title = `Look from ${from}: the ${AXIS_DIRECTIONS[axis].view} view`;
            button.addEventListener('click', () => this.pick(axis));
            buttons.appendChild(button);
            this.axisButtons.set(axis, button);
        }

        // Where the view is looked at from, and - right after its title - how
        // it is drawn.
        this.chosen = options.projection ?? 'perspective';
        this.projectionSelect.setAttribute('aria-label', 'Projection');
        if (options.ids?.projection) {
            this.projectionSelect.id = options.ids.projection;
        }
        for (const projection of PROJECTIONS) {
            const option = el('option', undefined, PROJECTION_LABELS[projection].label);
            option.value = projection;
            option.title = PROJECTION_LABELS[projection].title;
            this.projectionSelect.appendChild(option);
            this.projectionOptions.set(projection, option);
        }
        this.projectionSelect.value = this.chosen;
        this.projectionSelect.addEventListener('change', () => this.project(this.projectionSelect.value as Projection));
        const view = el('div', 'view-group view-viewpoint');
        view.appendChild(this.heading('Viewpoint', [this.viewFit, this.viewReset], this.projectionSelect));
        this.viewReset.type = 'button';
        if (options.ids?.reset) {
            this.viewReset.id = options.ids.reset;
        }
        this.viewReset.addEventListener('click', () => this.callbacks.onResetView());
        this.viewFit.type = 'button';
        this.viewFit.hidden = callbacks.onFit === undefined;
        this.viewFit.addEventListener('click', () => this.callbacks.onFit?.());
        const origin = this.field(
            'Origin',
            'viewport_origin: where the view is looked at from, as seen from the target',
        );
        const up = this.field('Up', 'viewport_up: which way is up in the picture');
        const target = this.field('Target', 'The point the view looks at, in the frame of the object');
        this.fields = { origin: origin.input, up: up.input, target: target.input };
        this.targetRow = target.row;
        this.targetRow.hidden = !options.target;
        view.append(origin.row, up.row, target.row, this.viewNote);

        // The section: a two-ended slider per axis.
        const section = el('div', 'view-group view-section');
        section.appendChild(this.heading('Section', [this.sectionReset]));
        this.sectionReset.type = 'button';
        this.sectionReset.title = 'Keep the whole object';
        this.sectionReset.addEventListener('click', () => this.resetSection());
        for (const axis of SECTION_AXES) {
            section.appendChild(this.slider(axis));
        }
        section.appendChild(this.sectionNote);

        // How the model is drawn: Animate, Auto-fit and Opacity.
        const display = el('div', 'view-group view-display');
        this.animateRow = el('label', 'control-label');
        this.animate = el('input');
        this.animate.type = 'checkbox';
        // Ticked where the view starts out turning - the 3D view's - and not
        // where nothing turns, so that a disabled box does not say it is on.
        this.animate.checked = options.animate === true;
        if (options.ids?.animate) {
            this.animate.id = options.ids.animate;
        }
        this.animate.addEventListener('change', () => this.callbacks.onAnimate?.(this.animate.checked));
        this.animateRow.append(this.animate, el('span', undefined, 'Animate'));

        this.autoFitRow = el('label', 'control-label');
        this.autoFit = el('input');
        this.autoFit.type = 'checkbox';
        this.autoFit.checked = options.autoFit === true;
        if (options.ids?.autoFit) {
            this.autoFit.id = options.ids.autoFit;
        }
        this.autoFit.addEventListener('change', () => this.callbacks.onAutoFit?.(this.autoFit.checked));
        this.autoFitRow.append(this.autoFit, el('span', undefined, 'Auto-fit'));
        this.autoFitRow.hidden = callbacks.onAutoFit === undefined;

        this.opacityRow = el('label', 'control-label');
        this.opacity = el('input', 'opacity-slider');
        this.opacity.type = 'range';
        this.opacity.min = '0';
        this.opacity.max = '100';
        this.opacity.value = '100';
        if (options.ids?.opacity) {
            this.opacity.id = options.ids.opacity;
        }
        this.opacityValue = el('span', 'control-value', '100%');
        if (options.ids?.opacityValue) {
            this.opacityValue.id = options.ids.opacityValue;
        }
        this.opacity.addEventListener('input', () => {
            const value = parseInt(this.opacity.value, 10);
            this.opacityValue.textContent = `${value}%`;
            this.callbacks.onOpacity?.(value / 100);
        });
        this.opacityRow.append(el('span', undefined, 'Opacity'), this.opacity, this.opacityValue);

        this.explodeRow = el('label', 'control-label');
        this.explode = el('input', 'opacity-slider');
        this.explode.type = 'range';
        this.explode.min = '0';
        this.explode.max = '100';
        this.explode.value = '0';
        if (options.ids?.explode) {
            this.explode.id = options.ids.explode;
        }
        this.explodeValue = el('span', 'control-value', '0%');
        if (options.ids?.explodeValue) {
            this.explodeValue.id = options.ids.explodeValue;
        }
        this.explode.addEventListener('input', () => this.exploding(false));
        this.explode.addEventListener('change', () => this.exploding(true));
        this.explodeRow.append(el('span', undefined, 'Explode'), this.explode, this.explodeValue);

        // After everything else: "Extra details", the object as it is and
        // finely, rather than each part drawn as its visual. Only the 3D tab's
        // panel offers it.
        this.extraDetailsRow = el('label', 'control-label');
        this.extraDetailsBox = el('input');
        this.extraDetailsBox.type = 'checkbox';
        if (options.ids?.extraDetails) {
            this.extraDetailsBox.id = options.ids.extraDetails;
        }
        this.extraDetailsBox.addEventListener('change', () =>
            this.callbacks.onExtraDetails?.(this.extraDetailsBox.checked),
        );
        this.extraDetailsRow.append(this.extraDetailsBox, el('span', undefined, 'Extra details'));
        this.extraDetailsRow.hidden = options.extraDetails !== true;
        // The grid: a box per plane, and how big a cell is. Only the 3D views'
        // panels offer it.
        this.gridRow = el('div', 'control-label view-grid');
        this.gridRow.setAttribute('role', 'group');
        this.gridRow.setAttribute('aria-label', 'Grid');
        this.gridRow.appendChild(el('span', undefined, 'Grid'));
        for (const plane of GRID_PLANES) {
            const label = el('label', 'view-grid-plane');
            const box = el('input');
            box.type = 'checkbox';
            if (options.ids?.grid) {
                box.id = `${options.ids.grid}${plane}`;
            }
            box.title = `A grid on the ${plane.toUpperCase()} plane, through the origin`;
            box.addEventListener('change', () => this.callbacks.onGrid?.(this.gridPlanes));
            label.append(box, el('span', undefined, plane.toUpperCase()));
            this.gridRow.appendChild(label);
            this.gridBoxes.set(plane, box);
        }
        this.gridValue = el('span', 'control-value');
        this.gridRow.appendChild(this.gridValue);
        this.gridRow.hidden = options.grid !== true;
        // The axes, with their ticks and numbers: on the panels with the grid,
        // sized as it is, and drawn with or without it.
        this.axesRow = el('label', 'control-label view-axis-lines');
        this.axesBox = el('input');
        this.axesBox.type = 'checkbox';
        if (options.ids?.axes) {
            this.axesBox.id = options.ids.axes;
        }
        this.axesBox.addEventListener('change', () => this.callbacks.onAxes?.(this.axesBox.checked));
        this.axesRow.append(this.axesBox, el('span', undefined, 'Axes'));
        this.axesRow.hidden = options.grid !== true;
        display.append(
            this.animateRow,
            this.autoFitRow,
            this.opacityRow,
            this.explodeRow,
            this.axesRow,
            this.gridRow,
            this.extraDetailsRow,
        );

        this.groups = { viewpoint: view, section, display };
        body.append(gizmoRow, buttons, view, ...(options.picture ? [options.picture] : []), section, display);

        this.setViewpoint(undefined);
        this.setBounds(undefined);
    }

    /** The panel, to be put at the right-hand end of a pane. */
    public get element(): HTMLElement {
        return this.side.element;
    }

    /** What each part of the panel can do on this tab; what it cannot do says why. */
    public setCapabilities(capabilities: ViewCapabilities): void {
        this.capabilities = capabilities;
        this.apply();
    }

    /** The pole the gizmo turns the view about: Z, unless the model is drawn in a frame of its own. */
    public setPole(pole: Pole): void {
        this.pole = pole;
    }

    /**
     * Show where the view is looked at from, or that it is not known yet.
     *
     * A field somebody is typing into is left alone: the view moving under them -
     * the 3D view turning on its own - must not take back what they typed.
     */
    public setViewpoint(viewpoint: Viewpoint | undefined, note?: string): void {
        this.viewpoint = viewpoint;
        this.gizmo.set(viewpoint ?? DEFAULT_VIEWPOINT);
        this.gizmo.element.classList.toggle('unknown', viewpoint === undefined);
        for (const key of ['origin', 'up', 'target'] as const) {
            const field = this.fields[key];
            if (isFocused(field) && field.value !== this.written[key]) {
                continue;
            }
            field.value = viewpoint !== undefined ? formatVector(viewpoint[key]) : '';
            this.written[key] = field.value;
            field.classList.remove('invalid');
        }
        this.notes.view = { text: note, error: false };
        this.drawNotes();
        this.leaveCorner(viewpoint);
    }

    /** How the view is drawn, as the projection says. */
    public get projection(): Projection {
        return this.chosen;
    }

    /** The view the panel shows, if it knows one. */
    public get current(): Viewpoint | undefined {
        return this.viewpoint;
    }

    /** How big the object is, which is what the section sliders span; undefined when it is not known. */
    public setBounds(bounds: Bounds | undefined): void {
        this.bounds = bounds;
        this.ranges = {};
        this.apply();
    }

    /** What the object is cut to, as the tab holds it; null for the whole of it. */
    public setSection(section: Section | null): void {
        this.section = section;
        this.ranges = {};
        this.drawSliders();
    }

    /**
     * A line under the section sliders - why the last cut failed, or what of the
     * object was drawn whole - or a cut under way ('working', never drawn), or
     * nothing.
     */
    public setSectionNote(note: Waiting | undefined, error = false): void {
        this.notes.section = { text: note, error };
        this.drawNotes();
    }

    public setAnimate(animate: boolean): void {
        this.animate.checked = animate;
    }

    public get animating(): boolean {
        return this.animate.checked;
    }

    /** What the Auto-fit box says. */
    public get autoFitting(): boolean {
        return this.autoFit.checked;
    }

    /** What the Opacity slider says, from 0 to 1. */
    public get opacityFraction(): number {
        return parseInt(this.opacity.value, 10) / 100;
    }

    /** Put the Explode slider where the items are drawn: nothing is asked for. */
    public setExplode(fraction: number): void {
        const percent = Math.round(fraction * 100);
        this.explode.value = String(percent);
        this.explodeValue.textContent = `${percent}%`;
    }

    /** What the "Extra details" box says. */
    public get extraDetails(): boolean {
        return this.extraDetailsBox.checked;
    }

    /** Tick or clear the "Extra details" box, as what is on screen was drawn: nothing is asked for. */
    public setExtraDetails(on: boolean): void {
        this.extraDetailsBox.checked = on;
    }

    /** The Explode slider was moved, or let go. */
    private exploding(final: boolean): void {
        const percent = parseInt(this.explode.value, 10);
        this.explodeValue.textContent = `${percent}%`;
        this.callbacks.onExplode?.(percent / 100, final);
    }

    /** Which planes the Grid boxes say the grid is drawn on. */
    public get gridPlanes(): GridPlanes {
        const planes = { ...NO_GRID };
        for (const [plane, box] of this.gridBoxes) {
            planes[plane] = box.checked;
        }
        return planes;
    }

    /** Whether the Axes box says the three axes are drawn. */
    public get axesShown(): boolean {
        return this.axesBox.checked;
    }

    /**
     * Tick the boxes as they were left: Grid and Axes, and Animate, Auto-fit and
     * Opacity where the choice says them. Nothing is asked for, and the view is
     * the caller's to redraw.
     */
    public setPanelChoice(choice: PanelChoice): void {
        for (const [plane, box] of this.gridBoxes) {
            box.checked = choice.planes[plane];
        }
        this.axesBox.checked = choice.axes;
        if (choice.animate !== undefined) {
            this.animate.checked = choice.animate;
        }
        if (choice.autoFit !== undefined) {
            this.autoFit.checked = choice.autoFit;
        }
        if (choice.opacity !== undefined) {
            const percent = Math.round(choice.opacity * 100);
            this.opacity.value = String(percent);
            this.opacityValue.textContent = `${percent}%`;
        }
    }

    /** How big the grid's major and minor cells are, in millimetres, beside the boxes; undefined says nothing. */
    public setGridSpacing(spacing: { major: number; minor: number } | undefined): void {
        this.gridValue.textContent = spacing === undefined ? '' : `${formatGridLength(spacing.major)} mm`;
        this.gridValue.title =
            spacing === undefined
                ? ''
                : `Major lines every ${formatGridLength(spacing.major)} mm, minor lines every ${formatGridLength(spacing.minor)} mm`;
    }

    /** A group's heading: its title, then 'beside' it, and 'buttons' at the far end. */
    private heading(text: string, buttons: HTMLElement[], beside?: HTMLElement): HTMLElement {
        const heading = el('div', 'view-heading');
        const start = el('span', 'view-heading-start');
        start.appendChild(el('span', 'view-title', text));
        if (beside !== undefined) {
            start.appendChild(beside);
        }
        const end = el('span', 'view-buttons');
        end.append(...buttons);
        heading.append(start, end);
        return heading;
    }

    private field(label: string, title: string): { row: HTMLElement; input: HTMLInputElement } {
        const row = el('label', 'view-field');
        const input = el('input', 'view-vector');
        input.type = 'text';
        input.spellcheck = false;
        input.title = `${title}. Three numbers, x, y, z, in millimetres`;
        input.setAttribute('aria-label', label);
        input.addEventListener('change', () => this.typed());
        input.addEventListener('keydown', (event: KeyboardEvent) => {
            if (event.key === 'Escape') {
                // Put back what the view is, and let go of the field.
                this.setViewpoint(this.viewpoint);
                input.blur();
            }
        });
        row.append(el('span', 'view-field-label', label), input);
        return { row, input };
    }

    private slider(axis: SectionAxis): HTMLElement {
        const row = el('div', 'view-slider');
        const track = el('div', 'range-pair');
        const low = el('input', 'range-low');
        const high = el('input', 'range-high');
        for (const [input, end] of [
            [low, 'from'],
            [high, 'to'],
        ] as const) {
            input.type = 'range';
            input.min = '0';
            input.max = String(SLIDER_STEPS);
            input.step = '1';
            input.setAttribute('aria-label', `${axis.toUpperCase()} ${end}`);
            input.addEventListener('input', () => this.sliding(axis, input === low));
            input.addEventListener('change', () => this.slid());
        }
        low.value = '0';
        high.value = String(SLIDER_STEPS);
        track.append(low, high);
        const readout = el('span', 'view-slider-value');
        row.append(el('span', 'view-slider-label', axis.toUpperCase()), track, readout);
        this.sliders.set(axis, { low, high, readout, track });
        return row;
    }

    /** One end of a slider moved: held behind the other end, and shown, but not reported until let go. */
    private sliding(axis: SectionAxis, lowEnd: boolean): void {
        const row = this.sliders.get(axis);
        const bounds = this.bounds;
        if (row === undefined || bounds === undefined) {
            return;
        }
        let low = parseInt(row.low.value, 10);
        let high = parseInt(row.high.value, 10);
        if (low >= high) {
            // The two ends cannot pass each other: a section keeps something.
            if (lowEnd) {
                low = Math.max(0, high - 1);
                row.low.value = String(low);
            } else {
                high = Math.min(SLIDER_STEPS, low + 1);
                row.high.value = String(high);
            }
        }
        this.ranges[axis] = [this.toLength(axis, low, bounds), this.toLength(axis, high, bounds)];
        this.drawSlider(axis);
        if (this.callbacks.onSectionPreview !== undefined) {
            // All three, the ones not being moved as the section has them, and
            // an end on the object's own face no end at all ('previewRange').
            const ranges: Partial<Record<SectionAxis, Range>> = {};
            for (const each of SECTION_AXES) {
                ranges[each] = previewRange(this.ranges[each] ?? rangeOf(this.section, each, bounds), each, bounds);
            }
            this.previewing = true;
            this.callbacks.onSectionPreview(ranges);
        }
    }

    /** A slider was let go: the section the sliders now say, reported if it is a new one. */
    private slid(): void {
        const bounds = this.bounds;
        if (bounds === undefined) {
            return;
        }
        const ranges: Partial<Record<SectionAxis, Range>> = {};
        for (const axis of SECTION_AXES) {
            ranges[axis] = this.ranges[axis] ?? rangeOf(this.section, axis, bounds);
        }
        const section = sectionOf(ranges, bounds);
        this.ranges = {};
        this.previewing = false;
        if (sameSection(section, this.section)) {
            this.drawSliders();
            // Let go where it was: nothing to ask for, and nothing to preview.
            this.callbacks.onSectionPreview?.(null);
            return;
        }
        this.section = section;
        this.drawSliders();
        this.callbacks.onSection(section);
    }

    /**
     * The sliders went out from under a drag - the object's size went with what
     * was shown, or the tab can no longer cut: it is over, and said to be, as
     * if let go where the section is.
     */
    private endPreview(): void {
        if (!this.previewing) {
            return;
        }
        this.previewing = false;
        this.ranges = {};
        this.callbacks.onSectionPreview?.(null);
    }

    private resetSection(): void {
        this.ranges = {};
        if (this.section === null) {
            return;
        }
        this.section = null;
        this.drawSliders();
        this.callbacks.onSection(null);
    }

    private toLength(axis: SectionAxis, step: number, bounds: Bounds): number {
        const index = SECTION_AXES.indexOf(axis);
        const span = bounds.max[index] - bounds.min[index];
        if (step <= 0) {
            return bounds.min[index];
        }
        if (step >= SLIDER_STEPS) {
            return bounds.max[index];
        }
        return bounds.min[index] + (span * step) / SLIDER_STEPS;
    }

    private toStep(axis: SectionAxis, length: number, bounds: Bounds): number {
        const index = SECTION_AXES.indexOf(axis);
        const span = bounds.max[index] - bounds.min[index];
        if (span <= 0) {
            return 0;
        }
        return Math.round(((length - bounds.min[index]) / span) * SLIDER_STEPS);
    }

    private drawSliders(): void {
        for (const axis of SECTION_AXES) {
            this.drawSlider(axis);
        }
        this.sectionReset.disabled = this.capabilities.section !== true || this.section === null;
    }

    /** One slider as the section says - or as it is being moved - with its ends in millimetres beside it. */
    private drawSlider(axis: SectionAxis): void {
        const row = this.sliders.get(axis);
        if (row === undefined) {
            return;
        }
        const bounds = this.bounds;
        if (bounds === undefined) {
            row.low.value = '0';
            row.high.value = String(SLIDER_STEPS);
            row.readout.textContent = '';
            row.track.style.setProperty('--low', '0%');
            row.track.style.setProperty('--high', '100%');
            return;
        }
        const [low, high] = this.ranges[axis] ?? rangeOf(this.section, axis, bounds);
        const lowStep = this.toStep(axis, low, bounds);
        const highStep = this.toStep(axis, high, bounds);
        if (this.ranges[axis] === undefined) {
            row.low.value = String(lowStep);
            row.high.value = String(highStep);
        }
        row.readout.textContent = `${formatLength(low)} – ${formatLength(high)}`;
        row.readout.title = `Kept from ${formatLength(low)} to ${formatLength(high)} mm along ${axis.toUpperCase()}`;
        row.track.style.setProperty('--low', `${(lowStep / SLIDER_STEPS) * 100}%`);
        row.track.style.setProperty('--high', `${(highStep / SLIDER_STEPS) * 100}%`);
        row.track.classList.toggle('cut', this.section?.[axis] !== undefined);
    }

    /** The gizmo was dragged. */
    private turn(azimuth: number, polar: number, final: boolean): void {
        if (this.capabilities.viewpoint !== true) {
            return;
        }
        const from = this.viewpoint ?? DEFAULT_VIEWPOINT;
        const turned = azimuth === 0 && polar === 0 ? from : orbit(from, azimuth, polar, this.pole);
        this.setViewpoint(turned);
        this.callbacks.onViewpoint(turned, final);
    }

    /** A ball of the gizmo, or a button under it. */
    private pick(axis: AxisView): void {
        if (this.capabilities.viewpoint !== true) {
            return;
        }
        const chosen = axisView(axis, this.viewpoint);
        this.setViewpoint(chosen);
        this.callbacks.onViewpoint(chosen, true);
    }

    /**
     * A projection was chosen: reported, and for Isometric the view turned to
     * the nearest corner - from where it is now, at the distance it is at.
     */
    private project(projection: Projection): void {
        if (this.capabilities.projection !== true || !PROJECTIONS.includes(projection)) {
            this.projectionSelect.value = this.chosen;
            return;
        }
        if (projection === 'isometric' && this.capabilities.viewpoint !== true) {
            this.projectionSelect.value = this.chosen;
            return;
        }
        this.chosen = projection;
        this.callbacks.onProjection?.(projection);
        if (projection === 'isometric') {
            const corner = isometricView(this.viewpoint, this.pole);
            this.setViewpoint(corner);
            this.callbacks.onViewpoint(corner, true);
        }
    }

    /**
     * The view moved: off its corner, an isometric view is an orthographic one,
     * which is what it is still drawn in, and the projection says so.
     */
    private leaveCorner(viewpoint: Viewpoint | undefined): void {
        if (this.chosen !== 'isometric' || viewpoint === undefined || isIsometric(viewpoint)) {
            return;
        }
        this.chosen = 'orthographic';
        this.projectionSelect.value = this.chosen;
        this.callbacks.onProjection?.(this.chosen);
    }

    /** A field was changed: the viewpoint the three now say, if they say one. */
    private typed(): void {
        if (this.capabilities.viewpoint !== true) {
            return;
        }
        const read = {
            origin: parseVector(this.fields.origin.value),
            up: parseVector(this.fields.up.value),
            target: this.options.target ? parseVector(this.fields.target.value) : [0, 0, 0],
        };
        let problem: string | undefined;
        for (const key of ['origin', 'up', 'target'] as const) {
            const bad = read[key] === undefined;
            this.fields[key].classList.toggle('invalid', bad);
            if (bad && problem === undefined) {
                problem = `${key === 'origin' ? 'Origin' : key === 'up' ? 'Up' : 'Target'} is three numbers: x, y, z`;
            }
        }
        if (problem === undefined) {
            const viewpoint = { origin: read.origin!, up: read.up!, target: read.target! } as Viewpoint;
            problem = problemWith(viewpoint);
            if (problem === undefined) {
                this.viewpoint = viewpoint;
                for (const key of ['origin', 'up', 'target'] as const) {
                    this.written[key] = this.fields[key].value;
                }
                this.gizmo.set(viewpoint);
                this.notes.view = { error: false };
                this.drawNotes();
                this.leaveCorner(viewpoint);
                this.callbacks.onViewpoint(viewpoint, true);
                return;
            }
            this.fields.up.classList.add('invalid');
        }
        this.notes.view = { text: problem, error: true };
        this.drawNotes();
    }

    /** Draw what each part can do. */
    private apply(): void {
        const { viewpoint, projection, section, animate, opacity } = this.capabilities;

        const viewing = viewpoint === true;
        this.gizmo.setEnabled(viewing, viewing ? undefined : viewpoint);
        for (const button of this.axisButtons.values()) {
            button.disabled = !viewing;
        }
        for (const field of Object.values(this.fields)) {
            field.disabled = !viewing;
        }
        this.viewReset.disabled = !viewing;
        this.viewReset.title = viewing ? 'Back to the view this tab starts out with' : '';
        this.viewFit.disabled = !viewing;
        this.viewFit.title = viewing
            ? 'Bring the whole model into view from where it is looked at now, so that it fits however it turns'
            : '';
        this.groups.viewpoint.classList.toggle('disabled', !viewing);

        const projecting = projection === true;
        this.projectionSelect.disabled = !projecting;
        this.projectionSelect.title = projecting
            ? 'How the view is drawn: without perspective (Orthographic), without it from the nearest corner ' +
              '(Isometric), or in perspective'
            : projection;
        // A corner is a viewpoint: where the view cannot be turned, it cannot be turned to one.
        const corner = this.projectionOptions.get('isometric');
        if (corner !== undefined) {
            corner.disabled = !viewing;
        }
        this.projectionSelect.value = this.chosen;

        const cutting = section === true && this.bounds !== undefined;
        for (const row of this.sliders.values()) {
            row.low.disabled = !cutting;
            row.high.disabled = !cutting;
        }
        if (!cutting) {
            this.endPreview();
        }
        this.groups.section.classList.toggle('disabled', !cutting);
        this.drawNotes();
        this.drawSliders();

        this.animate.disabled = animate !== true;
        this.animateRow.title = animate === true ? 'Turn the model on its own' : animate;
        this.animateRow.classList.toggle('disabled', animate !== true);
        // How the 3D view's camera behaves on its own, as Animate is: it works
        // where Animate works, and says the same when it does not.
        this.autoFit.disabled = animate !== true;
        this.autoFitRow.title =
            animate === true
                ? 'Fit the view to the object when the same object is shown again, after an edit, ' +
                  'or an assembly is pulled apart; ' +
                  'another object is always fitted'
                : animate;
        this.autoFitRow.classList.toggle('disabled', animate !== true);
        this.opacity.disabled = opacity !== true;
        this.opacityRow.title = opacity === true ? 'How see-through the model is drawn' : opacity;
        this.opacityRow.classList.toggle('disabled', opacity !== true);
        const explode = this.capabilities.explode;
        this.explodeRow.hidden = explode === undefined;
        this.explode.disabled = explode !== true;
        this.explodeRow.title =
            explode === true
                ? 'Draw the items of the assembly apart, each backed out of what it is joined to, to see how they fit'
                : (explode ?? '');
        this.explodeRow.classList.toggle('disabled', explode !== true);
        const extra = this.capabilities.extraDetails ?? 'Nothing is shown';
        this.extraDetailsBox.disabled = extra !== true;
        this.extraDetailsRow.title =
            extra === true
                ? 'Draw the object as it is, finely: every part as its own geometry rather than as the visual it ' +
                  'names, and a print or a molding as what its machine makes. Cleared, each part is drawn as its ' +
                  "visual, or a print as its design, at the preview's level of detail."
                : extra;
        this.extraDetailsRow.classList.toggle('disabled', extra !== true);
        const grid = this.capabilities.grid ?? 'Nothing is shown';
        for (const box of this.gridBoxes.values()) {
            box.disabled = grid !== true;
        }
        this.gridRow.title = grid === true ? 'Draw a coordinate grid on each plane ticked, through the origin' : grid;
        this.gridRow.classList.toggle('disabled', grid !== true);
        this.axesBox.disabled = grid !== true;
        this.axesRow.title =
            grid === true ? 'Draw the X, Y and Z axes through the origin, with a number every few millimetres' : grid;
        this.axesRow.classList.toggle('disabled', grid !== true);
        this.groups.display.classList.toggle('disabled', animate !== true && opacity !== true);
    }

    /** The two lines: why a part does not work where it does not, and what it has to say where it does. */
    private drawNotes(): void {
        const { viewpoint, section } = this.capabilities;
        if (viewpoint !== true) {
            this.say(this.viewNote, viewpoint);
        } else {
            this.say(this.viewNote, this.notes.view.text, this.notes.view.error);
        }
        // A cut under way is said by a banner whatever the sliders can do: the
        // daemon is working on it either way.
        const { text, error } = this.notes.section;
        const working = typeof text === 'string' ? undefined : text;
        if (this.sectionWorkingLine !== working) {
            this.sectionWorkingLine = working;
            empty(this.sectionWorking);
            if (working !== undefined) {
                this.sectionWorking.appendChild(working);
            }
        }
        if (section !== true) {
            this.say(this.sectionNote, section);
        } else if (this.bounds === undefined) {
            this.say(this.sectionNote, 'PartCAD did not say how big this is, so there is nothing to slide across');
        } else {
            this.say(this.sectionNote, typeof text === 'string' ? text : undefined, error);
        }
    }

    private say(note: HTMLElement, text: Waiting | undefined, error = false): void {
        // Only the section's carries work under way, and that goes beside the panel.
        note.textContent = typeof text === 'string' ? text : '';
        note.hidden = typeof text !== 'string' || !text;
        note.classList.toggle('error', error);
    }
}

/** Whether somebody is typing into 'input' right now. */
function isFocused(input: HTMLElement): boolean {
    return typeof document !== 'undefined' && document.activeElement === input;
}
