//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The two "Multibody" tabs: what the object is supposed to do once it is placed
// in a world, and what it did (docs/design/analysis-framework.md, section 10).
//
// A list on the left and the selected scenario on the right, laid out and
// behaving like the Build tab's: the list is the object's 'multibody:' section,
// one row per scenario in the order it declares them, and the first is the
// one selected when the tab opens (the list itself is 'scenarioList.ts', which
// the other Analysis tabs list their scenarios with too). Selecting one runs it -
// 'pc cae multibody -f <name>' - the first time it is looked at for this object,
// and marks it by the verdict of its 'validation:', as a symbol before its name.
//
// The two are one pane in two places ('RunsPlace'), of one run, which the
// daemon answers from one cache:
//
//   * **Analysis > Multibody** says what happened: the run played, and the state
//     before it and after it folded away beneath. It has the toolbar - who runs
//     it, "Simulate", "Save" - and judges nothing.
//   * **Qualification > Multibody** says whether that is what was supposed to
//     happen: the criteria of its 'validation:', each with what it came to, and
//     what they decided by - in **2D**, the picture after and the state it ended
//     in, a line a row, green or red by the criteria that read it
//     ('stateView.ts'); in **3D**, the scene where the run left it, its bodies in
//     the same two colours ('SimulationCallbacks.stage'). Choosing a criterion
//     singles out what it read. It has "Run again" and nothing else to set: an
//     object is held to the engine it names.
//
// What the first one plays of a run is the best there is of it:
//
//   * the run played in 3D on a stage of its own, turned while it plays
//     ('simulation3d.ts', handed in as 'SimulationCallbacks.player3d'), where the
//     run's types list an animated glTF ('glb', which PartCAD draws of a run
//     whose plugin hands over its poses);
//   * otherwise the video of the run, in a player with the usual controls -- play, pause
//     and replay, a step back and forward, a position to drag, the speed, full
//     screen -- whose still, until it is played, is the run's two pictures: the
//     one before anything moved on the left and the one when the run was over on
//     the right, with an arrow between them. The player is 'videoPlayer.ts',
//     handed in as 'SimulationCallbacks.player';
//   * or the two pictures themselves,
//     side by side with the arrow between, each zoomed with the wheel about the
//     pointer and moved by dragging ('ImageView', as the 2D tabs' pictures are;
//     a double-click puts it back) -- which is all a run with no video shows. All of it is
//     taken from where the scene is looked at when it is rendered (its 'render:
//     png:' viewpoint), and framed alike, so what moved is seen to have moved.
//     Where the run's pictures read a viewpoint - PartCAD draws them, from the
//     poses its plugin handed over ('feed: poses') - the view panel's viewpoint
//     draws the two pictures again from there, as 'pc qual sim render -t png
//     --at before|after' draws them, and never runs the simulation again
//     (docs/design/export-and-render.md, 10.2); where they are picked from a
//     recording, which is from one viewpoint, the panel says so instead
//     ('output.formats', what the types read: 'reads.ts'). Under the pictures, a
//     time slider over the run's length (the time its 'after' says, or its
//     feed's) asks for the frame at that time - 'pc qual sim render -t png --at
//     <seconds>', from the panel's viewpoint where it has one - and shows it
//     between the two, where the run's PNG reads '--at';
//   * and, while a run whose plugin hands over its poses is running, the run as
//     it happens: PartCAD draws its video as each frame lands ('pc qual sim
//     render -t webm' with 'live'), and the page says how far it has got and
//     plays what has been drawn so far - then asks the run for its verdict,
//     which the cache answers (docs/design/export-and-render.md, 4.3 and 10.2);
//   * and, folded away under them, the 'before' and 'after' states the
//     plugin reported.
//
// The folded views are a strip of titles along the bottom rather than
// disclosure triangles one above the other: two of those open at once
// would push the pictures off the page. One is open at a time, the pictures
// make room for it, and which one is open is kept from one simulation to the
// next, so a reader comparing the 'after' of several runs can click down the
// list without reopening it.
//
// Over the Analysis tab's page is the toolbar the other Analysis tabs have too:
// "Simulated by" names the engine -- filled in with the one the scenario names,
// offering the ones '//pub/feature/simulate' registers, and taking any other name typed into it
// ('packagePicker.ts', which the other Analysis tabs name their solvers in too);
// another than its own is 'pc cae multibody -i' -- and choosing
// one runs it; "Simulate" runs it afresh, and "Save" after it opens "Save to ..."
// for the run on screen ('saveTo.ts').
//
// A run is minutes of daemon time the first time - the simulator is installed
// into a sandbox - and seconds after that, so each answer is kept for as long
// as the object is on screen, per simulation and per plugin: going back to one
// already run shows it rather than starting a simulator again. So are the
// pictures drawn of it from another viewpoint, per viewpoint. Nothing about
// running a simulation or drawing one is implemented here: each is the CLI's
// own operation, asked for as data.
//

import { LiveVideo } from './videoFeed';
import { el, empty, placeholder, Waiting, waitingLine, working } from './dom';
import { IMAGE_TYPES, ImageView } from './image';
import {
    CriterionData,
    FeedEvent,
    SIMULATION_PLUGINS,
    SimulationImage,
    SimulationListData,
    SimulationRun,
    SimulationRunData,
    SimulationScenario,
} from './messages';
import { PackageChoice, quickChoices } from './packagePicker';
import { Reading, TypeReads } from './reads';
import { RunsPane } from './runsPane';
import { ScenarioRow, Verdict, firstSelected } from './scenarioList';
import {
    Folded,
    Judged,
    criteriaRows,
    endlessJoints,
    jointEnds,
    judgeBodies,
    posedBodies,
    stateRows,
} from './stateView';
import { Viewpoint, formatVector } from './viewpoint';

export interface SimulationCallbacks {
    /**
     * Run this simulation, with this plugin or -- undefined -- the one it names
     * itself, its pictures taken from where its scene is rendered from; the
     * answer comes back through 'showRun' or 'showRunError', quoting both back.
     */
    onRun: (scenario: string, plugin: string | undefined, verdictOnly?: boolean) => void;
    /**
     * Draw the picture of this simulation's run at 'at' - before, after, or a
     * time in seconds - from 'viewpoint', or from where the run took its
     * pictures where that is undefined, as 'pc qual sim render -t png --at <at>'
     * draws it: from what the run left, never running it again. The answer comes
     * back through 'showDrawn', quoting all four back.
     */
    onDraw?: (scenario: string, plugin: string | undefined, viewpoint: Viewpoint | undefined, at: Moment) => void;
    /**
     * Ask what this simulation's file types read ('output.formats', its renders),
     * run with this plugin: what the viewpoint is enabled by. The answer comes
     * back through 'setReads'.
     */
    onReads?: (scenario: string, plugin: string | undefined) => void;
    /**
     * "Save to ..." for the simulation on screen: its run, as a file type and to
     * a place the user chooses (docs/design/export-and-render.md, 10.1). 'ran'
     * is false while it has no run to save, which the host says.
     */
    onSave?: (
        scenario: string,
        plugin: string | undefined,
        viewpoint: Viewpoint | undefined,
        ran: boolean,
        at?: number,
    ) => void;
    /**
     * The simulation on screen changed, or its run did: where its pictures were
     * taken from, as the run said, or undefined when there is no run to say.
     * What the view panel shows.
     */
    onShown?: (viewpoint: Viewpoint | undefined) => void;
    /**
     * A player for the video of a run, with the run's pictures as its still
     * ('videoPlayer.ts'). Absent, a run is shown as its two pictures, which is
     * what a run with no video is shown as anyway.
     */
    player?: (recording: SimulationImage, still: SimulationStill) => SimulationPlayer;
    /**
     * Ask for the animated glTF of this simulation's run - 'pc qual sim render
     * -t glb', drawn from what the run left - which comes back through
     * 'showModel'.
     */
    onModel?: (scenario: string, plugin: string | undefined) => void;
    /**
     * Ask for a run's video in a codec this editor plays - 'pc qual sim render
     * -t webm', VP8, from what the run left, never running it again (review E1
     * of the N re-check: the editor's webview plays VP8 WebM, and a plugin's
     * own recording is VP9). Absent, the run's recording is played as it came.
     */
    onVideo?: (scenario: string, plugin: string | undefined) => void;
    /** A player for that glTF, on a stage of its own ('simulation3d.ts'). Absent, no run is played in 3D. */
    player3d?: (glb: Uint8Array) => SimulationPlayer;
    /**
     * Ask for the scene as this scenario's run left it - 'pc cae render
     * --multibody -t glb --at after', a node per body where the run's 'after'
     * state puts it - which comes back through 'showStage'.
     */
    onStage?: (scenario: string, plugin: string | undefined) => void;
    /** That scene on a stage, its bodies in the colours of what the criteria came to of each ('simulation3d.ts'). */
    stage?: (glb: Uint8Array, bodies: ReadonlyMap<string, Judged>) => SimulationStage;
    /**
     * Watch this simulation's run as it happens - 'pc qual sim render -t webm'
     * with 'live', which runs it or reads it back, and draws its video as each
     * frame lands. What it says as it goes comes through 'feed', its answer
     * through 'watched'; the run is then asked for its verdict alone ('onRun'
     * with 'verdictOnly'): the video is the one watched, and its pictures are
     * drawn when Pictures is chosen (review D4).
     */
    onWatch?: (scenario: string, plugin: string | undefined) => void;
}

