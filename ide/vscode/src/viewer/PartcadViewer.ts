//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';
import { InFlight, isCancellation } from '../common/cancellation';
import { bytesOf } from '../common/framing';
import { Asking } from '../common/quotes';
import { readAllChoices, readChoices, writeChoices } from '../common/shops';
import { traceError, traceInfo, traceVerbose } from '../common/log/logging';
import { activity, ActivitySnapshot, Level, WorkHandle } from '../common/activity';
import { ViewerLookSettings, getViewerLookFromSetting, getViewerPerformanceDebugFromSetting } from '../common/settings';
import { SaveTarget, designShown, preferredTypes, recordShown, saveTo } from '../common/saveTo';
import { ShowMarks, showMarks } from '../common/showMarks';
import { resolvedStateDir } from '../common/stateDir';
import * as utils from '../utils';
import { declaredName } from '../common/objectParams';
import { InspectorReply, inspectorState } from '../inspection';
import { NO_AUTHOR, attachmentNames, gitAuthor } from './comments';
import {
    DeclaredParameters,
    Described,
    itemOf,
    packageFile,
    sameTarget,
    shownForState,
    typeChangeOf,
    withinPackage,
} from './header';
import { WebviewLedger } from './geometryStore';
import { linkedFile } from './links';
import { NO_IDENTITY, OPS_COMMANDS, OPS_TABS, OpsRequest, gitIdentity, opsArgs, refusalOf } from './operations';
import { detailsBytes, feedForPanel, filesAsBytes } from './payloads';
import { GltfPayload, MSG_CLEAR, MSG_SHOW, ViewerMessage, ViewerNode, glbOf } from './protocol';
import { readPanelChoices, rememberPanelChoice } from './panelChoices';
import { SpacenavClient } from './spacenav';

/**
 * One node as the webview is handed it: the same node, with its glTF as the
 * ArrayBuffer of the binary glTF itself, and measured.
 *
 * An ArrayBuffer because that is what VS Code posts to a webview as bytes - a
 * string is serialized into the message's JSON, which for a 25 MB assembly was a
 * quarter of a second here and as long again unpicking it on the other side - and
 * the buffer itself because it is what three's loader parses. Text from a
 * PartCAD from before binary frames is decoded here, once, as it arrives; Node
 * has zlib built in, and a webview would need a bundled inflater or a
 * DecompressionStream. The size travels because the renderer shows what it is
 * loading, and it is the size of the buffer.
 */
interface WebviewNode extends Omit<ViewerNode, 'gltf' | 'assembly' | 'sketches' | 'geometry'> {
    gltf?: ArrayBuffer;
    size?: number;
    assembly?: WebviewNode[];
    sketches?: Record<string, WebviewNode>;
    /**
     * The root's geometry table, each entry measured, and with its buffer only
     * where the webview does not hold it parsed already (see 'WebviewLedger').
     */
    geometry?: Record<string, { gltf?: ArrayBuffer; size: number }>;
}

/**
 * The tabs the panel offers, and the daemon operation behind each.
 *
 * The 3D view is not here: its contents arrive over the viewer protocol from
 * whichever 'partcad' asked for the shape to be shown, and are already in the
 * webview by the time a tab is looked at. Everything else is a question about
 * '<package>:<name>' that only this side can put to the daemon, so the renderer
 * asks and this answers -- see 'fetchTab'.
 */
/** What an object is, as its declaration says it: 'describe.object'. */
const DESCRIBE_OBJECT = 'partcad.describeObject';

/** The Requirements tab's Description and Images, written: 'describe.edit'. */
const DESCRIBE_EDIT = 'partcad.describeEdit';

/** How long the panel's webview has to say what its drawers hold, for 'pc ide state'. */
const HEADER_STATE_REPLY_MS = 3000;

const TAB_COMMANDS: Record<string, string> = {
    // What the object is required to be, and with 'verify' whether the model is
    // it - the verdicts 'pc qual test -f requirements' reaches.
    requirements: 'partcad.requirements',
    // What a package holds: the document 'pc design render' writes of it, with its
    // pictures, as its 'render:' section has it - rendered where they are not
    // there yet, into no file of the package.
    contents: 'partcad.packageContents',
    // Every test of one subtype of qualification 'pc qual test' runs on the
    // object, and with 'verify' its verdict: the subtype is the tab's (see
    // 'QUAL_TEST_TABS').
    basic: 'partcad.qualReport',
    topology: 'partcad.qualReport',
    other: 'partcad.qualReport',
    // What the object is made of and what each part of it declares; the user's
    // choices are added here, from this machine (see 'common/shops.ts').
    bvb: 'partcad.manufacturingTree',
    // The build plan, and the instruction pages it points into.
    build: 'partcad.manufacturingPlan',
    bom: 'partcad.bom',
    supply: 'partcad.supplyQuote',
    // The assembly instructions, as a document and as the file Save writes.
    assembly: 'partcad.assemblyGuide',
    // What a part declares for every analysis, read rather than run: asked once
    // for all four tabs, under the id of the group they are in, because which
    // of them apply is what decides whether the group does.
    analysis: 'partcad.caeList',
    // What each component of the object costs, for the 3D view's "Component
    // prices" callouts: asked under the Design group's id for the same reason,
    // since it is a question about the object the group shows rather than a tab.
    design: 'partcad.componentPrices',
    // Where each material of the object is, cluster by cluster, for the 3D
    // view's "Materials" callouts: asked under the 3D tab's own id, since only
    // it asks - the 2D tab's picture finds its own - and nothing else is.
    // eslint-disable-next-line @typescript-eslint/naming-convention
    '3d': 'partcad.materialClusters',
    // Running one scenario of one analysis. Every analysis is the one
    // operation; which of them is asked for travels as an argument, exactly as
    // every 'pc cae <analysis>' is one operation with the analysis in the
    // request - and the request's 'tab' is that argument: the analysis, not the
    // tab it is listed on, since the FEA tab lists three.
    fea: 'partcad.cae',
    dynamic: 'partcad.cae',
    thermal: 'partcad.cae',
    cfd: 'partcad.cae',
    warpage: 'partcad.cae',
    // One object to one file: a picture PartCAD renders itself, or a drawing
    // a package renders ('pc render -e').
    // eslint-disable-next-line @typescript-eslint/naming-convention
    '2d': 'partcad.renderInline',
    draft: 'partcad.renderInline',
    // What each item of the object is in - its colour, material and finish, as
    // 'pc info' says them and the 'cmf' check judges them - or, for a colour, a
    // material or a finish the explorer opened, what that declaration is.
    cmf: 'partcad.cmfInfo',
    // What a part's machine is and every setting it takes, read rather than
    // made: what the CAM tab lists, and is enabled by (see 'cam.settings').
    cam: 'partcad.camSettings',
    // What the object declares under 'multibody:', read rather than run; a
    // request naming one of them runs it instead (see 'SIMULATION_RUN'). Both of
    // the tabs that list them ask the same ('RUN_TABS').
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-multibody': 'partcad.simulateList',
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'qualification-multibody': 'partcad.simulateList',
    // The Operations tabs. Each asks several of the daemon's 'ops.*' questions
    // - Revisions its list, a status, comparisons and what the package was at
    // each revision - and which one travels as 'ops' (see 'OPS_COMMANDS' in
    // 'operations.ts'); this is what each asks when it names none.
    revisions: OPS_COMMANDS[OPS_TABS.revisions].command,
    dependencies: OPS_COMMANDS[OPS_TABS.dependencies].command,
    usedby: OPS_COMMANDS[OPS_TABS.usedby].command,
    impact: OPS_COMMANDS[OPS_TABS.impact].command,
    // The object header's questions, which are no tab's ('HeaderId' in the
    // webview's 'messages.ts'): what the object is, as its declaration says it
    // - and again with its images as bytes, for the top of the Requirements
    // tab - what it declares and is built with, and what 'pc info' says of it.
    header: DESCRIBE_OBJECT,
    description: DESCRIBE_OBJECT,
    parameters: 'partcad.objectParams',
    details: 'partcad.objectInfo',
};

/** What a Multibody tab asks when it names a scenario: run it, 'pc cae multibody -f <name>'. */
const SIMULATION_RUN = 'partcad.simulateRun';

/**
 * What the Multibody tab asks for a picture of a run from another viewpoint:
 * 'pc qual sim render -t png --at <moment>', drawn from what the run left and
 * never running it again (see 'FetchTabRequest.draw').
 */
const SIMULATION_DRAW = 'partcad.simulateDraw';

/**
 * What an Analysis tab asks when its controls draw its run otherwise - another
 * field, step, range or deformation, or a video of it: 'pc cae render -t
 * <format>', from what the run left and never solving it again (see
 * 'FetchTabRequest.draw').
 */
const CAE_DRAW = 'partcad.caeDraw';

/**
 * What the view panel's section sliders ask, on the 3D and CAM tabs - and the 3D
 * tab's "Extra details" box, and the CAM tab's settings: show the object again,
 * cut, drawn finely or not, or what its machine makes.
 */
const SHOW_SECTION = 'partcad.showSection';

/** What the 3D tab's Explode slider asks: how far each item of the assembly on screen moves ('assembly.explode'). */
const EXPLODE_OFFSETS = 'partcad.explodeOffsets';

/** The CAM tab's Save: write its settings into the part's declaration ('cam.save'). */
const SAVE_CAM = 'partcad.camSave';

/** The Requirements tab's forms: add a requirement, or remove one ('requirements.add', 'requirements.remove'). */
const EDIT_REQUIREMENT = 'partcad.requirementsEdit';

/** What the host is told of a reshow besides its section: how it is drawn, and what of it. */
interface DrawingRequest {
    extraDetails?: boolean;
    cam?: { machine?: string; settings?: Record<string, string | number | null> } | null;
}

/** The tabs that render the object to a file, which is then kept and can be saved. */
const RENDER_TABS = new Set(['2d', 'draft']);

/**
 * What shows an object of each kind, as the explorer does: what the panel asks
 * for when it wants another object on screen (see 'showObject').
 */
const INSPECT_COMMANDS: Record<string, string> = {
    part: 'partcad.inspectPart',
    assembly: 'partcad.inspectAssembly',
    scene: 'partcad.inspectScene',
    sketch: 'partcad.inspectSketch',
    interface: 'partcad.inspectInterface',
    // A file the package ships, which has nothing to render either ('showSoftware').
    software: 'partcad.inspectSoftware',
    // What an object is in, which has nothing to render: opened as the
    // explorer opens one (see 'showDeclaration').
    color: 'partcad.inspectCmf',
    material: 'partcad.inspectCmf',
    finish: 'partcad.inspectCmf',
};

/** The tabs whose answer carries a file to keep for Save: the render tabs, and the assembly instructions. */
const FILE_TABS = new Set([...RENDER_TABS, 'assembly']);

/** What the renderer sends with a 'fetchTab'; see 'FetchTabMessage' in 'webview/messages.ts'. */
interface FetchTabRequest extends RenderRequest {
    tab: string;
    token: number;
    /** On the Buy tab and for the component prices: which quotes to ask for again; see 'Asking' in 'common/quotes.ts'. */
    quotes?: Asking;
    implementation?: string;
    /** On an analysis tab: the remesh plugin's full name, or false for none; absent, the scenario's own. */
    remesh?: string | false;
    /** On the CFD tab: the point of a sweep whose model is asked for. */
    point?: string;
    /** On the Warpage tab: only what this run last answered, running nothing. */
    stored?: boolean;
    format?: string;
    plugin?: string;
    choices?: Record<string, 'build' | 'buy'>;
    recursive?: boolean;
    buildParts?: boolean;
    document?: boolean;
    verify?: boolean;
    /** Whether a scenario may be run to judge a feature, and the features to answer for (see 'FetchTabMessage'). */
    mayRun?: boolean;
    only?: string[];
    /**
     * On the Multibody tab: the simulation to run, by name; absent, the tab
     * asks what there is. On an analysis tab: the scenario to run, by name
     * ('pc cae <analysis> -f'); absent, every scenario is run.
     */
    scenario?: string;
    /** On the 2D and Multibody tabs: where the picture is looked at from, as the view panel says. */
    viewportOrigin?: number[];
    viewportUp?: number[];
    /** On the 2D and Draft tabs: what to cut the object to, as the view panel's sliders say. */
    section?: Record<string, [number, number]>;
    /** On the Draft tab, for a sketch: the one view its drawing is laid out with. */
    singleView?: string;
    /** On an Operations tab: which of the daemon's 'ops.*' questions this is, and what it is asked with. */
    ops?: OpsRequest;
    /**
     * Instead of filling the tab: what 'output.formats' says the subject's
     * types are and read, about the object on screen ('FormatsQuery' in the
     * webview's 'messages.ts').
     */
    formats?: { subject: string; verb?: string } & Record<string, unknown>;
    /**
     * On the Multibody tab, with 'scenario': a picture of its run drawn rather
     * than the run - the file type and the moment ('SIMULATION_DRAW').
     */
    draw?: {
        format: string;
        at?: string;
        live?: boolean;
        closeOnCancel?: boolean;
        keepUp?: boolean;
        size?: string;
        fps?: number;
    };
    /** On the Multibody tab, for a run: false for its verdict alone ('qual.simulate' 'pictures'). */
    pictures?: false;
}

/** What a tab asks the daemon with when it asks for the file types of its subject ('outputFormatsRequest'). */
const OUTPUT_FORMATS = 'partcad.outputFormats';

/** A value of a key, as one that cannot be told apart from another value is not: JSON, and nothing for absent. */
function keyed(value: unknown): string {
    return value === undefined ? '' : JSON.stringify(value);
}

/**
 * What a request a tab makes is kept in flight under, which a newer request
 * under the same key takes back ('InFlight'), or undefined for one nothing
 * takes back - a run. Exported for the tests.
 *
 * It names the run it is about (review D2): a watch, a picture or an animated
 * glTF of one simulation, run with one plugin; a drawing of one scenario's run,
 * by one solver and one remesh, at one point of a sweep; the file types of one question. Keyed by the
 * tab and the type alone, choosing simulation B while A was watched cancelled
 * A's watch, and the row of A was left running for good.
 *
 * A picture of a run is one of each moment: the newer 'before' takes back the
 * older 'before' of that run, and no run, no 'after', and nothing of another
 * run. An analysis's run drawn again is one at a time: any newer choice about
 * it - a model coloured anew, or its video - takes back what is in flight for
 * it, and nothing of another run.
 */
