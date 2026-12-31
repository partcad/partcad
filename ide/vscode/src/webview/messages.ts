//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The 'postMessage' contract between the Digital Thread panel (the extension
// host, 'src/viewer/PartcadViewer.ts') and the renderer that runs inside it.
//
// Geometry is only half of what the panel shows. The other tabs - the bill of
// materials, the assembly instructions, where to buy the parts - are answered by
// the PartCAD daemon, which only the extension host can reach: the webview's CSP
// forbids every network request, and the daemon is behind a JSON-RPC connection
// anyway. So the renderer asks ('fetchTab') and the host answers ('tabData').
//

import type { BannerSnapshot, LogMessage } from './banners';
import type { GridPlanes } from './grid';
import type { LookSettings } from './look';
import type { SpaceMouseSettings } from './spacemouse';

/**
 * The tabs the panel can show.
 *
 * Two levels of them. The panel's own strip is five groups, always the same
 * five: 'design', the object itself; 'analysis', what analysing it says;
 * 'manufacturing', what making it takes; 'qualification', whether it is what it
 * claims to be and does what it is supposed to; and 'operations', what has
 * become of it since: 'revisions', its history and what is not committed yet,
 * 'dependencies', what it uses, 'usedby', what uses it, and 'impact', what a
 * change to it reaches. Each group is a strip of its own:
 * the object as '3d' (first, always), '2d', 'draft' and 'cmf' (what each of
 * its items is in: colour, material, finish); a tab per discipline of analysis -
 * 'analysis-fea', 'analysis-cfd', 'analysis-multibody', 'analysis-warpage' - of
 * which FEA and CFD hold a strip of studies ('STUDY_TABS'); 'bvb' (Build vs Buy), 'build',
 * 'supply' (labelled Buy),
 * 'bom' and 'assembly'; and a tab per subtype of qualification - 'basic' and
 * 'topology', what 'pc qual test' says of it test by test, 'qualification-multibody', and
 * 'other', the tests plugins supply - before 'emulation' (Process Emulation),
 * which has nothing in it yet and is shown disabled.
 *
 * An id is one namespace over every strip, so one that says more than its own
 * name says it all: the group, the tab and, on a strip of studies, the study
 * ('analysis-fea-static') - which is also its flag of 'pc ide view'.
 *
 * In front of the five, for every object of a kind that can declare
 * requirements, whether it declares any yet or not: 'requirements', a tab of
 * its own with no strip under it ('requirementsOffered' in 'viewer.ts').
 *
 * And for a package, after 'requirements': 'contents', the document 'pc design render'
 * writes of it (its README), again a tab of its own -- and the one a package
 * opens on.
 *
 * A colour, a material or a finish opened from the explorer is not an object
 * with a shape, and has none of that: Design alone, opened and not shown, with
 * 'cmf' the one tab in it (see 'isDeclaration'). Fewer of the groups apply to
 * the other kinds too (see 'tabsFor' in 'viewer.ts'): an interface is Design -
 * its 3D view alone - and Operations; a sketch is Requirements, Design - '2d'
 * and 'draft' - and Operations; and a package is Requirements, Contents and
 * Operations.
 */
export type TabId =
    | 'requirements'
    | 'contents'
    | 'design'
    | 'analysis'
    | 'manufacturing'
    | 'qualification'
    | 'operations'
    | '3d'
    | '2d'
    | 'draft'
    | 'cmf'
    | 'cam'
    | 'bvb'
    | 'build'
    | 'bom'
    | 'supply'
    | 'assembly'
    | 'analysis-fea'
    | 'analysis-fea-static'
    | 'analysis-fea-dynamic'
    | 'analysis-fea-thermal'
    | 'analysis-cfd'
    | 'analysis-cfd-internal'
    | 'analysis-cfd-external'
    | 'analysis-multibody'
    | 'analysis-warpage'
    | 'qualification-multibody'
    | 'emulation'
    | 'basic'
    | 'topology'
    | 'other'
    | 'revisions'
    | 'dependencies'
    | 'usedby'
    | 'impact';

/**
 * The Qualification tabs drawn from 'qual.report', each the tests of one subtype
 * of qualification, and that subtype as 'pc qual test' and the daemon name it.
 * The Multibody tab ('qualification-multibody') is the 'sim' subtype, and has a list and a page of its own.
 */
export const QUAL_TEST_TABS: Partial<Record<TabId, string>> = {
    basic: 'basic',
    topology: 'topology',
    other: 'other',
};

/** Whether a tab is one of 'QUAL_TEST_TABS'. */
export function isQualTestTab(tab: TabId | string): boolean {
    return Object.prototype.hasOwnProperty.call(QUAL_TEST_TABS, tab);
}

/**
 * An engineering analysis: the name 'pc cae <analysis>' takes, a part declares
 * a section of ('fea:', 'dynamic:', 'thermal:', 'cfd:', 'multibody:', 'warpage:')
 * and 'cae.analyze' is asked with, which the host passes on as it is - but for
 * 'multibody', whose runs are asked for as the Qualification tab's are (see 'RUN_TABS').
 */
export type AnalysisId = 'fea' | 'dynamic' | 'thermal' | 'cfd' | 'multibody' | 'warpage';

/**
 * Every analysis, in the order the Analysis tabs list them: structural first,
 * static, dynamic, then heat transfer, then flow, then what the object does in a
 * world, then what printing the part does to it.
 */
export const ANALYSES: AnalysisId[] = ['fea', 'dynamic', 'thermal', 'cfd', 'multibody', 'warpage'];

/** Whether a name is one of 'ANALYSES'. */
export function isAnalysis(name: string | null | undefined): name is AnalysisId {
    return (ANALYSES as string[]).includes(name ?? '');
}

/**
 * The Analysis group's tabs that hold a strip of their own, and the studies on
 * it, in order: FEA, whose three analyse the part's solid, and CFD, whose two
 * analyse a fluid, through the object or around it. Opened by its own name, such
 * a tab opens on the first of them that the object declares scenarios of.
 * 'VIEWER_STUDIES' in 'src/partcad_ide_client/protocol.py' is the other copy.
 */
export const STUDY_TABS = {
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-fea': ['analysis-fea-static', 'analysis-fea-dynamic', 'analysis-fea-thermal'],
    // eslint-disable-next-line @typescript-eslint/naming-convention
    'analysis-cfd': ['analysis-cfd-internal', 'analysis-cfd-external'],
} as const;

/** A tab that holds a strip of studies. */
export type DisciplineTabId = keyof typeof STUDY_TABS;

/** One study of a discipline. */
export type StudyTabId = (typeof STUDY_TABS)[DisciplineTabId][number];

/** The tabs of 'STUDY_TABS', in the order the Analysis strip shows them. */
export const DISCIPLINE_TABS = Object.keys(STUDY_TABS) as DisciplineTabId[];

/**
 * The Analysis tabs that list scenarios, or what is asked in place of them: each
 * study, and the two disciplines that are one question - Multibody, which runs
 * the object in a world (see 'simulation.ts'), and Warpage, which analyses the
 * printing of the part and has no scenarios (see 'warpage.ts').
 */
export type AnalysisTabId = StudyTabId | 'analysis-multibody' | 'analysis-warpage';

/** The Analysis tabs whose scenarios a solver answers with a result drawn on the object: every one but Multibody. */
export type SolvedTabId = Exclude<AnalysisTabId, 'analysis-multibody'>;

/** The analysis whose scenarios each Analysis tab lists. The two of CFD list the same one's: see 'STUDY_DOMAINS'. */
/* eslint-disable @typescript-eslint/naming-convention */
export const ANALYSIS_ON: Record<AnalysisTabId, AnalysisId> = {
    'analysis-fea-static': 'fea',
    'analysis-fea-dynamic': 'dynamic',
    'analysis-fea-thermal': 'thermal',
    'analysis-cfd-internal': 'cfd',
    'analysis-cfd-external': 'cfd',
    'analysis-multibody': 'multibody',
    'analysis-warpage': 'warpage',
};

/**
 * Where the fluid is ('domain:') in the scenarios a study lists, for the two that
 * list the same analysis's: through the object or in a cavity of it, and around it.
 */
export const STUDY_DOMAINS: Partial<Record<AnalysisTabId, string[]>> = {
    'analysis-cfd-internal': ['self', 'inside'],
    'analysis-cfd-external': ['around'],
};
/* eslint-enable @typescript-eslint/naming-convention */

/**
 * What each analysis is asked of. A structural question is a part's: a load on
 * an assembly as a whole says nothing about which of its members bears it. A
 * fluid meets an assembly as one body, so a flow is asked of either; and a world
 * is switched on around anything that is placed in one.
 *
 * With 'ANALYSES', 'STUDY_TABS', 'ANALYSIS_ON' and 'STUDY_DOMAINS', this panel's
 * copy of 'partcad_utils.cae_kinds', which it cannot import: a test reads both
 * ('tests/partcad_utils/test_cae_kinds.py').
 */
export const ANALYSIS_SUBJECTS: Record<AnalysisId, string[]> = {
    fea: ['part'],
    dynamic: ['part'],
    thermal: ['part'],
    cfd: ['part', 'assembly'],
    multibody: ['part', 'assembly', 'scene'],
    warpage: ['part'],
};

/** Every Analysis tab that lists scenarios, in the order the strips show them. */
export const ANALYSIS_LEAVES = Object.keys(ANALYSIS_ON) as AnalysisTabId[];

/**
 * The Analysis tab that lists a scenario of an analysis, by where its fluid is.
 * One whose 'domain:' is none there is - or is not said, by an older PartCAD,
 * which knew no flow but through a solid - is on the first: its run says what is
 * wrong with it. 'cae_kinds.study_of' is the same rule.
 */
export function analysisTabOf(analysis: AnalysisId, domain?: string | null): AnalysisTabId {
    const listing = ANALYSIS_LEAVES.filter((tab) => ANALYSIS_ON[tab] === analysis);
    return listing.find((tab) => STUDY_DOMAINS[tab]?.includes(domain ?? '')) ?? listing[0];
}

/**
 * What a 'fetchTab' asks to fill in, a 'tabData' answers and a 'cancelTab'
 * takes back: a tab - or, for a run of one scenario, the analysis it is of,
 * which is what the host asks 'cae.analyze' for and is no tab's id.
 */
export type FetchedId = TabId | AnalysisId | HeaderId;

/**
 * What the object header asks the host about the object on screen, each as a
 * 'fetchTab' of its own, under an id that is no tab's -- so each is answered by
 * token, dropped when another object is shown and cancelled like a tab's:
 *
 * * 'header': what the object is, as its declaration says it ('describe.object'),
 *   with the types it can be converted into ('ObjectDescription');
 * * 'parameters': what it declares, and what it is built with ('params.object');
 * * 'details': what 'pc info' says of it as it is shown ('info.object' with 'data');
 * * 'description': 'header' again with the images as bytes, for the Requirements tab.
 */
export type HeaderId = 'header' | 'parameters' | 'details' | 'description';

export const HEADER_IDS: readonly HeaderId[] = ['header', 'parameters', 'details', 'description'];

/** Whether what a 'fetchTab' names is one of the header's questions rather than a tab. */
export function isHeaderId(id: string): id is HeaderId {
    return (HEADER_IDS as readonly string[]).includes(id);
}

/** One image an object declares, as 'describe.object' hands it out. */
export interface ObjectImage {
    /** As it is declared: a file relative to the package, or an address. */
    path: string;
    /** The file as base64, and what it is: only where it was asked for and is a picture small enough to draw. */
    content?: string;
    mime?: string;
    /** For an image that is an address. */
    url?: string;
    /** Why there is no 'content': it is not there, is no picture, or is too large. */
    error?: string;
}

/**
 * What 'describe.object' answers: what the object on screen is, as its
 * declaration says it. The same whether it was opened from the Explorer or by
 * name, which is why the header asks the daemon rather than being handed it.
 */
export interface ObjectDescription {
    /** '<package>:<name>' of the declaration; a package's own name. */
    object: string;
    kind: string;
    name: string;
    /** The package it is declared in; of a package, the one above it, null for the root. */
    package: string | null;
    type: string | null;
    /** The declaration as its package's listing describes it, with 'item_path', the file it is made from. */
    config: Record<string, unknown>;
    /** The 'partcad.yaml' that declares it. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    declared_in: string | null;
    desc: string | null;
    /** Null for a kind whose declaration has no 'images:'. */
    images: ObjectImage[] | null;
    /** Null where the description and the images can be changed here, and otherwise why not. */
    editable: string | null;
    /**
     * Added by the host: the types the object can be converted into, its own
     * among them, or why it cannot be converted here ('conversions.ts').
     * Absent for a kind that is not converted.
     */
    typeChange?: { options: string[] } | { reason: string };
}

/** What 'params.object' answers: what the object declares, and the values the one named is built with. */
export interface ObjectParameters {
    object: string;
    kind: string;
    parameters: import('../common/objectParams').ParameterDeclaration[];
    /** Absent from a daemon older than the field. */
    applied?: Record<string, unknown>;
}

/** What 'info.object' answers with 'data': the lines 'pc info' prints, and the command that prints them. */
export interface ObjectInfo {
    text: string;
    command: string;
    errors: string[];
}

/** The Design tab's own tabs. */
export const DESIGN_TABS: TabId[] = ['3d', '2d', 'draft', 'cmf', 'cam'];

/**
 * The kinds of CMF declaration the explorer lists beside the objects: a
 * package's 'colors:', 'materials:' and 'finishes:', in the order CMF names
 * them (see docs/design/cmf.md).
 */
export const DECLARATION_KINDS = ['color', 'material', 'finish'];

/**
 * Whether what is shown is a CMF declaration rather than an object.
 *
 * A colour has no shape to turn, no drawing, nothing to analyse, make or test,
 * so the panel shows it as an interface is shown in the design: the Design
 * group alone, opened and not shown, and in it the CMF tab alone - one tab,
 * which is no choice, so neither strip is drawn and the pane is the panel.
 */
export function isDeclaration(kind: string | null | undefined): boolean {
    return DECLARATION_KINDS.includes(kind ?? '');
}

/**
 * The kinds of thing that declare requirements, and so have a Requirements tab.
 * 'requirements.REQUIRING_KINDS' is PartCAD's list, and a Python test holds
 * this one to it.
 */
export const REQUIRED_KINDS = ['part', 'assembly', 'scene', 'sketch', 'software', 'package'];

/**
 * The panel's own strip for a kind of thing, in the order it is shown: the
 * groups, with Requirements in front for a kind that declares any and Contents
 * in a package's.
 *
 * A colour, a material or a finish is Design alone. An interface is ports
 * rather than a shape: its 3D view, and what became of it. A sketch is flat: it
 * is drawn, and made and tested as part of whatever extrudes it. Software is a
 * file the package ships, and no shape: what it is required to be, and what
 * became of it. A package has no shape either: what it requires, what it holds
 * and its history.
 */
export function panelGroups(kind: string | null | undefined): TabId[] {
    if (isDeclaration(kind)) {
        return ['design'];
    }
    const required: TabId[] = REQUIRED_KINDS.includes(kind ?? '') ? ['requirements'] : [];
    switch (kind) {
        case 'interface':
            return ['design', 'operations'];
        case 'sketch':
            return [...required, 'design', 'operations'];
        case 'software':
            return [...required, 'operations'];
        case 'package':
            return [...required, 'contents', 'operations'];
        default:
            return [...required, 'design', 'analysis', 'manufacturing', 'qualification', 'operations'];
    }
}

/**
 * Whether a group is 'secondary' on a kind's strip: there, and not what a show
 * opens on. Requirements is, for everything with a design to open on - and is
 * not for software, which has none and opens on what it is required to be
 * unless Operations is the tab last opened.
 */
export function isSecondaryGroup(kind: string | null | undefined, group: TabId): boolean {
    return group === 'requirements' && kind !== 'software';
}

/** The kinds of object the CMF tab lists the items of: what is made in a colour, a material and a finish. */
export const CMF_KINDS = ['part', 'assembly', 'scene'];