/** A moment of a run a picture is of: before it, after it, or a time in seconds into it ('--at'). */
export type Moment = 'before' | 'after' | number;

/** The two moments a run's own pictures are of. */
const MOMENTS: Moment[] = ['before', 'after'];

/** How many steps the time slider has over a run's length. */
const TIME_STEPS = 1000;

/** A picture drawn of a run from another viewpoint: being drawn, drawn, or why it could not be. */
type Drawn = { state: 'drawing' } | { state: 'done'; image: SimulationImage } | { state: 'failed'; error: string };

/** The type whose reads the viewpoint is enabled by: the picture a run is shown as. */
const PICTURE_TYPE = 'png';

/** The pictures a run's player shows as its still: before and after, either of which the plugin may not have taken. */
export interface SimulationStill {
    before?: SimulationImage;
    after?: SimulationImage;
}

/** A player on the page: what it is drawn as, and how to stop it when the page is drawn again. */
export interface SimulationPlayer {
    readonly element: HTMLElement;
    /** The run's two pictures, for the still of a video being played already: they are drawn after it. */
    restill?(still: SimulationStill): void;
    dispose(): void;
}

/** A still scene on the page, its bodies coloured: again, without another model, when another criterion is chosen. */
export interface SimulationStage extends SimulationPlayer {
    tint(bodies: ReadonlyMap<string, Judged>): void;
}

/** Which of the two Multibody tabs a pane is: the one that plays a run, or the one that judges it. */
export type RunsPlace = 'analysis' | 'qualification';

/** What the Qualification tab shows of a run: the state it ended in as rows, or where it left the bodies. */
export type JudgedShow = '2d' | '3d';

/**
 * The plugins a simulation can be run with, and which of them it names.
 *
 * The ones '//pub/feature/simulate' registers, always. The one the simulation
 * names in its 'simulation:' is usually one of them under a name of its own
 * package's ('sim-mujoco:mujoco', a dependency of that package), so it is
 * matched by what follows the ':' -- the simulation entry, which is the
 * plugin's own name for itself -- and that entry is the one marked as
 * configured. A name rooted at '//' says which package it is, so it has to be
 * that one exactly: '//acme/sim:mujoco' is somebody else's MuJoCo, and taking
 * it for the registered one would show one plugin while running another. One
 * that is neither is offered as itself, first.
 */
export function pluginChoices(configured: string | null | undefined): PackageChoice[] {
    const entry = (spec: string) => spec.slice(spec.lastIndexOf(':') + 1);
    return quickChoices(
        SIMULATION_PLUGINS,
        configured || undefined,
        (value, named) => (named.startsWith('//') ? value === named : entry(value) === entry(named)),
        `What this simulation names: ${configured}`,
        'named by the simulation',
    );
}

/** What is known about one simulation of the object on screen. */
type RunState =
    { state: 'running' } | { state: 'done'; run: SimulationRun | undefined } | { state: 'failed'; error: string };

/** What a simulation's run says while it runs, in the 'working' line wherever its answer will go. */
const RUNNING = 'Running the simulation… The first run takes a while: PartCAD installs the simulator it needs.';

/** The folded views under the pictures, in the order their titles are drawn. */
export type SimulationDetail = 'before' | 'after';

/** What a run's page shows of it: its two pictures, its video, or the run played in 3D. */
export type SimulationShow = 'pictures' | 'video' | '3d';

/** The type of the run played in 3D: the animated glTF. */
const MODEL_TYPE = 'glb';

/** The type a run is watched in as it happens: a video PartCAD grows as each frame lands. */
const WATCH_TYPE = 'webm';

/** How often the video of a run being watched is shown again with what has grown since, at most, in milliseconds. */
const WATCH_REFRESH_MS = 1000;

/** The page's view of a run being watched: the line saying how far it has got, and the video so far. */
interface WatchView {
    key: string;
    line: HTMLElement;
    video: HTMLVideoElement;
    /** What the video is fed as it grows: through Media Source Extensions, as the editor plays one (review E1). */
    live: LiveVideo;
}

/** A run watched as it happens: how far it has got, and the video drawn of it so far. */
interface Watch {
    started: boolean;
    frames: number;
    time: number | undefined;
    length: number | undefined;
    video: Uint8Array;
    size: number;
    /** How many pieces of the video have come: one that goes back over what came changes no size. */
    pieces: number;
    ended: boolean;
    error: string | null;
    /** The video as the watch's answer had it, whole, once it is over: what is played afterwards (review D4). */
    finished?: Uint8Array;
    /**
     * Whether a piece has gone back over what came: the file written again, once
     * closed, as one that says how long it is (review D12). Until its end is told
     * what is held is part the old file and part the new, and is not shown.
     */
    settling?: boolean;
    /** How many frames it passed over to keep up with the run, as its end says: a preview where any (review G3). */
    skipped?: number;
}

const JUDGED_SHOWS: { id: JudgedShow; label: string; title: string }[] = [
    { id: '2d', label: '2D', title: 'The picture after the run, and the state it ended in' },
    { id: '3d', label: '3D', title: 'The scene where the run left it, its bodies in the colours of the criteria' },
];

const DETAILS: { id: SimulationDetail; label: string }[] = [
    { id: 'before', label: 'Before' },
    { id: 'after', label: 'After' },
];

/**
 * A Multibody tab: the scenarios an object declares, one pane for a list
 * of runs ('runsPane.ts') - each run with the plugin "Simulated by" names, or on
 * Qualification its own - and what its page shows of it.
 */
export class SimulationView extends RunsPane<RunState> {
    private readonly main = el('div', 'simulation-main');
    /** What the toolbar is over: the page of the simulation selected, or why there is none. */
    private readonly content = el('div', 'simulation-content');
    private scenarios: SimulationScenario[] = [];
    /**
     * The simulation a show asked for ('pc ide view --qualification-simulation
     * --scenario <name>'), to select instead of the first once the list is
     * known; see 'request'.
     */
    private requested: string | undefined;
    /** The folded view that is open, if any; kept across simulations and objects. */
    private detail: SimulationDetail | undefined;
    /**
     * Where the pictures are drawn from, as the view panel set it, for every
     * simulation of the object; undefined is from where the scene is rendered
     * from, which is what a run takes them from. Not part of what a run is:
     * moving it draws, and never runs (see 'drawn').
     */
    private viewpoint: Viewpoint | undefined;
    /** The pictures drawn of each run from another viewpoint, by run, viewpoint and moment ('drawnKey'). */
    private readonly drawn = new Map<string, Drawn>();
    /** What each simulation's file types read, by run ('key'): asked once, and 'asking' until answered. */
    private readonly reads = new Map<string, TypeReads | 'asking'>();
    /** The time each run's slider was let go at, by run ('key'): the frame shown between its two pictures. */
    private readonly times = new Map<string, number>();
    /** The runs being watched as they happen, by run ('key'). */
    private readonly watches = new Map<string, Watch>();
    /** Runs asked for before what their types read was known: run once it is, watched where they can be. */
    private readonly deferred = new Set<string>();
    /**
     * The runs whose answer came with no pictures, by which run they are: the
     * verdict after a watch. Their pictures are drawn when they are shown,
     * from where the run was recorded ('askDrawn' with no viewpoint).
     */
    private readonly onDemand = new Set<string>();
    /** The page's view of the run being watched, kept so that what it says is told in place. */
    private watching: WatchView | undefined;
    /** The animated glTF of each run, by run ('key'): being drawn, drawn, or why it could not be. */
    private readonly models = new Map<
        string,
        { state: 'drawing' } | { state: 'done'; glb: Uint8Array } | { state: 'failed'; error: string }
    >();
    /**
     * The video of each run this editor plays, by run ('key'): being drawn, drawn,
     * or why it could not be - asked for in VP8 ('onVideo'), or the one watched.
     */
    private readonly videos = new Map<
        string,
        | { state: 'drawing' }
        | { state: 'done'; video: SimulationImage; preview?: string }
        | { state: 'failed'; error: string }
    >();
    /** The video a watch answered, kept for the answer of the run it is of ('showRun', 'answeredRun'). */
    private watchedVideo:
        { key: string; video: { state: 'done'; video: SimulationImage; preview?: string } } | undefined;
    /** Where the folded views are drawn on the page on screen, to redraw them alone. */
    private details: HTMLElement | undefined;
    /** The player on the page on screen, if it plays a video; stopped when the page is drawn again. */
    private player: SimulationPlayer | undefined;
    /** The pictures on the page on screen, each zoomed and moved on its own; let go of when it is drawn again. */
    private views: ImageView[] = [];
    /** What Qualification shows of a run, as last chosen: kept from one scenario to the next. */
    private judgedShow: JudgedShow = '2d';
    /** The criterion singled out of each scenario, by its name. */
    private readonly singled = new Map<string, string>();
    /** Which of the rows of a state are folded otherwise than they start out. */
    private readonly folded: Folded = new Set();
    /** The scene each run left, by run ('key'): being drawn, drawn, or why it could not be. */
    private readonly stages = new Map<
        string,
        { state: 'drawing' } | { state: 'done'; glb: Uint8Array } | { state: 'failed'; error: string }
    >();
    /** The stage on the page, and the scene it is of: kept while the page is drawn again around it. */
    private staged: { glb: Uint8Array; stage: SimulationStage } | undefined;

