//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// An assembly pulled apart on screen: what the 3D tab's Explode slider holds.
//
// The items are on the stage already, each a group of its own, so pulling them
// apart is moving those groups: nothing is drawn again, and the view follows the
// slider as it is dragged. What this webview cannot know is which way each item
// goes and how far. That is the joints', and PartCAD's to say ('assembly.explode',
// 'partcad/assembly_explode.py'): the offsets it draws the assembly with when it
// is asked for with 'exploded=true', so that the slider's far end is that view and
// every position short of it a share of the way there.
//
// They are asked for once the slider is moved, and not with every show: working
// them out measures every item against what it is joined to, which a big assembly
// nobody pulls apart should not wait for. Moved before the answer is there, the
// slider goes on moving and the items catch up with it.
//
// The slider is the object's: another object starts whole, and the same one shown
// again - an edit, a cut - stays pulled apart as far as it was, by the offsets it
// had until PartCAD has said what they are now.
//
// Free of three.js and of the DOM, so that it can be tested outside a browser.
//

import { Vec3 } from './viewpoint';

/** Which item, by its index, each port the assembly maps from one is on, by the port's name. */
export type PortItems = ReadonlyMap<string, number>;

/** What an 'Explosion' moves, and whom it asks. */
export interface ExplosionCallbacks {
    /** Ask PartCAD how far each item moves; the answer quotes 'token'. */
    ask: (token: number) => void;
    /**
     * Move each item on the stage by 'fraction' of its offset, and each port in
     * 'ports' with the item it is on. 'moving' while the slider is being dragged.
     */
    apply: (offsets: readonly Vec3[], fraction: number, moving: boolean, ports: PortItems) => void;
    /** The items have come to rest somewhere new: the slider was let go, or an edit moved them. */
    onSettled: () => void;
    /** PartCAD could not say; the slider is back at nothing. */
    onFailed: (error: string) => void;
}

/** What PartCAD answered, as one offset per item, or undefined when it is not that. */
export function offsetsFrom(value: unknown): Vec3[] | undefined {
    if (!Array.isArray(value)) {
        return undefined;
    }
    const offsets: Vec3[] = [];
    for (const offset of value) {
        if (!Array.isArray(offset) || offset.length !== 3 || !offset.every((each) => Number.isFinite(each))) {
            return undefined;
        }
        offsets.push([offset[0], offset[1], offset[2]]);
    }
    return offsets;
}

/** Which port is on which item, as PartCAD answered it; what is not that says nothing. */
export function portItemsFrom(value: unknown): PortItems {
    const entries = typeof value === 'object' && value !== null ? Object.entries(value) : [];
    return new Map(entries.filter((entry): entry is [string, number] => Number.isInteger(entry[1])));
}

/** Whether two answers move every item alike. */
function sameOffsets(a: readonly Vec3[], b: readonly Vec3[]): boolean {
    return a.length === b.length && a.every((offset, item) => offset.every((value, axis) => value === b[item][axis]));
}

export class Explosion {
    /** How far apart, from 0 - the assembly as it is - to 1. */
    private share = 0;
    /** The slider is being dragged. */
    private moving = false;
    /** Let go before the items could be moved there: said to be settled once they are. */
    private settling = false;
    private offsets: Vec3[] | undefined;
    private ports: PortItems = new Map();
    /** The question out with PartCAD, by its token. */
    private asked: number | undefined;
    private lastToken = 0;
    /** How many items the assembly on screen has. */
    private items = 0;
    /** Whether that assembly is on the stage yet: until it is, what is drawn is the last show's. */
    private staged = false;

    constructor(private readonly callbacks: ExplosionCallbacks) {}

    public get fraction(): number {
        return this.share;
    }

    /** A show has begun, of an assembly of 'items' items: 'again' when it is the one that was on screen. */
    public show(items: number, again: boolean): void {
        this.items = items;
        this.staged = false;
        this.asked = undefined;
        if (!again) {
            this.share = 0;
            this.moving = false;
        }
        if (this.share === 0) {
            this.settling = false;
            this.offsets = undefined;
        } else {
            // An edit can have moved what is joined to what: asked again, and
            // drawn by what is known until it is answered.
            this.ask();
        }
    }

    /** The geometry of that show is on the stage, every item where the assembly puts it. */
    public onStage(): void {
        this.staged = true;
        if (this.share > 0) {
            this.apply();
        }
    }

    /** The slider was moved to 'fraction', or - 'final' - let go there. */
    public slide(fraction: number, final: boolean): void {
        this.share = Math.min(1, Math.max(0, fraction));
        this.moving = !final;
        this.settling = final;
        if (this.offsets === undefined && this.asked === undefined && this.share > 0) {
            this.ask();
        }
        this.apply();
    }

    /** PartCAD answered the question 'token', or could not. */
    public answer(token: number, value: unknown, error?: string, ports?: unknown): void {
        if (token !== this.asked) {
            return;
        }
        this.asked = undefined;
        const offsets = error === undefined ? offsetsFrom(value) : undefined;
        if (offsets === undefined || offsets.length !== this.items) {
            const known = this.offsets;
            this.offsets = undefined;
            this.share = 0;
            this.moving = false;
            this.settling = false;
            if (this.staged && known?.length === this.items) {
                this.callbacks.apply(known, 0, false, this.ports);
            }
            this.callbacks.onFailed(
                error ??
                    (offsets === undefined
                        ? 'PartCAD did not say how far its items move.'
                        : 'The assembly has changed since it was drawn: show it again.'),
            );
            return;
        }
        // An edit that moved them further apart, or closer: the show was fitted to where they were.
        if (!this.moving && this.offsets !== undefined && !sameOffsets(this.offsets, offsets)) {
            this.settling = true;
        }
        this.offsets = offsets;
        this.ports = portItemsFrom(ports);
        this.apply();
    }

    private ask(): void {
        this.lastToken += 1;
        this.asked = this.lastToken;
        this.callbacks.ask(this.lastToken);
    }

    /** Move the items to where the slider says, if they are there to be moved and it is known where to. */
    private apply(): void {
        if (!this.staged || this.offsets === undefined || this.offsets.length !== this.items) {
            return;
        }
        this.callbacks.apply(this.offsets, this.share, this.moving, this.ports);
        if (this.settling) {
            this.settling = false;
            this.callbacks.onSettled();
        }
    }
}
