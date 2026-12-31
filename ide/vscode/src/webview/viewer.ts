//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Digital Thread panel, inside the webview.
//
// Geometry is only the first of what the panel has to say about what is on
// screen. An assembly also has a bill of materials and a set of assembly
// instructions, and anything that can be bought has suppliers and prices, so the
// panel is a strip of tabs over one object rather than a canvas:
//
//     (Requirements)  |  Design                 |  Analysis             |  Manufacturing                                                    |  Qualification                                                 |  Operations
//                           3D | 2D | Draft | CMF     FEA | CFD | Multibody | Warpage     Build vs Buy | Build | Buy | Bill of Materials | Assembly    Basic | Topology | Multibody | Other | Process Emulation    Revisions | Dependencies | Used By | Impact
//
// Four groups, each a strip of its own. Design is the object itself: turned in
// 3D, rendered to a picture, drawn as a dimensioned drawing, and what each of
// its items is in - its colour, material and finish (CMF). Analysis is what
// engineering analysis says about it - a tab per discipline, FEA and CFD with a
// strip of studies each, listing the scenarios the object declares for it, run
// (see 'analysis.ts' and 'simulation.ts'), or, for a printed part's warpage, its
// faces and edges against their tolerance ('warpage.ts') - and
// Manufacturing what making it takes -
// which of its parts are made and which are ordered, how to make them, what it
// is made of, where to buy it, how it goes together. Qualification is whether it
// is what it claims to be and does what it is supposed to, a tab per subtype of
// qualification test: Basic, first, and Topology are every test of theirs 'pc
// qual test' runs on it, with how each came out and what each is - a topology
// finding with the place on the object it is about, shown singled out in 3D -
// (see 'test.ts'); Multibody is the scenarios it declares under 'multibody:',
// run, with a picture of the scene before and after; Other is the tests plugins
// supply that it declares, with what each tool reported; and Process Emulation
// holds nothing yet and is always disabled. Qualification is always enabled,
// since every object has tests. Operations is what has become of the object
// since it was written, four questions the daemon answers ('ops.*', see
// 'operations.ts'): Revisions, the commits that changed it and what is not
// committed yet, each compared side by side, with Stage all and a New revision
// (see 'revisions.ts'); Dependencies, what it uses, which for a package is also
// where a dependency is declared, removed or updated (see 'dependencies.ts');
// Used By, what among the loaded packages uses it (see 'usedBy.ts'); and
// Impact, what a change to it reaches (see 'impact.ts'). A software object has
// only the first and the third: it names nothing of its own.
//
// Not every kind of object has every group. An interface is ports rather than
// a shape: Design, with its 3D view alone - so no strip under it - and
// Operations. A sketch is flat: Requirements when it declares any, Design with
// 2D and Draft (a drawing of its one plane, not the three planes and the
// perspective of a solid), and Operations. A package is not an object at all:
// Requirements - its own, said of every part it declares - and Operations.
//
// Requirements comes before all of them, for every object that can declare a
// 'requirements:' section - a part, an assembly, a scene, a sketch - and is
// always enabled for one: it is what the object was asked to be, which is read
// before what it is, and an object that declares nothing yet is where the first
// requirement is added. It is 'secondary', so a show still opens on Design: it
// is opened by a click, and kept from one object to the next once it has been.
// What is declared is asked on every show - a read of the declaration, nothing
// built - and opening the tab is what asks for the verdicts, which are 'pc req
// test'; its forms are 'pc req add' and 'pc req remove' (see 'requirements.ts').
//
// A colour, a material or a finish opened from the explorer is none of that: it
// is what an object is in, and has no shape to turn, analyse, make or test. It
// is shown the way an interface is in the design - the Design group alone,
// opened and not shown, and in it the CMF tab alone, which says what the
// declaration is (see 'isDeclaration'). One tab is no choice, so neither strip
// is drawn for one, and the CMF pane is the panel.
//
// Every group always shows all of its tabs and disables the ones that do not
// apply, and a group none of whose tabs apply is itself disabled; see 'Tabs'
// for which tab each strip then opens on. Design and its 3D view are always
// enabled and are what a show opens on, because that is what "show this part"
// means - and what an empty panel, before anything has been selected, opens on.
//
// This file is the shell: it owns the tab strips and the panes, routes what the
// extension host posts in, and asks for the contents of a tab the first time it
// is looked at. Each pane draws itself ('scene.ts', 'render.ts', 'analysis.ts'
// and 'cae.ts', 'cmf.ts', 'bom.ts', 'bvb.ts', 'build.ts', 'assembly.ts',
// 'supply.ts', 'test.ts', 'simulation.ts');
// none of them talks to the host directly.
//
// The Manufacturing strip is the one whose shape depends on an answer. Whether
// anything is built (the Build tab) and whether anything is bought (the Buy tab)
// is what the user decided on the Build vs Buy tab, over a tree only the daemon
// can read - so that tree is asked for on every show of a part or an assembly,
// whichever tab is open, and the strip is rebuilt when it arrives. Qualification
// is the same: whether there is anything to simulate is what the object's
// 'qual: sim:' section says, which only the daemon can read, so that list is
// asked for on every show too - without running anything - and the panel's own
// strip is rebuilt when it arrives. And so is Analysis: which of its tabs apply
// is which of a part's 'fea:', 'dynamic:', 'thermal:' and 'cfd:' sections
// declare a scenario, asked once for all four ('cae.list') on every show of a
// part.
//
// The 3D view is loaded on its own rather than imported: it needs WebGL, and a
// window without it throws as the view is built. Imported, that took every other
// tab down with it - the 2D tab included, which is exactly what such a window
// can still show. See 'sceneLoaded'.
//
// Everything but the 3D view is answered by the PartCAD daemon, which this
// renderer cannot reach: the panel's CSP forbids every network request, and the
// daemon is behind the extension host's JSON-RPC connection anyway. So a pane's
// contents are asked for ('fetchTab') and delivered ('tabData'), never fetched.
//

import { marked } from 'marked';

import {
    AnalysisPane,
    AnalysisView,
    CaeListState,
    RemeshAsk,
    analysisGroupHint,
    analysisTabSpecs,
    askingHint,
    isAnalysed,
    scenariosOn,
    studyTabSpecs,
    uncutReason,
} from './analysis';
import { AssemblyView } from './assembly';
import { panelBackground } from './background';
import { ActivityBanners, BANNER_LAYER_ID, reportMessage, setMessageSink } from './banners';
import { renderBom } from './bom';
import { BuildView } from './build';
import { BvbResult, BvbView, THUMBNAIL_SIZE, visibleRows } from './bvb';
import { hasCallouts } from './callouts';
import { CaeResult } from './cae';
import type { CaeDrawAsk } from './caeControls';
import { CamView, sameSettings } from './cam';
import { CommentDialog } from './commentDialog';
import { ContentsView } from './contents';
import {
    CommentAdded,
    CommentLocated,
    CommentsData,
    ELEMENT_KINDS,
    ThreadPin,
    countThreads,
    linkRef,
    objectNames,
    pinThreads,
    threadHeading,
} from './comments';
import type { CmfChoice } from './choice';
import { CmfView } from './cmf';
import { declaredName, valueTexts } from '../common/objectParams';
import { DescriptionEdit, DescriptionView } from './describe';
import { DetailsDrawer } from './detailsDrawer';
import { el, empty, placeholder, Waiting, working } from './dom';
import {
    Drawer,
    HeaderModel,
    ObjectHeader,
    PARAMETRIC_KINDS,
    isAskable,
    referenceOf,
    toggleStates,
} from './objectHeader';
import { ParametersDrawer } from './parametersDrawer';
import { geometryCache } from './geometryCache';
import { Explosion } from './explode';
import { HeldForShow } from './held';
import { LabelBoxes, Labels, renderOptions } from './labels';
import { LOOK_CHANGED } from './look';
import {
    applyParameters,
    askComments as askHostComments,
    changeType,
    copyText,
    editDescription,
    keepState,
    keptState,
    openImage,
    openPackageFolder,
    sendHeaderState,
    dismissMessage,
    fetchDetails,
    cancelTab,
    fetchTab,
    openDeclaration,
    openFile,
    openPackage,
    openSource,
    ready,
    reportError,
    reportFailure,
    saveCam,
    editRequirement,
    saveChoices,
    savePanelChoice,
    saveRendered,
    saveTo,
    sendMessage,
    sendState,
    showObject,
    showQuotes,
    fetchExplode,
    showSection,
    videoFullscreen,
    writeOps,
} from './host';
import {
    SOLVED_TABS,
    BomData,
    AnalysisId,
    BvbData,
    CMF_KINDS,
    CaeListData,
    CaeData,
    CaeDrawData,
    CaeRunData,
    CamRequest,
    CamSavedMessage,
    CamSettings,
    CamSettingsData,
    Choices,
    CommentsAnswerMessage,
    CmfData,
    ContentsData,
    DESIGN_TABS,
    DetailsMessage,
    FetchTabMessage,
    FormatsQuery,
    GuideData,
    HeaderId,
    HostMessage,
    REQUIRED_KINDS,
    isSecondaryGroup,
    panelGroups,
    ObjectDescription,
    ObjectInfo,
    ObjectParameters,
    ShownTarget,
    isHeaderId,
    PlanData,
    MaterialCluster,
    MaterialClustersData,
    PricesData,
    RENDER_TABS,
    RenderData,
    RequirementEdit,
    RequirementEditedMessage,
    RequirementFeature,
    RequirementsData,
    OpsQuery,
    OpsReadMethod,
    OpsWriteMethod,
    OpsWrittenMessage,
    PanelChoice,
    PanelChoicesMessage,
    SectionShownMessage,
    ShowMessage,
    SimulationListData,
    SimulationDrawData,
    SimulationImage,
    SimulationRunData,
    StateReplyMessage,
    SupplyData,
    TabId,
    TestArtifact,
    TestData,
    TestResult,
    isQualTestTab,
    ViewportData,
    DISCIPLINE_TABS,
    DisciplineTabId,
    FetchedId,
    STUDY_TABS,
    analysisTabOf,
    isAnalysis,
    isDisciplineTab,
    pathTo,
    isDeclaration,
    isRenderTab,
    RUN_TABS,
    RunTabId,
    SolvedTabId,
    isRunTab,
    isSolvedTab,
} from './messages';
import { PictureControls, pictureFormat, pictureReadings } from './picture';
import { FormatsAnswer, TypeReads } from './reads';
import { RenderView } from './render';
import {
    RequirementsView,
    nextToRun,
    nothingKnown,
    nothingRequired,
    withFeatures,
    withoutVerdicts,
} from './requirements';
import { DependenciesView } from './dependencies';
import { ImpactView } from './impact';
import { OpsAnswer, OpsCallbacks, OpsSubject, OpsWritten } from './operations';
import { RevisionsView } from './revisions';
import { UsedByView } from './usedBy';
import {
    Bounds,
    Range,
    Section,
    SectionAxis,
    boundsOf,
    clipBox,
    describeSection,
    sameSection,
    sectionFrom,
    sectionRequest,
    uncutNote,
} from './section';
import { onToggle } from './sidePanel';
import { Moment, RunsPlace, SimulationView, watchRate, watchSize } from './simulation';
import { playRun3d, stageBodies3d } from './simulation3d';
import { createVideoPlayer } from './videoPlayer';
import { spaceMouse } from './spacemouse';
import { controlValues, snapshot, videoStates } from './state';
import { formatPrice } from './format';
import { PricesToCome, SupplyView } from './supply';
import { TabSpec, Tabs } from './tabs';
import { FindingCard } from './finding';
import { Finding, TestView, findingOf } from './test';
import { LinkFilter, OverlayRequest, Selection, Tree, filterIsEmpty } from './tree';
import { Capability, ViewCapabilities, ViewPanel } from './viewPanel';
import { Viewpoint } from './viewpoint';
import { PROCESS_SECTION, WarpageView } from './warpage';