export function inFlightKey(
    message: Pick<
        FetchTabRequest,
        'tab' | 'formats' | 'scenario' | 'plugin' | 'implementation' | 'remesh' | 'point' | 'draw'
    > & {
        ops?: { method?: string };
    },
    command: string,
    operations: string | undefined,
): string | undefined {
    const { tab } = message;
    if (message.formats) {
        return `${tab}:formats:${keyed(message.formats)}`;
    }
    if (command === SIMULATION_RUN || (ANALYSES.has(tab) && command !== CAE_DRAW)) {
        return undefined;
    }
    if (command === SIMULATION_DRAW) {
        const run = `${keyed(message.scenario)}\u0000${keyed(message.plugin)}`;
        // A watch of a run and its video asked for this editor are both its
        // 'webm', and neither takes the other back (review E1).
        const live = message.draw?.live === true ? '+live' : '';
        return `${tab}:draw:${run}:${message.draw?.format ?? ''}${live}:${message.draw?.at ?? ''}`;
    }
    if (command === CAE_DRAW) {
        // One of each run: any newer choice about it - another colouring, or
        // "Play" - takes back what is in flight for it (review D8).
        return `${tab}:draw:${keyed(message.scenario)}\u0000${keyed(message.implementation)}\u0000${keyed(message.remesh)}\u0000${keyed(message.point)}`;
    }
    if (operations !== undefined) {
        return `${tab}:${message.ops?.method ?? operations}`;
    }
    return tab;
}

/** A file a render tab is showing, kept until the next one replaces it. */
interface RenderedFile {
    /** Where it is kept: a temporary directory of this panel's. */
    file: string;
    /** The name PartCAD gave it, which is what the save dialog proposes. */
    filename: string;
    extension: string;
}

/**
 * What a request's 'tab' names when it runs a scenario: the analysis it is of,
 * which is what it asks 'cae.analyze' for, and not the tab it is listed on. The
 * renderer's 'ANALYSES' is the same list.
 */
/** "Save to ..." on a tab ('SaveToMessage' in the webview's 'messages.ts'). */
export interface SaveToRequest {
    tab: string;
    shown?: Record<string, unknown>;
    scenario?: string;
    implementation?: string;
    /** An analysis's remesh where its tab says otherwise than the scenario ('SaveToMessage.remesh'). */
    remesh?: string | false;
    point?: string;
    plugin?: string;
    nothingYet?: string;
}

const ANALYSES = new Set(['fea', 'dynamic', 'thermal', 'cfd', 'warpage']);

/**
 * The Qualification tabs drawn from 'qual.report', and the subtype of
 * qualification each asks for: the host's copy of 'QUAL_TEST_TABS' in
 * 'webview/messages.ts', which it does not import.
 */
const QUAL_TEST_TABS: Record<string, string> = { basic: 'basic', topology: 'topology', other: 'other' };

function isQualTestTab(tab: string): boolean {
    return Object.prototype.hasOwnProperty.call(QUAL_TEST_TABS, tab);
}

/**
 * Whether a tab lists an object's multibody scenarios and runs them: Analysis >
 * Multibody, or Qualification > Multibody ('RUN_TABS' in 'webview/messages.ts').
 */
function isRunTab(tab: string): boolean {
    return tab === 'analysis-multibody' || tab === 'qualification-multibody';
}

/** A message from the panel, as it posts one ('reportMessage' in 'src/webview/banners.ts'), or undefined for anything else. */
export function readLogMessage(
    raw: unknown,
): { level: Level; text: string; title?: string; details?: string[] } | undefined {
    if (typeof raw !== 'object' || raw === null) {
        return undefined;
    }
    const { level, text, title, details } = raw as Record<string, unknown>;
    if ((level !== 'error' && level !== 'warning' && level !== 'info') || typeof text !== 'string') {
        return undefined;
    }
    return {
        level,
        text,
        ...(typeof title === 'string' ? { title } : {}),
        ...(Array.isArray(details) ? { details: details.map(String) } : {}),
    };
}

/** How often the panel is sent the model at most, in milliseconds: an action ends and starts hundreds of times a second. */
const ACTIVITY_POST_MS = 100;

/**
 * The "Digital Thread" editor tab.
 *
 * A webview panel rather than a view in the side bar: a 3D model wants the whole
 * editor area, and it has to survive being switched away from, which is what
 * 'retainContextWhenHidden' buys (reloading the webview would drop the model,
 * the camera the user set up, and every tab already fetched).
 */
export class PartcadViewer implements vscode.Disposable {
    public static readonly viewType = 'partcadViewer';
    public static readonly title = 'Digital Thread';

    private panel: vscode.WebviewPanel | undefined;
    /** The work the webview does itself - a model read into the 3D view - as actions of the model, by the webview's id. */
    private readonly webviewWork = new Map<string, { op: string; target: string; handle: WorkHandle }>();
    /** Told when the panel comes on screen or goes off it: the notifications follow ('activityNotifications.ts'). */
    private readonly visibilityListeners = new Set<() => void>();
    /** The model is posted to the panel at most every ACTIVITY_POST_MS: whether a post is waiting. */
    private activityTimer: ReturnType<typeof setTimeout> | undefined;
    /**
     * The show on screen, with its geometry decoded - every payload the
     * ArrayBuffer of its binary glTF - so that showing it again, into a panel
     * opened afresh or a webview that reloaded, is a post and not a decode.
     */
    private lastShow: ViewerMessage | undefined;
    /** What the webview holds parsed, by digest; see 'WebviewLedger'. Empty for a webview that has just booted. */
    private readonly ledger = new WebviewLedger();
    /** The `pc ide state` questions the webview has not answered yet, by token. */
    private readonly stateReplies = new Map<number, (reply: ViewerStateReply | undefined) => void>();
    private stateRequests = 0;
    private readonly headerReplies = new Map<number, (reply: InspectorReply | undefined) => void>();

    /**
     * What the daemon last said of the object on screen, for its header: what
     * it is and what it declares. Of the show it was asked for ('of'), and
     * dropped with it; what a change asked for in a drawer is made with, and
     * what 'pc ide state' reports while the webview does not answer.
     */
    private header: { of: ViewerMessage; described?: Described; declared?: DeclaredParameters } | undefined;
    /** The configured CAE implementations, once the daemon has been asked. */
    private configuredCae: Record<string, string> | undefined;
    /**
     * spacenavd, while the panel exists and the SpaceMouse is enabled - on Linux,
     * where the renderer cannot see the device itself. See 'spacenav.ts'.
     */
    private spacenav: SpacenavClient | undefined;
    /** Whether a remote window has said why spacenavd is not there; once is enough. */
    private spacenavHinted = false;
    private readonly disposables: vscode.Disposable[] = [];
    /**
     * What each render tab is showing, as a file on this machine.
     *
     * The daemon sends the bytes rather than a path - it may be on another
     * machine - and they are written here, into a temporary directory, so that
     * Save is a copy of the file on screen rather than a second render that
     * could come out different. One per tab: a new render replaces the file.
     */
    private readonly rendered = new Map<string, RenderedFile>();
    /**
     * The newest request of each render tab. The renderer drops an answer that
     * is not the one it waits for, and so must this side: a PNG asked for and
     * then an SVG can come back the other way round, and the file kept for Save
     * has to be the one on screen.
     */
    private readonly latestRender = new Map<string, number>();
    private renderDirectory: string | undefined;
    /**
     * The Multibody tab's video, full screen: what this did to the window for
     * it, to be undone -- and nothing more -- when it comes back. Undefined
     * while it is not full screen.
     */
    private videoFullscreenState: { maximized: boolean } | undefined;
    /**
     * The daemon requests made for the panel and not answered yet.
     *
     * Cancelled as soon as the panel will drop their answers, rather than left
     * to run while every request behind them waits: all of them whenever a show
     * is posted to the webview or the panel is cleared or closed (the renderer
     * forgets every request it had in flight then), and one tab's when that tab
     * is asked again (the renderer waits for the newest only). A show is posted
     * for another object, and also again for the same one - to a webview that
     * reloaded and said 'ready', to one that said 'geometryMissing', to a panel
     * opened afresh - and the renderer starts over each time: see 'post'. A run
     * of an analysis or a simulation is never replaced by another: each is the
     * answer to a question of its own (see 'runAnalysis' in the renderer).
     */
    private readonly inFlight = new InFlight();

    /**
     * 'memento' is where the view panels' boxes are kept between windows: the
     * extension's 'globalState'. Left out, they are not kept ('panelChoices.ts').
     *
     * 'marks' says which of the shows this window asked for is still wanted
     * ('common/showMarks.ts'): what a show made here begins another of, and
     * what a show arriving is held to ('handle').
     */
    constructor(
        private readonly extensionUri: vscode.Uri,
        private readonly memento?: vscode.Memento,
        private readonly marks: ShowMarks = showMarks,
    ) {
        // What PartCAD is doing, drawn as the panel's banners whenever it changes.
        const stopActivity = activity.onChange(() => this.postActivitySoon());
        this.disposables.push(
            { dispose: stopActivity },
            vscode.workspace.onDidChangeConfiguration((event) => {
                if (event.affectsConfiguration('partcad.spaceMouse')) {
                    this.updateSpaceMouse();
                }
                if (
                    event.affectsConfiguration('partcad.viewer.performanceDebug') ||
                    event.affectsConfiguration('partcad.viewer.background') ||
                    event.affectsConfiguration('partcad.viewer.studioLighting') ||
                    event.affectsConfiguration('partcad.viewer.ambientLight')
                ) {
                    this.updateViewerConfig();
                }
            }),
            // Whether this panel is where the user is changes with the window's focus
            // as well as with the panel's own visibility.
            vscode.window.onDidChangeWindowState(() => this.postSpaceMouseState()),
        );
    }

    /** Whether the viewer tab currently exists. */
    public get isOpen(): boolean {
        return this.panel !== undefined;
    }

    /** The column the viewer is in, where it is open. */
    public get column(): vscode.ViewColumn | undefined {
        return this.panel?.viewColumn;
    }

    /** Where the Quotes view is, if it is open: the two share a column, whichever was opened first. */
    public neighbour: () => Pick<vscode.WebviewPanel, 'viewColumn' | 'visible'> | undefined = () => undefined;

    private newColumn(): vscode.ViewColumn {
        return this.neighbour()?.viewColumn ?? vscode.ViewColumn.Beside;
    }

    /** Open the viewer (or bring it forward) without changing what it displays. */
    public reveal(preserveFocus = true): void {
        if (this.panel !== undefined) {
            this.panel.reveal(undefined, preserveFocus);
            return;
        }
        this.create(this.newColumn(), preserveFocus);
        if (this.lastShow !== undefined) {
            // Reopening after a close should not leave an empty canvas when we
            // still know what was in it. Its geometry is still here, decoded; a
            // file rendered into the panel that closed is not on screen to save.
            this.forgetRendered();
            this.post(this.lastShow);
        }
    }

    /** Adopt a panel VS Code restored from a previous session. */
    public restore(panel: vscode.WebviewPanel): void {
        this.panel?.dispose();
        this.attach(panel);
    }

    /**
     * Show a colour, a material or a finish: what the explorer does with one.
     *
     * Not through PartCAD as everything else that is shown is, because there is
     * nothing to draw: a declaration is what an object is in, and has no shape
     * to tessellate or send over the viewer protocol. So the show is made here,
     * with no object in it, and the panel asks the daemon what the declaration
     * is when its CMF tab opens ('cmf.info'), as it asks about anything else -
     * which is why the show carries the package and the kind: a declaration's
     * name is no object's, and only the kind says which of the three to look in.
     * No tab is asked for: a declaration's panel has the one.
     */
    public showDeclaration(pkg: string, name: string, kind: string): void {
        this.showHere({ type: MSG_SHOW, name, kind, package: pkg, object: null });
    }

    /**
     * Show a package: what the explorer does with one.
     *
     * Made here for the reason a declaration's show is: a package has no shape
     * to send over the viewer protocol. What the panel has to say about it - its
     * requirements, its revisions, what uses it - it asks the daemon, as it asks
     * about any object, with the package as both the package and the name.
     */
    public showPackage(pkg: string): void {
        this.showHere({ type: MSG_SHOW, name: pkg, kind: 'package', package: pkg, object: null });
    }

    /**
     * Show a software object: what the explorer does with one.
     *
     * Made here for the reason a package's show is: software is a file the
     * package ships and has no shape to send over the viewer protocol. The
     * panel says what it is in its header, and asks the daemon what it is
     * required to be and what became of it, as it asks about any object.
     */
    public showSoftware(pkg: string, name: string): void {
        this.showHere({ type: MSG_SHOW, name, kind: 'software', package: pkg, object: null });
    }

    /**
     * Show something this host makes the show of itself, with no render behind
     * it: a package, software, a colour, a material or a finish.
     *
     * It is on screen at once, and nothing comes after it. So a render asked
     * for before it and still under way has to be told apart when its show
     * arrives, or the panel ends up on the object the user moved off: this
     * begins a mark, which makes every show asked for before it stale
     * ('common/showMarks.ts').
     */
    private showHere(message: ViewerMessage): void {
        this.marks.begin();
        this.handle(message);
    }

    /** Whether the panel shows this object now, with whatever values: what a conversion asks before it shows it again. */
    public shows(kind: string, pkg: string, name: string): boolean {
        const shown = this.lastShow;
        return (
            this.panel !== undefined &&
            shown !== undefined &&
            shown.kind === kind &&
            shown.package === pkg &&
            declaredName(shown.name ?? '') === declaredName(name)
        );
    }

    /** A type picked in the Details drawer was not converted to: its list goes back to the type the object has. */
    public typeUnchanged(kind: string, pkg: string, name: string, value: string | undefined): void {
        void this.panel?.webview.postMessage({ type: 'typeUnchanged', kind, package: pkg, name, value });
    }

    /** What the daemon said of the object on screen, where it has: nothing of another show's. */
    private headerOf(target: ViewerMessage | undefined): NonNullable<PartcadViewer['header']> | undefined {
        return this.header !== undefined && this.header.of === target ? this.header : undefined;
    }

    /**
     * The `inspector` entry of `pc ide state`, which outlived the view it was
     * named after: the object on screen, the rows of its Details drawer and
     * the fields of its Parameters drawer.
     *
     * What the fields hold *now* is only in the webview - somebody may have
     * typed a value and not pressed Apply - so it is asked, and when it cannot
     * answer (the panel closed, or behind another tab) the state says the
     * values it reports are the applied ones ('live').
     */
    public async inspectorState(): Promise<unknown> {
        const shown = this.lastShow;
        if (shown === undefined || !shown.package || !shown.name) {
            return null;
        }
        const known = this.headerOf(shown);
        const reply = await this.askHeaderState();
        return inspectorState(shownForState(shown, known?.described, known?.declared), reply);
    }

