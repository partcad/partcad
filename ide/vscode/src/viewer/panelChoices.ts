//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The boxes of the Digital Thread's view panels, as the user last left them:
// Grid and Axes, and - where the panel has them - Animate, Auto-fit, Opacity
// and an analysis result's "Conditions and findings on the model". Kept by the host in
// the extension's 'globalState', so that they are ticked again in every window
// and after a restart. One choice per tab, since the 3D and CAM tabs' panels,
// and each Analysis tab's, have boxes of their own.
//
// The renderer says what a panel's boxes are whenever one changes
// ('savePanelChoice'), and is told all of them each time it says 'ready'
// ('panelChoices'). What it sends is checked here rather than trusted: whatever
// is kept is read back into every later webview.
//

import * as vscode from 'vscode';

/** The 'globalState' key the choices are kept under. */
export const PANEL_CHOICES_KEY = 'partcad.viewer.panelChoices';

/**
 * The tabs whose panels have the boxes kept: the 3D view's two, and every
 * Analysis study a solver draws a result for ('SOLVED_TABS').
 */
export const PANEL_TABS = [
    '3d',
    'cam',
    'analysis-fea-static',
    'analysis-fea-dynamic',
    'analysis-fea-thermal',
    'analysis-cfd-internal',
    'analysis-cfd-external',
    'analysis-warpage',
] as const;

export type PanelTab = (typeof PANEL_TABS)[number];

/** The boxes only some panels have: said when the panel has them, left out otherwise. */
const OPTIONAL_BOXES = ['animate', 'autoFit', 'marks'] as const;

/** One panel's boxes: a Grid box per plane and the Axes box, then those of the others it has. */
export interface PanelChoice {
    planes: { xy: boolean; xz: boolean; yz: boolean };
    axes: boolean;
    /** Animate: whether the model turns on its own. */
    animate?: boolean;
    /** Auto-fit: whether showing the same object again fits it. */
    autoFit?: boolean;
    /** Opacity: how see-through the model is drawn, from 0 to 1. */
    opacity?: number;
    /** An analysis result's "Conditions and findings on the model". */
    marks?: boolean;
}

export type PanelChoices = Partial<Record<PanelTab, PanelChoice>>;

/** Whether 'tab' is one whose panel has the boxes. */
export function isPanelTab(tab: unknown): tab is PanelTab {
    return typeof tab === 'string' && (PANEL_TABS as readonly string[]).includes(tab);
}

/**
 * 'value' as a choice, or undefined when it is not one: every plane and the axes
 * must be said, as booleans. Another box is kept when it is a boolean, and the
 * opacity when it is a number from 0 to 1; either is left out otherwise.
 */
export function panelChoiceOf(value: unknown): PanelChoice | undefined {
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
    const choice: PanelChoice = { planes: { xy, xz, yz }, axes };
    for (const box of OPTIONAL_BOXES) {
        const ticked = (value as Record<string, unknown>)[box];
        if (typeof ticked === 'boolean') {
            choice[box] = ticked;
        }
    }
    const { opacity } = value as { opacity?: unknown };
    if (typeof opacity === 'number' && opacity >= 0 && opacity <= 1) {
        choice.opacity = opacity;
    }
    return choice;
}

/** What is kept, without anything that is not a choice of a known tab: an older or a damaged entry reads as none. */
export function readPanelChoices(state: vscode.Memento): PanelChoices {
    const kept = state.get<unknown>(PANEL_CHOICES_KEY);
    const choices: PanelChoices = {};
    if (typeof kept !== 'object' || kept === null) {
        return choices;
    }
    for (const [tab, value] of Object.entries(kept)) {
        const choice = panelChoiceOf(value);
        if (isPanelTab(tab) && choice !== undefined) {
            choices[tab] = choice;
        }
    }
    return choices;
}

/** Keep a panel's boxes; what is not a choice of a known tab is ignored, and false said. */
export async function rememberPanelChoice(state: vscode.Memento, tab: unknown, value: unknown): Promise<boolean> {
    const choice = panelChoiceOf(value);
    if (!isPanelTab(tab) || choice === undefined) {
        return false;
    }
    await state.update(PANEL_CHOICES_KEY, { ...readPanelChoices(state), [tab]: choice });
    return true;
}