/**
 * Every group of the panel's strip that holds tabs of its own, and those tabs in
 * the order they are shown.
 *
 * What a show's 'tab' may name ('pc ide view --design-2d' and its siblings), and
 * which group has to be opened for it. 'VIEWER_TABS' in
 * 'src/partcad_ide_client/protocol.py' is the other copy, and a test there holds
 * the two to each other.
 */
export const TAB_GROUPS: Partial<Record<TabId, TabId[]>> = {
    design: DESIGN_TABS,
    analysis: ['analysis-fea', 'analysis-cfd', 'analysis-multibody', 'analysis-warpage'],
    manufacturing: ['bvb', 'build', 'supply', 'bom', 'assembly'],
    // Not 'emulation' (Process Emulation) yet: it holds nothing and is always
    // disabled, so a request for it could never be met.
    qualification: ['basic', 'topology', 'qualification-multibody', 'other'],
    operations: ['revisions', 'dependencies', 'usedby', 'impact'],
};

/**
 * The way to a tab: the group, the tab on its strip and, where that holds a strip
 * of studies, the study - each opened by the one before it. Undefined for a name
 * that is no tab of 'TAB_GROUPS' or 'STUDY_TABS'.
 */
export function pathTo(tab: string | null | undefined): TabId[] | undefined {
    for (const [group, tabs] of Object.entries(TAB_GROUPS)) {
        for (const each of tabs ?? []) {
            if (each === tab) {
                return [group as TabId, each];
            }
            const studies: readonly string[] = STUDY_TABS[each as DisciplineTabId] ?? [];
            if (studies.includes(tab ?? '')) {
                return [group as TabId, each, tab as TabId];
            }
        }
    }
    return undefined;
}

/**
 * The two tabs that list an object's multibody scenarios and run them: Analysis >
 * Multibody, which plays what happened, and Qualification > Multibody, which says
 * what each criterion came to.
 * Both ask the host for the same runs ('qual.simulate'), which the daemon answers
 * from one cache.
 */
export const RUN_TABS = ['analysis-multibody', 'qualification-multibody'] as const;

export type RunTabId = (typeof RUN_TABS)[number];

export function isRunTab(tab: string | null | undefined): tab is RunTabId {
    return (RUN_TABS as readonly string[]).includes(tab ?? '');
}

/** The two tabs that show the object rendered to a file, and save it. */
export const RENDER_TABS: TabId[] = ['2d', 'draft'];

export function isRenderTab(tab: TabId): boolean {
    return RENDER_TABS.includes(tab);
}

/**
 * The engines "Simulated by" offers, as '<package>:<name>': the ones registered at
 * '//pub/feature/simulate', the user configuration's default first. The one a
 * scenario names as its 'implementation:' is the one selected; see 'simulation.ts'.
 */
export const SIMULATION_PLUGINS = [
    '//pub/feature/simulate/mujoco:mujoco',
    '//pub/feature/simulate/gazebo:gazebo',
    '//pub/feature/simulate/isaac:isaac',
    '//pub/feature/simulate/physx:physx',
    '//pub/feature/simulate/pybullet:pybullet',
    '//pub/feature/simulate/webots:webots',
];

/**
 * The solvers each analysis offers, as '<package>:<file type>': the ones
 * registered at '//pub/feature/cae' that implement that analysis, the user
 * configuration's default first ('caeFeaImplementation' and the rest). The one
 * a scenario runs with unasked -- its own 'implementation:', or that default --
 * is the one selected; see 'analysis.ts'. For 'multibody', the engines.
 */
export const CAE_IMPLEMENTATIONS: Record<AnalysisId, string[]> = {
    fea: [
        '//pub/feature/cae/calculix:fea',
        '//pub/feature/cae/code_aster:fea',
        '//pub/feature/cae/elmer:fea',
        '//pub/feature/cae/moose:fea',
    ],
    dynamic: [
        '//pub/feature/cae/elmer:dynamic',
        '//pub/feature/cae/code_aster:dynamic',
        '//pub/feature/cae/moose:dynamic',
    ],
    thermal: [
        '//pub/feature/cae/elmer:thermal',
        '//pub/feature/cae/code_aster:thermal',
        '//pub/feature/cae/moose:thermal',
    ],
    cfd: [
        '//pub/feature/cae/openfoam:cfd',
        '//pub/feature/cae/calculix:cfd',
        '//pub/feature/cae/code_saturne:cfd',
        '//pub/feature/cae/elmer:cfd',
        '//pub/feature/cae/moose:cfd',
    ],
    multibody: SIMULATION_PLUGINS,
    warpage: ['//pub/feature/cae/dawn:warpage'],
};

/**
 * The remesh plugins "Remeshed with" offers, as their full names,
 * '<package>:<part type>': the ones registered at '//pub/feature/remesh', the
 * first selected for a scenario that names none of its own ('remesh:'). A
 * remesh plugin is a part type that reads a file; an analysis meshes the part
 * as it remakes it (see 'partcad.cae_remesh', whose 'REMESH_PLUGINS' a test
 * holds this to).
 */
export const REMESH_PLUGINS = ['//pub/feature/remesh/quadwild-bimdf:quadmesh'];

/** The Analysis group's tabs, in the order its strip shows them: a discipline each. */
export const ANALYSIS_TABS = TAB_GROUPS.analysis as (DisciplineTabId | 'analysis-multibody' | 'analysis-warpage')[];

/** Those of 'ANALYSIS_LEAVES' that draw a solver's result: each has an analysis pane ('analysis.ts', 'warpage.ts'). */
export const SOLVED_TABS = ANALYSIS_LEAVES.filter((tab): tab is SolvedTabId => tab !== 'analysis-multibody');

/** What each Analysis tab, and each study, is called on its strip. */
/* eslint-disable @typescript-eslint/naming-convention */
export const ANALYSIS_TAB_LABELS: Record<DisciplineTabId | AnalysisTabId, string> = {
    'analysis-fea': 'FEA',
    'analysis-fea-static': 'Static',
    'analysis-fea-dynamic': 'Dynamic',
    'analysis-fea-thermal': 'Thermal',
    'analysis-cfd': 'CFD',
    'analysis-cfd-internal': 'Internal',
    'analysis-cfd-external': 'External',
    'analysis-multibody': 'Multibody',
    'analysis-warpage': 'Warpage',
};

/**
 * What each study is called on its own, away from the strip it is on: "Static
 * FEA", "External CFD". A requirement's banner and a tab that has nothing to list
 * say it, and the pane's tooltips and the result picture's alt text do.
 *
 * Not derived from the analysis's id. The id is a command's word - 'pc cae fea'
 * runs a linear static analysis, and "FEA" is what all three on the FEA tab are -
 * so it stays where a person would type it ('pc cae <id> --implementation') and
 * this is what is shown.
 */
export const STUDY_TITLES: Record<AnalysisTabId, string> = {
    'analysis-fea-static': 'Static FEA',
    'analysis-fea-dynamic': 'Dynamic FEA',
    'analysis-fea-thermal': 'Thermal FEA',
    'analysis-cfd-internal': 'Internal CFD',
    'analysis-cfd-external': 'External CFD',
    'analysis-multibody': 'Multibody',
    'analysis-warpage': 'Warpage',
};
/* eslint-enable @typescript-eslint/naming-convention */

/**
 * What an analysis is called on its own: its study's title - or, for a flow of
 * which nobody says where the fluid is, the discipline's.
 */
export function analysisName(analysis: AnalysisId, domain?: string | null): string {
    return analysis === 'cfd' && !domain
        ? ANALYSIS_TAB_LABELS['analysis-cfd']
        : STUDY_TITLES[analysisTabOf(analysis, domain)];
}

/** Whether a tab is one of 'SOLVED_TABS': one with an analysis pane. */
export function isSolvedTab(tab: FetchedId): tab is SolvedTabId {
    return (SOLVED_TABS as string[]).includes(tab);
}

/** Whether a tab holds a strip of studies. */
export function isDisciplineTab(tab: FetchedId): tab is DisciplineTabId {
    return (DISCIPLINE_TABS as string[]).includes(tab);
}

/**
 * What a show's 'tab' can select a scenario on, by its 'scenario': every tab that
 * lists an object's scenarios, and FEA and CFD, whose studies do - the first of
 * them that has one of that name. Not Warpage, which has none. 'SCENARIO_TABS' in
 * 'src/partcad_ide_client/protocol.py' is the other copy.
 */
export const SCENARIO_TABS: TabId[] = [
    ...DISCIPLINE_TABS.flatMap((tab): TabId[] => [tab, ...STUDY_TABS[tab]]),
    ...RUN_TABS,
];

/** A packed rigid placement: [[tx, ty, tz], [ax, ay, az], angleInDegrees]. */
export type Placement = [[number, number, number], [number, number, number], number];

/** One port a node declares: a coordinate frame, and what it is part of. */
export interface ShowPort {
    name?: string | null;
    /** Where it is, in the frame of the object that declares it. */
    location: Placement;
    /** The interface instance it belongs to, or absent when it belongs to none. */
    interface?: string | null;
    instance?: string | null;
    /** The sketch it is drawn with, as '<package>:<name>', where it has one. */
    sketch?: string | null;
}

/** One interface instance a node implements, and the ports it is made of. */
export interface ShowInterface {
    name?: string | null;
    instance?: string | null;
    ports?: string[];
}

/**
 * One node of the object being shown, as the host hands it over.
 *
 * Every subject is a tree of these and nothing else - a part or a sketch is one
 * node deep, an assembly is a node per thing it holds, an interface is a node per
 * port - so nothing in this renderer asks which kind it is looking at. PartCAD
 * builds the tree (it is the hierarchy it instantiates an assembly as, with glTF
 * at the nodes instead of BREP); 'src/viewer/protocol.ts' carries it, and
 * 'src/partcad_ide_client/protocol.py' is the normative description.
 *
 * Placements are not baked in: 'gltf' is this node's own geometry in its own
 * coordinate system and 'location' is where the node sits inside its parent, so
 * the locations are composed down the tree as it is drawn. A port's location is
 * in the same frame and moves with the node holding it.
 */
export interface ShowNode {
    /**
     * The object this node holds: '<package>:<object>'. An assembly that places
     * the same bolt a hundred times sends one name on a hundred nodes.
     */
    name?: string | null;
    /**
     * The link: what the node holding this one addresses it by, which is what
     * tells those hundred nodes apart.
     *
     * The 'name:' of the ASSY link that placed it, or - for a child nothing
     * named - its position in its parent, one-based ('link#2'). Never a
     * fallback to the object's own name, which is what makes it usable as a
     * name a request carries back: a 'connect:', a 'map:', 'pc filter' and the
     * mask this panel composes ('Tree.filter()') all name a link this way.
     * See 'Assembly.link_name' and 'partcad_utils.assy_filter'.
     */
    label?: string | null;
    location?: Placement | null;
    /**
     * Which entry of the root's 'geometry' table is this node's geometry.
     *
     * A reference rather than a copy, because one shape can be in the tree many
     * times over: an assembly places the same bolt a hundred times and a hundred
     * nodes then name one entry. What differs between them is 'location', which
     * was never part of the geometry.
     */
    gltfRef?: string;
    /**
     * This node's geometry outright: the binary glTF, or - from a hand-written
     * message, a test - base64 of it.
     *
     * What 'gltfRef' resolves to, and what a node carries when nothing built a
     * table. A node has one or the other.
     */
    gltf?: ArrayBuffer | string;
    /** How many bytes that is, for the loading readout. */
    size?: number;
    ports?: ShowPort[];
    interfaces?: ShowInterface[];
    /** What is inside this node, or absent for a leaf. */
    assembly?: ShowNode[];
    /**
     * On the root node: the sketches the ports anywhere in the tree are drawn
     * with, keyed by the reference those ports name in their own 'sketch'.
     *
     * A port is a coordinate frame, drawn as a triad, and most ports are also
     * drawn *with* something - the circle of a hole, the profile of a rail. One
     * entry per sketch however many ports point at it, so each is parsed once and
     * drawn as an instance of itself per port.
     */
    sketches?: Record<string, ShowNode>;
    /**
     * On the root node: every distinct piece of geometry in the tree, keyed by a
     * digest of the exact shape it was tessellated from.
     *
     * One entry however many nodes name it, so it is parsed and uploaded to the GPU
     * once and drawn as an instance of itself per node - the same arrangement the
     * port sketches above have always had, applied to the model itself. The
     * digests are opaque: nothing here computes or checks one, it only looks them
     * up - in this table, and in what earlier shows left parsed
     * ('geometryCache.ts'), which is where an entry that comes without its buffer
     * is.
     */
    geometry?: Record<string, ShowGeometry>;
    /**
     * What was learnt about this node's shape as it was built, where anything was.
     *
     * PartCAD's own metadata, passed through untouched (see 'KEY_METADATA' in
     * 'partcad/shape_envelope.py'). The viewer reads one section of it - the
     * per-element 'annotations', which it pins to the elements as callouts (see
     * 'callouts.ts') - and nothing else.
     */
    metadata?: ShowMetadata;
    /**
     * What this node's shape reports about itself, where it reports anything.
     *
     * PartCAD's 'properties:' section, passed through untouched (see
     * 'KEY_PROPERTIES' in 'partcad/shape_envelope.py'): what it is made of, its
     * colour, its physics. The viewer reads 'color' - "#RRGGBB" or "#RRGGBBAA" -
     * and draws the node, and everything under it that states no colour of its
     * own, in it; and 'oneSided', which draws the node from the front of its
     * faces only (see 'appearance.ts'); nothing else.
     */
    properties?: ShowProperties | null;
}

/** The part of a node's properties the viewer reads. */
export interface ShowProperties {
    /** "#RRGGBB", or "#RRGGBBAA" for a shape that is see-through. */
    color?: string | null;
    /** The name of the material it is made of. Not read by the viewer: a material states no colour. */
    material?: string | null;
    /** Drawn from the front of its faces only, and see-through from behind: what a wall reports. */
    oneSided?: boolean | null;
    [property: string]: unknown;
}

/** The part of a node's metadata the viewer reads. */
export interface ShowMetadata {
    /** What the source said about the shape's individual elements, one record each. */
    annotations?: ShowAnnotation[];
    [section: string]: unknown;
}

/**
 * One element's record.
 *
 * The producing wrapper's own vocabulary; 'points' and 'metadata' are the two
 * fields the viewer relies on, and 'layer' the one it uses as a heading.
 */
export interface ShowAnnotation {
    /** Where the element is, in the node's own frame, in millimetres. */
    points?: number[][];
    /** What was said about it, as key/value pairs. */
    metadata?: Record<string, unknown> | null;
    layer?: string | null;
    [field: string]: unknown;
}

/**
 * One entry of that table: the geometry, and how many bytes it is.
 *
 * 'gltf' is the binary glTF, or absent for geometry the host knows this renderer
 * holds parsed already, from an earlier show; base64 of it only in a hand-written
 * message or a test.
 */
export interface ShowGeometry {
    gltf?: ArrayBuffer | string;
    size: number;
}