    private askHeaderState(): Promise<InspectorReply | undefined> {
        const panel = this.panel;
        if (panel === undefined) {
            return Promise.resolve(undefined);
        }
        const token = ++this.stateRequests;
        return new Promise((resolve) => {
            const timer = setTimeout(() => finish(undefined), HEADER_STATE_REPLY_MS);
            const finish = (reply: InspectorReply | undefined) => {
                clearTimeout(timer);
                this.headerReplies.delete(token);
                resolve(reply);
            };
            this.headerReplies.set(token, finish);
            panel.webview.postMessage({ type: 'headerState', token }).then(
                (delivered) => {
                    if (!delivered) {
                        finish(undefined);
                    }
                },
                () => finish(undefined),
            );
        });
    }

    /** Route a protocol message from a connected PartCAD to the webview. */
    public handle(message: ViewerMessage): void {
        if (message.type === MSG_CLEAR) {
            this.lastShow = undefined;
            this.inFlight.cancelAll();
            void this.panel?.webview.postMessage({ type: 'clear' });
            return;
        }
        if (message.type !== MSG_SHOW) {
            return;
        }
        if (this.marks.stale(message.mark)) {
            // Asked for by this window, which has asked for something else
            // since: a render cancelled past the last point it could be stopped
            // at, showing what it built all the same. What replaced it is on
            // screen, or on its way.
            traceVerbose(
                `Digital Thread: not showing '${message.package ?? ''}:${message.name ?? ''}', asked for before what is shown now`,
            );
            return;
        }

        let object: ViewerNode | null;
        try {
            object = message.object ? decoded(message.object) : null;
        } catch (error: any) {
            traceError(`Digital Thread: failed to decode the geometry: ${error.message}`);
            activity.error(`Digital Thread: failed to decode the geometry: ${error.message}`);
            return;
        }

        // "The same object again" is whoever sent the show's to say, by what
        // it showed last - and what it showed last is not always what is on
        // screen: a show of its own that was dropped above, or one this host
        // made since. Kept only for the object the panel shows, so that the
        // ticks, the section and the settings tried are never another's.
        const again =
            this.lastShow !== undefined &&
            this.lastShow.package === message.package &&
            this.lastShow.name === message.name;
        this.lastShow = { ...message, object, keepCamera: message.keepCamera === true && again };
        // A file rendered for the previous object is not this one's to save.
        this.forgetRendered();

        // Showing something is what opens the viewer: the user asked to inspect
        // an item, and an inspection with nowhere to draw is not useful.
        if (this.panel === undefined) {
            this.create(this.newColumn(), true);
        } else if (!this.panel.visible && message.keepCamera !== true) {
            // Behind the Quotes view, which has its column: what was chosen since is to be seen.
            const quotes = this.neighbour();
            if (quotes?.visible === true && quotes.viewColumn === this.panel.viewColumn) {
                this.panel.reveal(undefined, true);
            }
        }
        this.post(this.lastShow);
    }

    /**
     * The shop in use is another one, or its tools are: how the object on
     * screen is made may be another answer, so its tabs are asked again, with
     * the view left as it is.
     */
    public shopChanged(): void {
        if (this.panel !== undefined && this.lastShow !== undefined) {
            this.forgetRendered();
            this.post({ ...this.lastShow, keepCamera: true, tab: undefined, scenario: undefined });
        }
    }

    /**
     * Post a decoded show to the webview, with the buffers of what it does not
     * hold and the word to let go of what it no longer needs.
     */
    private post(message: ViewerMessage): void {
        // Nothing asked for before this is going to be looked at: the renderer
        // forgets every request it has in flight when it is shown something,
        // the same object posted again included ('show' in 'webview/viewer.ts'),
        // and asks again for what it still wants.
        this.inFlight.cancelAll();
        const panel = this.panel;
        if (panel === undefined) {
            return;
        }
        const sizes = new Map<string, number>();
        for (const [digest, glb] of Object.entries(message.object?.geometry ?? {})) {
            if (glb instanceof ArrayBuffer) {
                sizes.set(digest, glb.byteLength);
            }
        }
        const { send, evict } = this.ledger.plan(sizes);
        const object = message.object ? forWebview(message.object, send) : null;

        const delivered = panel.webview.postMessage({
            type: 'show',
            name: message.name ?? null,
            kind: message.kind ?? null,
            // What the panel's other tabs are about. A 'partcad' that does not
            // send it (an older one, or a shape belonging to no package) leaves
            // the renderer showing the 3D view alone.
            package: message.package ?? null,
            keepCamera: message.keepCamera === true,
            // Which tab to open on, when the show asked for one. Passed as it
            // came: the renderer is what knows its tabs, and what applies.
            tab: typeof message.tab === 'string' ? message.tab : null,
            // And which of that tab's scenarios to select, when it lists them
            // ('pc ide view --analysis-fea --scenario loaded'). Passed as it
            // came, for the same reason: what the object declares is the
            // renderer's to know.
            scenario: typeof message.scenario === 'string' ? message.scenario : null,
            // What the object was cut to, and null for the whole of it -- passed
            // as it came, absent included: a PartCAD that does not send it
            // cannot cut, and the view panel offers it no section sliders.
            section: message.section === undefined ? undefined : (message.section ?? null),
            // What of a cut could not be cut, the sentences as PartCAD said them.
            uncut: Array.isArray(message.uncut)
                ? message.uncut.filter((reason): reason is string => typeof reason === 'string')
                : undefined,
            // How it was drawn - the "Extra details" box - and, for the CAM
            // tab's drawing, what of the part's machine: each as it came, absent
            // from a PartCAD that does not say.
            extraDetails: typeof message.extraDetails === 'boolean' ? message.extraDetails : undefined,
            exploded: message.exploded === true ? true : undefined,
            // The values it was built with, by parameter, as it came: what the
            // header says it with. Absent from a PartCAD that does not say.
            params: message.params && typeof message.params === 'object' ? message.params : undefined,
            cam: message.cam ?? undefined,
            // How it says it is seen - a scene's background and lighting - as it
            // came: the renderer lays it over the settings below ('look.ts').
            look: message.look ?? undefined,
            // And what PartCAD's configuration says of every pane's look,
            // which it lays under the settings: absent says nothing is set.
            configuredLook: message.configuredLook ?? undefined,
            // The object as it arrived, geometry aside: the hierarchy, the
            // placements, the ports and the interfaces are PartCAD's account of
            // what is on screen, and this side knows nothing about assemblies,
            // ports or interfaces.
            object,
            // What the webview is to let go of, which it does before it reads
            // the rest; see 'WebviewLedger'.
            evict,
            config: this.viewerConfig(),
        });
        // Not delivered, the ledger says the webview holds what it was never
        // given; the next show then sends everything.
        delivered.then(
            (ok) => {
                if (!ok) {
                    this.ledger.clear();
                }
            },
            () => this.ledger.clear(),
        );
    }