    constructor(
        private readonly root: HTMLElement,
        private readonly callbacks: SimulationCallbacks,
        private readonly place: RunsPlace = 'analysis',
    ) {
        super({
            kind: 'simulation',
            toolbarClass: 'simulation-toolbar',
            label: 'Simulated by',
            pickerTitle: 'The simulation plugin that runs it',
            pickerClass: 'simulation-plugin',
            runText: place === 'analysis' ? 'Simulate' : 'Run again',
            runTitle:
                place === 'analysis'
                    ? 'Run this scenario afresh, with the plugin named'
                    : 'Run this scenario afresh, and judge it',
            runClass: 'simulation-run',
            saveClass: 'simulation-save',
        });
        root.classList.add('simulation');
        root.classList.add(`simulation-${place}`);
        this.endToolbar();
        if (place === 'qualification') {
            // Held to what it declares: who runs it and what is saved of the
            // run are the Analysis tab's ('.simulation-qualification' puts the
            // label away with them).
            this.picker.element.hidden = true;
            this.saveButton.hidden = true;
        }
        this.toolbar.hidden = true;
        this.main.append(this.toolbar, this.content);
        root.append(this.list.element, this.main);
    }

    /** "Save": the run on screen, from its viewpoint, and at the time its slider was let go at, where it was. */
    protected save(): void {
        const name = this.selected;
        if (name !== undefined) {
            this.callbacks.onSave?.(
                name,
                this.override(name),
                this.viewpoint,
                this.runState(name)?.state === 'done',
                this.times.get(this.runKey(name)),
            );
        }
    }

    protected isRun(scenario: string | undefined): scenario is string {
        return scenario !== undefined && this.scenarios.some((entry) => entry.name === scenario);
    }

    /** The simulation selected, which is the one on screen. */
    public get current(): string | undefined {
        return this.selected;
    }

    /** The folded view that is open under the pictures, if any. */
    public get openDetail(): SimulationDetail | undefined {
        return this.detail;
    }

    /** What the page of the run on screen shows of it, if it shows a run. */
    public get shown(): SimulationShow | undefined {
        const state = this.selected === undefined ? undefined : this.runState(this.selected);
        return state?.state === 'done' && state.run !== undefined ? this.showOf(state.run) : undefined;
    }

    /** Which of its two sub-tabs Qualification shows a run on. */
    public get judged(): JudgedShow {
        return this.judgedShow;
    }

    /** Whether a run's types list the animated glTF it is played in 3D from, and there is a player for it. */
    private playable3d(scenario: string): boolean {
        const reads = this.reads.get(this.key(scenario, this.override(scenario)));
        return (
            this.callbacks.player3d !== undefined &&
            reads instanceof TypeReads &&
            reads.known &&
            reads.entry(MODEL_TYPE) !== undefined
        );
    }

    /** A run's video drawn for this editor ('onVideo'), or why it could not be. */
    public showVideo(
        scenario: string,
        plugin: string | undefined,
        video: SimulationImage | undefined,
        error?: string,
    ): void {
        this.videos.set(
            this.key(scenario, plugin),
            video !== undefined
                ? { state: 'done', video }
                : { state: 'failed', error: error ?? 'PartCAD drew no video of it.' },
        );
        if (scenario === this.selected) {
            this.showSelected();
        }
    }

    /** A run's video asked and taken back before it was drawn: asked again when the video is next chosen. */
    public forgetVideo(scenario: string, plugin: string | undefined): void {
        const key = this.key(scenario, plugin);
        if (this.videos.get(key)?.state !== 'drawing') {
            return;
        }
        this.videos.delete(key);
        if (scenario === this.selected) {
            this.showSelected();
        }
    }

    /** The animated glTF of a run ('onModel'), or why it could not be drawn. */
    public showModel(scenario: string, plugin: string | undefined, glb: Uint8Array | undefined, error?: string): void {
        this.models.set(
            this.key(scenario, plugin),
            glb !== undefined
                ? { state: 'done', glb }
                : { state: 'failed', error: error ?? 'PartCAD drew nothing of it.' },
        );
        if (scenario === this.selected) {
            // The pictures of a run that is not played after all may not have been asked for yet.
            this.drawFrom(scenario);
            this.showSelected();
        }
    }

    /** The scene a run left ('onStage'), or why it could not be drawn. */
    public showStage(scenario: string, plugin: string | undefined, glb: Uint8Array | undefined, error?: string): void {
        this.stages.set(
            this.key(scenario, plugin),
            glb !== undefined
                ? { state: 'done', glb }
                : { state: 'failed', error: error ?? 'PartCAD drew nothing of it.' },
        );
        if (scenario === this.selected) {
            this.showSelected();
        }
    }

    /** The scene a run left, asked and taken back before it was drawn: asked again when 3D is next chosen. */
    public forgetStage(scenario: string, plugin: string | undefined): void {
        const key = this.key(scenario, plugin);
        if (this.stages.get(key)?.state === 'drawing') {
            this.stages.delete(key);
            if (scenario === this.selected) {
                this.showSelected();
            }
        }
    }

    /**
     * What a run's page plays of it: the run in 3D where it can be - and was
     * drawn - else its video, else its two pictures. Not its video while the pictures are drawn
     * from another viewpoint: the video is from where it was recorded.
     */
    private showOf(run: SimulationRun): SimulationShow {
        if (this.place === 'qualification') {
            return 'pictures';
        }
        if (this.selected !== undefined && this.playable3d(this.selected)) {
            const model = this.models.get(this.key(this.selected, this.override(this.selected)));
            if (model?.state !== 'failed') {
                return '3d';
            }
        }
        const playable = run.recording?.content !== undefined && this.callbacks.player !== undefined && !this.redrawn();
        return playable ? 'video' : 'pictures';
    }

    /** Whether what a run's page shows of it has its two pictures in it: themselves, or its video's still. */
    private showsPictures(run: SimulationRun): boolean {
        const show = this.showOf(run);
        return show === 'pictures' || (show === 'video' && run.images === undefined);
    }

    /** Whether the pictures on screen are drawn from a viewpoint the panel set, rather than taken by the run. */
    private redrawn(): boolean {
        return this.viewpoint !== undefined && this.viewpointReading() === true;
    }

    /**
     * What the tab shows, for 'pc ide state': the simulations listed, which one
     * is selected, and how each run went so far -- 'running', 'passed',
     * 'failed', 'error', 'ran' (nothing to check it against), or null for one
     * not run yet.
     */
    public state(): {
        selected: string | null;
        /**
         * What is on screen of the run selected: on Qualification, which of its two sub-tabs is open; on
         * Analysis, '3d', 'video' or 'pictures', or null while there is no run to show.
         */
        shows: JudgedShow | SimulationShow | null;
        /** On Qualification: the criterion singled out. */
        criterion?: string | null;
        simulations: { name: string; plugin: string; verdict: string | null }[];
    } {
        const criterion = this.selected === undefined ? undefined : this.singled.get(this.selected);
        return {
            selected: this.selected ?? null,
            ...(this.place === 'qualification'
                ? { shows: this.judgedShow, criterion: criterion ?? null }
                : { shows: this.shown ?? null }),
            simulations: this.scenarios.map((scenario) => {
                const verdict = verdictOf(this.runState(scenario.name)).state;
                return {
                    name: scenario.name,
                    plugin: this.valueOf(scenario.name),
                    verdict: verdict === 'unrun' ? null : verdict,
                };
            }),
        };
    }

    /** Whether this simulation has been asked for with the plugin it is set to, and its answer is kept or awaited. */
    public has(scenario: string): boolean {
        return this.hasRun(scenario);
    }

    /**
     * Draw the pictures from 'viewpoint' - undefined: from where the scene is
     * rendered from, as the run took them. The run on screen is drawn again
     * from there, once it has run, as 'pc qual sim render' draws it: moving the
     * viewpoint never runs the simulation (10.2). What the panel offers it by
     * is 'viewpointReading'.
     */
    public setViewpoint(viewpoint: Viewpoint | undefined): void {
        this.viewpoint = viewpoint;
        if (this.selected === undefined) {
            return;
        }
        this.drawFrom(this.selected);
        this.showSelected();
    }

