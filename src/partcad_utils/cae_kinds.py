#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The kinds of analysis there are, and what each is asked of: the one table every end reads.

A kind is a question asked of a design - does it hold, how does it ring, how hot
does it get, what does a fluid do to it - and it is several things at once: a
section an object states its scenarios in, a file type of an implementing
package's 'analysis:' section, a 'pc cae' subcommand, a check 'pc qual test' runs, a
user configuration option that says who runs it by default, and a tab. Each of
those used to list the kinds for itself, and a list per reader is a list that
is missing one somewhere: this is where they are listed, and the others are
derived from it or held to it by a test (`tests/partcad_utils/test_cae_kinds.py`).

It is here rather than in 'partcad' because both ends read it, as they do
'object_names' and 'part_kinds': 'pc' builds its options from it without a
daemon, 'pc lint' and the editor refuse a section on an object its kind is not
asked of, and the daemon and the core run what is left. The editor extension's
copy is `ide/vscode/src/webview/messages.ts`, which TypeScript cannot import
from here; a test reads both.

**Where a kind is listed** is its discipline and its studies. A tab of the
Digital Thread's Analysis group is a discipline - FEA, CFD, Multibody, Warpage -
and inside FEA and CFD is a strip of studies: Static, Dynamic and Thermal, a
kind each; Internal and External, one kind told apart by its 'domain:'. The tab
ids, the flags of 'pc ide view' and what a study is called on its own are all
made of the two.

**What a kind is asked of** is 'subjects'. A structural question is a part's:
a load on an assembly as a whole says nothing about which of its members bears
it, so an assembly is analysed part by part. A fluid meets an assembly as one
body, so a flow is asked of either.
"""

import typing

PART = "part"
ASSEMBLY = "assembly"
SCENE = "scene"

# How an object of each kind is named in a sentence.
_NOUNS = {PART: "a part", ASSEMBLY: "an assembly", SCENE: "a scene", "sketch": "a sketch", "interface": "an interface"}


class Study(typing.NamedTuple):
    """One of the questions a discipline of analysis asks, as the Digital Thread lists it: a sub-tab, and its scenarios.

    'name' is what it is called in a tab's id and in a flag ('static'), 'label' on
    the strip ('Static'), and 'title' on its own, away from the strip it is on
    ('Static FEA'). 'domains' are the values of a scenario's 'domain:' that make it
    one of this study's, for a kind whose scenarios are divided by where the fluid
    is; empty for a kind that is one study.
    """

    name: str
    label: str
    title: str
    domains: typing.Tuple[str, ...] = ()


class Discipline(typing.NamedTuple):
    """A tab of the Digital Thread's Analysis group: what an engineer would call the work, whatever it asks.

    'name' is what it is called in the tab's id and in a flag, 'label' on the strip.
    """

    name: str
    label: str

    @property
    def tab(self) -> str:
        """The id of its tab ('analysis-fea'), which is its flag too."""
        return "analysis-" + self.name


FEA = Discipline("fea", "FEA")
CFD = Discipline("cfd", "CFD")
MULTIBODY = Discipline("multibody", "Multibody")
WARPAGE = Discipline("warpage", "Warpage")

# In the order the strip shows them.
DISCIPLINES: typing.Tuple[Discipline, ...] = (FEA, CFD, MULTIBODY, WARPAGE)


class Kind(typing.NamedTuple):
    """One kind of analysis.

    'name' is what is typed, everywhere: the section, the 'pc cae' subcommand,
    the check, the file type. 'label' is what is read where there is room for
    words, and 'how' what a sentence says a part is analysed by, or for. 'subjects' are the kinds of
    object that may state it. 'implementation' runs it when nothing says
    otherwise, and is set by the user option 'option' ('caeFeaImplementation').
    'discipline' is the tab of the Digital Thread's Analysis group that lists it,
    and 'studies' the sub-tabs of that tab its scenarios are listed on: none, for a
    discipline that is one question. 'module' is what reads its scenarios, and 'plugins' the
    section of a package that its implementations are declared in.
    """

    name: str
    label: str
    how: str
    subjects: typing.Tuple[str, ...]
    implementation: str
    discipline: Discipline
    studies: typing.Tuple[Study, ...] = ()
    module: str = "partcad.cae"
    plugins: str = "cae"

    @property
    def option(self) -> str:
        """The user configuration's option that says who runs it."""
        return "cae%sImplementation" % self.name.capitalize()

    @property
    def tabs(self) -> typing.Tuple[str, ...]:
        """The ids of the tabs its scenarios are listed on: its studies', or its discipline's own."""
        return tuple("%s-%s" % (self.discipline.tab, study.name) for study in self.studies) or (self.discipline.tab,)