export interface ShowMessage {
    type: 'show';
    name: string | null;
    kind: string | null;
    /**
     * The package the object belongs to, or null when the 'partcad' that sent it
     * did not say. Every tab but the 3D one asks the daemon about
     * '<package>:<name>', so without it those tabs are not offered at all.
     */
    package: string | null;
    keepCamera: boolean;
    /**
     * The tab to open on, one of those in 'TAB_GROUPS' or 'STUDY_TABS', or
     * null to stay on the one that is open. What 'pc ide view --analysis-fea'
     * asks for - and '--analysis-fea-dynamic', that tab on its Dynamic study; a
     * tab that does not apply to this object is not opened.
     */
    tab?: TabId | null;
    /**
     * With a 'tab' that lists scenarios - the Multibody tab, and each analysis
     * tab - which of them to select, by the name the object declares it under:
     * what 'pc ide view --analysis-fea --scenario loaded' asks for. Null selects
     * the first, as opening the tab by hand does, and so does a name the object
     * does not declare. See 'SCENARIO_TABS'.
     */
    scenario?: string | null;
    /**
     * What the object was cut to before it was drawn - a box in millimetres in
     * the frame of its root, naming only the axes that cut ('section.ts') - or
     * null for the whole object. Absent from a 'partcad' that cannot cut, which
     * is how the view panel knows not to offer its section sliders. A cut is
     * asked for by asking the daemon to show the object again with one
     * ('ShowSectionMessage'), and this is how the panel learns what is on screen.
     */
    section?: ViewSection | null;
    /**
     * What of a cut object is drawn whole because PartCAD could not cut it, a
     * sentence for each ('uncutNote' says it); absent when everything was cut.
     */
    uncut?: string[];
    /**
     * Whether the object was drawn with the 3D view's "Extra details" box ticked:
     * as it is, finely, rather than each part in it drawn as its visual
     * ('partcad.cam_view.representation'). A PartCAD that knows the box says it
     * on every show, so the first show of an object says what the box starts out
     * as for it - ticked for a part or a sketch. Absent from an older one, which
     * always drew visuals; the box is then offered disabled.
     */
    extraDetails?: boolean;
    /** Whether the object is an assembly drawn exploded, whose items are apart already ('exploded: true'). */
    exploded?: boolean;
    /**
     * The values the object was built with, by parameter - every one it
     * declares, not only those that differ from their defaults ('KEY_PARAMS' in
     * 'partcad_ide_client.protocol'). What the header's chips say and the
     * Parameters drawer starts from. Absent from a PartCAD older than the key,
     * and for an object that declares none: the daemon is asked instead.
     */
    params?: Record<string, unknown> | null;
    /**
     * Present when what is drawn is what a part's machine makes rather than the
     * part - the CAM tab's drawing - as the request that asked for it said it.
     */
    cam?: CamRequest | null;
    /**
     * How the object says it is seen - a scene's 'background:' and 'lighting:',
     * each only where it states it - or absent for an object that says nothing
     * about it. Read by 'sceneLookOf' and laid over the user's settings and
     * PartCAD's defaults ('look.ts').
     */
    look?: unknown;
    /**
     * What PartCAD's configuration says of how everything is seen - its 'look'
     * section, without lights - or absent when it says nothing. Read by
     * 'sceneLookOf' and laid under the user's settings ('look.ts').
     */
    configuredLook?: unknown;
    /** The object itself, as the root node of its tree, or null when it is empty. */
    object: ShowNode | null;
    /**
     * Geometry this renderer holds from earlier shows and is to let go of, by
     * digest: the host decides what is kept, so that it knows what it need not
     * send (see 'geometryCache.ts'). Never any this show names.
     */
    evict?: string[];
    /** Configuration for the viewer, sent from the extension. */
    config?: {
        viewer?: {
            performanceDebug?: boolean;
            /** The 'partcad.viewer.*' settings of the 3D view's look. */
            look?: LookSettings;
        };
    };
}

export interface ClearMessage {
    type: 'clear';
}

/**
 * The answer to one 'fetchTab'.
 *
 * 'token' is the 'fetchTab' this answers, echoed back untouched. A daemon round
 * trip outlives a change of selection easily - a bill of materials walks the
 * whole assembly tree, a supply quote goes out to the network - so an answer
 * that arrives after the panel moved on has to be dropped rather than painted
 * over what is now on screen. An analysis outlives one by a great deal more (a
 * solver runs for as long as it runs) and can be asked twice over for one
 * object, which is why the token counts requests and not objects.
 */
export interface TabDataMessage {
    type: 'tabData';
    tab: FetchedId;
    token: number;
    data?: unknown;
    error?: string;
    /**
     * The request was taken back before it was answered - a newer one of the
     * same run took its place, or the panel moved on - and nothing of it will
     * come: what was waiting for it is told so, and can ask again (review D2).
     */
    cancelled?: true;
}

/**
 * How the SpaceMouse is to behave in this panel, sent on boot and whenever it changes.
 *
 * 'settings' is the user's 'partcad.spaceMouse.*'. 'active' is whether the panel
 * is visible in the focused window: spacenavd tells every client about every
 * push, so a panel that is not where the user is must not act on it. 'spacenavd'
 * is whether the host is reading spacenavd, which then speaks for the device and
 * the Gamepad API is left alone. 'spacenavdDevice' is the device spacenavd
 * says it serves, which is what says which of its buttons is "Fit"; null when
 * it has not said. See 'spacemouse.ts'.
 */
export interface SpaceMouseStateMessage {
    type: 'spaceMouseState';
    settings: SpaceMouseSettings;
    active: boolean;
    spacenavd: boolean;
    spacenavdDevice: number | null;
}

/**
 * One event from spacenavd, forwarded as it came: six axis values in spacenavd's
 * own frame and scale, or a button. The conversion is the renderer's
 * ('fromSpacenav'), so that every convention about the device is in one file.
 */
export interface SpaceMouseEventMessage {
    type: 'spaceMouseEvent';
    motion?: number[];
    button?: number;
    pressed?: boolean;
}

/** Updated viewer configuration when settings change. */
export interface UpdateConfigMessage {
    type: 'updateConfig';
    config: {
        viewer: {
            performanceDebug: boolean;
            look?: LookSettings;
        };
    };
}

/**
 * A view panel's boxes: a Grid box per plane and the Axes box, then Animate,
 * Auto-fit, the Opacity slider (0 to 1) and an analysis result's "Conditions and
 * findings on the model" where the panel has them.
 */
export interface PanelChoice {
    planes: GridPlanes;
    axes: boolean;
    animate?: boolean;
    autoFit?: boolean;
    opacity?: number;
    marks?: boolean;
}

/**
 * Host to renderer, each time it says 'ready': every panel's boxes as the user last
 * left them, kept by the host ('viewer/panelChoices.ts'). A tab
 * with none kept is not named.
 */
export interface PanelChoicesMessage {
    type: 'panelChoices';
    choices: Partial<Record<string, PanelChoice>>;
}

/** Renderer to host: one of a panel's boxes changed; kept for the next Digital Thread. */
export interface SavePanelChoiceMessage {
    type: 'savePanelChoice';
    tab: string;
    choice: PanelChoice;
}

/** The answer to one 'fetchDetails': what the Build vs Buy table shows of each line beside its name. */
export interface DetailsMessage {
    type: 'details';
    token: number;
    items?: ItemDetails[];
    error?: string;
}

/** Host to renderer: what is on screen, for `pc ide state`; answered with a 'StateReplyMessage'. */
export interface StateRequestMessage {
    type: 'state';
    token: number;
}

/** Renderer to host: the panel's state, and the sub-tab on screen as a PNG. */
export interface StateReplyMessage {
    type: 'state';
    token: number;
    state: Record<string, unknown>;
    /** Base64, without a 'data:' prefix; absent with 'screenshotError' saying why. */
    screenshot?: string;
    screenshotError?: string;
}

/**
 * Host to renderer: the show asked for with 'ShowSectionMessage' has been asked
 * of the daemon and answered - the cut object is already on its way over the
 * viewer protocol by then - or could not be, and 'error' is why.
 */
export interface SectionShownMessage {
    type: 'sectionShown';
    token: number;
    error?: string;
    /** For the CAM tab's drawing: what the product came to ('Shape.materialize_async''s 'stats'). */
    stats?: CamStats | null;
}

/** Host to renderer: how far each item of the assembly on screen moves when it is pulled apart, or why PartCAD could not say. */
export interface ExplodeOffsetsMessage {
    type: 'explodeOffsets';
    token: number;
    /** What 'assembly.explode' answered: '[x, y, z]' per item, in millimetres, in the assembly's own frame. */
    offsets?: [number, number, number][];
    /** Which item, by its index, each port the assembly maps from one is on, by the port's name. */
    ports?: Record<string, number>;
    error?: string;
}

/** Host to renderer: a requirement has been changed, or could not be, and 'error' is why. */
export interface RequirementEditedMessage {
    type: 'requirementEdited';
    token: number;
    /** What was changed, in words: 'requirements.add''s 'changed'. */
    changed?: string | null;
    error?: string;
}

/**
 * Host to renderer: a change asked with 'OpsWriteMessage' has been made, or was
 * not, and 'error' is why. A new revision the daemon would not make on these
 * terms says which ('refusal'), so that the tab can ask the user to agree and
 * send it again.
 */
export interface OpsWrittenMessage {
    type: 'opsWritten';
    token: number;
    data?: unknown;
    error?: string;
    refusal?: RevRefusal;
}

/** Host to renderer: the CAM tab's Save has been done, or could not be, and 'error' is why. */
export interface CamSavedMessage {
    type: 'camSaved';
    token: number;
    data?: CamSavedData | null;
    error?: string;
}

/**
 * Host to renderer: the answer to one of the 3D view's questions about comments
 * - 'comments' to 'fetchComments', 'commentLocated' to 'locateComment',
 * 'commentAdded' to 'addComment', 'filesAttached' to 'attachFiles' - with the
 * token of the question, or 'error', why there is none. See 'comments.ts'.
 */
export interface CommentsAnswerMessage {
    type: 'comments' | 'commentLocated' | 'commentAdded' | 'filesAttached';
    token: number;
    data?: unknown;
    error?: string;
}

/**
 * Host to renderer: what PartCAD is doing and what went wrong, as the extension's
 * one model holds it ('src/common/activity.ts'): drawn as the banners in the
 * middle of the panel ('ActivityBanners' in 'banners.ts').
 */
export interface ActivityMessage {
    type: 'activity';
    snapshot: BannerSnapshot;
}

/**
 * Renderer to host: work this renderer does itself, for the model - reading a
 * model into the 3D view - by an 'id' of its own: how far through it is, until
 * 'done'.
 */
export interface ProgressMessage {
    type: 'progress';
    id: string;
    op: string;
    target: string;
    percent?: number;
    done?: boolean;
}

/** Renderer to host: an action taken in the panel failed or was refused ('reportMessage' in 'banners.ts'). */
export interface ReportMessage {
    type: 'message';
    message: LogMessage;
}

/** Renderer to host: a message's '×' was pressed. */
export interface DismissMessage {
    type: 'dismissMessage';
    id: string;
}

/** Host to renderer: the description or the images have been changed, or could not be, and 'error' is why. */
export interface DescriptionEditedMessage {
    type: 'descriptionEdited';
    token: number;
    changed?: string | null;
    error?: string;
}

/** Host to renderer: the show Apply asked for has been made, or could not be. */
export interface ParametersAppliedMessage {
    type: 'parametersApplied';
    token: number;
    error?: string;
}

/**
 * Host to renderer: a type picked in the Details drawer was not converted to --
 * declined, refused or failed -- and the list goes back to 'value', the type
 * the object has. Names the object, since another may be on screen by now.
 */
export interface TypeUnchangedMessage {
    type: 'typeUnchanged';
    kind: string;
    package: string;
    name: string;
    value?: string;
}

/** Host to renderer: what do the header's drawers hold? Answered with 'headerState'. */
export interface HeaderStateRequestMessage {
    type: 'headerState';
    token: number;
}

export type HostMessage =
    | StateRequestMessage
    | DescriptionEditedMessage
    | ParametersAppliedMessage
    | TypeUnchangedMessage
    | HeaderStateRequestMessage
    | ActivityMessage
    | SectionShownMessage
    | ExplodeOffsetsMessage
    | CamSavedMessage
    | RequirementEditedMessage
    | OpsWrittenMessage
    | CommentsAnswerMessage
    | ShowMessage
    | ClearMessage
    | TabDataMessage
    | DetailsMessage
    | SpaceMouseStateMessage
    | SpaceMouseEventMessage
    | UpdateConfigMessage
    | FeedMessage
    | PanelChoicesMessage;

/**
 * Renderer to host: a show named geometry this renderer was not sent and does not
 * hold. The host's account of what is held was wrong - a renderer that reloaded
 * before it said 'ready' - so it forgets these and posts the show again with them.
 */
export interface GeometryMissingMessage {
    type: 'geometryMissing';
    digests: string[];
}