const panes: Record<TabId, HTMLElement> = {
    requirements: byId('pane-requirements'),
    contents: byId('pane-contents'),
    design: byId('pane-design'),
    analysis: byId('pane-analysis'),
    manufacturing: byId('pane-manufacturing'),
    qualification: byId('pane-qualification'),
    operations: byId('pane-operations'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    '3d': byId('pane-3d'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    '2d': byId('pane-2d'),
    draft: byId('pane-draft'),
    cmf: byId('pane-cmf'),
    cam: byId('pane-cam'),
    bvb: byId('pane-bvb'),
    build: byId('pane-build'),
    bom: byId('pane-bom'),
    supply: byId('pane-supply'),
    assembly: byId('pane-assembly'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-fea': byId('pane-analysis-fea'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-fea-static': byId('pane-analysis-fea-static'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-fea-dynamic': byId('pane-analysis-fea-dynamic'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-fea-thermal': byId('pane-analysis-fea-thermal'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-cfd': byId('pane-analysis-cfd'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-cfd-internal': byId('pane-analysis-cfd-internal'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-cfd-external': byId('pane-analysis-cfd-external'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-multibody': byId('pane-analysis-multibody'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-warpage': byId('pane-analysis-warpage'),
    basic: byId('pane-basic'),
    topology: byId('pane-topology'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'qualification-multibody': byId('pane-qualification-multibody'),
    other: byId('pane-other'),
    emulation: byId('pane-emulation'),
    revisions: byId('pane-revisions'),
    dependencies: byId('pane-dependencies'),
    usedby: byId('pane-usedby'),
    impact: byId('pane-impact'),
};

// What PartCAD is doing, and what went wrong - the extension's one model of it,
// which the host sends - as banners in the middle of the panel ('banners.ts').
// What a tab says of an action taken here that failed goes into that model, and
// comes back as a banner (or, with this panel off screen, a notification).
const activityBanners = new ActivityBanners(byId(BANNER_LAYER_ID), (id) => dismissMessage(id));
setMessageSink((message) => sendMessage(message));

/** The tabs whose panes are rebuilt from scratch on every show. */
const DATA_TABS: TabId[] = ['bom', 'supply'];

const supplyView = new SupplyView(panes.supply, {
    askAnew: () => {
        if (!awaiting.has('supply')) {
            panes.supply.replaceChildren(working('Asking the suppliers again…'));
            request('supply', { quotes: 'anew' });
        }
    },
    showQuotes: () => showQuotes(),
});
/** The Buy tab asks again for the prices a supplier could not give yet, while it is still about this object. */
const pricesToCome = new PricesToCome(() => {
    if (requested.has('supply') && !awaiting.has('supply')) {
        request('supply', { quotes: 'more' });
    }
});
/** And so do the prices written on the components, while they are. */
const componentPricesToCome = new PricesToCome(() => {
    if (requested.has('design') && !awaiting.has('design')) {
        request('design', { quotes: 'more' });
    }
});
/** Whether what the Buy tab waits for is the rest of what it shows. */
let morePrices = false;
const cmfView = new CmfView(panes.cmf, (choice) => showInDesign(choice));

/**
 * The CAM tab's control pane, down its left where the 3D view has its tree:
 * how the part is made, and a field per setting of its machine (see 'cam.ts').
 * A field changed is a setting tried - the part made again with it once the
 * fields have settled - and Save writes what is tried into the declaration.
 */
const camView = new CamView(panes.cam.querySelector('.controls') as HTMLElement, {
    onChange: (settings) => tryCamSettings(settings),
    onSave: (settings) => saveCamSettings(settings),
});

/**
 * What the CMF tab singled out in the 3D view, said over the view with a way to
 * take it away (see 'choice.ts'). Hidden while nothing is.
 */
const choiceChip = el('div', 'cmf-choice');
choiceChip.hidden = true;
const choiceText = choiceChip.appendChild(el('span', 'cmf-choice-text'));
const choiceClose = choiceChip.appendChild(el('button', 'cmf-choice-close', '×')) as HTMLButtonElement;
choiceClose.type = 'button';
choiceClose.title = 'Show all of it again';
choiceClose.setAttribute('aria-label', 'Show all of it again');
choiceClose.addEventListener('click', () => chooseInDesign(undefined));
byId('viewer').appendChild(choiceChip);

/**
 * A topology finding shown in the 3D view, said over it: the check's verdict
 * and words, which stay on the Topology tab otherwise (see 'finding.ts').
 * Hidden while none is shown; while one is, it says what the CMF chip would.
 */
const findingCard = new FindingCard(byId('viewer'), {
    onClose: () => showFinding(undefined),
    onBack: (finding) => backToFinding(finding),
});

/**
 * "Save to ..." over the 3D view, in its top right corner, clear of the CMF chip
 * and a finding's card at the top left (docs/design/export-and-render.md, 10.1):
 * the object as it is looked at, to a file type and a place the user chooses.
 * The 3D tab's only - the canvas moves to the CAM tab, and its button stays here.
 */
const save3d = el('button', 'render-save view-save', 'Save') as HTMLButtonElement;
save3d.type = 'button';
save3d.title = 'Save to ...: the object as it is looked at, as a file type and to a place of your choosing';
save3d.addEventListener('click', () => saveFrom3d());
byId('viewer').appendChild(save3d);

/**
 * Single out what the CMF tab chose, or nothing, in the 3D view - now if it has
 * loaded, and in what it shows next if not: the choice is the scene's to keep
 * across shows of the same object, and 'show' takes it away for another one.
 */
function chooseInDesign(choice: CmfChoice | undefined): void {
    choiceChip.hidden = choice === undefined;
    choiceText.textContent = choice === undefined ? '' : `Showing ${choice.label}`;
    choiceChip.title = choice === undefined ? '' : `${choice.label}, and everything else faint`;
    void sceneLoaded.then((view) => view?.showChoice(choice));
}

/** A CMF tab's "Show in 3D": the 3D view, with that singled out. */
function showInDesign(choice: CmfChoice): void {
    // Instead of a finding, if one was singled out: one thing at a time is.
    if (findingCard.finding !== undefined) {
        showFinding(undefined);
    }
    chooseInDesign(choice);
    tabs.click('design');
    designTabs.click('3d');
}
// The three Manufacturing panes that hold controls of their own - switches, a
// checkbox, a format - own their panes for the life of the panel, as the
// analyses do: rebuilding one on every show would take back what the user set.
const bvbView = new BvbView(panes.bvb, { onChange: onChoicesChanged, requestDetails, openSource });
const buildView = new BuildView(panes.build, { onRecursive: () => requestPlan() });
const assemblyView = new AssemblyView(panes.assembly, {
    onChange: () => requestGuide(),
    onSave: () => saveRendered('assembly'),
});
// Each Analysis tab owns its pane for the life of the panel: the implementation
// field is the user's, and rebuilding the pane on every show would take back
// what they typed into it. Like the simulation pane, each keeps what every run
// of every scenario answered for as long as the object is on screen.
const caeViews: Partial<Record<TabId, AnalysisPane>> = {};
/** What each analysis tab draws its scenario's result with: what its view panel turns. */
const caeResults: Partial<Record<SolvedTabId, CaeResult>> = {};
/**
 * The view panel of every tab that shows the object (see where the panels are
 * made, below). Declared before the analysis views because an analysis view
 * speaks to its tab's panel from its constructor on ('onSectionNote'): a
 * 'const' read before its declaration has run throws, and that one throw, at
 * load, is the whole webview not running.
 */
const viewPanels: Partial<Record<TabId, ViewPanel>> = {};
for (const tab of SOLVED_TABS) {
    if (tab === 'analysis-warpage') {
        // Not scenarios but the faces and edges of the one print there is, and
        // run only when it is told to (see 'warpage.ts').
        caeViews[tab] = new WarpageView(
            panes[tab],
            {
                onRun: (scenario, implementation, stored) =>
                    runAnalysis(tab, 'warpage', scenario, implementation, undefined, undefined, stored),
                onDraw: (scenario, implementation, ask) =>
                    drawAnalysis(tab, 'warpage', scenario, implementation, undefined, ask),
                onStopDraw: (scenario, implementation) =>
                    cancelTab({ type: 'cancelTab', tab: 'warpage', run: { scenario, implementation } }),
                onReads: (scenario, implementation) => askAnalysisReads(tab, 'warpage', scenario, implementation),
                onEdit: () => {
                    if (shown?.package && shown.name) {
                        openDeclaration(shown.package, shown.kind ?? 'part', shown.name, PROCESS_SECTION);
                    }
                },
                onFailure: (message) => reportError(message),
            },
            (host) => (caeResults[tab] = new CaeResult(host)),
        );
        continue;
    }
    caeViews[tab] = new AnalysisView(
        panes[tab],
        tab,
        {
            onRun: (analysis, scenario, implementation, remesh, point) =>
                runAnalysis(tab, analysis, scenario, implementation, undefined, remesh, false, point),
            onCut: (analysis, scenario, implementation, section, remesh, point) =>
                runAnalysis(tab, analysis, scenario, implementation, section, remesh, false, point),
            onSectionNote: (note, error) => viewPanels[tab]?.setSectionNote(note, error),
            onFailure: (message) => reportError(message),
            // The result's controls: the run drawn otherwise, and what its
            // types read, which those controls are enabled by (7.2).
            onDraw: (analysis, scenario, implementation, remesh, ask, point) =>
                drawAnalysis(tab, analysis, scenario, implementation, remesh, ask, point),
            // "Stop" before the video came: what is being drawn of that run, taken back (review D8).
            onStopDraw: (analysis, scenario, implementation, remesh, point) =>
                cancelTab({
                    type: 'cancelTab',
                    tab: analysis,
                    run: {
                        scenario,
                        implementation,
                        ...(remesh === undefined ? {} : { remesh }),
                        ...(point === undefined ? {} : { point }),
                    },
                }),
            onReads: (analysis, scenario, implementation) => askAnalysisReads(tab, analysis, scenario, implementation),
            // "Save to ...": the run's record, to a file type and a place - a
            // picture of it as the tab shows it, cut and looked at as it is.
            onSave: (analysis, scenario, implementation, section, ran, remesh, point) => {
                const result = caeResults[tab];
                const viewpoint = result?.drawing === 'mesh' ? result.viewpoint() : undefined;
                saveTo({
                    // By the analysis, as its runs are asked for: the host knows no study.
                    tab: analysis,
                    scenario,
                    implementation,
                    ...(remesh === undefined ? {} : { remesh }),
                    ...(point === undefined ? {} : { point }),
                    shown: {
                        section: section === undefined ? undefined : (sectionRequest(section) ?? undefined),
                        viewportOrigin: viewpoint?.origin,
                        viewportUp: viewpoint?.up,
                        // And of what its controls drew, where they drew it otherwise.
                        ...result?.drawnAs(),
                    },
                    nothingYet: ran ? undefined : `Nothing to save yet: analyse '${scenario}' first.`,
                });
            },
        },
        (host) => (caeResults[tab] = new CaeResult(host)),
    );
}
const requirementsView = new RequirementsView(panes.requirements, {
    onEdit: (edit) => sendRequirementEdit(edit),
    onOpen: (analysis, scenario) => openScenario(analysis, scenario),
    onRun: (feature) => runRequirement(feature),
    onCopy: (command) => copyText(command),
    onUnmet: (count) =>
        tabs.setCount('requirements', count, `${count} ${count === 1 ? 'requirement is' : 'requirements are'} not met`),
});
// ---------------------------------------------------------------------------
// The object header, and the drawers under it
// ---------------------------------------------------------------------------

/** Under which key of what this webview keeps across a reload the open drawer is. */
const KEPT_DRAWER = 'drawer';

/** The drawer that was open when the webview last ran, if one was. */
function keptDrawer(): Drawer | undefined {
    const kept = keptState()[KEPT_DRAWER];
    return kept === 'parameters' || kept === 'details' ? kept : undefined;
}

/**
 * What the daemon has said of the object on screen: what it is
 * ('describe.object'), and what it declares and is built with ('params.object',
 * or the sentence saying why that is not known). Kept while the same
 * declaration is shown again - an edit saved, other values applied - so that
 * the drawers do not empty while they are asked again.
 */
let headerDescription: ObjectDescription | undefined;
let headerParameters: ObjectParameters | string | undefined;

/** The declaration the header's answers are of: its package, its kind and the name it is declared under. */
let headerOf = '';

/** Whether 'pc info' has been asked about the object as it is shown now. */
let infoAsked = false;

/** Which answer each of the header's questions waits for; see 'awaiting'. */
const headerAwaiting = new Map<HeaderId, number>();

/** The changes sent and not yet answered, by their tokens. */
let parametersApplying: number | undefined;
let descriptionEditing: number | undefined;

/** The declaration a show is of, whatever values it is shown with. */
function declarationOf(message: ShowMessage | undefined): string {
    return message === undefined
        ? ''
        : `${message.package ?? ''}\n${declaredName(message.name ?? '')}\n${message.kind ?? ''}`;
}

/** What a change made in the header is about: the object on screen. */
function shownTarget(): ShownTarget | undefined {
    if (shown === undefined || !isAskable(shown)) {
        return undefined;
    }
    return { package: shown.package ?? '', name: shown.name ?? '', kind: shown.kind ?? '' };
}

/** The values the object on screen is built with: the show's, or what the daemon answered for an older PartCAD's. */
function appliedValues(): Record<string, unknown> | undefined {
    const answered = typeof headerParameters === 'object' ? headerParameters.applied : undefined;
    return shown?.params ?? answered ?? undefined;
}

function headerModel(): HeaderModel | undefined {
    if (shown === undefined) {
        return undefined;
    }
    const declared = typeof headerParameters === 'string' ? headerParameters : headerParameters?.parameters;
    return {
        kind: shown.kind,
        package: shown.package,
        name: shown.name,
        declared,
        applied: Array.isArray(declared) ? valueTexts(declared, appliedValues()) : undefined,
    };
}

function askHeader(id: HeaderId): void {
    lastToken += 1;
    headerAwaiting.set(id, lastToken);
    fetchTab({ type: 'fetchTab', tab: id, token: lastToken });
}

/** Ask what 'pc info' says of the object as it is shown, once per show: when the Details drawer is open. */
function askInfo(): void {
    if (infoAsked || shownTarget() === undefined) {
        return;
    }
    infoAsked = true;
    detailsDrawer.setInfoBusy(working('Asking PartCAD what pc info says of this…'));
    askHeader('details');
}

/** Whether the object on screen has a description and images at the top of its Requirements tab. */
function describedInTab(message: ShowMessage | undefined): boolean {
    return requirementsOffered(message);
}

/** Ask for the description and the images, as bytes: when the Requirements tab is looked at. */
function askDescription(): void {
    if (!describedInTab(shown)) {
        descriptionView.clear();
        return;
    }
    descriptionView.setBusy(working('Asking PartCAD how this is described…'));
    askHeader('description');
}

const objectHeader = new ObjectHeader(
    byId('object-header'),
    byId('object-drawer'),
    {
        onCopy: (reference) => copyText(reference, `Copied ${reference}`),
        onDrawer: (remembered, drawn) => {
            keepState({ [KEPT_DRAWER]: remembered ?? null });
            if (drawn === 'details') {
                askInfo();
            }
        },
    },
    keptDrawer(),
);

const parametersDrawer = new ParametersDrawer(objectHeader.paneOf('parameters'), {
    onApply: (values) => {
        const target = shownTarget();
        if (target === undefined) {
            parametersDrawer.applyDone('Nothing is shown to apply them to.');
            return;
        }
        lastToken += 1;
        parametersApplying = lastToken;
        applyParameters({ type: 'applyParameters', token: lastToken, target, values });
    },
});

const detailsDrawer = new DetailsDrawer(objectHeader.paneOf('details'), {
    onChangeType: (to) => {
        const target = shownTarget();
        if (target !== undefined) {
            changeType({ type: 'changeType', target, to });
        }
    },
    onOpenPackage: (name) => openPackageFolder(name),
    onOpenSource: (path) => openSource(path),
    onOpenDeclaration: () => {
        const target = shownTarget();
        if (target !== undefined && target.kind !== 'package') {
            openDeclaration(target.package, target.kind, declaredName(target.name));
        } else if (headerDescription?.declared_in) {
            openSource(headerDescription.declared_in);
        }
    },
    onCopy: (text) => copyText(text, 'Copied the command'),
});

/** Send a change to the description or the images; with 'pick', after the host has had a file picked. */
function sendDescriptionEdit(edit: DescriptionEdit, pick = false): void {
    const target = shownTarget();
    if (target === undefined) {
        descriptionView.editFailed('Nothing is shown to change.');
        return;
    }
    lastToken += 1;
    descriptionEditing = lastToken;
    editDescription({ type: 'editDescription', token: lastToken, target, edit, pick: pick || undefined });
}

const descriptionView = new DescriptionView({
    onEdit: (edit) => sendDescriptionEdit(edit),
    onAttach: (images) => sendDescriptionEdit({ images }, true),
    onOpen: (image) => {
        const target = shownTarget();
        if (target !== undefined) {
            openImage({ type: 'openImage', target, path: image.url ?? image.path });
        }
    },
});
requirementsView.setLead(descriptionView.element);

/**
 * A show: say what is on screen at once, from the show itself, and ask the
 * daemon the rest. What was known is kept while the same declaration is shown
 * again, and dropped for another.
 */
function showHeader(message: ShowMessage): void {
    headerAwaiting.clear();
    // Not 'parametersApplying': the show Apply asked for arrives before the
    // word that it was made, and the drawer waits for that word.
    const of = declarationOf(message);
    const askable = isAskable(message);
    if (of !== headerOf || !askable) {
        headerDescription = undefined;
        headerParameters = undefined;
        descriptionEditing = undefined;
        descriptionView.clear();
        detailsDrawer.setBusy(askable ? working('Asking PartCAD what this is…') : 'This shape belongs to no package.');
        parametersDrawer.setBusy(
            askable ? working('Asking PartCAD what parameters this declares…') : 'This shape belongs to no package.',
        );
    } else if (typeof headerParameters === 'object' && (message.params === undefined || message.params === null)) {
        // The same declaration, perhaps with other values, from a PartCAD that
        // does not say them: what was answered for the last instance is not this one's.
        headerParameters = { ...headerParameters, applied: undefined };
    } else if (typeof headerParameters === 'object') {
        parametersDrawer.show(of, headerParameters.parameters, appliedValues());
    }
    headerOf = of;
    // What 'pc info' said was of the object as it was shown before.
    infoAsked = false;
    detailsDrawer.setInfoBusy('Open this drawer to see what pc info says.');
    objectHeader.show(headerModel());
    if (!askable) {
        return;
    }
    askHeader('header');
    if (PARAMETRIC_KINDS.includes(message.kind ?? '')) {
        askHeader('parameters');
    }
    if (objectHeader.drawn === 'details') {
        askInfo();
    }
}

/** Nothing is shown: no row, and nothing kept of the last object. */
function clearHeader(): void {
    headerAwaiting.clear();
    headerDescription = undefined;
    headerParameters = undefined;
    headerOf = '';
    infoAsked = false;
    parametersApplying = undefined;
    descriptionEditing = undefined;
    descriptionView.clear();
    objectHeader.show(undefined);
}

/** A question of the header's was taken back: it is asked again by whatever asks next. */
function onHeaderCancelled(id: HeaderId, token: number): void {
    if (headerAwaiting.get(id) !== token) {
        return;
    }
    headerAwaiting.delete(id);
    if (id === 'details') {
        infoAsked = false;
    }
}

/** One of the header's questions was answered. */
function onHeaderData(id: HeaderId, token: number, data: unknown, error: string | undefined): void {
    if (headerAwaiting.get(id) !== token) {
        // For an object no longer on screen, or asked again since.
        return;
    }
    headerAwaiting.delete(id);
    // The daemon answers nothing, having said why in its log, where the package is not loaded.
    const failure = error ?? (data ? undefined : 'PartCAD did not say: the package of this object is not loaded.');
    if (id === 'header') {
        if (failure !== undefined) {
            detailsDrawer.showError(failure);
            return;
        }
        headerDescription = data as ObjectDescription;
        detailsDrawer.show(headerDescription);
    } else if (id === 'parameters') {
        if (failure !== undefined) {
            headerParameters = failure;
            parametersDrawer.showError(failure);
        } else {
            headerParameters = data as ObjectParameters;
            parametersDrawer.show(headerOf, headerParameters.parameters ?? [], appliedValues());
        }
        objectHeader.show(headerModel());
    } else if (id === 'details') {
        if (failure !== undefined) {
            detailsDrawer.showInfoError(failure);
        } else {
            detailsDrawer.showInfo(data as ObjectInfo);
        }
    } else if (failure !== undefined) {
        descriptionView.showError(failure);
    } else {
        descriptionView.show(data as ObjectDescription);
    }
}

/** The description or the images were changed, or were not: say so, and read them again. */
function onDescriptionEdited(token: number, error: string | undefined): void {
    if (token !== descriptionEditing) {
        // Sent for an object no longer on screen: it was made all the same.
        return;
    }
    descriptionEditing = undefined;
    if (error !== undefined) {
        descriptionView.editFailed(error);
        return;
    }
    descriptionView.edited();
    askHeader('description');
    askHeader('header');
}

/** What the header and its drawers say now, for 'pc ide state'. */
function headerState(): Record<string, unknown> {
    const model = headerModel();
    if (model === undefined) {
        return { drawer: null, remembered: objectHeader.open ?? null };
    }
    const states = toggleStates(model);
    return {
        reference: referenceOf(model),
        drawer: objectHeader.drawn ?? null,
        remembered: objectHeader.open ?? null,
        toggles: {
            parameters: { enabled: !states.parameters.disabled, hint: states.parameters.hint },
            details: { enabled: !states.details.disabled, hint: states.details.hint },
        },
        properties: headerDescription !== undefined ? detailsDrawer.properties : null,
        values: parametersDrawer.values,
    };
}

/**
 * A package's Contents tab: its README, parsed here into a document of the
 * parser's own and copied out of it node by node (see 'contents.ts'). A file it
 * links to opens as the explorer's Edit action opens one; a package of the same
 * tree is shown in its place, as the host shows any package.
 */
const contentsView = new ContentsView(panes.contents, {
    parse: (markdown) =>
        new DOMParser().parseFromString(marked.parse(markdown, { async: false, gfm: true }), 'text/html').body,
    openFile: (directory, path) => openFile(directory, path),
    openPackage: (name) => showObject({ type: 'showObject', package: name, name, kind: 'package' }),
});
/**
 * The Operations tabs. Each asks the daemon several questions - the Revisions
 * tab a list, a status, a comparison per row and a folded view per row - and
 * each is answered under a token of its own, to the callback it was asked with
 * ('opsAnswers'): a comparison asked for another revision does not take back
 * the list it was chosen from. A change is the same, through 'opsWrites'.
 */
type OpsTabId = Extract<TabId, 'revisions' | 'dependencies' | 'usedby' | 'impact'>;
const OPS_TABS: OpsTabId[] = ['revisions', 'dependencies', 'usedby', 'impact'];

function isOpsTab(tab: TabId): tab is OpsTabId {
    return (OPS_TABS as TabId[]).includes(tab);
}

/** The questions the Operations tabs have in flight, by token, each with what to do with its answer. */
const opsAnswers = new Map<number, OpsAnswer>();

/**
 * The questions of what a tab's file types read ('output.formats'), by token,
 * each with what to do with the answer - which is what the tab enables its
 * controls by (docs/design/export-and-render.md, 7.2 and 10.2; 'reads.ts').
 */
const formatsAnswers = new Map<number, (answer: FormatsAnswer | undefined, error: string | undefined) => void>();
/** What to do, by token, where such a question is taken back before it is answered ('onTabCancelled'). */
const formatsCancels = new Map<number, () => void>();

/**
 * Ask what the file types of 'tab''s subject read, about the object on screen.
 * The answer is handed on only while that object is still the one on screen.
 */
function askFormats(
    tab: FetchedId,
    query: FormatsQuery,
    answer: (answer: FormatsAnswer | undefined, error: string | undefined) => void,
    cancelled?: () => void,
): void {
    if (shown === undefined) {
        return;
    }
    const about = identify(shown);
    lastToken += 1;
    formatsAnswers.set(lastToken, (data, error) => {
        if (shown !== undefined && identify(shown) === about) {
            answer(data, error);
        }
    });
    if (cancelled !== undefined) {
        formatsCancels.set(lastToken, () => {
            if (shown !== undefined && identify(shown) === about) {
                cancelled();
            }
        });
    }
    fetchTab({ type: 'fetchTab', tab, token: lastToken, formats: query });
}
/**
 * The changes they asked for and have not heard back about, by token, each
 * with the object it was asked on ('identify'). Unlike a question, a change is
 * kept when the tabs start over: shown again - a save, say - the object is the
 * same, and its tab is where what came of the change is said.
 */
const opsWrites = new Map<number, { target: string; answer: OpsWritten }>();

function opsCallbacks(tab: OpsTabId): OpsCallbacks {
    return {
        ask: (query, answer) => askOps(tab, query, answer),
        write: (query, answer, directory) => writeOpsChange(tab, query, answer, directory),
        openPackage: (name) => openPackage(name),
        showObject: (object) => showObject({ type: 'showObject', ...object }),
        copy: (text) => copyText(text),
    };
}

const revisionsView = new RevisionsView(panes.revisions, opsCallbacks('revisions'));
const dependenciesView = new DependenciesView(panes.dependencies, opsCallbacks('dependencies'));
const usedByView = new UsedByView(panes.usedby, opsCallbacks('usedby'));
const impactView = new ImpactView(panes.impact, opsCallbacks('impact'));

function askOps(tab: OpsTabId, query: OpsQuery<OpsReadMethod>, answer: OpsAnswer): void {
    lastToken += 1;
    opsAnswers.set(lastToken, answer);
    fetchTab({ type: 'fetchTab', tab, token: lastToken, ops: query });
}

function writeOpsChange(
    tab: OpsTabId,
    query: OpsQuery<OpsWriteMethod>,
    answer: OpsWritten,
    directory: string | null | undefined,
): void {
    if (shown === undefined) {
        return;
    }
    lastToken += 1;
    opsWrites.set(lastToken, { target: identify(shown), answer });
    writeOps({
        type: 'opsWrite',
        token: lastToken,
        tab,
        target: { package: shown.package ?? '', name: shown.name ?? '', kind: shown.kind ?? '' },
        ops: query,
        directory,
    });
}

/** A change has been made, or was not: to whichever tab asked for it, if the object it asked on is still on screen. */
function onOpsWritten(message: OpsWrittenMessage): void {
    const written = opsWrites.get(message.token);
    opsWrites.delete(message.token);
    if (written === undefined || shown === undefined || written.target !== identify(shown)) {
        // Sent for an object no longer on screen: it was made all the same,
        // and is nothing to the pane of the one that is.
        return;
    }
    written.answer({ data: message.data, error: message.error, refusal: message.refusal });
}

/** What an Operations tab is about: the object on screen, or the package. */
function opsSubject(): OpsSubject | undefined {
    if (!shown?.package || !shown.name) {
        return undefined;
    }
    return { package: shown.package, name: shown.name, kind: shown.kind ?? 'part' };
}

/**
 * Every Operations tab back to waiting for its first look, saying 'text' (or,
 * for Revisions, 'revisions'). The changes in flight are kept: each is answered
 * only while the object it was asked on is on screen ('onOpsWritten').
 */
function resetOperations(text: (tab: OpsTabId) => string): void {
    opsAnswers.clear();
    revisionsView.setBusy(text('revisions'));
    dependenciesView.setBusy(text('dependencies'));
    usedByView.setBusy(text('usedby'));
    impactView.setBusy(text('impact'));
}

/** What the object on screen is called in a sentence: "this package" or "this sketch". */
function thisObject(): string {
    return `this ${shown?.kind ?? 'object'}`;
}
/**
 * The Qualification tabs drawn from 'qual.report', one per subtype of
 * qualification: what 'pc qual test --basic', '--topology' and '--other' say.
 */
const testViews: Partial<Record<TabId, TestView>> = {
    basic: new TestView(
        panes.basic,
        { onRun: () => runTests('basic'), onShow: (artifact, result) => showArtifact(artifact, result, 'basic') },
        { subtype: 'basic' },
    ),
    topology: new TestView(
        panes.topology,
        { onRun: () => runTests('topology'), onShow: (artifact, result) => showArtifact(artifact, result, 'topology') },
        { subtype: 'topology' },
    ),
    other: new TestView(
        panes.other,
        { onRun: () => runTests('other'), onShow: (artifact, result) => showArtifact(artifact, result, 'other') },
        {
            subtype: 'other',
            none: "This declares no tests of other tools. A plugin's test is declared under 'qual: other:' ('pc qual add --other --path <package>:<plugin> <object> <name>').",
        },
    ),
};

/** Every Qualification test tab's view, to say one thing to all of them. */
function eachTestView(say: (view: TestView) => void): void {
    for (const view of Object.values(testViews)) {
        if (view !== undefined) {
            say(view);
        }
    }
}
/** What names a run of a Multibody tab: the scenario, and the engine it was asked for with. */
interface RunOf {
    scenario: string;
    plugin: string | undefined;
}

/** What a drawing that could not be made says, where the daemon says only that it was not. */
const NOT_DRAWN = 'PartCAD could not draw it: the log says why.';

/**
 * One of the two Multibody tabs - Analysis's, which plays a run, and
 * Qualification's, which judges it - and what it has in flight.
 *
 * The pane keeps what each run answered for as long as the object is on screen: a
 * run is an engine started in a sandbox, and switching back to a scenario
 * already run must not start it again. Going from one of the two tabs to the
 * other does not either: both ask the daemon the same, and it answers a run it
 * has made from its cache.
 *
 * A token per question rather than the tab's one token, because several can be
 * in flight for one object - a reader who selects one scenario and then the
 * next has asked for both, and each answer belongs to the run it is of. The
 * daemon runs them one after another either way.
 */
class RunsTab {
    public readonly view: SimulationView;
    private readonly runs = new Map<number, RunOf>();
    /** The picture each drawing of a run in flight is of: the run, the viewpoint, the moment. */
    private readonly draws = new Map<number, RunOf & { viewpoint: Viewpoint | undefined; at: Moment }>();
    private readonly watches = new Map<number, RunOf>();
    private readonly videos = new Map<number, RunOf>();
    private readonly models = new Map<number, RunOf>();
    private readonly stages = new Map<number, RunOf>();
    /**
     * The size and the rate each run's video was watched at, by run: what its
     * video is played at again, so that a watch that skipped nothing is read back
     * rather than drawn again (reviews G3 of the D re-check and H5 of the G
     * re-check). Not what "Save to ..." writes, which is the type's own file (the
     * review of H6).
     */
    private readonly watched = new Map<string, { size: string; fps: number }>();

    constructor(
        public readonly tab: RunTabId,
        place: RunsPlace,
    ) {
        const judging = place === 'qualification';
        this.view = new SimulationView(
            panes[tab],
            {
                onRun: (scenario, plugin, verdictOnly) => this.run(scenario, plugin, verdictOnly),
                // A picture of a run from another viewpoint, drawn by PartCAD from what the
                // run left: 'qual.sim.render', never a run (10.2).
                onDraw: (scenario, plugin, viewpoint, at) => this.draw(scenario, plugin, viewpoint, at),
                // What its types read, which the view panel's viewpoint is enabled by.
                onReads: (scenario, plugin) => this.askReads(scenario, plugin),
                // Where the pictures on screen are from, for the view panel beside them,
                // and whether its viewpoint does anything for this scenario.
                onShown: (viewpoint) => {
                    viewPanels[tab]?.setViewpoint(
                        viewpoint,
                        viewpoint === undefined
                            ? 'From where the scene is rendered from: said once the simulation has run'
                            : undefined,
                    );
                    viewPanels[tab]?.setCapabilities(capabilitiesOf(tab));
                },
                ...(judging
                    ? {
                          // The scene as the run left it, its bodies in the colours of the criteria.
                          onStage: (scenario, plugin) => this.stage(scenario, plugin),
                          stage: (glb, bodies) => stageBodies3d(glb, bodies),
                      }
                    : {
                          // The run played in 3D: its animated glTF, drawn by PartCAD from its poses.
                          onModel: (scenario, plugin) => this.model(scenario, plugin),
                          // Its video, drawn in a codec this editor plays (review E1).
                          onVideo: (scenario, plugin) => this.video(scenario, plugin),
                          // A run watched as it happens: its video drawn live, then its verdict.
                          onWatch: (scenario, plugin) => this.watch(scenario, plugin),
                          player3d: (glb) => playRun3d(glb),
                          onSave: (scenario, plugin, viewpoint, ran, at) =>
                              this.save(scenario, plugin, viewpoint, ran, at),
                          // The video of a run, in Video.js; full screen, where the webview cannot go
                          // full screen itself, is the host's to do.
                          player: (recording, still) =>
                              createVideoPlayer(recording, still, { onFullscreen: (on) => videoFullscreen(on) }),
                      }),
            },
            place,
        );
    }

    /** Take back what the tab showed for the previous object. */
    public reset(text: Waiting): void {
        for (const kept of [this.runs, this.draws, this.watches, this.videos, this.models, this.stages]) {
            kept.clear();
        }
        this.watched.clear();
        this.view.setBusy(text);
    }

    /** Ask the host about a run, under a token of its own that 'kept' remembers the run by. */
    private ask<Run extends RunOf>(kept: Map<number, Run>, run: Run, extra: Partial<FetchTabMessage> = {}): void {
        if (shown === undefined) {
            return;
        }
        lastToken += 1;
        kept.set(lastToken, run);
        const { scenario, plugin } = run;
        fetchTab({ type: 'fetchTab', tab: this.tab, token: lastToken, scenario, plugin, ...extra });
    }

    /**
     * Run one scenario of the object on screen: 'pc cae multibody -f <name>'.
     * 'plugin' is the field the Draft tab names its drawing package in, and means
     * the same here: who does the work instead of the default. After a watch the
     * verdict is asked for alone: the pictures are drawn when they are shown, and
     * the video is the one watched (review D4).
     */
    private run(scenario: string, plugin: string | undefined, verdictOnly = false): void {
        this.ask(this.runs, { scenario, plugin }, verdictOnly ? { pictures: false } : {});
    }

    /**
     * Draw a run's picture at 'at' - before, after, or a time in seconds - from
     * 'viewpoint', or from where the run took its pictures - 'pc cae render
     * --multibody -t png --at <at>' - from what the run left, never running it again.
     */
    private draw(scenario: string, plugin: string | undefined, viewpoint: Viewpoint | undefined, at: Moment): void {
        this.ask(
            this.draws,
            { scenario, plugin, viewpoint, at },
            {
                viewportOrigin: viewpoint?.origin,
                viewportUp: viewpoint?.up,
                draw: { format: 'png', at: String(at) },
            },
        );
    }

    /**
     * Watch a run as it happens: 'pc cae render --multibody -t webm' with 'live',
     * which runs it or reads it back and draws its video as each frame lands,
     * telling of each on the request's notification stream ('FeedMessage').
     */
    private watch(scenario: string, plugin: string | undefined): void {
        // The pane the video is shown in, as wide as it is laid out now.
        const pane = panes[this.tab].querySelector('.simulation-content') as HTMLElement | null;
        const size = watchSize(pane?.clientWidth ?? 0);
        const [width, height] = size.split('x').map(Number);
        const fps = watchRate(width, height);
        this.watched.set(runKeyOf(scenario, plugin), { size, fps });
        // Stopped at once if the tab takes it back: nobody is left to play the
        // video of what ran (review D2). Shown as it happens: where drawing
        // falls behind the run it goes to the newest frame (review G3) - drawn
        // at the pane's size, no faster than it is drawn there (review H5).
        this.ask(
            this.watches,
            { scenario, plugin },
            { draw: { format: 'webm', live: true, closeOnCancel: false, keepUp: true, size, fps } },
        );
    }

    /**
     * Ask for a run's video in a codec this editor plays - 'pc cae render
     * --multibody -t webm', which the host asks in VP8 ('playedCodec') - from what
     * the run left, never running it again (review E1 of the N re-check). At the
     * size and the rate it was watched at, where it was: the same video.
     */
    private video(scenario: string, plugin: string | undefined): void {
        const watched = this.watched.get(runKeyOf(scenario, plugin));
        this.ask(this.videos, { scenario, plugin }, { draw: { format: 'webm', ...(watched ?? {}) } });
    }

    /** Ask for a run's animated glTF - 'pc cae render --multibody -t glb' - from what the run left. */
    private model(scenario: string, plugin: string | undefined): void {
        this.ask(this.models, { scenario, plugin }, { draw: { format: 'glb' } });
    }

    /** Ask for the scene as the run left it - 'pc cae render --multibody -t glb --at after' - a node per body. */
    private stage(scenario: string, plugin: string | undefined): void {
        this.ask(this.stages, { scenario, plugin }, { draw: { format: 'glb', at: 'after' } });
    }

    /** What a scenario's types read ('output.formats', its renders). */
    private askReads(scenario: string, plugin: string | undefined): void {
        askFormats(
            this.tab,
            { subject: 'simulation', verb: 'render', filter: scenario, exact: true, plugin },
            (answer, error) => {
                // A daemon from before 'output.formats', or one that could not
                // say: nothing is known, and the viewpoint is not disabled on a
                // guess.
                this.view.setReads(scenario, plugin, new TypeReads(error === undefined ? answer : undefined));
                updateViewPanels();
            },
            () => this.view.forgetReads(scenario, plugin),
        );
    }

    /**
     * "Save to ...": the run's record, to a file type and a place - a picture or
     * a video of it from where the tab's pictures are taken.
     */
    private save(
        scenario: string,
        plugin: string | undefined,
        viewpoint: Viewpoint | undefined,
        ran: boolean,
        at: number | undefined,
    ): void {
        saveTo({
            tab: this.tab,
            scenario,
            plugin,
            // And the moment its time slider shows, where it was moved: the
            // frame at it, as 'pc cae render --multibody --at' draws one. A video is
            // the type's own file, not the preview the tab plays at its pane's
            // size and rate (the review of H6).
            shown: {
                viewportOrigin: viewpoint?.origin,
                viewportUp: viewpoint?.up,
                at,
            },
            nothingYet: ran ? undefined : `Nothing to save yet: simulate '${scenario}' first.`,
        });
    }

    /** A question taken back before it was answered (review D2): whether it was one of this tab's. */
    public cancelled(token: number): boolean {
        const run = take(this.runs, token) ?? take(this.watches, token);
        if (run !== undefined) {
            this.view.stopped(run.scenario, run.plugin);
            return true;
        }
        const modelled = take(this.models, token);
        if (modelled !== undefined) {
            this.view.forgetModel(modelled.scenario, modelled.plugin);
            return true;
        }
        const staged = take(this.stages, token);
        if (staged !== undefined) {
            this.view.forgetStage(staged.scenario, staged.plugin);
            return true;
        }
        const videoed = take(this.videos, token);
        if (videoed !== undefined) {
            this.view.forgetVideo(videoed.scenario, videoed.plugin);
            return true;
        }
        const drawing = take(this.draws, token);
        if (drawing !== undefined) {
            this.view.forgetDrawn(drawing.scenario, drawing.plugin, drawing.viewpoint, drawing.at);
            return true;
        }
        return false;
    }

    /** An answer to a question of its own: whether it was one of this tab's. */
    public answered(token: number, data: unknown, error: string | undefined): boolean {
        const asked = take(this.runs, token);
        if (asked !== undefined) {
            if (error !== undefined) {
                this.view.showRunError(asked.scenario, error, asked.plugin);
            } else {
                this.view.showRun(asked.scenario, data as SimulationRunData | undefined, asked.plugin);
            }
            return true;
        }
        const drawn = data as SimulationDrawData | undefined;
        const image = error === undefined ? drawnImage(drawn) : undefined;
        const failed = (said: string) => error ?? (drawn?.failed?.length ? said : undefined);
        const watched = take(this.watches, token);
        if (watched !== undefined) {
            const why = failed('PartCAD could not run it: the log says why.');
            this.view.watched(watched.scenario, watched.plugin, why, image?.content);
            return true;
        }
        const videoed = take(this.videos, token);
        if (videoed !== undefined) {
            this.view.showVideo(videoed.scenario, videoed.plugin, image, failed(NOT_DRAWN));
            return true;
        }
        const modelled = take(this.models, token);
        if (modelled !== undefined) {
            this.view.showModel(modelled.scenario, modelled.plugin, image?.content, failed(NOT_DRAWN));
            return true;
        }
        const staged = take(this.stages, token);
        if (staged !== undefined) {
            this.view.showStage(staged.scenario, staged.plugin, image?.content, failed(NOT_DRAWN));
            return true;
        }
        const drawing = take(this.draws, token);
        if (drawing !== undefined) {
            const { scenario, plugin, viewpoint, at } = drawing;
            this.view.showDrawn(scenario, plugin, viewpoint, at, image, failed(NOT_DRAWN));
            return true;
        }
        return false;
    }
}

/** What 'kept' holds under 'token', which is answered once. */
function take<Value>(kept: Map<number, Value>, token: number): Value | undefined {
    const value = kept.get(token);
    kept.delete(token);
    return value;
}

/** Which run a video was watched of: the scenario and the engine. */
function runKeyOf(scenario: string, plugin: string | undefined): string {
    return `${scenario}\u0000${plugin ?? ''}`;
}

/** The two Multibody tabs, by their ids. */
const runTabs: Record<RunTabId, RunsTab> = {
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-multibody': new RunsTab('analysis-multibody', 'analysis'),
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'qualification-multibody': new RunsTab('qualification-multibody', 'qualification'),
};

/** Say one thing to both of the Multibody tabs. */
function eachRunTab(say: (view: SimulationView, tab: RunTabId) => void): void {
    for (const tab of RUN_TABS) {
        say(runTabs[tab].view, tab);
    }
}
const tabs = new Tabs(byId('tabs'), onTabSelected);
const designTabs = new Tabs(byId('design-tabs'), (tab) => onInnerSelected('design', tab));
const analysisTabs = new Tabs(byId('analysis-tabs'), (tab) => onInnerSelected('analysis', tab));
const manufacturingTabs = new Tabs(byId('manufacturing-tabs'), (tab) => onInnerSelected('manufacturing', tab));
const qualificationTabs = new Tabs(byId('qualification-tabs'), (tab) => onInnerSelected('qualification', tab));
const operationsTabs = new Tabs(byId('operations-tabs'), (tab) => onInnerSelected('operations', tab));

/** The strip of studies inside each of the two Analysis tabs that hold one. */
const studyTabs = Object.fromEntries(
    DISCIPLINE_TABS.map((tab) => [
        tab,
        new Tabs(byId(`${tab}-tabs`), (study) => {
            if (analysisTabs.current === tab) {
                onInnerSelected('analysis', study);
            }
        }),
    ]),
) as Record<DisciplineTabId, Tabs>;

/** Each tab that holds a strip of its own - the panel's groups, and FEA and CFD - and that strip. */
const groups: Partial<Record<TabId, Tabs>> = {
    design: designTabs,
    analysis: analysisTabs,
    ...studyTabs,
    manufacturing: manufacturingTabs,
    qualification: qualificationTabs,
    operations: operationsTabs,
};

/** The 3D view's module, once it has loaded; undefined before, and for good if it could not. */
type Scene = typeof import('./scene');
let scene: Scene | undefined;

/**
 * The 3D view, loaded apart from everything else.
 *
 * 'eager' keeps it in this bundle - the panel's CSP loads one script and no
 * other - while still running it only when asked, so that its failure is a
 * rejected promise here rather than an exception in the middle of loading this
 * file. What it cannot draw it says where it would have drawn it, and the
 * controls that only move a model go, since there is none to move.
 */
const sceneLoaded: Promise<Scene | undefined> = import(/* webpackMode: "eager" */ './scene').then(
    (module) => {
        scene = module;
        scene.setShowMetadata(metadataCheckbox?.checked ?? true);
        // And the callout boxes, and any prices that arrived before it did.
        scene.setLabels(labels.current);
        scene.setComponentPrices(prices?.texts ?? {});
        // What the box says, should it have been changed while this loaded.
        scene.setAutoFit(view3d.autoFitting);
        // And the projection, should it have been chosen while this loaded.
        scene.setPerspective(view3d.projection === 'perspective');
        // And the grid and the axes, should they have been ticked again while
        // this loaded ('panelChoices').
        applyPanelChoice();
        if (module.onCpu) {
            // Drawn by the CPU, the model does not turn on its own: a frame
            // every 16 ms is what the CPU cannot afford. The box
            // says so, and ticking it turns it on regardless - on the CAM
            // tab's panel too, which is the same view.
            view3d.setAnimate(false);
            viewCam.setAnimate(false);
        }
        // And the same once WebGL stops working and the CPU takes over.
        module.onDrawnInSoftware(() => turn(false));
        // Where the camera is, said in the view panel as it moves - however it
        // was moved: a drag, the damping after it, Animate, a SpaceMouse.
        module.onViewChange(follow3dCamera);
        updateViewPanels();
        return module;
    },
    (error: unknown) => {
        reportFailure('The 3D view could not start', error);
        const controls = document.querySelector('.viewer-controls') as HTMLElement | null;
        if (controls !== null) {
            controls.hidden = true;
        }
        sceneFailed = true;
        updateViewPanels();
        return undefined;
    },
);

/** Whether the 3D view failed to start, which its view panel then says. */
let sceneFailed = false;

/**
 * What is ticked, for the whole Design group.
 *
 * One answer across 3D, 2D and Draft: what somebody wants to look at is a
 * property of the object, not of the tab it is being looked at on, so switching
 * tabs shows the same selection and a box cleared on one is cleared on the
 * others. Cleared when the object changes, and only then -- the same object
 * shown again (an edit saved, a re-render) keeps it, for the reason the camera
 * is kept. See 'Selection'.
 */
const selection = new Selection();

/**
 * What the callout boxes at the bottom of the 3D and 2D tabs' control panes say:
 * which of component names, component prices, port names and interface names
 * are written on the object (see 'labels.ts').
 *
 * One answer for both tabs, as 'selection' is, and kept from one object to the
 * next: it is how somebody wants the object annotated, not anything about it.
 */
const labels = new Labels();

/**
 * What each render tab shows, and who draws it - one thing each, not a choice:
 * which file type and which package a file is written as is chosen where it is
 * saved, in "Save to ..." (docs/design/export-and-render.md, 10.1).
 *
 * The 2D tab shows PartCAD's own projection, as an SVG - or as a PNG where its
 * panel asks for a shaded picture ('picture2d', 10.2); Draft shows PartCAD's own
 * drawing, '//builtin/draft', as an SVG - the sheet it draws in every type it writes.
 */
const renderViews: Partial<Record<TabId, RenderView>> = {
    // eslint-disable-next-line @typescript-eslint/naming-convention
    '2d': new RenderView(panes['2d'], {
        format: 'svg',
        labels,
        floatingSave: true,
        onChange: () => renderTab('2d'),
        onSave: () => saveFromTab('2d'),
    }),
    draft: new RenderView(panes.draft, {
        format: 'svg',
        plugin: '//builtin/draft',
        onChange: () => renderTab('draft'),
        onSave: () => saveFromTab('draft'),
    }),
};

/**
 * What each render tab's picture on screen was asked with besides its type:
 * the viewpoint, the section, the links, the overlays and the callouts - what a
 * render saved from the tab is asked with too, so that the file is the picture.
 */
const renderShown: Partial<Record<TabId, Record<string, unknown>>> = {};

/** Said for a tab whose Save is pressed with nothing on it yet. */
const NOTHING_ON_SCREEN = 'Nothing to save yet: there is no picture on screen.';

/** "Save to ..." from a render tab: the picture it shows, to a type and a place the user chooses. */
function saveFromTab(tab: TabId): void {
    const extras = renderShown[tab];
    const ready = extras !== undefined && renderViews[tab]?.saveable === true;
    saveTo({ tab, shown: ready ? extras : undefined, nothingYet: ready ? undefined : NOTHING_ON_SCREEN });
}

/**
 * "Save to ..." from the 3D view: the object as it is looked at - from where, and
 * cut to what. Nothing to save until there is an object on screen.
 */
function saveFrom3d(): void {
    if (shown === undefined || scene === undefined) {
        saveTo({ tab: '3d', nothingYet: 'Nothing to save yet: there is no object on screen.' });
        return;
    }
    const viewpoint = scene.viewpoint();
    const filter = objectTree.filter();
    const overlay = objectTree.overlay();
    saveTo({
        tab: '3d',
        // What the view draws, as far as a render can carry it (review T6 of
        // stage 8 part B1): from where and which way up, cut to what, with
        // which links, shaded, with the overlays and callouts ticked, at the
        // view's own size. Not perspective, pan, zoom or opacity: a render
        // frames the whole object, and draws it solid.
        shown: {
            viewportOrigin: viewpoint?.origin,
            viewportUp: viewpoint?.up,
            section: sectionRequest(designSection) ?? undefined,
            filter: filterIsEmpty(filter) ? undefined : filter,
            style: 'shaded',
            size: renderSize(scene.viewSize()),
            withPorts: overlay.ports || undefined,
            withInterfaces: overlay.interfaces || undefined,
            withInternals: overlay.internals || undefined,
            ports: overlay.select.length > 0 ? overlay.select : undefined,
            ...renderOptions(labels.current),
        },
    });
}

/** The largest side a picture PartCAD renders may have, in pixels ('render_raster.MAX_SIDE'). */
const MAX_RENDER_SIDE = 7680;

/** The view's size as a render is asked for it, '<width>x<height>', scaled down to fit the renderer's bound. */
function renderSize(size: [number, number] | undefined): string | undefined {
    if (size === undefined) {
        return undefined;
    }
    const scale = Math.min(1, MAX_RENDER_SIDE / Math.max(size[0], size[1]));
    return `${Math.max(16, Math.round(size[0] * scale))}x${Math.max(16, Math.round(size[1] * scale))}`;
}

/**
 * The control pane of each render tab: what the object is made of, as boxes.
 *
 * The same tree the 3D view has, asked for the same reason and read differently:
 * nothing here can switch a shape off on a stage, because the picture is made by
 * PartCAD and arrives as a file. So the ticked boxes become a filter sent with
 * the render ('Tree.filter()'), and on the 2D tab also the port overlays to draw
 * on it ('Tree.overlay()').
 *
 * Two options separate them from the 3D view's. Draft lists no ports or
 * interfaces: a dimensioned drawing is of the solid, and nothing is drawn at a
 * port in one. And both fix the root's box ticked -- the object is what is being
 * rendered, so there is no picture with it cleared.
 *
 * What starts out ticked is *not* one of them: all three share one selection, so
 * one of them deciding otherwise would show a different answer on each tab. So
 * the 2D tab's first picture of an object that declares ports has them drawn on
 * it, because that is what the panel beside it says -- the panel and the picture
 * agreeing is worth more than a cleaner default.
 */
const renderTrees: Partial<Record<TabId, Tree>> = {
    // eslint-disable-next-line @typescript-eslint/naming-convention
    '2d': new Tree(renderViews['2d']!.treeHost, () => onBoxChanged(), undefined, {
        lockRoot: true,
        selection,
    }),
    draft: new Tree(renderViews.draft!.treeHost, () => onBoxChanged(), undefined, {
        ports: false,
        lockRoot: true,
        selection,
    }),
};

/**
 * How long a tick waits before the render it asks for is sent, in milliseconds.
 *
 * A render is a round trip to the daemon and a drawing is minutes of one, while
 * choosing what to look at is several ticks in a row: three boxes cleared one
 * after another would otherwise be three renders, the first two of them already
 * stale as they were asked for. Short enough to feel immediate, long enough to
 * gather a handful of clicks.
 */
const SELECTION_SETTLE_MS = 400;

const settling: Partial<Record<TabId, ReturnType<typeof setTimeout>>> = {};

/**
 * A box was ticked or cleared, on whichever tab is on screen.
 *
 * The selection is shared, so this is one handler for all three: the 3D view
 * redraws (it owns the geometry and can), and the two render tabs are answered
 * by the daemon, so what they had is no longer what the panel says -- their
 * pictures are forgotten and the one on screen is asked for again.
 */
function onBoxChanged(): void {
    scene?.showItems(objectTree.visible());
    for (const tab of RENDER_TABS) {
        // No longer the picture the panel describes. Dropped rather than
        // re-rendered: a tab nobody is looking at is rendered when it is opened,
        // which is the rule every other tab of this panel keeps.
        requested.delete(tab);
        awaiting.delete(tab);
    }
    const open = tabs.current === 'design' ? designTabs.current : undefined;
    if (open === undefined || !isRenderTab(open)) {
        return;
    }
    settleRender(open);
}

/**
 * Render a render tab again once what it is asked with has stopped changing:
 * a box ticked, a section slider let go, an axis chosen in its view panel.
 */
function settleRender(open: TabId): void {
    const pending = settling[open];
    if (pending !== undefined) {
        clearTimeout(pending);
    }
    settling[open] = setTimeout(() => {
        delete settling[open];
        if (tabs.current === 'design' && designTabs.current === open) {
            renderTab(open);
        }
    }, SELECTION_SETTLE_MS);
}

// What the 3D view is showing, as a tree of items to switch on and off. It lives
// beside the canvas rather than over it, with the Metadata and Animate boxes and
// the Opacity slider under it: all of them say what is drawn, so all of them are
// one pane.
const objectTree = new Tree(
    byId('tree'),
    () => onBoxChanged(),
    // Pointing at a part or a sub-assembly flickers it, which is the one thing that
    // says "this row is that shape" without moving the camera.
    (items) => scene?.flicker(items),
    { selection },
);

// What a shape's metadata says about its elements - the angle and direction of a
// sheet metal bend, written against its line - pinned to them as callouts. On by
// default: it is information the geometry cannot show. The box is offered only
// while the model on screen has something to pin (see 'offerMetadata'), and its
// state is kept across shows, so switching it off stays off for the next object.
const metadataControl = document.getElementById('metadata-control') as HTMLElement | null;
const metadataCheckbox = document.getElementById('metadata-checkbox') as HTMLInputElement;
if (metadataCheckbox) {
    metadataCheckbox.addEventListener('change', (event) => {
        scene?.setShowMetadata((event.target as HTMLInputElement).checked);
    });
}

// The callout boxes, under the tree: on the 3D view they are written by the scene
// over what the tree draws, and the prices are asked for here when that box is
// ticked; on the 2D tab they are sent with the render.
const labelBoxes3d = new LabelBoxes(byId('labels-3d'), labels);

labels.onChange((key) => {
    scene?.setLabels(labels.current);
    if (key === 'comments') {
        // The 3D view's alone: the 2D tab's picture says nothing about comments,
        // so it is not the picture of anything else now and is left alone.
        askComments();
        return;
    }
    if (key === 'componentPrices') {
        // Asked for, or stopped, here only while the 3D view is on screen: the
        // 2D tab's picture asks for its own prices with the render it is.
        askPrices();
    }
    if (key === 'materials') {
        // The same, for where each material is.
        askMaterials();
    }
    // No longer the picture the boxes describe: forgotten, and asked for again
    // if it is the one on screen, once the boxes have settled - as a box of the
    // tree does. One still being drawn is stopped, so the daemon is not kept on
    // it meanwhile. Draft writes none of them, and is left alone.
    if (awaiting.has('2d')) {
        cancelTab({ type: 'cancelTab', tab: '2d' });
    }
    requested.delete('2d');
    awaiting.delete('2d');
    if (tabs.current === 'design' && designTabs.current === '2d') {
        settleRender('2d');
    }
});

/** The kinds of object anybody sells, and so the ones whose components have prices. */
const PRICED_KINDS = ['part', 'assembly', 'scene'];

/**
 * What each component of the object on screen costs, as its callout writes it,
 * once the daemon has said: by the object it is ('<package>:<name>'), for the
 * show it was asked for ('identify').
 */
let prices: { object: string; texts: Record<string, string> } | undefined;

/**
 * Ask what each component of the object on screen costs, if the Component
 * prices box is ticked and the 3D view is the tab on screen: 'supply.prices',
 * the Buy tab's quote shared out over the components.
 *
 * Asked once per show, the same object's included - an edit saved may have
 * added a part - and only once the 3D view is looked at ('onLeafSelected'): a
 * quote goes out to every supplier, and the daemon serves one request at a
 * time, so a quote nobody is looking at would hold up the tab somebody is.
 * What was known about the same object is kept on screen meanwhile; another
 * object's is not.
 *
 * The box cleared while a quote is out stops it, for the same reason.
 */
function askPrices(): void {
    if (!labels.get('componentPrices') || shown === undefined) {
        stopPrices();
        labelBoxes3d.setNote(undefined);
        return;
    }
    if (tabs.current !== 'design' || designTabs.current !== '3d' || requested.has('design')) {
        return;
    }
    // Another object's prices go first, whether or not this one has any: they
    // are keyed by object, and nothing of the last object may be priced here.
    if (prices !== undefined && prices.object !== identify(shown)) {
        prices = undefined;
        scene?.setComponentPrices({});
    }
    if (!shown.package || !PRICED_KINDS.includes(shown.kind ?? '')) {
        labelBoxes3d.setNote('Only a part, an assembly or a scene is bought, so nothing here has a price.');
        return;
    }
    requested.add('design');
    labelBoxes3d.setNote(working('Asking the suppliers what each component costs…'));
    request('design');
}

/**
 * Stop a quote that is out, if one is: its answer is dropped by its token, and
 * the host is told so that the daemon stops working on it. An answer that has
 * already arrived is kept, so ticking the box again shows it at once.
 */
function stopPrices(): void {
    if (!labels.get('componentPrices')) {
        // What is on its way is no longer to be written on anything, and is asked for when it is.
        if (componentPricesToCome.waiting) {
            requested.delete('design');
        }
        componentPricesToCome.forget();
    }
    if (!awaiting.has('design')) {
        return;
    }
    awaiting.delete('design');
    requested.delete('design');
    cancelTab({ type: 'cancelTab', tab: 'design' });
}

/** What the components cost has arrived, or why it has not. */
function onPrices(data: PricesData | undefined, error: string | undefined): void {
    if (error !== undefined || data === undefined || data === null) {
        // Nothing on screen may go on saying what an earlier quote said: an
        // edit saved and quoted again that failed leaves no price at all. And
        // a failure is not an answer to keep: the box ticked again, or the 3D
        // view looked at again, asks afresh.
        prices = undefined;
        scene?.setComponentPrices({});
        requested.delete('design');
        labelBoxes3d.setNote(`No prices: ${error ?? 'PartCAD said nothing about them.'}`);
        return;
    }
    const texts: Record<string, string> = {};
    for (const [name, quoted] of Object.entries(data.prices ?? {})) {
        texts[name] = formatPrice(quoted.price, quoted.currency);
    }
    prices = { object: identify(shown), texts };
    scene?.setComponentPrices(texts);
    const again = componentPricesToCome.answered(data);
    labelBoxes3d.setNote(
        again !== undefined
            ? `${data.message ?? 'Some of these are still to be quoted'}: asked again at ${again.toLocaleTimeString()}.`
            : Object.keys(texts).length === 0
              ? 'No supplier quoted a price for any of these. Declare a supplier in partcad.yaml to see prices.'
              : undefined,
    );
}

/** The kinds of object made of materials, and so the ones whose materials have clusters. */
const MADE_KINDS = ['part', 'assembly', 'scene'];

/**
 * Where each material of the object on screen is, once the daemon has said:
 * pinned on the stage once this show's geometry is on it, which an answer to a
 * box ticked while it was still loading can beat (see 'held.ts').
 */
const heldClusters = new HeldForShow<MaterialCluster[]>((clusters) => scene?.setMaterialClusters(clusters));

/**
 * Ask where each material of the object on screen is, if the Materials box is
 * ticked and the 3D view is the tab on screen: 'cmf.clusters', worked out in a
 * sandbox from the object's tree.
 *
 * Asked once per show, under the 3D tab's own id - nothing else is asked under
 * it - and only once the 3D view is looked at ('onLeafSelected'), for the
 * reason the prices are: the daemon serves one request at a time. A cluster
 * names the nodes of one tree, so the show that follows drops what was pinned
 * ('scene.ts') and this asks again. The box cleared while the answer is on its
 * way stops it. A show cut to a section asks of what the cut keeps, so that a
 * callout names nothing that is not drawn.
 */
function askMaterials(): void {
    if (!labels.get('materials') || shown === undefined) {
        stopMaterials();
        labelBoxes3d.setNote(undefined, 'materials');
        return;
    }
    if (tabs.current !== 'design' || designTabs.current !== '3d' || requested.has('3d')) {
        return;
    }
    if (!shown.package || !MADE_KINDS.includes(shown.kind ?? '')) {
        labelBoxes3d.setNote('Only a part, an assembly or a scene is made of a material.', 'materials');
        return;
    }
    requested.add('3d');
    labelBoxes3d.setNote(working('Finding where each material is…'), 'materials');
    request('3d', shown.section ? { section: shown.section } : {});
}

/** Stop finding the clusters, if that is under way; one already found is kept on screen. */
function stopMaterials(): void {
    if (!awaiting.has('3d')) {
        return;
    }
    awaiting.delete('3d');
    requested.delete('3d');
    cancelTab({ type: 'cancelTab', tab: '3d' });
}

/** Where each material is has arrived, or why it has not. */
function onMaterials(data: MaterialClustersData | undefined, error: string | undefined): void {
    if (error !== undefined || data === undefined || data === null) {
        heldClusters.arrive([]);
        // Not an answer to keep: the box ticked again asks afresh.
        requested.delete('3d');
        labelBoxes3d.setNote(`No materials: ${error ?? 'PartCAD said nothing about them.'}`, 'materials');
        return;
    }
    heldClusters.arrive(data.clusters ?? []);
    // An object nothing of which states what it is made of is not this pane's to
    // say: PartCAD says it, as a WARNING, in the words 'pc render
    // --with-materials' says it in, and the panel shows it in front of the user as
    // it shows every warning of the daemon's (see 'banners.ts').
    labelBoxes3d.setNote(undefined, 'materials');
}

/*
 * Comments: the threads the objects drawn carry, and writing one.
 *
 * Asked for ('comment.list') when the Comments box is ticked and the 3D view is
 * on screen, once per show - every object the tree draws, each once, and where
 * each thread about a face or an edge is - and pinned once the show is on the
 * stage ('heldComments'). While the box is ticked the model is clickable: a
 * click on a part shown on its own asks which face or edge it landed on
 * ('comment.locate') and starts a thread about that; a click on a part of an
 * assembly starts one about the link it is, on the assembly; a click on a
 * thread's callout answers it. Each opens the dialog ('commentDialog.ts'), and
 * what is posted goes to the host, which signs it with this machine's git
 * identity and has it written ('comment.add'); the comments are then asked for
 * again, and the one just written is on the model.
 */

/** The comments of the objects on screen, once the daemon has said; pinned once the show's geometry is on the stage. */
const heldComments = new HeldForShow<CommentsData>((data) => pinComments(data));

/** What the daemon said about the comments of the show on screen, or undefined until it has. */
let commentsShown: CommentsData | undefined;

/** Whether this show's comments were asked for, and the token of each question about comments in flight. */
let commentsAsked = false;
const commentQuestions = new Map<number, 'comments' | 'locate' | 'add' | 'attach'>();

/** The dialog comments are written in; made the first time it is needed. */
let commentDialog: CommentDialog | undefined;

/** What the comment being written is about: on which object, of which kind, in which thread, about what. */
let commentDraft:
    | {
          object: string;
          kind: string | null;
          thread?: number;
          /** The first comment of that thread, as it was read: the daemon writes the reply only where it still starts so. */
          answering?: { name: string; date: string; text: string };
          ref?: string;
          /** The node clicked, while which face or edge it is is being found ('locating', its token). */
          path?: number[];
          locating?: number;
          posting?: number;
      }
    | undefined;

/** Which draft each request for files to attach was made for: what it picks goes to that draft or nowhere. */
const attachingFor = new Map<number, NonNullable<typeof commentDraft>>();

/** Another show, or none: what was known about comments was of the last one, and nothing is being written. */
function resetComments(): void {
    // Not clickable until the new show's geometry is on the stage and
    // 'askComments' says it is: a click until then lands on the last object's,
    // and would be taken for one on the new one.
    scene?.setPicking(undefined);
    heldComments.reset();
    commentsShown = undefined;
    commentsAsked = false;
    commentQuestions.clear();
    attachingFor.clear();
    commentDialog?.close();
}

/** The folder of the package 'object' is declared in, once the daemon has said. */
function packageDirectory(object: string): string | undefined {
    return commentsShown?.objects?.[object]?.directory || undefined;
}

/** The name of the object on screen as a comment is written on it: its root's, or its package's and name. */
function shownObjectName(): string | undefined {
    if (shown === undefined) {
        return undefined;
    }
    const name = shown.object?.name;
    if (name) {
        return name;
    }
    return shown.package && shown.name ? `${shown.package}:${shown.name}` : undefined;
}

/** A new question about comments, by its token. */
function commentQuestion(kind: 'comments' | 'locate' | 'add' | 'attach'): number {
    lastToken += 1;
    commentQuestions.set(lastToken, kind);
    return lastToken;
}

/**
 * Ask for the comments of the object on screen, if the Comments box is ticked
 * and the 3D view is the tab on screen - and make the model clickable while it
 * is ticked, or stop it being. 'again' asks even though this show has asked:
 * what a comment just written changed.
 */
function askComments(again = false): void {
    const ticked = labels.get('comments');
    const onScreen = tabs.current === 'design' && designTabs.current === '3d';
    // Not before this show's geometry is on the stage: until then what is drawn
    // is the last show's, and a click on it would be taken for one on this.
    const staged = heldComments.isOnStage;
    scene?.setPicking(ticked && onScreen && staged && shown?.object ? onPicked : undefined);
    if (!ticked || shown === undefined) {
        labelBoxes3d.setNote(undefined, 'comments');
        commentDialog?.close();
        return;
    }
    if (!onScreen || (commentsAsked && !again)) {
        return;
    }
    const root = shown.object;
    const name = shownObjectName();
    if (!root || !name || !shown.package) {
        labelBoxes3d.setNote(
            'PartCAD did not say which package this is in, so its comments cannot be read.',
            'comments',
        );
        return;
    }
    commentsAsked = true;
    if (commentsShown === undefined) {
        labelBoxes3d.setNote(working('Reading the comments…'), 'comments');
    }
    askHostComments({ type: 'fetchComments', token: commentQuestion('comments'), objects: objectNames(root, name) });
}

/** The comments have arrived, or why they have not. */
function onComments(data: CommentsData | undefined, error: string | undefined): void {
    if (error !== undefined || data === undefined || data === null) {
        // Not an answer to keep: the box ticked again asks afresh.
        commentsAsked = false;
        labelBoxes3d.setNote(`No comments: ${error ?? 'PartCAD said nothing about them.'}`, 'comments');
        return;
    }
    commentsShown = data;
    heldComments.arrive(data);
    // A dialog opened before they arrived can attach files now that where the
    // package is is known.
    if (commentDraft !== undefined && commentDialog?.isOpen) {
        commentDialog.setCanAttach(packageDirectory(commentDraft.object) !== undefined);
    }
    const { threads, comments } = countThreads(data);
    const how = shown?.object?.assembly?.length
        ? 'click a part to start a thread about it'
        : 'click the model to start a thread about a face or an edge';
    labelBoxes3d.setNote(
        threads === 0
            ? `No comments yet: ${how}.`
            : `${comments} comment${comments === 1 ? '' : 's'} in ${threads} thread${threads === 1 ? '' : 's'}: ` +
                  `click one to answer it, or ${how}.`,
        'comments',
    );
}

/** Pin every thread on the stage, as the tree on screen places them. */
function pinComments(data: CommentsData): void {
    const root = shown?.object;
    if (scene === undefined || !root) {
        return;
    }
    scene.setCommentPins(pinThreads(root, data, shownObjectName()), openThread);
}

/** Why nothing can be written on an object, where nothing can; undefined where it can, or is not known yet. */
function readOnlyReason(object: string): string | undefined {
    const found = commentsShown?.objects?.[object];
    if (found === undefined || found.writable !== false) {
        return undefined;
    }
    return (
        `${object} is not declared in a partcad.yaml a comment can be written into - one a plugin supplies, or a ` +
        'Jinja2 template - so it can be read here but not answered.'
    );
}

/** The dialog, made the first time it is needed. */
function dialog(): CommentDialog {
    commentDialog ??= new CommentDialog(document.body);
    return commentDialog;
}

/** Open the dialog for a comment on 'object': its heading, what it is about, and the thread it answers. */
function openDialog(
    draft: NonNullable<typeof commentDraft>,
    title: string,
    subject: string,
    ready: boolean,
    pin?: ThreadPin,
): void {
    commentDraft = draft;
    dialog().open({
        title,
        subject,
        ready,
        thread: pin?.thread,
        readOnly: readOnlyReason(draft.object),
        // Not until the daemon has said where the package is ('onComments').
        canAttach: packageDirectory(draft.object) !== undefined,
        onAttach: () => {
            const directory = packageDirectory(draft.object);
            if (directory === undefined) {
                return;
            }
            const token = commentQuestion('attach');
            attachingFor.set(token, draft);
            askHostComments({ type: 'attachFiles', token, directory });
        },
        onPost: (text, attachments) => postComment(text, attachments),
        onClose: () => {
            commentDraft = undefined;
            scene?.setPendingMarker();
        },
        onOpenerGone: (thread) => scene?.focusReplyWhenDrawn(thread),
    });
}

/** A thread's callout was clicked: answer it. */
function openThread(pin: ThreadPin): void {
    if (commentDialog?.isOpen) {
        return;
    }
    scene?.setPendingMarker();
    // What the thread starts with, as it was read: a thread is named by its
    // position, and one removed before it since would make that another's.
    const first = pin.thread.comments[0];
    openDialog(
        {
            object: pin.object,
            kind: pin.kind,
            thread: pin.thread.index,
            answering: first ? { name: first.name, date: first.date, text: first.text } : undefined,
            ref: pin.thread.ref ?? undefined,
        },
        'Reply',
        threadHeading(pin),
        true,
        pin,
    );
}

/** The model was clicked while the Comments box is ticked: start a thread about what was clicked. */
function onPicked(picked: { path: number[]; point: [number, number, number]; tolerance: number }): void {
    const root = shown?.object;
    const object = shownObjectName();
    if (!root || !object || shown === undefined || commentDialog?.isOpen) {
        return;
    }
    const short = object.split(':').pop() || object;
    const kind = shown.kind ?? null;
    if ((root.assembly ?? []).length > 0) {
        // A part of an assembly: what the assembly calls the link it is, down to it.
        const ref = linkRef(root, picked.path) || undefined;
        scene?.setPendingMarker(picked.path, picked.point);
        openDialog({ object, kind, ref }, 'New comment', `On ${ref ?? 'the whole object'} of ${short}`, true);
        return;
    }
    if (!ELEMENT_KINDS.includes(kind ?? '')) {
        openDialog({ object, kind }, 'New comment', `On ${short}`, true);
        return;
    }
    // A part or a sketch on its own: which face or edge is the daemon's to say.
    scene?.setPendingMarker(picked.path, picked.point);
    const token = commentQuestion('locate');
    openDialog({ object, kind, locating: token, path: picked.path }, 'New comment', `On ${short}`, false);
    // Unless it says why nothing can be written on it, the dialog waits, and a banner says what for.
    if (readOnlyReason(object) === undefined) {
        dialog().setStatus(working(`Finding what was clicked on ${short}…`));
    }
    askHostComments({
        type: 'locateComment',
        token,
        object,
        kind: kind ?? 'part',
        point: picked.point,
        tolerance: picked.tolerance,
    });
}

/** Which face or edge was clicked has arrived, or why it has not. */
function onLocated(token: number, data: CommentLocated | undefined, error: string | undefined): void {
    if (commentDraft?.locating !== token) {
        return;
    }
    commentDraft.locating = undefined;
    const short = commentDraft.object.split(':').pop() || commentDraft.object;
    if (error !== undefined || data === undefined || data === null) {
        // Still worth writing, on the part as a whole - and said so, over the dialog.
        commentDraft.ref = undefined;
        dialog().setSubject(`On ${short}`, true);
        dialog().setStatus('');
        reportMessage({
            level: 'error',
            title: 'Which face or edge was clicked could not be found',
            text: `${error ?? 'PartCAD said nothing about it.'}\nThe comment is about ${short} as a whole.`,
        });
        return;
    }
    commentDraft.ref = data.ref;
    dialog().setSubject(`On ${data.about} of ${short}`, true);
    dialog().setStatus('');
    // On the face or the edge itself, where its callout will be.
    scene?.setPendingMarker(commentDraft.path, data.at);
}

/** Post was pressed: have the host write it. */
function postComment(text: string, attachments: string[]): void {
    if (commentDraft === undefined) {
        return;
    }
    const token = commentQuestion('add');
    commentDraft.posting = token;
    // The dialog waits while it is written, and the host's notification says so.
    dialog().setBusy(true);
    dialog().setStatus('');
    askHostComments({
        type: 'addComment',
        token,
        object: commentDraft.object,
        kind: commentDraft.kind,
        thread: commentDraft.thread,
        answering: commentDraft.answering,
        ref: commentDraft.ref,
        text,
        attachments: attachments.length > 0 ? attachments : undefined,
    });
}

/** The comment was written, or why it was not. */
function onAdded(token: number, data: CommentAdded | undefined, error: string | undefined): void {
    if (commentDraft?.posting !== token) {
        return;
    }
    commentDraft.posting = undefined;
    dialog().setBusy(false);
    if (error !== undefined || data === undefined || data === null) {
        // The dialog stays, with everything still typed, behind the banner.
        reportMessage({
            level: 'error',
            title: 'The comment was not written',
            text: error ?? 'PartCAD said nothing about why.',
        });
        return;
    }
    dialog().close();
    // What it changed: the comments are asked for again, and the one just
    // written goes on the model with the rest.
    askComments(true);
}

/** Files to attach have been picked, or why they could not be: for the draft they were picked for, if it is still open. */
function onAttached(token: number, data: { files?: string[] } | undefined, error: string | undefined): void {
    const draft = attachingFor.get(token);
    attachingFor.delete(token);
    if (draft === undefined || draft !== commentDraft || !commentDialog?.isOpen) {
        return;
    }
    if (error !== undefined) {
        reportMessage({ level: 'error', title: 'No files were attached', text: error });
        return;
    }
    dialog().setStatus('');
    dialog().addAttachments(data?.files ?? []);
}

/** One of the answers about comments has arrived: whichever question it answers is told. */
function onCommentsAnswer(message: CommentsAnswerMessage): void {
    const question = commentQuestions.get(message.token);
    if (question === undefined) {
        return;
    }
    commentQuestions.delete(message.token);
    if (question === 'comments') {
        // Dropped if another show has begun since: its own question is out.
        if (message.type === 'comments' && commentsAsked) {
            onComments(message.data as CommentsData | undefined, message.error);
        }
    } else if (question === 'locate') {
        onLocated(message.token, message.data as CommentLocated | undefined, message.error);
    } else if (question === 'add') {
        onAdded(message.token, message.data as CommentAdded | undefined, message.error);
    } else {
        onAttached(message.token, message.data as { files?: string[] } | undefined, message.error);
    }
}

/*
 * The view panel down the right of every tab that shows the object: how it is
 * looked at - the gizmo, the axis buttons, the viewpoint and its projection -
 * what it is cut to, and, on the 3D tab, Animate, Auto-fit and Opacity (see
 * 'viewPanel.ts').
 *
 * One per tab, because each tab looks at the object its own way: the 3D view
 * turns a camera, the 2D tab asks PartCAD for a picture from where the panel
 * says, an analysis turns the solver's mesh, Simulation has its pictures taken
 * from there. What a panel's parts do on its tab is decided here, in
 * 'capabilitiesOf', and what cannot work there says why.
 *
 * The section is the exception, and is one answer for the whole Design group,
 * for the reason the ticked boxes are ('selection'): what part of the object
 * somebody wants to see is a property of the object, not of the tab. So it is
 * held here ('designSection') and every Design panel shows it.
 *
 * 'viewPanels' itself is declared further up, before the analysis views.
 */

/** The 3D tab's: it moves the camera, as dragging the model does. */
const view3d = new ViewPanel(
    {
        onViewpoint: (viewpoint) => {
            holdStill();
            scene?.setViewpoint(viewpoint);
        },
        onResetView: () => scene?.resetView(),
        // Gradually, and from where it is looking: Animate goes on turning it.
        onFit: () => scene?.fit(),
        // Drawn with or without perspective from where it is: Isometric's
        // corner comes as a viewpoint, which holds the model still there.
        onProjection: (projection) => scene?.setPerspective(projection === 'perspective'),
        onSection: (section) => onSectionChanged(section),
        onSectionPreview: (ranges) => previewSection(view3d, ranges),
        onAnimate: (animate) => {
            turn(animate);
            keepPanelChoice('3d');
            keepPanelChoice('cam');
        },
        onAutoFit: (autoFit) => {
            scene?.setAutoFit(autoFit);
            keepPanelChoice('3d');
        },
        onOpacity: (opacity) => {
            scene?.setOpacity(opacity);
            keepOpacity('3d');
        },
        onExplode: (fraction, final) => explosion.slide(fraction, final),
        onGrid: (planes) => {
            scene?.setGrid(planes);
            keepPanelChoice('3d');
        },
        onAxes: (on) => {
            scene?.setAxes(on);
            keepPanelChoice('3d');
        },
        onExtraDetails: (on) => {
            extraDetails = on;
            redraw();
        },
    },
    // The ids the screenshot script drives these by.
    {
        target: true,
        animate: true,
        autoFit: true,
        projection: 'perspective',
        extraDetails: true,
        grid: true,
        ids: {
            animate: 'animate-checkbox',
            autoFit: 'autofit-checkbox',
            opacity: 'opacity-slider',
            opacityValue: 'opacity-value',
            explode: 'explode-slider',
            explodeValue: 'explode-value',
            reset: 'view-reset-button',
            projection: 'projection-select',
            extraDetails: 'extra-details-checkbox',
            grid: 'grid-',
            axes: 'axes-checkbox',
        },
    },
);
viewPanels['3d'] = view3d;

/**
 * How far apart the items of the assembly on screen are drawn, as the 3D tab's
 * Explode slider says: moved on the stage, by what PartCAD says each of them moves
 * (see 'explode.ts').
 */
const explosion = new Explosion({
    ask: (token) => fetchExplode({ type: 'fetchExplode', token }),
    apply: (offsets, fraction, moving, ports) => scene?.explode(offsets, fraction, moving, ports),
    onSettled: () => {
        // Pulled apart it is bigger than what the view was fitted to, and put
        // back together smaller: Auto-fit is whether the view follows.
        if (view3d.autoFitting) {
            scene?.fit();
        }
    },
    onFailed: (error) => {
        view3d.setExplode(0);
        reportMessage({ level: 'error', title: 'The assembly was not pulled apart', text: error });
    },
});

/**
 * The CAM tab's: the same panel as the 3D tab's, over the same view, without
 * "Extra details" - what is drawn there is what the machine makes, finely,
 * whatever the box says.
 */
const viewCam = new ViewPanel(
    {
        onViewpoint: (viewpoint) => {
            holdStill();
            scene?.setViewpoint(viewpoint);
        },
        onResetView: () => scene?.resetView(),
        onFit: () => scene?.fit(),
        onProjection: (projection) => scene?.setPerspective(projection === 'perspective'),
        onSection: (section) => onSectionChanged(section),
        onSectionPreview: (ranges) => previewSection(viewCam, ranges),
        onAnimate: (animate) => {
            turn(animate);
            keepPanelChoice('3d');
            keepPanelChoice('cam');
        },
        onAutoFit: (autoFit) => {
            scene?.setAutoFit(autoFit);
            keepPanelChoice('cam');
        },
        onOpacity: (opacity) => {
            scene?.setOpacity(opacity);
            keepOpacity('cam');
        },
        onGrid: (planes) => {
            scene?.setGrid(planes);
            keepPanelChoice('cam');
        },
        onAxes: (on) => {
            scene?.setAxes(on);
            keepPanelChoice('cam');
        },
    },
    { target: true, animate: true, autoFit: true, projection: 'perspective', grid: true },
);
viewPanels.cam = viewCam;

/** The tabs whose view panels' boxes are kept: the 3D view's two, and the Analysis tabs'. */
type PanelTab = '3d' | 'cam' | SolvedTabId;

/**
 * Hand the host a panel's boxes, which it ticks again in the next Digital
 * Thread: Grid and Axes; Animate, Auto-fit and Opacity on the 3D view's two; an
 * analysis result's "Conditions and findings on the model" on an Analysis tab.
 */
function keepPanelChoice(tab: PanelTab): void {
    const panel = viewPanels[tab];
    if (panel === undefined) {
        return;
    }
    const choice: PanelChoice = { planes: panel.gridPlanes, axes: panel.axesShown };
    if (tab === '3d' || tab === 'cam') {
        choice.animate = panel.animating;
        choice.autoFit = panel.autoFitting;
        choice.opacity = panel.opacityFraction;
    } else {
        choice.marks = caeResults[tab]?.marksOn ?? true;
    }
    savePanelChoice({ type: 'savePanelChoice', tab, choice });
}

/**
 * Keep a tab's Opacity once its slider rests: it says every step it is dragged
 * through, and each is not worth a write of the extension's state.
 */
const keepOpacity = (() => {
    const waiting: Partial<Record<'3d' | 'cam', ReturnType<typeof setTimeout>>> = {};
    return (tab: '3d' | 'cam'): void => {
        clearTimeout(waiting[tab]);
        waiting[tab] = setTimeout(() => {
            waiting[tab] = undefined;
            keepPanelChoice(tab);
        }, 400);
    };
})();

/** Tick the boxes as the host kept them, and draw what the panel on screen now says. */
function onPanelChoices(choices: PanelChoicesMessage['choices']): void {
    for (const tab of ['3d', 'cam', ...SOLVED_TABS] as PanelTab[]) {
        const choice = choices[tab];
        if (choice !== undefined) {
            viewPanels[tab]?.setPanelChoice(choice);
        }
    }
    // One view turns or does not, on whichever tab it is ('turn'): the 3D tab's
    // box says it for both. Drawn by the CPU it starts still, whatever was left
    // ticked on a machine that draws it otherwise.
    const animate = (choices['3d']?.animate ?? view3d.animating) && scene?.onCpu !== true;
    view3d.setAnimate(animate);
    viewCam.setAnimate(animate);
    applyPanelChoice();
    // An analysis's result draws them on its mesh, and on every mesh after it.
    for (const tab of SOLVED_TABS) {
        const panel = viewPanels[tab];
        if (panel !== undefined) {
            caeResults[tab]?.setGrid(panel.gridPlanes);
            caeResults[tab]?.setAxes(panel.axesShown);
            panel.setGridSpacing(caeResults[tab]?.gridSpacing());
            const marks = choices[tab]?.marks;
            if (marks !== undefined) {
                caeResults[tab]?.setMarks(marks);
            }
        }
    }
}

/**
 * Draw the view as the panel beside it says - its grid and axes, whether it
 * turns, whether it fits and how see-through it is: the CAM tab's when that is where the view is, the
 * 3D tab's otherwise. 'placeStage' does the same whenever the view moves
 * between the two.
 */
function applyPanelChoice(): void {
    const panel = drawnTab() === 'cam' ? viewCam : view3d;
    if (scene !== undefined) {
        scene.setGrid(panel.gridPlanes);
        scene.setAxes(panel.axesShown);
        panel.setGridSpacing(scene.gridSpacing());
        scene.setAutoFit(panel.autoFitting);
        scene.setOpacity(panel.opacityFraction);
        scene.setAutoRotate(panel.animating && !scene.onCpu);
    }
}

/**
 * Where the 2D tab's picture is to be looked at from, as its view panel set it;
 * undefined is from where the package's configuration says. Forgotten with the
 * object.
 */
let viewpoint2d: Viewpoint | undefined;

/**
 * The 2D tab's picture options, in its view panel (docs/design/
 * export-and-render.md, 10.2): its style, which decides whether an SVG or a PNG
 * is shown, and its background, size and turn, each working where the type
 * shown reads it ('updatePicture2d').
 */
const picture2d = new PictureControls(() => {
    updatePicture2d();
    rerender('2d');
});

/**
 * What the object's design types read ('output.formats', subject 'design', verb
 * 'render'): undefined until the 2D tab is first drawn for the object, 'asking'
 * while the daemon is asked, and asked again for every show - an edit can change
 * what a type reads.
 */
let designReads: TypeReads | 'asking' | undefined;

/**
 * Whether the object's design type 'type' reads 'option', as a control says it:
 * true until the daemon has said - nothing is disabled on a guess - and where it
 * could not.
 */
function designReading(type: string, option: string): Capability {
    return designReads instanceof TypeReads ? designReads.reading(type, option) : true;
}

/** What '-t' names for the Draft tab's drawing: '<package>:<type>', as 'output.formats' lists it. */
function draftType(): string {
    const view = renderViews.draft;
    return view?.plugin ? `${view.plugin}:${view.format}` : (view?.format ?? 'svg');
}

/**
 * Where the Draft tab's drawing is to be looked at from, as its view panel set
 * it - for a drawing that reads a viewpoint at all, which PartCAD's own does not.
 * Forgotten with the object.
 */
let viewpointDraft: Viewpoint | undefined;

/**
 * Ask what the object's design types read, once per show, and say it once it
 * is known: to the 2D tab's picture options and both render tabs' viewpoints.
 * 'then' runs once it is answered, or at once where it is known already.
 */
function withDesignReads(then?: () => void): void {
    if (designReads instanceof TypeReads) {
        then?.();
        return;
    }
    if (then !== undefined) {
        designReadsWaiting.push(then);
    }
    if (designReads === 'asking') {
        return;
    }
    designReads = 'asking';
    askFormats('2d', { subject: 'design', verb: 'render' }, (answer, error) => {
        // A daemon from before 'output.formats', or one that could not say:
        // nothing is known of what the types read, and nothing is disabled on a
        // guess.
        designReads = new TypeReads(error === undefined ? answer : undefined);
        updatePicture2d();
        updateViewPanels();
        designReadsWaiting.splice(0).forEach((waiting) => waiting());
    });
}

/** What waits for the object's design types' reads: the 2D tab's first picture. */
const designReadsWaiting: (() => void)[] = [];

/**
 * The 2D tab's type, as its style says, and which of its picture options the
 * type reads - each that does not saying which type does not read which option,
 * and which type does (7.2: in place of reasons written into the webview).
 */
function updatePicture2d(): void {
    const view = renderViews['2d'];
    if (view !== undefined) {
        view.format = format2d(picture2d.style);
    }
    picture2d.setReadings(pictureReadings(designReads instanceof TypeReads ? designReads : undefined, picture2d.style));
}

/** The type the 2D tab shows for a style ('pictureFormat'). */
const format2d = pictureFormat;

viewPanels['2d'] = new ViewPanel(
    {
        // Rendered once the view is settled - the gizmo let go, a button, a
        // field - and not while it is being dragged: a picture is a round trip.
        onViewpoint: (viewpoint, final) => {
            if (final) {
                viewpoint2d = viewpoint;
                rerender('2d');
            }
        },
        onResetView: () => {
            viewpoint2d = undefined;
            rerender('2d');
        },
        onSection: (section) => onSectionChanged(section),
    },
    // PartCAD draws the picture, in the projection its 'render:' section gives
    // it: its edges - what a PNG is unless it says 'style: shaded', and what an
    // SVG always is - without perspective.
    { target: false, projection: 'orthographic', picture: picture2d.element },
);
updatePicture2d();
viewPanels.draft = new ViewPanel(
    {
        // Only for a drawing that reads a viewpoint: PartCAD's own lays its
        // views out itself, and the panel says so ('viewCapabilities').
        onViewpoint: (viewpoint, final) => {
            if (final) {
                viewpointDraft = viewpoint;
                rerender('draft');
            }
        },
        onResetView: () => {
            viewpointDraft = undefined;
            rerender('draft');
        },
        onSection: onSectionChanged,
    },
    // A drawing's views are projections without perspective.
    { target: false, projection: 'orthographic' },
);

for (const tab of SOLVED_TABS) {
    const result = caeResults[tab];
    viewPanels[tab] = new ViewPanel(
        {
            onViewpoint: (viewpoint) => result?.setViewpoint(viewpoint),
            onResetView: () => result?.fit(),
            onProjection: (projection) => result?.setPerspective(projection === 'perspective'),
            // Let go: PartCAD cuts the result, and the pane draws the whole one
            // clipped to the section until the cut arrives ('analysis.ts').
            onSection: (section) => caeViews[tab]?.setSection(section),
            onSectionPreview: (ranges) => previewAnalysisSection(tab, ranges),
            onGrid: (planes) => {
                result?.setGrid(planes);
                viewPanels[tab]?.setGridSpacing(result?.gridSpacing());
                keepPanelChoice(tab);
            },
            onAxes: (on) => {
                result?.setAxes(on);
                keepPanelChoice(tab);
            },
        },
        { target: true, projection: 'perspective', grid: true },
    );
    if (result !== undefined) {
        result.onViewChange = throttled(() => updateAnalysisPanel(tab));
        result.onMarks = () => keepPanelChoice(tab);
    }
}

for (const tab of RUN_TABS) {
    viewPanels[tab] = new ViewPanel(
        {
            // The pictures drawn again from there, once it is settled: from what the
            // run left, never running it again (10.2).
            onViewpoint: (viewpoint, final) => {
                if (final) {
                    runTabs[tab].view.setViewpoint(viewpoint);
                }
            },
            onResetView: () => runTabs[tab].view.setViewpoint(undefined),
            onSection: () => {},
        },
        // The plugin's camera, which is an eye's.
        { target: false, projection: 'perspective' },
    );
}

for (const [tab, panel] of Object.entries(viewPanels) as [TabId, ViewPanel][]) {
    panes[tab].appendChild(panel.element);
}

// Brought out, a panel says where its view is looking from now: while it was
// folded away nothing told it (see 'follow3dCamera').
onToggle((side, expanded) => {
    if (side === 'right' && expanded) {
        view3d.setViewpoint(scene?.viewpoint());
        viewCam.setViewpoint(scene?.viewpoint());
        SOLVED_TABS.forEach((tab) => updateAnalysisPanel(tab));
    }
});

/**
 * What the object is cut to, for the whole Design group, as the view panels say;
 * null for the whole of it. Forgotten with the object, kept across a show of the
 * same one, for the reason the selection is.
 */
let designSection: Section | null = null;

/** What the geometry in the 3D view is cut to, as the show that brought it said. */
let shownSection: Section | null = null;

/** What the 3D view says of what PartCAD could not cut of the geometry on screen ('uncutNote'); undefined when it cut it all. */
let shownUncut: string | undefined;

/** Whether the PartCAD that sent the object can cut it at all: a show from one that cannot says nothing about a section. */
let sectionSupported = false;

/** How big the object is, which is what the section sliders span; undefined when nothing says. */
let designBounds: Bounds | undefined;

/** A function that runs at most every tenth of a second, however often it is called, and once more after the last call. */
function throttled(run: () => void): () => void {
    let waiting: ReturnType<typeof setTimeout> | undefined;
    let again = false;
    return () => {
        if (waiting !== undefined) {
            again = true;
            return;
        }
        run();
        waiting = setTimeout(function settle() {
            if (again) {
                again = false;
                run();
                waiting = setTimeout(settle, 100);
                return;
            }
            waiting = undefined;
        }, 100);
    };
}

/** The 3D view's camera moved: say where it is, in its view panel. */
const follow3dCamera = throttled(() => {
    if (view3d.side.expanded) {
        view3d.setViewpoint(scene?.viewpoint());
        viewCam.setViewpoint(scene?.viewpoint());
    }
});

/**
 * Animate, ticked or cleared on the 3D or the CAM tab: one view turns or does
 * not, whichever tab it is on, so the box of the other says the same.
 */
function turn(animate: boolean): void {
    view3d.setAnimate(animate);
    viewCam.setAnimate(animate);
    scene?.setAutoRotate(animate);
}

/**
 * A viewpoint chosen in the 3D view's panel holds still: Animate would turn the
 * model away from it at once. The box is cleared, so that what it says is what
 * the model does.
 */
function holdStill(): void {
    if (view3d.animating || viewCam.animating) {
        view3d.setAnimate(false);
        viewCam.setAnimate(false);
        scene?.setAutoRotate(false);
    }
}

/** How big each analysis tab's result is, as its section sliders were last told; undefined while there is none. */
const analysisBounds: Partial<Record<SolvedTabId, Bounds>> = {};

function sameBounds(a: Bounds | undefined, b: Bounds | undefined): boolean {
    if (a === undefined || b === undefined) {
        return a === b;
    }
    return [0, 1, 2].every((k) => a.min[k] === b.min[k] && a.max[k] === b.max[k]);
}

/**
 * A section slider of an analysis tab is being moved: its result clipped to
 * what the sliders say, while PartCAD is not asked - that waits for it to be let
 * go - or the preview ended (null), when the pane puts back what it holds.
 */
function previewAnalysisSection(tab: SolvedTabId, ranges: Partial<Record<SectionAxis, Range>> | null): void {
    // The tab's view knows what it holds for the section - a cut, one on its
    // way, or none - and whether its result is cut with its inside or hollow.
    if (caeViews[tab]?.preview(ranges === null ? null : clipBox(ranges)) === false) {
        viewPanels[tab]?.setSectionNote('Let go of the slider to cut: this view draws what it has without cutting it.');
    }
}

/** Forget what every analysis tab's result was cut to: another object, or none. */
function resetAnalysisSections(): void {
    for (const tab of SOLVED_TABS) {
        caeViews[tab]?.setSection(null);
        viewPanels[tab]?.setSection(null);
        viewPanels[tab]?.setSectionNote(undefined);
    }
}

/** An analysis's result changed, or its camera moved: what its view panel can do, and where it is looking from. */
function updateAnalysisPanel(tab: SolvedTabId): void {
    const panel = viewPanels[tab];
    const result = caeResults[tab];
    if (panel === undefined || result === undefined) {
        return;
    }
    panel.setCapabilities(capabilitiesOf(tab));
    panel.setGridSpacing(result.gridSpacing());
    // What the sliders span: the whole result, which is the part - or, for CFD,
    // the fluid filling it. Only said again when it changed, since saying it
    // puts the sliders back where the section has them.
    const bounds = result.bounds();
    if (!sameBounds(bounds, analysisBounds[tab])) {
        analysisBounds[tab] = bounds;
        panel.setBounds(bounds);
    }
    if (result.drawing === 'mesh') {
        const pole = result.pole;
        if (pole !== undefined) {
            panel.setPole(pole);
        }
        panel.setViewpoint(result.viewpoint());
    } else {
        panel.setViewpoint(undefined);
    }
}

/** Why a picture PartCAD renders cannot be animated, or made see-through. */
const STILL_PICTURE = 'A picture PartCAD renders holds still, and is drawn as it is';

/** Why the 2D tab's picture is drawn in the projection it is, whatever the view panel says. */
const RENDERED_PROJECTION =
    "PartCAD draws the picture in the projection the file type's 'render:' section gives it: " +
    "its edges without perspective, a shaded picture ('style: shaded') in perspective unless it says 'perspective: 0'";

/** What each part of a tab's view panel can do there; what cannot says why. */
function capabilitiesOf(tab: TabId): ViewCapabilities {
    const nothing = 'Nothing is shown';
    const known = Boolean(shown?.package);
    const kind = shown?.kind ?? '';
    let section: Capability = true;
    if (shown === undefined) {
        section = nothing;
    } else if (!known) {
        section = 'PartCAD did not say which package this belongs to, so it cannot be asked to cut it';
    } else if (kind === 'interface') {
        section = 'An interface is ports: there is no solid to cut';
    } else if (!sectionSupported) {
        section = 'This PartCAD cannot cut a section: update PartCAD to cut one';
    }

    if (tab === '3d' || tab === 'cam') {
        const failed = sceneFailed ? 'The 3D view could not start' : undefined;
        const viewing: Capability =
            failed ?? (scene === undefined ? 'The 3D view is starting' : shown ? true : nothing);
        // Drawn with or without perspective whether or not anything is shown:
        // the next object is drawn the way it says.
        const projection: Capability = failed ?? (scene === undefined ? 'The 3D view is starting' : true);
        // Ticked or cleared only where PartCAD said how what is on screen was
        // drawn: one that does not know the box draws every part as its visual.
        const extra: Capability =
            failed ??
            (shown === undefined || isDeclaration(shown.kind)
                ? nothing
                : !shown.package
                  ? 'PartCAD did not say which package this belongs to, so it cannot be drawn again'
                  : shown.extraDetails === undefined
                    ? 'This PartCAD draws every part as its visual: update PartCAD to draw the object as it is'
                    : true);
        // An assembly's alone: nothing else is items joined to one another.
        let explode: Capability | undefined;
        if (tab === '3d' && kind === 'assembly') {
            if (viewing !== true) {
                explode = viewing;
            } else if (shown?.exploded) {
                explode = "It is drawn pulled apart already ('exploded: true')";
            } else if (!known) {
                explode = 'PartCAD did not say which package this belongs to, so it cannot be asked how it comes apart';
            } else {
                explode =
                    (shown?.object?.assembly?.length ?? 0) > 1 ? true : 'There is only one item: nothing to pull apart';
            }
        }
        return {
            viewpoint: viewing,
            projection,
            section,
            animate: failed ?? true,
            opacity: failed ?? true,
            explode,
            extraDetails: tab === '3d' ? extra : undefined,
            // On what is shown, through its origin: nothing shown, no grid.
            grid: viewing,
        };
    }
    if (tab === '2d') {
        return {
            // Where the type shown reads a viewpoint (7.2: '--viewport-origin').
            viewpoint:
                shown === undefined
                    ? nothing
                    : known
                      ? designReading(format2d(picture2d.style), 'viewport_origin')
                      : 'PartCAD did not say which package this belongs to',
            projection: RENDERED_PROJECTION,
            section,
            animate: STILL_PICTURE,
            opacity: STILL_PICTURE,
        };
    }
    if (tab === 'draft') {
        const layout = 'A drawing lays its views out itself: the drawing package decides how each is drawn';
        return {
            // Where the drawing reads a viewpoint, which PartCAD's own does not
            // ('reads: [reproducible, credit]'): it lays its views out itself.
            viewpoint: shown === undefined ? nothing : designReading(draftType(), 'viewport_origin'),
            projection: layout,
            section,
            animate: STILL_PICTURE,
            opacity: STILL_PICTURE,
        };
    }
    if (isSolvedTab(tab)) {
        const drawing = caeResults[tab]?.drawing ?? 'nothing';
        const viewing =
            drawing === 'mesh'
                ? true
                : drawing === 'picture'
                  ? 'This result is a picture the solver drew, looked at from where it chose'
                  : 'Nothing has been drawn yet: a scenario is drawn once it has run';
        // A result is cut from the inside of the part it keeps, which only a
        // result drawn from the solver's volume does (see 'analysis.ts').
        const cuttable = caeViews[tab]?.sectionable;
        const cutting: Capability =
            drawing === 'picture'
                ? 'This result is a picture the solver drew: there is nothing in it to cut'
                : drawing === 'nothing'
                  ? viewing
                  : cuttable === true
                    ? true
                    : sentence(caeViews[tab]?.uncut ?? uncutReason(undefined));
        return {
            viewpoint: viewing,
            projection: viewing,
            section: cutting,
            // Through PartCAD's origin, on a result drawn in its frame.
            grid: viewing,
            animate: 'An analysis result holds still: its colours are the answer, to be read',
            opacity: 'An analysis result is drawn in the colours the solver gave it, which are the answer',
        };
    }
    // The two Multibody tabs: the viewpoint where the run's pictures read one ('output.formats').
    const pictures = 'The pictures are of the whole scene, as the run moved it';
    return {
        viewpoint:
            simulated(shown) && isRunTab(tab)
                ? runTabs[tab].view.viewpointReading()
                : 'This declares no multibody scenarios',
        projection: 'The pictures are drawn in perspective, as a camera sees the scene',
        section: pictures,
        animate: pictures,
        opacity: pictures,
    };
}

/** A clause made a sentence: its first letter a capital. */
function sentence(text: string): string {
    return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Every view panel, told what it can do now: the object, or what is known about it, changed. */
function updateViewPanels(): void {
    for (const [tab, panel] of Object.entries(viewPanels) as [TabId, ViewPanel][]) {
        if (isSolvedTab(tab)) {
            updateAnalysisPanel(tab);
        } else {
            panel.setCapabilities(capabilitiesOf(tab));
        }
    }
}

/** The Design group's panels, which share one section. */
function designPanels(): ViewPanel[] {
    return (['3d', '2d', 'draft', 'cam'] as TabId[])
        .map((tab) => viewPanels[tab])
        .filter((panel) => panel !== undefined);
}

/**
 * A section was chosen on one of the Design tabs: it is the section of all three.
 *
 * The 3D view is shown again, cut, when it is the tab on screen; the two render
 * tabs forget their pictures, which are no longer of what the panel says, and
 * the one on screen is rendered again - the rule a ticked box keeps.
 */
function onSectionChanged(section: Section | null): void {
    designSection = section;
    for (const panel of designPanels()) {
        panel.setSection(section);
    }
    const open = tabs.current === 'design' ? designTabs.current : undefined;
    for (const tab of RENDER_TABS) {
        if (tab !== open) {
            requested.delete(tab);
            awaiting.delete(tab);
        }
    }
    if (open !== undefined && isDrawnTab(open)) {
        redraw();
        if (asked === undefined) {
            // Nothing to ask for after all: the preview is all there is to end.
            scene?.previewSection(null);
        }
    } else if (open !== undefined && isRenderTab(open)) {
        rerender(open);
    }
}

/** The two Design tabs that draw the object on the stage: the 3D view, and the CAM tab's drawing of what its machine makes. */
function isDrawnTab(tab: TabId | undefined): boolean {
    return tab === '3d' || tab === 'cam';
}

/** The Design tab on screen, if it is one of 'isDrawnTab''s. */
function drawnTab(): '3d' | 'cam' | undefined {
    const open = tabs.current === 'design' ? designTabs.current : undefined;
    return open === '3d' || open === 'cam' ? open : undefined;
}

/**
 * What the stage holds or is to hold: the section the object is cut to, and how
 * it is drawn - the "Extra details" box, which is undefined from a PartCAD that
 * does not say, or what of the part's machine for the CAM tab.
 */
interface Drawing {
    section: Section | null;
    extraDetails?: boolean;
    cam?: CamRequest;
}

/** Whether two drawings are of the same thing. */
function sameDrawing(a: Drawing, b: Drawing): boolean {
    if (!sameSection(a.section, b.section)) {
        return false;
    }
    if (Boolean(a.cam) !== Boolean(b.cam)) {
        return false;
    }
    if (a.cam !== undefined && b.cam !== undefined) {
        return (a.cam.machine ?? '') === (b.cam.machine ?? '') && sameSettings(a.cam.settings, b.cam.settings);
    }
    // A PartCAD that does not know the box draws one way, whatever is asked.
    return a.extraDetails === undefined || b.extraDetails === undefined || a.extraDetails === b.extraDetails;
}

/** What the show on the stage was drawn as. */
let shownDrawing: Drawing = { section: null };

/** The drawing asked of the daemon and not heard back about, by its token. */
let asked: { token: number; drawing: Drawing } | undefined;

/** What the "Extra details" box says for the object on screen: undefined until a show says what it starts out as. */
let extraDetails: boolean | undefined;

/**
 * What the CAM tab said of the part on screen ('cam.settings'), 'failed' where
 * it could not say, or undefined until it has.
 */
let camData: CamSettingsData | 'failed' | undefined;

/** The settings the CAM tab's fields are trying, in place of what the part states. */
let camTried: CamSettings = {};

/** Whether the CAM tab's next answer is the part as it was just saved, which the fields start again from. */
let camFresh = false;

/** What the tab on screen wants drawn, or undefined for a tab that draws nothing on the stage. */
function wantedDrawing(): Drawing | undefined {
    const tab = drawnTab();
    if (tab === undefined || shown === undefined) {
        return undefined;
    }
    const section = sectionSupported && shown.kind !== 'interface' ? designSection : null;
    if (tab === 'cam') {
        const data = camData !== undefined && camData !== 'failed' && !camData.refused ? camData : undefined;
        if (data === undefined) {
            return undefined;
        }
        return { section, cam: { ...(data.machine ? { machine: data.machine } : {}), settings: { ...camTried } } };
    }
    return { section, extraDetails: shown.extraDetails === undefined ? undefined : extraDetails };
}

/** Say that something is being asked for - a busy cursor over the panel - or that it no longer is. */
function busy(on: boolean): void {
    document.body.classList.toggle('busy', on);
}

/** What a drawing out with the daemon is, in a few words, for the banner that says it is under way. */
function describeDrawing(drawing: Drawing): string {
    if (drawing.section) {
        return `Cutting (${describeSection(drawing.section)})… PartCAD cuts the object and draws it again.`;
    }
    if (drawing.cam !== undefined) {
        const tried = Object.keys(drawing.cam.settings);
        return tried.length > 0
            ? `Making it as its machine makes it, with ${tried.join(', ')} tried…`
            : 'Making it as its machine makes it…';
    }
    return drawing.extraDetails === true
        ? 'Drawing the object again, with extra details…'
        : 'Drawing the object again…';
}

/**
 * Ask for the stage to be drawn as the tab on screen says, unless it already is:
 * cut as the sliders say, with or without extra details on the 3D tab, and as
 * its machine makes it with the settings tried on the CAM tab.
 *
 * Through the daemon - a cut is a CAD operation, and so is making a part again
 * - which shows the object again, with what it was drawn as on the show; the
 * camera stays, since it is the same object. While the answer is out the cursor
 * says so, and a banner over the view says what is being drawn; a request
 * superseded by a newer one is simply not waited for.
 */
function redraw(): void {
    if (shown === undefined || !shown.package) {
        return;
    }
    const drawing = wantedDrawing();
    if (drawing === undefined) {
        return;
    }
    if (asked === undefined && sameDrawing(shownDrawing, drawing)) {
        return;
    }
    if (asked !== undefined && sameDrawing(asked.drawing, drawing)) {
        return;
    }
    lastToken += 1;
    asked = { token: lastToken, drawing };
    busy(true);
    const panel = drawnTab() === 'cam' ? viewCam : view3d;
    panel.setSectionNote(working(describeDrawing(drawing)));
    showSection({
        type: 'showSection',
        token: lastToken,
        section: sectionRequest(drawing.section),
        ...(drawing.extraDetails !== undefined ? { extraDetails: drawing.extraDetails } : {}),
        ...(drawing.cam !== undefined ? { cam: drawing.cam } : {}),
    });
}

/** The daemon has answered a drawing: it is on screen by now, or it could not be made. */
function onSectionShown(message: SectionShownMessage): void {
    if (asked?.token !== message.token) {
        return;
    }
    const drawing = asked.drawing;
    asked = undefined;
    busy(false);
    const panel = drawing.cam !== undefined ? viewCam : view3d;
    if (message.error !== undefined) {
        // What was previewed was not made: the stage shows what it holds. A
        // slider let go, the box ticked or a setting tried is an action, and
        // what came of it is said as an error.
        scene?.previewSection(null);
        panel.setSectionNote(undefined);
        reportMessage({
            level: 'error',
            title: drawing.section
                ? `The object was not cut (${describeSection(drawing.section)})`
                : drawing.cam !== undefined
                  ? 'It was not made with those settings'
                  : 'The object was not drawn again',
            text: message.error,
        });
        return;
    }
    // What of it PartCAD drew whole, as the show it brought said; nothing when it cut it all.
    panel.setSectionNote(shownUncut, shownUncut !== undefined);
    if (drawing.cam !== undefined) {
        camView.setNote(undefined);
        camView.setStats(message.stats ?? undefined);
    }
    // The panel was moved again, or the box ticked, while that one was made.
    redraw();
}

/**
 * A section slider is being moved: the stage clipped to what it says, while the
 * daemon is not asked - that waits for it to be let go - or the preview ended
 * (null). A view that cannot clip what it has says so instead.
 */
function previewSection(panel: ViewPanel, ranges: Partial<Record<SectionAxis, Range>> | null): void {
    if (scene === undefined) {
        return;
    }
    if (ranges === null) {
        scene.previewSection(null);
        if (asked === undefined) {
            // Let go where it was: what was said instead of a preview goes with it.
            panel.setSectionNote(shownUncut, shownUncut !== undefined);
        }
        return;
    }
    if (!scene.previewSection(clipBox(ranges))) {
        panel.setSectionNote(
            explosion.fraction > 0
                ? 'Let go of the slider to cut: the assembly is cut as it is put together, and then drawn apart.'
                : 'Let go of the slider to cut: this view draws what it has without cutting it.',
        );
    }
}

/** The tried settings changed: the part made again with them, once the fields have settled. */
let camSettling: ReturnType<typeof setTimeout> | undefined;

function tryCamSettings(settings: CamSettings): void {
    camTried = settings;
    if (camSettling !== undefined) {
        clearTimeout(camSettling);
    }
    camSettling = setTimeout(() => {
        camSettling = undefined;
        redraw();
    }, CAM_SETTLE_MS);
}

/**
 * How long the CAM tab's fields settle before the part is made again, in
 * milliseconds: a setting is typed a character at a time, and making a print is
 * seconds of daemon time.
 */
const CAM_SETTLE_MS = 700;

/** The Save the CAM tab is waiting for, by its token. */
let camSaving: number | undefined;

/** Save: what the CAM tab's fields say, written into the part's declaration. */
function saveCamSettings(settings: CamSettings): void {
    if (shown === undefined || camData === undefined || camData === 'failed') {
        return;
    }
    lastToken += 1;
    camSaving = lastToken;
    // The fields wait while it is written, and the host's notification says what is written.
    camView.setSaving(true);
    camView.setNote(undefined);
    saveCam({
        type: 'saveCam',
        token: lastToken,
        ...(camData.machine ? { machine: camData.machine } : {}),
        settings,
    });
}

/**
 * Another object is shown, or none: a Save still under way is the object's it was pressed on, so its answer is not
 * this one's to show. It goes on and finishes -- nothing is taken back -- and is no longer waited for here.
 */
function releaseCamSave(): void {
    if (camSaving !== undefined || camFresh) {
        camSaving = undefined;
        camFresh = false;
        camView.setSaving(false);
    }
}

/** The Save is done, or could not be: what the part states is asked for again, and the fields follow it. */
function onCamSaved(message: CamSavedMessage): void {
    if (camSaving !== message.token) {
        return;
    }
    camSaving = undefined;
    if (message.error !== undefined) {
        camView.setSaving(false);
        reportMessage({ level: 'error', title: 'The settings were not saved', text: message.error });
        return;
    }
    camView.saved(message.data ?? undefined);
    // What is tried is what the part states now, and the fields start from it.
    camTried = {};
    camFresh = true;
    requested.add('cam');
    request('cam');
}

/** What the CAM tab said of the part on screen has arrived: drawn, and the Design strip rebuilt by it. */
function onCamSettings(data: CamSettingsData | undefined, error: string | undefined): void {
    const before = camData === undefined || camData === 'failed' ? undefined : camData.object;
    const fresh = camFresh;
    camFresh = false;
    if (error !== undefined || data === undefined || data === null) {
        camData = 'failed';
        camView.showError(error ?? 'PartCAD had nothing to say about how this is made.');
    } else {
        camData = data;
        // The same part again keeps what was typed into the fields; another, or
        // the part as it was saved, starts from what it states.
        camView.show(data, before === data.object && !fresh);
        camTried = camView.edits();
    }
    if (fresh) {
        // The part as it was saved is in the fields: the Save is over.
        camView.setSaving(false);
    }
    if (shown === undefined) {
        return;
    }
    designTabs.setTabs(designTabsFor(shown));
    if (drawnTab() === 'cam') {
        redraw();
    }
}

/**
 * Put the 3D view's canvas in the pane of the tab that draws on it: the 3D tab,
 * or the CAM tab, which is the same view of what the machine makes. One canvas,
 * moved rather than made twice - a window has few GPU contexts to give - with
 * what it says over it (the CMF chip, a finding's card) going with it.
 */
function placeStage(tab: '3d' | 'cam'): void {
    const stage = byId('viewer');
    const pane = panes[tab];
    if (stage.parentElement !== pane) {
        pane.insertBefore(stage, viewPanels[tab]?.element ?? null);
    }
    save3d.hidden = tab !== '3d';
    // The panel beside it is what the view does now: its projection, its
    // fitting, its opacity, its grid and its axes, which the other tab's may have left otherwise.
    // Not whether it turns, which the two boxes say together ('turn').
    const panel = viewPanels[tab];
    if (panel !== undefined && scene !== undefined) {
        scene.setPerspective(panel.projection === 'perspective');
        scene.setAutoFit(panel.autoFitting);
        scene.setOpacity(panel.opacityFraction);
        scene.setGrid(panel.gridPlanes);
        scene.setAxes(panel.axesShown);
        panel.setGridSpacing(scene.gridSpacing());
        panel.setViewpoint(scene.viewpoint());
    }
}

/** A render tab's picture is no longer what its panel says: drawn again once it settles, if it is on screen. */
function rerender(tab: TabId): void {
    requested.delete(tab);
    awaiting.delete(tab);
    const open = tabs.current === 'design' ? designTabs.current : undefined;
    if (open === tab) {
        settleRender(tab);
    }
}

/** A viewpoint as a 'render:' section says it, as the panel holds one. */
function viewpointOf(viewport: ViewportData | null | undefined): Viewpoint | undefined {
    if (!viewport?.viewport_origin || !viewport.viewport_up) {
        return undefined;
    }
    return { origin: [...viewport.viewport_origin], up: [...viewport.viewport_up], target: [0, 0, 0] };
}

/** Offer the Metadata box when, and only when, the object on screen has callouts. */
function offerMetadata(object: ShowMessage['object'] | undefined): void {
    if (metadataControl) {
        metadataControl.hidden = !hasCallouts(object);
    }
}

/** What the panel is showing, or undefined when it is empty. */
let shown: ShowMessage | undefined;

/** Which show call is current. Prevents stale geometry loads from overwriting newer tab state. */
let generation = 0;

/**
 * Which request each tab is waiting for, and the counter the tokens come from.
 *
 * A daemon round trip outlives a change of selection easily - a bill of
 * materials walks the whole assembly tree, a supply quote goes out to the
 * network, and an analysis runs a solver - so every request carries a token of
 * its own and an answer whose token is no longer the one this tab is waiting for
 * is dropped rather than painted over what is now on screen. The same reason
 * 'scene.ts' keeps a generation of its own.
 *
 * A token per *request* rather than per object, because the analysis tabs are
 * asked more than once for the same object: a user who runs FEA, retypes the
 * implementation and runs it again has two solvers in flight over one part, and
 * the first to finish is not the one they asked last.
 */
let lastToken = 0;
const awaiting = new Map<TabId, number>();

/** The tabs already asked for, for the object now on screen. */
const requested = new Set<TabId>();

/** Ask the host to fill a tab in, and remember which answer to accept. */
function request(tab: TabId, extra: Omit<FetchTabMessage, 'type' | 'tab' | 'token'> = {}): void {
    lastToken += 1;
    awaiting.set(tab, lastToken);
    if (tab === 'supply') {
        morePrices = extra.quotes === 'more';
        if (!morePrices) {
            pricesToCome.forget();
        }
    } else if (tab === 'design' && extra.quotes === undefined) {
        componentPricesToCome.forget();
    }
    fetchTab({ type: 'fetchTab', tab, token: lastToken, ...extra });
}

/**
 * What the object on screen is made of and what the user chose for it, once the
 * daemon has said: what the Build and Buy tabs are enabled by. 'failed' when it
 * could not say - a daemon too old to have been asked - which leaves Buy enabled
 * as it always was and Build, which needs the same daemon, disabled.
 */
let manufacturing: { data: BvbData; result: BvbResult } | 'failed' | undefined;

/**
 * What the object on screen declares under 'qual: sim:', once the daemon has
 * said: what the Multibody tab is enabled by. 'failed' when it could not say
 * - a daemon too old to have been asked - which leaves the group disabled, with
 * the reason on the Multibody tab.
 */
let simulations: SimulationListData | 'failed' | undefined;

/**
 * What the part on screen declares for each analysis, once the daemon has said
 * ('cae.list'): what the Analysis tabs are enabled by. 'failed' when it could
 * not say - a daemon too old to have been asked - which leaves every one of
 * them disabled, saying so.
 */
let analyses: CaeListState;

/**
 * The scenario each analysis run in flight is of, the implementation it was
 * asked for with and, for a cut of its result, the section, by its token.
 */
const analysisRuns = new Map<
    number,
    {
        /** The study it was asked from, which is told what came of it. */
        tab: SolvedTabId;
        analysis: AnalysisId;
        scenario: string;
        implementation: string | undefined;
        section?: Section;
        remesh?: RemeshAsk;
        /** Asked for what was last answered, and not to be run. */
        stored: boolean;
        point?: string;
    }
>();

/** What each of an analysis tab's draws in flight is of - the run and what its controls asked - by its token. */
const analysisDraws = new Map<
    number,
    {
        /** The study it was asked from, which is told what came of it. */
        tab: SolvedTabId;
        analysis: AnalysisId;
        scenario: string;
        implementation: string | undefined;
        remesh: RemeshAsk;
        ask: CaeDrawAsk;
        point?: string;
    }
>();

/** The thumbnails and measurements still to ask for, and the batch in flight. */
let detailsQueue: { name: string; kind: string }[] = [];
let detailsToken: number | undefined;

/** How many objects one 'fetchDetails' asks about. The daemon answers one request at a time, so the table fills in steps rather than all at the end, and other tabs get a turn in between. */
const DETAILS_BATCH = 6;

/** Which half of the Build tab is in flight: the plan, or the pages. */
let buildPhase: 'plan' | 'document' = 'plan';

/**
 * The kinds of object that can declare simulations. A scene is one: a stack of
 * blocks is an arrangement rather than a product, and claims to stand.
 */
const SIMULATED_KINDS = ['part', 'assembly', 'scene'];

/**
 * What the object on screen is required to be, once the daemon has said, and
 * which object that was ('identify'). Undefined until then, and for an object
 * that cannot declare any.
 *
 * Kept across a show of the same object - an edit saved and re-rendered - until
 * the new answer replaces it, so that the tab the reader is on does not vanish
 * for the moment it takes to ask again.
 */
let requirements: { object: string; data: RequirementsData } | undefined;

/** What a show is about, as one string: the same object shown again is the same string. */
function identify(message: ShowMessage | undefined): string {
    return message === undefined ? '' : `${message.package ?? ''}\n${message.name ?? ''}\n${message.kind ?? ''}`;
}

/** What the object on screen is required to be, once the daemon has said - nothing at all, as often as not. */
function requirementsShown(): RequirementsData | undefined {
    const known = requirements !== undefined && requirements.object === identify(shown) ? requirements : undefined;
    return known?.data;
}

/** Whether the object a show is about has a Requirements tab: whether it is a kind that can declare any. */
function requirementsOffered(message: ShowMessage | undefined): boolean {
    return message !== undefined && !!message.package && REQUIRED_KINDS.includes(message.kind ?? '');
}

/** The change to a requirement waiting for its answer, by its token. */
let requirementEditing: number | undefined;

/** Whether what was asked for last is the declaration as a change left it, which the model is to be checked against next. */
let requirementsReread = false;

/** A form of the Requirements tab was saved, or a row removed: 'pc req add' or 'pc req remove', by the host. */
function sendRequirementEdit(edit: RequirementEdit): void {
    if (shown === undefined) {
        return;
    }
    lastToken += 1;
    requirementEditing = lastToken;
    editRequirement({
        type: 'editRequirement',
        token: lastToken,
        target: { package: shown.package ?? '', name: shown.name ?? '', kind: shown.kind ?? '' },
        edit,
    });
}

/**
 * The change has been made, or refused: say so on the tab, and once it is made,
 * check the model again against what is now required - which is what the tab
 * shows, and what it was showing for the requirements as they were.
 */
function onRequirementEdited(message: RequirementEditedMessage): void {
    if (message.token !== requirementEditing) {
        // Sent for an object no longer on screen: it was made all the same.
        return;
    }
    requirementEditing = undefined;
    if (message.error !== undefined) {
        requirementsView.editFailed(message.error);
        return;
    }
    requirementsView.edited(message.changed);
    // What was drawn is the declaration as it was before the change: a form
    // filled from it now would write the old values back over the new ones. It
    // is let go of, and the declaration read again first, which takes no time:
    // the tab waits for that alone, and not for the model to be checked.
    requirements = undefined;
    requirementsRun = { asked: new Set(), answers: new Map() };
    requirementsReread = true;
    requested.add('requirements');
    request('requirements', { verify: false });
}

function byId(id: string): HTMLElement {
    return document.getElementById(id) as HTMLElement;
}

/**
 * Empty a pane and take back the class its last contents put on it.
 *
 * Each pane is styled by whatever drew into it - 'sheet' for a table, 'document'
 * for the paged instructions - so a pane reused for something else has to start
 * from the bare '.pane' it was written as.
 */
function reset(tab: TabId): HTMLElement {
    const pane = panes[tab];
    empty(pane);
    pane.className = 'pane';
    return pane;
}

/**
 * The panel's own strip for an object: the three groups, each enabled while any
 * of its tabs is.
 */
function tabsFor(message: ShowMessage | undefined): TabSpec[] {
    const kind = message?.kind;
    // Which groups a kind has, and in what order, is 'panelGroups'; what each is here.
    const specs: Partial<Record<TabId, TabSpec>> = {
        // In front of the rest, for every kind that can declare requirements,
        // and always enabled for one: one that declares none is where the
        // first is added. Secondary, so that a show opens on Design rather than
        // on it - but for software, which has no design to open on.
        requirements: {
            id: 'requirements',
            label: 'Requirements',
            pane: panes.requirements,
            secondary: isSecondaryGroup(kind, 'requirements'),
        },
        // What a package holds - the document 'pc design render' writes of it.
        // The tab last opened is opened again, as on any strip, when a package
        // has it (Operations); otherwise Contents, the first that is not
        // secondary, as an object opens on its design.
        contents: { id: 'contents', label: 'Contents', pane: panes.contents },
        // For what an object is in, the one group there is: no choice, so the
        // strip is not drawn and the group is simply open.
        design: { id: 'design', label: 'Design', pane: panes.design },
        analysis: {
            id: 'analysis',
            label: 'Analysis',
            pane: panes.analysis,
            disabled: !Tabs.anyEnabled(analysisTabsFor(message)),
            hint: analysisGroupHint(message, analyses),
        },
        manufacturing: {
            id: 'manufacturing',
            label: 'Manufacturing',
            pane: panes.manufacturing,
            disabled: !Tabs.anyEnabled(manufacturingTabsFor(message)),
            hint: 'No manufacturing or procurement instructions are provided for this object',
        },
        // Always enabled: every object has tests, and 'pc qual test' says of
        // every one of them whether it applies - so the group is, whatever the
        // object simulates.
        qualification: { id: 'qualification', label: 'Qualification', pane: panes.qualification },
        operations: operationsGroup(message),
    };
    return panelGroups(kind)
        .filter((group) => group !== 'requirements' || requirementsOffered(message))
        .map((group) => specs[group])
        .filter((spec): spec is TabSpec => spec !== undefined);
}

/** The Operations group, enabled while any of its tabs is. */
function operationsGroup(message: ShowMessage | undefined): TabSpec {
    return {
        id: 'operations',
        label: 'Operations',
        pane: panes.operations,
        disabled: !Tabs.anyEnabled(operationsTabsFor(message)),
        hint: operationsUnknown(message),
    };
}

/** Why the Operations tabs are not offered for what is shown: what 'opsSubject' needs and the show does not say. */
function operationsUnknown(message: ShowMessage | undefined): string {
    return message?.package
        ? 'PartCAD did not say which object of its package this is'
        : 'PartCAD did not say which package this belongs to';
}

/**
 * Operations: Revisions, Dependencies, Used By and Impact (see
 * 'partcad_utils.ops_views', which says the same for the daemon). All four are
 * questions about '<package>:<name>' - or, for a package, about the package -
 * so an object whose package or name is not known gets none. A software object names
 * nothing of its own, so it has no Dependencies and no Impact: those two are
 * shown disabled for it, as a strip shows what does not apply.
 */
function operationsTabsFor(message: ShowMessage | undefined): TabSpec[] {
    // What 'opsSubject' asks about: a tab offered without it would ask nothing.
    const known = Boolean(message?.package) && Boolean(message?.name) && !isDeclaration(message?.kind);
    const unknown = operationsUnknown(message);
    const software = message?.kind === 'software';
    const refers = known && !software;
    const names = software ? 'A software object names nothing of its own to depend on or to reach' : unknown;
    return [
        { id: 'revisions', label: 'Revisions', pane: panes.revisions, disabled: !known, hint: unknown },
        { id: 'dependencies', label: 'Dependencies', pane: panes.dependencies, disabled: !refers, hint: names },
        { id: 'usedby', label: 'Used By', pane: panes.usedby, disabled: !known, hint: unknown },
        { id: 'impact', label: 'Impact', pane: panes.impact, disabled: !refers, hint: names },
    ];
}

/**
 * Analysis: a tab per discipline - FEA, CFD, Multibody and Warpage - all always
 * shown, in the order and under the names 'ANALYSIS_TABS' and
 * 'ANALYSIS_TAB_LABELS' give them, and each enabled once the daemon has said the
 * object declares a scenario it lists - or, for Warpage, is printed on a filament
 * printer (see 'analysisTabSpecs'). FEA and CFD hold a strip of studies each
 * ('setStudyTabs').
 *
 * Everything but the 3D view is a question put to the daemon about
 * '<package>:<name>', so an object whose package the sender did not tell us
 * about - a shape shown from a script, or a 'partcad' older than the field -
 * gets none of them rather than tabs that could only fail.
 *
 * They used to be enabled for every part, declared or not, on the grounds that
 * "this part says nothing about heat transfer" was worth a tab of its own. Now
 * that what a part declares is asked on every show, the strip says it - in the
 * tooltip of the tab that does not apply - as the Multibody tab does, and the
 * reader is not walked into a solver run that can only refuse.
 */
function analysisTabsFor(message: ShowMessage | undefined): TabSpec[] {
    return analysisTabSpecs(message, analyses, panes);
}

/**
 * Rebuild the strips of studies, and then the Analysis strip they are inside, so
 * that a tab opened finds the study under it already chosen. What was last
 * clicked is kept per kind of object: an assembly has no static analysis to go
 * back to, and a part looked at after it has.
 */
function setAnalysisTabs(message: ShowMessage | undefined): void {
    for (const tab of DISCIPLINE_TABS) {
        studyTabs[tab].setTabs(studyTabSpecs(tab, message, analyses, panes), { of: message?.kind ?? undefined });
    }
    analysisTabs.setTabs(analysisTabsFor(message));
}

/**
 * Manufacturing: what is built and what is bought, how to build it, what it is
 * made of, where to buy it and how it goes together - all five always shown,
 * and enabled for the two things that are made and bought, a part and an
 * assembly.
 *
 * A scene is where things are placed rather than a thing anybody builds or
 * orders, and a sketch and an interface are things to build with - so for those
 * three the whole group is disabled.
 *
 * Build and Buy are enabled by what the user chose on Build vs Buy: Build while
 * something needed is built, Buy while something needed is bought. Until the
 * daemon has said what the object is made of, neither is known, and both say
 * so. Build vs Buy itself is 'secondary' for a part that is one line - a part
 * with no stock - because a table of one line is not what somebody opening the
 * group came for; it is there to be clicked, and is not opened for them.
 * Assembly is the assembly instructions, which only an assembly has.
 */
function manufacturingTabsFor(message: ShowMessage | undefined): TabSpec[] {
    const known = Boolean(message?.package);
    const kind = message?.kind;
    const made = known && (kind === 'assembly' || kind === 'part');
    const state = message === undefined ? undefined : manufacturing;
    const pending = made && state === undefined;
    const workingOut = 'Working out what is built and what is bought…';
    const result = state === undefined || state === 'failed' ? undefined : state.result;
    return [
        {
            id: 'bvb',
            label: 'Build vs Buy',
            pane: panes.bvb,
            disabled: !made,
            secondary: kind === 'part' && result !== undefined && visibleRows(result).length < 2,
        },
        {
            id: 'build',
            label: 'Build',
            pane: panes.build,
            disabled: !made || result === undefined || !result.anyBuild,
            hint: pending
                ? workingOut
                : state === 'failed'
                  ? 'PartCAD could not say how this is made'
                  : 'Nothing is built: everything here is bought (see Build vs Buy)',
        },
        {
            id: 'supply',
            label: 'Buy',
            pane: panes.supply,
            disabled: !made || pending || (result !== undefined && !result.anyBuy),
            hint: pending ? workingOut : 'Nothing is bought: everything here is built (see Build vs Buy)',
        },
        {
            id: 'bom',
            label: 'Bill of Materials',
            pane: panes.bom,
            disabled: !made,
        },
        {
            id: 'assembly',
            label: 'Assembly',
            pane: panes.assembly,
            disabled: !(known && kind === 'assembly'),
            hint: 'Only an assembly has assembly instructions',
        },
    ];
}

/** Whether an object is one that can declare simulations: a part, an assembly or a scene of a known package. */
function simulated(message: ShowMessage | undefined): boolean {
    return Boolean(message?.package) && SIMULATED_KINDS.includes(message?.kind ?? '');
}

/**
 * Qualification: a tab per subtype of qualification - Basic, Topology,
 * Simulation and Other - and Process Emulation.
 *
 * Basic is first and always enabled - with nothing on screen it says so, and
 * every object has tests, if only to say that they do not apply to it - so it
 * is what the group opens on, and the group is always enabled. So is Topology,
 * whose built-in tests are asked of every part and every assembly, and Other,
 * which says what a test of another tool is declared with when there is none.
 *
 * Simulation is enabled only once the daemon has said there is at least one: a
 * part, an assembly or a scene that declares a simulation under 'qual: sim:'.
 * Unlike the analyses, it is not offered to every part on the chance that it
 * says something - "this declares no simulations" is not a page anybody opens
 * the group to read, and the strip says it in the tab's tooltip instead.
 *
 * Process Emulation is a placeholder, in the strip so that its shape is the one
 * it will keep, and always disabled.
 */
function qualificationTabsFor(message: ShowMessage | undefined): TabSpec[] {
    const state = message === undefined ? undefined : simulations;
    const declared = state !== undefined && state !== 'failed' ? state.simulations.length : 0;
    return [
        { id: 'basic', label: 'Basic', pane: panes.basic },
        { id: 'topology', label: 'Topology', pane: panes.topology },
        {
            id: 'qualification-multibody',
            label: 'Multibody',
            pane: panes['qualification-multibody'],
            disabled: !simulated(message) || declared === 0,
            hint:
                simulated(message) && state === undefined
                    ? 'Asking PartCAD what this declares under multibody:…'
                    : state === 'failed'
                      ? 'PartCAD could not say what this simulates'
                      : "This declares no Multibody scenarios: it has no 'multibody:' section",
        },
        { id: 'other', label: 'Other', pane: panes.other },
        {
            id: 'emulation',
            label: 'Process Emulation',
            pane: panes.emulation,
            disabled: true,
            hint: 'Process emulation is not available yet',
        },
    ];
}

/** Rebuild every strip for an object: each group's own first, then the panel's. */
function setAllTabs(message: ShowMessage | undefined): void {
    // The groups' strips first, so that the panel's, opening a group, finds the
    // tab under it already chosen.
    //
    // A declaration's strip is one of passing ('transient'): the CMF tab it
    // opens on is the only one there is, not a tab anybody chose, and the next
    // object shown goes back to the Design tab that was open before it.
    //
    // So is an interface's: its one tab, the 3D view, is the only one there is,
    // and a part shown after it goes back to the tab that was open before.
    designTabs.setTabs(designTabsFor(message), {
        transient: isDeclaration(message?.kind) || message?.kind === 'interface',
    });
    setAnalysisTabs(message);
    manufacturingTabs.setTabs(manufacturingTabsFor(message));
    qualificationTabs.setTabs(qualificationTabsFor(message));
    operationsTabs.setTabs(operationsTabsFor(message));
    tabs.setTabs(tabsFor(message));
}

/**
 * The Design tab's own tabs for an object: all four always shown, 3D always
 * enabled - it is what an empty panel opens on too.
 *
 * 2D is anything PartCAD can render to a picture: a part, an assembly, a scene
 * or a sketch - not an interface, which is ports rather than a shape. Draft is a
 * dimensioned drawing, which is made of a solid: a part or an assembly. Both are
 * a render the daemon makes of '<package>:<name>', so an object with no package
 * gets neither. CMF is what is made in a colour, a material and a finish: a
 * part, an assembly or a scene, item by item ('cmf.info').
 *
 * A declaration has the CMF tab and nothing else: there is nothing of it to
 * turn, render or draw.
 */
function designTabsFor(message: ShowMessage | undefined): TabSpec[] {
    const known = Boolean(message?.package);
    const kind = message?.kind ?? '';
    const cmf: TabSpec = {
        id: 'cmf',
        label: 'CMF',
        pane: panes.cmf,
        disabled: !(known && (CMF_KINDS.includes(kind) || isDeclaration(kind))),
        hint: known
            ? 'Only what is made - a part, an assembly or a scene - is in a colour, a material and a finish'
            : 'PartCAD did not say which package this belongs to',
    };
    if (isDeclaration(kind)) {
        return [cmf];
    }
    const view3d: TabSpec = { id: '3d', label: '3D', pane: panes['3d'] };
    if (kind === 'interface') {
        // Its ports, turned in 3D, which is the one view of them there is: one
        // tab, so no strip, and the pane is the group.
        return [view3d];
    }
    if (kind === 'sketch' && known) {
        // Flat: rendered to a picture, and drawn - as one view of its plane.
        // Both are the daemon's, so a sketch whose package is not known keeps
        // the 3D view below, the one view of it that needs none.
        return [
            { id: '2d', label: '2D', pane: panes['2d'] },
            { id: 'draft', label: 'Draft', pane: panes.draft },
        ];
    }
    const cam = camData !== undefined && camData !== 'failed' && !camData.refused ? camData : undefined;
    const camTab: TabSpec = {
        id: 'cam',
        label: 'CAM',
        pane: panes.cam,
        disabled: !(known && kind === 'part' && cam !== undefined),
        hint: !known
            ? 'PartCAD did not say which package this belongs to'
            : kind !== 'part'
              ? 'Only a part is made by a machine following a route'
              : camData === undefined
                ? 'Asking PartCAD how this is made…'
                : camData === 'failed'
                  ? 'PartCAD could not say how this is made'
                  : (camData.refused ?? undefined),
    };
    return [
        view3d,
        {
            id: '2d',
            label: '2D',
            pane: panes['2d'],
            disabled: !(known && ['part', 'assembly', 'scene', 'sketch'].includes(kind)),
        },
        {
            id: 'draft',
            label: 'Draft',
            pane: panes.draft,
            disabled: !(known && (kind === 'part' || kind === 'assembly')),
            // A sketch has its Draft tab above; what else is listed here and
            // has none is a scene, which places things in a world rather than
            // being one thing to dimension.
            hint: !known
                ? 'PartCAD did not say which package this belongs to'
                : kind === 'part' || kind === 'assembly'
                  ? undefined
                  : 'A dimensioned drawing is of a part, an assembly or a sketch',
        },
        cmf,
        camTab,
    ];
}

/**
 * The 3D view's control pane - what is on screen and how it is drawn - only
 * while something is: with nothing shown it would be an empty list and controls
 * for a model that is not there.
 */
const controlPane = document.querySelector('.pane-3d > .controls') as HTMLElement | null;

function offerControls(shown: boolean): void {
    if (controlPane !== null) {
        controlPane.hidden = !shown;
    }
}

/** Take back what the render tabs showed for the previous object. */
function resetRenderTabs(text: string): void {
    for (const tab of RENDER_TABS) {
        renderViews[tab]?.setBusy(text);
    }
}

async function show(message: ShowMessage): Promise<void> {
    const mine = (generation += 1);
    shown = message;
    // Nothing in flight belongs to this object, whatever it was asked for.
    awaiting.clear();
    requested.clear();
    heldClusters.reset();
    resetComments();
    // First of all: what is on screen, said above everything that waits.
    showHeader(message);
    for (const tab of DATA_TABS) {
        reset(tab);
    }
    // Worded as waiting on purpose, for an object that is not analysed as well:
    // its tabs are disabled and nobody reads this, except whatever reads the
    // pane to tell whether an analysis is still to come ('tests/ide').
    resetAnalyses(
        isAnalysed(message) ? (tab) => working(askingHint(tab)) : () => 'Waiting for a part or an assembly to analyse.',
    );
    resetRenderTabs('Select this tab to render it.');
    cmfView.setBusy('Select this tab to see what this is in.');
    // Asked when looked at, as the render tabs are: the history is a walk
    // over the repository, and what uses the object a walk over the context.
    resetOperations(
        (tab) =>
            ({
                revisions: `Select this tab to see the revisions of ${thisObject()}.`,
                dependencies: `Select this tab to see what ${thisObject()} depends on.`,
                usedby: `Select this tab to see what uses ${thisObject()}.`,
                impact: `Select this tab to see what a change to ${thisObject()} reaches.`,
            })[tab],
    );
    resetManufacturing(working('Asking PartCAD what this is made of…'));
    resetSimulations(working('Asking PartCAD what this declares under qual: sim:…'));
    if (!message.keepCamera) {
        // Another object: what the box starts out as is what it was drawn with,
        // and nothing is being tried on its CAM tab.
        extraDetails = message.extraDetails;
        camData = undefined;
        camTried = {};
        releaseCamSave();
        camView.setBusy(
            message.kind === 'part' ? working('Asking PartCAD how this is made…') : 'Only a part is made by a machine.',
        );
        camView.setStats(undefined);
    } else if (extraDetails === undefined) {
        extraDetails = message.extraDetails;
    }
    shownDrawing = {
        section: sectionFrom(message.section ?? null),
        extraDetails: message.extraDetails,
        ...(message.cam ? { cam: { ...message.cam, settings: { ...(message.cam.settings ?? {}) } } } : {}),
    };
    view3d.setExtraDetails(extraDetails ?? false);
    // Another object starts whole; the same one stays pulled apart, unless it is now drawn so itself.
    explosion.show(message.object?.assembly?.length ?? 0, message.keepCamera === true && message.exploded !== true);
    view3d.setExplode(explosion.fraction);
    showView(message);
    // Which scenario a tab asked for with the show is to select ('pc ide view
    // --analysis-fea --scenario loaded'), said to the panes before their lists
    // are asked for: an answer can arrive while the geometry is still loading,
    // which is long before the tab itself is requested below.
    requestScenario(message);
    eachTestView((view) =>
        view.setBusy(
            message.package
                ? 'Select this tab to run the tests.'
                : 'PartCAD did not say which package this belongs to.',
        ),
    );
    // Asked for now, whichever tab is open: which Manufacturing tabs apply
    // depends on the answer. No geometry is built for it.
    if (message.package && (message.kind === 'part' || message.kind === 'assembly')) {
        requested.add('bvb');
        request('bvb');
    }
    // So is what it is required to be: a read of the declaration, which the
    // tab draws while the verdicts wait for it to be opened.
    requirementsReread = false;
    if (requirements !== undefined && requirements.object !== identify(message)) {
        requirements = undefined;
        requirementEditing = undefined;
    }
    // A package's tab opens by saying where its requirements apply, while it
    // waits as much as once it is drawn.
    requirementsView.about(message.kind);
    if (requirements === undefined) {
        requirementsView.setBusy(working('Asking PartCAD what this is required to be…'));
    }
    contentsView.setBusy('Select this tab to see what this package contains.');
    if (message.package && REQUIRED_KINDS.includes(message.kind ?? '')) {
        requirementsRun = { asked: new Set(), answers: new Map() };
        request('requirements', { verify: false });
    } else {
        requirements = undefined;
    }
    // And whether there is anything to validate, which is the same kind of
    // question: the object's configuration, read, with nothing run.
    if (simulated(message)) {
        requested.add('qualification-multibody');
        request('qualification-multibody');
    }
    // And what a part declares for each analysis, which is the same again, and
    // asked once for all four: the group's own id is what names that question.
    if (isAnalysed(message)) {
        requested.add('analysis');
        request('analysis');
    }
    // And how a part is made - a read of its declaration, nothing built - which
    // is what the CAM tab is enabled by.
    if (message.package && message.kind === 'part') {
        requested.add('cam');
        request('cam');
    }

    // Set up viewer configuration on the window object for access by scene.ts
    if (message.config) {
        (window as any).partcadConfig = message.config;
        if (message.config?.viewer?.performanceDebug) {
            console.log('[Digital Thread] Config set:', message.config);
        }
    }

    // The pane first, and the visibility it asks for with it: an item that starts
    // out unticked - the ports of everything inside an assembly - must not be
    // drawn even for the one frame between the geometry arriving and the pane
    // being built.
    //
    // What the user had switched off is kept when the camera is: both mean "the
    // same object again", which is what a save and a re-render produce, and
    // losing a selection to one is as unwelcome as losing the camera.
    const named = `${message.package ?? ''}:${message.name ?? ''}`;
    if (!message.keepCamera) {
        // A different object: what was ticked about the last one says nothing
        // about this one. Kept when the camera is, which is the same question -
        // "is this the same object again" - and a save and a re-render are.
        // So is what the CMF tab singled out in it, and the finding said over it.
        selection.clear();
        chooseInDesign(undefined);
        if (findingCard.finding !== undefined && findingCard.finding.focus.object !== named) {
            showFinding(undefined);
        }
    }
    // The object a topology finding's "Show" asked for has arrived: single the
    // finding out in it, with the CMF tab's way of singling something out - the
    // rest faint - which is what the choice is drawn again with once the
    // geometry has loaded; and say over it what the check said.
    if (pendingFinding !== undefined && named === pendingFinding.focus.object) {
        showFinding(pendingFinding);
        pendingFinding = undefined;
    }
    if (message.object === null) {
        objectTree.clear();
        for (const tab of RENDER_TABS) {
            renderTrees[tab]?.clear();
            renderViews[tab]?.offerControls(false);
        }
    } else {
        objectTree.setObject(message.object);
        // The same object and the same selection, listed again for each pane.
        for (const tab of RENDER_TABS) {
            renderTrees[tab]?.setObject(message.object);
            renderViews[tab]?.offerControls(true);
        }
    }
    offerMetadata(message.object);
    offerControls(true);

    // Without a 3D view the geometry has nowhere to go, but the object still has
    // every other tab.
    const view = await sceneLoaded;
    if (generation !== mine) {
        return;
    }
    if (view !== undefined) {
        view.showItems(objectTree.visible());
        await view.showGeometry(message);
        // Newer show arrived while this one was loading; abandon it.
        if (generation !== mine) {
            return;
        }
        // Drawn whole, and pulled apart as far as the slider says before it is seen.
        explosion.onStage();
        // On the stage now: what was found about it meanwhile can be pinned to it.
        heldClusters.onStage();
        heldComments.onStage();
        // And it can be clicked, if the Comments box says so; its comments are
        // asked for if they are not already.
        askComments();
        // What the Opacity slider says, for the geometry that just arrived.
        view.setOpacity(view3d.opacityFraction);
        if (designBounds === undefined) {
            // A tree that records no size: the sliders span what is drawn.
            designBounds = view.modelBounds();
            for (const panel of designPanels()) {
                panel.setBounds(designBounds);
            }
        }
        view3d.setViewpoint(view.viewpoint());
        viewCam.setViewpoint(view.viewpoint());
        // How big the grid's cells came out, for what just arrived.
        view3d.setGridSpacing(view.gridSpacing());
        viewCam.setGridSpacing(view.gridSpacing());
        // The same object again, drawn otherwise than the tab on screen says -
        // an edit saved shows it whole, as the box starts out - and the tab on
        // screen draws it: draw it as it says.
        if (drawnTab() !== undefined) {
            redraw();
        }
    }
    // A tab asked for with the show ('pc ide view --analysis-fea'): the group's
    // strip and the panel's are both told, before they are rebuilt for this
    // object, which is when they choose what to open. Every show says, so that
    // a request this object could not honour does not linger for the next one.
    //
    // Or the tab "Back" on a finding's card asked for, when this is the object
    // the finding is on: the reader goes back to where they pressed "Show".
    let tab = message.tab;
    if (returning !== undefined && returning.object === named) {
        tab = tab ?? returning.tab;
        returning = undefined;
    }
    requestTab(tab);
    // Rebuilt on every show, which also re-asks for whatever tab the user is on:
    // the object may be the same one after an edit, and its answers may not be.
    setAllTabs(message);
}

/**
 * The scenario a show asked for on a tab that holds a strip of studies, by name:
 * which of them has it is known once the daemon has said what each lists
 * ('openRequestedStudy').
 */
let requestedStudy: { tab: DisciplineTabId; scenario: string } | undefined;

/**
 * Have every pane that lists scenarios select the one a show asked for, on the
 * tab it asked for it on, once its list arrives - and forget an earlier request
 * everywhere else. Every show says, as for the tab itself. Asked for on FEA or
 * on CFD, it is asked of each of their studies.
 */
function requestScenario(message: ShowMessage): void {
    const scenario = message.scenario ?? undefined;
    const asked = message.tab ?? undefined;
    const discipline = isDisciplineTab(asked as TabId) ? (asked as DisciplineTabId) : undefined;
    requestedStudy = discipline !== undefined && scenario !== undefined ? { tab: discipline, scenario } : undefined;
    const studies: readonly string[] = discipline === undefined ? [] : STUDY_TABS[discipline];
    for (const tab of SOLVED_TABS) {
        caeViews[tab]?.request(asked === tab || studies.includes(tab) ? scenario : undefined);
    }
    eachRunTab((view, tab) => view.request(asked === tab ? scenario : undefined));
}

/** Open, on the strip a show asked for a scenario on, the first study that lists one of that name. */
function openRequestedStudy(data: CaeListData): void {
    const wanted = requestedStudy;
    requestedStudy = undefined;
    const study =
        wanted === undefined
            ? undefined
            : STUDY_TABS[wanted.tab].find((tab) =>
                  scenariosOn(tab, data).some((scenario) => scenario.name === wanted.scenario),
              );
    if (study !== undefined) {
        studyTabs[wanted!.tab].request(study);
    }
}

/**
 * Go to the tab a scenario is judged on, on that scenario: a multibody one's is
 * Qualification's Multibody, and any other's the study that lists it.
 */
function openScenario(analysis: string, scenario: string): void {
    let tab: TabId;
    if (analysis === 'multibody') {
        tab = 'qualification-multibody';
        if (!runTabs[tab].view.open(scenario)) {
            runTabs[tab].view.request(scenario);
        }
    } else if (isAnalysis(analysis)) {
        const listed = analyses !== undefined && analyses !== 'failed' ? analyses.analyses?.[analysis] : undefined;
        tab = analysisTabOf(analysis, listed?.find((each) => each.name === scenario)?.domain);
        const view = isSolvedTab(tab) ? caeViews[tab] : undefined;
        if (view !== undefined && !view.openScenario(scenario)) {
            view.request(scenario);
        }
    } else {
        return;
    }
    let strip: Tabs | undefined = tabs;
    for (const step of pathTo(tab) ?? []) {
        strip?.click(step);
        strip = groups[step];
    }
}

/** Have every strip open on the way to 'tab' when it next can, or forget any earlier request. */
function requestTab(tab: TabId | null | undefined): void {
    const path = pathTo(tab);
    if (tab && path === undefined) {
        // From a 'partcad' newer than this extension, or older, most likely.
        console.warn(`[Digital Thread] there is no '${tab}' tab to open`);
    }
    for (const [id, strip] of Object.entries(groups)) {
        const at = path?.indexOf(id as TabId) ?? -1;
        strip?.request(at < 0 ? undefined : path![at + 1]);
    }
    tabs.request(path?.[0]);
}

/**
 * What the view panels hold for a show: forgotten with the object, kept for a
 * show of the same one - what it is cut to, where the 2D tab looks from - for
 * the reason the camera is kept.
 */
function showView(message: ShowMessage): void {
    sectionSupported = message.section !== undefined;
    shownSection = sectionFrom(message.section ?? null);
    shownUncut = shownSection === null ? undefined : uncutNote(message.uncut);
    // What the object's types read is asked again with every show: an edit of
    // its package can change it.
    designReads = undefined;
    designReadsWaiting.length = 0;
    updatePicture2d();
    if (!message.keepCamera) {
        designSection = null;
        resetAnalysisSections();
        if (asked !== undefined) {
            asked = undefined;
            busy(false);
        }
        viewpoint2d = undefined;
        viewpointDraft = undefined;
        picture2d.forgetTurn();
        eachRunTab((view) => view.setViewpoint(undefined));
        view3d.setSectionNote(undefined);
        viewCam.setSectionNote(undefined);
    }
    if (asked === undefined) {
        // Not a drawing this panel is waiting for - an object shown from
        // elsewhere, or a show the daemon made again - so it is said now rather
        // than when one is answered ('onSectionShown').
        (message.cam ? viewCam : view3d).setSectionNote(shownUncut, shownUncut !== undefined);
    }
    // The object's size, as its tree records it. A cut records the object's own
    // size too, so this is the same box whether or not it is cut; only a tree
    // that records none leaves the box of the last show standing for a cut of it.
    const bounds = boundsOf(message.object);
    if (bounds !== undefined || !message.keepCamera || shownSection === null) {
        designBounds = bounds;
    }
    for (const panel of designPanels()) {
        panel.setBounds(designBounds);
        panel.setSection(designSection);
    }
    viewPanels['2d']?.setViewpoint(
        viewpoint2d,
        viewpoint2d === undefined ? 'Said once the picture is drawn' : undefined,
    );
    updateViewPanels();
}

function clear(): void {
    generation += 1;
    shown = undefined;
    clearHeader();
    showFinding(undefined);
    heldClusters.reset();
    resetComments();
    scene?.setPicking(undefined);
    sectionSupported = false;
    shownSection = null;
    designSection = null;
    resetAnalysisSections();
    asked = undefined;
    busy(false);
    shownDrawing = { section: null };
    extraDetails = undefined;
    explosion.show(0, false);
    view3d.setExplode(0);
    camData = undefined;
    camTried = {};
    releaseCamSave();
    camView.setBusy('Nothing to show.');
    camView.setStats(undefined);
    designBounds = undefined;
    viewpoint2d = undefined;
    viewpointDraft = undefined;
    designReads = undefined;
    designReadsWaiting.length = 0;
    formatsAnswers.clear();
    picture2d.forgetTurn();
    updatePicture2d();
    awaiting.clear();
    requested.clear();
    scene?.clearGeometry();
    view3d.setGridSpacing(undefined);
    viewCam.setGridSpacing(undefined);
    objectTree.clear();
    for (const tab of RENDER_TABS) {
        renderTrees[tab]?.clear();
        renderViews[tab]?.offerControls(false);
    }
    offerMetadata(undefined);
    offerControls(false);
    prices = undefined;
    scene?.setComponentPrices({});
    labelBoxes3d.setNote(undefined);
    for (const tab of DATA_TABS) {
        reset(tab);
    }
    resetAnalyses(() => 'Nothing to analyse.');
    resetRenderTabs('Nothing to render.');
    cmfView.setBusy('Nothing to show.');
    resetManufacturing('Nothing to show.');
    eachTestView((view) => view.setBusy('Nothing to test: select an object.'));
    requirements = undefined;
    requirementsView.about(undefined);
    requirementsView.setBusy('Nothing to show.');
    contentsView.setBusy('Nothing to show.');
    resetOperations(() => 'Nothing to show.');
    resetSimulations('Nothing to simulate.');
    eachRunTab((view) => view.setViewpoint(undefined));
    for (const panel of designPanels()) {
        panel.setBounds(undefined);
        panel.setSection(null);
        panel.setSectionNote(undefined);
        panel.setViewpoint(undefined);
    }
    updateViewPanels();
    setAllTabs(undefined);
}

/** Take back what the Analysis tabs showed for the previous object, saying 'text' of each in its place. */
function resetAnalyses(text: (tab: SolvedTabId) => Waiting): void {
    analyses = undefined;
    analysisRuns.clear();
    analysisDraws.clear();
    for (const tab of SOLVED_TABS) {
        caeViews[tab]?.setBusy(text(tab));
    }
}

/**
 * Run one scenario of one analysis of the part on screen: 'pc cae <analysis> -f
 * <name>', with the implementation typed over the model when one was, and the
 * remesh "Remeshed with" asks for when it says otherwise than the scenario.
 *
 * A token per run rather than the tab's one token, for the reason the
 * simulations have one: a reader who selects one scenario and then the next has
 * asked for both, and a user who retypes the implementation and runs again has
 * two solvers in flight over one scenario - each answer belongs to the run it is
 * of. The daemon runs them one after another either way.
 *
 * 'stored' runs nothing: it asks what this very run last answered, which only
 * 'warpage' does (see 'warpage.ts').
 */
function runAnalysis(
    tab: SolvedTabId,
    analysis: AnalysisId,
    scenario: string,
    implementation: string | undefined,
    section?: Section,
    remesh?: RemeshAsk,
    stored = false,
    point?: string,
): void {
    if (shown === undefined) {
        return;
    }
    lastToken += 1;
    analysisRuns.set(lastToken, { tab, analysis, scenario, implementation, section, remesh, stored, point });
    // A cut is the same run asked again with the section: PartCAD reads the
    // result rather than solving it again, and cuts it (see 'cae.analyze').
    // Asked by the analysis rather than by the tab: a study is how it is listed.
    const cut = section === undefined ? undefined : (sectionRequest(section) ?? undefined);
    fetchTab({
        type: 'fetchTab',
        tab: analysis,
        token: lastToken,
        scenario,
        implementation,
        section: cut,
        // Only when it says otherwise than the scenario: left out, its own 'remesh:' decides.
        ...(remesh === undefined ? {} : { remesh }),
        ...(point === undefined ? {} : { point }),
        ...(stored ? { stored } : {}),
    });
}

/**
 * Draw a run of an analysis otherwise than it was answered, as its result's
 * controls ask - another field, step or mode, range or deformation, or as a
 * video: 'pc cae render -t <format>', from what the run left in its record and
 * never solving it again; with the implementation and the remesh it ran with,
 * which is what makes it that run. Under a token of its own, as a run is.
 */
function drawAnalysis(
    tab: SolvedTabId,
    analysis: AnalysisId,
    scenario: string,
    implementation: string | undefined,
    remesh: RemeshAsk,
    ask: CaeDrawAsk,
    point?: string,
): void {
    if (shown === undefined) {
        return;
    }
    lastToken += 1;
    analysisDraws.set(lastToken, { tab, analysis, scenario, implementation, remesh, ask, point });
    fetchTab({
        type: 'fetchTab',
        tab: analysis,
        token: lastToken,
        scenario,
        implementation,
        ...(remesh === undefined ? {} : { remesh }),
        ...(point === undefined ? {} : { point }),
        draw: {
            format: ask.format,
            field: ask.field,
            step: ask.step,
            range: ask.range,
            deformation: ask.deformation,
        },
    });
}

/** Ask what a run's result's types read, for the controls beside it on 'tab': answered through its 'setReads'. */
function askAnalysisReads(
    tab: SolvedTabId,
    analysis: AnalysisId,
    scenario: string,
    implementation: string | undefined,
): void {
    askFormats(
        analysis,
        { subject: 'cae', verb: 'render', analyses: [analysis], scenario, implementation },
        (answer, error) =>
            caeViews[tab]?.setReads?.(
                analysis,
                scenario,
                implementation,
                new TypeReads(error === undefined ? answer : undefined),
            ),
    );
}

/**
 * What the part declares for every analysis has arrived: each tab lists its own,
 * and the strips it decides are rebuilt.
 *
 * Not with 'keepCurrent', as for Simulation: this is the first the strips learn
 * about which analyses apply, and a reader who was on one for the last part
 * lands on it again now that it does.
 */
function onAnalyses(data: CaeListData | undefined, error: string | undefined): void {
    if (error !== undefined || data === undefined || data === null) {
        analyses = 'failed';
        for (const tab of SOLVED_TABS) {
            caeViews[tab]?.showError(error ?? 'PartCAD had nothing to say about what this part analyses.');
        }
    } else {
        data.analyses = data.analyses ?? {};
        analyses = data;
        for (const tab of SOLVED_TABS) {
            caeViews[tab]?.setScenarios(data);
        }
        openRequestedStudy(data);
    }
    if (shown === undefined) {
        return;
    }
    setAnalysisTabs(shown);
    tabs.setTabs(tabsFor(shown));
}

/** Take back what the Multibody tabs showed for the previous object. */
function resetSimulations(text: Waiting): void {
    simulations = undefined;
    for (const tab of RUN_TABS) {
        runTabs[tab].reset(text);
    }
}

/** The one picture a drawing of a run answered ('qual.sim.render'), as the tab shows a picture; undefined for none. */
export function drawnImage(data: SimulationDrawData | undefined): SimulationImage | undefined {
    const file = data?.exports?.[0]?.files?.[0];
    if (file === undefined || !(file.content instanceof Uint8Array)) {
        return undefined;
    }
    const dot = file.name.lastIndexOf('.');
    return {
        filename: file.name,
        extension: dot < 0 ? '' : file.name.slice(dot + 1).toLowerCase(),
        content: file.content,
    };
}

/** What the object declares under 'qual: sim:' has arrived: list it, and rebuild the strips it decides. */
function onSimulations(data: SimulationListData | undefined, error: string | undefined): void {
    if (error !== undefined || data === undefined || data === null) {
        simulations = 'failed';
        const why = error ?? 'PartCAD had nothing to say about what this simulates.';
        eachRunTab((view) => view.showError(why));
    } else {
        data.simulations = data.simulations ?? [];
        simulations = data;
        eachRunTab((view) => view.setScenarios(data));
    }
    if (shown === undefined) {
        return;
    }
    qualificationTabs.setTabs(qualificationTabsFor(shown));
    // Not with 'keepCurrent': this is the first the strip learns about whether
    // the group applies, and a reader who was on Qualification for the last object
    // lands on it again now that it does.
    tabs.setTabs(tabsFor(shown));
}

/** Take back what the Manufacturing tabs that own their panes showed for the previous object. */
function resetManufacturing(text: Waiting): void {
    manufacturing = undefined;
    detailsQueue = [];
    detailsToken = undefined;
    bvbView.setBusy(text);
    buildView.forget();
    buildView.setBusy('Select this tab to see how this is built.');
    assemblyView.setManufacturable(undefined);
    assemblyView.setBusy('Select this tab to write the assembly instructions.');
}

/** The choices on screen: what the Build and Assembly tabs are asked with. */
function currentChoices(): Choices {
    return manufacturing !== undefined && manufacturing !== 'failed' ? manufacturing.data.choices : {};
}

/**
 * The user moved a switch on Build vs Buy.
 *
 * Kept on this machine by the host. What the Build and Assembly tabs showed is
 * no longer the plan, so both are asked again when next looked at - neither is
 * on screen while a switch on Build vs Buy is being moved - and the strip is
 * rebuilt, since what is built and what is bought decides what it offers.
 */
function onChoicesChanged(choices: Choices): void {
    if (manufacturing === undefined || manufacturing === 'failed' || shown === undefined) {
        return;
    }
    const result = bvbView.current;
    manufacturing = { data: { ...manufacturing.data, choices }, result: result ?? manufacturing.result };
    saveChoices({ type: 'saveChoices', object: manufacturing.data.object, choices });
    // The bill of materials and the quote follow the choices too: what is built
    // is listed and quoted as what it is made of. The host reads them from the
    // shop, which the save above has written by the time either is asked.
    // One still being answered is for the old choices, and is stopped rather
    // than left to keep the daemon from the next request.
    for (const tab of ['build', 'assembly', ...DATA_TABS] as TabId[]) {
        if (awaiting.has(tab)) {
            cancelTab({ type: 'cancelTab', tab });
        }
        requested.delete(tab);
        awaiting.delete(tab);
    }
    for (const tab of DATA_TABS) {
        reset(tab);
    }
    buildView.setBusy('Select this tab to see how this is built.');
    assemblyView.setBusy('Select this tab to write the assembly instructions.');
    manufacturingTabs.setTabs(manufacturingTabsFor(shown), { keepCurrent: true });
}

/** Queue thumbnails and measurements to ask for, a few at a time. */
function requestDetails(objects: { name: string; kind: string }[]): void {
    detailsQueue.push(...objects);
    pumpDetails();
}

function pumpDetails(): void {
    // Only while the table is on screen. The tree is asked for on every show,
    // since the strip needs it, but the pictures are a projection per line - an
    // assembly selected only to be turned in 3D would otherwise queue one for
    // each of its parts ahead of every other tab's request.
    const onScreen = tabs.current === 'manufacturing' && manufacturingTabs.current === 'bvb';
    if (!onScreen || detailsToken !== undefined || detailsQueue.length === 0) {
        return;
    }
    const batch = detailsQueue.splice(0, DETAILS_BATCH);
    lastToken += 1;
    detailsToken = lastToken;
    fetchDetails({
        type: 'fetchDetails',
        token: lastToken,
        objects: batch,
        width: THUMBNAIL_SIZE,
        height: THUMBNAIL_SIZE,
    });
}

function onDetails(message: DetailsMessage): void {
    if (message.token !== detailsToken) {
        return;
    }
    detailsToken = undefined;
    if (message.items !== undefined) {
        bvbView.setDetails(message.items);
    } else if (message.error !== undefined) {
        reportError(`failed to fetch the Build vs Buy details: ${message.error}`);
    }
    pumpDetails();
}

/** Ask for the Build tab's plan, and then for its pages. */
function requestPlan(): void {
    if (shown === undefined) {
        return;
    }
    requested.add('build');
    buildPhase = 'plan';
    buildView.setBusy(working('Working out the order things are made in…'));
    request('build', { choices: currentChoices(), recursive: buildView.recursive, document: false });
}

/** Ask for the assembly instructions, as the Assembly tab is set. */
function requestGuide(): void {
    if (shown === undefined) {
        return;
    }
    requested.add('assembly');
    assemblyView.setBusy(
        working('Writing the assembly instructions… The first time takes a while: every step is drawn.'),
    );
    request('assembly', {
        choices: currentChoices(),
        recursive: assemblyView.recursive,
        buildParts: assemblyView.buildParts,
        format: assemblyView.format,
    });
}

/**
 * Render the object to the file type a render tab has chosen.
 *
 * Again on every change of it, and never from a cache: a render is the object as
 * it is now, and the host keeps only the file on screen - which is the one Save
 * saves.
 */
function renderTab(tab: TabId): void {
    const view = renderViews[tab];
    if (view === undefined || shown === undefined) {
        return;
    }
    requested.add(tab);
    delete renderShown[tab];
    if (tab === '2d' && !(designReads instanceof TypeReads)) {
        // What the object's types read first, which is what the picture's
        // options are sent by ('updatePicture2d'): a declaration read, not a
        // render, so the picture waits a moment rather than being drawn twice.
        view.setBusy(working('Rendering…'));
        const asked = generation;
        withDesignReads(() => {
            if (generation === asked && requested.has('2d') && renderShown['2d'] === undefined) {
                renderTab('2d');
            }
        });
        return;
    }
    // The Draft tab's drawing is asked as it is; what it reads says only whether
    // its viewpoint works.
    withDesignReads();
    const format = view.format;
    // What the boxes beside the drawing ask for: which links to keep, and - on
    // the 2D tab, whose rows include the ports and the interfaces - which of
    // those to draw on top of the projection.
    const tree = renderTrees[tab];
    const filter = tree?.filter();
    if (filterIsEmpty(filter)) {
        // Every part has been unticked. There is no picture of that, and the
        // filter language has no way to ask for one either (an empty mask reads
        // as "everything"), so it is said here rather than sent.
        view.setBusy('Nothing is selected. Tick something on the left to render it.');
        awaiting.delete(tab);
        return;
    }
    const overlay = tree?.overlay();
    view.setBusy(
        working(
            tab === 'draft'
                ? 'Drawing… The first drawing can take a few minutes, while PartCAD installs what makes it.'
                : 'Rendering…',
        ),
    );
    // What the view panel beside it says: where to look from - the 2D tab only,
    // and only once it has been moved, so that a package's own viewpoint is
    // what a picture starts out with - and what to cut the object to first.
    const viewpoint = tab === '2d' ? viewpoint2d : tab === 'draft' ? viewpointDraft : undefined;
    const extras = {
        // A sketch is flat: its drawing is one view of its plane, face on,
        // rather than the three planes and the perspective of a solid.
        singleView: tab === 'draft' && shown.kind === 'sketch' ? SKETCH_DRAFT_VIEW : undefined,
        viewportOrigin: viewpoint?.origin,
        viewportUp: viewpoint?.up,
        section: sectionRequest(designSection) ?? undefined,
        filter,
        withPorts: overlay?.ports,
        withInterfaces: overlay?.interfaces,
        withInternals: overlay?.internals,
        // The ports themselves, so the picture draws the ones the panel says and
        // no others. Left out when the panel lists none - the Draft tab - so
        // that nothing narrows an overlay a file type asked for itself.
        ports: overlay !== undefined && overlay.select.length > 0 ? overlay.select : undefined,
        // The callout boxes under the tree, on the tab that has them.
        ...(tab === '2d' ? renderOptions(labels.current) : {}),
        // And its picture options, each only where the type shown reads it.
        ...(tab === '2d' ? picture2d.current : {}),
    };
    renderShown[tab] = extras;
    request(tab, { format, plugin: view.plugin, ...extras });
}

/** The one view a sketch's drawing is laid out with: the plane it is drawn in, face on. */
const SKETCH_DRAFT_VIEW = 'top';

/** The panel's strip opened a group: open whichever of its tabs it is on. */
function onTabSelected(tab: TabId): void {
    if (tab === 'requirements' || tab === 'contents') {
        // A tab of its own, with no strip under it.
        onLeafSelected(tab);
        return;
    }
    const inner = groups[tab]?.current;
    if (inner !== undefined) {
        onInnerSelected(tab, inner);
    }
}

/**
 * A group's strip opened one of its tabs.
 *
 * A group's strip is rebuilt while another group may be the one on screen, and
 * nothing is fetched for a tab nobody can see.
 */
function onInnerSelected(group: TabId, tab: TabId): void {
    if (tabs.current !== group) {
        return;
    }
    // A tab that holds a strip of studies has nothing of its own to fill in: the
    // study it is on has.
    const leaf = isDisciplineTab(tab) ? studyTabs[tab].current : tab;
    if (leaf !== undefined) {
        onLeafSelected(leaf);
    }
}

/**
 * What the analysis tabs other than 'shown' are drawing of their runs, taken
 * back: a tab left is waiting for none of it (review D8). Each is told its
 * drawing was taken back ('onTabCancelled'), and its controls say so.
 */
function stopAnalysisDraws(shownTab: TabId): void {
    const left = new Set(
        [...analysisDraws.values()].filter((drawing) => drawing.tab !== shownTab).map((drawing) => drawing.analysis),
    );
    for (const analysis of left) {
        cancelTab({ type: 'cancelTab', tab: analysis, draws: true });
    }
}

/** A tab with contents came on screen: draw it, asking for it if need be. */
function onLeafSelected(tab: TabId): void {
    stopAnalysisDraws(tab);
    if (tab === '3d' || tab === 'cam') {
        // One canvas for both: in the pane on screen, with that pane's panel.
        placeStage(tab);
        // The canvas had no size at all while the tab was hidden, and a WebGL
        // renderer does not find out on its own that it has one again.
        scene?.resizeCanvas();
        // A section chosen on the 2D or Draft tab is this tab's too, and each
        // of the two draws the object its own way.
        redraw();
        if (tab === '3d') {
            // What the components cost, and where each material is, if the
            // boxes ask and this show has not.
            askPrices();
            askMaterials();
        }
        // Clickable on the 3D tab alone, and asked for there.
        askComments();
        return;
    }
    if (isSolvedTab(tab)) {
        // Same reason as the 3D view: a result mesh is drawn on a canvas that
        // had no size while its tab was hidden.
        caeViews[tab]?.resize();
        // The scenarios were asked for with the show; what selecting the tab
        // asks for is a run of the scenario selected in it, the first time --
        // an analysis is not a lookup, and the pane says it is running.
        caeViews[tab]?.start();
        return;
    }
    if (tab === 'bvb') {
        // The table's pictures waited for it to be looked at (see 'pumpDetails').
        pumpDetails();
    }
    if (isRunTab(tab)) {
        // The list was asked for with the show; what selecting the tab asks for
        // is a run of the scenario selected in it, the first time.
        runTabs[tab].view.start();
        return;
    }
    if (requested.has(tab)) {
        return;
    }
    if (tab === 'requirements') {
        verifyRequirements();
        // And what the tab opens with: the description, and the images as bytes.
        askDescription();
        return;
    }
    if (tab === 'contents') {
        // Asked when looked at: an object listed whose picture was never
        // rendered is rendered for it, which takes a while the first time.
        requested.add('contents');
        contentsView.setBusy(working('Asking PartCAD for the contents of this package…'));
        request('contents');
        return;
    }
    if (isOpsTab(tab)) {
        // Each asks what it needs itself, and is answered through the callback
        // it asked with (see 'opsAnswers').
        const subject = opsSubject();
        if (subject !== undefined) {
            requested.add(tab);
            ({ revisions: revisionsView, dependencies: dependenciesView, usedby: usedByView, impact: impactView })[
                tab
            ].start(subject);
        }
        return;
    }
    if (isQualTestTab(tab)) {
        listTests(tab);
        return;
    }
    if (tab === 'build') {
        requestPlan();
        return;
    }
    if (tab === 'assembly') {
        requestGuide();
        return;
    }
    if (tab === 'bvb') {
        requested.add('bvb');
        bvbView.setBusy(working('Asking PartCAD what this is made of…'));
        request('bvb');
        return;
    }
    if (tab === 'cmf') {
        // An object's items are built for it - what a source states is only
        // known once it is read - which the 3D view has done by now; a
        // declaration is read and nothing is built.
        requested.add('cmf');
        cmfView.setBusy(
            working(
                isDeclaration(shown?.kind)
                    ? 'Asking PartCAD what this is…'
                    : 'Asking PartCAD what each item is in: its colour, material and finish…',
            ),
        );
        request('cmf');
        return;
    }
    if (isRenderTab(tab)) {
        renderTab(tab);
        return;
    }
    requested.add(tab);
    reset(tab).appendChild(working('Asking PartCAD…'));
    request(tab);
}

/**
 * A request taken back before it was answered (review D2): what was waiting for
 * it is told so - a row is no longer running, a picture no longer being drawn
 * - and can ask again. A tab's own question (the request it refills itself
 * with) is asked again when the tab is next looked at.
 */
function onTabCancelled(tab: FetchedId, token: number): void {
    if (isHeaderId(tab)) {
        onHeaderCancelled(tab, token);
        return;
    }
    const formatted = formatsCancels.get(token);
    formatsAnswers.delete(token);
    formatsCancels.delete(token);
    if (formatted !== undefined) {
        formatted();
        return;
    }
    if (isRunTab(tab) && runTabs[tab].cancelled(token)) {
        return;
    }
    const redrawn = isAnalysis(tab) ? analysisDraws.get(token) : undefined;
    if (redrawn !== undefined) {
        analysisDraws.delete(token);
        const { analysis, scenario, implementation, remesh, ask } = redrawn;
        caeViews[redrawn.tab]?.showDrawn?.(
            analysis,
            scenario,
            implementation,
            remesh,
            ask,
            undefined,
            undefined,
            true,
            redrawn.point,
        );
        return;
    }
    const analysed = isAnalysis(tab) ? analysisRuns.get(token) : undefined;
    if (analysed !== undefined) {
        analysisRuns.delete(token);
        if (analysed.section === undefined) {
            caeViews[analysed.tab]?.stopped(
                analysed.analysis,
                analysed.scenario,
                analysed.implementation,
                analysed.remesh,
                analysed.stored,
                analysed.point,
            );
        }
        return;
    }
    opsAnswers.delete(token);
    if (isAnalysis(tab)) {
        return;
    }
    if (awaiting.get(tab) === token) {
        awaiting.delete(tab);
        requested.delete(tab);
    }
}

function onTabData(tab: FetchedId, token: number, data: unknown, error: string | undefined): void {
    if (isHeaderId(tab)) {
        onHeaderData(tab, token, data, error);
        return;
    }
    const formatted = formatsAnswers.get(token);
    if (formatted !== undefined) {
        // What a tab's types read, asked under a token of its own: see 'askFormats'.
        formatsAnswers.delete(token);
        formatsCancels.delete(token);
        formatted(data as FormatsAnswer | undefined, error);
        return;
    }
    if (isRunTab(tab) && runTabs[tab].answered(token, data, error)) {
        // About a run, under a token of its own: see 'RunsTab'.
        return;
    }
    const redrawn = isAnalysis(tab) ? analysisDraws.get(token) : undefined;
    if (redrawn !== undefined) {
        // A run drawn again by its result's controls: see 'drawAnalysis'.
        analysisDraws.delete(token);
        const { analysis, scenario, implementation, remesh, ask } = redrawn;
        const answer = data as CaeDrawData | undefined;
        caeViews[redrawn.tab]?.showDrawn?.(
            analysis,
            scenario,
            implementation,
            remesh,
            ask,
            error === undefined ? answer : undefined,
            error ?? (answer?.failed?.length ? 'PartCAD could not draw it: the log says why.' : undefined),
            false,
            redrawn.point,
        );
        return;
    }
    if (isAnalysis(tab)) {
        // A run of one scenario, answered under a token of its own as well: see
        // 'runAnalysis'. A scenario that could not run is in the answer, as its
        // 'error'; what arrives as 'error' here is a request that failed. An
        // analysis is fetched for no other reason, so an answer with no run
        // waiting for it is one for an object no longer on screen.
        const analysed = analysisRuns.get(token);
        if (analysed === undefined) {
            return;
        }
        analysisRuns.delete(token);
        const view = caeViews[analysed.tab];
        const { analysis, scenario, implementation, section, remesh, stored, point } = analysed;
        if (section !== undefined) {
            if (error !== undefined) {
                view?.showCutError(analysis, scenario, implementation, section, error, remesh, point);
            } else {
                const cut = data as CaeRunData | undefined;
                view?.showCut(analysis, scenario, implementation, section, cut, remesh, point);
            }
        } else if (error !== undefined) {
            view?.showRunError(analysis, scenario, error, implementation, remesh, stored, point);
        } else {
            const run = data as CaeRunData | undefined;
            view?.showRun(analysis, scenario, run, implementation, remesh, stored, point);
        }
        return;
    }
    const answer = isOpsTab(tab) ? opsAnswers.get(token) : undefined;
    if (answer !== undefined) {
        // One of an Operations tab's questions, each answered under a token
        // of its own: see 'askOps'.
        opsAnswers.delete(token);
        answer(data, error);
        return;
    }
    if (awaiting.get(tab) !== token) {
        // For an object that is no longer on screen, or for a run this tab has
        // since been asked to replace.
        return;
    }
    awaiting.delete(tab);

    if (isRenderTab(tab)) {
        const view = renderViews[tab];
        if (error !== undefined) {
            view?.showError(error);
        } else if (data === null || data === undefined) {
            view?.showError('PartCAD rendered nothing.');
        } else {
            try {
                view?.show(data as RenderData);
            } catch (e: unknown) {
                view?.showError(`Failed to display this: ${e}`);
                reportError(`failed to render the '${tab}' tab: ${e}`);
            }
            if (tab === '2d') {
                // Where the picture was looked at from, as the renderer said -
                // the panel's own until it has been moved, then what it asked.
                const drawnFrom = viewpoint2d ?? viewpointOf((data as RenderData).viewport);
                viewPanels['2d']?.setViewpoint(
                    drawnFrom,
                    drawnFrom === undefined ? 'The renderer did not say where it looked from' : undefined,
                );
            }
        }
        return;
    }

    if (tab === 'bvb') {
        onBvb(data as BvbData | undefined, error);
        return;
    }
    if (tab === 'cmf') {
        if (error !== undefined) {
            cmfView.showError(error);
        } else if (data === null || data === undefined) {
            cmfView.showError('PartCAD had nothing to say about what this is in.');
        } else {
            try {
                cmfView.show(data as CmfData);
            } catch (e: unknown) {
                cmfView.showError(`Failed to display this: ${e}`);
                reportError(`failed to render the 'cmf' tab: ${e}`);
            }
        }
        return;
    }
    if (tab === 'requirements') {
        onRequirements(data as RequirementsData | undefined, error);
        return;
    }
    if (tab === 'contents') {
        onContents(data as ContentsData | undefined, error);
        return;
    }
    if (isQualTestTab(tab)) {
        onTests(tab, data as TestData | undefined, error);
        return;
    }
    if (tab === 'qualification-multibody') {
        onSimulations(data as SimulationListData | undefined, error);
        return;
    }
    if (tab === 'analysis') {
        onAnalyses(data as CaeListData | undefined, error);
        return;
    }
    if (tab === 'cam') {
        onCamSettings(data as CamSettingsData | undefined, error);
        return;
    }
    if (tab === 'design') {
        onPrices(data as PricesData | undefined, error);
        return;
    }
    if (tab === '3d') {
        onMaterials(data as MaterialClustersData | undefined, error);
        return;
    }
    if (tab === 'build') {
        onPlan(data as PlanData | undefined, error);
        return;
    }
    if (tab === 'assembly') {
        if (error !== undefined) {
            assemblyView.showError(error);
        } else if (data === null || data === undefined) {
            assemblyView.showError('PartCAD wrote no assembly instructions.');
        } else {
            try {
                assemblyView.show(data as GuideData);
            } catch (e: unknown) {
                assemblyView.showError(`Failed to display this: ${e}`);
                reportError(`failed to render the 'assembly' tab: ${e}`);
            }
        }
        return;
    }

    const pane = reset(tab);

    if (error !== undefined) {
        // Not every refusal is a failure: asking for the instructions of an
        // assembly that has no assembly steps is answered with why, and that is
        // what the reader needs to see.
        pane.appendChild(el('p', 'error', error));
        return;
    }
    if (data === null || data === undefined) {
        pane.appendChild(placeholder('PartCAD had nothing to say about this.'));
        return;
    }

    try {
        render(tab, pane, data);
    } catch (e: unknown) {
        empty(pane);
        pane.appendChild(el('p', 'error', `Failed to display this: ${e}`));
        reportError(`failed to render the '${tab}' tab: ${e}`);
    }
}

/**
 * What the object is made of has arrived: draw the table, and rebuild the strip
 * it decides.
 *
 * Not with 'keepCurrent': this is the first the strip learns about the object,
 * and Build vs Buy of a part with nothing under it is not a tab to be left on.
 */
function onBvb(data: BvbData | undefined, error: string | undefined): void {
    if (error !== undefined || data === undefined || data === null) {
        manufacturing = 'failed';
        bvbView.showError(error ?? 'PartCAD had nothing to say about what this is made of.');
    } else {
        try {
            data.choices = data.choices ?? {};
            const result = bvbView.render(data);
            manufacturing = { data, result };
            // Known as soon as the tree is, which is long before the
            // instructions are written: the Assembly tab says so up front.
            assemblyView.setManufacturable(data.tree.manufacturable);
        } catch (e: unknown) {
            manufacturing = 'failed';
            bvbView.showError(`Failed to display this: ${e}`);
            reportError(`failed to render the 'bvb' tab: ${e}`);
        }
    }
    if (shown !== undefined) {
        manufacturingTabs.setTabs(manufacturingTabsFor(shown));
    }
}

/**
 * Ask whether the model meets its requirements: what opening the tab does.
 *
 * What is already known is drawn meanwhile, every mark pending, so that the
 * reader sees what is required while the model is being measured against it.
 */
function verifyRequirements(): void {
    if (shown === undefined) {
        return;
    }
    requested.add('requirements');
    requirementsReread = false;
    const known = requirementsShown();
    if (known !== undefined) {
        requirementsView.show(withoutVerdicts(known), true);
    } else {
        requirementsView.setBusy(working('Checking the requirements…'));
    }
    requirementsRun = { asked: new Set(), answers: new Map() };
    request('requirements', { verify: true, mayRun: false });
}

/**
 * How far the Requirements tab has got with the features a scenario is to
 * ensure: everything that takes no run is asked for first, then one feature at a
 * time ('nextToRun'), then all of it once more - what is known by then - which
 * is what the daemon records as the check's verdict.
 */
let requirementsRun: {
    /** The features asked for, whatever came of it. */
    asked: Set<string>;
    /** What each came to: kept over the last answer, which knows only what a cache does. */
    answers: Map<string, RequirementFeature>;
    /** The one a scenario is being run for. */
    running?: string;
    recorded?: boolean;
} = { asked: new Set(), answers: new Map() };

/** Run a scenario of one feature, for being looked at or for being asked for. */
function runRequirement(feature: string): void {
    const known = requirementsShown();
    if (known === undefined) {
        return;
    }
    requirementsRun.asked.add(feature);
    requirementsRun.running = feature;
    requirementsView.show(known, false, feature);
    request('requirements', { verify: true, only: [feature] });
}

/** What was asked for of the requirements has been answered: ask for what is left. */
function continueRequirements(known: RequirementsData): void {
    const next = nextToRun(known, requirementsRun.asked);
    if (next !== undefined) {
        runRequirement(next);
    } else if (
        requirementsRun.answers.size > 0 &&
        !requirementsRun.recorded &&
        !known.features.some(({ ensured }) => ensured?.verdict === 'not-run')
    ) {
        requirementsRun.recorded = true;
        request('requirements', { verify: true, mayRun: false });
    }
}

/** What a scenario run for one feature came to, laid over what was known. */
function onRequirementRun(data: RequirementsData | undefined, error: string | undefined): void {
    const known = requirementsShown();
    const name = requirementsRun.running;
    requirementsRun.running = undefined;
    if (shown === undefined || known === undefined || name === undefined) {
        return;
    }
    const answered = data?.features.find((feature) => feature.name === name && feature.ensured);
    if (answered === undefined) {
        // Left as it was, with a button to ask again.
        requirementsView.show(known, false);
        reportMessage({
            level: 'error',
            title: `'${name}' could not be checked`,
            text: error ?? 'PartCAD had nothing to say about it.',
        });
        return;
    }
    requirementsRun.answers.set(name, answered);
    requirementsRun.recorded = false;
    const merged = withFeatures(known, [answered]);
    requirements = { object: identify(shown), data: merged };
    requirementsView.show(merged, false);
    continueRequirements(merged);
}

/**
 * What the object is required to be has arrived: remember it, and draw it.
 *
 * Asked on every show, so a refusal before the tab has been opened - a daemon
 * too old to know the question - is kept to itself; once the tab has been
 * opened, a refusal is the tab's answer. Whether there is a tab does not depend
 * on it (see 'requirementsOffered'), so the strip is not rebuilt for it.
 */
function onRequirements(data: RequirementsData | undefined, error: string | undefined): void {
    if (shown === undefined) {
        return;
    }
    if (requirementsRun.running !== undefined) {
        onRequirementRun(data ?? undefined, error);
        return;
    }
    const reread = requirementsReread;
    requirementsReread = false;
    if (reread && error === undefined && data) {
        requirements = { object: identify(shown), data };
        verifyRequirements();
        return;
    }
    if (error !== undefined || data === undefined || data === null) {
        if (requested.has('requirements')) {
            const known = requirementsShown();
            if (error !== undefined) {
                requirementsView.showError(error);
            } else if (reread || (known !== undefined && !nothingRequired(known))) {
                // The daemon answers nothing, having said why in its log, when the object's package is not loaded.
                // Something is known to be required, or was changed, so the tab does not say that nothing is.
                requirementsView.showError(
                    'The requirements could not be checked: the package of this object is not loaded (see its log).',
                );
            } else {
                requirementsView.show(nothingKnown(shown), false);
            }
            return;
        }
        requirements = undefined;
    } else {
        data = withFeatures(data, [...requirementsRun.answers.values()]);
        requirements = { object: identify(shown), data };
        try {
            requirementsView.show(data, requested.has('requirements') && !data.verified);
            if (data.verified) {
                continueRequirements(data);
            }
        } catch (e: unknown) {
            requirementsView.showError(`Failed to display this: ${e}`);
            reportError(`failed to render the 'requirements' tab: ${e}`);
        }
    }
}

/** The package's document has arrived, or could not be made. */
function onContents(data: ContentsData | undefined, error: string | undefined): void {
    if (error !== undefined || data === undefined || data === null) {
        contentsView.showError(error ?? 'PartCAD had nothing to say about what this package contains.');
        return;
    }
    try {
        contentsView.show(data);
    } catch (e: unknown) {
        contentsView.showError(`Failed to display this: ${e}`);
        reportError(`failed to render the 'contents' tab: ${e}`);
    }
}

/**
 * Opening a Qualification tab: list its tests first, which runs nothing, and run them
 * once the list is on screen (see 'onTests').
 *
 * In two steps because the second is as slow as the slowest check - an
 * interference builds the whole assembly, a simulation starts a simulator - and
 * a reader who opened the tab to read what a check is should not wait for all
 * of them to find out.
 */
function listTests(tab: TabId): void {
    const view = testViews[tab];
    if (shown === undefined || !shown.package || view === undefined) {
        return;
    }
    requested.add(tab);
    view.setBusy(working('Asking PartCAD which tests apply…'));
    request(tab, { verify: false });
}

/** "Run again": every test of the tab's subtype, through the cache, as 'pc qual test' runs them. */
function runTests(tab: TabId): void {
    const view = testViews[tab];
    if (shown === undefined || !shown.package || view === undefined) {
        return;
    }
    requested.add(tab);
    view.markRunning();
    request(tab, { verify: true });
}

/**
 * A tab's tests, or their verdicts, have arrived: draw them, and run the tests
 * if this was only the list.
 */
function onTests(tab: TabId, data: TestData | undefined, error: string | undefined): void {
    const view = testViews[tab];
    if (view === undefined) {
        return;
    }
    if (error !== undefined || data === undefined || data === null) {
        view.showError(error ?? "PartCAD had nothing to say about this object's tests.");
        return;
    }
    try {
        view.show(data, !data.verified);
    } catch (e: unknown) {
        view.showError(`Failed to display this: ${e}`);
        reportError(`failed to render the '${tab}' tab: ${e}`);
        return;
    }
    if (!data.verified) {
        runTests(tab);
    }
}

/**
 * What a topology finding's "Show" asked to single out, until the object it is
 * on arrives: the show that follows the request, which is the first moment the
 * 3D view has the finding's geometry to leave unfaded.
 */
let pendingFinding: Finding | undefined;

/**
 * Where "Back" on a finding's card goes, until the object it names arrives:
 * that object, as '<package>:<name>', and the tab to open on it.
 */
let returning: { object: string; tab: TabId } | undefined;

/**
 * An artifact's button: show the object the check left behind, as the explorer
 * would, in 3D.
 *
 * The panel moves to Design first, as if the reader had clicked it: an artifact
 * is something to turn and take apart - the two parts of an interference
 * switched off to leave what they share - and left on this tab, the next show
 * would only start checking the artifact itself.
 */
function showArtifact(artifact: TestArtifact, result: TestResult, subtype: string): void {
    // A topology finding is shown singled out: what it is about in a colour of
    // its own, the rest faint, a callout on each piece, and what the check
    // said in a card over the view - with the way back to it.
    const subject =
        shown !== undefined && shown.package && shown.name
            ? { package: shown.package, name: shown.name, kind: shown.kind ?? 'part' }
            : undefined;
    pendingFinding = findingOf(artifact, result, subtype, subject);
    tabs.click('design');
    designTabs.click('3d');
    showObject({ type: 'showObject', package: artifact.package, name: artifact.name, kind: artifact.kind });
}

/**
 * Say a topology finding over the 3D view and single it out in it, or take
 * whichever is said away - and with it what it singled out, so that all of the
 * object is drawn again.
 */
function showFinding(finding: Finding | undefined): void {
    if (finding === undefined) {
        const was = findingCard.finding;
        findingCard.hide();
        void sceneLoaded.then((view) => view?.setFindingCallouts([]));
        if (was !== undefined) {
            chooseInDesign(undefined);
        }
        return;
    }
    // The CMF chip says less than the card does, about the same thing.
    chooseInDesign({ item: finding.focus.item, label: finding.focus.label });
    choiceChip.hidden = true;
    findingCard.show(finding);
    void sceneLoaded.then((view) => view?.setFindingCallouts(finding.features));
}

/**
 * "Back" on a finding's card: the object the finding is on, on the tab of its
 * subtype, with the check that found it open - where "Show" was pressed.
 */
function backToFinding(finding: Finding): void {
    const subject = finding.subject;
    if (subject === undefined) {
        return;
    }
    const tab = finding.subtype as TabId;
    testViews[tab]?.prefer(finding.check);
    returning = { object: `${subject.package}:${subject.name}`, tab };
    showFinding(undefined);
    showObject({ type: 'showObject', package: subject.package, name: subject.name, kind: subject.kind });
}

/** The Build tab's plan, or its pages: the plan is drawn, and the pages asked for after it. */
function onPlan(data: PlanData | undefined, error: string | undefined): void {
    const phase = buildPhase;
    if (error !== undefined || data === undefined || data === null) {
        const message = error ?? 'PartCAD had nothing to say about how this is built.';
        if (phase === 'plan') {
            buildView.showError(message);
        } else {
            buildView.showDocumentError(message);
        }
        return;
    }
    if (phase === 'plan') {
        buildView.showPlan(data);
        buildPhase = 'document';
        request('build', { choices: currentChoices(), recursive: buildView.recursive, document: true });
        return;
    }
    buildView.showDocument(data);
}

function render(tab: TabId, pane: HTMLElement, data: unknown): void {
    switch (tab) {
        case 'bom':
            renderBom(pane, data as BomData);
            return;
        case 'supply':
            supplyView.render(
                data as SupplyData,
                shown?.kind ?? null,
                pricesToCome.answered(data as SupplyData),
                morePrices,
            );
            return;
        default:
            return;
    }
}

/**
 * What the panel shows, for `pc ide state`: the tab, the sub-tab and - on a
 * sub-tab that holds a strip of them - the study on screen, what every strip offers, and for each sub-tab its filter and its selections.
 *
 * Per sub-tab because they differ by sub-tab: 3D, 2D and Draft share the boxes
 * ticked in their trees (see 'selection'), but 2D also draws port overlays and
 * has a format, Draft has a drawing package and a format of its own, each
 * Manufacturing tab has switches nobody else has, and Simulation and every
 * analysis have the simulation or scenario selected and the verdict of each run.
 * 'filters' is what the sub-tab would send 'pc render --filter' -- null for the
 * whole object -- and is reported for the three that send one.
 */
function collectState(): Record<string, unknown> {
    const tab = tabs.current;
    const subTab = tab !== undefined ? groups[tab]?.current : undefined;
    const study = subTab !== undefined ? groups[subTab]?.current : undefined;
    const subTabs: Record<string, unknown> = {};
    const strips: Record<string, unknown> = { panel: tabs.offered };
    for (const [group, strip] of Object.entries(groups)) {
        if (strip === undefined) {
            continue;
        }
        strips[group] = strip.offered;
        for (const offered of strip.offered) {
            const id = offered.id;
            if (isDisciplineTab(id)) {
                // Nothing of its own: its studies are listed under 'tabs', and are each here.
                continue;
            }
            const tree = id === '3d' ? objectTree : renderTrees[id];
            const selections: Record<string, unknown> = { controls: controlValues(panes[id]) };
            // What its videos say of themselves: that each loaded, and how long it is (review E1).
            const videos = videoStates(panes[id]);
            if (videos.length > 0) {
                selections.videos = videos;
            }
            if (tree !== undefined) {
                selections.tree = tree.rows();
            }
            if (id === '2d') {
                selections.overlays = renderTrees['2d']!.overlay();
            }
            const panel = viewPanels[id];
            if (panel !== undefined) {
                // The view panel's: where the view is looked at from and, on
                // the Design tabs, what the object is cut to.
                selections.view = {
                    expanded: panel.side.expanded,
                    viewpoint: panel.current ?? null,
                    section: DESIGN_TABS.includes(id) ? designSection : null,
                };
            }
            if (id === '3d') {
                // How the object is drawn: what the "Extra details" box says.
                selections.extraDetails = extraDetails ?? null;
                // And how far apart an assembly's items are drawn, from 0 to 1.
                selections.explode = shown?.kind === 'assembly' ? explosion.fraction : null;
            }
            if (id === 'cam') {
                // What the CAM tab is trying in place of what the part states.
                selections.cam = { machine: camData && camData !== 'failed' ? camData.machine : null, tried: camTried };
            }
            if (isRunTab(id)) {
                // Which scenario is on screen, how each run went and - on
                // Qualification - which of its two sub-tabs is open, which
                // no control in the pane holds: the list is rows, not a select.
                selections.simulation = runTabs[id].view.state();
            }
            if (isSolvedTab(id)) {
                // The same for an analysis: which scenario is on screen, what
                // each is set to run with and how each run went. The field's
                // own text is among the controls already.
                selections.analysis = caeViews[id]?.state();
            }
            if (id === 'revisions') {
                // Which row is on screen and what it is compared with: the
                // list is rows, and the toggle buttons, not controls.
                selections.revisions = revisionsView.state();
            }
            subTabs[id] = { filters: tree?.filter() ?? null, selections };
        }
    }
    return {
        subject: shown ? { name: shown.name, kind: shown.kind, package: shown.package } : null,
        // The row above the tabs: how the object is spelled, and which drawer is open under it.
        header: headerState(),
        tab: tab ?? null,
        subTab: subTab ?? null,
        study: study ?? null,
        tabs: strips,
        subTabs,
    };
}

/** Answer the host's 'state' with the state and a screenshot of the sub-tab on screen. */
async function answerState(token: number): Promise<void> {
    let state: Record<string, unknown>;
    try {
        state = collectState();
    } catch (error: unknown) {
        state = { error: error instanceof Error ? error.message : String(error) };
    }
    const reply: StateReplyMessage = { type: 'state', token, state };
    const on = (state.study ?? state.subTab ?? state.tab) as TabId | null | undefined;
    if (!on) {
        reply.screenshotError = 'nothing is on screen in the Digital Thread';
    } else {
        try {
            reply.screenshot = await snapshot(panes[on], (canvas) => {
                // The 3D view draws only when something changed, and its buffer
                // is gone once drawn: it has to draw again to be read.
                if (scene !== undefined && canvas.classList.contains('surface')) {
                    return scene.screenshot();
                }
                try {
                    return canvas.toDataURL('image/png');
                } catch {
                    return undefined;
                }
            });
        } catch (error: unknown) {
            reply.screenshotError = error instanceof Error ? error.message : String(error);
        }
    }
    sendState(reply);
}

// A change of colour theme restyles this page in place - VS Code sets the
// theme's variables on its root again, and its kind on the body - and a view
// drawn against the editor's background ('partcad.viewer.background' set to
// 'editor') would go on being drawn against the old one until something else
// made it look again. Said only when that background did change: the body's
// classes change for other reasons too.
let themedBackground = panelBackground()?.join();
const themeWatch = new MutationObserver(() => {
    const now = panelBackground()?.join();
    if (now !== themedBackground) {
        themedBackground = now;
        window.dispatchEvent(new Event(LOOK_CHANGED));
    }
});
themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ['style', 'class'] });
themeWatch.observe(document.body, { attributes: true, attributeFilter: ['style', 'class'] });

window.addEventListener('message', (event: MessageEvent<HostMessage>) => {
    const message = event.data;
    if (message.type === 'state') {
        void answerState(message.token);
    } else if (message.type === 'sectionShown') {
        onSectionShown(message);
    } else if (message.type === 'explodeOffsets') {
        explosion.answer(message.token, message.offsets, message.error, message.ports);
    } else if (message.type === 'camSaved') {
        onCamSaved(message);
    } else if (message.type === 'activity') {
        activityBanners.show(message.snapshot);
    } else if (message.type === 'requirementEdited') {
        onRequirementEdited(message);
    } else if (message.type === 'descriptionEdited') {
        onDescriptionEdited(message.token, message.error);
    } else if (message.type === 'parametersApplied') {
        if (message.token === parametersApplying) {
            parametersApplying = undefined;
            parametersDrawer.applyDone(message.error);
        }
    } else if (message.type === 'typeUnchanged') {
        // Only if that object is still the one shown: another has a list of its own.
        if (
            shown !== undefined &&
            shown.kind === message.kind &&
            shown.package === message.package &&
            declaredName(shown.name ?? '') === declaredName(message.name)
        ) {
            detailsDrawer.typeUnchanged(message.value);
        }
    } else if (message.type === 'headerState') {
        sendHeaderState({
            type: 'headerState',
            token: message.token,
            properties: headerDescription !== undefined ? detailsDrawer.properties : undefined,
            values: parametersDrawer.values,
        });
    } else if (message.type === 'opsWritten') {
        onOpsWritten(message);
    } else if (
        message.type === 'comments' ||
        message.type === 'commentLocated' ||
        message.type === 'commentAdded' ||
        message.type === 'filesAttached'
    ) {
        onCommentsAnswer(message);
    } else if (message.type === 'clear') {
        clear();
    } else if (message.type === 'show') {
        // Before anything else, and before anything is awaited: what the host
        // sent is held from now on, and what it said to let go of is let go of,
        // whichever show ends up drawn (see 'geometryCache.ts').
        geometryCache.receive(message);
        show(message);
    } else if (message.type === 'tabData') {
        if (message.cancelled === true) {
            onTabCancelled(message.tab, message.token);
        } else {
            onTabData(message.tab, message.token, message.data, message.error);
        }
    } else if (message.type === 'feed') {
        // A run watched as it happens says how far it has got.
        eachRunTab((view) => view.feed(message.event));
    } else if (message.type === 'details') {
        onDetails(message);
    } else if (message.type === 'spaceMouseState') {
        // The device's, not the 3D view's: that view loads only once its surface
        // exists, which can be after this has been said, and it is not the only
        // view the device moves.
        spaceMouse.settings = message.settings;
        spaceMouse.active = message.active;
        spaceMouse.spacenavd = message.spacenavd;
        spaceMouse.spacenavdDevice = message.spacenavdDevice;
    } else if (message.type === 'spaceMouseEvent') {
        if (message.motion !== undefined) {
            spaceMouse.spacenavMotion(message.motion, performance.now());
        } else if (message.button !== undefined) {
            spaceMouse.spacenavButton(message.button, message.pressed === true);
        }
    } else if (message.type === 'panelChoices') {
        onPanelChoices(message.choices);
    } else if (message.type === 'updateConfig') {
        (window as any).partcadConfig = message.config;
        // A setting of the look may be what changed: every pane looks again.
        window.dispatchEvent(new Event(LOOK_CHANGED));
        if (!message.config?.viewer?.performanceDebug) {
            // Clear diagnostic state when disabled
            delete (window as any).pcNodeTriangleCounts;
            const statsDisplay = (window as any).pcViewerStats?.statsDisplay;
            if (statsDisplay) {
                statsDisplay.remove();
                (window as any).pcViewerStats.statsDisplay = null;
            }
        }
    }
});

window.addEventListener('keydown', (event: KeyboardEvent) => {
    // The instructions are pages to flip through, and the arrow keys are how a
    // reader flips them. Only while that tab is the one on screen: the same keys
    // orbit the camera on the 3D one.
    if (
        tabs.current === 'manufacturing' &&
        manufacturingTabs.current === 'assembly' &&
        assemblyView.handleKey(event.key)
    ) {
        event.preventDefault();
    }
});

setAllTabs(undefined);
ready();
