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
// And every banner is said in a notification as well, for whoever has gone to
// another editor and no longer sees the panel: the layer tells the host which
// lines it is drawing, each by an id that lasts as long as the line does
// ('BannerItem'), and the host keeps a progress notification up for each, saying
// what it says, until it goes. What the host itself waits for on the panel's
// behalf - an object being inspected, a Save, a new revision - it puts in the
// panel as a line marked 'notified' ('data-notified'), which is drawn here like
// any other and not told back, since the host's notification is up already. A
// short confirmation ("Saved ...") is a line of the same kind with a check for
// an icon, which the host takes away after a few seconds. If an action taken in
// the panel fails, or PartCAD refuses it, that is said in a modal banner that
// blocks the panel until OK is pressed, and in an error notification too
// ('ModalBanners', below).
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
export type WorkingLine = Placed & { readonly textContent: string | null; readonly dataset?: DOMStringMap };

/** One banner, as the host is told of it to say it in a notification as well: by an id that lasts as long as its line. */
export interface BannerItem {
    id: number;
    text: string;
}

/**
 * Whether a working line was put in the panel by the host, which says it in a
 * notification of its own already ('data-notified').
 */
export function notified(line: WorkingLine): boolean {
    return line.dataset?.notified !== undefined;
}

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

/** The 'check' codicon, for a short confirmation: a line whose 'data-icon' is 'check'. */
export const CHECK_ICON =
    'M13.6572 3.13573C13.8583 2.9465 14.175 2.95614 14.3643 3.15722C14.5535 3.35831 14.5438 3.675 14.3428 ' +
    '3.86425L5.84277 11.8642C5.64597 12.0494 5.33756 12.0446 5.14648 11.8535L1.64648 8.35351C1.45121 8.15824 ' +
    '1.45121 7.84174 1.64648 7.64647C1.84174 7.45121 2.15825 7.45121 2.35351 7.64647L5.50976 10.8027L13.6572 3.13573Z';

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
    /** The id each line is told to the host by, for as long as it is in the document. */
    private readonly ids = new WeakMap<HTMLElement, number>();
    private lastId = 0;
    /** What the host was last told, so that it is told again only when that changes. */
    private told = '[]';
    private observer: MutationObserver | undefined;
    private scheduled = false;

    /**
     * 'onChange' is told the banners drawn that the host does not say already,
     * whenever they change: what the host says in its notifications.
     */
    constructor(
        private readonly layer: HTMLElement,
        private readonly root: HTMLElement,
        private readonly onChange?: (items: BannerItem[]) => void,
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
                banner = this.banner(line.dataset?.icon === 'check');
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
        const items = lines
            .filter((line) => !notified(line))
            .map((line) => ({ id: this.idOf(line), text: lineText(line) }));
        const told = JSON.stringify(items);
        if (told !== this.told) {
            this.told = told;
            this.onChange?.(items);
        }
    }

    /** The id a line is told to the host by: its own, from the first time it is drawn. */
    private idOf(line: HTMLElement): number {
        let id = this.ids.get(line);
        if (id === undefined) {
            id = this.lastId += 1;
            this.ids.set(line, id);
        }
        return id;
    }

    /** A new banner: VS Code's turning progress icon - or a check, for a confirmation - and room for what it says. */
    private banner(done: boolean): HTMLElement {
        const banner = document.createElement('div');
        banner.className = done ? 'progress-banner done' : 'progress-banner';
        const icon = document.createElementNS(SVG, 'svg');
        icon.setAttribute('class', 'progress-banner-icon');
        icon.setAttribute('viewBox', '0 0 16 16');
        icon.setAttribute('aria-hidden', 'true');
        const path = document.createElementNS(SVG, 'path');
        path.setAttribute('d', done ? CHECK_ICON : LOADING_ICON);
        icon.appendChild(path);
        banner.append(icon, document.createElement('span'));
        (banner.lastElementChild as HTMLElement).className = 'progress-banner-text';
        return banner;
    }
}