/** Renderer to host: fill this tab in, quoting 'token' back in the answer. */
export interface FetchTabMessage {
    type: 'fetchTab';
    tab: FetchedId;
    token: number;
    /**
     * On the Buy tab and for the component prices, what of the quotes the shop keeps: 'more' asks
     * for the ones that were to come, and 'anew' for all of them as if none ever had been. Unsaid,
     * what the shop has is used (see 'askForQuotes' in 'common/quotes.ts').
     */
    quotes?: 'more' | 'anew';
    /**
     * Who should run this analysis, as '<package>:<file type>'.
     *
     * Only the analysis tabs send it, and only once the user has typed one and
     * run it: left out, the daemon uses the scenario's own 'implementation:',
     * and failing that the configured default ('caeFeaImplementation',
     * 'caeDynamicImplementation', 'caeThermalImplementation' or
     * 'caeCfdImplementation') - the same two the CLI's '--implementation'
     * overrides, in the same order. Neither side of the panel fills it in from
     * either of them, because a configured default sent as an override would
     * outrank the scenario's own.
     */
    implementation?: string;
    /**
     * On an analysis tab: what the part is remade as before it is meshed - a
     * remesh plugin's full name, parameters and all, or false for none ('pc cae
     * <analysis> --remesh' and '--no-remesh'). Left out, the scenario's own
     * 'remesh:' decides; sent only once "Remeshed with" says otherwise.
     */
    remesh?: string | false;
    /** On the CFD tab: the point of a sweep whose model is asked for ('yaw=45'); left out, the first's. */
    point?: string;
    /**
     * On the Warpage tab: run nothing, and answer with what this very run last
     * came to - or 'not_run', when it has not been run as the part stands.
     */
    stored?: boolean;
    /** On a render tab: which file type to render to ('png', 'svg', ...). */
    format?: string;
    /**
     * On the Draft tab: the package whose 'render:' section implements that
     * file type, as 'pc render -e' names one. The 2D tab leaves it out and gets
     * PartCAD's own.
     *
     * On the Multibody tab, for a run: false asks for its verdict alone, with
     * neither its pictures nor its video - after a watch, which played the
     * video, and whose pictures are drawn when they are shown ('qual.simulate'
     * 'pictures').
     */
    pictures?: false;
    /**
     * On the Multibody tab: the simulation plugin to run it with instead of
     * the one it names, as '<package>:<name>' -- 'pc qual test --simulation --plugin'. Left out,
     * it runs with its own.
     */
    plugin?: string;
    /**
     * On a render tab: which links of the object to draw, as the mask
     * 'pc render --filter' takes - a mapping of link name to the mask that
     * applies inside it, where an empty mapping keeps everything below.
     *
     * Composed from the boxes ticked in the panel beside the drawing
     * ('Tree.filter()'), and left out when every one of them is ticked: there is
     * nothing to filter then, and sending a mask of the whole object would only
     * make PartCAD walk it to arrive at the same tree.
     */
    filter?: unknown;
    /**
     * On the 2D tab: whether the ports and the interfaces ticked in that panel
     * are drawn on top of the projection, which is 'pc render --with-ports' /
     * '--with-interfaces' / '--with-internals'. The Draft tab sends none: a
     * dimensioned drawing is of the solid, and its panel lists no ports.
     */
    withPorts?: boolean;
    withInterfaces?: boolean;
    withInternals?: boolean;
    /**
     * On the 2D tab: which of the object's ports to draw, by the name PartCAD
     * reports each under -- the port's own name for a port of the object, and
     * the path of links then the port for one inside it ('bolt:thread-m8').
     * What 'pc render --port' names on the command line.
     *
     * Left out when the panel ticked none, so that an overlay a file type asked
     * for itself is not narrowed to nothing.
     */
    ports?: string[];
    /**
     * On the 2D tab: the callout boxes under the tree, as the 'pc render'
     * options they are ('renderOptions' in 'labels.ts') -
     * '--with-component-names', '--with-component-prices', '--with-materials',
     * and '--without-port-names'/'--without-interface-names' as a false. Each
     * is sent only when it says something a render would not do anyway.
     */
    withComponentNames?: boolean;
    withComponentPrices?: boolean;
    withMaterials?: boolean;
    withPortNames?: boolean;
    withInterfaceNames?: boolean;
    /**
     * On the Build and Assembly tabs: what the user chose to build and to buy
     * on the Build vs Buy tab. The renderer holds it and sends it with every
     * request rather than the host reading it back, so that what is asked is
     * exactly what is on screen.
     */
    choices?: Choices;
    /** On the Build and Assembly tabs: whether sub-assemblies are documented as well. */
    recursive?: boolean;
    /** On the Assembly tab: whether the steps that make the built parts are included. */
    buildParts?: boolean;
    /** On the Build tab: the plan alone (false, fast), or the pages it points into as well (true). */
    document?: boolean;
    /**
     * On the Requirements tab: what is required alone (false, a read of the
     * declaration), or whether the model meets it as well (true, what
     * 'pc qual test -f requirements' checks). On a Qualification tab: the tests alone
     * (false, nothing run), or their verdicts as well (true, 'pc qual test').
     */
    verify?: boolean;
    /** On the Requirements tab: whether a scenario may be run to judge a feature that states conditions. */
    mayRun?: boolean;
    /** And the features to answer for, which such a run is asked for one at a time; all of the requirements when left out. */
    only?: string[];
    /**
     * On the Multibody tab: the simulation to run, by the name the object's
     * 'multibody:' section declares it under -- 'pc qual test --simulation -f'. Left out, the tab
     * is asking what the object declares rather than running anything.
     *
     * For an analysis: the scenario to run, by the name the part's section of
     * that analysis declares it under -- 'pc cae <analysis> -f', with the
     * analysis as 'tab'. What the part declares is asked once for all four,
     * under the group's own id ('analysis'), so a run always names one.
     */
    scenario?: string;
    /**
     * On the 2D tab and the Multibody tab: where the picture is to be looked
     * at from, as the view panel says it -- 'viewport_origin' and
     * 'viewport_up', 'pc render --viewport-origin/--viewport-up'. Left out, it
     * is looked at from where the package's configuration says, or from the
     * default for the kind of object.
     */
    viewportOrigin?: [number, number, number];
    viewportUp?: [number, number, number];
    /**
     * On the 2D and Draft tabs: what to cut the object to before it is drawn,
     * as the view panel's section sliders say ('section.ts'). Left out for the
     * whole object.
     *
     * On an analysis tab: what to cut the scenario's result to, which PartCAD
     * draws from the result it already has, without the solver ('cae.analyze',
     * see 'CaeData.sectionable'). Left out for the whole result.
     */
    section?: ViewSection;
    /**
     * On the Draft tab: the one view a drawing of a plane is laid out with,
     * instead of the three planes and the perspective a drawing of a solid has
     * - which a sketch, being flat, is not. 'top' looks at the plane a sketch is
     * drawn in face on.
     */
    singleView?: string;
    /**
     * On an Operations tab: which of the daemon's Operations methods this is,
     * and what it is asked with beyond the object on screen. Left out, the
     * tab's own first question: the revisions, the dependencies, what uses it,
     * or the impact of what is not committed.
     */
    ops?: OpsQuery<OpsReadMethod>;
    /**
     * On the 2D tab: the picture options of its panel (docs/design/
     * export-and-render.md, 10.2) - 'pc design render --style', '--background',
     * '--size' and '--turn' ('picture.ts'). Each is left out where the panel
     * says nothing, and the file type's own stands.
     */
    style?: string;
    background?: string;
    size?: string;
    turn?: [number, number, number];
    /**
     * Instead of filling the tab in: which file types its subject has and what
     * each reads ('output.formats'), which is what the tab enables its controls
     * by (7.2) - asked about the object on screen, under a token of its own
     * ('FormatsQuery').
     */
    formats?: FormatsQuery;
    /**
     * On the Multibody tab, instead of running 'scenario': a picture of its run
     * drawn by PartCAD from what the run left - 'pc qual sim render -t <format>
     * --at <at>', from 'viewportOrigin'/'viewportUp' - never running it again
     * (docs/design/export-and-render.md, 10.2). Answered as 'qual.sim.render'
     * answers ('SimulationDrawData').
     */
    draw?: {
        format: string;
        at?: string;
        live?: boolean;
        /**
         * With 'live': false where a watch the tab takes back is to be stopped
         * at once - nobody plays the video of what ran - rather than closed for
         * it, as 'pc' after Ctrl-C has it ('close_on_cancel').
         */
        closeOnCancel?: boolean;
        /**
         * With 'live': a watch, which shows the run as it happens - drawn to keep
         * up with it, going to the newest frame where it falls behind, and then a
         * preview that says so ('keep_up', review G3 of the D re-check).
         */
        keepUp?: boolean;
        /**
         * With 'live': the size a watch is drawn at, 'WxH' - its pane's - and no
         * more frames a second than the renderer keeps up with there
         * ('watchSize', 'watchRate'; review H5 of the G re-check).
         */
        size?: string;
        fps?: number;
        /**
         * On an analysis tab: what of its run to draw - the field, the step or
         * mode, the range ('auto', 'allowable' or '<low>:<high>') and the
         * deformation - as 'pc cae render' takes them. Answered as
         * 'cae.render' answers ('CaeDrawData').
         */
        field?: string;
        step?: number;
        range?: string;
        deformation?: number;
    };
}

/**
 * Host to renderer: what a run watched as it happens says as it goes - the
 * daemon's feed events ('partcad_utils.feed') for the request that drew it
 * live ('FetchTabMessage.draw' with 'live'): its start, each frame's number and
 * time (its poses left out: nothing here draws them), each piece of the video
 * as it grows - as bytes, at its offset - and its end, with how many frames,
 * what it failed of, and the video's whole size.
 */
export interface FeedMessage {
    type: 'feed';
    event: FeedEvent;
}

export type FeedEvent =
    // The manifest as the producer said it ('partcad_utils.feed.read_manifest'): how long the run is to last
    // is its 'duration', in seconds, where the producer says one (review D5: read as 'length', never sent).
    | { kind: 'feed_start'; simulation: string; manifest?: { duration?: number } & Record<string, unknown> }
    | { kind: 'feed_frame'; simulation: string; index: number; time: number }
    | { kind: 'feed_video'; simulation: string; name?: string; offset: number; data: Uint8Array }
    | {
          kind: 'feed_end';
          simulation: string;
          frames?: number;
          error?: string | null;
          name?: string;
          // eslint-disable-next-line @typescript-eslint/naming-convention
          video_size?: number;
          /** How many frames a watch passed over to keep up with the run: a preview where any (review G3). */
          skipped?: number;
      };

/** What a drawing of a run answers ('qual.sim.render'): the files drawn, by run, and the runs that drew none. */
export interface SimulationDrawData {
    exports?: { stem?: string; files?: { name: string; content: Uint8Array | string | null }[] }[];
    failed?: string[];
}

/**
 * What a tab asks 'output.formats' beyond the object on screen: the subject
 * of its pictures and their verb, and what names the run they are of.
 */
export interface FormatsQuery {
    subject: 'design' | 'cae' | 'simulation';
    verb?: 'render' | 'export';
    analyses?: string[];
    scenario?: string;
    implementation?: string;
    filter?: string;
    /** With 'filter': the simulation of that name and no other, where 'filter' alone is a prefix. */
    exact?: boolean;
    plugin?: string;
}

/**
 * The daemon's Operations methods, one per 'pc ops' command (see
 * 'partcad_utils.ops_views'): each is asked about the object on screen, or
 * about its package, as the host puts it ('src/viewer/operations.ts').
 */
export type OpsMethod =
    | 'ops.rev.list'
    | 'ops.rev.diff'
    | 'ops.rev.status'
    | 'ops.rev.stage'
    | 'ops.rev.new'
    | 'ops.deps.list'
    | 'ops.deps.add'
    | 'ops.deps.remove'
    | 'ops.deps.update'
    | 'ops.used_by'
    | 'ops.impact';

/**
 * The methods that change something: the index, a commit, a 'partcad.yaml'.
 * Asked with 'OpsWriteMessage' rather than 'fetchTab', because nothing may
 * cancel one - another object shown, or the tab asked again - once it is sent.
 */
export type OpsWriteMethod = 'ops.rev.stage' | 'ops.rev.new' | 'ops.deps.add' | 'ops.deps.remove' | 'ops.deps.update';

/** The methods that only ask. */
export type OpsReadMethod = Exclude<OpsMethod, OpsWriteMethod>;

/**
 * What git calls the index, and the files on disk: the two states of a
 * repository that are not a commit, as the daemon names them.
 */
export const STAGED = 'STAGED';
export const WORKTREE = 'WORKTREE';

/**
 * What an Operations method is asked with beyond its subject, in this
 * extension's spelling; 'src/common/backend.ts' writes each the way the daemon
 * reads it ('expect_index', 'include_others', 'skip_checks').
 */
export interface OpsParams {
    /** 'ops.rev.list': how many revisions a page holds, and the one the last page ended at. */
    limit?: number;
    after?: string;
    /** 'ops.rev.diff', 'ops.impact': the two states compared - a commit-ish, 'STAGED' or 'WORKTREE'. */
    from?: string;
    to?: string;
    /** 'ops.used_by', 'ops.impact': load every package of the workspace first. */
    load?: boolean;
    /** 'ops.impact': how much each changed shape moved, and the tests of what it reaches. */
    measure?: boolean;
    test?: boolean;
    /** 'ops.deps.add', 'ops.deps.remove': the dependency, as the package declares it. */
    name?: string;
    /** 'ops.deps.add': a path, a git URL or a tarball URL, and for git the branch it tracks. */
    location?: string;
    track?: string;
    /** 'ops.deps.update': the dependencies whose pins move; all tracked ones when left out. */
    names?: string[];
    /** 'ops.rev.new': the message, and the index the status that was looked at holds. */
    message?: string;
    expectIndex?: string | null;
    /** 'ops.rev.new': what the user agreed to once a first attempt was refused. */
    includeOthers?: boolean;
    yes?: boolean;
    skipChecks?: boolean;
}

/** One Operations question or change, as the renderer asks it of the host. */
export interface OpsQuery<M extends OpsMethod = OpsMethod> {
    method: M;
    /**
     * The package at a state rather than as it is loaded: a commit id, or
     * 'STAGED'. The host names it '<package>@<at>', which is how the daemon is
     * asked about a package at a revision.
     */
    at?: string;
    /** About the package of the object on screen rather than the object itself. */
    whole?: boolean;
    params?: OpsParams;
}

/**
 * A cross-section as it travels: the axes that cut, each with the slab it keeps,
 * '[from, to]' in millimetres in the frame of the object's root. The same form
 * 'partcad/shape_section.py' normalizes to; 'Section' in 'section.ts' is this.
 */
export type ViewSection = Partial<Record<'x' | 'y' | 'z', [number, number]>>;

/** Where a picture was looked at from, under the names a 'render:' section uses. */
export interface ViewportData {
    // eslint-disable-next-line @typescript-eslint/naming-convention
    viewport_origin: [number, number, number];
    // eslint-disable-next-line @typescript-eslint/naming-convention
    viewport_up: [number, number, number];
}

/**
 * Renderer to host: show the object on screen again, cut to 'section' - or
 * whole, for null - which is how the 3D view's section sliders reach PartCAD.
 * The show comes back over the viewer protocol like any other, carrying the
 * section it was cut to; the host answers 'sectionShown' quoting 'token' once
 * the daemon has.
 */
export interface ShowSectionMessage {
    type: 'showSection';
    token: number;
    section: ViewSection | null;
    /**
     * The 3D view's "Extra details" box, as it is now: the object as it is,
     * finely, or each part drawn as its visual. Left out, PartCAD draws it the way
     * the box starts out for its kind.
     */
    extraDetails?: boolean;
    /** The CAM tab's drawing: what the part's machine makes, with these settings tried. */
    cam?: CamRequest | null;
}

/**
 * Renderer to host: how far each item of the assembly on screen moves when it is
 * pulled apart ('assembly.explode'), which the 3D tab's Explode slider moves them
 * by a share of. Answered by 'explodeOffsets'.
 */
export interface FetchExplodeMessage {
    type: 'fetchExplode';
    token: number;
}

/** Renderer to host: change one requirement of the object on screen ('requirements.add', 'requirements.remove'). */
export interface EditRequirementMessage {
    type: 'editRequirement';
    token: number;
    /**
     * The object the change was made on, as the show that drew it said it. The
     * host refuses the change when it is showing another by the time the message
     * arrives, rather than make it on whatever is on screen then.
     */
    target: { package: string; name: string; kind: string };
    edit: RequirementEdit;
}

/**
 * Renderer to host: the comments of these objects, by the names the tree draws
 * them under ('comment.list'), with where each thread about a face or an edge
 * is. Answered by a 'comments' message.
 */
export interface FetchCommentsMessage {
    type: 'fetchComments';
    token: number;
    objects: string[];
}

/**
 * Renderer to host: which face or edge of a part a click landed on
 * ('comment.locate'). 'point' is in the part's own frame and 'tolerance' how
 * far from it an edge still counts, both in millimetres. Answered by
 * 'commentLocated'.
 */
export interface LocateCommentMessage {
    type: 'locateComment';
    token: number;
    object: string;
    kind: string;
    point: [number, number, number];
    tolerance: number;
}

/**
 * Renderer to host: write a comment ('comment.add') on 'object', of 'kind': a
 * thread of its own, or a reply to thread 'thread'. The host signs it with this
 * machine's git identity. Answered by 'commentAdded'.
 */
export interface AddCommentMessage {
    type: 'addComment';
    token: number;
    object: string;
    kind: string | null;
    thread?: number;
    /** The first comment of that thread, as it was read: the daemon writes the reply only where it still starts so. */
    answering?: { name: string; date: string; text: string };
    ref?: string;
    text: string;
    attachments?: string[];
}

/**
 * Renderer to host: let the user pick files of the package in 'directory' to
 * attach to a comment. Answered by 'filesAttached', with them relative to it.
 */
export interface AttachFilesMessage {
    type: 'attachFiles';
    token: number;
    directory?: string | null;
}

/**
 * Renderer to host: change something from an Operations tab - stage, make a
 * revision, declare, remove or update a dependency - and answer 'opsWritten'
 * quoting 'token'. Never cancelled: it is somebody's change.
 */
export interface OpsWriteMessage {
    type: 'opsWrite';
    token: number;
    tab: TabId;
    /**
     * The object the change was asked on, as the show that drew it said it. The
     * host refuses it when it is showing another by the time the message
     * arrives, rather than make it on whatever is on screen then.
     */
    target: { package: string; name: string; kind: string };
    ops: OpsQuery<OpsWriteMethod>;
    /**
     * For 'ops.rev.new': the repository the package is in, as the status said
     * it, which is where the host reads who the author is from git - a
     * repository's own identity applies there.
     */
    directory?: string | null;
}

/** Renderer to host: put this on the clipboard (the advice for an agent). */
export interface CopyTextMessage {
    type: 'copyText';
    text: string;
    /** What is said once it is there, in place of "Copied for your agent". */
    said?: string;
}

/** What a change made in the panel is about: the object it was drawn for, which may no longer be the one shown. */
export interface ShownTarget {
    package: string;
    name: string;
    kind: string;
}

/** Renderer to host: show the object on screen again with these values (the Parameters drawer's Apply). */
export interface ApplyParametersMessage {
    type: 'applyParameters';
    token: number;
    target: ShownTarget;
    /** What differs from the defaults, each as typed; a flag as the boolean it is, an array as the list it was shown with. */
    values: Record<string, string | boolean | unknown[]>;
}

/** Renderer to host: convert the object on screen into another type (the Details drawer's Type list). */
export interface ChangeTypeMessage {
    type: 'changeType';
    target: ShownTarget;
    to: string;
}

/** Renderer to host: change the description or the images of the object on screen ('describe.edit'). */
export interface EditDescriptionMessage {
    type: 'editDescription';
    token: number;
    target: ShownTarget;
    edit: import('./describe').DescriptionEdit;
    /** Pick a file to attach first, and add it to 'edit.images': only the host can pick. */
    pick?: boolean;
}

/** Renderer to host: open an image the object declares, by the path it is declared by. */
export interface OpenImageMessage {
    type: 'openImage';
    target: ShownTarget;
    path: string;
}

/** Renderer to host: open a package as a click on its folder in the Explorer does. */
export interface OpenPackageFolderMessage {
    type: 'openPackageFolder';
    package: string;
}