    /**
     * Fill one of the panel's tabs in, on the renderer's request.
     *
     * 'token' is the renderer's generation of the object the request was made
     * for; it comes back untouched so that an answer arriving after the user
     * moved on can be dropped there rather than painted over what is now on
     * screen. A refusal is an answer too: asking for the instructions of an
     * assembly that has no assembly steps is told why, and the reader sees that
     * instead of an empty tab.
     */
    private async fetchTab(message: FetchTabRequest): Promise<void> {
        const { tab, token, implementation, format, plugin } = message;
        // What a render tab's control pane asked for; see 'RenderRequest'.
        const render: RenderRequest = message;
        if (FILE_TABS.has(tab)) {
            // Before anything is awaited: two requests in flight reach the
            // awaits below in either order, and the one to keep the file of is
            // the newest asked for, not the last to get this far. Tokens only
            // grow, so the larger one is the newer.
            this.latestRender.set(tab, Math.max(token, this.latestRender.get(tab) ?? 0));
        }
        const analysis = ANALYSES.has(tab);
        // Every file in the answer as bytes, which the panel makes a Blob URL
        // of, whether the daemon sent it so or as base64 (see 'payloads.ts').
        const post = (payload: { data?: unknown; error?: string; cancelled?: true }) => {
            filesAsBytes(tab, payload.data);
            void this.panel?.webview.postMessage({ type: 'tabData', tab, token, ...payload });
        };

        const operations = Object.prototype.hasOwnProperty.call(OPS_TABS, tab);
        // Only a question: a change is asked with 'opsWrite', which nothing cancels.
        const asked = operations && message.ops ? OPS_COMMANDS[message.ops.method] : undefined;
        const command = message.formats
            ? OUTPUT_FORMATS
            : isRunTab(tab) && message.scenario && message.draw
              ? SIMULATION_DRAW
              : analysis && message.scenario && message.draw
                ? CAE_DRAW
                : isRunTab(tab) && message.scenario
                  ? SIMULATION_RUN
                  : operations && message.ops
                    ? asked && !asked.writes
                        ? asked.command
                        : undefined
                    : TAB_COMMANDS[tab];
        if (command === undefined) {
            post({ error: `There is nothing to fill the '${tab}' tab with.` });
            return;
        }
        const target = this.lastShow;
        if (!target?.package || !target.name) {
            post({ error: 'PartCAD did not say which package this object belongs to.' });
            return;
        }

        // Replacing whatever this tab asked for last of the same run, unless
        // this is a run: see 'inFlightKey'. An Operations tab asks several
        // questions, and a newer one of each kind replaces only an older one of
        // the same kind: comparing another revision does not take back the list
        // it was chosen from. What a tab's types read is a question of its own
        // as well: asking it takes back no picture, and a picture asked takes
        // back no answer.
        const request = this.inFlight.begin(inFlightKey(message, command, operations ? OPS_TABS[tab] : undefined));
        try {
            // The commands are registered by the backend, so an absent one means
            // no PartCAD is connected -- which is worth saying plainly rather
            // than reporting as a missing command.
            if (!(await vscode.commands.getCommands(true)).includes(command)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            const args: Record<string, unknown> = {
                pkg: target.package,
                name: target.name,
                cancellation: request.token,
            };
            if (message.formats) {
                // About the object on screen, whatever the question names
                // besides: 'outputFormatsRequest' in 'common/backend.ts'.
                const asked = { ...message.formats, kind: target.kind ?? undefined };
                post({ data: await vscode.commands.executeCommand(command, { ...asked, ...args }) });
                return;
            }
            if (RENDER_TABS.has(tab)) {
                args.kind = target.kind ?? 'part';
                args.format = format;
                args.plugin = plugin;
                // A dimensioned drawing is of the object as it is: never of a
                // part's 'visual:', which only a picture draws in its place --
                // whichever package draws it, and whatever its file type is
                // called. The 2D tab leaves it to the file type.
                args.visuals = tab === 'draft' ? false : undefined;
                // A drawing of a plane: one view of it, face on, rather than the
                // three planes and the perspective of a solid's.
                args.singleView = tab === 'draft' ? message.singleView : undefined;
                // What the control pane beside the drawing asked for: the links
                // to keep, and which of the port overlays to draw. Passed on as
                // it arrived -- the filter is a mask of link names, which this
                // side neither composes nor reads (see 'Tree.filter()').
                args.filter = render?.filter;
                args.withPorts = render?.withPorts;
                args.withInterfaces = render?.withInterfaces;
                args.withInternals = render?.withInternals;
                args.ports = render?.ports;
                // And the callout boxes under it, on the 2D tab: each sent only
                // when it says something a render would not do anyway.
                args.withComponentNames = render?.withComponentNames;
                args.withComponentPrices = render?.withComponentPrices;
                args.withMaterials = render?.withMaterials;
                args.withPortNames = render?.withPortNames;
                args.withInterfaceNames = render?.withInterfaceNames;
                // What the view panel beside it says: where the picture is looked
                // at from, and what the object is cut to first.
                args.viewportOrigin = message.viewportOrigin;
                args.viewportUp = message.viewportUp;
                args.section = message.section;
                // And its picture options, on the 2D tab: how it is drawn, on
                // what, how large, and turned how.
                args.style = render?.style;
                args.background = render?.background;
                args.size = render?.size;
                args.turn = render?.turn;
                const data = filesAsBytes(tab, await vscode.commands.executeCommand(command, args)) as
                    RenderedData | undefined;
                if (data?.content && this.lastShow === target && this.latestRender.get(tab) === token) {
                    this.keepRendered(tab, data);
                }
                post({ data });
                return;
            }
            if (tab === 'bvb') {
                args.kind = target.kind ?? 'part';
                const data = (await vscode.commands.executeCommand(command, args)) as { object?: string } | undefined;
                // The daemon names the object in full; that name, not the one
                // the viewer was shown under, is what the choices are kept by.
                const object = data?.object ?? `${target.package}:${target.name}`;
                // In the internal state directory the backend reported, which
                // may still be on its way: see 'common/stateDir.ts'.
                const stateDir = (await resolvedStateDir()).path;
                post({ data: data ? { ...data, choices: readChoices(object, stateDir) } : data });
                return;
            }
            if (tab === 'design' || tab === '3d') {
                args.kind = target.kind ?? 'part';
                if (tab === '3d') {
                    // What the 3D view is cut to, so that a material is called
                    // out only where something is drawn.
                    args.section = message.section;
                } else {
                    args.quotes = message.quotes;
                }
                post({ data: await vscode.commands.executeCommand(command, args) });
                return;
            }
            if (tab === 'header' || tab === 'description') {
                // Said rather than defaulted, as for the CMF tab: a declaration's
                // name is found only by its kind. The images come as bytes only
                // for the Requirements tab, which draws them.
                args.kind = target.kind ?? undefined;
                args.images = tab === 'description';
                const data = (await vscode.commands.executeCommand(command, args)) as Described | undefined;
                if (data && tab === 'header' && this.lastShow === target) {
                    this.header = { ...(this.headerOf(target) ?? { of: target }), described: data };
                }
                // Whether its type can be changed here is this window's to say:
                // it turns on whether its file is in the workspace.
                const typeChange = data
                    ? typeChangeOf(
                          data,
                          (file) => vscode.workspace.getWorkspaceFolder(vscode.Uri.file(file)) !== undefined,
                      )
                    : undefined;
                post({ data: data ? { ...data, typeChange } : data });
                return;
            }
            if (tab === 'parameters' || tab === 'details') {
                args.kind = target.kind ?? undefined;
                const data = await vscode.commands.executeCommand(command, args);
                if (data && tab === 'parameters' && this.lastShow === target) {
                    this.header = {
                        ...(this.headerOf(target) ?? { of: target }),
                        declared: data as DeclaredParameters,
                    };
                }
                post({ data });
                return;
            }
            if (tab === 'cmf') {
                // Said rather than defaulted to a part: a declaration's name is
                // found only by its kind, and an object's is looked up.
                args.kind = target.kind ?? undefined;
                post({ data: await vscode.commands.executeCommand(command, args) });
                return;
            }
            if (operations) {
                // About the object on screen, or its package, or the package at
                // a state: see 'opsArgs'.
                Object.assign(args, opsArgs(target, message.ops ?? { method: OPS_TABS[tab] }));
                post({ data: await vscode.commands.executeCommand(command, args) });
                return;
            }
            if (tab === 'requirements' || isQualTestTab(tab)) {
                args.kind = target.kind ?? 'part';
                args.verify = message.verify === true;
                if (tab === 'requirements') {
                    // Whether a scenario may be run to judge a feature, and of which features.
                    args.run = message.mayRun;
                    args.only = message.only;
                }
                if (isQualTestTab(tab)) {
                    // One tab per subtype of qualification, each asking for its own.
                    args.subtypes = [QUAL_TEST_TABS[tab]];
                }
                post({ data: await vscode.commands.executeCommand(command, args) });
                return;
            }
            if (tab === 'analysis') {
                const data = (await vscode.commands.executeCommand(command, args)) as
                    Record<string, unknown> | undefined;
                // With what each analysis runs under when neither the user nor
                // the scenario names one -- the user configuration, which the
                // field over the model is pre-filled with for such a scenario --
                // added here as the shop's choices are added to the tree.
                post({ data: data ? { ...data, defaults: await this.caeDefaults() } : data });
                return;
            }
            if (isRunTab(tab)) {
                args.kind = target.kind ?? 'part';
                // A run carries its pictures back as bytes, for the reason a
                // render does: the daemon may be on another machine.
                args.scenario = message.scenario;
                // Another plugin than the simulation names: 'pc qual test --simulation --plugin'.
                args.plugin = message.plugin;
                // And where its pictures are taken from, when the view panel says.
                args.viewportOrigin = message.viewportOrigin;
                args.viewportUp = message.viewportUp;
                // A picture of its run, drawn rather than run: the type and the moment.
                args.draw = message.draw;
                // Or its verdict alone, after a watch (review D4).
                args.pictures = message.pictures;
                post({ data: await vscode.commands.executeCommand(command, args) });
                return;
            }
            if (tab === 'build') {
                args.kind = target.kind ?? 'part';
                args.choices = message.choices ?? {};
                args.recursive = message.recursive === true;
                args.document = message.document === true;
                post({ data: await vscode.commands.executeCommand(command, args) });
                return;
            }
            if (tab === 'assembly') {
                args.choices = message.choices ?? {};
                args.recursive = message.recursive === true;
                args.buildParts = message.buildParts === true;
                args.format = format;
                // Written whether or not the assembly is meant to be made: the
                // tab says which, in a banner, rather than refusing to show the
                // steps (the daemon answers 'manufacturable' either way).
                args.ignoreManufacturability = true;
                const data = (await vscode.commands.executeCommand(command, args)) as
                    { file?: { filename: string; extension: string; content: unknown } } | undefined;
                const file = data?.file;
                const content = bytesOf(file?.content);
                if (file && content && this.lastShow === target && this.latestRender.get(tab) === token) {
                    this.keepRendered(tab, { filename: file.filename, extension: file.extension, content });
                }
                // The file stays here, which is where Save copies it from; the
                // renderer only needs to know there is one.
                post({
                    data: data
                        ? { ...data, file: file ? { filename: file.filename, extension: file.extension } : undefined }
                        : data,
                });
                return;
            }
            if (tab === 'bom' || tab === 'supply') {
                // What the user builds is listed and quoted as what it is made
                // of: the choices are sent, as 'pc bom' and 'pc supply quote'
                // send them, every object's, for the daemon to pick the ones of
                // the name it resolves this one to (see 'common/shops.ts').
                args.bvb = readAllChoices((await resolvedStateDir()).path);
            }
            if (tab === 'supply') {
                args.quotes = message.quotes;
            }
            if (analysis) {
                args.analysis = tab;
                args.scenario = message.scenario;
                // Only what the user typed. Left out, the daemon runs the
                // scenario with the implementation it names, and failing that
                // with the configured default -- which is why the default is
                // never filled in here: sent as an override, it would outrank
                // the scenario's own.
                args.implementation = implementation || undefined;
                // Likewise only what "Remeshed with" says when it says otherwise
                // than the scenario: a remesh plugin's full name, or false for
                // none. Left out, the scenario's own 'remesh:' decides.
                if (message.remesh !== undefined) {
                    args.remesh = message.remesh;
                }
                if (message.point !== undefined) {
                    args.point = message.point;
                }
                // The Warpage tab, looked at rather than run: what was last
                // answered, which starts no solver.
                if (message.stored) {
                    args.stored = true;
                }
                // The panel is a webview with no file system in reach, so the
                // model has to arrive as bytes rather than as the path the
                // daemon wrote it to -- which may not even be this machine.
                args.inline = true;
                // What the view panel's section sliders cut the result to: the
                // daemon draws the cut from the result it already has.
                args.section = message.section;
                // Or the run drawn again, as its controls ask: 'caeDrawRequest'.
                args.draw = command === CAE_DRAW ? message.draw : undefined;
            }
            post({ data: await vscode.commands.executeCommand(command, args) });
        } catch (error: any) {
            if (isCancellation(error)) {
                // Cancelled because the renderer is no longer waiting for it -
                // or because a newer request of the same run took its place. It
                // is told either way (review D2): a row whose request was taken
                // back is not left saying it is running, nor a picture that it
                // is being drawn, and can be asked again.
                post({ cancelled: true });
                return;
            }
            traceError(`Digital Thread: failed to fetch the '${tab}' tab: ${error?.message ?? error}`);
            post({ error: `${error?.message ?? error}` });
        } finally {
            this.inFlight.end(request);
        }
    }

    /**
     * Show the object on screen again, cut to 'section' or whole (null): the 3D
     * and CAM tabs' section sliders - drawn as 'drawing' says, the 3D tab's
     * "Extra details" box, or the CAM tab's settings tried.
     *
     * Through the daemon, which cuts the object and shows it the way it shows
     * anything - over the viewer protocol, into 'handle' - with the section it
     * was cut to on the show. What is answered here is only whether the daemon
     * could, so that the panel stops saying it is cutting, and what a product
     * came to for the CAM tab ('stats').
     *
     * It can take a while - a print made again by its machine, a cut through a
     * print's infill. What the daemon is doing meanwhile is its Inspect process
     * and the actions in it, which the activity model shows as banners over the
     * panel, or as notifications with the panel off screen ('common/activity.ts').
     * That it failed the panel says as an error of the model's, as for every
     * action taken in it.
     */
    private async showSection(token: number, section: unknown, drawing: DrawingRequest = {}): Promise<void> {
        const post = (payload: { error?: string; stats?: unknown }) =>
            void this.panel?.webview.postMessage({ type: 'sectionShown', token, ...payload });
        // The panel that asked: the answer is for it, and if it is gone by the
        // time the answer comes - closed, or another opened in its place - no
        // panel holds the request, and this host says what came of it instead.
        const asking = this.panel;
        const target = this.lastShow;
        // The mark of the object on screen, taken before anything is awaited:
        // it is that object shown again, and a show of it arriving after the
        // user has moved on is dropped like any other ('common/showMarks.ts').
        const mark = this.marks.current();
        if (!target?.package || !target.name) {
            post({ error: 'PartCAD did not say which package this object belongs to.' });
            return;
        }
        try {
            if (!(await vscode.commands.getCommands(true)).includes(SHOW_SECTION)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            const answer = (await vscode.commands.executeCommand(SHOW_SECTION, {
                pkg: target.package,
                name: target.name,
                kind: target.kind ?? undefined,
                section: section ?? null,
                // Each only when the panel said: a reshow of a
                // section alone is the request it always was.
                ...(drawing.extraDetails !== undefined ? { extraDetails: drawing.extraDetails } : {}),
                ...(drawing.cam ? { cam: drawing.cam } : {}),
                mark,
            })) as { stats?: unknown } | null | undefined;
            // What a product came to, for the CAM tab; nothing for any other drawing.
            post(answer?.stats !== undefined && answer?.stats !== null ? { stats: answer.stats } : {});
        } catch (error: any) {
            if (isCancellation(error)) {
                // A newer drawing of the same object replaced this one on the
                // daemon, which then stopped it ('core.lanes'): nothing went
                // wrong, and the panel is waiting for that one rather than this.
                post({});
                return;
            }
            // Said by the panel, as an error of the model's: the drawing was
            // asked for there. Gone meanwhile, nobody is left to say it but this
            // host.
            traceError(`Digital Thread: failed to draw the object again: ${error?.message ?? error}`);
            if (this.panel === undefined || this.panel !== asking) {
                activity.error(`${error?.message ?? error}`, { title: `${target.name} was not drawn again` });
            }
            post({ error: `${error?.message ?? error}` });
        }
    }

    /**
     * How far each item of the assembly on screen moves when it is pulled apart,
     * for the 3D tab's Explode slider, which moves them itself. That PartCAD could
     * not say, the panel says, as an error of the model's: the slider was moved
     * there.
     */
    private async fetchExplode(token: number): Promise<void> {
        const post = (payload: { offsets?: unknown; ports?: unknown; error?: string }) =>
            void this.panel?.webview.postMessage({ type: 'explodeOffsets', token, ...payload });
        const target = this.lastShow;
        if (!target?.package || !target.name) {
            post({ error: 'PartCAD did not say which package this object belongs to.' });
            return;
        }
        // Only the show on screen wants the answer, which can take long to work
        // out: the next one cancels it, and asks for its own (see 'inFlight').
        const request = this.inFlight.begin('explode');
        try {
            if (!(await vscode.commands.getCommands(true)).includes(EXPLODE_OFFSETS)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            const answer = (await vscode.commands.executeCommand(EXPLODE_OFFSETS, {
                pkg: target.package,
                name: target.name,
                cancellation: request.token,
            })) as { offsets?: unknown; ports?: unknown } | null | undefined;
            // A PartCAD that does not cancel answers all the same.
            if (!request.token.isCancellationRequested) {
                post({ offsets: answer?.offsets, ports: answer?.ports });
            }
        } catch (error: any) {
            if (isCancellation(error) || request.token.isCancellationRequested) {
                return;
            }
            const reason = `${error?.message ?? error}`;
            traceError(`Digital Thread: failed to pull ${target.name} apart: ${reason}`);
            post({
                // A daemon from before the method: what to do about it, rather than its name.
                error: /method not found/i.test(reason)
                    ? 'This PartCAD cannot say how far its items move: update PartCAD to pull it apart.'
                    : reason,
            });
        } finally {
            this.inFlight.end(request);
        }
    }

    /**
     * The CAM tab's Save: write the settings into the part's declaration, and its
     * product again where it was materialized ('cam.save'). Shown as an action
     * of the extension's own while it runs ('common/activity.ts'): the daemon logs
     * no process for it, and making a print again is not instant.
     */
    private async saveCam(token: number, machine: string | undefined, settings: unknown): Promise<void> {
        const post = (payload: { data?: unknown; error?: string }) =>
            void this.panel?.webview.postMessage({ type: 'camSaved', token, ...payload });
        // The panel that asked: the answer is for it, and if it is gone by the
        // time the answer comes - closed, or another opened in its place - no
        // panel holds the request, and this host says what came of it instead.
        const asking = this.panel;
        const target = this.lastShow;
        if (!target?.package || !target.name) {
            post({ error: 'PartCAD did not say which package this object belongs to.' });
            return;
        }
        try {
            if (!(await vscode.commands.getCommands(true)).includes(SAVE_CAM)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            const data = await activity.action('Save settings', `${target.package}:${target.name}`, () =>
                vscode.commands.executeCommand(SAVE_CAM, {
                    pkg: target.package,
                    name: target.name,
                    machine,
                    settings,
                }),
            );
            post({ data });
        } catch (error: any) {
            // Said by the panel, as an error of the model's: the Save was
            // pressed there. Gone meanwhile, nobody is left to say it but this
            // host.
            traceError(`Digital Thread: failed to save the CAM settings: ${error?.message ?? error}`);
            if (this.panel === undefined || this.panel !== asking) {
                activity.error(`${error?.message ?? error}`, { title: 'The settings were not saved' });
            }
            post({ error: `${error?.message ?? error}` });
        }
    }

    /**
     * The Parameters drawer's Apply: the object on screen shown again with
     * these values, as the explorer shows one - by the daemon, which pushes it
     * in here - and remembered as the selection, values and all, as a click on
     * its row is. Its source is not opened over whatever the editor shows: it
     * was opened when the object was, and applying a value is no navigation.
     */
    private async applyParameters(
        token: number,
        made: { package?: string; name?: string; kind?: string } | undefined,
        values: unknown,
    ): Promise<void> {
        const post = (payload: { error?: string }) =>
            void this.panel?.webview.postMessage({ type: 'parametersApplied', token, ...payload });
        const target = this.lastShow;
        if (!sameTarget(made, target) || target === undefined) {
            post({ error: 'Another object was shown before these values reached PartCAD: nothing was applied.' });
            return;
        }
        const command = INSPECT_COMMANDS[target.kind ?? ''];
        if (command === undefined) {
            post({ error: `A ${target.kind} takes no parameters.` });
            return;
        }
        try {
            const item = itemOf(target, this.headerOf(target)?.described);
            await vscode.commands.executeCommand(command, item, values ?? {}, false, { keepEditor: true });
            post({});
        } catch (error: any) {
            traceError(`Digital Thread: failed to apply the parameters: ${error?.message ?? error}`);
            post({ error: `${error?.message ?? error}` });
        }
    }

    /**
     * The Details drawer's Type list: the object on screen converted into
     * another type, asked and made as the Explorer's "Convert to" is
     * ('convertObject.ts'), and shown again as it is afterwards.
     */
    private async changeType(
        made: { package?: string; name?: string; kind?: string } | undefined,
        to: string | undefined,
    ): Promise<void> {
        const target = this.lastShow;
        if (!sameTarget(made, target) || target === undefined || !to) {
            return;
        }
        const item = itemOf(target, this.headerOf(target)?.described);
        try {
            await vscode.commands.executeCommand('partcad.changeShownType', target.kind, item, to);
        } catch (error: any) {
            traceError(`Digital Thread: failed to change the type: ${error?.message ?? error}`);
            this.typeUnchanged(target.kind ?? '', item.pkg, item.name, item.config?.type);
        }
    }

    /**
     * The Requirements tab's Description and Images: 'desc:' and 'images:' of
     * the object's declaration, written by the daemon ('describe.edit') as a
     * requirement is. With 'pick', a file is picked first: one of the package
     * is added by the name the package gives it, and one from outside is sent
     * as bytes, which the daemon copies into the package's 'images/'.
     */
    private async editDescription(
        token: number,
        made: { package?: string; name?: string; kind?: string } | undefined,
        edit: { desc?: string | null; images?: string[]; attach?: { name: string; content: string }[] } | undefined,
        pick: boolean,
    ): Promise<void> {
        const post = (payload: { changed?: string | null; error?: string }) =>
            void this.panel?.webview.postMessage({ type: 'descriptionEdited', token, ...payload });
        const target = this.lastShow;
        if (!sameTarget(made, target) || target === undefined) {
            post({ error: 'Another object was shown before this change reached PartCAD: nothing was changed.' });
            return;
        }
        try {
            let change = { ...(edit ?? {}) };
            if (pick) {
                const picked = await vscode.window.showOpenDialog({
                    canSelectMany: true,
                    openLabel: 'Attach',
                    title: `Attach an image to ${target.package}:${declaredName(target.name ?? '')}`,
                    filters: { images: ['png', 'jpg', 'jpeg', 'gif', 'svg', 'webp', 'bmp'] },
                });
                if (!picked || picked.length === 0) {
                    // Nothing picked is nothing changed, and no failure.
                    post({ changed: null });
                    return;
                }
                const declaredIn = this.headerOf(target)?.described?.declared_in;
                const images = [...(change.images ?? [])];
                const attach = [...(change.attach ?? [])];
                for (const uri of picked) {
                    const inside = uri.scheme === 'file' ? withinPackage(declaredIn, uri.fsPath) : undefined;
                    if (inside !== undefined) {
                        if (!images.includes(inside)) {
                            images.push(inside);
                        }
                    } else {
                        const bytes = await vscode.workspace.fs.readFile(uri);
                        attach.push({
                            name: path.basename(uri.path),
                            content: Buffer.from(bytes).toString('base64'),
                        });
                    }
                }
                change = { ...change, images, ...(attach.length > 0 ? { attach } : {}) };
            }
            if (!(await vscode.commands.getCommands(true)).includes(DESCRIBE_EDIT)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            const data = (await activity.action('Describe', `${target.package}:${target.name}`, () =>
                vscode.commands.executeCommand(DESCRIBE_EDIT, {
                    pkg: target.package,
                    name: target.name,
                    kind: target.kind,
                    edit: change,
                }),
            )) as { changed?: string } | null | undefined;
            if (!data) {
                post({ error: 'PartCAD changed nothing: the package of this object is not loaded (see its log).' });
                return;
            }
            post({ changed: data.changed ?? null });
        } catch (error: any) {
            traceError(`Digital Thread: failed to change the description: ${error?.message ?? error}`);
            post({ error: `${error?.message ?? error}` });
        }
    }

    /** Open an image the object on screen declares: the file of its package, or the address it is. */
    private async openImage(
        made: { package?: string; name?: string; kind?: string } | undefined,
        image: string | undefined,
    ): Promise<void> {
        const target = this.lastShow;
        if (!sameTarget(made, target) || target === undefined || !image) {
            return;
        }
        try {
            if (/^https?:/i.test(image)) {
                await vscode.env.openExternal(vscode.Uri.parse(image));
                return;
            }
            const file = packageFile(this.headerOf(target)?.described?.declared_in, image);
            if (file === undefined) {
                throw new Error(`'${image}' is not a file of the package`);
            }
            await vscode.commands.executeCommand('vscode.open', vscode.Uri.file(file), {
                viewColumn: vscode.ViewColumn.One,
                preview: true,
            });
        } catch (error: any) {
            activity.error(`${error?.message ?? error}`, { title: `PartCAD could not open ${image}` });
        }
    }

    /**
     * The Requirements tab's Save or Remove: one requirement written into the
     * object's declaration, or taken out ('pc req add', 'pc req remove'). The
     * daemon says what it changed, which the tab says, or why it changed
     * nothing, which the panel says in a modal banner over the tab and this
     * host in an error notification, as for every action taken in it that failed.
     */
    private async editRequirement(
        token: number,
        edit: unknown,
        made: { package?: string; name?: string; kind?: string } | undefined,
    ): Promise<void> {
        const post = (payload: { changed?: string | null; error?: string }) =>
            void this.panel?.webview.postMessage({ type: 'requirementEdited', token, ...payload });
        const target = this.lastShow;
        if (!target?.package || !target.name) {
            post({ error: 'PartCAD did not say which package this object belongs to.' });
            return;
        }
        // Made on the object the tab was drawn for, which may no longer be the
        // one shown: another show can come between the click and this message.
        if (
            made === undefined ||
            made.package !== target.package ||
            made.name !== target.name ||
            (made.kind ?? '') !== (target.kind ?? '')
        ) {
            post({ error: 'Another object was shown before this change reached PartCAD: nothing was changed.' });
            return;
        }
        try {
            if (!(await vscode.commands.getCommands(true)).includes(EDIT_REQUIREMENT)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            // Said in a notification and a banner while it is written, as every
            // change asked for in the panel is: the tab's form only waits meanwhile.
            const removing = (edit as { op?: unknown } | null | undefined)?.op === 'remove';
            const data = (await activity.action(
                removing ? 'Remove requirement' : 'Write requirement',
                `${target.package}:${target.name}`,
                () =>
                    vscode.commands.executeCommand(EDIT_REQUIREMENT, {
                        pkg: target.package,
                        name: target.name,
                        kind: target.kind,
                        edit,
                    }),
            )) as { changed?: string } | null | undefined;
            if (!data) {
                // The daemon answers nothing, having said why in its log, when
                // the object's package is not loaded: nothing was changed.
                post({ error: 'PartCAD changed nothing: the package of this object is not loaded (see its log).' });
                return;
            }
            post({ changed: data.changed ?? null });
        } catch (error: any) {
            traceError(`Digital Thread: failed to change a requirement: ${error?.message ?? error}`);
            post({ error: `${error?.message ?? error}` });
        }
    }

    /**
     * A change asked for on an Operations tab: stage, make a revision, declare,
     * remove or update a dependency. Never cancelled - not by another show, not
     * by the tab asking again - since it is somebody's change. While it runs
     * the daemon logs a process for it - a revision runs lint and the tests
     * first, an update fetches what it moves the pins to - which the activity
     * model shows ('common/activity.ts').
     *
     * A new revision is signed here, with this machine's git identity in the
     * package's repository (see 'operations.ts'). A revision the daemon would
     * not make on these terms is an answer about the revision, not a failure of
     * the extension: the tab is told which reason ('refusal'), so that it can
     * ask the user to agree, and nothing else says it.
     */
    private async opsWrite(
        token: number,
        tab: string,
        ops: OpsRequest | undefined,
        made: { package?: string; name?: string; kind?: string } | undefined,
        directory: string | null | undefined,
    ): Promise<void> {
        const post = (payload: { data?: unknown; error?: string; refusal?: unknown }) =>
            void this.panel?.webview.postMessage({ type: 'opsWritten', token, ...payload });
        const target = this.lastShow;
        if (!target?.package || !target.name) {
            post({ error: 'PartCAD did not say which package this object belongs to.' });
            return;
        }
        // Asked on the object the tab was drawn for, which may no longer be the
        // one shown: another show can come between the click and this message.
        if (
            made === undefined ||
            made.package !== target.package ||
            made.name !== target.name ||
            (made.kind ?? '') !== (target.kind ?? '')
        ) {
            post({ error: 'Another object was shown before this change reached PartCAD: nothing was changed.' });
            return;
        }
        const asked = ops ? OPS_COMMANDS[ops.method] : undefined;
        if (ops === undefined || asked === undefined || !asked.writes) {
            post({ error: `The '${tab}' tab asked for a change PartCAD does not make: ${ops?.method ?? 'none'}.` });
            return;
        }
        try {
            if (!(await vscode.commands.getCommands(true)).includes(asked.command)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            const args: Record<string, unknown> = { ...opsArgs(target, ops) };
            let author: { name?: string; email?: string } | undefined;
            if (ops.method === 'ops.rev.new') {
                author = await gitIdentity(directory, vscode.workspace.workspaceFolders?.[0]?.uri.fsPath);
                if (!author.name || !author.email) {
                    throw new Error(NO_IDENTITY);
                }
                args.author = author;
            }
            // What the daemon does meanwhile is a process of its own - Stage,
            // Revision with its Lint and Qual actions, AddDep - which the
            // activity model shows: nothing here says it again.
            const data = await vscode.commands.executeCommand(asked.command, args);
            // The identity it was made as, which only this side knows: the tab says it.
            post({ data: author && data && typeof data === 'object' ? { ...data, author } : data });
        } catch (error: any) {
            const refusal = refusalOf(error);
            if (refusal === undefined) {
                traceError(`Digital Thread: ${ops.method} failed: ${error?.message ?? error}`);
            }
            post({ error: `${error?.message ?? error}`, refusal });
        }
    }

    /**
     * Answer one of the 3D view's questions about comments ('comments.ts' in the
     * webview): the comments of the objects it draws ('comment.list', with where
     * each thread about a face or an edge is), which face or edge a click landed
     * on ('comment.locate'), writing one ('comment.add'), or which files of the
     * package to attach to one. Each answer quotes the question's token.
     *
     * A comment is signed here, with this machine's git identity: see
     * 'comments.ts' beside this file.
     */
    private async commentQuestion(message: {
        type: string;
        token?: number;
        objects?: unknown;
        object?: string;
        kind?: string | null;
        point?: unknown;
        tolerance?: unknown;
        thread?: number;
        answering?: unknown;
        ref?: string;
        text?: string;
        attachments?: unknown;
        directory?: string | null;
    }): Promise<void> {
        const answers: Record<string, string> = {
            fetchComments: 'comments',
            locateComment: 'commentLocated',
            addComment: 'commentAdded',
            attachFiles: 'filesAttached',
        };
        const token = message.token ?? 0;
        const post = (payload: { data?: unknown; error?: string }) =>
            void this.panel?.webview.postMessage({ type: answers[message.type], token, ...payload });
        const target = this.lastShow;
        // Reading the comments, and finding what was clicked, are answers only
        // the object on screen wants, and either can build its shape: a show of
        // another one cancels them, as it does every tab's (see 'inFlight').
        // Writing one is not cancelled: it is somebody's comment.
        const reading = message.type === 'fetchComments' || message.type === 'locateComment';
        const request = reading ? this.inFlight.begin() : undefined;
        try {
            if (message.type === 'attachFiles') {
                post({ data: { files: await this.pickAttachments(message.directory ?? undefined) } });
                return;
            }
            if (!target?.package) {
                throw new Error('PartCAD did not say which package this object belongs to.');
            }
            const command = {
                fetchComments: 'partcad.commentList',
                locateComment: 'partcad.commentLocate',
                addComment: 'partcad.commentAdd',
            }[message.type as 'fetchComments' | 'locateComment' | 'addComment'];
            if (!(await vscode.commands.getCommands(true)).includes(command)) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            if (message.type === 'fetchComments') {
                post({
                    data: await vscode.commands.executeCommand(command, {
                        pkg: target.package,
                        objects: message.objects,
                        anchors: true,
                        cancellation: request?.token,
                    }),
                });
                return;
            }
            if (message.type === 'locateComment') {
                post({
                    data: await vscode.commands.executeCommand(command, {
                        pkg: target.package,
                        object: message.object,
                        kind: message.kind,
                        point: message.point,
                        tolerance: message.tolerance,
                        cancellation: request?.token,
                    }),
                });
                return;
            }
            const name = await gitAuthor(vscode.workspace.workspaceFolders?.[0]?.uri.fsPath);
            if (name === undefined) {
                throw new Error(NO_AUTHOR);
            }
            // Said in a notification and a banner while it is written, as every
            // change asked for in the panel is: the dialog only waits meanwhile.
            post({
                data: await activity.action('Write comment', `${message.object ?? target.package}`, () =>
                    vscode.commands.executeCommand(command, {
                        pkg: target.package,
                        object: message.object,
                        kind: message.kind,
                        thread: message.thread,
                        answering: message.answering,
                        ref: message.ref,
                        text: message.text,
                        attachments: message.attachments,
                        name,
                    }),
                ),
            });
        } catch (error: any) {
            if (isCancellation(error)) {
                // Cancelled because the renderer is no longer waiting for it.
                return;
            }
            traceError(`Digital Thread: ${message.type} failed: ${error?.message ?? error}`);
            post({ error: `${error?.message ?? error}` });
        } finally {
            if (request !== undefined) {
                this.inFlight.end(request);
            }
        }
    }

    /**
     * Let the user pick files of the package to attach to a comment: their names
     * relative to it, or none if they picked none. A file outside the package is
     * refused, saying which: a comment is read wherever the package is.
     */
    private async pickAttachments(directory: string | undefined): Promise<string[]> {
        const root = directory && fs.existsSync(directory) ? directory : undefined;
        if (root === undefined) {
            throw new Error(
                "The package's folder is not on this machine, so its files cannot be picked here: name them with " +
                    "'pc comment add --attach' where it is.",
            );
        }
        const picked = await vscode.window.showOpenDialog({
            canSelectMany: true,
            canSelectFiles: true,
            canSelectFolders: false,
            defaultUri: vscode.Uri.file(root),
            openLabel: 'Attach',
            title: 'Attach files of the package to the comment',
        });
        const { files, outside } = attachmentNames(
            root,
            (picked ?? []).map((uri) => uri.fsPath),
        );
        if (outside.length > 0) {
            throw new Error(
                `Not in the package, so not attached: ${outside.join(', ')}. Copy a file into the package first.`,
            );
        }
        return files;
    }

    /**
     * Fill the Build vs Buy table's pictures and measurements in, a few objects
     * at a time. Not a tab of its own: one table asks this many times over.
     */
    private async fetchDetails(token: number, objects: unknown, width?: number, height?: number): Promise<void> {
        const post = (payload: { items?: unknown; error?: string }) =>
            void this.panel?.webview.postMessage({ type: 'details', token, ...payload });
        // The renderer asks for one batch at a time, so nothing replaces it but
        // another object: see 'inFlight'.
        const request = this.inFlight.begin();
        try {
            if (!(await vscode.commands.getCommands(true)).includes('partcad.manufacturingDetails')) {
                throw new Error('PartCAD is not connected. Use "Restart PartCAD" to reconnect.');
            }
            const answer = (await vscode.commands.executeCommand('partcad.manufacturingDetails', {
                objects,
                width,
                height,
                cancellation: request.token,
            })) as { items?: unknown } | undefined;
            // Each thumbnail as bytes, as 'fetchTab' posts every file.
            detailsBytes(answer?.items);
            post({ items: answer?.items ?? [] });
        } catch (error: any) {
            if (isCancellation(error)) {
                return;
            }
            traceError(`Digital Thread: failed to fetch the Build vs Buy details: ${error?.message ?? error}`);
            post({ error: `${error?.message ?? error}` });
        } finally {
            this.inFlight.end(request);
        }
    }

    /**
     * Open the file an object is made from, beside the viewer.
     *
     * The path is the daemon's, which is this machine's whenever the workspace
     * is local - the ordinary case. When it is not (a daemon elsewhere), there
     * is nothing here to open, and the user is told where the file is rather
     * than shown an editor for a path that does not exist.
     */
    private async openSource(file: string): Promise<void> {
        if (!fs.existsSync(file)) {
            activity.warning(`${file} is not on this machine (it is where the PartCAD daemon runs).`, {
                title: 'The file cannot be opened here',
            });
            return;
        }
        try {
            await vscode.window.showTextDocument(vscode.Uri.file(file), {
                viewColumn: vscode.ViewColumn.One,
                preview: false,
            });
        } catch (error: any) {
            // Not text - a STEP file opens as one, but a binary 3MF does not:
            // hand it to whatever VS Code opens such a file with.
            traceVerbose(`Digital Thread: ${file} is not a text document: ${error?.message ?? error}`);
            await vscode.commands.executeCommand('vscode.open', vscode.Uri.file(file), vscode.ViewColumn.One);
        }
    }

    /**
     * Open a file a package's document links to, as the explorer's Edit action
     * opens the file an object is made from: in the first editor column, with
     * the object the file defines shown in the panel ('partcad.inspectSource').
     *
     * The link is relative to the directory the document is written in, which
     * is the daemon's, and the daemon's is this machine's whenever the
     * workspace is local. When it is not, or the link names no file, the user
     * is told so rather than shown an editor for a path that does not exist.
     */
    private async openLinkedFile(directory: string, link: string): Promise<void> {
        const file = linkedFile(directory, link);
        if (file === undefined) {
            activity.warning(`'${link}' is not a file of this package.`, { title: 'The link cannot be followed' });
            return;
        }
        if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
            activity.warning(`${file} is not on this machine (it is where the PartCAD daemon runs).`, {
                title: 'The file cannot be opened here',
            });
            return;
        }
        try {
            await vscode.commands.executeCommand('partcad.inspectSource', { itemPath: file });
        } catch (error: any) {
            activity.error(`${error?.message ?? error}`, { title: `PartCAD could not open ${file}` });
        }
    }

    /**
     * Whether the Digital Thread is on screen: its banners say what PartCAD is
     * doing, and while they do no notification says it as well.
     */
    public get threadVisible(): boolean {
        return this.panel?.visible === true;
    }

    /**
     * A run's feed event, from the daemon's notification stream: handed to the
     * panel, whose Multibody tab watches the run it asked to be drawn live
     * ('FeedMessage'). One the panel has no use for, or with no panel, is dropped.
     */
    public feedEvent(event: unknown): void {
        const forPanel = feedForPanel(event);
        if (forPanel !== undefined && this.panel !== undefined) {
            void this.panel.webview.postMessage({ type: 'feed', event: forPanel });
        }
    }

    /** Be told when the panel comes on screen or goes off it, or is opened or closed; the function returned stops it. */
    public onVisibilityChange(listener: () => void): () => void {
        this.visibilityListeners.add(listener);
        return () => this.visibilityListeners.delete(listener);
    }

    private visibilityChanged(): void {
        for (const listener of [...this.visibilityListeners]) {
            listener();
        }
    }

    /** Send the panel the model soon: at most once per ACTIVITY_POST_MS, however often it changes. */
    private postActivitySoon(): void {
        this.activityTimer ??= setTimeout(() => {
            this.activityTimer = undefined;
            this.postActivity();
        }, ACTIVITY_POST_MS);
    }

    /** Send the panel the model now, to draw as its banners. */
    private postActivity(): void {
        const snapshot: ActivitySnapshot = activity.snapshot();
        void this.panel?.webview.postMessage({ type: 'activity', snapshot });
    }

    /**
     * How far the webview's own work has got - a model read into the 3D view - as
     * an action of the model. The same id with another op or target is another
     * piece of work - a show that superseded the one loading - and replaces it.
     */
    private webviewProgress(raw: Record<string, unknown>): void {
        const id = typeof raw.id === 'string' ? raw.id : undefined;
        if (id === undefined) {
            return;
        }
        let work = this.webviewWork.get(id);
        if (raw.done === true) {
            work?.handle.end();
            this.webviewWork.delete(id);
            return;
        }
        const op = typeof raw.op === 'string' ? raw.op : 'Work';
        const target = typeof raw.target === 'string' ? raw.target : '';
        if (work !== undefined && (work.op !== op || work.target !== target)) {
            work.handle.end();
            work = undefined;
        }
        if (work === undefined) {
            work = { op, target, handle: activity.beginAction(op, target) };
            this.webviewWork.set(id, work);
        }
        if (typeof raw.percent === 'number') {
            work.handle.progress(raw.percent);
        }
    }

    /** The webview went, or started again: whatever it was doing itself is over. */
    private endWebviewWork(): void {
        for (const work of this.webviewWork.values()) {
            work.handle.end();
        }
        this.webviewWork.clear();
    }

    /**
     * Show another object in the panel, as the explorer would: what a Qualification tab
     * artifact opens with (an interference's two parts and what they share).
     *
     * Through the explorer's own command, so that it is shown the one way
     * anything is - by the daemon, which pushes it in here - and not remembered
     * as the selection ('doNotMemorize'): nothing declares such an object, so a
     * window reopened on it might find nothing to show.
     */
    private async showObject(
        pkg: string | undefined,
        name: string | undefined,
        kind: string | undefined,
    ): Promise<void> {
        if (kind === 'package' && pkg) {
            // A sub-package or a dependency a package's Contents tab lists:
            // opened as its folder in the Explorer is (see
            // 'partcad.openPackageFolder').
            try {
                await vscode.commands.executeCommand('partcad.openPackageFolder', pkg);
            } catch (error: any) {
                traceError(`Digital Thread: could not open ${pkg}: ${error?.message ?? error}`);
                this.showPackage(pkg);
            }
            return;
        }
        const command = INSPECT_COMMANDS[kind ?? ''];
        if (!pkg || !name || command === undefined) {
            traceError(`Digital Thread: cannot show '${pkg}:${name}', a '${kind}'`);
            return;
        }
        try {
            // The kind travels too: it is what finds a colour, a material or a
            // finish, whose name is no object's (see 'showDeclaration').
            await vscode.commands.executeCommand(command, { name, pkg, kind }, {}, true);
        } catch (error: any) {
            activity.error(`${error?.message ?? error}`, { title: `PartCAD could not show ${pkg}:${name}` });
        }
    }

    /** Keep what the user chose to build and to buy, on this machine. */
    private async saveChoices(object: string, choices: Record<string, 'build' | 'buy'>): Promise<void> {
        try {
            writeChoices(object, choices, (await resolvedStateDir()).path);
        } catch (error: any) {
            traceError(`Digital Thread: failed to save the Build vs Buy choices: ${error?.message ?? error}`);
            activity.error(`${error?.message ?? error}`, { title: 'The Build vs Buy choices were not kept' });
        }
    }

    /** Write what a render tab received to a file of its own, replacing the last one. */
    private keepRendered(tab: string, data: Omit<RenderedData, 'object' | 'format'>): void {
        try {
            if (this.renderDirectory === undefined) {
                this.renderDirectory = fs.mkdtempSync(path.join(os.tmpdir(), 'partcad-viewer-'));
            }
            this.forgetRendered(tab);
            // A directory per file, so that it keeps the name PartCAD gave it
            // and the two tabs cannot write over each other.
            const directory = fs.mkdtempSync(path.join(this.renderDirectory, `${tab}-`));
            const file = path.join(directory, path.basename(data.filename));
            fs.writeFileSync(file, data.content);
            this.rendered.set(tab, { file, filename: path.basename(data.filename), extension: data.extension });
        } catch (error: any) {
            // Shown all the same: the picture is in the message. Only Save needs
            // the file, and it says so if there is none.
            traceError(`Digital Thread: failed to keep the rendered file: ${error?.message ?? error}`);
        }
    }

    /** Drop the kept file of one render tab, or of all of them. */
    private forgetRendered(tab?: string): void {
        for (const [key, kept] of [...this.rendered]) {
            if (tab === undefined || key === tab) {
                removeQuietly(path.dirname(kept.file));
                this.rendered.delete(key);
            }
        }
    }

    /**
     * "Save to ..." on a tab: what it shows, as a file type the user chooses, where they say ('saveTo.ts').
     *
     * The Design tab's 3D, 2D and Draft save the object as a design; an
     * analysis tab its runs of that analysis; the Multibody tab its runs.
     */
    public saveTarget(message: SaveToRequest): SaveTarget | undefined {
        const target = this.lastShow;
        if (!target?.package || !target.name) {
            return undefined;
        }
        const common = { package: target.package, object: target.name, kind: target.kind ?? 'part' };
        if (ANALYSES.has(message.tab)) {
            return {
                subject: 'cae',
                ...common,
                analysis: message.tab,
                scenario: message.scenario,
                implementation: message.implementation,
                remesh: message.remesh,
                point: message.point,
                shown: recordShown(message.shown),
                preferred: preferredTypes(message.tab, message.shown),
                nothingYet: message.nothingYet,
            };
        }
        if (isRunTab(message.tab)) {
            return {
                subject: 'simulation',
                ...common,
                scenario: message.scenario,
                plugin: message.plugin,
                shown: recordShown(message.shown),
                preferred: preferredTypes(message.tab, message.shown),
                nothingYet: message.nothingYet,
            };
        }
        return {
            subject: 'design',
            ...common,
            shown: designShown(message.shown),
            preferred: preferredTypes(message.tab, message.shown),
            nothingYet: message.nothingYet,
        };
    }

    private async saveTo(message: SaveToRequest): Promise<void> {
        if (message.nothingYet) {
            // Said before anything is asked of what is on screen: there may be nothing.
            activity.info(message.nothingYet);
            return;
        }
        const target = this.saveTarget(message);
        if (target === undefined) {
            activity.error('PartCAD did not say which package this object belongs to.', { title: 'Nothing was saved' });
            return;
        }
        await saveTo(target);
    }

    /** Save what a render tab is showing, wherever the user says. */
    private async saveRendered(tab: string): Promise<void> {
        const kept = this.rendered.get(tab);
        if (kept === undefined || !fs.existsSync(kept.file)) {
            activity.error('There is no rendered file to save. Render it again, then save.', {
                title: 'Nothing was saved',
            });
            return;
        }
        const folder = vscode.workspace.workspaceFolders?.[0]?.uri;
        const target = await vscode.window.showSaveDialog({
            defaultUri: folder ? vscode.Uri.joinPath(folder, kept.filename) : undefined,
            filters: { [`${kept.extension.toUpperCase()} files`]: [kept.extension] },
            saveLabel: 'Save',
            title: `Save ${kept.filename}`,
        });
        if (target === undefined) {
            return;
        }
        try {
            await vscode.workspace.fs.copy(vscode.Uri.file(kept.file), target, { overwrite: true });
            activity.info(`Saved ${target.fsPath}`);
        } catch (error: any) {
            traceError(`Digital Thread: failed to save ${target.fsPath}: ${error?.message ?? error}`);
            activity.error(`${error?.message ?? error}`, { title: `${target.fsPath} was not saved` });
        }
    }

    /**
     * The implementation each analysis runs under when nobody has said
     * otherwise, by analysis.
     *
     * Asked of the daemon once per panel and remembered, because it is the
     * user's configuration rather than anything about the object on screen. A
     * PartCAD too old to answer, or none connected at all, leaves the field
     * empty rather than failing the fetch: the analysis itself will report the
     * real problem a moment later.
     */
    private async caeDefaults(): Promise<Record<string, string>> {
        if (this.configuredCae === undefined) {
            try {
                this.configuredCae =
                    ((await vscode.commands.executeCommand('partcad.caeDefaults')) as Record<string, string>) ?? {};
            } catch (error: any) {
                traceVerbose(`Digital Thread: no CAE defaults: ${error?.message ?? error}`);
                this.configuredCae = {};
            }
        }
        return this.configuredCae;
    }

    /**
     * What the panel is showing, for `pc ide state`, with a screenshot of the sub-tab on screen.
     *
     * The webview is asked: the tabs, the trees and the controls are all in it.
     * It sends the screenshot as a PNG and this side writes it -- the webview has
     * no filesystem -- into the temporary directory, where `pc` is told to look.
     * The panel is not brought forward to take it: a question about what
     * somebody is looking at must not change what they are looking at.
     */
    public async state(): Promise<unknown> {
        const panel = this.panel;
        if (panel === undefined) {
            return { open: false };
        }
        const token = ++this.stateRequests;
        const reply = await new Promise<ViewerStateReply | undefined>((resolve) => {
            const timer = setTimeout(() => finish(undefined), VIEWER_STATE_REPLY_MS);
            const finish = (answer: ViewerStateReply | undefined) => {
                clearTimeout(timer);
                this.stateReplies.delete(token);
                resolve(answer);
            };
            this.stateReplies.set(token, finish);
            panel.webview.postMessage({ type: 'state', token }).then(
                (delivered) => {
                    if (!delivered) {
                        finish(undefined);
                    }
                },
                () => finish(undefined),
            );
        });
        const base = { open: true, visible: panel.visible };
        if (reply === undefined) {
            return { ...base, error: `the Digital Thread did not answer within ${VIEWER_STATE_REPLY_MS / 1000}s` };
        }
        const { screenshot, screenshotError, state } = reply;
        let written: string | null = null;
        let failure = screenshotError ?? null;
        if (screenshot) {
            try {
                written = writeScreenshot(screenshot, state);
            } catch (error: any) {
                failure = `the screenshot could not be written: ${error?.message ?? error}`;
            }
        }
        return { ...base, ...state, screenshot: written, ...(failure ? { screenshotError: failure } : {}) };
    }

    private create(column: vscode.ViewColumn, preserveFocus: boolean): void {
        const panel = vscode.window.createWebviewPanel(
            PartcadViewer.viewType,
            PartcadViewer.title,
            { viewColumn: column, preserveFocus },
            this.webviewOptions(),
        );
        this.attach(panel);
    }

    private attach(panel: vscode.WebviewPanel): void {
        // A new webview, which holds nothing yet.
        this.ledger.clear();
        panel.webview.options = this.webviewOptions();
        panel.iconPath = utils.joinPath(this.extensionUri, 'resources', 'logo.svg');
        panel.webview.html = this.html(panel.webview);
        panel.onDidDispose(() => {
            if (this.panel === panel) {
                this.panel = undefined;
                // What it was doing itself is over; and whatever PartCAD does
                // from now on is said in notifications.
                this.endWebviewWork();
                this.visibilityChanged();
                // Nobody is left to show the answers to.
                this.inFlight.cancelAll();
                this.updateSpaceMouse();
                // A panel closed while its video was full screen leaves no
                // window in Zen Mode behind it.
                void this.videoFullscreen(false);
            }
        });
        panel.onDidChangeViewState(() => {
            this.postSpaceMouseState();
            // On screen, its banners say what PartCAD is doing; off it, notifications do.
            this.visibilityChanged();
        });
        panel.webview.onDidReceiveMessage(
            (
                message: Partial<FetchTabRequest> & {
                    type: string;
                    message?: string;
                    object?: string;
                    path?: string;
                    package?: string;
                    name?: string;
                    kind?: string;
                    objects?: unknown;
                    width?: number;
                    height?: number;
                    digests?: string[];
                    draws?: boolean;
                    run?: { scenario: string; implementation?: string; remesh?: string | false; point?: string };
                    on?: boolean;
                    extraDetails?: boolean;
                    cam?: DrawingRequest['cam'];
                    machine?: string;
                    settings?: unknown;
                    edit?: unknown;
                    target?: { package?: string; name?: string; kind?: string };
                    directory?: string | null;
                    within?: string[];
                    text?: string;
                    choice?: unknown;
                } & Partial<ViewerStateReply>,
            ) => {
                if (message.type === 'state') {
                    this.stateReplies.get(message.token ?? 0)?.(message as ViewerStateReply);
                } else if (message.type === 'headerState') {
                    this.headerReplies.get(message.token ?? 0)?.(message as unknown as InspectorReply);
                } else if (message.type === 'applyParameters') {
                    void this.applyParameters(
                        message.token ?? 0,
                        message.target,
                        (message as unknown as { values?: unknown }).values,
                    );
                } else if (message.type === 'changeType') {
                    void this.changeType(message.target, (message as unknown as { to?: string }).to);
                } else if (message.type === 'editDescription') {
                    void this.editDescription(
                        message.token ?? 0,
                        message.target,
                        message.edit as Parameters<PartcadViewer['editDescription']>[2],
                        (message as unknown as { pick?: boolean }).pick === true,
                    );
                } else if (message.type === 'openImage') {
                    void this.openImage(message.target, message.path);
                } else if (message.type === 'openPackageFolder') {
                    // The Details drawer's Package row: as a click on its folder in the Explorer.
                    if (message.package) {
                        void this.showObject(message.package, message.package, 'package');
                    }
                } else if (message.type === 'error') {
                    traceError(`Digital Thread: ${message.message}`);
                } else if (message.type === 'ready') {
                    // A webview that has just booted holds nothing, whatever was
                    // posted to the one before it - or to it, before it listened.
                    this.ledger.clear();
                    this.postSpaceMouseState();
                    // The view panels' boxes, as they were left in the last one.
                    if (this.memento !== undefined) {
                        void this.panel?.webview.postMessage({
                            type: 'panelChoices',
                            choices: readPanelChoices(this.memento),
                        });
                    }
                    // What it was reading into the 3D view is gone with the
                    // webview before it; what PartCAD is doing is sent afresh.
                    this.endWebviewWork();
                    this.postActivity();
                    if (this.lastShow !== undefined) {
                        // The webview finished booting after we had already been
                        // asked to show something (a restored tab, or a show that
                        // raced the panel's first paint).
                        this.forgetRendered();
                        this.post(this.lastShow);
                    }
                } else if (message.type === 'geometryMissing') {
                    // The ledger was wrong about the webview, which can only be a
                    // webview that reloaded and has not said 'ready' yet: it keeps
                    // what it is sent before anything else. Forget what it says it
                    // lacks and post the show again, with those buffers.
                    traceVerbose(`Digital Thread: the webview lacked geometry: ${message.digests}`);
                    for (const digest of message.digests ?? []) {
                        this.ledger.delete(digest);
                    }
                    if (this.lastShow !== undefined) {
                        this.post(this.lastShow);
                    }
                } else if (message.type === 'fetchTab') {
                    void this.fetchTab({ ...message, tab: message.tab ?? '', token: message.token ?? 0 });
                } else if (message.type === 'cancelTab') {
                    // The renderer will not read the answer: stop the request
                    // rather than keep the daemon on it (see 'CancelTabMessage').
                    // A tab's drawings of runs, or one run's, are under keys of
                    // their own ('inFlightKey'): left, or "Stop" pressed (review D8).
                    if (message.tab && message.draws) {
                        this.inFlight.cancelMatching(`${message.tab}:draw:`);
                    } else if (message.tab && message.run) {
                        const key = inFlightKey(
                            { tab: message.tab, ...message.run, draw: { format: '' } },
                            CAE_DRAW,
                            undefined,
                        );
                        if (key !== undefined) {
                            this.inFlight.cancel(key);
                        }
                    } else if (message.tab) {
                        this.inFlight.cancel(message.tab);
                    }
                } else if (message.type === 'fetchDetails') {
                    void this.fetchDetails(message.token ?? 0, message.objects ?? [], message.width, message.height);
                } else if (message.type === 'openSource') {
                    if (message.path) {
                        void this.openSource(message.path);
                    }
                } else if (message.type === 'savePanelChoice') {
                    if (this.memento !== undefined) {
                        void rememberPanelChoice(this.memento, message.tab, message.choice).then((kept) => {
                            if (!kept) {
                                traceVerbose(`Digital Thread: not a view panel choice for '${message.tab}'`);
                            }
                        });
                    }
                } else if (message.type === 'saveChoices') {
                    if (message.object) {
                        void this.saveChoices(message.object, message.choices ?? {});
                    }
                } else if (message.type === 'save') {
                    void this.saveRendered(message.tab ?? '');
                } else if (message.type === 'saveTo') {
                    void this.saveTo(message as unknown as SaveToRequest);
                } else if (message.type === 'showObject') {
                    void this.showObject(message.package, message.name, message.kind);
                } else if (message.type === 'openFile') {
                    // A file the Contents tab's document links to.
                    if (message.directory && message.path) {
                        void this.openLinkedFile(message.directory, message.path);
                    }
                } else if (message.type === 'openPackage') {
                    // A package an Operations tab names: in the Package
                    // Explorer (see 'PartcadExplorer.openPackage').
                    if (message.package) {
                        void vscode.commands.executeCommand('partcad.openInExplorer', message.package);
                    }
                } else if (message.type === 'showQuotes') {
                    void vscode.commands.executeCommand('partcad.shops.showQuotes');
                } else if (message.type === 'openDeclaration') {
                    // Where the object says how it is printed, for the Warpage
                    // tab: what "Go to Declaration" opens, further in.
                    if (message.package && message.kind && message.name) {
                        void vscode.commands.executeCommand('partcad.goToDeclaration', {
                            itemType: message.kind,
                            pkg: message.package,
                            name: message.name,
                            within: message.within,
                        });
                    }
                } else if (message.type === 'opsWrite') {
                    void this.opsWrite(
                        message.token ?? 0,
                        message.tab ?? '',
                        message.ops,
                        message.target,
                        message.directory,
                    );
                } else if (message.type === 'copyText') {
                    // The Revisions tab's advice, for an agent: a webview's own
                    // clipboard is not to be relied on, the editor's is.
                    if (typeof message.text === 'string') {
                        const said = (message as unknown as { said?: unknown }).said;
                        void vscode.env.clipboard
                            .writeText(message.text)
                            .then(() =>
                                activity.info(typeof said === 'string' && said ? said : 'Copied for your agent'),
                            );
                    }
                } else if (message.type === 'progress') {
                    this.webviewProgress(message as unknown as Record<string, unknown>);
                } else if (message.type === 'message') {
                    // An action taken in the panel failed or was refused: into
                    // the model, which shows it here or in a notification.
                    const said = readLogMessage((message as unknown as { message?: unknown }).message);
                    if (said !== undefined) {
                        activity.say(said.level, said.text, { title: said.title, details: said.details });
                    }
                } else if (message.type === 'dismissMessage') {
                    const id = (message as unknown as { id?: unknown }).id;
                    if (typeof id === 'string') {
                        activity.dismiss(id);
                    }
                } else if (message.type === 'showSection') {
                    void this.showSection(message.token ?? 0, message.section, {
                        extraDetails: message.extraDetails,
                        cam: message.cam,
                    });
                } else if (message.type === 'fetchExplode') {
                    void this.fetchExplode(message.token ?? 0);
                } else if (message.type === 'saveCam') {
                    void this.saveCam(message.token ?? 0, message.machine, message.settings);
                } else if (message.type === 'editRequirement') {
                    void this.editRequirement(message.token ?? 0, message.edit, message.target);
                } else if (
                    message.type === 'fetchComments' ||
                    message.type === 'locateComment' ||
                    message.type === 'addComment' ||
                    message.type === 'attachFiles'
                ) {
                    void this.commentQuestion(message as Parameters<PartcadViewer['commentQuestion']>[0]);
                } else if (message.type === 'videoFullscreen') {
                    void this.videoFullscreen(message.on === true);
                } else {
                    traceVerbose(`Digital Thread: ${message.type}`);
                }
            },
        );
        this.panel = panel;
        this.updateSpaceMouse();
        // A panel's first show raises no change of its view state: on screen
        // now, its banners take over from the notifications at once.
        this.visibilityChanged();
    }

    /**
     * Take the panel full screen for the Multibody tab's video, or bring it back.
     *
     * A webview cannot go full screen itself: Visual Studio Code gives its
     * iframes no `allow="fullscreen"`, so the Fullscreen API is not there for
     * the player. What it does instead is fill the panel, and this makes the
     * panel fill the screen: Zen Mode, which takes the window full screen and
     * hides everything around the editors -- and, where the panel shares the
     * editor area with others, the panel's group maximized first, the group the
     * click on the player has just made the active one.
     *
     * Both are toggles that nothing can ask the state of, so what this did is
     * kept, and leaving undoes exactly that: Zen Mode is left with the command
     * that only ever leaves it, and the group is put back only if this
     * maximized it. A window already in Zen Mode when the video went full
     * screen is a case this cannot see, and leaves it; so is an editor the user
     * had centred themselves, which comes back uncentred.
     */
    private async videoFullscreen(on: boolean): Promise<void> {
        try {
            if (on && this.videoFullscreenState === undefined) {
                const maximized = vscode.window.tabGroups.all.length > 1;
                this.videoFullscreenState = { maximized };
                if (maximized) {
                    await vscode.commands.executeCommand('workbench.action.toggleMaximizeEditorGroup');
                }
                await vscode.commands.executeCommand('workbench.action.toggleZenMode');
                if (vscode.workspace.getConfiguration('zenMode').get<boolean>('centerLayout', true)) {
                    // Zen Mode centres the editor in a column of its own, which
                    // a full-screen video should not be. Leaving Zen Mode only
                    // takes back a centring it made itself, so this needs no
                    // undoing.
                    await vscode.commands.executeCommand('workbench.action.toggleCenteredLayout');
                }
            } else if (!on && this.videoFullscreenState !== undefined) {
                const { maximized } = this.videoFullscreenState;
                this.videoFullscreenState = undefined;
                await vscode.commands.executeCommand('workbench.action.exitZenMode');
                if (maximized) {
                    await vscode.commands.executeCommand('workbench.action.toggleMaximizeEditorGroup');
                }
            }
        } catch (error) {
            traceError(`Digital Thread: the video could not go full screen: ${error}`);
        }
    }

    /**
     * Start or stop reading spacenavd, and tell the renderer how to behave.
     *
     * spacenavd is read only while there is a panel to move, and never on
     * Windows, where there is no spacenavd and the Gamepad API sees the device.
     */
    private updateSpaceMouse(): void {
        const wanted = this.panel !== undefined && spaceMouseSettings().enabled && process.platform !== 'win32';
        if (wanted && this.spacenav === undefined) {
            const client = new SpacenavClient();
            client.onDidChangeState(() => {
                traceVerbose(
                    `Digital Thread: spacenavd ${client.connected ? `connected, device ${client.device}` : 'disconnected'}`,
                );
                if (client.missing) {
                    this.hintSpacenav(client.paths);
                }
                this.postSpaceMouseState();
            });
            client.onEvent((event) => {
                // Only to the panel the user is looking at: spacenavd reports every
                // push to every client, whichever window has the focus.
                if (this.spaceMouseActive()) {
                    void this.panel?.webview.postMessage({ type: 'spaceMouseEvent', ...event });
                }
            });
            this.spacenav = client;
        } else if (!wanted && this.spacenav !== undefined) {
            this.spacenav.dispose();
            this.spacenav = undefined;
        }
        this.postSpaceMouseState();
    }

    /**
     * Say why a SpaceMouse does nothing in a remote window, once.
     *
     * The extension host runs where the workspace is - a dev container, an SSH
     * host, WSL - and spacenavd where the device is plugged in. Nothing else in
     * that situation says anything: the cap is pushed and the model just sits
     * there. Locally a missing spacenavd needs no such note; the README says to
     * install it, and on most machines that look finds nothing because there is
     * no SpaceMouse.
     */
    private hintSpacenav(paths: readonly string[]): void {
        if (this.spacenavHinted || vscode.env.remoteName === undefined) {
            return;
        }
        this.spacenavHinted = true;
        traceInfo(
            `Digital Thread: no spacenavd at ${paths.join(' or ')} where this workspace runs ` +
                `(${vscode.env.remoteName}). A SpaceMouse on a Linux machine reaches the viewer only through ` +
                `spacenavd's socket, so forward it from there to one of those paths - see "3Dconnexion SpaceMouse" ` +
                `in the PartCAD extension's README. On Windows and macOS the viewer reads the device itself.`,
        );
    }

    /** Whether the panel is visible in the focused window, which is where a SpaceMouse push is meant for. */
    private spaceMouseActive(): boolean {
        return this.panel?.visible === true && vscode.window.state.focused;
    }

    private postSpaceMouseState(): void {
        void this.panel?.webview.postMessage({
            type: 'spaceMouseState',
            settings: spaceMouseSettings(),
            active: this.spaceMouseActive(),
            spacenavd: this.spacenav?.connected === true,
            spacenavdDevice: this.spacenav?.device ?? null,
        });
    }

    /** What the renderer is told of the 'partcad.viewer.*' settings, with every show and when one changes. */
    private viewerConfig(): { viewer: { performanceDebug: boolean; look?: ViewerLookSettings } } {
        let performanceDebug = false;
        try {
            performanceDebug = getViewerPerformanceDebugFromSetting('partcad');
        } catch (error) {
            traceVerbose(
                `Digital Thread: failed to read performanceDebug setting: ${(error as Error)?.message ?? error}`,
            );
        }
        let look: ViewerLookSettings | undefined;
        try {
            look = getViewerLookFromSetting('partcad');
        } catch (error) {
            traceVerbose(
                `Digital Thread: failed to read the 3D view's look settings: ${(error as Error)?.message ?? error}`,
            );
        }
        return { viewer: { performanceDebug, look } };
    }

    private updateViewerConfig(): void {
        void this.panel?.webview.postMessage({ type: 'updateConfig', config: this.viewerConfig() });
    }

    private webviewOptions(): vscode.WebviewPanelOptions & vscode.WebviewOptions {
        return {
            enableScripts: true,
            // Switching to another editor tab must not throw the model away.
            retainContextWhenHidden: true,
            localResourceRoots: [this.extensionUri],
        };
    }

    private html(webview: vscode.Webview): string {
        const scriptUri = webview.asWebviewUri(utils.joinPath(this.extensionUri, 'dist', 'viewer.js'));
        const styleUri = webview.asWebviewUri(utils.joinPath(this.extensionUri, 'resources', 'css', 'viewer.css'));
        const nonce = utils.getNonce();

        // No network: the geometry arrives over postMessage and is parsed from
        // memory, so the viewer never issues a network request. Nothing here may
        // be relaxed to load an asset from a CDN. 'media-src blob:' is the video
        // of a simulation run, which arrives the same way and is played from
        // memory too. 'connect-src blob:' is the image a textured face is drawn
        // with: it is inside the glTF, and three's loader hands it to the
        // browser's decoder by fetching a 'blob:' URL it made of those bytes
        // itself - which reaches nothing outside this page, and without which
        // the face is drawn with no image at all.
        return `<!DOCTYPE html>
			<html lang="en">
			<head>
				<meta charset="UTF-8">
				<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; img-src ${webview.cspSource} data: blob:; media-src blob:; connect-src blob:; script-src 'nonce-${nonce}';">
				<meta name="viewport" content="width=device-width, initial-scale=1.0">
				<link href="${styleUri}" rel="stylesheet">
				<title>${PartcadViewer.title}</title>
			</head>
			<body>
				<div class="panel">
					<div id="object-header" class="object-header" hidden></div>
					<div id="object-drawer" class="object-drawer" hidden></div>
					<div id="tabs" class="tabs" hidden></div>
					<div class="panes">
						<div id="pane-requirements" class="pane" hidden></div>
						<div id="pane-contents" class="pane" hidden></div>
						<div id="pane-design" class="pane pane-group">
						<div id="design-tabs" class="tabs sub-tabs" hidden></div>
						<div class="panes">
						<div id="pane-3d" class="pane pane-3d">
							<div class="controls" hidden>
								<div id="tree" class="tree" role="tree"></div>
								<div id="labels-3d"></div>
								<div class="viewer-controls" id="metadata-control" hidden>
									<label class="control-label"><input type="checkbox" id="metadata-checkbox" checked> Metadata</label>
								</div>
							</div>
							<div id="viewer" class="viewer">
								<div id="overlay" class="overlay">Nothing to display yet.</div>
							</div>
						</div>
						<div id="pane-2d" class="pane" hidden></div>
						<div id="pane-draft" class="pane" hidden></div>
						<div id="pane-cmf" class="pane" hidden></div>
						<div id="pane-cam" class="pane pane-3d pane-cam" hidden>
							<div class="controls cam-controls"></div>
						</div>
						</div>
						</div>
						<div id="pane-analysis" class="pane pane-group" hidden>
						<div id="analysis-tabs" class="tabs sub-tabs" hidden></div>
						<div class="panes">
						<div id="pane-analysis-fea" class="pane pane-group" hidden>
						<div id="analysis-fea-tabs" class="tabs sub-tabs" hidden></div>
						<div class="panes">
						<div id="pane-analysis-fea-static" class="pane" hidden></div>
						<div id="pane-analysis-fea-dynamic" class="pane" hidden></div>
						<div id="pane-analysis-fea-thermal" class="pane" hidden></div>
						</div>
						</div>
						<div id="pane-analysis-cfd" class="pane pane-group" hidden>
						<div id="analysis-cfd-tabs" class="tabs sub-tabs" hidden></div>
						<div class="panes">
						<div id="pane-analysis-cfd-internal" class="pane" hidden></div>
						<div id="pane-analysis-cfd-external" class="pane" hidden></div>
						</div>
						</div>
						<div id="pane-analysis-multibody" class="pane" hidden></div>
						<div id="pane-analysis-warpage" class="pane" hidden></div>
						</div>
						</div>
						<div id="pane-manufacturing" class="pane pane-group" hidden>
						<div id="manufacturing-tabs" class="tabs sub-tabs" hidden></div>
						<div class="panes">
						<div id="pane-bvb" class="pane" hidden></div>
						<div id="pane-build" class="pane" hidden></div>
						<div id="pane-bom" class="pane" hidden></div>
						<div id="pane-supply" class="pane" hidden></div>
						<div id="pane-assembly" class="pane" hidden></div>
						</div>
						</div>
						<div id="pane-qualification" class="pane pane-group" hidden>
						<div id="qualification-tabs" class="tabs sub-tabs" hidden></div>
						<div class="panes">
						<div id="pane-basic" class="pane" hidden></div>
						<div id="pane-topology" class="pane" hidden></div>
						<div id="pane-qualification-multibody" class="pane" hidden></div>
						<div id="pane-other" class="pane" hidden></div>
						<div id="pane-emulation" class="pane" hidden></div>
						</div>
						</div>
						<div id="pane-operations" class="pane pane-group" hidden>
						<div id="operations-tabs" class="tabs sub-tabs" hidden></div>
						<div class="panes">
						<div id="pane-revisions" class="pane" hidden></div>
						<div id="pane-dependencies" class="pane" hidden></div>
						<div id="pane-usedby" class="pane" hidden></div>
						<div id="pane-impact" class="pane" hidden></div>
						</div>
						</div>
					</div>
				</div>
				<div id="activity-banners" class="activity-banners" hidden></div>
				<script nonce="${nonce}" src="${scriptUri}"></script>
			</body>
			</html>`;
    }

    public dispose(): void {
        this.panel?.dispose();
        this.panel = undefined;
        this.endWebviewWork();
        if (this.activityTimer !== undefined) {
            clearTimeout(this.activityTimer);
            this.activityTimer = undefined;
        }
        this.inFlight.cancelAll();
        this.forgetRendered();
        if (this.renderDirectory !== undefined) {
            removeQuietly(this.renderDirectory);
            this.renderDirectory = undefined;
        }
        this.spacenav?.dispose();
        this.spacenav = undefined;
        this.disposables.forEach((disposable) => disposable.dispose());
    }
}

/**
 * Delete a temporary file or directory, and only log if that fails.
 *
 * 'force' covers a path that is already gone and nothing else: on Windows an
 * antivirus scanner or the indexer holding the file open fails it with EBUSY or
 * EPERM. A file left in the temporary directory costs nothing; letting that
 * throw would stop the next object being shown, or the panel being disposed.
 */
function removeQuietly(target: string): void {
    try {
        fs.rmSync(target, { recursive: true, force: true });
    } catch (error: any) {
        traceVerbose(`Digital Thread: could not remove ${target}: ${error?.message ?? error}`);
    }
}

/**
 * What a render tab asks for beside the file type: the control pane's answer.
 *
 * 'filter' is a mask of link names ('pc render --filter'), composed in the panel
 * and read by PartCAD; nothing on this side looks inside it. The three flags are
 * '--with-ports'/'--with-interfaces'/'--with-internals'.
 */
interface RenderRequest {
    filter?: unknown;
    withPorts?: boolean;
    withInterfaces?: boolean;
    withInternals?: boolean;
    /** Which ports to draw, by the name PartCAD reports each under. */
    ports?: string[];
    /**
     * The 2D tab's callout boxes: '--with-component-names',
     * '--with-component-prices', '--with-materials', and
     * '--without-port-names'/'--without-interface-names' as a false. Absent
     * says nothing.
     */
    withComponentNames?: boolean;
    withComponentPrices?: boolean;
    withMaterials?: boolean;
    withPortNames?: boolean;
    withInterfaceNames?: boolean;
    /** The 2D tab's picture options: '--style', '--background', '--size' and '--turn'. Absent says nothing. */
    style?: string;
    background?: string;
    size?: string;
    turn?: [number, number, number];
}

/** What 'render.inline' answers with; see 'RenderData' in 'webview/messages.ts'. */
interface RenderedData {
    object: string;
    format: string;
    filename: string;
    extension: string;
    /** The file, as 'filesAsBytes' leaves it: its bytes. */
    content: Uint8Array;
}

/** The 'partcad.spaceMouse.*' settings, in the shape the renderer takes them. */
function spaceMouseSettings(): { enabled: boolean; sensitivity: number; invert: string[] } {
    const config = vscode.workspace.getConfiguration('partcad.spaceMouse');
    const sensitivity = config.get<number>('sensitivity', 1);
    return {
        enabled: config.get<boolean>('enabled', true),
        sensitivity: Number.isFinite(sensitivity) && sensitivity > 0 ? sensitivity : 1,
        invert: config.get<string[]>('invert', []),
    };
}

/**
 * A node, and everything under it, with every glTF payload the ArrayBuffer of
 * its binary glTF: a blob as it came, text from an older PartCAD decoded.
 *
 * Once per distinct shape rather than once per node, because that is how the
 * geometry arrives: the table on the root holds one entry however many nodes
 * name it, and the nodes themselves carry only the name. An entry still null is
 * one the server could not fill in, and is left out.
 */
function decoded(node: ViewerNode): ViewerNode {
    const { geometry, assembly, sketches, gltf, ...rest } = node;
    const result: ViewerNode = { ...rest };
    if (gltf !== undefined && gltf !== null) {
        result.gltf = glbOf(gltf);
    }
    if (geometry !== undefined) {
        const table: Record<string, GltfPayload> = {};
        for (const [digest, payload] of Object.entries(geometry)) {
            if (payload !== null) {
                table[digest] = glbOf(payload);
            }
        }
        result.geometry = table;
    }
    if (assembly !== undefined) {
        result.assembly = assembly.map(decoded);
    }
    if (sketches !== undefined) {
        // The sketches the ports are drawn with are nodes like any other, and
        // name their geometry the same way.
        result.sketches = Object.fromEntries(
            Object.entries(sketches).map(([reference, sketch]) => [reference, decoded(sketch)]),
        );
    }
    return result;
}

/**
 * A decoded node, and everything under it, as the webview is handed it: each
 * entry of the table measured, and carrying its buffer only if it is in 'send'.
 */
function forWebview(node: ViewerNode, send: ReadonlySet<string>): WebviewNode {
    // The ones that change shape on the way through are taken out of the spread
    // rather than overwritten after it: a wire table and a webview one are
    // different types under one name, and spreading the first into the second is
    // the kind of mismatch TypeScript resolves optimistically on a recursive type.
    const { geometry, assembly, sketches, gltf, ...rest } = node;
    const result: WebviewNode = { ...rest };
    if (gltf instanceof ArrayBuffer) {
        result.gltf = gltf;
        result.size = gltf.byteLength;
    }
    if (geometry !== undefined) {
        const table: Record<string, { gltf?: ArrayBuffer; size: number }> = {};
        for (const [digest, glb] of Object.entries(geometry)) {
            if (glb instanceof ArrayBuffer) {
                table[digest] = send.has(digest) ? { gltf: glb, size: glb.byteLength } : { size: glb.byteLength };
            }
        }
        result.geometry = table;
    }
    if (assembly !== undefined) {
        result.assembly = assembly.map((child) => forWebview(child, send));
    }
    if (sketches !== undefined) {
        result.sketches = Object.fromEntries(
            Object.entries(sketches).map(([reference, sketch]) => [reference, forWebview(sketch, send)]),
        );
    }
    return result;
}

/** How long the Digital Thread's webview has to collect its state and take the screenshot. */
const VIEWER_STATE_REPLY_MS = 10000;

/** What the Digital Thread's webview answers a `state` with; see `webview/state.ts`. */
export interface ViewerStateReply {
    type: 'state';
    token: number;
    state: Record<string, unknown>;
    /** The sub-tab on screen as a PNG, base64, or absent with `screenshotError` saying why. */
    screenshot?: string;
    screenshotError?: string;
}

/**
 * Write a screenshot where `pc ide state` says it is, and return the path.
 *
 * Into the temporary directory -- /tmp on Linux -- named after the tab and the
 * sub-tab it shows and the time it was taken, so that two answers in a row are
 * two files and an agent comparing before and after has both.
 */
export function writeScreenshot(base64: string, state: Record<string, unknown> | undefined): string {
    const part = (value: unknown) => String(value ?? 'none').replace(/[^A-Za-z0-9_-]/g, '-');
    const name = `partcad-viewer-${part(state?.tab)}-${part(state?.subTab)}-${Date.now()}.png`;
    const file = path.join(os.tmpdir(), name);
    fs.writeFileSync(file, Buffer.from(base64, 'base64'));
    return file;
}