/*
 * Errors and refusals: a modal banner, which blocks the panel until OK is pressed.
 *
 * What the user did in the panel - a Save, a Post, Stage, a new revision, a
 * dependency declared, a slider let go, a file opened from a link - and what
 * came back as a failure or a refusal is said in the same middle of the panel,
 * in a banner of its own kind: VS Code's error icon, or its warning icon for
 * what PartCAD would not do as asked, the words, and OK. Until OK is pressed
 * nothing else in the panel can be clicked, typed into or focused - a backdrop
 * takes the pointer and everything else is 'inert' - since what the user did
 * next would be done on the assumption that the last thing worked. It is said
 * in an error notification (a warning one for a refusal) as well, for whoever
 * is looking at another editor. What a tab shows of an object - a list that
 * could not be had, an analysis that failed - is not an action's, and stays the
 * tab's to say.
 */

/** What a modal banner says. */
export interface Notice {
    /** What went wrong, or why it was refused, as the user is told it. */
    text: string;
    /** A few words above it: what was being done ("The settings were not saved"). */
    title?: string;
    /** Lines under it: the checks that failed, say. */
    details?: string[];
    /** 'refusal' for what PartCAD would not do as asked, with a warning icon; 'error' (the default) for what failed. */
    tone?: 'error' | 'refusal';
}

/** Where 'modalBanner' sends a notice: the panel's modal banners, or a test's recorder. */
export type NoticeSink = (notice: Notice) => Promise<void>;

let noticeSink: NoticeSink | undefined;

/**
 * Say that an action taken in the panel failed or was refused, in a modal
 * banner; resolved once OK has been pressed. Where nothing has said where
 * notices go - a test that does not ask - it is dropped.
 */
export function modalBanner(notice: Notice): Promise<void> {
    return noticeSink !== undefined ? noticeSink(notice) : Promise.resolve();
}

/** Send notices to 'sink' from now on (undefined drops them); the sink that was in place is returned. */
export function setNoticeSink(sink: NoticeSink | undefined): NoticeSink | undefined {
    const before = noticeSink;
    noticeSink = sink;
    return before;
}

/** The codicons a modal banner is drawn with, from '@vscode/codicons' ('src/icons/', CC BY 4.0), as 'LOADING_ICON' is. */
export const ERROR_ICON =
    'M8 1C4.14 1 1 4.14 1 8C1 11.86 4.14 15 8 15C11.86 15 15 11.86 15 8C15 4.14 11.86 1 8 1ZM8 14C4.691 14 2 11.309 ' +
    '2 8C2 4.691 4.691 2 8 2C11.309 2 14 4.691 14 8C14 11.309 11.309 14 8 14ZM10.854 5.854L8.708 8L10.854 10.146C11.049 ' +
    '10.341 11.049 10.658 10.854 10.853C10.756 10.951 10.628 10.999 10.5 10.999C10.372 10.999 10.244 10.95 10.146 ' +
    '10.853L8 8.707L5.854 10.853C5.756 10.951 5.628 10.999 5.5 10.999C5.372 10.999 5.244 10.95 5.146 10.853C4.951 ' +
    '10.658 4.951 10.341 5.146 10.146L7.292 8L5.146 5.854C4.951 5.659 4.951 5.342 5.146 5.147C5.341 4.952 5.658 4.952 ' +
    '5.853 5.147L7.999 7.293L10.145 5.147C10.34 4.952 10.657 4.952 10.852 5.147C11.047 5.342 11.047 5.659 10.852 ' +
    '5.854H10.854Z';