/** Renderer to host: what the header's drawers hold, for 'pc ide state'. */
export interface HeaderStateReplyMessage {
    type: 'headerState';
    token: number;
    /** The rows of the Details drawer's list, label to text; absent before the daemon has said. */
    properties?: Record<string, string>;
    /** Each field of the Parameters drawer, by parameter, as it holds now. */
    values?: Record<string, string>;
}

/** Renderer to host: write the CAM tab's settings into the part's declaration ('cam.save'). */
export interface SaveCamMessage {
    type: 'saveCam';
    token: number;
    machine?: string;
    settings: CamSettings;
}

/**
 * Renderer to host: show this object in the panel, as if it had been selected.
 *
 * What a Qualification tab's artifact opens with: an object the check left behind to be
 * looked at, such as the two parts an interference was found between and what
 * they share. Shown the way the explorer shows anything, through the daemon;
 * not remembered as the selection, since nothing declares it.
 *
 * Also what a sub-package the Contents tab links to opens with: a 'package',
 * named as both 'package' and 'name', as the host shows one ('showPackage').
 */
export interface ShowObjectMessage {
    type: 'showObject';
    package: string;
    name: string;
    kind: string;
}

/**
 * Renderer to host: open a package in the Package Explorer - its contents
 * listed there in place of the workspace's, with a way back. What a package an
 * Operations tab lists opens: a dependency, a package that depends on this one,
 * or either at the commit it is at ('<package>@<sha>').
 */
export interface OpenPackageMessage {
    type: 'openPackage';
    package: string;
}

/**
 * Renderer to host: open the 'partcad.yaml' that declares an object, at one of
 * the keys of its declaration ('within', outermost first) or as near it as what
 * is written goes. What the Warpage tab's "Edit" opens: how the part is printed.
 */
export interface OpenDeclarationMessage {
    type: 'openDeclaration';
    package: string;
    kind: string;
    name: string;
    within?: string[];
}

/**
 * Renderer to host: open a file a package's document links to, as the
 * explorer's Edit action opens the file an object is made from -- in the first
 * editor column, with the object the file defines shown in the panel. What a
 * link of the Contents tab opens.
 *
 * The link is the document's, relative to 'directory', where the document is
 * written; the host is what can resolve it, and say so when the daemon's
 * directory is not on this machine.
 */
export interface OpenFileMessage {
    type: 'openFile';
    directory: string;
    path: string;
}

/**
 * What the 3D view singles out of an object a topology test left behind, once
 * it has been shown: the object's link 'focus' names, as '<package>:<name>'.
 */
export interface TopologyFocus {
    /** The object shown, as '<package>:<name>'. */
    object: string;
    /** The node to leave unfaded, as '<package>:<name>', which is how the tree names a node. */
    item: string;
    /** What the finding is called where it is shown: the artifact's title. */
    label: string;
}

/**
 * One piece of a topology finding, where it is: a point in the frame of the
 * object the finding is on - millimetres, Z up - and what the callout pinned to
 * it says ("face 3: a sliver"). See 'partcad.qual.highlight.FEATURES_KEY'.
 */
export interface TopologyFeature {
    at: [number, number, number];
    label: string;
}

/** Renderer to host: the thumbnails and measurements of these objects, sized 'width' x 'height'. */
export interface FetchDetailsMessage {
    type: 'fetchDetails';
    token: number;
    objects: { name: string; kind: string }[];
    width: number;
    height: number;
}

/**
 * Renderer to host: the user changed what is built and what is bought.
 *
 * Kept by the host, on this machine, in the shop (see 'common/shops.ts'),
 * and never by the daemon: it is this user's decision about how they will get
 * hold of the thing, and the daemon may be somebody else's.
 */
export interface SaveChoicesMessage {
    type: 'saveChoices';
    object: string;
    choices: Choices;
}

/**
 * Renderer to host: the 'fetchTab' last sent for this tab will not be read, so
 * stop it rather than let the daemon - which serves one request at a time - run
 * it to the end. What the 3D view sends when Component prices is cleared while
 * a quote is out (see 'askPrices'). Its answer, if one still comes, is dropped
 * by its token as any stale answer is.
 */
export interface CancelTabMessage {
    type: 'cancelTab';
    tab: FetchedId;
    /** On an analysis tab: every drawing of a run it has in flight, rather than the tab's own request (review D8). */
    draws?: true;
    /** On an analysis tab: the drawing in flight of this one run - its scenario, solver, remesh and point - alone. */
    run?: { scenario: string; implementation?: string; remesh?: string | false; point?: string };
}

/**
 * Renderer to host: the Multibody tab's video went full screen, or came back.
 *
 * Only where the webview cannot go full screen itself -- Visual Studio Code
 * allows its webviews no Fullscreen API -- so the player fills the panel, and
 * the host makes the panel fill the screen (see 'PartcadViewer.videoFullscreen').
 */
export interface VideoFullscreenMessage {
    type: 'videoFullscreen';
    on: boolean;
}

/**
 * Renderer to host: save what a render tab is showing.
 *
 * Only the tab is named, never a file: the host keeps the file it rendered, and
 * asks the user where it should go.
 */
export interface SaveMessage {
    type: 'save';
    tab: TabId;
}

/**
 * "Save to ..." on a tab (docs/design/export-and-render.md, 10.1): the host asks
 * the daemon for the file types of what the tab shows, and for the file chosen,
 * and asks the user where it goes. Only what the tab shows travels: the object
 * is the one the host showed.
 */
export interface SaveToMessage {
    type: 'saveTo';
    /** The tab, or, for a run of an analysis, the analysis, as its runs are asked for. */
    tab: FetchedId;
    /**
     * What the tab shows, for a render to be the picture on screen: the same
     * fields the tab sends to draw it ('FetchTabMessage': viewport, section,
     * filter, overlays, callouts, single view), or for a record its field,
     * range and moment as the record methods read them.
     */
    shown?: Record<string, unknown>;
    /** An analysis's or a simulation's scenario, and who runs it, as the tab's run asked. */
    scenario?: string;
    implementation?: string;
    /**
     * An analysis's remesh, where "Remeshed with" says otherwise than the
     * scenario: a remesh plugin's full name, or false for none. Part of which
     * run it is, so sent with an export as much as with a render.
     */
    remesh?: string | false;
    /** The point of a sweep whose model is on screen: a run of its own, with a record of its own. */
    point?: string;
    plugin?: string;
    /** Said instead, where the tab has nothing to save yet: it has not run. */
    nothingYet?: string;
}

//
// What the daemon answers with, as the operations in
// 'partcad_service_json_rpc.core.operations' return it. The names are the
// Python ones, snake_case included: this is that payload, not a translation of
// it.
//

/** One line item of `pc bom`. */
export interface BomItem {
    name: string;
    kind?: string | null;
    count: number;
    desc?: string | null;
    vendor?: string | null;
    sku?: string | null;
    // eslint-disable-next-line @typescript-eslint/naming-convention
    count_per_sku?: number | null;
    /**
     * The item's own colour, material and finish, for the Color, Material and
     * Finish columns: what its geometry carries where it has been built, and
     * what it declares otherwise ('declared'). Absent from a daemon too old to
     * say, null for an item that states none.
     */
    cmf?: CmfInfo | null;
}

export interface BomData {
    assembly: string;
    items: BomItem[];
    total: number;
}

/**
 * A picture of a generated document, carried inline (see 'document.to_data').
 *
 * Its bytes and media type, which the extension asks for ('image_bytes'), or a
 * data URI in 'src' from a daemon that predates them.
 */
export interface DocumentImage {
    content?: Uint8Array | null;
    type?: string | null;
    src?: string | null;
    alt?: string | null;
    caption?: string | null;
}

/**
 * One block of a generated document.
 *
 * The union of every shape 'partcad.document._block_to_data()' produces; each
 * block only carries the fields of its own 'type'.
 */
export interface DocumentBlock {
    type: string;
    text?: string;
    level?: number;
    url?: string | null;
    items?: [string, string][];
    columns?: string[];
    aligns?: string[];
    rows?: string[][];
    images?: DocumentImage[];
    height?: number;
}

export interface DocumentPage {
    title?: string | null;
    blocks: DocumentBlock[];
}

export interface DocumentData {
    title: string;
    subtitle?: string | null;
    footer?: string | null;
    pages: DocumentPage[];
}

export interface GuideData {
    assembly: string;
    document: DocumentData;
    pages?: Record<string, number>;
    plan?: PlanItem;
    /** The document written in the format asked for, for Save; its bytes stay with the host. */
    file?: { filename: string; extension: string };
    /**
     * Whether the assembly is meant to be made ('manufacturable:', on it or its
     * package). The tab asks for the instructions regardless, and says so.
     */
    manufacturable?: boolean;
}

/** One supplier's answer for one line item. */
export interface SupplyOption {
    name: string;
    desc?: string | null;
    url?: string | null;
    currency?: string | null;
    price?: number | null;
    cartId?: string | null;
    expire?: number | null;
    etaMin?: number | null;
    etaMax?: number | null;
    qos?: string | null;
    /** Why this supplier gave no quote, when it gave none. */
    error?: string;
    /** How many of the item this is for, where that is not all of it, or 'split' says who supplies the rest. */
    count?: number;
    /** What each supplier supplies of the item, where no one supplier is to supply all of it. */
    split?: SupplyOption[];
    /**
     * The quote this is part of, where the supplier was asked for several items at once:
     * what all of it comes to, and of what. 'cartId' orders all of it, and 'price' is this
     * item's share.
     */
    together?: { price?: number | null; items: string[] };
    /** Of a supplier that has no price yet: how many seconds until it can be asked again. 'error' says so. */
    retryAfter?: number;
    /** And how far it is: still at it, or not reached yet. */
    status?: 'pending' | 'connecting' | 'failed';
    /** What the quote is known by in the shop that keeps it. */
    requestId?: string;
}

/** One thing to order: a part, or a sub-assembly that is sold assembled. */
export interface SupplyItem {
    name: string;
    kind?: string | null;
    desc?: string | null;
    count: number;
    vendor?: string | null;
    sku?: string | null;
    // eslint-disable-next-line @typescript-eslint/naming-convention
    count_per_sku?: number | null;
    /** Cheapest first, so the first entry is the one to order from. */
    suppliers: SupplyOption[];
}

export interface SupplyTotal {
    currency: string | null;
    price: number;
    /**
     * Who quoted some of this together with what is cheaper elsewhere, and so has not said what
     * it asks for only the rest: the price is an estimate then. Not there where nobody did.
     */
    estimated?: string[];
}

export interface SupplyData {
    object: string;
    items: SupplyItem[];
    /** Per currency: two suppliers quoting in different ones cannot be added up. */
    totals: SupplyTotal[];
    /**
     * Where a supplier has prices to come: in how many seconds to ask again, why, and what is
     * the same for as long as nothing more is known. The daemon does not wait for it, and
     * neither does the request (see 'partcad_utils.ask_again').
     */
    retryAfter?: number;
    message?: string;
    progress?: string;
}

/** One thing an analysis has to say about the part. */
export interface CaeFinding {
    message: string;
    /** 'error', 'warning' or 'info' where the implementation says; absent otherwise. */
    severity?: string | null;
    /** Where in the part it is, in whatever terms the implementation uses. */
    where?: string | null;
    /**
     * The implementation's own threshold that decided it ('max_displacement'),
     * which a scenario's 'validation:' replaces: such a finding does not fail a
     * scenario that states one. Absent from every other finding.
     */
    limit?: string | null;
    /** Of a sweep: the point it was found at ('yaw=45'). */
    point?: string;
    /** An implementation may carry anything else it wants to show. */
    [key: string]: unknown;
}

/**
 * What a scenario's 'validation:' made of a run: 'partcad.cae.validate'.
 *
 * 'holds' is the verdict, false whenever none was reached; 'problem' says why
 * none was - an expression that raised, or read a measurement the
 * implementation does not make ('missing').
 */
export interface CaeValidation {
    expression: string;
    holds: boolean;
    problem?: string | null;
    missing?: string | null;
    /** Each criterion of it, judged on its own; absent from a daemon that judged it whole. */
    criteria?: CriterionData[];
}

/**
 * What one scenario of 'pc cae <analysis>' produced - 'fea', 'dynamic',
 * 'thermal', 'cfd' or 'warpage' - as an entry of what 'cae.analyze' returns. The
 * shape is the same whichever ran, but for what 'warpage' says of each face and
 * edge ('features' and the four after it).
 *
 * 'content' is the model file itself, as bytes, because the panel is a webview
 * with no file system in reach: a path it cannot open is a model it cannot
 * draw. (Bytes whatever the daemon sent: the host makes base64 bytes before
 * posting it -- see 'viewer/payloads.ts'.) 'extension' is what decides how it is drawn - a 3D field is
 * turned and zoomed, a 2D plot is panned and zoomed - and it is the
 * implementation's choice, not PartCAD's.
 *
 * 'error' is why the scenario produced nothing: a scenario that cannot be read,
 * a solver that could not run, no sandbox to run it in, an implementation that
 * does not resolve. Those are answers about the scenario and not failures of
 * the request, so they come back here, one scenario's alone, and the tab shows
 * the sentence where the model would have been.
 */
/** One point of a sweep: what was measured there. Its model is another request's ('point'). */
export interface CaePoint {
    /** What it is called: 'yaw=45', or 'speed=10, yaw=45' where two things are swept. */
    point: string;
    results?: CaeResultRow[];
    findings?: CaeFinding[];
}

export interface CaeData {
    object: string;
    analysis: string;
    /** The scenario it is of, by the name the part declares it under. */
    scenario?: string;
    desc?: string | null;
    /** Declared in the form a section had before it had scenarios, and read as one named 'default'. */
    legacy?: boolean;
    /** The implementation that ran, or was to, as '<package>:<file type>'; null when nothing named one. */
    implementation?: string | null;
    /** What the part was remade as before it was meshed, by the remesh plugin's full name; null for as it is. */
    remesh?: string | null;
    /** Where the model was written on the machine running the daemon; null when nothing was. */
    filepath?: string | null;
    extension?: string | null;
    content?: Uint8Array | null;
    /**
     * Empty when the analysis found nothing to report, which is a pass for a
     * scenario that states no 'validation:'. A validation that does not hold is
     * listed here too, as an 'error' whose 'where' is 'validation'.
     */
    findings: CaeFinding[];
    /** What the implementation measured, by name ('partcad.cae.MEASUREMENTS'); absent from an older daemon. */
    measurements?: Record<string, unknown>;
    /**
     * What it measured as the rows the tab shows above the model, worked out by
     * PartCAD ('partcad.cae.results'); absent from an older daemon, which the
     * tab shows the measurements of by name instead.
     */
    results?: CaeResultRow[];
    /** Of a sweep: the point 'content' is the model of, by its name ('yaw=45'), or null for the first of them. */
    point?: string | null;
    /** Of a sweep ('stream: {yaw: [0, 45]}'): what each point came to, in their order, its measurements being lists. */
    points?: CaePoint[];
    /** What says whether those can be trusted, as rows ('partcad.cae.quality_rows'); absent where nothing does. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    quality_rows?: CaeResultRow[];
    /** What the scenario's 'validation:' made of them, or null when it states none. */
    validation?: CaeValidation | null;
    /**
     * The scenario's verdict, by the rule 'pc qual test' judges it by: its
     * validation where it states one, and every finding but those of the
     * implementation's own thresholds ('limit'); its findings where it states
     * none. Absent from an older daemon, which judged by the findings alone.
     */
    ok?: boolean;
    /** Why this scenario produced nothing, or null when it ran. */
    error?: string | null;
    /**
     * Whether PartCAD can cut the model to a section: what the view panel's
     * section sliders are enabled by. Absent from a PartCAD that cannot cut a
     * result; false for a model it cannot read, with 'section_error' saying why.
     */
    sectionable?: boolean;
    /**
     * Whether a cut of the model is solid - the inside of the part, coloured by
     * the field there, from the volume the result keeps - rather than hollow,
     * the shell of its surface alone, which is all a result kept as its outside
     * has to show. Of the cut, on an answer that carries one.
     */
    solid?: boolean;
    /** What 'content' is cut to, when a section was asked for and cut; absent for the whole result. */
    section?: ViewSection | null;
    /** Why 'content' is the whole result: a section that could not be cut, or a model that cannot be. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    section_error?: string | null;
    /**
     * Where each boundary condition landed: a record per port a role of the
     * scenario matched, its 'location' a point and an axis in the part's frame
     * (millimetres), the role under its own key ('fix', 'load', 'force',
     * 'temperature', ...). What the tab draws the conditions where; absent from
     * an older daemon.
     */
    boundary?: CaeBoundary[];
    /**
     * Of a flow around the object: what it is asked under - the stream, the
     * ground, the medium - which no port of it carries ('partcad.scenario_conditions').
     */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    asked_under?: { name: string; text: string }[];
    /**
     * What the colour bar of the model PartCAD drew from the run's result says
     * ('cae_result.scale_of'): absent where the implementation drew its own,
     * and from an older daemon.
     */
    scale?: CaeScale | null;
    /**
     * What the legend of 5.1 says beside the model's colour bar - its ends,
     * where its limit is marked, the rows above it - in the words a picture
     * says it in ('scale_said'); absent where 'scale' is.
     */
    bar?: { ends?: string[] | null; mark?: number | null; rows?: { text: string; role?: string }[] } | null;
    /** The legend's rows, as a picture of the same run says them ('operations.result_legend'). */
    legend?: { text: string; role?: string }[];
    /** What else of the result there is to draw: its fields, the steps of each, whether it can be drawn deformed. */
    choices?: CaeChoices | null;
    /** 'warpage': how far each face and edge of the design is from where it should be, worst first. */
    features?: WarpageFeature[];
    /** 'warpage': the design's tolerance each of them is held to, in millimetres; null when it states none. */
    tolerance?: number | null;
    /** 'warpage': how many are out of it, in words ('2 of 38 faces and edges are out of tolerance'). */
    summary?: string;
    /** 'warpage': how the part is printed, as this was solved for. */
    process?: ProcessRow[];
    /**
     * 'warpage', asked for what it last answered ('stored'): it has not been run
     * as the part stands. Not an error; the rest of the entry is empty.
     */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    not_run?: boolean;
}

