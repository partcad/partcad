//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

/**
 * Telling a double-click on a PartCAD Explorer row from a click.
 *
 * A tree view has no double-click event. What VS Code does with a row's
 * `command` is run it whenever the row is *opened*: on a click (with
 * `workbench.list.openMode` at its default, `singleClick`) and again on the
 * double-click that follows, the second click itself being skipped -- with the
 * same arguments both times. So a double-click arrives as the row's command
 * run twice in quick succession, and the only thing that tells it from two
 * clicks is how close together they are.
 *
 * The first click has shown the object by then, and the second goes to its
 * declaration rather than showing it again (see `partcad.explorerClick` in
 * `extension.ts`). With `openMode` set to `doubleClick` a double-click is the
 * one open there is, and shows the object; "Go to Declaration" on the row's
 * context menu is the way to the declaration that works whatever the setting,
 * and from the keyboard.
 */

/** The command every row runs when it is opened, with the row. */
export const EXPLORER_CLICK = 'partcad.explorerClick';

/**
 * How far apart two clicks on one row may be and still be a double-click, in
 * milliseconds: the longest of the desktops' defaults (Windows and macOS 500,
 * GNOME and KDE 400). The interval the system uses is not one VS Code tells an
 * extension, and erring long only matters for two deliberate clicks on the same
 * row in under half a second.
 */
export const DOUBLE_CLICK_MS = 500;

/**
 * What identifies a row across refreshes of the tree: the tree makes new rows
 * each time. ``of`` is the kind of object a row of an item type of its own
 * stands for -- a broken row's -- since one name can be broken as two kinds
 * (a part and an assembly called 'body'), and VS Code refuses a tree in which
 * two rows have one id.
 */
export function rowKey(row: { itemType: string; pkg: string; name: string; of?: string }): string {
    const key = [row.itemType, row.pkg, row.name];
    if (row.of !== undefined) {
        key.push(row.of);
    }
    return JSON.stringify(key);
}

/** The clicks on the rows of one tree, as they arrive. */
export class DoubleClicks {
    private last: { key: string; at: number } | undefined;

    constructor(
        private readonly within: number = DOUBLE_CLICK_MS,
        private readonly now: () => number = Date.now,
    ) {}

    /**
     * Whether a click on the row ``key`` is the second of a double-click. A
     * click that is starts over: a third click is a first one again.
     */
    second(key: string): boolean {
        const at = this.now();
        const last = this.last;
        if (last !== undefined && last.key === key && at - last.at <= this.within) {
            this.last = undefined;
            return true;
        }
        this.last = { key, at };
        return false;
    }
}
