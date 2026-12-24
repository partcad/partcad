#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The kinds of analysis there are, and what each is asked of: the one table every end reads.

A kind is a question asked of a design - does it hold, how does it ring, how hot
does it get, what does a fluid do to it - and it is several things at once: a
section an object states its scenarios in, a file type of an implementing
package's 'cae:' section, a 'pc cae' subcommand, a check 'pc qual test' runs, a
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


class Kind(typing.NamedTuple):
    """One kind of analysis.

    'name' is what is typed, everywhere: the section, the 'pc cae' subcommand,
    the check, the file type. 'label' is what is read where there is room for
    words, and 'how' what a sentence says a part is analysed by, or for. 'subjects' are the kinds of
    object that may state it. 'implementation' runs it when nothing says
    otherwise, and is set by the user option 'option' ('caeFeaImplementation').
    'tab' is the tab of the Digital Thread's Analysis group that lists it.
    'module' is what reads its scenarios.
    """

    name: str
    label: str
    how: str
    subjects: typing.Tuple[str, ...]
    implementation: str
    tab: str
    module: str = "partcad.cae"

    @property
    def option(self) -> str:
        """The user configuration's option that says who runs it."""
        return "cae%sImplementation" % self.name.capitalize()


# In the order a reader meets them: the structural pair, then heat, then flow,
# and last how a print comes out, which is about making the part. It is also the
# order the IDE lists them in.
#
# Each default implementation lives in the public PartCAD index, and is the one
# whose answer to 'examples/feature_cae' was measured against the closed form:
# CalculiX for a static stress analysis; Elmer for the two it is alone in
# covering with FEA as well, dynamic and thermal; OpenFOAM for a flow, which is
# the one CalculiX's own CFD solver diverges on. Dawn, for how far a print warps,
# is not among those measured: it is the one that follows the program a filament
# printer runs.
KINDS: typing.Tuple[Kind, ...] = (
    Kind("fea", "Static FEA", "by FEA", (PART,), "//pub/feature/cae/calculix:fea", "fea"),
    Kind("dynamic", "Dynamic FEA", "by Dynamic FEA", (PART,), "//pub/feature/cae/elmer:dynamic", "fea"),
    Kind("thermal", "Thermal FEA", "by Thermal FEA", (PART,), "//pub/feature/cae/elmer:thermal", "fea"),
    Kind("cfd", "CFD", "by CFD", (PART, ASSEMBLY), "//pub/feature/cae/openfoam:cfd", "cfd"),
    Kind(
        "warpage",
        "Warpage",
        "for warpage",
        (PART,),
        "//pub/feature/cae/dawn:warpage",
        "warpage",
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