/**
 * What 'cae.render' answers an analysis tab's choice with: the run drawn, as
 * one export's file, with what a client says beside it - the legend's rows,
 * the scale, what is said beside its bar, and what else there is to draw.
 */
export interface CaeDrawData {
    exports?: {
        stem?: string;
        files?: { name?: string; content?: Uint8Array | unknown }[];
        legend?: { text: string; role?: string }[];
        scale?: CaeScale | null;
        bar?: CaeData['bar'];
        choices?: CaeChoices | null;
    }[];
    failed?: string[];
}

/** What a result offers to draw: 'cae_result.choices', as the daemon holds it. */
export interface CaeChoices {
    fields: {
        field: string;
        quantity: string;
        unit: string;
        kind: string;
        /** Each step as '--step' takes it ('number': a mode by its number) and as a legend says it. */
        steps: { number: number; said: string | null }[];
        /** How many steps there are past those listed. */
        more: number;
    }[];
    deformable: boolean;
}

/** One port a boundary condition landed on, as 'cae.analyze' says it. */
export interface CaeBoundary {
    port?: string | null;
    interface?: string | null;
    // eslint-disable-next-line @typescript-eslint/naming-convention
    interface_label?: string | null;
    instance?: string | null;
    /** '[[x, y, z], [nx, ny, nz], angle]', in the part's frame and millimetres. */
    location?: unknown;
    [role: string]: unknown;
}

/** What a model's colour bar says: the quantity, its unit, its ends, and the limits of the result. */
export interface CaeScale {
    field?: string;
    quantity?: string;
    unit?: string;
    /** How the range was chosen: 'auto', 'allowable' or 'given'. */
    range?: string;
    low?: number | null;
    high?: number | null;
    /** The extremes of what is drawn. */
    shown?: (number | null)[];
    /** The limit of the field drawn, where it was judged against one. */
    limit?: Record<string, unknown> | null;
    /** How the step drawn is said: 'Mode 3, 412 Hz', 't = 0.5 s'. */
    step?: string;
    /** The factor the shape is drawn deformed by. */
    deformation?: number;
    /** Every limit the result holds, each with its 'peak' and, where it says, 'at'. */
    limits?: Record<string, unknown>[];
    [key: string]: unknown;
}

/** One face or edge of a design, and how far printing leaves it from where the design has it. */
export interface WarpageFeature {
    /** 'face:3' or 'edge:7': its name in the model as well, which is how selecting its row finds it there. */
    feature: string;
    /** 'Edge 7'. */
    label: string;
    kind: string;
    /** 'plane', 'cylinder', 'line' and so on. */
    geometry?: string | null;
    /** The furthest any point of it is out, in millimetres; null when nothing is printed there. */
    deviation: number | null;
    /** What it is allowed, in millimetres; null when the design states no tolerance. */
    tolerance: number | null;
    /** Whether it is within that; null when it is not judged, for want of either. */
    within: boolean | null;
}

/** One of the figures a part is printed at, as its 'manufacturing: fff:' and its material state it. */
export interface ProcessRow {
    /** The key it is stated under. */
    name: string;
    label: string;
    /** With its unit; null when the part does not state it. */
    value: string | null;
}

/**
 * One number of a run, or a pair or a list of them, as it is shown: 'Key: value
 * unit' ('partcad.cae.results'). Exactly one of 'value', 'range' and 'values'.
 */
export interface CaeResultRow {
    /** What PartCAD calls it: a measurement's name, or a range's ('temperature'). */
    name: string;
    /** The words it is shown under ('Peak von Mises stress'). */
    label: string;
    /** In PartCAD's spelling ('MPa', 'C', 'm^3/s'); '' for a number without one. */
    unit: string;
    /** What it is, where PartCAD says: the tooltip. */
    desc?: string;
    /** The measurements it shows. */
    of?: string[];
    /** One number - or, of the implementation's own, whatever it gave. */
    value?: unknown;
    /** 'value' is a mapping of members to these: what is said of each member of an assembly, its force and its moment. */
    columns?: { name: string; label: string; unit: string }[];
    /** A margin nothing works against, or its speed: 'value' is words, for there is no number to show. */
    endless?: boolean;
    /** The low and the high end of a pair ('min_temperature' to 'peak_temperature'). */
    range?: [number, number];
    /** A list of numbers, such as the natural frequencies. */
    values?: number[];
}

/**
 * One scenario a part declares for one analysis, as 'cae.list' answers: an entry
 * of its 'fea:', 'dynamic:', 'thermal:' or 'cfd:' section, read rather than run -
 * and, for 'warpage', the one entry of a part that is printed.
 */
export interface CaeScenario {
    name: string;
    desc?: string | null;
    /** The implementation the scenario names itself, as '<package>:<file type>'; null for the configured one. */
    implementation?: string | null;
    /** The requirement features it demonstrates ('feature:'). */
    features?: string[];
    /** The section is in the form it had before it had scenarios, and this is it, named 'default'. */
    legacy?: boolean;
    /** What the answer has to be ('validation:'), or null to judge it by its findings. */
    validation?: string | null;
    /**
     * What the part is remade as before it is meshed ('remesh:'): the remesh
     * plugin's full name, parameters and all; null, or absent from an older
     * daemon, for as it is.
     */
    remesh?: string | null;
    /**
     * Where the fluid of a flow is ('domain:'), which says which of the CFD tab's
     * studies lists it; null for any other analysis, absent from an older daemon.
     */
    domain?: string | null;
    /** The part has it without declaring a section for it: 'warpage', of a part printed on a filament printer. */
    implied?: boolean;
}

/**
 * What a part declares for every analysis, without running any of it.
 *
 * Configuration, so it costs what reading the part costs: it is asked for on
 * every show of a part, because which Analysis tabs apply depends on it. Every
 * analysis is answered, with an empty list for one the part declares nothing
 * for, and a section that cannot be read is answered under 'errors' with the
 * sentence that says why.
 */
export interface CaeListData {
    object: string;
    kind: string;
    analyses: Record<string, CaeScenario[]>;
    /** The analyses an object of this kind is asked, in order. Absent from a daemon that analyses parts alone. */
    asked?: string[];
    errors?: Record<string, string>;
    /**
     * Why an analysis is not for this part, by analysis: 'warpage', of a part
     * that is not printed on a filament printer. Absent from a daemon that has
     * no such analysis.
     */
    locked?: Record<string, string>;
    /** How a part that is printed on one says it is printed: what the Warpage tab shows above its result. */
    process?: ProcessRow[];
    /**
     * The implementation each analysis runs under when neither the user nor the
     * scenario names one: 'cae.defaults', added to the answer by the host (the
     * user configuration's 'cae<Analysis>Implementation'). What the field over
     * the model is pre-filled with for a scenario that names none.
     */
    defaults?: Record<string, string>;
}

/**
 * The answer to a run of an analysis: what 'pc cae <analysis> -f <name>' prints
 * with '--json'. An entry per scenario run - the panel asks for one at a time -
 * shaped like 'qual.simulate''s answer.
 */
export interface CaeRunData {
    object: string;
    analysis: string;
    analyses: CaeData[];
    /** Every finding of every scenario, each with its 'scenario'. */
    findings: CaeFinding[];
    total: number;
    failed: number;
    ok: boolean;
}

/**
 * One object rendered to one file, as 'render.inline' returns it.
 *
 * The file itself, as bytes, because the panel has no file system in reach -
 * and the daemon may be on another machine, where a path would name nothing
 * the user has. 'extension' is what decides how it is shown.
 */
export interface RenderData {
    object: string;
    format: string;
    filename: string;
    extension: string;
    content: Uint8Array;
    /** Where the picture was looked at from, when the implementation says; what the view panel shows. */
    viewport?: ViewportData | null;
    /** What it was cut to, as PartCAD read the section asked for, or null for the whole object. */
    section?: ViewSection | null;
    /**
     * What the implementation said beside the file - a drawing's sizes of hole
     * it does not dimension - shown over it. In the answer rather than only in
     * the log, which a daemon started quietly does not pass on.
     */
    warnings?: string[];
}

/** What one component costs: its share of the object's quote ('partcad.component_prices'). */
export interface ComponentPrice {
    price: number;
    currency?: string | null;
}

/**
 * What each component of an object costs, as 'supply.prices' answers: what the
 * 3D view's "Component prices" callouts write. By the object each component is
 * ('<package>:<name>', a node's 'name'), so a part placed a hundred times is one
 * entry; a component nobody quoted is absent rather than free.
 *
 * Asked under the Design group's own id ('design'), as the Analysis tabs' list is
 * asked under theirs: it is a question about the object the group shows, not a
 * tab of its own.
 */
export interface PricesData {
    object: string;
    prices: Record<string, ComponentPrice>;
    /** Where some are to come, as in 'SupplyData'. */
    retryAfter?: number;
    message?: string;
    progress?: string;
}

/**
 * One cluster of a material: the faces of it, of one part or of several, that
 * touch or are closer than the user's 'materialClusterDistance'. What one
 * "Materials" callout is written on (see 'material_clusters' among PartCAD's
 * wrappers).
 */
export interface MaterialCluster {
    /** The material's canonical reference. */
    material: string;
    /** What a person reads it as: the declaration's name. */
    name: string;
    /** The point of the cluster the callout is pinned to, in the frame of the whole tree. */
    at: [number, number, number];
    /** The path of every node with a face in it, as 'nodeId' takes one. */
    nodes: number[][];
    /** How many faces it is. */
    faces: number;
}

/**
 * Where each material of an object is, as 'cmf.clusters' answers: what the 3D
 * view's "Materials" callouts write, one per cluster.
 *
 * Asked under the 3D tab's own id ('3d'): only the 3D view asks it - the 2D
 * tab's picture finds its own, with the render it is - and nothing else is
 * asked under that id.
 */
export interface MaterialClustersData {
    object: string;
    /** How close two surfaces of one material were taken to be one cluster, in millimetres. */
    distance: number;
    clusters: MaterialCluster[];
}

/** What the user chose for each line that can be both built and bought, by its full name. */
export type Choices = Record<string, 'build' | 'buy'>;

