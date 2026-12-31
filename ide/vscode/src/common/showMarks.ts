//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Which of the shows this window asked for is still wanted.
//
// A show is pushed, not answered: the daemon builds the object and sends it
// over the viewer protocol, and the request that asked for it comes back with
// nothing but "done". So when the user moves on -- clicks another object while
// one is being built -- the request is cancelled ('common/cancellation.ts'),
// and that is not enough: none of the daemon's safe points is inside the
// exchange that sends a show, so a request cancelled past the last of them
// still shows what it built. It then lands after what replaced it. Between two
// renders that is a flash of the first, which the second covers when it is
// done. Over something the host shows itself -- a package, software, a colour --
// nothing comes after it, and the panel is left on the object the user moved
// off, under a header saying so.
//
// So every request of this window that shows something carries a mark, the
// daemon puts it on each show the request makes ('partcad_utils.shows.MARK',
// KEY_MARK in the Python protocol module), and a show carrying a mark of this
// window's that is not the newest is dropped. A mark is a generation: one is
// begun whenever something else is to be on screen, and what shows the object
// already there again -- a section, "Extra details", the CAM tab's drawing --
// is asked for under the one it was shown in.
//
// Every other show is drawn as it always was: one with no mark ('pc ide view'
// in a terminal, a notebook, a daemon older than the key) and one with a mark
// this window did not give -- two windows share the viewer port, and a show of
// one's can reach the other.
//

/** The parameter of a request that marks its shows: 'MARK' in 'partcad_utils/shows.py'. */
export const SHOW_MARK_PARAM = 'showMark';

export class ShowMarks {
    private generation = 0;

    /**
     * 'window' is what tells this window's marks from another's: anything no
     * other window would come up with.
     */
    constructor(
        private readonly window: string = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`,
    ) {}

    /**
     * Something else is to be on screen: whatever was asked for before is no
     * longer wanted. The mark for the requests that show what is.
     */
    public begin(): string {
        this.generation += 1;
        return this.current();
    }

    /** The mark of what is to be on screen now: what a request showing it again carries. */
    public current(): string {
        return `${this.window}/${this.generation}`;
    }

    /**
     * Whether a show carrying 'mark' is one this window asked for and has moved
     * on from. Not one of another's, and not one that carries none.
     */
    public stale(mark: unknown): boolean {
        return typeof mark === 'string' && mark.startsWith(`${this.window}/`) && mark !== this.current();
    }
}

/** This window's marks: what asks for a show and what takes one have to agree on which is the newest. */
export const showMarks = new ShowMarks();

/** 'params' with the mark its shows are to carry, where there is one: what a request that shows something sends. */
export function marked<T extends Record<string, unknown>>(params: T, mark: unknown): T {
    return typeof mark === 'string' && mark !== '' ? { ...params, [SHOW_MARK_PARAM]: mark } : params;
}
