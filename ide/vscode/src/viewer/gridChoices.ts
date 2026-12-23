//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Grid and Axes boxes of the Digital Thread's view panels, as the user last
// left them: kept by the host in the extension's 'globalState', so that they are
// ticked again in every window and after a restart. One choice per tab, since
// the 3D and CAM tabs' panels, and each Analysis tab's, have boxes of their own.
//
// The renderer says what a panel's boxes are whenever one changes
// ('saveGridChoice'), and is told all of them each time it says 'ready'
// ('gridChoices'). What it sends is checked here rather than trusted: whatever
// is kept is read back into every later webview.
//

import * as vscode from 'vscode';

/** The 'globalState' key the choices are kept under. */
export const GRID_CHOICES_KEY = 'partcad.viewer.gridChoices';

/** The tabs whose panels have the Grid and Axes boxes: the 3D view's two, and the Analysis tabs ('ANALYSIS_TABS'). */
export const GRID_TABS = ['3d', 'cam', 'fea', 'cfd'] as const;

export type GridTab = (typeof GRID_TABS)[number];

/** One panel's boxes: a Grid box per plane, and the Axes box. */
export interface GridChoice {
    planes: { xy: boolean; xz: boolean; yz: boolean };
    axes: boolean;
}

export type GridChoices = Partial<Record<GridTab, GridChoice>>;

/** Whether 'tab' is one whose panel has the boxes. */
export function isGridTab(tab: unknown): tab is GridTab {
    return typeof tab === 'string' && (GRID_TABS as readonly string[]).includes(tab);
}

/** 'value' as a choice, or undefined when it is not one: every plane and the axes must be said, as booleans. */
export function gridChoiceOf(value: unknown): GridChoice | undefined {
    if (typeof value !== 'object' || value === null) {
        return undefined;
    }
    const { planes, axes } = value as { planes?: unknown; axes?: unknown };
    if (typeof planes !== 'object' || planes === null || typeof axes !== 'boolean') {
        return undefined;
    }
    const { xy, xz, yz } = planes as { xy?: unknown; xz?: unknown; yz?: unknown };
    if (typeof xy !== 'boolean' || typeof xz !== 'boolean' || typeof yz !== 'boolean') {
        return undefined;
    }
    return { planes: { xy, xz, yz }, axes };
}

/** What is kept, without anything that is not a choice of a known tab: an older or a damaged entry reads as none. */
export function readGridChoices(state: vscode.Memento): GridChoices {
    const kept = state.get<unknown>(GRID_CHOICES_KEY);
    const choices: GridChoices = {};
    if (typeof kept !== 'object' || kept === null) {
        return choices;
    }
    for (const [tab, value] of Object.entries(kept)) {
        const choice = gridChoiceOf(value);
        if (isGridTab(tab) && choice !== undefined) {
            choices[tab] = choice;
        }
    }
    return choices;
}

/** Keep a panel's boxes; what is not a choice of a known tab is ignored, and false said. */
export async function rememberGridChoice(state: vscode.Memento, tab: unknown, value: unknown): Promise<boolean> {
    const choice = gridChoiceOf(value);
    if (!isGridTab(tab) || choice === undefined) {
        return false;
    }
    await state.update(GRID_CHOICES_KEY, { ...readGridChoices(state), [tab]: choice });
    return true;
}