    /**
     * Whether the view panel's viewpoint does anything for the simulation on
     * screen: true where its pictures read one ('output.formats': PartCAD draws
     * them from the run's poses), and otherwise the sentence saying which type
     * does not read it - a recording's pictures are picked, from where it was
     * recorded.
     */
    public viewpointReading(): Reading {
        if (this.selected === undefined) {
            return 'Nothing is simulated';
        }
        if (this.place === 'analysis' && this.playable3d(this.selected)) {
            return 'The run is played in 3D: drag it to turn it';
        }
        if (this.place === 'qualification' && this.judgedShow === '3d') {
            return 'The scene is shown in 3D: drag it to turn it';
        }
        const reads = this.reads.get(this.key(this.selected, this.override(this.selected)));
        if (reads === undefined || reads === 'asking') {
            return "Asking PartCAD what this simulation's pictures read";
        }
        if (!reads.known) {
            // A plugin not loaded yet may be one that records its run, whose
            // pictures read no viewpoint (review D3).
            return reads.notKnown('once the simulation has run');
        }
        return reads.reading(PICTURE_TYPE, 'viewport_origin');
    }

    /** What a simulation's file types read, run with 'plugin' ('onReads'). */
    public setReads(scenario: string, plugin: string | undefined, reads: TypeReads): void {
        const key = this.key(scenario, plugin);
        this.reads.set(key, reads);
        if (this.deferred.delete(key)) {
            this.dispatch(scenario, plugin);
        }
        if (scenario === this.selected) {
            this.drawFrom(scenario);
            this.showSelected();
        }
    }

    /** A picture drawn of a run from another viewpoint ('onDraw'), or why it could not be. */
    public showDrawn(
        scenario: string,
        plugin: string | undefined,
        viewpoint: Viewpoint | undefined,
        at: Moment,
        image: SimulationImage | undefined,
        error?: string,
    ): void {
        this.drawn.set(
            this.drawnKey(this.key(scenario, plugin), viewpoint, at),
            image !== undefined
                ? { state: 'done', image }
                : { state: 'failed', error: error ?? 'PartCAD drew nothing of it.' },
        );
        if (scenario !== this.selected) {
            return;
        }
        const state = this.runState(scenario);
        if (state?.state === 'done' && state.run !== undefined && this.shown === 'video' && this.player?.restill) {
            // The still of the video on the page, which goes on being played.
            this.player.restill(this.stillOf(scenario, state.run));
            return;
        }
        this.showSelected();
    }

    /** The still of a run's video: the pictures the run came with, or the two drawn of one watched, once both are. */
    private stillOf(scenario: string, run: SimulationRun): SimulationStill {
        if (run.images !== undefined) {
            return run.images;
        }
        const [before, after] = MOMENTS.map((at) =>
            this.drawn.get(this.drawnKey(this.key(scenario, this.override(scenario)), undefined, at)),
        );
        return before?.state === 'done' && after?.state === 'done' ? { before: before.image, after: after.image } : {};
    }

    /**
     * A picture of a run asked and taken back before it was drawn (review D2):
     * no longer said to be drawing, and asked again once it is the one on
     * screen - a picture left "drawing" was never asked for again.
     */
    public forgetDrawn(
        scenario: string,
        plugin: string | undefined,
        viewpoint: Viewpoint | undefined,
        at: Moment,
    ): void {
        const key = this.drawnKey(this.key(scenario, plugin), viewpoint, at);
        if (this.drawn.get(key)?.state !== 'drawing') {
            return;
        }
        this.drawn.delete(key);
        if (scenario === this.selected) {
            this.drawFrom(scenario);
            this.showSelected();
        }
    }

    /** A run's animated glTF asked and taken back before it was drawn: asked again when 3D is next chosen. */
    public forgetModel(scenario: string, plugin: string | undefined): void {
        const key = this.key(scenario, plugin);
        if (this.models.get(key)?.state !== 'drawing') {
            return;
        }
        this.models.delete(key);
        if (scenario === this.selected) {
            this.showSelected();
        }
    }

    /**
     * A run - or the watch of one - taken back before it was answered (review
     * D2): its row no longer says it is running, and the button runs it again.
     * Nothing of it is kept: it is a run not made.
     */
    public stopped(scenario: string, plugin: string | undefined): void {
        const key = this.key(scenario, plugin);
        if (this.runs.get(key)?.state === 'running') {
            this.watches.delete(key);
            this.deferred.delete(key);
            this.forgetRun(scenario, key);
        }
    }

    /** What a run's types read, asked and taken back before it was answered: asked again where it is still wanted. */
    public forgetReads(scenario: string, plugin: string | undefined): void {
        const key = this.key(scenario, plugin);
        if (this.reads.get(key) !== 'asking') {
            return;
        }
        this.reads.delete(key);
        if (scenario === this.selected || this.deferred.has(key)) {
            this.drawFrom(scenario);
        }
    }

    /** Where a picture drawn of the run 'run' from 'viewpoint' (undefined: the run's own) at 'at' is kept. */
    private drawnKey(run: string, viewpoint: Viewpoint | undefined, at: Moment): string {
        const from = viewpoint === undefined ? '' : `${formatVector(viewpoint.origin)}/${formatVector(viewpoint.up)}`;
        return `${run}\u0000${from}\u0000${at}`;
    }

    /** Ask for the picture of a run at 'at' from 'viewpoint', unless it is drawn, being drawn, or failed. */
    private askDrawn(scenario: string, plugin: string | undefined, viewpoint: Viewpoint | undefined, at: Moment): void {
        const key = this.drawnKey(this.key(scenario, plugin), viewpoint, at);
        if (!this.drawn.has(key) && this.callbacks.onDraw !== undefined) {
            this.drawn.set(key, { state: 'drawing' });
            this.callbacks.onDraw(scenario, plugin, viewpoint, at);
        }
    }