# In the order a reader meets them: the structural pair, then heat, then flow,
# then what the object does once a world is switched on around it, and last how a
# print comes out, which is about making the part. It is also the order the IDE
# lists them in.
#
# Each default implementation lives in the public PartCAD index, and is the one
# whose answer to 'examples/feature_cae' was measured against the closed form:
# CalculiX for a static stress analysis; Elmer for the two it is alone in
# covering with FEA as well, dynamic and thermal; OpenFOAM for a flow, which is
# the one CalculiX's own CFD solver diverges on. Dawn, for how far a print warps,
# is not among those measured: it is the one that follows the program a filament
# printer runs. MuJoCo runs in a sandbox with nothing installed beside it.
KINDS: typing.Tuple[Kind, ...] = (
    Kind(
        "fea",
        "Static FEA",
        "by FEA",
        (PART,),
        "//pub/feature/cae/calculix:fea",
        FEA,
        (Study("static", "Static", "Static FEA"),),
    ),
    Kind(
        "dynamic",
        "Dynamic FEA",
        "by Dynamic FEA",
        (PART,),
        "//pub/feature/cae/elmer:dynamic",
        FEA,
        (Study("dynamic", "Dynamic", "Dynamic FEA"),),
    ),
    Kind(
        "thermal",
        "Thermal FEA",
        "by Thermal FEA",
        (PART,),
        "//pub/feature/cae/elmer:thermal",
        FEA,
        (Study("thermal", "Thermal", "Thermal FEA"),),
    ),
    Kind(
        "cfd",
        "CFD",
        "by CFD",
        (PART, ASSEMBLY),
        "//pub/feature/cae/openfoam:cfd",
        CFD,
        (
            Study("internal", "Internal", "Internal CFD", ("self", "inside")),
            Study("external", "External", "External CFD", ("around",)),
        ),
    ),
    Kind(
        "multibody",
        "Multibody",
        "as a multibody system",
        (PART, ASSEMBLY, SCENE),
        "//pub/feature/simulate/mujoco:mujoco",
        MULTIBODY,
        module="partcad.simulation",
        plugins="simulation",
    ),
    Kind(
        "warpage",
        "Warpage",
        "for warpage",
        (PART,),
        "//pub/feature/cae/dawn:warpage",
        WARPAGE,
        module="partcad.warpage",
    ),
)

BY_NAME: typing.Dict[str, Kind] = {kind.name: kind for kind in KINDS}

NAMES: typing.Tuple[str, ...] = tuple(kind.name for kind in KINDS)

# Every kind of object that may state an analysis of some kind.
SUBJECTS: typing.Tuple[str, ...] = tuple(
    subject for subject in (PART, ASSEMBLY, SCENE) if any(subject in kind.subjects for kind in KINDS)
)


def noun(subject: str) -> str:
    """'a part', 'an assembly': an object of a kind, as a sentence names one."""
    return _NOUNS.get(subject, "a %s" % subject)


def subjects_text(name: str) -> str:
    """'a part', or 'a part or an assembly': what a kind is asked of, as a sentence says it."""
    nouns = [noun(subject) for subject in BY_NAME[name].subjects]
    return nouns[0] if len(nouns) == 1 else "%s or %s" % (", ".join(nouns[:-1]), nouns[-1])


def takes(name: str, subject: typing.Optional[str]) -> bool:
    """Whether an object of kind 'subject' may state an analysis of the kind 'name'."""
    return subject in BY_NAME[name].subjects


def not_asked_of(name: str, subject: typing.Optional[str] = None) -> str:
    """Why an analysis of a kind is not asked of an object of another: the sentence every end says."""
    said = "only %s is analysed %s" % (subjects_text(name), BY_NAME[name].how)
    if subject == ASSEMBLY and BY_NAME[name].subjects == (PART,):
        said += "; an assembly is analysed part by part"
    return said


def of_subject(subject: str) -> typing.Tuple[str, ...]:
    """The kinds an object of kind 'subject' may state, in order."""
    return tuple(kind.name for kind in KINDS if subject in kind.subjects)


def study_of(name: str, domain: typing.Optional[str] = None) -> typing.Optional[Study]:
    """The study a scenario of a kind is listed on, by where its fluid is; None for a kind that has no studies.

    A 'domain:' that is none there is comes to the first: the scenario is listed
    somewhere, and its own run says what is wrong with it.
    """
    studies = BY_NAME[name].studies
    return next((study for study in studies if domain in study.domains), studies[0] if studies else None)


def title(name: str, domain: typing.Optional[str] = None) -> str:
    """What an analysis is called on its own: 'Static FEA', or, by where the fluid is, 'External CFD'.

    A kind of more than one study, asked of no scenario of it, is called what the kind is.
    """
    kind = BY_NAME[name]
    if len(kind.studies) > 1 and domain is None:
        return kind.label
    study = study_of(name, domain)
    return kind.label if study is None else study.title
