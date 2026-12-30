//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The panel's tab strip.
//
// Which tabs apply depends on what is being shown, and changes under the user:
// an assembly has a bill of materials and instructions, a part has neither, and
// nothing at all has only the 3D view. The strip is therefore rebuilt on every
// show, keeping the selected tab when it survives the change - switching from
// one assembly to another must not throw the reader back to the 3D view - and
// falling back to the first one it can open when it does not.
//
// A tab can be left out, or shown and disabled. The panel's strips are fixed
// sets - 3D, 2D and Draft; the analyses; the five Manufacturing ones - that
// show every one of their tabs always and disable what does not apply, so that the layout does not shift
// from one object to the next and a missing tab reads as "not for this" rather
// than as "not there". The tab the user last opened is remembered through a
// spell of being disabled: back on an object it applies to, it is the one
// shown again.
//
// What the user clicked and what is on screen are kept apart for that reason.
// A strip falls back to another tab when the one clicked does not apply, and
// falling back is not the user changing their mind: the Manufacturing strip
// disables Build and Buy for the moment it takes to learn what is built and
// what is bought, and a reader who was on Buy has to land on Buy again when
// that answer arrives rather than on whatever the strip fell back to.
//
// Nor is something shown in passing. A colour opened from the explorer gives
// the Design strip one tab, CMF, which it then opens on for want of any other;
// the part opened after it should come up on the tab that was open before the
// colour, not on CMF because a colour was looked at in between ('transient').
//

import { el, empty } from './dom';
import { TabId } from './messages';

export interface TabSpec {
    id: TabId;
    label: string;
    pane: HTMLElement;
    /** Shown, but not for this object: it cannot be opened. */
    disabled?: boolean;
    /** Why, when it is disabled: the tab's tooltip. */
    hint?: string;
    /**
     * Opened by a click and never chosen for the user.
     *
     * For a tab that applies but has nothing worth opening on: Build vs Buy of a
     * part that has no stock is a table of one line, and the tab after it is the
     * one somebody opening the strip came for.
     */
    secondary?: boolean;
}

export class Tabs {
    private specs: TabSpec[] = [];
    /** The tab the user last clicked, whether or not it can be opened now. */
    private preferred: TabId | undefined;
    /**
     * What was last clicked for each kind of object, on a strip that keeps them
     * apart ('of'), and the kind on screen: a strip of studies, where a part is
     * asked another question than the assembly looked at before it.
     */
    private readonly chosenFor = new Map<string, TabId>();
    private kind: string | undefined;
    /** The tab on screen. */
    private selected: TabId | undefined;
    /**
     * A tab asked for from outside the panel ('pc ide view --manufacturing-buy'),
     * not yet opened.
     *
     * Kept apart from 'preferred' because it is stronger: it is opened even when
     * it is 'secondary', and it waits through a rebuild that does not offer it -
     * the Manufacturing strip disables Build and Buy until it knows what is
     * built and what is bought, and a request for Buy has to land on Buy when
     * that answer arrives. Opened once, and then forgotten -- and withdrawn by
     * anything the user does first: a click, or a change on the tab they are on.
     */
    private requested: TabId | undefined;
    /**
     * While the strip shows something in passing ('transient'): the tab that
     * was on screen before it, which the next ordinary rebuild goes back to in
     * place of the one on screen. Undefined while nothing is passing.
     */
    private passing: { before: TabId | undefined } | undefined;
    /**
     * Every pane this strip has ever been given.
     *
     * A pane dropped from the strip has to be hidden as it goes: the panes are
     * stacked on top of each other, so a Bill of Materials left visible when the
     * next show is a part - which has no such tab - would cover the 3D view with
     * the previous assembly's parts list.
     */
    private readonly known = new Set<HTMLElement>();

    /** How many things a tab has to say need looking at, by tab ('setCount'): kept through a rebuild of the strip. */
    private readonly counts = new Map<TabId, { count: number; title: string }>();

    constructor(
        private readonly bar: HTMLElement,
        private readonly onSelect: (id: TabId) => void,
    ) {
        this.bar.setAttribute('role', 'tablist');
    }

    /** The tabs on offer, for `pc ide state`. */
    public get offered(): { id: TabId; label: string; disabled: boolean }[] {
        return this.specs.map((spec) => ({ id: spec.id, label: spec.label, disabled: spec.disabled === true }));
    }

    /** The tab the panel is currently on, or undefined when none of them can be opened. */
    public get current(): TabId | undefined {
        return this.enabled(this.selected) ? this.selected : undefined;
    }

    /** Whether any tab of the strip can be opened: what a tab over this strip is enabled by. */
    public static anyEnabled(specs: TabSpec[]): boolean {
        return specs.some((spec) => !spec.disabled);
    }