    /**
     * The length of a run in seconds, where it says one: the time its 'after'
     * state is at, which every plugin reports, or its feed's duration.
     */
    private lengthOf(run: SimulationRun): number | undefined {
        const after = run.result?.after as { time?: unknown } | undefined;
        const feed = run.result?.feed as { duration?: unknown } | undefined;
        for (const value of [after?.time, feed?.duration]) {
            if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
                return value;
            }
        }
        return undefined;
    }

    /** Whether the run on screen's pictures read a moment ('--at'): what the time slider is offered by. */
    private readsMoment(scenario: string): boolean {
        const reads = this.reads.get(this.key(scenario, this.override(scenario)));
        return reads instanceof TypeReads && reads.known && reads.reads(PICTURE_TYPE, 'at');
    }

    /**
     * Ask for what the simulation on screen has not got of what it is to show:
     * what its types read, and - once it has run, and where its pictures read a
     * viewpoint - its two pictures drawn from the one the panel says.
     */
    private drawFrom(scenario: string): void {
        const plugin = this.override(scenario);
        const run = this.key(scenario, plugin);
        if (!this.reads.has(run) && this.callbacks.onReads !== undefined) {
            this.reads.set(run, 'asking');
            this.callbacks.onReads(scenario, plugin);
        }
        if (this.runs.get(run)?.state !== 'done') {
            return;
        }
        const viewpoint = this.redrawn() ? this.viewpoint : undefined;
        const state = this.runs.get(run);
        const shownRun = state?.state === 'done' ? state.run : undefined;
        if (viewpoint !== undefined) {
            for (const at of this.place === 'qualification' ? (['after'] as Moment[]) : MOMENTS) {
                this.askDrawn(scenario, plugin, viewpoint, at);
            }
        } else if (this.onDemand.has(run) && shownRun !== undefined && this.showsPictures(shownRun)) {
            // A watched run's pictures, from where it was recorded: drawn when
            // shown - on their own, or as the still of its video - and not with
            // its verdict (review D4).
            for (const at of MOMENTS) {
                this.askDrawn(scenario, plugin, undefined, at);
            }
        }
        const time = this.times.get(run);
        if (time !== undefined) {
            this.askDrawn(scenario, plugin, viewpoint, time);
        }
    }

    /** The quick choices of a simulation's "Simulated by". */
    protected choices(scenario: string): PackageChoice[] {
        return pluginChoices(this.scenarios.find((entry) => entry.name === scenario)?.simulation);
    }

    /** Which run of a simulation this is: the simulation and the plugin it is run with ('runKey'). */
    private key(scenario: string, plugin: string | undefined): string {
        return `${scenario}\u0000${plugin ?? ''}`;
    }

    /**
     * Select this simulation rather than the first when the list next arrives,
     * or - undefined - the first, as opening the tab by hand does.
     *
     * What a show asks for ('pc ide view --qualification-simulation --scenario
     * <name>'), said before the list is asked for and kept until it arrives:
     * every show says, so a request this object could not honour does not
     * linger for the next one. A name the object does not declare selects the
     * first.
     */
    public request(scenario: string | undefined): void {
        this.requested = scenario;
    }

    /** Nothing to list: a different object, or one still being asked about. */
    public setBusy(text: Waiting): void {
        this.scenarios = [];
        this.selected = undefined;
        this.runs.clear();
        this.drawn.clear();
        this.times.clear();
        this.models.clear();
        this.videos.clear();
        this.watches.clear();
        this.deferred.clear();
        this.onDemand.clear();
        this.watching?.live.dispose();
        this.forgetJudged();
        this.reads.clear();
        this.chosen.clear();
        this.clearList();
        this.showMain(waitingLine(text));
    }

    public showError(message: string): void {
        this.setBusy('');
        this.requested = undefined;
        this.showMain(el('p', 'error', message));
    }

    /**
     * What the object declares. The first simulation is selected, as a list
     * opened for the first time always is - or the one a show asked for (see
     * 'request'); the runs of the last object are forgotten.
     */
    public setScenarios(data: SimulationListData): void {
        this.scenarios = data.simulations ?? [];
        this.runs.clear();
        this.drawn.clear();
        this.times.clear();
        this.models.clear();
        this.videos.clear();
        this.watches.clear();
        this.deferred.clear();
        this.onDemand.clear();
        this.watching?.live.dispose();
        this.forgetJudged();
        this.reads.clear();
        this.chosen.clear();
        this.selected = firstSelected(
            this.scenarios.map((scenario) => scenario.name),
            this.requested,
        );
        this.requested = undefined;
        this.list.element.hidden = this.scenarios.length === 0;
        this.drawList();
        if (this.selected === undefined) {
            this.toolbar.hidden = true;
            this.showMain(placeholder("This declares no multibody scenarios: it has no 'multibody:' section."));
            return;
        }
        this.showSelected();
    }

    /**
     * A run's answer: 'pc qual test --simulation --json' for one simulation, run
     * with 'plugin' (undefined: its own).
     */
    public showRun(scenario: string, data: SimulationRunData | undefined, plugin?: string): void {
        const run = data?.simulations?.find((entry) => entry.simulation === scenario) ?? data?.simulations?.[0];
        const key = this.key(scenario, plugin);
        const watch = this.watches.get(key);
        if (run !== undefined && watch?.ended && run.images === undefined) {
            // The verdict after a watch, which came alone (review D4): the video
            // is the one watched - the file the watch answered, or what grew -
            // and the pictures are drawn when they are shown.
            const video = watch.finished ?? (watch.size > 0 ? watch.video.slice(0, watch.size) : undefined);
            if (video !== undefined) {
                // Watched in VP8, which this editor plays (review E1): played as it is
                // - and said to be a preview where it passed frames over (review G3).
                run.recording = { filename: `${scenario}.webm`, extension: 'webm', content: video };
                // Kept past the answer, which lets go of what was drawn of the
                // run before it ('answeredRun'): this is of the run answered.
                // It was let go of, and drawn again (review G3).
                this.watchedVideo = {
                    key,
                    video: {
                        state: 'done',
                        video: run.recording,
                        ...(watch.skipped ? { preview: previewText(watch.skipped, watch.frames) } : {}),
                    },
                };
            }
            this.onDemand.add(key);
        } else {
            this.onDemand.delete(key);
        }
        this.answered(scenario, plugin, { state: 'done', run });
    }

    /** A run that PartCAD could not even start: the request failed rather than the simulation. */
    public showRunError(scenario: string, error: string, plugin?: string): void {
        this.answered(scenario, plugin, { state: 'failed', error });
    }

    private answered(scenario: string, plugin: string | undefined, state: RunState): void {
        this.answer(scenario, this.key(scenario, plugin), state);
    }

    /** An answer replaces what was drawn of the run before it. */
    protected answeredRun(_scenario: string, run: string): void {
        // What its types read, asked before the run had loaded its plugin, is
        // asked again now that it has (review D3).
        const reads = this.reads.get(run);
        if (reads instanceof TypeReads && !reads.known) {
            this.reads.delete(run);
        }
        // Drawn from another viewpoint again, of this run rather than the last.
        for (const key of [...this.drawn.keys()].filter((drawn) => drawn.startsWith(`${run}\u0000`))) {
            this.drawn.delete(key);
        }
        // And played in 3D again, and as a video, of this run - but for the
        // video just watched, which is of it.
        this.models.delete(run);
        this.stages.delete(run);
        this.videos.delete(run);
        if (this.watchedVideo?.key === run) {
            this.videos.set(run, this.watchedVideo.video);
        }
        this.watchedVideo = undefined;
    }

    /** The run on screen drawn from the view panel's viewpoint, once it has run (see 'drawFrom'). */
    protected follow(scenario: string): void {
        this.drawFrom(scenario);
    }

    /** A run afresh is watched afresh. */
    protected beforeRun(_scenario: string, key: string): void {
        this.watches.delete(key);
        this.onDemand.delete(key);
    }

    protected ask(scenario: string): void {
        const plugin = this.override(scenario);
        const key = this.key(scenario, plugin);
        const reads = this.reads.get(key);
        if (!(reads instanceof TypeReads) && this.callbacks.onReads !== undefined) {
            // Whether it can be watched is what its types say: asked first.
            this.deferred.add(key);
            this.drawFrom(scenario);
            return;
        }
        this.dispatch(scenario, plugin);
    }

    /** Ask for a run: watched as it happens where it can be, and otherwise run and answered when it is over. */
    private dispatch(scenario: string, plugin: string | undefined): void {
        const key = this.key(scenario, plugin);
        if (this.runs.get(key)?.state !== 'running') {
            return;
        }
        if (this.watchable(key) && this.callbacks.onWatch !== undefined) {
            this.watches.set(key, {
                started: false,
                frames: 0,
                time: undefined,
                length: undefined,
                video: new Uint8Array(0),
                size: 0,
                pieces: 0,
                ended: false,
                error: null,
            });
            if (scenario === this.selected) {
                this.showSelected();
            }
            this.callbacks.onWatch(scenario, plugin);
            return;
        }
        this.callbacks.onRun(scenario, plugin);
    }

    /**
     * Whether a run can be watched as it happens: its plugin hands over its
     * poses - its types list the animated glTF made of them - and PartCAD draws
     * its video as they land.
     */
    private watchable(key: string): boolean {
        const reads = this.reads.get(key);
        if (reads instanceof TypeReads && !reads.known) {
            // Its plugin not loaded yet: asked for the watch all the same, and
            // the daemon - which knows what the plugin is once it has loaded it
            // - draws it as it lands where it feeds, and as it was recorded
            // where it does not (review D3). The first run of a session is
            // watched like any other.
            return true;
        }
        return (
            reads instanceof TypeReads && reads.entry(MODEL_TYPE) !== undefined && reads.entry(WATCH_TYPE) !== undefined
        );
    }

    /** What a run being watched says as it goes ('onWatch'): told in place, on the page that shows it. */
    public feed(event: FeedEvent): void {
        const key = [...this.watches.keys()].find((watched) => watched.startsWith(`${event.simulation}\u0000`));
        const watch = key === undefined ? undefined : this.watches.get(key);
        if (key === undefined || watch === undefined || watch.ended) {
            return;
        }
        if (event.kind === 'feed_start') {
            watch.started = true;
            const duration = event.manifest?.duration;
            watch.length =
                typeof duration === 'number' && Number.isFinite(duration) && duration > 0 ? duration : undefined;
        } else if (event.kind === 'feed_frame') {
            watch.started = true;
            watch.frames = Math.max(watch.frames, event.index + 1);
            watch.time = event.time;
        } else if (event.kind === 'feed_video') {
            const end = event.offset + event.data.length;
            if (event.offset < watch.size) {
                watch.settling = true;
            }
            if (end > watch.video.length) {
                const grown = new Uint8Array(Math.max(end, watch.video.length * 2));
                grown.set(watch.video.subarray(0, watch.size));
                watch.video = grown;
            }
            watch.video.set(event.data, event.offset);
            watch.pieces += 1;
            watch.size = Math.max(watch.size, end);
        } else {
            watch.ended = true;
            watch.error = event.error ?? null;
            if (typeof event.frames === 'number') {
                watch.frames = event.frames;
            }
            if (typeof event.video_size === 'number') {
                watch.size = Math.min(watch.size, event.video_size);
            }
            if (typeof event.skipped === 'number' && event.skipped > 0) {
                watch.skipped = event.skipped;
            }
        }
        if (this.watching?.key === key) {
            this.tellWatch(watch, event.kind === 'feed_end');
        }
    }

    /**
     * The watch of a run is over ('onWatch'): its video drawn whole, or why it
     * could not be. A run that could not be drawn is said as a run that failed;
     * one that was is asked for its verdict, which the cache answers.
     */
    public watched(scenario: string, plugin: string | undefined, error?: string, video?: Uint8Array): void {
        const key = this.key(scenario, plugin);
        const watch = this.watches.get(key);
        if (watch === undefined || this.runs.get(key)?.state !== 'running') {
            return;
        }
        watch.ended = true;
        if (error !== undefined) {
            this.answered(scenario, plugin, { state: 'failed', error });
            return;
        }
        // The video as the watch answered it, whole: what is played from now on.
        watch.finished = video;
        if (this.watching?.key === key) {
            this.tellWatch(watch, true);
        }
        this.callbacks.onRun(scenario, plugin, true);
    }

    /**
     * The page's view of a run being watched: what it says of how far the run
     * has got, and the video so far - and the handle 'feed' tells it through,
     * once it is on the page ('showMain').
     */
    private watchView(key: string, watch: Watch): { element: HTMLElement; view: WatchView } {
        const element = el('div', 'simulation-watch');
        const line = el('p', 'simulation-watch-line', '');
        const video = el('video', 'simulation-watch-video') as HTMLVideoElement;
        video.muted = true;
        video.autoplay = true;
        video.controls = true;
        video.hidden = true;
        element.append(line, video);
        const view = { key, line, video, live: new LiveVideo(video, WATCH_REFRESH_MS) };
        this.tellWatch(watch, true, view);
        return { element, view };
    }

    /** Say how far a run being watched has got, and show the video grown since - at most once a second, unless 'now'. */
    private tellWatch(watch: Watch, now: boolean, view: WatchView | undefined = this.watching): void {
        if (view === undefined) {
            return;
        }
        view.line.textContent = watchText(watch);
        if (watch.size > 0) {
            // What has been drawn so far: a stream PartCAD's live encoder writes
            // so that what has arrived plays (4.3), fed as it grows.
            view.live.show(watch.video, watch.size, watch.pieces, now, watch.settling === true, watch.ended);
            view.video.hidden = false;
        }
    }

    protected rows(): ScenarioRow[] {
        return this.scenarios.map((scenario) => ({
            name: scenario.name,
            desc: scenario.desc,
            verdict: verdictOf(this.runState(scenario.name)),
        }));
    }

    protected showSelected(): void {
        const scenario = this.scenarios.find((entry) => entry.name === this.selected);
        if (scenario === undefined) {
            return;
        }
        const page = el('div', 'simulation-page');
        this.drawToolbar(scenario);

        // What the run shows, between the toolbar and the folded views: it is
        // what gives up room when one of them is opened.
        const body = el('div', 'simulation-body');
        let player: SimulationPlayer | undefined;
        let staged: SimulationStage | undefined;
        /** The pictures of this page, which the page drawn before it lets go of its own for. */
        const views: ImageView[] = [];
        if (scenario.desc?.trim()) {
            body.appendChild(el('p', 'simulation-desc', scenario.desc.trim()));
        }
        const state = this.runState(scenario.name);
        // Where the pictures are from, for the view panel: the viewpoint it set,
        // or where the run said it took them from.
        const viewport = state?.state === 'done' ? state.run?.viewport : undefined;
        this.callbacks.onShown?.(
            this.viewpoint ??
                (viewport
                    ? { origin: [...viewport.viewport_origin], up: [...viewport.viewport_up], target: [0, 0, 0] }
                    : undefined),
        );
        const runKey = this.key(scenario.name, this.override(scenario.name));
        const watch = this.watches.get(runKey);
        let watching: WatchView | undefined;
        if (state?.state === 'running' && watch !== undefined) {
            const shownWatch = this.watchView(runKey, watch);
            watching = shownWatch.view;
            body.appendChild(shownWatch.element);
        } else if (state === undefined && this.wasStopped(scenario.name)) {
            body.appendChild(placeholder(this.stoppedText));
        } else if (state === undefined || state.state === 'running') {
            body.appendChild(working(RUNNING));
        } else if (state.state === 'failed') {
            body.appendChild(el('p', 'error', state.error));
        } else if (state.run === undefined) {
            body.appendChild(el('p', 'error', 'PartCAD ran nothing for this simulation.'));
        } else {
            if (state.run.error) {
                body.appendChild(el('p', 'error', state.run.error));
            }
            const run = state.run;
            const show = this.showOf(run);
            const recording = run.recording;
            const model = this.models.get(runKey);
            if (this.place === 'analysis' && model?.state === 'failed') {
                // Why it is not played in 3D, over what is shown instead.
                body.appendChild(el('p', 'error', model.error));
            }
            if (this.place === 'qualification') {
                staged = this.judge(body, scenario, run, views);
            } else if (show === '3d') {
                if (model === undefined || model.state === 'drawing') {
                    if (model === undefined) {
                        this.models.set(runKey, { state: 'drawing' });
                        this.callbacks.onModel?.(scenario.name, this.override(scenario.name));
                    }
                    body.appendChild(working('Drawing the run in 3D…'));
                } else if (model.state === 'done' && this.callbacks.player3d !== undefined) {
                    player = this.callbacks.player3d(model.glb);
                    body.appendChild(player.element);
                }
            } else if (show === 'video' && recording?.content && this.callbacks.player !== undefined) {
                // The video this editor plays (review E1): the one watched, or
                // the run's drawn for it - never a plugin's recording as it came.
                const video =
                    this.callbacks.onVideo === undefined
                        ? { state: 'done' as const, video: recording }
                        : this.videos.get(runKey);
                if (video === undefined || video.state === 'drawing') {
                    if (video === undefined) {
                        this.videos.set(runKey, { state: 'drawing' });
                        this.callbacks.onVideo?.(scenario.name, this.override(scenario.name));
                    }
                    body.appendChild(working('Drawing its video in a format this editor plays…'));
                } else if (video.state === 'failed') {
                    body.appendChild(el('p', 'error', video.error));
                    body.appendChild(this.pictures(scenario.name, run, views));
                } else {
                    if (video.preview !== undefined) {
                        body.appendChild(el('p', 'simulation-note simulation-preview', video.preview));
                    }
                    player = this.callbacks.player(video.video, this.stillOf(scenario.name, run));
                    body.appendChild(player.element);
                }
            } else {
                if (this.redrawn() && recording?.content) {
                    // The video is of the run from where it was asked from.
                    body.appendChild(
                        el(
                            'p',
                            'simulation-note',
                            'These pictures are drawn from the viewpoint chosen; the video is from where the ' +
                                'scene is rendered from - "Reset" the view to play it.',
                        ),
                    );
                }
                body.appendChild(this.pictures(scenario.name, run, views));
            }
        }
        page.appendChild(body);

        this.details = undefined;
        if (this.place === 'analysis') {
            this.details = el('div', 'simulation-details');
            this.drawDetails(scenario);
            page.appendChild(this.details);
        }
        this.showMain(page, views, watching, staged);
        this.player = player;
    }

    // ---- Qualification: what the criteria came to, and what they decided by ------

    /** Everything kept of the runs of the last object that only judging them shows. */
    private forgetJudged(): void {
        this.stages.clear();
        this.singled.clear();
        this.folded.clear();
    }

    /**
     * A run judged, into 'body': the two sub-tabs, the criteria, and - in 2D -
     * the picture after and the state it ended in, a line a row; or - in 3D -
     * the scene as it left it. The stage of the second, for the page to keep.
     */
    private judge(
        body: HTMLElement,
        scenario: SimulationScenario,
        run: SimulationRun,
        views: ImageView[],
    ): SimulationStage | undefined {
        const after = run.result?.after;
        const criteria = criteriaOf(run);
        const bodies = posedBodies(after);
        const noBodies = run.error
            ? 'The scenario did not run, so there is nothing to show where it left it'
            : 'The state this engine reported says where no body is';
        const show = bodies.length > 0 ? this.judgedShow : '2d';
        body.appendChild(this.judgedTabs(show, bodies.length > 0 ? undefined : noBodies));

        const name = this.singled.get(scenario.name);
        const chosen = criteria.find((criterion) => criterion.name === name);
        const list =
            criteria.length === 0
                ? placeholder(
                      "This scenario states no criteria: it has no 'validation:', so it runs and reports, and passes nothing.",
                  )
                : criteriaRows(criteria, chosen?.name, (picked) => {
                      if (picked === undefined) {
                          this.singled.delete(scenario.name);
                      } else {
                          this.singled.set(scenario.name, picked);
                      }
                      this.showSelected();
                  });

        if (show === '3d') {
            body.appendChild(list);
            return this.stageOf(body, scenario, chosen === undefined ? criteria : [chosen], bodies, after);
        }
        body.appendChild(this.afterPicture(scenario.name, run, views));
        body.appendChild(list);
        if (after === undefined || after === null) {
            body.appendChild(placeholder(run.error ? 'There is no state to show.' : "The engine reported no 'after'."));
        } else {
            body.appendChild(
                stateRows(after, 'after', criteria, {
                    chosen,
                    toggled: this.folded,
                    onToggle: (path) => {
                        if (!this.folded.delete(path)) {
                            this.folded.add(path);
                        }
                        this.showSelected();
                    },
                }),
            );
        }
        return undefined;
    }

    /** The strip of the two sub-tabs; 3D disabled, saying why, where 'no3d' does. */
    private judgedTabs(current: JudgedShow, no3d: string | undefined): HTMLElement {
        const strip = el('div', 'tabs sub-tabs simulation-judged-tabs');
        strip.setAttribute('role', 'tablist');
        for (const show of JUDGED_SHOWS) {
            const on = show.id === current;
            const tab = el('button', `tab${on ? ' current' : ''}`, show.label);
            tab.type = 'button';
            tab.dataset.show = show.id;
            tab.setAttribute('role', 'tab');
            tab.setAttribute('aria-selected', String(on));
            const refused = show.id === '3d' ? no3d : undefined;
            tab.disabled = refused !== undefined;
            tab.title = refused ?? show.title;
            tab.addEventListener('click', () => {
                if (!on && refused === undefined) {
                    this.judgedShow = show.id;
                    this.showSelected();
                }
            });
            strip.appendChild(tab);
        }
        return strip;
    }

    /** The picture when the run was over: the run's own, or drawn from the panel's viewpoint where it set one. */
    private afterPicture(scenario: string, run: SimulationRun, views: ImageView[]): HTMLElement {
        const row = el('div', 'simulation-pictures simulation-after');
        const viewpoint = this.redrawn() ? this.viewpoint : undefined;
        if (viewpoint !== undefined) {
            const drawn = this.drawn.get(
                this.drawnKey(this.key(scenario, this.override(scenario)), viewpoint, 'after'),
            );
            row.appendChild(
                drawn?.state === 'done'
                    ? figure(drawn.image, 'After', views)
                    : figure(undefined, 'After', views, drawn?.state === 'failed' ? drawn.error : DRAWING),
            );
        } else {
            row.appendChild(
                run.images?.after === undefined
                    ? placeholder(
                          run.error ? 'There is no picture: it did not run.' : 'The engine took no picture of it.',
                      )
                    : figure(run.images.after, 'After', views),
            );
        }
        return row;
    }

    /** The scene a run left on its stage, its bodies coloured by 'criteria', into 'body': asked for if it is not there. */
    private stageOf(
        body: HTMLElement,
        scenario: SimulationScenario,
        criteria: CriterionData[],
        bodies: string[],
        after: unknown,
    ): SimulationStage | undefined {
        const key = this.key(scenario.name, this.override(scenario.name));
        const model = this.stages.get(key);
        if (model === undefined || model.state === 'drawing') {
            if (model === undefined) {
                this.stages.set(key, { state: 'drawing' });
                this.callbacks.onStage?.(scenario.name, this.override(scenario.name));
            }
            body.appendChild(working('Drawing the scene as the run left it…'));
            return undefined;
        }
        if (model.state === 'failed') {
            body.appendChild(el('p', 'error', model.error));
            return undefined;
        }
        const judged = judgeBodies(criteria, bodies, jointEnds(after));
        if (this.staged?.glb === model.glb) {
            // The one on the page: coloured again, looked at from where it was.
            this.staged.stage.tint(judged);
        } else {
            const stage = this.callbacks.stage?.(model.glb, judged);
            if (stage === undefined) {
                return undefined;
            }
            this.staged?.stage.dispose();
            this.staged = { glb: model.glb, stage };
        }
        const endless = endlessJoints(criteria, jointEnds(after));
        if (endless.length > 0) {
            const [which, they] = endless.length === 1 ? ['the joint', 'it is'] : ['the joints', 'each is'];
            body.appendChild(
                el(
                    'p',
                    'simulation-note',
                    `No body is coloured for ${which} ${endless.join(', ')}: nothing this engine reports says which bodies ` +
                        `${they} between. 2D shows what was read.`,
                ),
            );
        }
        body.appendChild(this.staged.stage.element);
        return this.staged.stage;
    }

    /**
     * The folded views: a strip of their titles, and under it the one that is
     * open. A title opens its view, and closes it again when it is the one
     * open; the open one says so with the same ▾ the Build list's open rows
     * have. Redrawn on its own, so that opening one does not reload the
     * pictures.
     */
    private drawDetails(scenario: SimulationScenario): void {
        const details = this.details;
        if (details === undefined) {
            return;
        }
        empty(details);
        const strip = el('div', 'tabs sub-tabs simulation-detail-tabs');
        strip.setAttribute('role', 'tablist');
        for (const detail of DETAILS) {
            const open = detail.id === this.detail;
            const title = el('button', `tab simulation-detail-tab${open ? ' current' : ''}`, detail.label);
            title.type = 'button';
            title.dataset.detail = detail.id;
            title.setAttribute('role', 'tab');
            title.setAttribute('aria-selected', String(open));
            title.setAttribute('aria-expanded', String(open));
            title.title = open ? `Fold ${detail.label} away` : `Show ${detail.label}`;
            if (open) {
                const chevron = el('span', 'simulation-detail-chevron', '▾');
                chevron.setAttribute('aria-hidden', 'true');
                title.appendChild(chevron);
            }
            title.addEventListener('click', () => {
                this.detail = open ? undefined : detail.id;
                this.drawDetails(scenario);
            });
            strip.appendChild(title);
        }
        details.appendChild(strip);
        if (this.detail !== undefined) {
            const view = el('div', 'simulation-detail');
            view.setAttribute('role', 'tabpanel');
            view.dataset.detail = this.detail;
            view.appendChild(this.detailContent(scenario, this.detail));
            details.appendChild(view);
        }
    }

    /** What one folded view holds, for the simulation on screen. */
    private detailContent(scenario: SimulationScenario, detail: SimulationDetail): HTMLElement {
        const state = this.runState(scenario.name);
        if (state === undefined || state.state === 'running') {
            // Said as the run itself says it.
            return working(RUNNING);
        }
        if (state.state === 'failed' || state.run === undefined || state.run.error) {
            return placeholder(`Nothing to show: the simulation did not run, so there is no '${detail}'.`);
        }
        const value = state.run.result?.[detail];
        if (value === undefined || value === null) {
            return placeholder(`The simulation plugin reported no '${detail}'.`);
        }
        return el('pre', 'simulation-code', prettyJson(value));
    }

    /**
     * The toolbar, for a simulation: which plugin runs it, the button that runs
     * it afresh, and Save. Choosing a plugin runs the simulation with it --
     * unless it already has, for this object.
     */
    private drawToolbar(scenario: SimulationScenario): void {
        this.drawActions(scenario.name, {
            save: 'Save to ...: this run, as a file type and to a place of your choosing',
            nothingYet: 'Nothing to save yet: simulate it first',
        });
        this.picker.disabled = false;
    }

    /**
     * The two pictures, before on the left and after on the right, with an arrow
     * between them; each zooms and moves on its own. A picture the run has not
     * got is said to be missing in its place, so the two never swap sides.
     */
    private pictures(scenario: string, run: SimulationRun, views: ImageView[]): HTMLElement {
        const pictures = this.picturesRow(scenario, run, views);
        const length = this.lengthOf(run);
        if (length === undefined || !this.readsMoment(scenario) || pictures.dataset.empty === 'true') {
            return pictures;
        }
        const column = el('div', 'simulation-timed');
        column.append(pictures, this.timeSlider(scenario, length));
        return column;
    }

    /**
     * The time slider under a run's pictures, over its length: let go, it asks
     * for the frame at that time, which is shown between the two pictures.
     * Dragging it says the time and asks nothing: a frame is a round trip.
     */
    private timeSlider(scenario: string, length: number): HTMLElement {
        const run = this.key(scenario, this.override(scenario));
        const row = el('label', 'simulation-time');
        const slider = el('input', 'simulation-time-slider');
        slider.type = 'range';
        slider.min = '0';
        slider.max = String(length);
        slider.step = String(length / TIME_STEPS);
        const chosen = this.times.get(run);
        slider.value = String(chosen ?? 0);
        slider.title = 'The frame at a time: let go to draw it';
        const said = el('span', 'simulation-time-value', timeText(chosen, length));
        slider.addEventListener('input', () => {
            said.textContent = timeText(Number(slider.value), length);
        });
        slider.addEventListener('change', () => {
            const time = Math.min(length, Math.max(0, Number(slider.value)));
            this.times.set(run, time);
            this.drawFrom(scenario);
            this.showSelected();
        });
        row.append(el('span', 'simulation-time-label', 'Time'), slider, said);
        return row;
    }

    /** The pictures, before and after - drawn from the panel's viewpoint where it set one - and the frame at the slider's time between them. */
    private picturesRow(scenario: string, run: SimulationRun, views: ImageView[]): HTMLElement {
        const row = el('div', 'simulation-pictures');
        const key = this.key(scenario, this.override(scenario));
        const viewpoint = this.redrawn() ? this.viewpoint : undefined;
        const time = this.times.get(key);
        /** A picture this tab asked to be drawn, as it stands. */
        const drawnFigure = (at: Moment) => {
            const drawn = this.drawn.get(this.drawnKey(key, viewpoint, at));
            return drawn?.state === 'done'
                ? figure(drawn.image, caption(at), views)
                : figure(undefined, caption(at), views, drawn?.state === 'failed' ? drawn.error : DRAWING);
        };
        if (viewpoint !== undefined || (this.onDemand.has(key) && run.images === undefined)) {
            // Drawn from the panel's viewpoint - or, for a run watched, from
            // where it was recorded - each as it arrives.
            row.appendChild(drawnFigure('before'));
            if (time !== undefined) {
                row.append(arrowBetween(), drawnFigure(time));
            }
            row.append(arrowBetween(), drawnFigure('after'));
            return row;
        }
        const before = run.images?.before;
        const after = run.images?.after;
        if (before === undefined && after === undefined) {
            row.dataset.empty = 'true';
            row.appendChild(
                placeholder(
                    run.error
                        ? 'There are no pictures: the simulation did not run.'
                        : 'The simulation plugin took no pictures of the scene. A newer version of it may.',
                ),
            );
            return row;
        }
        row.appendChild(figure(before, 'Before', views));
        if (time !== undefined) {
            row.append(arrowBetween(), drawnFigure(time));
        }
        row.appendChild(arrowBetween());
        row.appendChild(figure(after, 'After', views));
        return row;
    }

    /**
     * Put this on the page in place of whatever was there, a player and the
     * pictures included; 'views' are the pictures of what is put there, and
     * 'watching' its view of a run being watched, and 'staged' the stage on it,
     * which is kept where it is the one that was there.
     */
    private showMain(
        content: HTMLElement,
        views: ImageView[] = [],
        watching?: WatchView,
        staged?: SimulationStage,
    ): void {
        this.stopPlayer();
        if (this.staged !== undefined && this.staged.stage !== staged) {
            this.staged.stage.dispose();
            this.staged = undefined;
        }
        if (this.watching !== watching) {
            this.watching?.live.dispose();
        }
        this.watching = watching;
        this.views.forEach((view) => view.dispose());
        this.views = views;
        empty(this.content);
        this.content.appendChild(content);
    }

    /** Stop the player on screen, if there is one: its video, its file, and its full screen. */
    private stopPlayer(): void {
        this.player?.dispose();
        this.player = undefined;
    }
}