export const WARNING_ICON =
    'M14.831 11.965L9.206 1.714C8.965 1.274 8.503 1 8 1C7.497 1 7.035 1.274 6.794 1.714L1.169 11.965C1.059 12.167 1 ' +
    '12.395 1 12.625C1 13.383 1.617 14 2.375 14H13.625C14.383 14 15 13.383 15 12.625C15 12.395 14.941 12.167 14.831 ' +
    '11.965ZM13.625 13H2.375C2.168 13 2 12.832 2 12.625C2 12.561 2.016 12.5 2.046 12.445L7.671 2.195C7.736 2.075 ' +
    '7.863 2 8 2C8.137 2 8.264 2.075 8.329 2.195L13.954 12.445C13.984 12.501 14 12.561 14 12.625C14 12.832 13.832 13 ' +
    '13.625 13ZM8.75 11.25C8.75 11.664 8.414 12 8 12C7.586 12 7.25 11.664 7.25 11.25C7.25 10.836 7.586 10.5 8 ' +
    '10.5C8.414 10.5 8.75 10.836 8.75 11.25ZM7.5 9V5.5C7.5 5.224 7.724 5 8 5C8.276 5 8.5 5.224 8.5 5.5V9C8.5 9.276 ' +
    '8.276 9.5 8 9.5C7.724 9.5 7.5 9.276 7.5 9Z';

/** One notice as it is compared with those already up: the same words twice are said once. */
export function noticeKey(notice: Notice): string {
    return JSON.stringify([notice.tone ?? 'error', notice.title ?? '', notice.text, notice.details ?? []]);
}

/** One modal banner that is up, and how to tell whoever waits on it that OK was pressed. */
interface OpenNotice {
    key: string;
    element: HTMLElement;
    ok: HTMLButtonElement;
    closed: Promise<void>;
    resolve: () => void;
}

/**
 * The modal banners: stacked in the middle of the panel above the banners of
 * work under way, each with its own OK, and the panel blocked for as long as
 * any is up. The focus goes to the first one's OK and goes round their OKs
 * alone; no key reaches the panel's own handlers meanwhile; and when the last
 * is dismissed the focus goes back to where it was.
 */
export class ModalBanners {
    private readonly open: OpenNotice[] = [];
    /** What was made inert when the first banner went up, to be given back when the last goes. */
    private blocked: HTMLElement[] = [];
    private focusBefore: HTMLElement | null = null;

    /**
     * 'layer' holds the banners; 'backdrop' takes the pointer while one is up;
     * every other child of 'root' but those in 'keep' is made inert meanwhile.
     * 'onShown' is told each notice put up that the host does not say already,
     * to say it in a notification as well.
     */
    constructor(
        private readonly layer: HTMLElement,
        private readonly backdrop: HTMLElement,
        private readonly root: HTMLElement,
        private readonly keep: HTMLElement[],
        private readonly onShown?: (notice: Notice) => void,
    ) {
        layer.addEventListener('keydown', (event: KeyboardEvent) => this.onKey(event));
        // A click on the backdrop takes nothing - not the focus from OK either -
        // and the focus that leaves the banners otherwise, a click on their
        // words, say, is put back on OK. Only while this page has the focus:
        // a click elsewhere in VS Code is not called back here.
        backdrop.addEventListener('mousedown', (event: MouseEvent) => event.preventDefault());
        layer.addEventListener('focusout', (event: FocusEvent) => {
            const to = event.relatedTarget as Node | null;
            if (to !== null && this.layer.contains(to)) {
                return;
            }
            setTimeout(() => {
                const at = document.activeElement;
                if (this.open.length > 0 && document.hasFocus() && (at === null || !this.layer.contains(at))) {
                    this.open[0].ok.focus();
                }
            }, 0);
        });
    }

    /** Whether a modal banner is up. */
    public get blocking(): boolean {
        return this.open.length > 0;
    }

    /**
     * Put a notice up, unless the same one is up already; resolved once its OK
     * is pressed. 'notified' says the host has said it in a notification itself.
     */
    public show(notice: Notice, notified = false): Promise<void> {
        const key = noticeKey(notice);
        const same = this.open.find((entry) => entry.key === key);
        if (same !== undefined) {
            return same.closed;
        }
        if (!notified) {
            this.onShown?.(notice);
        }
        let resolve: () => void = () => undefined;
        const closed = new Promise<void>((done) => (resolve = done));
        const element = this.banner(notice);
        const ok = element.lastElementChild as HTMLButtonElement;
        const entry: OpenNotice = { key, element, ok, closed, resolve };
        ok.addEventListener('click', () => this.dismiss(entry));
        if (this.open.length === 0) {
            this.block();
        }
        this.open.push(entry);
        this.layer.appendChild(element);
        // The first one up is the one to answer first; one added under it waits its turn.
        this.open[0].ok.focus();
        return closed;
    }