/** One way of ordering a part that is bought through aliases of it: one of those aliases. */
export interface Offer {
    /** The alias, '//package:name'. */
    name: string;
    vendor?: string | null;
    sku?: string | null;
    /** How many of the part one SKU is: a pack, a reel. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    count_per_sku?: number | null;
}

/**
 * One node of what an object is made of, as 'manufacturing.tree' answers.
 *
 * The object's own structure - an assembly's links in order, a part's stock -
 * with what each node declares about being built and being bought. No geometry:
 * it is asked on every show, because which Manufacturing tabs apply depends on it.
 */
export interface TreeNode {
    /** Unique within one tree: the path to this node. */
    id: string;
    /** '//package:name'; an embedded assembly is named after its parent and link. */
    name: string;
    kind: 'part' | 'assembly';
    /** The link's name inside the parent assembly. */
    link?: string | null;
    desc?: string | null;
    /**
     * It declares a vendor and an SKU, or an alias of it that is loaded does (see 'offers'), or a
     * manufacturer makes it to order from its CAD model (see 'manufacturers').
     */
    buy: boolean;
    /** It declares how it is made (a part) or has links to put together (an assembly). */
    build: boolean;
    vendor?: string | null;
    sku?: string | null;
    /**
     * The aliases of it it is bought through, when it names no vendor and SKU
     * of its own: each one an SKU to order it by, often the same thing in
     * another pack, fewest items per SKU first (see 'partcad.procurement.offers').
     * Absent for a part that names its own, and from a daemon too old to say.
     */
    offers?: Offer[] | null;
    /**
     * The manufacturers that make it to order from its CAD model, by provider name, in the order a cart
     * asks them (see 'partcad.procurement.manufacturers_async'): a part that is made, names no vendor and
     * SKU, and is bought from one of these unless it is built. Absent when there are none, and from a
     * daemon too old to say.
     */
    manufacturers?: string[] | null;
    /** The material reference, as written. */
    material?: string | null;
    /** Its own colour, material and finish, as a bill of materials line says them (see 'BomItem.cmf'). */
    cmf?: CmfInfo | null;
    /**
     * The file the object is made from - its script, STEP or ASSY file - as an
     * absolute path on the daemon's machine, or absent when it has none of its
     * own. What the line's name opens in an editor.
     */
    source?: string | null;
    /** Nested in its parent's ASSY file: always built, and never a line of its own. */
    embedded?: boolean;
    /** A stock reference that resolves to nothing. */
    missing?: boolean;
    /**
     * Meant to be made where it is used: false when it, or its package, says
     * 'manufacturable: false' and nothing manufacturable it is used in
     * overrides that (see 'partcad.build_plan._manufacturable'). Absent from
     * a daemon too old to say, which reads as true.
     */
    manufacturable?: boolean;
    /**
     * What stops it from being built, worded as 'pc qual test -f manufacturability'
     * words it: incomplete instructions, no tolerance, an unpinned file, an
     * assembly that is not an ASSY file. 'build' is false whenever this is not
     * empty.
     */
    problems?: string[];
    /** What a made part is made from. */
    stock?: TreeNode;
    /** An assembly's links, in order. */
    children?: TreeNode[];
}

/** A component of CMF: what a set names, and what a column is for. */
export type CmfComponent = 'color' | 'material' | 'finish';

/**
 * One set of a part's CMF, as 'pc info' says it ('partcad.cmf.info_of'): a
 * colour, a material and a finish, each a canonical reference and each
 * optional, with what is drawn for them and where they came from.
 */
export interface CmfSet {
    color?: string;
    material?: string;
    finish?: string;
    /** The components that are only a picture: an 'rgba' colour, or a declaration saying 'manufacturable: false'. */
    displayOnly?: CmfComponent[];
    /** What the colour is drawn in, '#RRGGBBAA'; with an image, what it is drawn as where an image cannot be. */
    display?: string;
    /** The image the colour is drawn with, where it is drawn with one. */
    texture?: CmfTexture;
    /** The finish's look, from 0 to 1, for a 3D view. */
    roughness?: number;
    metallic?: number;
    /** How strong its specular reflection is, from 0 to 1: the finish's. */
    specular?: number;
    /** The refractive index of its material, from 1. */
    ior?: number;
    /** How much light it lets through, from 0 to 1: its colour's, or its material's where it states no colour. */
    transmission?: number;
    /** The light its colour gives off. */
    emission?: CmfEmission;
    /** Where the set came from: 'declared', 'source:step', ... */
    origin?: string;
    /** How many faces and solids are in it, or 'all' when it is the part's own set and nothing is counted. */
    faces?: number | 'all';
    solids?: number | 'all';
}

/** The light a colour gives off: '#RRGGBB', and how strong, from 0 ('cmf_section.emission_dict'). */
export interface CmfEmission {
    color: string;
    strength: number;
}

/** An image a colour is drawn with (see 'partcad.cmf_texture'). */
export interface CmfTexture {
    /** The file, as the colour's declaration names it. */
    image?: string;
    /** A digest of the image's bytes. */
    digest: string;
    /** How much of a surface one copy of it covers, '[width, height]' in millimetres. */
    size: [number, number];
    /**
     * 'uv' for an image the part's file lays on its faces itself, by their texture coordinates, rather than in copies
     * of 'size' (see 'cmf_section.Texture.laid'); absent for one laid in copies.
     */
    laid?: 'uv';
    /**
     * The colour the file that laid it multiplies it by, "#RRGGBB" (see
     * 'cmf_section.Texture.tint'); absent for none.
     */
    tint?: string;
    /**
     * The other images the file lays with it, by kind ('normal', 'occlusion', 'emissive', 'metallicRoughness'), each
     * named as the file names it (see 'cmf_section.Texture.maps'); absent for none.
     */
    maps?: Record<string, string>;
    /** True for one with no colour image of its own: only 'maps', over its colour. */
    blank?: true;
    /** A small PNG of it, as a 'data:' URL: a declaration's swatch. */
    thumbnail?: string;
}

/** What an item's CMF comes to: its sets, and what is left unspecified ('all', 'some', or a count). */
export interface CmfInfo {
    sets: CmfSet[];
    unspecified?: Partial<Record<CmfComponent, number | 'all' | 'some'>>;
    /** Read off what the object declares, before its source was read: what that source states is not known yet. */
    declared?: boolean;
}

/** One row of the CMF tab of a part or an assembly: an item the 'cmf' check judges. */
export interface CmfItem {
    /** '//package:name'. */
    name: string;
    kind: 'part' | 'assembly';
    /** How many of it the object holds. */
    count: number;
    desc?: string | null;
    cmf: CmfInfo | null;
    /** What keeps it from being specified, in the 'cmf' check's words; empty when nothing does. */
    findings: string[];
    /** Why the check does not ask it to be specified: it is bought, or not to be made. */
    exempt?: string;
    /** Why nothing could be said of it. */
    error?: string;
}

/** A colour, a material or a finish, as 'cmf.info' answers about one ('partcad.cmf.declaration_data'). */
export interface CmfDeclaration {
    name: string;
    kind: string;
    package: string;
    /** Its canonical reference: what an item that names it is named with. */
    reference: string;
    /** Whether it is a claim that it can be had as declared, or only a picture. */
    manufacturable: boolean;
    desc?: string;
    url?: string;
    /** What it is another name for, as written, when it is an alias. */
    aliasOf?: string;
    ids?: Record<string, string>;
    aliases?: string[];
    /** The names of its parameters, when it is parametric: shown with their defaults. */
    parametric?: string[];
    /** What it is drawn in, '#RRGGBB[AA]': a colour's display, a material's look or the colour it claims. */
    display?: string;
    /** The display as written, which may name another colour. */
    displayText?: string;
    /** The image it is drawn with, where its display is one (or names a colour whose is). */
    texture?: CmfTexture;
    /** A material's claim to a colour for its natural surface, canonical. */
    colorClaim?: string;
    roughness?: number;
    metallic?: number;
    /** A finish's specular strength. */
    specular?: number;
    /** A material's refractive index (its own, or one the colour it claims comes to). */
    ior?: number;
    /** How much light it lets through: a colour's, or a material's natural surface's. */
    transmission?: number;
    /** The light a colour gives off. */
    emission?: CmfEmission;
    /** The rest of what 'pc info' says of it: a material's density, its full name. */
    facts?: Record<string, unknown>;
    errors?: string[];
}

/** What 'cmf.info' answers: a declaration, or the items of an object. */
export interface CmfData {
    object: string;
    kind: string;
    declaration?: CmfDeclaration;
    items?: CmfItem[];
    /** For an assembly: the CMF it sets itself, which draws what it holds rather than specifying it. */
    own?: { cmf: CmfInfo | null; findings: string[] };
}

/** The 'bvb' tab's data: the tree, and what this user chose for it last time. */
export interface BvbData {
    object: string;
    kind: string;
    tree: TreeNode;
    choices: Choices;
}

/** One object's thumbnail and measurements, as 'manufacturing.details' answers. */
export interface ItemDetails {
    name: string;
    kind?: string;
    /** The SVG's bytes, already sized by the daemon. */
    thumbnail?: Uint8Array | null;
    /** The bounding box's size, in millimetres. */
    size?: [number, number, number] | null;
    volume?: number | null;
    /** In grams. */
    mass?: number | null;
    error?: string;
}

/**
 * One item of a build plan, as 'manufacturing.plan' answers.
 *
 * The order the thing is made in: the Build tab's list, and the order of the
 * pages of the assembly instructions - the same plan, worked out once, by the
 * daemon, so that the two cannot disagree.
 */
export interface PlanItem {
    id: string;
    type: 'part' | 'assembly' | 'link' | 'manufacture';
    name: string;
    title: string;
    kind?: 'part' | 'assembly';
    link?: string;
    count: number;
    step?: number;
    children?: PlanItem[];
}

/** The 'build' tab's data: the plan, and, once asked for, the pages it points into. */
export interface PlanData {
    object: string;
    kind: string;
    plan: PlanItem;
    document?: DocumentData;
    /** Plan item id -> index into 'document.pages'. */
    pages?: Record<string, number>;
}

/**
 * One requirement of 'requirements.check', and what the model made of it.
 *
 * 'section' is 'parameters', 'ports', 'interfaces', 'physics', 'match' or 'has' for what 'pc qual test' measures;
 * 'simulate' for a 'qual: sim:' entry naming a feature nobody declared; and the
 * analysis ('fea', 'dynamic', 'thermal', 'cfd', 'warpage') for one of its
 * scenarios that does the same, with the scenario as 'name'. 'passed' is null until the model
 * has been asked.
 */
export interface RequirementCheck {
    section: string;
    name: string;
    requirement: string;
    passed: boolean | null;
    detail?: string | null;
    /**
     * Which entry of the section the check is of, as 'requirements.add' and
     * 'requirements.remove' address it: what the row's Edit and Remove act on.
     * Absent from a check of no entry -- a 'feature:' that names nothing -- and
     * from a daemon from before the tab could edit.
     */
    address?: RequirementAddress | null;
    /**
     * What the requirement is for, in words, where it says: a parameter's
     * 'desc'. Prose, never part of the verdict; absent where there is none.
     */
    desc?: string | null;
}

/** The kinds of requirement, as 'pc req add <kind>' and 'requirements.add' name them. */
export type RequirementKind = 'feature' | 'param' | 'port' | 'interface' | 'physics' | 'match' | 'price' | 'has';

/** One requirement: its kind and name, and for an interface or a match the one instance or amount of it. */
export interface RequirementAddress {
    requirement: RequirementKind;
    name: string;
    instance?: string | null;
    amount?: string | null;
}

/**
 * A change to the requirements: 'requirements.add' ('pc req add') or 'requirements.remove' ('pc req remove').
 *
 * What a form says is sent as the text typed into it ('text'), and the daemon
 * reads each field as the same text in 'partcad.yaml' is read: '5' is the
 * number, '>5' the comparison. A feature's sentence is sent as it is, being
 * prose rather than a value.
 */
export interface RequirementEdit {
    op: 'add' | 'remove';
    requirement: RequirementKind;
    name: string;
    value?: unknown;
    text?: boolean;
    instances?: string[];
    amounts?: string[];
    replace?: boolean;
    // eslint-disable-next-line @typescript-eslint/naming-convention
    with_references?: boolean;
}

/** One feature: its name, what it is, and the 'qual: sim:' entries and analysis scenarios that name it. */
export interface RequirementFeature {
    name: string;
    desc: string;
    simulations: string[];
    /**
     * The analysis scenarios that demonstrate it ('feature:' on an entry of a
     * part's 'fea:', 'dynamic:', 'thermal:' or 'cfd:', or on its 'warpage:'), in
     * the order declared.
     * Absent from a daemon from before analyses had scenarios. 'validation' is
     * the limit the scenario holds the part to ('validation:'), or null when it
     * states none; absent from a daemon from before scenarios stated one.
     */
    analyses?: { analysis: string; name: string; validation?: string | null; domain?: string | null }[];
    /** The tests plugins supply that name it ('feature:' on an entry of 'qual: other:'). Absent from an older daemon. */
    tests?: { subtype: string; name: string }[];
    /**
     * When it has to hold, as '{name, required}' each - the kind of scenario
     * first - for a feature that says; null for one that is a sentence, which
     * PartCAD has no verdict on. Absent from a daemon from before features could.
     */
    conditions?: { name: string; required: string }[] | null;
    /** What has to be measured then ('expect:'), as text. */
    expect?: string | null;
    /**
     * Whether a scenario ensures it, and which or why none does; null until it
     * is checked, and for a sentence. 'not-run' is one it would take a run to
     * judge, asked without ('run' of 'requirements.check'), and 'slow' whether
     * that run is one its kind says takes long.
     */
    ensured?: {
        by: { analysis: string; name: string } | null;
        verdict: 'ensured' | 'not-ensured' | 'not-known' | 'not-run';
        detail: string;
        slow?: boolean;
    } | null;
}

/**
 * The 'contents' tab's data: the package's document as 'render.readme' answers
 * -- what 'pc design render' writes into its README, as its 'render:' section says,
 * without the "Generated by PartCAD" line.
 */
export interface ContentsData {
    /** The package, as PartCAD names it. */
    package: string;
    /** The document, as markdown with HTML in it. */
    markdown: string;
    /** The directory the document is written to: what its relative links are relative to. */
    directory: string;
    /** Every picture of the document, by its 'src' there. */
    images: { src: string; type: string; content: Uint8Array | null }[];
    /** Each link to a package of the same tree, mapped to that package's name. */
    packages: Record<string, string>;
}

/** One condition of a kind of scenario: how it is stated, and the unit it is in. */
export interface ConditionField {
    /** 'set' (interfaces held), 'values' (one per interface), 'vector', 'stream', or a value: 'number', 'word', 'reference'. */
    how: string;
    unit?: string;
    /** The conditions a mapping of them holds, each with its unit: a stream's speed, yaw and pitch. */
    members?: Record<string, string>;
}

/** The 'requirements' tab's data: 'partcad.requirements.Report.to_dict()'. */
export interface RequirementsData {
    object: string;
    kind: string;
    /** Whether the object declares any requirements at all: what decides whether the tab is offered. */
    defined: boolean;
    /** Whether the verdicts are in, or only what is required. */
    verified: boolean;
    features: RequirementFeature[];
    /** How many features there are of each sort. Absent from a daemon from before features stated conditions. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    feature_counts?: { ensured: number; not_ensured: number; not_known?: number; no_conditions: number };
    /** What was found wrong that is no requirement not met. Absent from an older daemon. */
    warnings?: string[];
    requirements: RequirementCheck[];
    /**
     * The 'requirements:' section the object's own declaration holds, as a
     * mapping (a paragraph written before the section had structure being the
     * features it is read as): what an edit form is filled from. Null when it
     * declares none; absent from a daemon from before the tab could edit.
     */
    section?: Record<string, unknown> | null;
    /** The section as the object is read with it: an alias's is its source's. */
    declared?: Record<string, unknown> | null;
    /** What an alias or an enrich is of, as '<package>:<name>'. */
    source?: string | null;
    /** Null when the requirements can be changed here, and otherwise why not. Absent: they cannot. */
    editable?: string | null;
    /** The physical properties a requirement may name: 'value', 'vector', or the members of a mapping. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    physics_fields?: Record<string, 'value' | 'vector' | string[]>;
    /** The yes-or-no requirements, as 'has_<name>' names them: 'material', 'private_dependencies', ... */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    has_names?: string[];
    /**
     * What a kind of requirement is called of this kind of object, where that
     * is not what it is called of every other: a sketch's 'physics' is its
     * 'Size'. By the kind as 'pc req add' names it. Absent from an older daemon.
     */
    labels?: Record<string, string>;
    /**
     * The axes of a vector there is anything to say of, by the physical
     * property, where they are fewer than three: a sketch's 'dimensions' are
     * of its plane, 'x' and 'y'. The others are written as no requirement.
     */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    vector_axes?: Record<string, string[]>;
    /**
     * The parameters the object declares, which a parameter requirement is
     * usually about. Absent from a daemon from before parameters could be
     * required.
     */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    parameter_names?: string[];
    /**
     * What the other forms suggest, read off the package's declarations: the
     * interfaces of the object and of its package, the objects it may be
     * matched with (':bracket-v1') and the sketches a port may be bounded by.
     * Absent from an older daemon; never the whole of what may be named.
     */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    interface_names?: string[];
    // eslint-disable-next-line @typescript-eslint/naming-convention
    object_names?: string[];
    // eslint-disable-next-line @typescript-eslint/naming-convention
    sketch_names?: string[];
    /**
     * The conditions a feature may state, by the kind of scenario that is asked
     * under them ('partcad.scenario_conditions.fields'). Empty for a package,
     * whose features state none; absent from a daemon that does not say, whose
     * conditions are typed as YAML.
     */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    condition_fields?: Record<string, Record<string, ConditionField>>;
    /**
     * The kinds of requirement this object may hold, as 'pc req add' names
     * them, where it is not all of them: a package's own section is features
     * and yes-or-no requirements of its parts alone.
     */
    kinds?: string[];
}

//
// The Operations tabs' answers: 'partcad_service_json_rpc.core.ops', which is
// the normative description of each.
//

/**
 * One revision of a package or of an object, as 'ops.rev.list' answers: a
 * commit, newest first.
 */
export interface RevisionEntry {
    sha: string;
    /** Its first eight characters, which is how a revision is shown. */
    short: string;
    summary: string;
    author: string;
    /** When it was committed, in seconds since the epoch. */
    time: number;
    /**
     * A package's revision that changed nothing of it but sub-packages: which,
     * as directories below it. Absent from every other.
     */
    in?: string[];
    /** An object's revision: how it changed the object - 'added', 'removed', 'declaration', 'source'. */
    how?: string[];
}

/** A page of the revisions of a package or of an object: what the Revisions tab lists. */
export interface RevisionsData {
    package: string;
    /** The object, as '<package>:<name>', or absent for a package. */
    object?: string | null;
    kind?: string;
    /** Whether anything of it was ever committed: if not, it is "not published yet". */
    published: boolean;
    /** The commit checked out, where the package is in a repository. */
    head: string | null;
    /** Whether there are older revisions than this page holds: asked for 'after' 'next'. */
    more?: boolean;
    /**
     * The commit the next page is asked 'after': the last row's, as a rule, but
     * one no row is where the walk stopped short of a full page - which can then
     * hold no rows at all. Absent from a daemon from before it, which pages
     * after the last row.
     */
    next?: string | null;
    /** Newest first. */
    revisions: RevisionEntry[];
}

/** One row of a side-by-side comparison: a line of either side, or of both. */
export interface CompareRow {
    tag: 'equal' | 'replace' | 'delete' | 'insert';
    left: string | null;
    right: string | null;
    leftLine: number | null;
    rightLine: number | null;
}

/**
 * One object that changed between two states, and how: 'added', 'removed',
 * 'declaration', 'source'; whether its shape or only its prose did.
 */
export interface ObjectChange {
    kind: string;
    name: string;
    /** As '<package>:<name>'. */
    object: string;
    how: string[];
    geometry?: boolean;
    prose?: boolean;
}

/** One file of a package that changed between two states. */
export interface FileChange {
    path: string;
    how: 'added' | 'removed' | 'modified' | string;
}

/** What changed in a package between two states, object by object and file by file. */
export interface PackageChanges {
    package: string;
    from: string;
    to: string;
    objects: ObjectChange[];
    files: FileChange[];
    // eslint-disable-next-line @typescript-eslint/naming-convention
    package_changed?: boolean;
}

/**
 * The object (or package) at one state on the left and at another on the
 * right ('ops.rev.diff'): written out as 'pc copy' would, or for a package its
 * 'partcad.yaml' as rendered, and compared by the daemon.
 */
export interface DiffData {
    package: string;
    object: string | null;
    kind?: string;
    from: string;
    to: string;
    /** The commit each side is, where it is one. */
    fromRevision: string | null;
    toRevision: string | null;
    left: { label: string; missing: boolean };
    right: { label: string; missing: boolean };
    same: boolean;
    rows: CompareRow[];
    unified?: string;
    /** For a package: what changed in it, object by object, which its 'partcad.yaml' says only part of. */
    changes?: PackageChanges;
    /**
     * For an object: the files it is built from that differ between the two
     * states - a change, though its declaration may read the same ('same' is
     * false then).
     */
    sources?: FileChange[];
}

/** A file of the package, and the sections git puts it in: 'staged', 'unstaged', 'untracked', 'conflicted'. */
export interface StatusFile {
    path: string;
    sections: string[];
}

/** Another package of the repository, or files in none, with changes of its own. */
export interface StatusElsewhere {
    directory: string;
    package: string | null;
    staged: number;
    unstaged: number;
}

/**
 * What of the subject is staged and what is not, object by object
 * ('ops.rev.status'): what the Revisions tab's WORKTREE and STAGED rows are.
 */
export interface RevStatusData {
    package: string;
    object: string | null;
    kind?: string;
    /** The repository's working directory, on the daemon's machine. */
    repository: string;
    branch: string | null;
    head: string | null;
    detached: boolean;
    /** The tree the index holds: what a new revision is asked to commit ('expect_index'). */
    index: string | null;
    /** What git is in the middle of - a merge, a rebase - or null. */
    state: string | null;
    conflicted: string[];
    staged: ObjectChange[];
    unstaged: ObjectChange[];
    untracked: string[];
    files: StatusFile[];
    /** For an object: the files it is built from, as paths inside the package. Null for a package. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    own_files: string[] | null;
    /** The objects staged and changed again since. */
    partial: string[];
    // eslint-disable-next-line @typescript-eslint/naming-convention
    others_staged: ObjectChange[];
    elsewhere: StatusElsewhere[];
    /** One sentence to hand an agent, while anything of the subject is not staged. */
    advice: string | null;
}

/** What 'ops.rev.stage' staged, and the status after it. */
export interface RevStageData {
    package: string;
    object: string | null;
    staged: string[];
    notes: string[];
    status: RevStatusData;
}

/** One check a new revision runs on what is staged: lint, or the tests of a changed object. */
export interface RevCheck {
    name: string;
    object?: string;
    passed: boolean;
    summary: string;
}

/**
 * The revision 'ops.rev.new' made, and the checks it passed - with the
 * identity it was made as, which the host adds: it read it from git here.
 */
export interface RevNewData {
    package: string;
    object: string | null;
    sha: string;
    short: string;
    summary: string;
    checks: RevCheck[];
    author?: { name?: string; email?: string };
}

/** Why 'ops.rev.new' made no revision; see 'RevRefusal'. */
export type RevRefusalCode =
    'nothing-staged' | 'others-staged' | 'warnings' | 'index-changed' | 'checks-failed' | 'conflicts' | 'in-progress';

/**
 * A new revision the daemon would not make on these terms: which reason, and
 * the status it looked at - with the checks it ran, when they failed.
 */
export interface RevRefusal {
    code: RevRefusalCode | string;
    status?: (RevStatusData & { checks?: RevCheck[] }) | null;
}

/** One dependency a package declares, with what the declaration says and the commit it is at ('ops.deps.list'). */
export interface DeclaredDependency {
    /** As the package declares it. */
    name: string;
    /** The name it is loaded under. */
    package: string;
    /** The same package without a revision, where the context has one. */
    current: string | null;
    sha: string | null;
    short: string | null;
    /** The name that loads it at that commit, '<package>@<sha>'. */
    versioned: string | null;
    type: string | null;
    /** Its path or URL. */
    location?: string | null;
    /** The branch it tracks, for git. */
    track?: string | null;
    /** The revision it is pinned to, as declared. */
    pinned?: string | null;
}

/** A package the objects of this one reach without declaring it, and the objects that do. */
export interface UndeclaredDependency {
    package: string;
    users: { name: string; object: string; count: number }[];
}

/** What a package depends on ('ops.deps.list' of a package). */
export interface PackageDepsData {
    package: string;
    object: null;
    kind: 'package';
    declared: DeclaredDependency[];
    undeclared: UndeclaredDependency[];
    subpackages: { name: string; package: string }[];
}

/** One object another one names, with how and how many times, and the commit its package is at. */
export interface ObjectDependency {
    object: string;
    package: string;
    name: string;
    kind: string | null;
    /** 'placed', 'source (alias)', 'source (enrich)', 'sketch', 'implements', 'inherits', ... */
    how: string[];
    count: number;
    revision: string | null;
    short: string | null;
}

/** What an object depends on ('ops.deps.list' of an object). */
export interface ObjectDepsData {
    package: string;
    object: string;
    kind: string;
    dependencies: ObjectDependency[];
}

export type DepsData = PackageDepsData | ObjectDepsData;

/** One loaded object that uses something, and how many times, and how ('ops.used_by'). */
export interface UsedByRow {
    object: string;
    package: string;
    name: string;
    kind: string;
    count: number;
    how?: string[];
}

/** One loaded package that declares this one as a dependency, and how far behind its pin is. */
export interface DependentPackage {
    package: string;
    /** The name it declares this one under. */
    name: string;
    type: string | null;
    pinned: string | null;
    short: string | null;
    /** How many revisions of this package are newer than the one it pins; null when not known. */
    behind: number | null;
}

/** What uses an object, or a package - at a revision, too ('ops.used_by'). */
export interface UsedByData {
    package?: string;
    object?: string | null;
    kind?: string;
    /** For a package asked about at a revision: that revision. */
    revision?: string | null;
    /** For a package: the packages that declare it as a dependency. */
    packages?: DependentPackage[];
    objects: UsedByRow[];
}

/** How bad what an analyzer found is, worst first. */
export type ImpactSeverity = 'breaking' | 'changed' | 'verify' | 'info';

/** The severities, worst first, as the summary counts them. */
export const IMPACT_SEVERITIES: ImpactSeverity[] = ['breaking', 'changed', 'verify', 'info'];

/** One thing an analyzer found about an object a change reaches. */
export interface ImpactFinding {
    severity: ImpactSeverity | string;
    analyzer: string;
    summary: string;
    users?: string[];
    files?: string[];
    /** With 'measure': how much the shape moved ('pc compare'), or why it could not be measured. */
    measured?: Record<string, unknown>;
    /** With 'test': how its tests came out, or why they were not run. */
    tested?: Record<string, unknown>;
}

/** One object a change reaches: changed itself, or through what it uses ('via', a path of objects). */
export interface ImpactRow {
    kind: string;
    name: string;
    package: string;
    object: string;
    how: string[];
    geometry?: boolean;
    reached: 'changed' | 'via';
    via: string[];
    users: string[];
    findings: ImpactFinding[];
}

/** A dependency of the package whose declaration changed. */
export interface ImpactPin {
    name: string;
    how: 'added' | 'removed' | 'pin moved' | 'changed' | string;
    from: string | null;
    to: string | null;
}

/** What a change reaches ('ops.impact'), from 'from' to 'to'. */
export interface ImpactData {
    package: string;
    object: string | null;
    kind?: string | null;
    from: string;
    to: string;
    changed: (ObjectChange & { package?: string })[];
    affects: ImpactRow[];
    /** For an object: what it uses, transitively, that changed, each with the path it is used through. */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    affected_by: (ObjectChange & { package?: string; path?: string[] })[];
    pins: ImpactPin[];
    /** The packages that pin this one by git commit: not affected until they update. */
    pinned: DependentPackage[];
    summary: Partial<Record<ImpactSeverity, number>>;
}

/** One simulation an object declares, as 'qual.simulations' answers: a scenario of its 'multibody:'. */
export interface SimulationScenario {
    name: string;
    desc?: string | null;
    /** The scene it is run in, as '<package>:<name>'. */
    scene?: string | null;
    /** The plugin that runs it, as '<package>:<name>'. */
    simulation?: string | null;
    /** The Python expression over 'before' and 'after' that decides the verdict. */
    validation?: string | null;
}

/**
 * What an object declares under 'multibody:', without running any of it.
 *
 * Configuration, so it costs what reading the object costs: it is asked for on
 * every show of a part or an assembly, because whether the Multibody tab
 * applies at all depends on it.
 */
export interface SimulationListData {
    object: string;
    kind: string;
    simulations: SimulationScenario[];
}

/** One picture of a run, or its video, as the bytes of the file the plugin wrote. */
export interface SimulationImage {
    filename: string;
    extension: string;
    content: Uint8Array;
}

/** One criterion of a 'validation:', judged: see 'partcad.validation'. */
export interface CriterionData {
    /** Its name, or its number where it has none. */
    name: string;
    expression: string;
    /** As it is declared, where a '%...%' in it was worked out. */
    written?: string;
    holds: boolean;
    problem?: string | null;
    /** What it read, each as a path: 'after.bodies.block.pos[2]'. */
    reads?: string[];
}

/** What a 'validation:' came to: holds when every criterion of it does. */
export interface VerdictData {
    expression?: string | null;
    holds: boolean;
    problem?: string | null;
    criteria?: CriterionData[];
    /** The object's own numbers that were read ('mass', 'center_of_mass'), as they were. */
    facts?: Record<string, unknown>;
}

/**
 * One run of one simulation, as 'qual.simulate' reports it ('pc qual test --simulation --json').
 *
 * 'passed' is the verdict of the 'validation:' expression: null when there is
 * none, or when the run never got far enough to have one -- which 'error' then
 * says. 'images' are the two pictures the plugin took of the scene, before
 * anything moved and when the run was over, from the scene's own viewpoint; a
 * plugin that takes none leaves them out, which is not a failure. 'recording'
 * is the video of the whole run it recorded from the same viewpoint (WebM),
 * and 'video' where the daemon keeps it; likewise left out when there is none.
 */
export interface SimulationRun {
    object: string;
    simulation: string;
    scene?: string | null;
    plugin?: string | null;
    validation?: string | null;
    passed: boolean | null;
    /** What each criterion came to, and what it read; absent from a PartCAD that judged a 'validation:' whole. */
    verdict?: VerdictData | null;
    error?: string | null;
    result?: Record<string, unknown>;
    images?: { before?: SimulationImage; after?: SimulationImage };
    /** Where the pictures were taken from; what the view panel shows beside them. */
    viewport?: ViewportData | null;
    video?: string | null;
    recording?: SimulationImage;
}

/** The answer to a run: what 'pc qual test --simulation -f <name>' prints with '--json'. */
export interface SimulationRunData {
    simulations: SimulationRun[];
    total: number;
    failed: number;
    ok: boolean;
}

/** How a check came out: see 'partcad.qual.report'. Null until it has been run. */
export type TestStatus = 'passed' | 'failed' | 'warned' | 'skipped' | 'not-applicable';

/** Something a check said on the way to its verdict. */
export interface TestFinding {
    level: 'error' | 'warning' | 'info';
    text: string;
}

/** An object a check left behind to be looked at, shown with 'ShowObjectMessage'. */
export interface TestArtifact {
    kind: string;
    package: string;
    name: string;
    title?: string;
    desc?: string;
    /**
     * For a topology finding: the link of the object that is the finding - the
     * volumes two parts share, the faces nothing tolerances - as a path of link
     * names from its root. What the 3D view leaves unfaded (see
     * 'partcad.qual.highlight').
     */
    focus?: string;
    /** For a topology finding: where its pieces are, the first few of them, for a callout on each. */
    features?: TopologyFeature[];
}

/** One column of an 'other' test's report: the key of a row it is, and its heading. */
export interface TestReportColumn {
    key: string;
    title?: string;
}

/**
 * The report an 'other' test's tool wrote, handed on as it wrote it: see
 * 'partcad.qual.qualification.OtherQualification'.
 */
export interface TestReport {
    title?: string;
    summary?: string;
    verdict?: string;
    columns?: TestReportColumn[];
    rows?: Record<string, unknown>[];
}

/** One block of a check's documentation: the markup of 'partcad.qual.catalog'. */
export type TestDocBlock =
    | { type: 'heading'; text: string }
    | { type: 'paragraph'; text: string }
    | { type: 'list'; items: string[] }
    | { type: 'code'; language: string; text: string };

/** What a check is, when it applies and what to do when it fails: 'partcad.qual.catalog.describe()'. */
export interface TestDoc {
    title: string;
    applies: string;
    blocks: TestDocBlock[];
}

/** One check of 'qual.report', and what it decided. */
export interface TestResult {
    name: string;
    /** Its subtype of qualification: 'basic', 'topology', 'sim' or 'other'. */
    subtype?: string;
    status: TestStatus | null;
    findings: TestFinding[];
    artifacts: TestArtifact[];
    /** What an 'other' test's tool reported. */
    reports?: TestReport[];
    doc: TestDoc | null;
}

/** A Qualification tab's data: 'partcad.qual.report.to_dict()'. */
export interface TestData {
    object: string;
    kind: string;
    /** Whether the checks were run, or only listed. */
    verified: boolean;
    /** The subtypes asked for. */
    subtypes?: string[];
    tests: TestResult[];
}

/**
 * The CAM tab's settings, by key: what was typed - '20%', '0.2 mm', 3 - or null to
 * take a setting the part states out, back to what is taken where it states none.
 */
export type CamSettings = Record<string, string | number | null>;

/** What the CAM tab asks to be drawn: what the part's machine makes, with 'settings' tried in place of the part's own. */
export interface CamRequest {
    machine?: string;
    settings: CamSettings;
}

/** How one setting of a machine is edited, as its schema says it ('partcad.cam_view.settings'). */
export interface CamControl {
    key: string;
    /** 'length', 'feed', 'count', 'fraction', 'number', 'axis', 'choice' or 'text'. */
    type: string;
    description?: string;
    choices?: string[];
    minimum?: number;
    maximum?: number;
    /** What the part states, as it is written; null where it states nothing. */
    value?: string | number | null;
    /** What is taken where the part states nothing, where PartCAD knows; null where the implementation decides. */
    default?: string | number | null;
    /** What the part's printer takes instead of what the part states; absent where it takes that. */
    printed?: string | number | null;
}

/** The CAM tab's answer, 'cam.settings': how the part is made, and every setting of its machine. */
export interface CamSettingsData {
    object: string;
    method?: string | null;
    description?: string | null;
    /** Why there is no CAM tab for this object; nothing else is said then. */
    refused?: string | null;
    machine?: string;
    machines?: string[];
    declared?: boolean;
    /** The printer a printed part is printed on: the shop's, or that of whoever it is bought from. */
    printer?: string | null;
    design?: string | null;
    instructions?: string | null;
    /** What is wrong with the machine as the part declares it, where something is. */
    error?: string | null;
    controls?: CamControl[];
    /** For a part whose geometry is what its machine makes: where it is kept, and whether it has been written. */
    materialized?: { path: string; exists: boolean } | null;
}

/** What a product came to: a printer's layers, how much it deposits, how much filament that is. */
export type CamStats = Record<string, unknown>;

/** What the CAM tab's Save did: the file written, and where the product was written again, if it was. */
export interface CamSavedData {
    object: string;
    config: string;
    materialized?: string | null;
    stats?: CamStats | null;
}