/**
 * The criteria a run was judged by. Of a PartCAD that judged a 'validation:'
 * whole, the one it states: whether it held is known, and not what it read.
 */
function criteriaOf(run: SimulationRun): CriterionData[] {
    if (run.verdict !== undefined && run.verdict !== null) {
        return run.verdict.criteria ?? [];
    }
    return run.validation && run.passed !== null
        ? [{ name: '1', expression: run.validation, holds: run.passed, reads: [] }]
        : [];
}

/** How long a line an array of plain values may be put on, at most. */
const INLINE_ARRAY_WIDTH = 100;

/**
 * A value as indented JSON, with every short array of plain values on one line.
 *
 * What a simulator reports is mostly vectors -- a position, a quaternion, a
 * gravity -- and JSON's own indentation puts each of their numbers on a line of
 * its own, so one body takes fifteen lines and a stack of two takes a page. An
 * array holding no object and no array is put back on one line while that line
 * stays short. Only the whitespace between values is touched: JSON writes a
 * newline inside a string as '\n', so there is no line break in one to remove.
 */
export function prettyJson(value: unknown): string {
    return JSON.stringify(value, null, 2).replace(/\[\n([^[\]{}]*?)\n\s*\]/g, (whole, inside: string) => {
        const line = `[${inside.trim().replace(/\n\s*/g, ' ')}]`;
        return line.length <= INLINE_ARRAY_WIDTH ? line : whole;
    });
}

