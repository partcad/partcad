//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Work under way, said in one place: banners stacked in the middle of the panel.
//
// The panel waits for PartCAD all the time - for the geometry of a show, for the
// list a tab draws, for a section, for an analysis to run - and each of those
// used to say so where its answer would go: a muted line in the middle of a
// pane, a note under the sliders, a line under the tree, a readout over the
// canvas. So the same thing, "PartCAD is working on it", was said in five
// places, in five styles, and some of them where nobody was looking.
//
// Now a pane that waits puts a 'working' line where its answer will go (see
// 'working' in 'dom.ts') and says nothing there itself: the line is never drawn
// ('.working' in 'viewer.css'). This layer draws one banner for each such line
// that is on screen - in the document, and in no hidden pane - in the order of
// the document, with VS Code's own progress icon turning in it. So:
//
//   * a banner goes away when its answer arrives without anybody saying so: the
//     pane draws the answer over the line, and with the line goes the banner;
//   * a pane that is not on screen shows no banner, and shows it again once it
//     is opened, for as long as it is still waiting - which is what the line in
//     the pane did, and what keeps every show's questions about tabs nobody
//     opened (what it is required to be, what it simulates) out of the middle of
//     the 3D view;
//   * the line still says what it says to anything reading the pane rather than
//     looking at it - a test, 'pc ide state', the IDE's own end-to-end probe.
//
// What the user started, as opposed to what the panel is waiting for in order to
// draw - saving, staging, a new revision, a dependency declared - the host says
// in a progress notification instead, which outlasts the panel being hidden.
//
// Free of three.js, and driven through the few DOM members it uses, so that the
// logic is tested outside a browser.
//

/** The class of a line saying that work is under way: never drawn, but said by a banner while it is on screen. */
export const WORKING_CLASS = 'working';

/** The few DOM members a working line's visibility is read through. */
export interface Placed {
    readonly isConnected: boolean;
    readonly hidden?: boolean;
    readonly parentElement: Placed | null;
}

/**
 * Whether a working line is on screen: in the document and in no hidden
 * element, which is how every pane and every part of one is taken off screen
 * here ('[hidden]' in 'viewer.css' makes sure the attribute wins). The line
 * itself is never drawn, so only what holds it counts.
 */
export function onScreen(line: Placed): boolean {
    if (!line.isConnected) {
        return false;
    }
    for (let node = line.parentElement; node !== null; node = node.parentElement) {
        if (node.hidden) {
            return false;
        }
    }
    return true;
}

/** A working line, as far as the banners read it. */
export type WorkingLine = Placed & { readonly textContent: string | null };

/** What a working line says, as its banner says it. */
export function lineText(line: WorkingLine): string {
    return (line.textContent ?? '').trim();
}

/**
 * The working lines a banner is drawn for, in the order given: each on screen,
 * and saying something no line before it said - two panes waiting for the same
 * thing say it once.
 */
export function bannerLines<T extends WorkingLine>(lines: Iterable<T>): T[] {
    const chosen: T[] = [];
    const said = new Set<string>();
    for (const line of lines) {
        const text = lineText(line);
        if (text && onScreen(line) && !said.has(text)) {
            said.add(text);
            chosen.push(line);
        }
    }
    return chosen;
}

/**
 * The 'loading' codicon - the icon VS Code turns wherever it waits, '$(loading~spin)'
 * - drawn in the colour of VS Code's progress bar. From '@vscode/codicons'
 * ('src/icons/loading.svg', CC BY 4.0), inlined because the panel loads nothing
 * it does not carry, and a font would need a 'font-src' and a file in the
 * package for one glyph.
 */
export const LOADING_ICON =
    'M13.5 8.5C13.224 8.5 13 8.276 13 8C13 5.243 10.757 3 8 3C5.243 3 3 5.243 3 8C3 8.276 2.776 8.5 2.5 8.5' +
    'C2.224 8.5 2 8.276 2 8C2 4.691 4.691 2 8 2C11.309 2 14 4.691 14 8C14 8.276 13.776 8.5 13.5 8.5Z';

const SVG = 'http://www.w3.org/2000/svg';

/**
 * The banners in the middle of the panel, kept in step with the working lines in
 * the document by watching it: a line added or taken away, its text changed, or
 * the 'hidden' of anything changed - a tab opened.
 */
export class Banners {
    /**
     * The banner of each line on screen, kept across updates: a line whose text
     * changes - "45% loaded", then "46% loaded" - keeps its banner, so the icon
     * goes on turning rather than starting again.
     */
    private readonly drawn = new Map<HTMLElement, HTMLElement>();
    private observer: MutationObserver | undefined;
    private scheduled = false;

    constructor(
        private readonly layer: HTMLElement,
        private readonly root: HTMLElement,
    ) {}

    /** Start following the document, and draw what it says now. */
    public watch(): void {
        if (this.observer !== undefined) {
            return;
        }
        this.observer = new MutationObserver(() => this.schedule());
        this.observer.observe(this.root, {
            subtree: true,
            childList: true,
            characterData: true,
            attributes: true,
            attributeFilter: ['hidden'],
        });
        this.update();
    }

    /**
     * Once per task, however many changes a task made: a show rebuilds every
     * pane, and each of those is a change.
     */
    private schedule(): void {
        if (this.scheduled) {
            return;
        }
        this.scheduled = true;
        queueMicrotask(() => {
            this.scheduled = false;
            this.update();
        });
    }

    /**
     * Draw a banner for each working line on screen, in the order of the
     * document. A banner already drawn is left where it is - moving it would
     * start its icon and its fade-in again - and only what changed is added,
     * taken away or written, so the layer's own changes come back here as
     * nothing to do.
     */
    public update(): void {
        const lines = bannerLines(Array.from(this.root.querySelectorAll<HTMLElement>(`.${WORKING_CLASS}`)));
        const wanted = new Set(lines);
        for (const [line, banner] of this.drawn) {
            if (!wanted.has(line)) {
                banner.remove();
                this.drawn.delete(line);
            }
        }
        let next = this.layer.firstElementChild;
        for (const line of lines) {
            let banner = this.drawn.get(line);
            if (banner === undefined) {
                banner = this.banner();
                this.drawn.set(line, banner);
            }
            const words = banner.lastElementChild as HTMLElement;
            const text = lineText(line);
            if (words.textContent !== text) {
                words.textContent = text;
            }
            if (banner === next) {
                next = next.nextElementSibling;
                continue;
            }
            this.layer.insertBefore(banner, next);
        }
    }

    /** A new banner: VS Code's turning progress icon, and room for what is under way. */
    private banner(): HTMLElement {
        const banner = document.createElement('div');
        banner.className = 'progress-banner';
        const icon = document.createElementNS(SVG, 'svg');
        icon.setAttribute('class', 'progress-banner-icon');
        icon.setAttribute('viewBox', '0 0 16 16');
        icon.setAttribute('aria-hidden', 'true');
        const path = document.createElementNS(SVG, 'path');
        path.setAttribute('d', LOADING_ICON);
        icon.appendChild(path);
        banner.append(icon, document.createElement('span'));
        (banner.lastElementChild as HTMLElement).className = 'progress-banner-text';
        return banner;
    }
}