    /** OK: take the banner down, and the block with the last of them. */
    private dismiss(entry: OpenNotice): void {
        const at = this.open.indexOf(entry);
        if (at < 0) {
            return;
        }
        this.open.splice(at, 1);
        entry.element.remove();
        if (this.open.length > 0) {
            this.open[0].ok.focus();
        } else {
            this.unblock();
        }
        entry.resolve();
    }

    private block(): void {
        this.focusBefore = (document.activeElement as HTMLElement | null) ?? null;
        this.backdrop.hidden = false;
        this.blocked = [];
        for (const child of Array.from(this.root.children) as HTMLElement[]) {
            if (!this.keep.includes(child) && child !== this.backdrop && !child.inert) {
                child.inert = true;
                this.blocked.push(child);
            }
        }
    }

    private unblock(): void {
        this.backdrop.hidden = true;
        for (const child of this.blocked) {
            child.inert = false;
        }
        this.blocked = [];
        const before = this.focusBefore;
        this.focusBefore = null;
        if (before !== null && before.isConnected && typeof before.focus === 'function') {
            before.focus();
        }
    }

    /**
     * Tab goes round the OKs, and nothing pressed here reaches the panel's own
     * key handlers, which would act on what the banner is in front of. Escape
     * does nothing: the banner goes when OK is pressed.
     */
    private onKey(event: KeyboardEvent): void {
        event.stopPropagation();
        if (event.key !== 'Tab' || this.open.length === 0) {
            return;
        }
        event.preventDefault();
        const oks = this.open.map((entry) => entry.ok);
        const at = oks.indexOf(document.activeElement as HTMLButtonElement);
        const next = at < 0 ? 0 : (at + (event.shiftKey ? oks.length - 1 : 1)) % oks.length;
        oks[next].focus();
    }

    /** A modal banner: the icon of its tone, what it says, and OK. */
    private banner(notice: Notice): HTMLElement {
        const tone = notice.tone ?? 'error';
        const banner = document.createElement('div');
        banner.className = `modal-banner ${tone}`;
        banner.setAttribute('role', 'alertdialog');
        banner.setAttribute('aria-modal', 'true');
        const icon = document.createElementNS(SVG, 'svg');
        icon.setAttribute('class', 'modal-banner-icon');
        icon.setAttribute('viewBox', '0 0 16 16');
        icon.setAttribute('aria-hidden', 'true');
        const path = document.createElementNS(SVG, 'path');
        path.setAttribute('d', tone === 'refusal' ? WARNING_ICON : ERROR_ICON);
        icon.appendChild(path);
        const body = document.createElement('div');
        body.className = 'modal-banner-body';
        if (notice.title) {
            const title = document.createElement('div');
            title.className = 'modal-banner-title';
            title.textContent = notice.title;
            body.appendChild(title);
        }
        const text = document.createElement('div');
        text.className = 'modal-banner-text';
        text.textContent = notice.text;
        body.appendChild(text);
        if (notice.details !== undefined && notice.details.length > 0) {
            const list = document.createElement('ul');
            list.className = 'modal-banner-details';
            for (const detail of notice.details) {
                const item = document.createElement('li');
                item.textContent = detail;
                list.appendChild(item);
            }
            body.appendChild(list);
        }
        const ok = document.createElement('button');
        ok.className = 'modal-banner-ok';
        ok.type = 'button';
        ok.textContent = 'OK';
        banner.append(icon, body, ok);
        banner.setAttribute('aria-label', notice.title ? `${notice.title}: ${notice.text}` : notice.text);
        return banner;
    }
}