/** What the page says of a run being watched: how far it has got, or that it is starting. */
function watchText(watch: Watch): string {
    if (watch.ended) {
        const preview = watch.skipped ? ` ${previewText(watch.skipped, watch.frames)}` : '';
        return watch.error
            ? `The run stopped: ${watch.error}. The video plays what ran.${preview}`
            : `The run is over: ${watch.frames} frames. Judging it…${preview}`;
    }
    if (!watch.started || watch.time === undefined) {
        return RUNNING;
    }
    const of = watch.length !== undefined ? ` of ${seconds(watch.length)}` : '';
    return `Running: ${seconds(watch.time)}${of}, frame ${watch.frames}. The video plays what has been drawn so far.`;
}

/**
 * What a watch that passed frames over says of its video (review G3 of the D
 * re-check): a preview, which "Save to ..." does not save - it draws the whole
 * video, once.
 */
export function previewText(skipped: number, frames: number): string {
    const of = frames > 0 ? ` of ${frames}` : '';
    return (
        `Preview: drawing fell behind the run, so ${skipped}${of} frames were passed over, the picture before ` +
        'them held. "Save to ..." draws the whole video.'
    );
}

/** What a picture being drawn says in its place. */
const DRAWING = 'Drawing it…';

/** What a picture of a moment is captioned. */
function caption(at: Moment): string {
    return at === 'before' ? 'Before' : at === 'after' ? 'After' : `At ${seconds(at)}`;
}