    /**
     * Replace the strip, keeping the tab last clicked if it can still be opened.
     *
     * Otherwise the first one that can and is not 'secondary' - which is also
     * what a strip opened for the first time shows - and failing that the first
     * one that can. The tab shown is always announced ('onSelect'), because a
     * rebuild is a new object and whatever is on screen has to be asked for
     * again.
     *
     * 'keepCurrent' is a rebuild for the same object - the user changed
     * something the strip depends on - and keeps the tab on screen while it can
     * be opened, 'secondary' or not: a strip must not walk away from the tab the
     * user is working in.
     *
     * 'transient' is a rebuild for something shown in passing, whose tab is not
     * one anybody chose: the next rebuild that is not one chooses as if the tab
     * on screen were still the one before it.
     *
     * 'of' is the kind of object the strip is for, on a strip that remembers the
     * choice for each: for another kind it opens on the tab last clicked for
     * one of that kind, or, with none, on the first that can be.
     */
    public setTabs(specs: TabSpec[], options: { keepCurrent?: boolean; transient?: boolean; of?: string } = {}): void {
        this.specs = specs;
        if (options.of !== undefined && options.of !== this.kind) {
            this.kind = options.of;
            this.preferred = this.requested ?? this.chosenFor.get(options.of);
            this.selected = undefined;
        }
        if (options.transient === true && this.passing === undefined) {
            this.passing = { before: this.selected };
        }
        for (const spec of specs) {
            this.known.add(spec.pane);
        }
        for (const pane of this.known) {
            pane.hidden = true;
        }
        const keepCurrent = options.keepCurrent === true && this.enabled(this.selected);
        if (keepCurrent) {
            // A rebuild the user caused, by changing something on the tab they
            // are on: a request still waiting gives way to that, as it does to
            // a click, rather than pulling them off the tab they are using.
            this.requested = undefined;
        }
        const keep = keepCurrent ? this.selected : this.choose();
        if (options.transient !== true) {
            this.passing = undefined;
        }

        empty(this.bar);
        // One tab is not a choice; the strip would be a title bar for a view
        // there is no alternative to.
        this.bar.hidden = specs.length < 2;
        for (const spec of specs) {
            const button = el('button', 'tab', spec.label);
            button.setAttribute('role', 'tab');
            button.dataset.tab = spec.id;
            // Marked rather than made 'disabled': a disabled button takes no
            // pointer events, so a browser may show no tooltip over it - and the
            // tooltip is the one thing such a tab is there to say. A click on it
            // is refused by 'click()' instead.
            const disabled = spec.disabled === true;
            button.classList.toggle('disabled', disabled);
            button.setAttribute('aria-disabled', String(disabled));
            if (disabled && spec.hint) {
                button.title = spec.hint;
            }
            button.addEventListener('click', () => this.click(spec.id));
            this.markCount(button, spec.id);
            this.bar.appendChild(button);
        }

        if (keep !== undefined) {
            this.selected = undefined;
            this.select(keep);
        } else {
            // Nothing here applies. What was open last is kept in mind for the
            // next object that it does apply to.
            this.markSelected(undefined);
        }
    }

    /**
     * Open on 'id' at the next rebuild that offers it (see 'requested'), or forget
     * an earlier request that never came to anything when 'id' is undefined.
     *
     * It is also what the user is taken to want from then on, as a click is.
     */
    public request(id: TabId | undefined): void {
        this.requested = id;
        if (id !== undefined) {
            this.prefer(id);
        }
    }

    /**
     * Say on a tab how many things in it need looking at - the requirements that
     * are not met - with 'title' as what they are; none takes it off.
     */
    public setCount(id: TabId, count: number, title: string): void {
        if ((this.counts.get(id)?.count ?? 0) === count) {
            return;
        }
        if (count > 0) {
            this.counts.set(id, { count, title });
        } else {
            this.counts.delete(id);
        }
        for (const button of Array.from(this.bar.children) as HTMLElement[]) {
            if (button.dataset.tab === id) {
                // With the count that was there taken out.
                empty(button);
                button.textContent = this.specs.find((spec) => spec.id === id)?.label ?? '';
                this.markCount(button, id);
            }
        }
    }

    private markCount(button: HTMLElement, id: TabId): void {
        const said = this.counts.get(id);
        if (said !== undefined) {
            const badge = el('span', 'tab-count', String(said.count));
            badge.title = said.title;
            badge.setAttribute('aria-label', said.title);
            button.appendChild(badge);
        }
    }

    /** What the user is taken to want from now on, for the kind of object on screen. */
    private prefer(id: TabId): void {
        this.preferred = id;
        if (this.kind !== undefined) {
            this.chosenFor.set(this.kind, id);
        }
    }

    /** The user asked for a tab: remembered, and opened if it can be. */
    public click(id: TabId): void {
        if (!this.enabled(id)) {
            return;
        }
        // The user has chosen: a request still waiting for its tab is withdrawn.
        this.requested = undefined;
        this.prefer(id);
        this.select(id);
    }

    /** Switch to a tab, if it is one of the ones on offer and can be opened. */
    public select(id: TabId): void {
        if (!this.enabled(id)) {
            return;
        }
        const changed = this.selected !== id;
        this.selected = id;
        this.markSelected(id);

        if (changed) {
            this.onSelect(id);
        }
    }

    /** What a rebuilt strip opens on; see 'setTabs'. */
    private choose(): TabId | undefined {
        const open = this.specs.filter((spec) => !spec.disabled);
        const asked = open.find((spec) => spec.id === this.requested)?.id;
        if (asked !== undefined) {
            this.requested = undefined;
            return asked;
        }
        const usable = (id: TabId | undefined) => open.find((spec) => spec.id === id && !spec.secondary)?.id;
        // What was on screen before something shown in passing, rather than
        // what that left on screen.
        const onScreen = this.passing !== undefined ? this.passing.before : this.selected;
        return (
            usable(this.preferred) ??
            usable(onScreen) ??
            open.find((spec) => !spec.secondary)?.id ??
            open.find((spec) => spec.id === this.preferred)?.id ??
            open[0]?.id
        );
    }

    private enabled(id: TabId | undefined): boolean {
        return id !== undefined && this.specs.some((spec) => spec.id === id && !spec.disabled);
    }

    /** Show the pane of 'id' and nothing else, and say so on the buttons. */
    private markSelected(id: TabId | undefined): void {
        for (const spec of this.specs) {
            spec.pane.hidden = spec.id !== id;
        }
        for (const button of Array.from(this.bar.children) as HTMLElement[]) {
            const selected = button.dataset.tab === id;
            button.classList.toggle('current', selected);
            button.setAttribute('aria-selected', String(selected));
        }
    }
}