/** A time in seconds as the tab writes one: to the millisecond, no more. */
function seconds(time: number): string {
    return `${Number(time.toFixed(3))} s`;
}

/** The widest a watch is drawn, and the narrowest: the video types' own HD size, and a size its words still read at. */
export const WATCH_WIDEST = 1280;
export const WATCH_NARROWEST = 320;

/**
 * The size a watch is asked to be drawn at, 'WxH', for a pane 'paneWidth' CSS
 * pixels wide: as wide as the pane, sixteen by nine, even each way, and between
 * 'WATCH_NARROWEST' and 'WATCH_WIDEST' (review H5 of the G re-check - a watch
 * asked for 1280 by 720 whatever the pane, which the renderer draws at under
 * seven frames a second on four cores).
 */
export function watchSize(paneWidth: number): string {
    const wide = Number.isFinite(paneWidth) && paneWidth > 0 ? paneWidth : 640;
    const width = Math.min(WATCH_WIDEST, Math.max(WATCH_NARROWEST, Math.floor(wide / 2) * 2));
    const height = Math.round((width * 9) / 16 / 2) * 2;
    return `${width}x${height}`;
}

/**
 * Frames a second a watch drawn at 'width' by 'height' is asked for: no more
 * than the renderer keeps up with there (review H5). Measured with four
 * painting threads, a frame takes 26 ms and 131 ms a million pixels more -
 * 6.8 a second at 1280x720, 10.3 at 960x540, 17.7 at 640x360 - and four fifths
 * of that is asked, so that a frame that takes longer is not one behind. Never
 * more than a feed hands over, 25.
 */
export function watchRate(width: number, height: number): number {
    const megapixels = (Math.max(1, width) * Math.max(1, height)) / 1e6;
    const seconds = 0.026 + 0.131 * megapixels;
    return Math.max(4, Math.min(25, Math.floor(0.8 / seconds)));
}

/**
 * Where a run of 'length' seconds is when a clock that loops it reads 'time':
 * the run's own time, so that its end is its end - "10 s of 10 s" with the
 * slider there, never "0 s of 10 s" (review G10) - and the start again only once
 * the clock has gone past it.
 */
export function runTime(time: number, length: number): number {
    if (!(length > 0) || !(time > 0)) {
        return 0;
    }
    return time <= length ? time : time % length;
}

/**
 * The time to pose a run of 'length' seconds at, for 'time' on its slider: an
 * action that loops shows its first pose at its length, so the end is posed a
 * hair before it - the last pose, not the first again (review G10).
 */
export function posedTime(time: number, length: number): number {
    if (!(length > 0)) {
        return 0;
    }
    const clamped = Math.min(length, Math.max(0, time));
    return clamped < length ? clamped : length * (1 - POSED_BEFORE_THE_END);
}

/** How far before its end the end of a looped run is posed, as a share of its length ('posedTime'). */
const POSED_BEFORE_THE_END = 1e-6;

/** What the time slider says beside it: the time chosen, of the run's length. */
function timeText(time: number | undefined, length: number): string {
    return time === undefined ? `of ${seconds(length)}` : `${seconds(time)} of ${seconds(length)}`;
}

/** The arrow from the picture before to the one after. */
function arrowBetween(): HTMLElement {
    const arrow = el('div', 'simulation-arrow', '→');
    arrow.setAttribute('aria-hidden', 'true');
    return arrow;
}

/**
 * One picture and what it is of, zoomed and moved as the 2D tabs' are
 * ('ImageView'), added to 'views'; or, with no picture, 'missing': that it is
 * being drawn, why it could not be, or that there is none.
 */
function figure(
    image: SimulationImage | undefined,
    caption: string,
    views: ImageView[],
    missing?: string,
): HTMLElement {
    const figure = el('figure', 'simulation-figure');
    if (image === undefined) {
        figure.appendChild(
            missing === DRAWING
                ? working(DRAWING)
                : missing !== undefined
                  ? el('p', 'error', missing)
                  : placeholder('No picture.'),
        );
    } else {
        const host = el('div', 'simulation-image');
        const view = new ImageView(host);
        view.show(image.content, mimeType(image.extension), `The scene ${caption.toLowerCase()} the simulation`);
        views.push(view);
        figure.appendChild(host);
    }
    figure.appendChild(el('figcaption', undefined, caption));
    return figure;
}

/** A picture's media type, by its extension: a PNG unless it says otherwise. */
function mimeType(extension: string): string {
    return IMAGE_TYPES[(extension || '').toLowerCase()] ?? 'image/png';
}

/** How a run is marked in the list: the symbol, and what it means. */
function verdictOf(state: RunState | undefined): Verdict {
    if (state === undefined) {
        return { state: 'unrun', mark: '', label: 'Not run yet' };
    }
    if (state.state === 'running') {
        return { state: 'running', mark: '…', label: 'Running' };
    }
    if (state.state === 'failed' || state.run === undefined || state.run.error) {
        return { state: 'error', mark: '!', label: 'Could not run' };
    }
    if (state.run.passed === true) {
        return { state: 'passed', mark: '✓', label: 'Passed' };
    }
    if (state.run.passed === false) {
        return { state: 'failed', mark: '✗', label: 'Failed' };
    }
    // Ran, and nothing said what it was supposed to do.
    return { state: 'ran', mark: '•', label: 'Ran, with nothing to check it against' };
}
