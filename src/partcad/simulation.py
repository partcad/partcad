#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Multibody: what a part, an assembly or a scene does in a world, how it is declared and how it runs.

It is one kind of analysis ('partcad_utils.cae_kinds'), and what it is asked is a
scenario like any other's: an object declares them under ``multibody:``, one named
entry each, ``pc cae multibody`` runs them, and the ``multibody`` check of ``pc qual
test`` holds the object to them. They were declared under ``qual: sim:`` before,
with the engine named as ``path:``, and under ``simulate:`` before that; both are
read as the same scenarios ('partcad.qual.config.simulations').

A part says what it *is*. ``multibody:`` is where it says what it is supposed to
*do* -- or, more often, what it is supposed not to do: not fall over, not slide
off, not come apart. That is a claim about the part in a world, so a simulation
is never of a part alone. A scene declares one the same way -- a stack of blocks
is an arrangement, not a product -- and is placed in its world by a ``scene:``
link:

    scene       the world it is placed in, by full path. The subject's own full
                path is assigned to that scene's ``subject`` parameter,
                unconditionally and whatever else the declaration says, which is
                what makes one scene serve every object that names it. Nothing
                is declared for it: a scene is an ordinary object, and this is
                an ordinary parameter of it.
    offset      where in that scene the subject goes, in the scene's frame. It
                is stated here rather than in the scene because it is a fact
                about *this* object -- where its origin sits relative to the
                floor it is meant to stand on -- and the scene is shared.
    implementation
                which engine runs it, by full path; without one, the user's
                ``caeMultibodyImplementation``. An engine is a simulation plugin,
                declared exactly as an export or a render implementation is
                (see 'partcad.output'), in a ``simulation:`` section: a scene
                goes in as a file, JSON carrying ``before`` and ``after`` comes
                out. See 'wrappers/wrapper_simulate.py'. It is always somebody
                else's package -- PartCAD ships no simulator.
    validation  the criteria: expressions over ``before`` and ``after`` that say
                whether what happened is what was supposed to happen (see
                'partcad.validation'). Those two are the **state** of the world
                as the run began and as it ended, in names and units that are
                PartCAD's ('STATE'), so that a criterion means the same whichever
                engine runs it. An engine may report more beside them.
    feature     the feature of the object's ``requirements:`` that this
                simulation demonstrates, by name (or a list of them). Optional,
                and read by nothing that runs the simulation: it is what lets a
                reader of the requirements - the IDE's Requirements tab,
                ``/pc:qual-test`` - see which of them a simulation stands behind
                (see 'partcad.requirements').

``scene`` does not have to be named -- the default is the built-in empty world
holding the subject, which is what "does this part stand up on its own" means
and is most of what anybody asks. Nor does the engine: PartCAD implements none
(see 'output.SIMULATE'), and the default is a package of the public index, as an
analysis's solver is.

What the world is *like* is the scene's to say, not the declaration's: the
gravity in it and the fluid it is filled with (see 'partcad.scene_world'). The
built-in scene states neither -- Earth's gravity as the engine has it, in a
vacuum -- and a package that wants its part simulated under water writes a scene
that says so, the way it would for a fixture to drop the part onto. The one
override is the plugin's: a ``params: {gravity: ...}`` is handed to the plugin
like any other of its parameters and applied over the scene's for that run, so
the order is that, then the scene, then the engine's own default.

Every run also asks the plugin for two pictures of the scene, one before
anything moved and one when the run is over, taken from where the scene is
looked at when it is rendered -- see 'snapshot_request'. They are the one thing
a reader can check a verdict against without reading numbers. And it asks for a
video of the whole run from the same viewpoint, 25 frames a second of simulated
time, at the size this machine's ``simulation.videoResolution`` says -- see
'video_request'. The IDE's Multibody tab plays the video, with the two pictures
as the still it shows until it is played, and shows the pictures side by side
where a plugin recorded no video.

Every run has a wall-clock **budget** (see 'run_budget'), and a run that does
not finish within it is stopped -- with everything it started -- and fails as
'SimulationTimeout'. A plugin that dies instead, or answers with something that
is not an answer, fails as 'SimulationCrash', carrying the end of what it wrote
to standard error. Neither is ever a hang, and neither is cached: only a run
that answered is.

**What a plugin can do.** Before a run that is not answered from the cache, the
plugin is asked what it can do -- its 'caps' api, the way a provider is asked
for its own (see 'plugin_caps_async') -- and the answer decides how the scene is
written for it. One question is asked today: whether its engine applies friction
face by face, which is what lets every face of a part grip with its own
finish's (see 'partcad.face_friction'). A plugin that says so is handed a part
whose faces are finished one by one with a friction per face; any other -- one
that says it applies one per part, and one that does not answer, as every
plugin written before the question does not -- is handed one per part, as every
plugin always was, and the run warns about the parts given one figure where
their faces' finishes state several.

What is deliberately *not* here: PartCAD does not know what a simulation
result means. It exports the scene, starts the plugin, hands the two objects the
plugin produced to the expression the package wrote, and reports what the
expression said. Every judgement in that sentence belongs to the package.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import hashlib
import os
import re
import shutil
import tempfile
import typing

from partcad_utils import cae_kinds, exported_names, expression_sites
from partcad_utils import feed as pc_feed
from partcad_utils import interruption, timeouts
from partcad_utils.utils import resolve_resource_path

from . import cache_artifacts
from . import cae as pc_cae
from . import cae_from
from . import feeds as pc_feeds
from . import logging as pc_logging
from . import object_hash, output
from . import physics as pc_physics
from . import printers, records, request_paths
from . import runtime as pc_runtime
from . import scene_world, shape_envelope, source_key, subject_facts
from . import validation as pc_validation
from . import wrapper
from .process_crash import describe_exit_code
from .qual import config as qual_config

# By name rather than as 'from . import render': the package exports a function
# called 'render' too, and which of the two 'partcad.render' is depends on what
# was imported first.
from .render import VIEWS, resolve_viewport

if typing.TYPE_CHECKING:
    from .context import Context
    from .output import Implementation
    from .project import Project
    from .scene import Scene
    from .shape import Shape

# Where in 'partcad.yaml' a part, an assembly or a scene declares its
# simulations, as a reader of the declaration is told it.
SECTION = "multibody:"

# The state of the world an engine reports, as 'before' and 'after': what each
# has, and in what. A contract, and not the engine's own vocabulary: criteria
# read it, the Digital Thread draws bodies where it puts them and colours the
# ones a criterion is about, and an analysis may be loaded with what it measured.
# An engine reports what it knows; 'missing_of_state' says what of the first
# rows it left out.
STATE = {
    "time": "simulated seconds at the reading",
    "bodies.<name>.pos": "the body's position in the world, [x, y, z] in mm",
    "bodies.<name>.quat": "its orientation in the world, [w, x, y, z]",
    "bodies.<name>.mass": "its mass, in kg",
    "bodies.<name>.com": "its centre of mass in the world, in mm",
    "bodies.<name>.loads": "what acts on it: its weight, its contacts, what each of its joints passes it",
    "joints.<name>.type": "'revolute', 'continuous', 'prismatic', 'ball'...",
    "joints.<name>.pos": "degrees of a turn, mm of a move",
    "joints.<name>.vel": "deg/s, or mm/s",
    "joints.<name>.effort": "what drives it, in N*m or N",
}

# The key of a declaration that names the requirement feature it demonstrates.
FEATURE = "feature"

# The scene a declaration that names none is run in. The engine of one that names
# none is the user configuration's ('caeMultibodyImplementation').
DEFAULT_SCENE = output.BUILTIN_SCENE_PACKAGE + ":subject"

# The parameter every scene used as a simulation scene is handed the subject's
# full path in. Required of the scene: a scene that does not declare it cannot
# place the subject, and running it would silently simulate an empty world.
SUBJECT_PARAMETER = "subject"
# The two a scene may declare beside it, filled in when it does. Optional
# because a scene that hard-codes where and what its subject is (a fixture built
# around one part) is a perfectly good scene.
SUBJECT_KIND_PARAMETER = "subject_kind"
SUBJECT_OFFSET_PARAMETER = "subject_offset"

# The pictures a run is asked to take of the scene, and the file each is written
# to inside the run directory. Named here rather than by the plugin, so that the
# request says where they go and a plugin has nothing to choose.
SNAPSHOTS = ("before", "after")
SNAPSHOT_FORMAT = "png"
SNAPSHOT_FILES = {moment: "snapshot-%s.%s" % (moment, SNAPSHOT_FORMAT) for moment in SNAPSHOTS}

# Where the scene is looked at from when nothing says otherwise: the corner a
# rendered part is drawn from, which is what makes a 3D arrangement read as 3D.
SNAPSHOT_DEFAULT_VIEW = "iso"

# The size of a snapshot when the scene's rendering configuration does not say,
# which is what '//builtin/render' gives a PNG.
SNAPSHOT_DEFAULT_SIZE = 512

# The video of the whole run a plugin is asked to record beside the pictures,
# and the file it goes to inside the run directory: WebM, with VP9 in it -- the
# one pairing every browser plays, including the webview of Visual Studio Code,
# where the IDE plays it, which plays no H.264.
VIDEO_FORMAT = "webm"
VIDEO_FILE = "video." + VIDEO_FORMAT

# Frames a second of simulated time, which is what makes the video play the run
# in real time.
VIDEO_FPS = 25

# Where a simulation plugin says which feed it writes ('partcad_utils.feed'):
# 'feed: poses' on its declaration (docs/design/export-and-render.md, 8). A
# plugin that says so is asked for its poses instead of pictures - PartCAD draws
# the run itself, from any viewpoint, at any size, afterwards (4.2) - and the
# viewpoint and the size leave the question its run is cached under. Reserved
# ('output.SIMULATION_KEYS'): it says how the run is asked for, and is no
# parameter of the plugin.
FEED_KEY = output.FEED_KEY

# How many frames a simulated second a feed is asked for: a video's, so that a
# video drawn from it plays the run in real time.
FEED_RATE = float(VIDEO_FPS)


def feed_of(impl: Implementation):
    """The kind of feed a plugin says it writes, of the kinds there are ('poses', 'mesh'), or None."""
    declared = (getattr(impl, "config", None) or {}).get(FEED_KEY)
    return declared if isinstance(declared, str) and declared in pc_feed.KINDS else None


# The sizes 'simulation.videoResolution' may name, and the one it is when it
# names none: HD.
VIDEO_RESOLUTIONS = {
    "480p": (854, 480),
    "hd": (1280, 720),
    "720p": (1280, 720),
    "fhd": (1920, 1080),
    "1080p": (1920, 1080),
    "qhd": (2560, 1440),
    "1440p": (2560, 1440),
    "4k": (3840, 2160),
    "uhd": (3840, 2160),
    "2160p": (3840, 2160),
}
VIDEO_DEFAULT_RESOLUTION = "hd"

# What 'simulation.videoResolution' says to record no video with. YAML reads a
# bare 'off', 'no' and 'false' as false before PartCAD sees them, which says the
# same.
VIDEO_OFF = ("none", "off", "no", "false", "0")

# The smallest and the largest side a video may have, in pixels: one smaller is
# not a picture of anything, and one larger is no screen's.
VIDEO_MIN_SIDE = 16
VIDEO_MAX_SIDE = 7680

# The key of a scenario that says what a stream does to a body of it (see 'cae_from.forces_async').
AERO = "aero"

# The identity, as the string a scene parameter carries it in. A location
# reaches an ASSY template as text that is substituted into the YAML, so it is
# written the way the YAML would have been written by hand.
IDENTITY_OFFSET = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]

# What a 'validation:' expression may call: 'partcad.validation', which the
# scenarios of an engineering analysis evaluate theirs with too.
VALIDATION_BUILTINS = pc_validation.BUILTINS


class SimulationConfigError(Exception):
    """What a declaration names cannot be found, so nothing could be run.

    No plugin named, a plugin no package declares, a scene that is not there or
    cannot hold a subject, a plugin that names no format to hand the scene over
    in. Each of those is wrong on every machine the package is opened on, and no
    install mends it -- which is the whole of why it is a type of its own:
    `partcad.qual.sim` fails it whatever the machine, while a run that resolved
    and then did not deliver may be the machine's fault (see
    `ImplementationTest._verdict`). The same split `CaeConfigError` and
    `CamConfigError` make for the analyses and the routes.
    """


# The parameter a run's wall-clock budget is stated and handed over under, in
# seconds -- by a declaration's 'params:', by a plugin's own declaration, and in
# the request the plugin is handed. 'wrappers/wrapper_simulate.TIMEOUT_KEY' is
# its twin, and the wrapper is what holds the run to it.
TIMEOUT_KEY = "timeout"

# The key of a plugin's answer that says its budget was spent, carrying the
# seconds; written by the wrapper, never by a plugin.
# 'wrappers/wrapper_simulate.TIMED_OUT_KEY' is its twin.
TIMED_OUT_KEY = "timed_out"

# The budget of a run nothing states one for: the larger of these two -- five
# minutes, and ten wall-clock seconds for every second of simulated time. Five
# minutes is the bound the Gazebo plugin had always waited for its server,
# which covers starting an engine in a container on a cold machine; ten times
# the duration is what keeps a long run from being cut short by it. An engine
# that runs at its real-time factor -- Gazebo's is about one -- needs about the
# duration itself; MuJoCo needs a fraction of it.
DEFAULT_TIMEOUT = 300.0
TIMEOUT_PER_SIMULATED_SECOND = 10.0

# How much longer than the budget PartCAD itself waits before it kills the
# sandbox, in seconds. The wrapper inside the sandbox stops the run when the
# budget is spent and says so (see 'wrappers/wrapper_simulate.py'); this is for
# the run so wedged that the wrapper cannot act -- an interpreter held in native
# code -- and for the time a sandbox takes to hand an answer back.
TIMEOUT_GRACE = 30.0

# How much of what a plugin wrote to standard error a failure carries: the end
# of it, which is where a traceback ends and a crash says what killed it.
STDERR_TAIL_LINES = 30
STDERR_TAIL_CHARACTERS = 4000


# The request key a simulation plugin is asked which api of its own to answer
# under, and the one api asked so far beside the run itself: 'caps', what it can
# do -- the word a provider's capabilities are asked for with (see
# 'plugin_provider.Provider.get_caps'). A request without it is a run.
# 'wrapper_simulate.API_KEY' and 'wrapper_simulate.CAPS_API' are their twins.
API_KEY = "api"
CAPS_API = "caps"

# The answer's key the capabilities are under: '{"success": true, "caps": {...}}'.
# 'wrapper_simulate.CAPS_KEY' is its twin.
CAPS_KEY = "caps"

# How long, in wall-clock seconds, a plugin is given to say what it can do. An
# answer is a dictionary written out of a script, which is a second; this is
# for a plugin written before the question, which takes the request for a run,
# and fails on the scene it is not given -- or, for one that starts something
# first, is stopped -- and is then taken to say nothing.
CAPS_TIMEOUT = 60.0

# What a plugin's capabilities say about friction: how finely its engine applies
# it. A part is every engine's; 'face' is an engine that applies friction to one
# collision element at a time, and 'direction' one that also takes two
# coefficients and a direction to apply the first along. '{"friction": ["part",
# "face", "direction"]}' is a plugin handed a friction per face along and
# across its lay (see 'output.FACE_FRICTION_KEY').
FRICTION_CAP = "friction"
FRICTION_PER_PART = "part"
FRICTION_PER_FACE = "face"
FRICTION_DIRECTION = "direction"


class SimulationTimeout(Exception):
    """A run that did not finish within its budget, and was stopped.

    A failure and not a skip (see `partcad.qual.sim`): a run that hangs is a
    defect -- in the plugin, in the model it was handed, or in how long the
    package says the run takes -- and calling it unanswered would report it as
    checked. The message names the plugin, the budget and where the budget came
    from, and how to raise it; the object and the simulation are named by
    whoever reports it.
    """

    def __init__(self, message: str, budget: float, plugin: str):
        super().__init__(message)
        self.budget = budget
        self.plugin = plugin


class SimulationCrash(Exception):
    """A plugin that ended without an answer: an exit status, a signal, or output that is not one.

    Carries the end of what it wrote to standard error, which is what says why.
    """

    def __init__(self, message: str, exitcode=None):
        super().__init__(message)
        self.exitcode = exitcode


class MultibodyConditions:
    """What one scenario is asked under: the world, and where in it the object goes.

    What 'cae.AnalysisConfig' is to the analyses of a solid, for whatever reads
    a scenario's conditions without knowing which kind it is of.
    """

    remesh = None
    gravity = None
    domain = None
    interfaces: list = []

    def __init__(self, declaration: "SimulationDeclaration"):
        self.analysis = declaration.analysis
        self.name = declaration.name
        self.label = declaration.label
        self.desc = declaration.desc
        self.features = list(declaration.features)
        self.implementation = declaration.implementation
        self.params = dict(declaration.params)
        self.validation = declaration.validation
        self.scene = declaration.scene
        self.offset = declaration.offset
        self.aero = declaration.aero

    def reads(self) -> set:
        """What of 'cae.READS' an engine has to read to answer it."""
        return {AERO} if self.aero is not None else set()

    def to_data(self) -> dict:
        stated = {AERO: copy.deepcopy(self.aero)} if self.aero is not None else {}
        return {"analysis": self.analysis, "scene": self.scene, "offset": copy.deepcopy(self.offset), **stated}


class SimulationDeclaration(pc_cae.Scenario):
    """One scenario of an object's ``multibody:`` section, normalized.

    ``qual: sim:`` and ``simulate:`` entries are read as one: ``path:`` and
    ``simulation:`` there are what ``implementation:`` is here.
    """

    def __init__(
        self,
        name: str,
        config: dict,
        subject: str = cae_kinds.PART,
        spelling: typing.Optional[str] = None,
    ):
        # What is wrong with one that is not a mapping, for the run of it to say.
        self.malformed: typing.Optional[str] = None
        if config and not isinstance(config, dict):
            # A declaration that is not a mapping - most often a section written
            # as one unnamed simulation, which is not a form PartCAD has. Read
            # as empty and reported, so that it fails saying what is wrong with
            # it rather than on an attribute of a string.
            self.malformed = (
                "The simulation '%s' is not a mapping of settings: '%s' is a section of named scenarios"
                % (
                    name,
                    SECTION,
                )
            )
            pc_logging.error(self.malformed)
            config = {}
        config = config or {}
        self.simulation: typing.Optional[str] = None
        super().__init__(pc_cae.MULTIBODY, name, config, subject=subject)
        self.scene = config.get("scene") or DEFAULT_SCENE
        # The section it is in says how it names its engine: 'multibody:' takes no
        # 'path:', which is how the spellings before it do, and they no
        # 'implementation:'. Read as whichever was meant it would be a third
        # spelling; passed over, it would run in another engine than it names.
        if spelling is None:
            spelling = qual_config.QUAL_SIM if qual_config.PATH in config else qual_config.MULTIBODY
        key = pc_cae.IMPLEMENTATION if spelling == qual_config.MULTIBODY else qual_config.PATH
        for other in (pc_cae.IMPLEMENTATION, qual_config.PATH, qual_config.LEGACY_SIMULATION):
            if other != key and config.get(other) is not None and self.malformed is None:
                self.malformed = "'%s: %s:' does not take '%s:': name the engine that runs it as '%s:'" % (
                    spelling,
                    name,
                    other,
                    qual_config.ENGINE_KEYS[spelling],
                )
        # None is the user configuration's to say: see 'engine_of'.
        self.simulation = config.get(key) or None
        self.offset = normalize_offset(config.get("offset"), name)
        # What a stream does to a body of it, as another scenario has it: '{from: cfd/polar}'.
        self.aero = config.get(AERO)
        # The table that comes to, once it has been asked: on the copy a run is made with.
        self.forces: typing.Optional[dict] = None
        # And which answer it is of, as 'cae_from.said_of' says it.
        self.made_of: list = []

    # Who runs it, by the name every other scenario has it under. A run that is
    # asked of another engine sets 'simulation' on a copy.
    @property
    def implementation(self) -> typing.Optional[str]:
        return self.simulation

    @implementation.setter
    def implementation(self, value) -> None:
        self.simulation = value

    def conditions(self) -> MultibodyConditions:
        """What it is asked under.

        Raises:
            CaeConfigError: it is not a mapping, or its criteria are not ones.
        """
        if self.malformed:
            raise pc_cae.CaeConfigError(self.malformed)
        if self.validation:
            _criteria, problem = pc_validation.parse(self.validation, "'%s: %s:'" % (self.label, pc_cae.VALIDATION))
            if problem:
                raise pc_cae.CaeConfigError(problem)
        if self.aero is not None:
            what = "'%s: %s:'" % (self.label, AERO)
            if not cae_from.is_from(self.aero):
                raise pc_cae.CaeConfigError(
                    "%s is another scenario's to say, as '{from: cfd/polar}'; got %r" % (what, self.aero)
                )
            cae_from.read(self.aero, what, whole=True)
        return MultibodyConditions(self)

    def to_dict(self) -> dict:
        """What a listing says about it, with the world it is run in."""
        return {**super().to_dict(), "scene": self.scene, "offset": copy.deepcopy(self.offset)}

    def __repr__(self) -> str:
        return "<dynamics %s: %s in %s>" % (self.name, self.simulation or "the default engine", self.scene)


class SimulationResult:
    """What one run produced, and what the validation made of it."""

    def __init__(self, declaration: SimulationDeclaration, object_name: str):
        self.declaration = declaration
        self.object_name = object_name
        # None when nothing was validated - either the declaration states no
        # expression, or the run never got far enough to evaluate one.
        self.passed: typing.Optional[bool] = None
        self.result: typing.Optional[dict] = {}
        self.error: typing.Optional[str] = None
        # The pictures the plugin took, as absolute paths keyed by the moment
        # each is of ('before', 'after'). Empty when it took none -- a plugin
        # that predates them, or one that could not draw on this machine.
        self.snapshots: typing.Dict[str, str] = {}
        # The video of the run the plugin recorded, as an absolute path; None
        # when it recorded none, for the same reasons, or none was asked for.
        self.video: typing.Optional[str] = None

        # The four below are for a caller that has to say *why*, and are kept
        # out of 'to_dict()' -- which is what 'pc qual test --simulation --json' prints, and which
        # is unchanged by them.
        #
        # What the run raised, beside 'error', which is only its text: whether
        # it was the declaration's fault ('SimulationConfigError') or the
        # machine's ('runtime.SandboxUnavailable') is a question of its type.
        self.exception: typing.Optional[BaseException] = None
        # The plugin, once it resolved. None means the run never got as far as
        # knowing who would have run it.
        self.plugin: typing.Optional[output.Implementation] = None
        # Why the 'validation:' could not be evaluated, when that is why it
        # failed: a syntax error, or an expression that raised. None when it was
        # evaluated -- including to False, which is a verdict and not a problem.
        self.problem: typing.Optional[str] = None
        # What the 'validation:' made of the run, criterion by criterion, as
        # 'partcad.validation.judge' says it; None when none is stated, and when
        # the run never got as far as being judged.
        self.verdict: typing.Optional[dict] = None
        # The key the run's answer was looked up and stored under in the
        # artifact cache, or None when it had none. A caller that remembers
        # something derived from the run -- 'pc qual test''s verdict -- may only do
        # so when there was one (see 'question_key_async').
        self.artifact_key: typing.Optional[str] = None
        # Which answers of other scenarios it was run with ('cae_from.said_of').
        self.made_of: list = []
        # The pictures the run was asked for, and from where ('snapshot_request'),
        # or None when it never got that far. What the IDE's Multibody tab shows
        # as the viewpoint the pictures beside it were taken from.
        self.snapshot: typing.Optional[dict] = None
        # Asked from the cache alone ('run_async', 'cached_only') and not there:
        # nothing ran, and 'recorded' is the viewpoints a run of the same
        # question is cached from, each as 'snapshot_request' says one.
        self.uncached = False
        self.recorded: typing.List[dict] = []
        # The run's record - its directory, which is the run directory - or
        # None when it never got that far; and the types the plugin kept in it
        # for an export, by its manifest (see 'partcad.records'). Where the
        # directory is is this machine's, and in no answer to a client.
        self.record: typing.Optional[str] = None
        self.kept: typing.List[str] = []
        # Why the run is not to be trusted, as its engine says it ('findings_of').
        self.findings: list = []
        # What the readings of the run leave out of the state every
        # engine is to report ('STATE'), as a sentence; None for nothing.
        self.state_problem: typing.Optional[str] = None
        # What was simulated, and as which kind: what a run whose plugin wrote
        # its poses is drawn of afterwards ('partcad.run_render').
        self.subject = None
        self.kind: typing.Optional[str] = None
        # The engine asked to run it, as it is named: the declaration's own, or
        # the configured one; None where neither names any.
        self.engine: typing.Optional[str] = declaration.simulation

    @property
    def name(self) -> str:
        return self.declaration.name

    @property
    def failed(self) -> bool:
        """Whether this run is a failure the command should exit non-zero on."""
        return self.error is not None or self.passed is False

    @property
    def misconfigured(self) -> bool:
        """Whether this run failed on what the declaration names, before anything ran."""
        return isinstance(self.exception, SimulationConfigError)

    @property
    def plugin_name(self) -> str:
        """The plugin as a full path, or as the declaration wrote it if it never resolved."""
        if self.plugin is not None and self.plugin.project is not None:
            return "%s:%s" % (self.plugin.project.name, self.plugin.format_name)
        return str(self.declaration.simulation or "the default engine")

    def to_dict(self) -> dict:
        return {
            "object": self.object_name,
            "simulation": self.name,
            "scene": self.declaration.scene,
            # As it is declared, else the engine that ran it: the configured one.
            "plugin": self.declaration.simulation or self.engine,
            # One text whatever its form, as every client released reads it...
            "validation": pc_validation.text_of(self.declaration.validation),
            "passed": self.passed,
            # ...and what became of each criterion of it.
            "verdict": self.verdict,
            "error": self.error,
            "result": self.result,
            "snapshots": dict(self.snapshots),
            "video": self.video,
            "kept": list(self.kept),
        }


def declared_features(value) -> list:
    """The feature names a declaration's ``feature:`` gives, as a list.

    One name or several; anything else names none. Whether each is a feature
    the object's requirements declare is 'partcad.requirements' to say, since
    that is where the features are.
    """
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str) and item]
    return []


def normalize_offset(offset, name: str) -> list:
    """A declared ``offset:`` as PartCAD's packed location, or the identity.

    Reported and defaulted rather than raised on: an offset that is written
    wrongly puts the subject in the wrong place, which is a thing the person
    who wrote it can see and correct, while refusing to run tells them less.
    """
    if offset is None:
        return copy.deepcopy(IDENTITY_OFFSET)
    try:
        translation, axis, angle = offset
        packed = [
            [float(v) for v in translation],
            [float(v) for v in axis],
            float(angle),
        ]
        if len(packed[0]) != 3 or len(packed[1]) != 3:
            raise ValueError("a location needs three numbers of translation and three of axis")
        return packed
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.error("The 'offset' of the simulation '%s' is not a location: %s" % (name, e))
        return copy.deepcopy(IDENTITY_OFFSET)


def declared(config: dict, subject: str = cae_kinds.PART, shape: typing.Optional[Shape] = None) -> list:
    """The simulations an object declares, in the order they are declared: 'multibody:', then the older spellings.

    A mapping of names to declarations, which is what every other named section
    of 'partcad.yaml' is - 'export:', 'render:', 'simulation:'. There is
    deliberately no unnamed single-declaration short form: telling one from the
    other means guessing from which keys are present, and the name is not
    ceremony - it is what '-f' selects, what the report prints beside the
    verdict, and what names the directory a run's scene is written to.

    'shape' is the object they are of, over whose parameters its conditions may
    be said ('partcad.scenario_expressions'); without one they are as written.
    """
    from . import requirements, scenario_expressions

    found = []
    for each in qual_config.stated_simulations(config or {}):
        entry, problem = each.entry or {}, None
        if shape is not None:
            entry, problem = scenario_expressions.worked_out(
                pc_cae.MULTIBODY, entry, lambda: requirements.expression_values(shape)
            )
        if problem:
            # The run of it says so, and nothing else is made of what was not worked out.
            entry = {
                key: value
                for key, value in entry.items()
                if key not in expression_sites.CONDITION_KEYS[pc_cae.MULTIBODY]
            }
        declaration = SimulationDeclaration(each.name, entry, subject, each.spelling)
        if problem:
            declaration.malformed = "'%s:' %s" % (declaration.label, problem)
        found.append(declaration)
    return found


def of_shape(shape: Shape) -> list:
    """The simulations a shape declares, through whatever it resolves to.

    'get_final_config()' rather than 'config', so that an alias and an enrich
    answer for what they point at - the same reading 'shape_config.final_config'
    does, and for the same reason.
    """
    from .shape_config import final_config

    config = final_config(shape)
    qual_config.warn_old_simulations(
        getattr(shape, "project_name", None) or "this package", qual_config.old_spellings(config)
    )
    return declared(config, getattr(shape, "kind", None) or cae_kinds.PART, shape)


def engine_of(ctx: Context, declaration: SimulationDeclaration) -> typing.Tuple[str, bool]:
    """Who runs a scenario, as '(<package>:<name>, whether the scenario itself says so)'.

    The user configuration's 'caeMultibodyImplementation' for one that names
    none. The context's configuration rather than this process's, for the reason
    'Shape._analysis_implementation' gives.
    """
    if declaration.simulation:
        return declaration.simulation, True
    configured = str(ctx.user_config.cae_implementation(pc_cae.MULTIBODY) or "").strip()
    if not configured:
        raise SimulationConfigError(
            "the simulation '%s' names no engine to run it ('implementation:'), and none is configured: set "
            "'caeMultibodyImplementation' in the user configuration" % declaration.name
        )
    return configured, False


# ---------------------------------------------------------------------------
# Resolving what a declaration names
# ---------------------------------------------------------------------------


def resolve_plugin(ctx: Context, package_name: str, spec: str):
    """The 'output.Implementation' of the simulation plugin 'spec' names.

    A plugin is addressed by full path (``<package>:<name>``) rather than by
    name alone, which is what separates it from an export or a render format:
    those are file *types*, and a package configuring one is configuring the way
    that type is written for itself. A simulation is not a type of anything -
    "mujoco" is a program - so the declaration says whose it is.
    """
    plugin_package, plugin_name = resolve_resource_path(package_name, spec)
    project = ctx.get_project(plugin_package)
    if project is None:
        raise SimulationConfigError(
            "The package implementing the simulation '%s' is not found: %s. "
            "Add it to this package's 'dependencies:', or name another one." % (spec, plugin_package)
        )
    if getattr(project, "broken", False):
        # A package that failed to load answers every question about itself
        # with nothing, so without this the sentence below would say it declares
        # no simulations at all -- sending the reader to a file that was never
        # read. The reason is already in the log; what is worth saying here is
        # that this is why the simulation is not running. The same note
        # 'Shape._analysis_implementation' makes for a solver.
        raise SimulationConfigError(
            "The package implementing the simulation '%s' did not load: %s. "
            "The reason is reported above; a dependency that could not be fetched is the usual one."
            % (spec, project.name)
        )

    section = project.config_obj.get(output.SIMULATE) or {}
    # 'render:' and 'export:' are the file types of a run, nested here, and no
    # plugin (see 'partcad.record_render').
    config = section.get(plugin_name) if plugin_name not in output.NESTED_KEYS else None
    if config is None:
        raise SimulationConfigError(
            "The package '%s' declares no simulation '%s'. It declares: %s"
            % (plugin_package, plugin_name, ", ".join(sorted(output.format_names(section))) or "none")
        )

    config = output.stamp(output.normalize(config), plugin_package)
    return output.Implementation(output.SIMULATE, plugin_name, config, project)


def scene_parameters(
    ctx: Context, scene_package: str, scene_name: str, declaration: SimulationDeclaration, subject: str, kind: str
) -> dict:
    """The parameter values the simulation scene is asked for.

    ``subject`` always, because that is what a simulation scene is for and a
    scene that cannot take it is not one. The other two only when the scene
    declares them: a scene written around one particular fixture may well say
    where the subject goes itself, and handing it a parameter it never declared
    is an error rather than an override.
    """
    project: typing.Optional["Project"] = ctx.get_project(scene_package)
    if project is None:
        raise SimulationConfigError("The package holding the simulation scene is not found: %s" % scene_package)
    config = project.get_scene_config(scene_name)
    if config is None:
        raise SimulationConfigError("The simulation scene is not found: %s:%s" % (scene_package, scene_name))

    parameters = config.get("parameters") or {} if isinstance(config, dict) else {}
    if SUBJECT_PARAMETER not in parameters:
        raise SimulationConfigError(
            "The scene '%s:%s' declares no '%s' parameter, so it cannot hold the object being simulated"
            % (scene_package, scene_name, SUBJECT_PARAMETER)
        )

    params = {SUBJECT_PARAMETER: subject}
    if SUBJECT_KIND_PARAMETER in parameters:
        params[SUBJECT_KIND_PARAMETER] = kind
    if SUBJECT_OFFSET_PARAMETER in parameters:
        params[SUBJECT_OFFSET_PARAMETER] = format_offset(declaration.offset)
    elif declaration.config.get("offset") is not None:
        pc_logging.warning(
            "The scene '%s:%s' declares no '%s' parameter, so the 'offset' of the simulation '%s' is ignored"
            % (scene_package, scene_name, SUBJECT_OFFSET_PARAMETER, declaration.name)
        )
    return params


def format_offset(offset) -> str:
    """A packed location as the seven numbers a scene parameter carries.

    Not as the bracketed, comma-separated form a location is written in
    everywhere else, and the reason is a rule of PartCAD's own: a parameter
    value has to be spellable in an instance name ("scene;subject_offset=..."),
    where ',', ';' and '=' are the separators -- which is why the configuration
    schema refuses a string default carrying one (see 'parameter-default').
    Seven whitespace-separated numbers say exactly the same thing and carry
    none of them; the scene's template puts the brackets back.
    """
    translation, axis, angle = offset
    return " ".join("%g" % float(value) for value in list(translation) + list(axis) + [angle])


def run_directory(ctx: Context, object_name: str, simulation_name: str) -> str:
    """Where one run's scene file, its meshes and whatever the plugin writes go.

    Under PartCAD's own state directory, for the reason every other generated
    file is: a simulation is derived data and running one must not drop files
    into the user's source tree. Stable per (object, simulation), so a rerun
    replaces the previous one instead of accumulating (see 'run_async', which
    empties it first). A run made while another still has it is given one beside
    it ('records.own').
    """
    digest = hashlib.sha256(("%s\0%s" % (object_name, simulation_name)).encode("utf-8")).hexdigest()[:16]
    directory = os.path.join(ctx.user_config.internal_state_dir, "simulate", digest)
    os.makedirs(os.path.dirname(os.path.dirname(directory)), exist_ok=True)
    # Not the directory itself: the caller empties it through no link, and
    # says so where a link or a file was in its place ('records.empty') - the
    # plugin's container has the state directory mounted.
    return directory


# ---------------------------------------------------------------------------
# The pictures of a run
# ---------------------------------------------------------------------------


def snapshot_request(
    ctx: Context, scene: Scene, viewport: typing.Optional[dict] = None, own: typing.Optional[dict] = None
) -> dict:
    """What the plugin is asked to draw of the scene, and from where.

    The camera is the one the scene is *rendered* from: ``viewport_origin`` and
    ``viewport_up`` of its ``render: png:`` configuration, read exactly as
    ``pc render -t png`` reads them -- the scene's own over its package's (see
    'Shape.output_getopts') -- so that a package that has said how its world is
    best looked at has said it once, for both. Nothing said anywhere is the
    corner a rendered part is drawn from (``render.VIEWS["iso"]``), and the size
    is the PNG's.

    ``viewport_origin`` names a direction, as it does for a render: the picture
    looks from there towards the middle of the scene, and is scaled to fit. A
    plugin that frames both pictures alike -- on everything either of them
    holds -- is one whose "after" can be read against its "before" at a glance.

    ``files`` says where each picture goes, relative to the run directory the
    plugin is handed as ``path``; see 'collect_snapshots' for what is done with
    what the plugin reports.

    'own' is where the simulation's own ``render:`` says it is looked at from
    ('record_render.own_viewpoint'), over the scene's (specification 15, review
    E2 of the N re-check); 'viewport' overrides both for one run, as
    'render.resolve_viewport' answers - ``viewport_origin`` and ``viewport_up``,
    either or both: what the IDE's Multibody tab sends when its viewpoint is
    moved. Both are part of the question a run is cached under, as everything
    here is.
    """
    options = _scene_camera(ctx, scene)
    if own:
        # The simulation's own word, whole: both keys of where it said, or none.
        options = {key: value for key, value in dict(options).items() if key not in VIEWPOINT_KEYS}
        options.update({key: value for key, value in own.items() if value is not None})
    if viewport:
        options = dict(options)
        options.update({key: value for key, value in viewport.items() if value is not None})
    default_origin, default_up = VIEWS[SNAPSHOT_DEFAULT_VIEW]
    try:
        viewport = resolve_viewport(
            viewport_origin=options.get("viewport_origin") or default_origin,
            viewport_up=options.get("viewport_up") or default_up,
        )
    except ValueError as e:
        pc_logging.warning(
            "The scene %s:%s is rendered from a viewpoint that cannot be used for the snapshots of a "
            "simulation (%s); using the '%s' view" % (scene.project_name, scene.name, e, SNAPSHOT_DEFAULT_VIEW)
        )
        viewport = resolve_viewport(view=SNAPSHOT_DEFAULT_VIEW)

    width, height = _picture_size(options)
    return {
        "format": SNAPSHOT_FORMAT,
        "files": dict(SNAPSHOT_FILES),
        "width": _size(width),
        "height": _size(height),
        "viewport_origin": viewport["viewport_origin"],
        "viewport_up": viewport["viewport_up"],
    }


def _picture_size(options):
    """The PNG's 'width' and 'height', each overriding its side of its 'size' when that is '<w>x<h>' or [w, h].

    A 'size' that names a place ('reels', 'square') is the render's to resolve
    ('//builtin/render/render_raster.py'), and a snapshot is the default size.
    """
    width, height = None, None
    size = options.get("size")
    if isinstance(size, str) and "x" in size.lower():
        parts = size.lower().split("x")
        if len(parts) == 2:
            width, height = parts
    elif isinstance(size, (list, tuple)) and len(size) == 2:
        width, height = size
    return options.get("width", width), options.get("height", height)


def _size(value) -> int:
    """A snapshot's width or height, in pixels."""
    try:
        size = int(value)
    except (TypeError, ValueError):
        return SNAPSHOT_DEFAULT_SIZE
    return size if size > 0 else SNAPSHOT_DEFAULT_SIZE


def collect_snapshots(directory: str, result: dict, object_name: str, simulation_name: str) -> dict:
    """The pictures the plugin says it took, as absolute paths, by moment.

    A plugin reports them under ``snapshots``, each as the name of a file in the
    run directory: ``{"before": "snapshot-before.png", "after": ...}``. Only the
    ones that are there are kept; one that names a file outside the directory or
    a file that does not exist is reported and left out rather than handed to
    somebody who will try to open it. A plugin that reports none has taken none,
    which is not a failure: the verdict does not depend on a picture.
    """
    reported = result.get("snapshots") if isinstance(result, dict) else None
    if not reported:
        return {}
    if not isinstance(reported, dict):
        pc_logging.warning(
            "%s: the simulation '%s' reported 'snapshots' that are not a mapping of moments to files"
            % (object_name, simulation_name)
        )
        return {}

    found = {}
    for moment, name in reported.items():
        path = _reported_file(directory, name, "a '%s' snapshot" % moment, object_name, simulation_name)
        if path is not None:
            found[str(moment)] = path
    return found


def collect_video(directory: str, result: dict, object_name: str, simulation_name: str) -> typing.Optional[str]:
    """The video the plugin says it recorded, as an absolute path, or None.

    Reported under ``video`` as the name of a file in the run directory, and
    kept on the terms 'collect_snapshots' keeps a picture on. None is not a
    failure either: a plugin that predates videos, or could not make one on
    this machine, has run the simulation all the same.
    """
    reported = result.get("video") if isinstance(result, dict) else None
    if not reported:
        return None
    return _reported_file(directory, reported, "a video", object_name, simulation_name)


def _reported_file(directory: str, name, what: str, object_name: str, simulation_name: str) -> typing.Optional[str]:
    """The file a plugin reported writing into its run directory, as an absolute path -- if it did.

    One that names a file outside the directory, or one that is not there, is
    reported and answered with None. 'directory' is the run's directory as it is
    held open ('records.Opened'): the file is looked for in it through no link
    at any step, never by its path, and read back the same way ('record_name').
    """
    if not isinstance(name, str) or not name:
        return None
    relative = name.replace("\\", "/")
    while relative.startswith("./"):
        relative = relative[2:]
    if os.path.isabs(name) or any(part in ("", ".", "..") for part in relative.split("/")):
        pc_logging.warning(
            "%s: the simulation '%s' reported %s outside its run directory: %s"
            % (object_name, simulation_name, what, name)
        )
        return None
    reason = exported_names.problem(relative)
    if reason is not None:
        pc_logging.warning(
            "%s: the simulation '%s' reported %s by a name no file of its record can have (%s): %s"
            % (object_name, simulation_name, what, reason, name)
        )
        return None
    if not records.is_kept_file(directory, relative):
        pc_logging.warning(
            "%s: the simulation '%s' reported %s it did not write: %s" % (object_name, simulation_name, what, name)
        )
        return None
    return os.path.join(str(directory), *relative.split("/"))


def record_name(record, path: str) -> typing.Optional[str]:
    """The '/'-separated name in the run's record of a file 'collect_snapshots' or 'collect_video' answered; None if none.

    What reads such a file back reads it through the record as it is held open
    ('records.open_kept'), never by the path, which is for whoever looks.
    """
    if record is None or not path:
        return None
    relative = os.path.relpath(path, str(record))
    if relative.startswith(os.pardir) or os.path.isabs(relative):
        return None
    return relative.replace(os.sep, "/")


# ---------------------------------------------------------------------------
# The video of a run
# ---------------------------------------------------------------------------


def video_resolution(value) -> typing.Optional[typing.Tuple[int, int]]:
    """'simulation.videoResolution' as (width, height) in pixels, or None for no video.

    Unset is HD. A name of 'VIDEO_RESOLUTIONS'; a height alone ('1080', or
    '1080p' when it is not one of the names), sixteen by nine; a width and a
    height ('1600x900'); or one of 'VIDEO_OFF', or false, for none. Each side is
    made even, which is what a video's colour is halved by, and has to be
    between 'VIDEO_MIN_SIDE' and 'VIDEO_MAX_SIDE'. Anything else raises
    ValueError, saying what is wrong with it.
    """
    if value is None or value is True or (isinstance(value, str) and not value.strip()):
        return VIDEO_RESOLUTIONS[VIDEO_DEFAULT_RESOLUTION]
    if value is False:
        return None
    if isinstance(value, (int, float)):
        text = "%g" % value
    elif isinstance(value, str):
        text = value.strip().lower()
    else:
        raise ValueError("is not a size")
    if text in VIDEO_OFF:
        return None
    if text in VIDEO_RESOLUTIONS:
        return VIDEO_RESOLUTIONS[text]
    match = re.fullmatch(r"(\d+)\s*[x\u00d7*]\s*(\d+)", text)
    if match:
        width, height = int(match.group(1)), int(match.group(2))
    else:
        match = re.fullmatch(r"(\d+)p?", text)
        if not match:
            raise ValueError(
                "is not a size: name one of %s, a height, '<width>x<height>', or 'none'"
                % ", ".join(sorted(VIDEO_RESOLUTIONS))
            )
        height = int(match.group(1))
        width = int(round(height * 16 / 9.0))
    width -= width % 2
    height -= height % 2
    for side in (width, height):
        if not VIDEO_MIN_SIDE <= side <= VIDEO_MAX_SIDE:
            raise ValueError("has a side of %d pixels, and a side is %d to %d" % (side, VIDEO_MIN_SIDE, VIDEO_MAX_SIDE))
    return width, height


# The values of 'simulation.videoResolution' already said to make no sense, so
# that a run of every simulation in a tree says so once rather than once a run.
_REPORTED_RESOLUTIONS: typing.Set[str] = set()


def video_request(ctx: Context, snapshot: dict) -> typing.Optional[dict]:
    """What the plugin is asked to record of the whole run, or None for nothing.

    A video at the size this machine's ``simulation.videoResolution``
    (``PC_SIMULATION_VIDEO_RESOLUTION``) says -- HD unless it says otherwise,
    and nothing at all when it says 'none' -- at 'VIDEO_FPS' frames a second of
    simulated time, which plays the run in real time. It is taken from where
    the pictures are taken from, ``snapshot``'s viewpoint, so that it starts
    and ends on what they show; see 'snapshot_request'.

    The size is the machine's to say rather than the package's: it is about the
    screen the video is watched on and the time a run may spend drawing it, not
    about the simulation. A setting that cannot be read is reported, once, and
    the video recorded in HD.

    ``file`` says where it goes, relative to the run directory, as for the
    pictures; see 'collect_video' for what is done with what the plugin reports.
    """
    configured = getattr(getattr(ctx, "user_config", None), "simulation_video_resolution", None)
    try:
        size = video_resolution(configured)
    except ValueError as e:
        if str(configured) not in _REPORTED_RESOLUTIONS:
            _REPORTED_RESOLUTIONS.add(str(configured))
            pc_logging.warning(
                "'simulation.videoResolution' (PC_SIMULATION_VIDEO_RESOLUTION) is %r, which %s; the videos of "
                "simulations are recorded in %s" % (configured, e, VIDEO_DEFAULT_RESOLUTION.upper())
            )
        size = VIDEO_RESOLUTIONS[VIDEO_DEFAULT_RESOLUTION]
    if size is None:
        return None
    width, height = size
    return {
        "format": VIDEO_FORMAT,
        "file": VIDEO_FILE,
        "fps": VIDEO_FPS,
        "width": width,
        "height": height,
        "viewport_origin": list(snapshot["viewport_origin"]),
        "viewport_up": list(snapshot["viewport_up"]),
    }


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


# What may be simulated: what may declare 'multibody:', and what a simulation
# scene's 'subject_kind' parameter may be told the subject is - which is also
# the key the scene's ASSY link names it with ('part:', 'assembly:', 'scene:').
SUBJECT_KINDS = ("part", "assembly", "scene")


def subject_kind(shape: Shape) -> typing.Optional[str]:
    """What a shape is as the subject of a simulation, or None if it cannot be one.

    A part, an assembly or a scene: those are what declare ``multibody:``. A
    scene is a subject like the others -- a stack of blocks is an arrangement
    rather than a product, so it is a scene, and it is still a thing that can
    be claimed to stand -- and it is simulated as the subject *of* a scene, the
    default world or another one, whose link places it with ``scene:`` (see
    docs/design/simulation.md, section 7). Asked of the shape's own ``kind``
    rather than of its class, because a scene *is* an assembly in the class
    hierarchy and what is placed has to be told apart from it.
    """
    kind = getattr(shape, "kind", None)
    return kind if kind in SUBJECT_KINDS else None


async def run_async(
    ctx: Context,
    shape,
    kind: str,
    declaration: SimulationDeclaration,
    report: bool = True,
    plugin: typing.Optional[str] = None,
    viewport: typing.Optional[dict] = None,
    impl_params: typing.Optional[dict] = None,
    listener: typing.Optional[pc_feeds.Listener] = None,
    fresh: bool = False,
    cached_only: bool = False,
    viewpoints_only: bool = False,
) -> SimulationResult:
    """Run one declared simulation of one object and validate what came back.

    Never raises: whatever went wrong is on the result, as text in ``error``
    and as the exception itself in ``exception``.

    ``report`` is whether this says what came of the run, at the level the
    outcome deserves -- ``ERROR`` for a run that failed or did not validate.
    ``pc qual test --simulation`` asks it to, because those lines are its verdict. ``pc qual test`` does
    not, because its verdict is the check's to write: a check that decides a
    failed run was the machine's fault and *skips* it cannot have had an
    ``ERROR`` logged in its name already, since any ``ERROR`` is what makes
    ``pc`` exit non-zero. Unreported, the same lines go to ``DEBUG``.

    ``plugin`` runs it with another simulation plugin than the one it names
    ('pc qual test --simulation --plugin', the IDE's "Simulated by"), as '<package>:<name>'
    resolved the way the declaration's own would be: everything else the
    declaration says -- the scene, the offset, the parameters, the validation
    -- is asked of that plugin instead. It is a different question, so it is
    cached as one.

    ``viewport`` takes the pictures from somewhere else than the scene says
    (see 'snapshot_request'), and is a different question too.

    A plugin that writes a poses feed ('feed_of') is asked for it instead of
    pictures: its frames land in the cache as it runs ('partcad.feeds'), and
    ``listener`` is told of each batch and of the end - a live video, a client's
    events. Its question leaves the viewpoint and the size out: PartCAD draws
    the run itself. ``fresh`` runs it whatever the cache holds of the answer:
    what a render asks for whose frames the cache no longer holds.

    ``cached_only`` runs nothing: the answer is the cache's, or the result says
    it is not there ('uncached') and from which viewpoints a run of the same
    question is cached ('recorded') - what 'pc qual sim render' asks before a
    viewpoint is served, refused or run (specification 13; the review of T,
    U3). ``viewpoints_only`` asks that alone, reading nothing back - the answer
    is 'uncached' whether or not it is cached, with 'recorded' and 'snapshot',
    where it would be recorded from. Every run recorded from a viewpoint is
    listed under its question without one ('_note_viewpoint'), whether it ran
    or was read back.
    """
    if plugin:
        declaration = copy.copy(declaration)
        declaration.simulation = plugin
    object_name = "%s:%s" % (shape.project_name, shape.name)
    result = SimulationResult(declaration, object_name)
    result.subject, result.kind = shape, kind
    say_error = pc_logging.error if report else pc_logging.debug
    say_info = pc_logging.info if report else pc_logging.debug
    made = shape

    # The run's directory is this run's alone, and in use - 'pc system prune'
    # leaves it - until this returns, or until whoever asked for it has read it
    # ('records.own').
    with (
        pc_logging.Action("Simulate", shape.project_name, "%s/%s" % (shape.name, declaration.name)),
        contextlib.ExitStack() as holds,
    ):
        try:
            if not declaration.malformed:
                result.engine = engine_of(ctx, declaration)[0]
            impl = _resolve_plugin_of(ctx, shape, declaration)
            assert impl.project is not None  # 'resolve_plugin' names it
            result.plugin = impl
            # '-I'/'--impl-param': parameters of the plugin for this run, read
            # as the plugin declares each, and refused when it declares none of
            # that name - before anything is exported or run.
            run_params = {}
            if impl_params:
                run_params = params_given(ctx, shape, declaration, impl_params)
            scene = await _scene_as_made_async(ctx, shape, kind, declaration)
            if declaration.validation:
                # What a criterion reads of the object is read of what is simulated: a print weighs what its printer laid.
                made = await _as_made_async(ctx, shape, object_name)
            # The gravity the scene states and the fluid it is filled with,
            # worked out before anything is exported: a medium nothing answers
            # to is a mistake in the declaration, and saying so here says it
            # with the scene's name on it instead of as a file that was never
            # written. The same facts are what the exporter is handed, and part
            # of what the answer is cached under -- see '_artifact_hash'.
            await scene.prepare_async()
            world = scene.world_facts(ctx)
            unread = scene_world.unread_by(
                scene_world.needs(world),
                impl.reads,
                "the scene '%s:%s'" % resolve_resource_path(shape.project_name, declaration.scene),
                "%s:%s" % (impl.project.name, impl.format_name),
            )
            if unread:
                # An answer from it would be of another world, and would not say so.
                raise SimulationConfigError(unread)
            if declaration.aero is not None:
                try:
                    # A look at what is there runs nothing, and neither does what the run is made of.
                    looking = cached_only or viewpoints_only
                    declaration = await _with_forces_async(ctx, shape, declaration, scene, world, impl, looking)
                    result.made_of = declaration.made_of
                except pc_cae.NotRun:
                    # What it is made of was never worked out, so neither was it: it is recorded from nowhere, and
                    # would be from here.
                    result.uncached = True
                    if feed_of(impl) is None:
                        result.snapshot = snapshot_request(
                            ctx, scene, viewport, own=_own_viewpoint(ctx, shape, declaration)
                        )
                    return result

            # The pictures to ask for, and the video. Part of the question, so
            # that a scene looked at from somewhere else -- or a video wanted
            # at another size -- is not answered with what was made for the
            # old one.
            snapshot = snapshot_request(ctx, scene, viewport, own=_own_viewpoint(ctx, shape, declaration))
            result.snapshot = snapshot
            video = video_request(ctx, snapshot)
            # A plugin that writes its poses is asked for them instead: no
            # picture of its own, and no viewpoint or size in its question.
            # Of either kind: a mesh feed is drawn by PartCAD as a poses feed is.
            feed_kind = feed_of(impl)
            feeding = feed_kind is not None
            feed_question = None
            if feeding:
                snapshot, video = None, None
                feed_question = {"kind": feed_kind, "rate": FEED_RATE}

            # The same question asked again is a read: the directory is put
            # back as the run that answered it left it, scene and all, and the
            # result comes with it. The validation is not part of the question
            # and is evaluated below either way, so editing it re-judges the
            # run rather than repeating it.
            cache = getattr(ctx, "cache_artifacts", None)
            artifact = await _artifact_hash(
                ctx,
                scene,
                impl,
                declaration,
                object_name,
                kind,
                world,
                snapshot,
                video,
                **({"impl_params": run_params} if run_params else {}),  # pyright: ignore[reportArgumentType]
                **({"feed": feed_question} if feed_question else {}),
            )
            result.artifact_key = artifact.get() if artifact is not None else None

            async def keyed_from(viewpoint):
                """The run's key had it been asked from 'viewpoint' - its pictures from there - or, None, from nowhere."""
                assert snapshot is not None  # asked only of a run that is not fed
                asked = dict(snapshot) if viewpoint is None else dict(snapshot, **viewpoint)
                return await _artifact_hash(
                    ctx,
                    scene,
                    impl,
                    declaration,
                    object_name,
                    kind,
                    world,
                    asked,
                    video_request(ctx, asked),
                    **({"impl_params": run_params} if run_params else {}),
                    **({"views": True} if viewpoint is None else {}),
                )

            # What lists the viewpoints this question is recorded from: its key
            # without one. A run drawn from its poses has none of its own.
            views = None if feeding else await keyed_from(None)
            if viewpoints_only:
                # Where it is recorded from, and nothing else: nothing is read
                # back and nothing runs.
                result.uncached = True
                result.recorded = await _recorded_viewpoints(cache, views, keyed_from)
                return result

            # A directory nobody else has: the one run after another has, or one
            # beside it while another run has that - its plugin still writing
            # into it, or whoever asked for it still reading what it left.
            # Taken only now: a look at where the run is recorded from needs
            # none, and one taken for it would be kept from the run it is
            # followed by.
            directory = holds.enter_context(records.own(run_directory(ctx, object_name, declaration.name)))
            # Opened once, through no link, and held until whoever asked for the
            # run has read it: emptied, put back from the cache, stored and read
            # through that one descriptor, never by its path again - the
            # plugin's container has the state directory mounted
            # ('records.Opened'). The exporter and the plugin are handed the
            # path; PartCAD's own reads and writes go through the descriptor.
            record = holds.enter_context(records.opened(directory))
            _replaced(record.replaced, object_name, declaration, impl)
            # What the directory holds is this run's and nothing else's: the
            # whole of it is what the cache stores, and an artifact an earlier
            # run left there would be stored as this one's - or, worse, read by
            # whoever opens the directory as what this run produced. That
            # includes last run's pictures, which would otherwise be reported as
            # this run's when the plugin draws none.
            _empty(record)
            result.result = None if fresh else await cache_artifacts.restore_async(cache, artifact, directory=record)
            if result.result is not None and feeding:
                limit = getattr(ctx.user_config, "simulation_max_frames", None)
                summary = result.result.get("feed") if isinstance(result.result, dict) else None
                if pc_feeds.cut_short(summary, limit):
                    # Cut at a bound this request may keep more than: what ran
                    # after it is what was asked for, so it is run again.
                    pc_logging.info(
                        "%s: the simulation '%s' was cut at %d frames, and %d may be kept now: running it again"
                        % (
                            object_name,
                            declaration.name,
                            # Cut, as 'cut_short' found.
                            pc_feeds.cut_of(summary)["frames"],  # pyright: ignore[reportOptionalSubscript]
                            int(limit or pc_feed.MAX_FRAMES),
                        )
                    )
                    result.result = None
            if cached_only and result.result is None:
                # Asked of the cache alone: nothing runs, and what is cached of
                # the same question from elsewhere is said instead.
                _empty(record)
                result.uncached = True
                result.recorded = await _recorded_viewpoints(cache, views, keyed_from)
                return result
            ran = result.result is None
            swapped = False
            if result.result is None:
                # Whatever a failed restore managed to write is not this run's.
                _empty(record)
                # What the plugin can do decides how the scene is written for
                # it. Asked only here, where the plugin is about to run anyway:
                # an answer read back from the cache was given to a scene
                # written by the answer the same plugin script gives, and the
                # script is part of what the cache key covers.
                caps = await plugin_caps_async(ctx, impl)
                written = []
                # Written by PartCAD into the directory it holds open, never by
                # the path ('_export_scene_async'); the plugin is handed the
                # path, and what comes back of it from a sandbox that is sent
                # files is written through the descriptor too.
                scene_file = await _export_scene_async(
                    ctx,
                    scene,
                    impl,
                    record,
                    by_face=friction_per_face(caps),
                    by_direction=friction_per_direction(caps),
                    warnings=written,
                )
                # The plugin is handed the path: one that no longer names the
                # directory the scene went into is no run directory of this
                # run's, and the plugin is not started on it.
                if not record.still_there():
                    raise RunDirectoryReplaced(impl)
                feed_run = None
                not_cached = False
                if feeding:
                    # What draws the run beside it, made ready before the plugin
                    # is started ('feeds.Listener.ready_async').
                    ready = getattr(listener, "ready_async", None)
                    if ready is not None:
                        await ready()
                    # Inside the cache directory, held for the run, removed with it.
                    spool = holds.enter_context(pc_feeds.Spool(ctx, declaration.name, kind=feed_kind))
                    feed_run = pc_feeds.Run(
                        spool,
                        pc_feeds.Frames(cache, result.artifact_key, kind=feed_kind),
                        FEED_RATE,
                        listener,
                        limit=getattr(ctx.user_config, "simulation_max_frames", None),
                    )
                try:
                    result.result = await _run_plugin_async(
                        ctx,
                        impl,
                        record,
                        scene_file,
                        declaration,
                        object_name,
                        kind,
                        snapshot=snapshot,
                        video=video,
                        world=world,
                        # Only when there are any: a run with none is asked as it always was.
                        **({"impl_params": run_params} if run_params else {}),
                        **({"feed": feed_run} if feed_run is not None else {}),
                    )
                except BaseException as e:
                    # What ran was handed over; whoever listens is told how it ended.
                    if feed_run is not None:
                        feed_run.finish(e)
                    raise
                if feed_run is not None:
                    feed_run.finish(None)
                    # Kept with the answer: how many frames there are, and what
                    # the producer added to the scene - enough to read them back.
                    result.result["feed"] = feed_run.summary()
                    # Said as the run ends, not at its first render (review V9
                    # of stage 9) - and kept with its feed, so that every render
                    # of the run answers with them, read back or not (review W1
                    # and W4 of stage 9: "Save to ..." showed nothing of them).
                    said_of_feed = list(feed_run.spool.problems) + [
                        said for said in (feed_run.missing(), feed_run.spool.swapped()) if said
                    ]
                    for said in said_of_feed:
                        sentence = "%s: the simulation '%s': its feed: %s" % (object_name, declaration.name, said)
                        pc_logging.warning(sentence)
                        # With the answer of whatever asked for the run - a
                        # render's, an export's ('pc_logging.collecting_said').
                        pc_logging.said(sentence)
                    if said_of_feed:
                        result.result["feed"]["warnings"] = ["its feed: %s" % said for said in said_of_feed]
                    if feed_run.reached is not None:
                        pc_logging.warning(
                            "%s: the simulation '%s': its feed reached the %d frames a run keeps "
                            "('simulation.maxFrames', PC_SIMULATION_MAX_FRAMES) at t = %.6g s: what ran after that "
                            "is not drawn" % (object_name, declaration.name, feed_run.limit, feed_run.reached)
                        )
                    unstored = feed_run.unstored()
                    if unstored:
                        # Not cached: a later look would find the frames missing
                        # and run it again anyway, saying the cache lost them.
                        not_cached = True
                        pc_logging.warning(
                            "%s: the simulation '%s': %s, so the run is not cached and a later look runs it again"
                            % (object_name, declaration.name, unstored)
                        )
                for warning in written:
                    # With the plugin's own warnings, so that each is kept with
                    # the answer and shown wherever they are.
                    pc_logging.warning("%s: %s" % (declaration.name, warning))
                if written:
                    result.result[output.WARNINGS_KEY] = output.messages(result.result, output.WARNINGS_KEY) + written
                if not getattr(caps, "confirmed", True):
                    # Run for less than its plugin may take, because the plugin
                    # could not be asked: neither this answer nor a verdict on
                    # it is remembered ('SimTest' keeps none of a run with no
                    # key), and the next run asks again.
                    result.artifact_key = None
                # The plugin may have put a link in the place of its directory:
                # what the path names then is not what this run opened, and
                # nothing of it is cached or handed out.
                elif record.still_there() and not not_cached:
                    # Only an answer is remembered: a run that failed raised above.
                    await cache_artifacts.store_async(cache, artifact, result.result, directory=record)
                # Asked again once it is stored: what was stored is the
                # directory opened, and a path swapped by now is handed out no
                # more (the store refuses one swapped while it was packed).
                if not record.still_there():
                    swapped = True
                    pc_logging.warning(
                        "%s: the simulation '%s': the run directory of '%s:%s' was replaced while it ran - its path "
                        "no longer names the directory the run opened - so nothing of what it kept is cached or "
                        "handed out" % (object_name, declaration.name, impl.project.name, impl.format_name)
                    )
            # Restored or run, the pictures and the video are files in the
            # directory now, and so is what the plugin kept for an export.
            result.record = None if swapped else record
            kept = {"kept": {}} if swapped else records.read(record)
            plugin_name = "%s:%s" % (impl.project.name, impl.format_name)
            if kept.get("problem"):
                # A manifest that is not one keeps nothing; the run's own answer stands.
                pc_logging.warning(
                    "%s: the simulation '%s': the record '%s' wrote keeps nothing: %s"
                    % (object_name, declaration.name, plugin_name, kept["problem"])
                )
            elif ran:
                for said in records.kept_against_declared(
                    record, kept, records.kept_by(impl.project, impl.format_name, output.SIMULATE)
                ):
                    pc_logging.warning(
                        "%s: the simulation '%s': '%s': %s" % (object_name, declaration.name, plugin_name, said)
                    )
            result.kept = sorted(kept["kept"])
            missing = missing_of_state(result.result)
            if missing:
                # Never a failure: an engine may know less. What it leaves out
                # is what a criterion cannot read, nor the 3D view draw - of a
                # run read back as much as of one just made.
                result.state_problem = (
                    "%s: the simulation '%s': '%s' reports no %s: see the state an engine reports in the "
                    "documentation of simulation plugins"
                    % (object_name, declaration.name, plugin_name, " and no ".join(missing))
                )
                (pc_logging.warning if report else pc_logging.debug)(result.state_problem)
            if not swapped and result.artifact_key is not None and views is not None and snapshot is not None:
                # Cached, from this viewpoint: listed among the ones it is recorded from.
                await _note_viewpoint(cache, views, snapshot)
            if not swapped:
                # Checked in the directory held open, through no link: what is
                # handed on is a name in it, read back the same way (see
                # 'record_name').
                result.snapshots = collect_snapshots(record, result.result, object_name, declaration.name)
                result.video = collect_video(record, result.result, object_name, declaration.name)
        except Exception as e:  # pylint: disable=broad-except
            result.error = str(e)
            result.exception = e
            say_error("%s: the simulation '%s' failed: %s" % (object_name, declaration.name, e))
            return result

        result.verdict = await _judge_async(ctx, made, scene, world, declaration, result.result, object_name)
        if result.verdict is not None:
            result.passed, result.problem = result.verdict["holds"], result.verdict["problem"]
        result.findings = findings_of(result.result)
        if result.findings:
            # Whatever the criteria made of the numbers: they are not to be judged by ('cae.judge').
            result.passed = False
            result.problem = "%s: the simulation '%s' is not to be trusted: %s" % (
                object_name,
                declaration.name,
                "; ".join(each["message"] for each in result.findings),
            )
        if result.problem:
            say_error(result.problem)
        if result.passed is False:
            say_error("%s: the simulation '%s' did not validate" % (object_name, declaration.name))
        elif result.passed is True:
            say_info("%s: the simulation '%s' validated" % (object_name, declaration.name))
        return result


def findings_of(answer) -> list:
    """What an engine says is wrong with its own run: the findings of its answer that are errors.

    As an analysis's are, whatever the 'validation:' says: they are why what it reads is not to be trusted. Any
    other finding is the engine's own to have in its answer, as it could before PartCAD read them.
    """
    found = pc_cae.normalize_findings(answer.get("findings") if isinstance(answer, dict) else None)
    return [each for each in found if str(each.get("severity", "")).lower() == "error"]


def plugin_of(ctx: Context, shape: Shape, declaration: SimulationDeclaration, plugin: typing.Optional[str] = None):
    """The plugin a declaration runs with - or 'plugin', where one is asked for instead - resolved, nothing run.

    What 'qual.sim.export' asks before a run: whether the plugin keeps the type
    asked for, which its declaration says ('partcad.records.kept_by').
    Raises what a run would, for a plugin that cannot be resolved.
    """
    if plugin:
        declaration = copy.copy(declaration)
        declaration.simulation = plugin
    return _resolve_plugin_of(ctx, shape, declaration)


def _resolve_plugin_of(ctx: Context, shape: Shape, declaration: SimulationDeclaration):
    """The plugin a declaration names, resolved from the package the object is in.

    Never against the current package: 'sim-mujoco:mujoco' means the
    'sim-mujoco' *that* package imported. Which is what keeps 'pc qual test -P //...'
    -- run with the root of a tree current while every object in it sits one or
    more packages down -- resolving each declaration the way 'pc qual test --simulation' in its
    own package would.
    """
    if declaration.malformed:
        raise SimulationConfigError(declaration.malformed)
    engine, own = engine_of(ctx, declaration)
    # A relative name means what whoever said it means by it: the object's
    # package, or - in a user's configuration - the package they are in.
    return resolve_plugin(ctx, shape.project_name if own else ctx.get_current_project_path(), engine)


async def world_of_async(ctx: Context, shape: Shape, declaration: SimulationDeclaration) -> typing.Optional[dict]:
    """What the scene of a declaration says of the world it is, as 'scene_world.facts' says it; nothing is run.

    Raises what a run would, for a scene that is not there or a medium nothing answers to.
    """
    scene = _resolve_scene_of(ctx, shape, getattr(shape, "kind", None) or cae_kinds.PART, declaration)
    await scene.prepare_async()
    return scene.world_facts(ctx)


def params_given(ctx: Context, shape: Shape, declaration: SimulationDeclaration, given: typing.Optional[dict]) -> dict:
    """What a run is given for the engine of a declaration ('--impl-param'), read as the engine declares each.

    Raises what the run would, for one it declares no parameter of.
    """
    if not given:
        return {}
    from . import implementation_parameters

    impl = _resolve_plugin_of(ctx, shape, declaration)
    assert impl.project is not None  # resolved by the name of its package
    return implementation_parameters.check(
        implementation_parameters.declarations(impl.project, impl.format_name, output.SIMULATE),
        given,
        "%s:%s" % (impl.project.name, impl.format_name),
        error=SimulationConfigError,
        listed_by="pc sim params",
    )


def default_of(ctx: Context, shape: Shape, declaration: SimulationDeclaration, name: str):
    """What the engine of a declaration takes its parameter 'name' as where nothing states it; None where it does not say."""
    from . import implementation_parameters

    try:
        impl = _resolve_plugin_of(ctx, shape, declaration)
        declared = implementation_parameters.declarations(impl.project, impl.format_name, output.SIMULATE)
    except Exception as e:  # pylint: disable=broad-except
        # Which engine runs it is the run's to say, where it cannot be found.
        pc_logging.debug("%s: '%s' of the engine of '%s' is not known: %s" % (shape.name, name, declaration.name, e))
        return None
    return (declared.get(name) or {}).get("default")


def feed_kind_of(ctx: Context, shape: Shape, declaration: SimulationDeclaration, plugin: typing.Optional[str] = None):
    """The kind of feed the plugin of a run writes - the one its declaration names, or 'plugin' - or None.

    Asked before the run, by what draws it: a mesh is drawn once its run is
    over, a poses run as it goes too. None where the plugin cannot be resolved
    yet: the run says why.
    """
    if plugin:
        declaration = copy.copy(declaration)
        declaration.simulation = plugin
    try:
        return feed_of(_resolve_plugin_of(ctx, shape, declaration))
    except Exception:  # pylint: disable=broad-except
        return None


def scene_of(ctx: Context, shape: Shape, kind: str, declaration: SimulationDeclaration):
    """The scene a declaration places the object in, with the object in it, unbuilt: what its run is drawn in."""
    return _resolve_scene_of(ctx, shape, kind, declaration)


def _resolve_scene_of(ctx: Context, shape: Shape, kind: str, declaration: SimulationDeclaration):
    """The scene a declaration places the object in, with the object in it, unbuilt."""
    object_name = "%s:%s" % (shape.project_name, shape.name)
    scene_package, scene_name = resolve_resource_path(shape.project_name, declaration.scene)
    params = scene_parameters(ctx, scene_package, scene_name, declaration, object_name, kind)
    scene = ctx.get_scene("%s:%s" % (scene_package, scene_name), params)
    if scene is None:
        raise SimulationConfigError("The simulation scene could not be built: %s:%s" % (scene_package, scene_name))
    return scene


async def _scene_as_made_async(ctx: Context, shape: Shape, kind: str, declaration: SimulationDeclaration) -> Scene:
    """'_resolve_scene_of', with the prints in it as they are printed, where whoever asks says on what.

    By the choices made for the object, and not for the scene it is placed in
    ('partcad.printers'). What a print weighs and where its weight is are what
    its printer laid.
    """
    scene = _resolve_scene_of(ctx, shape, kind, declaration)
    # A view of a scene is a scene (see 'assembly_filter.derive').
    return typing.cast("Scene", await _as_made_async(ctx, scene, "%s:%s" % (shape.project_name, shape.name)))


async def _as_made_async(ctx: Context, shape: Shape, root: str):
    """'shape' with its prints as they are printed, for a run of 'root'.

    A printer that cannot be read is a mistake in what was declared, on every
    machine, and not a simulator that cannot run on this one.
    """
    try:
        return await printers.as_made_async(ctx, shape, root)
    except ValueError as e:
        raise SimulationConfigError(str(e)) from e


def plugin_key(ctx: Context, shape: Shape, declaration: SimulationDeclaration) -> str:
    """The hash of the simulator 'declaration' names: how it is declared, its code and what it runs on."""
    impl = _resolve_plugin_of(ctx, shape, declaration)
    return impl.identity_key()


async def question_key_async(
    ctx: Context, shape: Shape, kind: str, declaration: SimulationDeclaration
) -> typing.Optional[str]:
    """The key one run's answer is cached under, or None when it has none.

    What 'run_async' asks the artifact cache with, worked out the same way and
    without building or running anything: the scene's key (which covers the
    subject), what everything in it is made of and states of its physics, the
    plugin and its resolved options, its environment, the declaration's
    'params', how the scene is exported for it, the pictures it is asked to
    take and the video it is asked to record, and the content of both scripts
    and of the wrappers. So it is the whole of what a run's
    'before' and 'after' depend on -- and deliberately not the 'validation:',
    which is judged over them afterwards. The pictures and the video are not
    something a verdict depends on, but they are part of what the run is asked,
    and this key is that question's (a test holds the two to be equal): a scene
    looked at from somewhere else is judged again rather than vouched for by a
    run that drew it from where it used to be.

    For a caller that remembers something *derived* from a run, and has to be
    told when the run it was derived from would be a different one: 'pc qual test'
    keys its 'sim' verdict on it (see 'SimTest.cache_key_suffix'). None for a
    declaration that does not resolve, and for a subject with no key
    ('cache: false') -- a run that has no key is one nothing may be remembered
    about.
    """
    object_name = "%s:%s" % (shape.project_name, shape.name)
    try:
        impl = _resolve_plugin_of(ctx, shape, declaration)
        scene = await _scene_as_made_async(ctx, shape, kind, declaration)
        # The scene's world is part of what 'run_async' keys a run on, so it is
        # part of this key too; a world that cannot be made sense of is a run
        # that will fail, and nothing is remembered about one.
        await scene.prepare_async()
        world = scene.world_facts(ctx)
        snapshot = snapshot_request(ctx, scene, own=_own_viewpoint(ctx, shape, declaration))
        video = video_request(ctx, snapshot)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: the simulation '%s' has no key: %s" % (object_name, declaration.name, e))
        return None
    artifact = await _artifact_hash(ctx, scene, impl, declaration, object_name, kind, world, snapshot, video)
    return artifact.get() if artifact is not None else None


async def recording_viewpoint_async(
    ctx: Context, shape, kind: str, declaration: SimulationDeclaration
) -> typing.Optional[dict]:
    """Where a run's pictures and recording are taken from - 'snapshot_request' of its scene - or None, running nothing.

    What 'pc qual sim render' names when it refuses another viewpoint: a run is
    recorded from one, fixed when it was asked for (specification 13). None for
    a declaration whose scene does not resolve, which its run reports.
    """
    try:
        scene = _resolve_scene_of(ctx, shape, kind, declaration)
        return snapshot_request(ctx, scene, own=_own_viewpoint(ctx, shape, declaration))
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: the simulation '%s' has no viewpoint to say: %s" % (shape.name, declaration.name, e))
        return None


def _scene_camera(ctx: Context, scene: Scene) -> dict:
    """What the scene's 'render: png:' says - its own over its package's ('Shape.output_getopts') - or empty."""
    try:
        scene_project = ctx.get_project(scene.project_name)
        impl, _ = scene.output_getopts(ctx, SNAPSHOT_FORMAT, project=scene_project)
        return dict(impl.parameters or {})
    except Exception as e:  # pylint: disable=broad-except
        # A scene that cannot say how it is rendered still simulates: the
        # pictures are taken from the default corner, and the run is what the
        # user asked for.
        pc_logging.debug(
            "The scene %s:%s says nothing usable about how it is rendered: %s" % (scene.project_name, scene.name, e)
        )
        return {}


def said_viewpoint(ctx: Context, shape: Shape, kind: str, declaration) -> typing.Optional[dict]:
    """Where a run's pictures are taken from where something says so - the simulation's own 'render:', else its
    scene's - as 'snapshot_request' takes them; None where neither says, and the built-in corner would be all.

    What a run drawn from its poses is drawn from when it is asked for no
    viewpoint and its type's layers say none (specification 15, review E2 of
    the N re-check): the viewpoint its pictures in the tab are taken from.
    """
    try:
        scene = _resolve_scene_of(ctx, shape, kind, declaration)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: the simulation '%s' has no viewpoint to say: %s" % (shape.name, declaration.name, e))
        return None
    own = _own_viewpoint(ctx, shape, declaration)
    if not own and not any(_scene_camera(ctx, scene).get(key) for key in VIEWPOINT_KEYS):
        return None
    return viewpoint_of(snapshot_request(ctx, scene, own=own))


def _own_viewpoint(ctx: Context, shape: Shape, declaration) -> dict:
    """'record_render.own_viewpoint' of a declaration: where the simulation's own 'render:' looks from, or empty."""
    from . import record_render

    try:
        return record_render.own_viewpoint(ctx, shape, getattr(declaration, "config", None))
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The simulation '%s' says no viewpoint of its own: %s" % (declaration.name, e))
        return {}


def _empty(directory) -> bool:
    """Empty the run's directory - held open, 'records.Opened' - through no link ('records.empty')."""
    return records.empty(directory)


def _replaced(replaced: bool, object_name: str, declaration, impl) -> None:
    """Say that a run's directory had something other than a directory in its place, which is gone."""
    if replaced:
        pc_logging.warning(
            "%s: the simulation '%s': the run directory of '%s:%s' had been replaced by a link or a file, which was "
            "removed and not followed: the run keeps nothing of what was there"
            % (object_name, declaration.name, impl.project.name, impl.format_name)
        )


def _scene_export(ctx: Context, scene: Scene, impl, directory: str):
    """Who writes the scene for the plugin: the format, its implementation, the package."""
    format_name = impl.config.get("format")
    if not format_name:
        raise SimulationConfigError(
            "The simulation '%s' declares no 'format' to hand the scene over in" % impl.format_name
        )

    scene_project = ctx.get_project(scene.project_name)
    # The plugin's own package is read for the file type as well, underneath the
    # scene's. ``format:`` is the plugin saying which file type it reads, and an
    # engine's own scene format is one the plugin itself implements -- MJCF is
    # MuJoCo's, SDFormat is Gazebo's, and '//builtin/export' writes neither -- so
    # the plugin's package is the only place the exporter can be found. It goes
    # in below the scene's own package rather than above it so that a package
    # re-tuning the export for its own scenes still wins.
    # The scene as data for a program: an SVG or a DXF would be the export
    # ('output.data_verb'); every engine's own format is one section either way.
    export_impl, _ = scene.output_getopts(
        ctx,
        format_name,
        project=scene_project,
        options_project=impl.project,
        output_dir=directory,
        verb=output.data_verb(format_name),
    )
    return format_name, export_impl, scene_project


async def _artifact_hash(
    ctx: Context,
    scene: Scene,
    impl,
    declaration,
    subject: str,
    kind: str,
    world=None,
    snapshot=None,
    video=None,
    impl_params=None,
    feed=None,
    views=False,
):
    """The cache key of one simulation's answer, or None when it has none.

    With 'views', the key of the list of viewpoints that question is recorded
    from ('_note_viewpoint'): the same question, its pictures from nowhere.

    The scene's own key - which covers the subject, since the subject is a
    parameter of the scene and the scene is keyed on what it links to - and
    everything the run adds to it: the plugin, its resolved options and its
    sandbox, what the declaration hands it, how the scene is written for it,
    and the content of both scripts and of the wrappers that run them -- and of
    every module those can import from their packages ('source_key'), since a
    plugin release that changes only 'mujoco_common.py' changes the answer --
    and the version each of those scripts reports ('code_version').

    And the scene's world as the facts it resolved to ('world'), not as the
    declaration that names them. The scene's key covers its 'medium:' only as
    the reference it is written as; the density behind that reference lives in
    another package, which can be corrected without this one changing at all.
    A run in water whose density was fixed is a different run.

    And what everything in the scene is made of and states of its physics
    ('object_hash.described_matter_async'), for the same reason twice over:
    'properties:' is in no shape's hash, and a material's density is in another
    package. The same block with another mass is a different run too.

    Never raises. A key that cannot be worked out is a run that is not cached,
    and the run itself is what reports why.
    """
    try:
        # As what it is derived from, for one whose prints are as they are printed.
        subject_key = await scene.get_artifact_key_async()
        if not subject_key:
            return None
        format_name, export_impl, _ = _scene_export(ctx, scene, impl, os.curdir)
        # First: resolving a script is also what tells an implementation which
        # package it lives in, and its interpreter is that package's to say.
        files = [
            await output.materialize_script(ctx, impl),
            await output.materialize_script(ctx, export_impl),
            wrapper.get("simulate.py"),
            wrapper.get("export.py"),
        ]
        question = {
            "kind": "simulation",
            "plugin": "%s:%s" % (impl.project.name, impl.format_name),
            # Without the budget: it bounds the run and does not change its
            # answer, so giving a run longer is no reason to run it again.
            "options": without_budget(impl.keyed_config),
            "params": without_budget(declaration.params),
            # And one run's '--impl-param', where it gave any: another
            # question, and only then in the key, so that a run with none is
            # asked as it always was.
            **({"impl_params": without_budget(impl_params)} if impl_params else {}),
            "subject": subject,
            "subject_kind": kind,
            # Declared, never observed: see 'Implementation.environment_cache_key'.
            "environment": impl.environment_cache_key(),
            "format": format_name,
            "export": export_impl.keyed_config,
            "export_environment": export_impl.environment_cache_key(),
            # What the two scripts import from their packages, and the
            # revision a fetched one is at -- not only the scripts themselves,
            # which 'files' already holds. See 'partcad.source_key'.
            "source": impl.source_cache_key(),
            "export_source": export_impl.source_cache_key(),
            "wrappers": source_key.wrappers_key(),
            # The pictures asked for: where from, how big, and into which files.
            "snapshot": (
                {key: value for key, value in snapshot.items() if key not in VIEWPOINT_KEYS}
                if views and isinstance(snapshot, dict)
                else snapshot
            ),
        }
        matter = await object_hash.described_matter_async(ctx, scene)
        if matter is not None:
            # Only when anything in it says any, like the world below.
            question["matter"] = matter
        if world:
            # Only when there is one, so that a scene that states neither keeps
            # the key - and the cached answer - it had before scenes could.
            question["world"] = world
        if video:
            # The video asked for, likewise only when there is one: a machine
            # that records none asks what every run asked before videos.
            question["video"] = video
        if declaration.forces:
            # What pushes a body of it, only when there is one: a run of it again when that changed.
            question[AERO] = declaration.forces
        if feed:
            # The feed asked for in their place - its kind and its rate, and
            # nothing about where it is looked at from or how big: PartCAD
            # draws the run from it, as often as it is asked to.
            question["feed"] = feed
        if views:
            question["kind"] = "simulation viewpoints"
            if isinstance(question.get("video"), dict):
                question["video"] = {
                    key: value for key, value in question["video"].items() if key not in VIEWPOINT_KEYS
                }
        name = "%s#%s%s" % (subject, declaration.name, "#viewpoints" if views else "")
        return cache_artifacts.question_hash(name, subject_key, question, files)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("%s: the simulation '%s' will not be cached: %s" % (subject, declaration.name, e))
        return None


# Where a run's pictures are taken from, of what 'snapshot_request' says: what
# the list of the viewpoints a run is recorded from holds of each.
VIEWPOINT_KEYS = ("viewport_origin", "viewport_up")
# How many viewpoints of one question that list keeps, the latest last.
MAX_RECORDED_VIEWPOINTS = 16
# What the list is stored under, in its cache entry.
_VIEWPOINTS = "viewpoints"


def viewpoint_of(snapshot) -> typing.Optional[dict]:
    """Where 'snapshot' ('snapshot_request') takes its pictures from, as the list of recorded viewpoints holds one:
    each vector a list of three numbers, however it was spelled or stored. None for what says none."""
    try:
        return {key: [float(c) for c in snapshot[key]] for key in VIEWPOINT_KEYS}
    except (KeyError, TypeError, ValueError):
        return None


async def _note_viewpoint(cache, views, snapshot) -> None:
    """List 'snapshot''s viewpoint among those the question 'views' is recorded from. Never raises."""
    try:
        viewpoint = viewpoint_of(snapshot)
        if viewpoint is None:
            return
        stored = await cache_artifacts.restore_async(cache, views)
        listed = [viewpoint_of(one) for one in (stored or {}).get(_VIEWPOINTS) or () if isinstance(one, dict)]
        listed = [one for one in listed if one is not None]
        if viewpoint in listed:
            return
        listed = (listed + [viewpoint])[-MAX_RECORDED_VIEWPOINTS:]
        await cache_artifacts.store_async(cache, views, {_VIEWPOINTS: listed})
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The viewpoint a run was recorded from is not listed: %s" % e)


async def _recorded_viewpoints(cache, views, keyed_from) -> typing.List[dict]:
    """The viewpoints the question 'views' is recorded from whose runs the cache still holds. Never raises."""
    try:
        stored = await cache_artifacts.restore_async(cache, views)
        found = []
        for listed in (stored or {}).get(_VIEWPOINTS) or ():
            viewpoint = viewpoint_of(listed) if isinstance(listed, dict) else None
            if viewpoint is None:
                continue
            key = await keyed_from(viewpoint)
            held = await cache.contains_data_async(key, [cache_artifacts.ARTIFACT_KEY]) if key is not None else {}
            if held.get(cache_artifacts.ARTIFACT_KEY):
                found.append(viewpoint)
        return found
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The viewpoints a run is recorded from cannot be listed: %s" % e)
        return []


class RunDirectoryReplaced(Exception):
    """A run's directory was replaced since the run opened it: the plugin is not started on the path, nothing is handed out."""

    def __init__(self, impl):
        super().__init__(
            "its run directory was replaced since the run opened it - the path no longer names the directory the "
            "scene was written into - so '%s:%s' is not run, and nothing of it is handed out"
            % (impl.project.name, impl.format_name)
        )


async def _export_scene_async(
    ctx: Context, scene, impl, record, by_face: bool = False, by_direction: bool = False, warnings=None
) -> str:
    """Write the scene out in the format the plugin reads, into the run's record, and return the file.

    The plugin's own declaration decides both halves: ``format:`` says which
    file type, and ``formatOptions:`` says how it is to be written -- which for
    a physics simulation means "every body free to move", the opposite of what a
    scene means on its own. A plugin is the only thing that knows that, which is
    why it says so rather than PartCAD assuming it.

    Written first into a directory of PartCAD's own, outside every record, and
    then copied into 'record' - the run's directory as it is held open
    ('records.Opened') - through its descriptor, never by its path
    ('records.put_tree'): the exporter writes by path, and so does a cached
    export put back, and a process an earlier run left behind can swap the
    record's path for a link at any moment. The scene and whatever the exporter
    wrote beside it (its meshes, a sidecar) go in as they were written, so
    what refers to them by a relative path still does. The answer is the path
    the plugin is handed.

    'by_face' and 'by_direction' are what the plugin's capabilities say of
    friction (see 'friction_per_face'): whether every part is handed a
    friction per face, and whether along and across its lay. Where it is handed
    less than its faces say, what the run is to warn of the parts that lose
    their faces' figures is appended to 'warnings' -- worked out here, over the
    tree the export has just built.
    """
    # Made, and held through its descriptor from that moment ('records.staging'):
    # the exporter writes into it by its path, and what is read back of it and
    # copied into the record is what is in the directory made, never what its
    # path names by then - a process an earlier run left behind can rename it
    # away and put a link to anywhere in its place.
    with records.staging("partcad-scene-") as staging:
        format_name, export_impl, scene_project = _scene_export(ctx, scene, impl, staging)
        name = "scene." + export_impl.extension(format_name)
        staged = os.path.join(staging, name)

        options = dict(impl.config.get("formatOptions") or {})
        # A print collides as its design and weighs what it deposits: see
        # 'partcad.visual'. The simulation's to say rather than a plugin's: it is
        # what makes the scene one a physics engine can run.
        options["outsides"] = True
        # The plugin's capabilities, not its 'formatOptions', say whether its
        # engine applies friction face by face; see 'plugin_caps_async'.
        options[output.FACE_FRICTION_KEY] = bool(by_face)
        options[output.FACE_FRICTION_DIRECTION_KEY] = bool(by_face and by_direction)
        await scene.render_async(
            ctx,
            format_name,
            project=scene_project,
            options_project=impl.project,
            filepath=staged,
            verb=output.data_verb(format_name),
            **options,
        )
        if not staging.still_there():
            raise Exception(
                "The directory PartCAD made for the scene, %s, was replaced while it was written: "
                "nothing of it is used" % staging
            )
        if not records.is_written_file(staged):
            raise Exception("The scene was not written as '%s'" % format_name)
        try:
            records.put_tree(record, staging)
        except OSError:
            # A directory removed from under the run takes no files: said as
            # what happened to it, not as the file that could not be made.
            if getattr(record, "still_there", lambda: True)():
                raise
            raise RunDirectoryReplaced(impl) from None
    if not records.is_kept_file(record, name):
        raise Exception("The scene was not written to %s as '%s'" % (record, format_name))
    if not (by_face and by_direction) and warnings is not None:
        warning = await friction_warning_async(ctx, scene, impl, by_face=bool(by_face))
        if warning:
            warnings.append(warning)
    return os.path.join(str(record), name)


def run_budget(ctx: Context, impl: Implementation, declaration) -> typing.Tuple[float, str]:
    """How long one run may take, in wall-clock seconds, and what said so.

    The first of these that states a positive number of seconds:

    1. ``simulation.timeout`` in the user configuration (``PC_SIMULATION_TIMEOUT``).
       It is about this machine rather than about the run, and it is the one
       knob for somebody who cannot edit the package -- a slow runner, or a CI
       job that would rather fail fast -- so it is over everything else.
    2. ``params: {timeout: ...}`` of the ``qual: sim:`` declaration: this run is
       known to be slow, or known to be quick. Or else its own ``timeout:``.
    3. ``timeout:`` in the plugin's own declaration: this engine is.
    4. The default, which grows with the run: the larger of ``DEFAULT_TIMEOUT``
       and ``TIMEOUT_PER_SIMULATED_SECOND`` for every second of the
       ``duration`` the run is handed.

    Anything else -- nought, a negative number, text -- states nothing and is
    passed over, so the bound can be moved and never switched off: a run with
    no bound is a run that can hang forever, and that is what this is for.

    The budget is the run's, from the moment the sandbox interpreter starts.
    Not the sandbox's provisioning before that -- building an environment and
    installing an engine into it is shared with every other run and takes
    minutes on a cold machine, which is why 'PythonRuntime.run_async_onced'
    bounds the interpreter alone -- and not the export of the scene, which is
    a build like any other.

    The second value is the sentence a timeout carries, so that whoever reads
    it is told what to change.
    """
    configured = timeouts.seconds(getattr(getattr(ctx, "user_config", None), "simulation_timeout", None))
    if configured is not None:
        return configured, "'simulation.timeout' (PC_SIMULATION_TIMEOUT) in this machine's configuration"
    declared = timeouts.seconds((declaration.params or {}).get(TIMEOUT_KEY))
    if declared is not None:
        return declared, "the 'timeout' in the 'params:' of the simulation"
    if getattr(declaration, "timeout", None) is not None:
        return declaration.timeout, "the 'timeout' of the scenario"
    parameters = dict(impl.parameters or {})
    plugin_declared = timeouts.seconds(parameters.get(TIMEOUT_KEY))
    if plugin_declared is not None:
        return plugin_declared, "the 'timeout' the plugin declares"
    parameters.update(declaration.params or {})
    duration = timeouts.seconds(parameters.get("duration")) or 0.0
    budget = max(DEFAULT_TIMEOUT, TIMEOUT_PER_SIMULATED_SECOND * duration)
    return budget, "the default: the larger of %g s and %g s for each of the %g s simulated" % (
        DEFAULT_TIMEOUT,
        TIMEOUT_PER_SIMULATED_SECOND,
        duration,
    )


def without_budget(mapping) -> dict:
    """'mapping' without the run's budget in it, for a cache key.

    A budget bounds a run and does not change its answer, so it is in no key:
    neither the run's ('_artifact_hash') nor the verdict's
    ('SimTest.cache_key_suffix'). Raising one after a run timed out runs it
    again anyway -- a timeout is never stored -- and raising one after it
    answered has nothing to run again for.
    """
    return {key: value for key, value in (mapping or {}).items() if key != TIMEOUT_KEY}


# What to say about raising the budget, beside every timeout.
RAISE_THE_BUDGET = (
    "If the run is simply slow, give it longer: 'params: {timeout: <seconds>}' on the simulation, or "
    "'simulation.timeout' / PC_SIMULATION_TIMEOUT for every run on this machine"
)


def timeout_report(plugin: str, budget: float, source: str, killed: bool = False) -> str:
    """The sentence a run that used up its budget fails with."""
    if killed:
        how = (
            "did not stop when its budget was spent, so PartCAD killed it, with everything it started, %g s later"
            % TIMEOUT_GRACE
        )
    else:
        how = "was stopped, with everything it started"
    return "timed out after %g s: %s did not finish within its budget of %g s (%s) and %s. %s" % (
        budget,
        plugin,
        budget,
        source,
        how,
        RAISE_THE_BUDGET,
    )


def stderr_tail(errors) -> str:
    """The end of what a plugin wrote to standard error, which is where it says why it stopped."""
    text = (errors or "").strip()
    if not text:
        return ""
    lines = text.splitlines()
    tail = "\n".join(lines[-STDERR_TAIL_LINES:])
    if len(tail) > STDERR_TAIL_CHARACTERS:
        tail = tail[-STDERR_TAIL_CHARACTERS:]
    if tail != text:
        tail = "...\n" + tail
    return tail


def crash_report(plugin: str, what: str, errors) -> str:
    """The sentence a plugin that ended without an answer fails with, and the end of its stderr."""
    tail = stderr_tail(errors)
    if not tail:
        return "%s %s, and wrote nothing to standard error" % (plugin, what)
    return "%s %s. The end of what it wrote to standard error:\n%s" % (plugin, what, tail)


def read_answer(response_serialized):
    """What a plugin answered, as a dict; None for no answer at all.

    'response_serialized' is what the wrapper wrote: the bytes of a frame, or
    text (see 'process_output.answer'). Raises ValueError, with the beginning of
    what came back, for an answer that is not one -- output that is neither a
    frame nor JSON, or an answer that is not an object.
    """
    if not (response_serialized or "").strip():
        return None
    try:
        answer = shape_envelope.deserialize(response_serialized)
    except Exception as e:  # pylint: disable=broad-except
        raise ValueError("%s, beginning %r" % (e, _beginning(response_serialized)))
    if not isinstance(answer, dict):
        raise ValueError(
            "a %s rather than an object, beginning %r" % (type(answer).__name__, _beginning(response_serialized))
        )
    return answer


def _beginning(response) -> str:
    """The first 200 characters of what came back, as text, for a sentence about it."""
    if isinstance(response, (bytes, bytearray)):
        response = bytes(response[:800]).decode("utf-8", errors="replace")
    return response.strip()[:200]


def _friction_caps(caps) -> list:
    """What capabilities say of friction, as a list."""
    if not isinstance(caps, dict):
        return []
    granularities = caps.get(FRICTION_CAP)
    if isinstance(granularities, str):
        granularities = [granularities]
    return list(granularities) if isinstance(granularities, (list, tuple)) else []


def friction_per_face(caps) -> bool:
    """Whether capabilities say the plugin's engine applies friction face by face."""
    return FRICTION_PER_FACE in _friction_caps(caps)


def friction_per_direction(caps) -> bool:
    """Whether capabilities say the plugin's engine applies two coefficients, along a direction and across it."""
    return FRICTION_DIRECTION in _friction_caps(caps)


class Capabilities(dict):
    """What a plugin says it can do, and whether it said so ('confirmed').

    Unconfirmed is no answer at all -- the sandbox did not start, the query was
    stopped on its budget, the wrapper ended without one -- which is the
    machine rather than the plugin: the run that asked goes on with what every
    plugin can do, is not remembered (see 'run_async'), and the next one asks
    again. A plugin that answers, or fails on the question as one written
    before it does, has said what it can do.
    """

    confirmed = True

    def __init__(self, caps=None, confirmed=True):
        super().__init__(caps or {})
        self.confirmed = confirmed


def _caps_memo(ctx) -> dict:
    """The answers 'plugin_caps_async' remembers for the life of 'ctx'."""
    memo = getattr(ctx, "_simulation_caps", None)
    if memo is None:
        memo = {}
        try:
            ctx._simulation_caps = memo
        except AttributeError:
            pass
    return memo


async def plugin_caps_async(ctx: Context, impl: Implementation) -> dict:
    """What a simulation plugin says it can do: its 'caps' api, asked once and remembered.

    The way a provider is asked (see 'plugin_provider.Provider.get_caps'): the
    plugin's script is run with '{"api": "caps"}' and the parameters its
    package declares for it -- not those of any one run, since what a plugin
    can do is the plugin's, as a provider's is -- through the wrapper every run
    goes through, in the sandbox a run would be; it
    answers '{"success": true, "caps": {...}}' (see 'wrappers/wrapper_simulate').
    What the capabilities say is the plugin's vocabulary, read by the questions
    PartCAD asks of it -- 'friction_per_face' is the one so far.

    Remembered for the life of 'ctx' by the plugin, its script's content, what
    the script imports from its package, its declared environment and what it
    was asked with, so a warm daemon asks once per plugin release. Never
    raises: a plugin that fails on the question -- every plugin written before
    it, which takes the request for a run and fails on the scene it is not
    given -- can do nothing more than every plugin always could, which is
    '{}', and that is remembered too. One that could not be asked at all is
    '{}' unconfirmed ('Capabilities'), and is not.
    """
    plugin_name = "%s:%s" % (impl.project.name, impl.format_name) if impl.project is not None else impl.format_name
    request = dict(impl.parameters)
    request.update({API_KEY: CAPS_API, TIMEOUT_KEY: CAPS_TIMEOUT})
    try:
        script = await output.materialize_script(ctx, impl)
        with open(script, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        key = (
            plugin_name,
            digest,
            # What the script imports from its package, and the environment it
            # is declared to run in: a helper that changes what it answers is
            # another answer, as it is another run (see '_artifact_hash').
            repr(impl.source_cache_key()),
            repr(impl.environment_cache_key()),
            repr(sorted((str(k), repr(v)) for k, v in request.items())),
        )
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The simulation plugin %s cannot be asked what it can do: %s" % (plugin_name, e))
        return Capabilities(confirmed=False)
    memo = _caps_memo(ctx)
    if key in memo:
        return Capabilities(memo[key])

    caps = {}
    confirmed = False
    directory = tempfile.mkdtemp(prefix="partcad-sim-caps-")
    try:
        runtime, session = await _plugin_runtime_async(ctx, impl)
        command = [
            wrapper.get("simulate.py"),
            directory,
            os.path.abspath(impl.project.config_dir),  # pyright: ignore[reportOptionalMemberAccess]
            os.path.abspath(script),
        ]
        exitcode, response_serialized, errors = await runtime.run_async(
            command,
            shape_envelope.serialize(request),
            session=session,
            timeout=CAPS_TIMEOUT + TIMEOUT_GRACE,
        )
        try:
            answer = read_answer(response_serialized)
        except ValueError:
            answer = None
        if isinstance(answer, dict) and answer.get("success") and isinstance(answer.get(CAPS_KEY), dict):
            caps, confirmed = answer[CAPS_KEY], True
            pc_logging.debug("The simulation plugin %s can do: %s" % (plugin_name, caps))
        elif isinstance(answer, dict) and not answer.get(TIMED_OUT_KEY):
            # The wrapper answered for the plugin, which failed on the question
            # or answered something else: a plugin written before it. That is
            # what it can do.
            confirmed = True
            pc_logging.debug(
                "The simulation plugin %s does not say what it can do: %s"
                % (plugin_name, answer.get("exception") or "it answered no 'caps'")
            )
        else:
            pc_logging.debug(
                "The simulation plugin %s gave no answer to what it can do (exit %s), and is asked again next time: %s"
                % (plugin_name, exitcode, stderr_tail(errors) or "nothing said")
            )
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug(
            "The simulation plugin %s could not be asked what it can do, and is asked again next time: %s"
            % (plugin_name, e)
        )
    finally:
        shutil.rmtree(directory, ignore_errors=True)
    if confirmed:
        memo[key] = dict(caps)
    return Capabilities(caps, confirmed=confirmed)


async def friction_warning_async(
    ctx: Context, scene: Scene, impl: Implementation, by_face: bool = False
) -> typing.Optional[str]:
    """What a run warns about the parts its plugin gives less than their faces' figures.

    'by_face' is a plugin that applies friction face by face but in no
    direction; otherwise it applies one per part.

    None when there are none, and when the scene cannot be asked. Asked once
    the scene has been exported, so its tree is the one the export built.
    """
    plugin_name = "%s:%s" % (impl.project.name, impl.format_name) if impl.project is not None else impl.format_name
    try:
        tree = await scene.get_wrapped(ctx)
        parts = pc_physics.friction_disagreements(ctx, tree, by_face=by_face)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug(
            "The parts of %s:%s were not asked about their finishes: %s" % (scene.project_name, scene.name, e)
        )
        return None
    from . import face_friction

    return face_friction.warning(plugin_name, parts, by_face=by_face)


async def _plugin_runtime_async(ctx: Context, impl: Implementation):
    """(runtime, session) a plugin runs in: its sandbox, prepared, with its requirements installed."""
    # The image the plugin names, as for an export or a render implementation
    # (see 'Shape._run_implementation_locked'): a simulator that is not a wheel
    # - Gazebo - can only arrive in a sandbox built from an image that carries
    # it.
    #
    # Not held down to the CAD ceiling: the scene goes in as a file and JSON
    # comes out, so the wrapper never imports OCP (see 'wrapper_simulate').
    #
    # A plugin that needs a GPU ('gpu: true') runs where it can reach one (see
    # 'Context.get_python_runtime').
    runtime = ctx.get_python_runtime(
        version=impl.python_version(), image=impl.docker_image, cad=False, **output.gpu_argument(impl)
    )
    # In a layer over the sandbox's own environment, as an output
    # implementation's are (see 'Shape._run_implementation_locked'), resolved
    # against the indexes the plugin names besides PyPI.
    session = runtime.get_session("%s:%s" % (impl.section, impl.format_name))
    output.use_index_urls(runtime, session, impl.python_index_urls)
    await runtime.prepare_for_package(impl.project, session=session)
    # One at a time rather than with asyncio.gather(), for the reason
    # 'Shape._run_implementation_locked' installs them that way: the order a
    # package declares its requirements in is part of what it declared.
    for dep in impl.python_requirements:
        await runtime.ensure_async(dep, session=session)
    return runtime, session


def plugin_request(
    impl: Implementation,
    declaration,
    scene_file: str,
    subject: str,
    kind: str,
    budget: float,
    snapshot=None,
    video=None,
    world=None,
    impl_params=None,
    feed: typing.Optional[pc_feeds.Run] = None,
) -> dict:
    """What a simulation plugin is handed as 'request' (see 'wrapper_simulate').

    The plugin's own parameters, then the declaration's 'params' over them,
    then one run's '--impl-param' over both, then what this run is: the scene
    file and what it is of, the budget, and -- only where there is one to ask
    for -- the pictures, the video, the scene's world and the feed to write.

    'world' is the scene's, as 'Shape.world_facts()' resolved it: the gravity
    it states, in m/s^2, and the fluid it is filled with, as the material it
    names with that material's density and viscosity (see 'scene_world.facts').
    It is what an exporter that asked for 'properties' is handed as well, so a
    plugin whose scene format writes the world down -- MJCF, SDFormat -- finds
    it in the file, and one whose format cannot -- URDF has no gravity and no
    fluid -- finds it here rather than running every scene under its engine's
    own Earth in a vacuum. Left out for a scene that states neither, which is
    what a run of it has always been handed. A 'gravity' in the declaration's
    'params' is beside it rather than folded in: which of the two wins is the
    plugin's to apply, and every plugin applies it the same way -- the
    declaration's over the scene's.
    """
    request = dict(impl.parameters)
    request.update(declaration.params)
    # One run's '--impl-param' over both: the more specific answer.
    request.update(impl_params or {})
    request.update(
        {
            "scene_file": os.path.abspath(scene_file),
            "scene_format": impl.config.get("format"),
            "scene_name": os.path.splitext(os.path.basename(scene_file))[0],
            "subject": subject,
            "subject_kind": kind,
            "simulation": declaration.name,
            # The run's budget as it was resolved, whatever stated it: the
            # wrapper holds the run to it, and a plugin can see how long it has.
            TIMEOUT_KEY: budget,
        }
    )
    if snapshot:
        # The pictures to take, and from where; see 'snapshot_request'.
        request["snapshot"] = snapshot
    if video:
        # The video to record of the whole run; see 'video_request'.
        request["video"] = video
    if world:
        request[output.WORLD_KEY] = world
    if declaration.forces:
        # What a stream does to a body, whichever way it meets it ('cae_from.forces_async').
        request[AERO] = declaration.forces
    if feed is not None:
        # The feed to write, into the spool PartCAD takes it out of as it runs.
        request.update(feed.request())
    return request


async def _with_forces_async(ctx: Context, shape: Shape, declaration, scene: Scene, world, impl, stored: bool):
    """'declaration' with what its 'aero:' comes to, as a copy: the other scenario is asked here, before the run.

    Raises:
        SimulationConfigError: the engine reads none, the world has nothing to push with, or what it names is not
            there, is no such answer or could not be worked out.
        cae.NotRun: 'stored', and it was not asked before.
        cae_from.ProducerFailed: it was asked and did not answer, which is not this engine's doing.
    """
    if AERO not in impl.reads:
        raise SimulationConfigError(
            "'%s:' states '%s:', and %s:%s does not read it: the body would be pushed by none of it. Name an engine that does"
            % (declaration.label, AERO, impl.project.name, impl.format_name)
        )
    if not (world or {}).get("medium"):
        raise SimulationConfigError(
            "'%s:' states '%s:', and its scene is a vacuum: name a 'medium:' for it to be of"
            % (declaration.label, AERO)
        )
    chosen = copy.copy(declaration)
    chosen.conditions()
    try:
        chosen.forces, source = await cae_from.forces_async(
            ctx, shape, declaration, declaration.aero, scene, world or {}, stored
        )
    except pc_cae.CaeConfigError as e:
        raise SimulationConfigError(str(e)) from e
    chosen.made_of = [source]
    return chosen


async def _run_plugin_async(
    ctx: Context,
    impl: Implementation,
    directory: str,
    scene_file: str,
    declaration,
    subject: str,
    kind: str,
    snapshot=None,
    video=None,
    world=None,
    impl_params=None,
    feed: typing.Optional[pc_feeds.Run] = None,
) -> dict:
    """Start the plugin in its sandbox and return the JSON it produced.

    Never waits longer than the run's budget (see 'run_budget') and a grace
    period beside it, and never returns anything but an answer: a run that did
    not finish raises 'SimulationTimeout', a plugin that ended without an answer
    'SimulationCrash'. What the plugin is handed is 'plugin_request()'.
    """
    script = await output.materialize_script(ctx, impl)
    plugin_name = "%s:%s" % (impl.project.name, impl.format_name) if impl.project is not None else impl.format_name
    budget, budget_source = run_budget(ctx, impl, declaration)

    request = plugin_request(
        impl, declaration, scene_file, subject, kind, budget, snapshot, video, world, impl_params, feed
    )

    runtime, session = await _plugin_runtime_async(ctx, impl)

    command = [
        wrapper.get("simulate.py"),
        # The wrapper's first positional argument is the directory a plugin may
        # write artifacts into; the second is where it runs, as for every other
        # wrapper.
        os.path.abspath(directory),
        os.path.abspath(impl.project.config_dir),  # pyright: ignore[reportOptionalMemberAccess]
        # The script, on the command line rather than in the request: an
        # argument is rewritten to wherever a sandbox that sends files put it,
        # and the request is not (see 'wrapper_simulate.SCRIPT_ARGUMENT').
        os.path.abspath(script),
    ]
    # A sandbox that sends files rather than sharing a directory has to be told
    # what comes back: the pictures and the video are written into the run
    # directory, so the run directory does. The scene goes the other way without being named,
    # because the directory is an argument (see 'input_dirs_for').
    # Handed on as it is where it is the record held open: what comes back is
    # written through its descriptor, never by its path
    # ('container_files.write_back').
    extra = request_paths.written(runtime, directory)
    if feed is not None:
        # The spool's path on the command line too, for a sandbox that is sent
        # files to rewrite; and the spool written into, for one to send back
        # what was left in it - through its descriptor ('container_files').
        command = request_paths.carry(command, request, [pc_feed.SPOOL_KEY])
        extra = request_paths.written(runtime, directory, feed.spool.record)
        # And the one thing of the run that may be read while it runs, in a
        # sandbox that is sent files: its spool, by the path it is collected by
        # ('feeds.Run').
        extra.update(request_paths.live(runtime, collect=[feed.spool.path]))
    try:
        # Stopped where it waits when the request it runs for is cancelled - by
        # its client, or because the client went away: the plugin's process
        # tree is killed (and, in a sandbox sent its files, the command in its
        # container), and whoever listens to its feed is told the run is over.
        # A run nobody waits for went on to its budget otherwise.
        running = interruption.interruptible(
            runtime.run_async(
                command,
                shape_envelope.serialize(request),
                session=session,
                # Longer than the budget: the wrapper stops the run when the budget
                # is spent and says so, which is the better report, and this is for
                # the run it could not stop. 'communicate' kills the process tree.
                timeout=budget + TIMEOUT_GRACE,
                **extra,
            )
        )
        if feed is not None:
            # Taken out of the spool as it runs: live, and what ran is there
            # whatever becomes of the run.
            running = feed.watch_async(running, runtime)
        exitcode, response_serialized, errors = await running
    except (asyncio.TimeoutError, TimeoutError):
        raise SimulationTimeout(timeout_report(plugin_name, budget, budget_source, killed=True), budget, plugin_name)

    try:
        result = read_answer(response_serialized)
    except ValueError as e:
        # Read before the exit status: an answer that is not one is the more
        # specific thing to say, and the status of a run that wrote one is
        # usually the wrapper failing over it.
        if exitcode == 0:
            raise SimulationCrash(
                crash_report(plugin_name, "answered with something that is not a result (%s)" % e, errors)
            )
        result = None
    if result is not None and result.get(TIMED_OUT_KEY):
        # The wrapper's own answer for a run whose budget it saw spent; it
        # stopped everything the plugin had started, inside the sandbox.
        raise SimulationTimeout(timeout_report(plugin_name, budget, budget_source), budget, plugin_name)
    # Only on a non-zero exit. 'RuntimePython' clears stderr for a run it
    # considers successful, but it decides that on the raw 'returncode' -
    # *before* normalizing the two Windows fault codes it deliberately forgives
    # (see 'run_async_onced_locked'). So a forgiven crash arrives here as
    # exitcode 0 with stderr still set, and raising on stderr alone would fail a
    # run the runtime just decided to let through. A wrapper that really failed
    # says so in its result, which the 'success' check below reads.
    if exitcode != 0:
        raise SimulationCrash(
            crash_report(plugin_name, "ended without an answer: %s" % describe_exit_code(exitcode), errors),
            exitcode,
        )
    if result is None:
        raise SimulationCrash(crash_report(plugin_name, "exited cleanly and produced no result", errors), exitcode)
    if not result.get("success", False):
        raise Exception(result.get("exception") or "the simulation failed")
    output.report_messages(result, declaration.name)
    return result


# What of 'STATE' everything downstream needs of a reading: what a body is drawn
# by. The rest is what an engine may not know.
_STATE_OF_BODY = ("pos", "quat")


def missing_of_state(result) -> list:
    """What the readings of a run leave out of what every engine is to report, as 'STATE' names it; empty for nothing."""
    missing: dict = {}
    for moment in ("before", "after"):
        reading = result.get(moment) if isinstance(result, dict) else None
        if not isinstance(reading, dict):
            missing["'%s'" % moment] = None
            continue
        bodies = reading.get("bodies")
        if "time" not in reading:
            missing["'time'"] = None
        if not isinstance(bodies, dict):
            missing["'bodies'"] = None
            continue
        for body in bodies.values():
            for key in _STATE_OF_BODY:
                if not isinstance(body, dict) or key not in body:
                    missing["'bodies.<name>.%s'" % key] = None
    return list(missing)


def validate(declaration: SimulationDeclaration, result: dict, object_name: str):
    """Evaluate a declaration's ``validation:``, or None when it states none.

    Each criterion is handed ``before``, ``after`` and, beside them, ``result``
    -- the whole of what the plugin returned, for a validation that needs
    something the plugin states outside the two. What is inside any of them is
    the plugin's business; this only carries them across.

    An expression that raises is a failure of the validation and not of the
    simulation: the run happened, and what did not work is the claim made about
    it. Reported with the exception, because "TypeError" on its own tells
    whoever wrote it nothing.
    """
    verdict, problem = _evaluate(declaration, result, object_name)
    if problem:
        pc_logging.error(problem)
    return verdict


def validation_problem_prefix(object_name: str, name: str) -> str:
    """How a problem '_evaluate' finds starts: whose run and which simulation, then what went wrong.

    A log line needs both names; the sheet of the run says them in its title,
    and says the rest of the sentence after "Validation" ('run_legend').
    """
    return "%s: the 'validation' of the simulation '%s' " % (object_name, name)


def _evaluate(declaration: SimulationDeclaration, result: dict, object_name: str):
    """'validate' without the logging: the verdict, and why it could not be reached.

    The second is None unless the expression would not compile or raised, and
    is then the sentence 'validate' logs. Returned rather than logged so that
    'run_async' can leave the saying of it to its caller (see its ``report``),
    and so that 'pc qual test' can put it in the one line its verdict is.
    """
    verdict = _judge(declaration, result, object_name)
    return (None, None) if verdict is None else (verdict["holds"], verdict["problem"])


def _judge(
    declaration: SimulationDeclaration,
    result: dict,
    object_name: str,
    resolve: typing.Optional[typing.Callable] = None,
    facts: typing.Optional[dict] = None,
    not_known: typing.Optional[typing.Callable] = None,
    label: typing.Optional[str] = None,
) -> typing.Optional[dict]:
    """What a declaration's criteria make of a run, as 'partcad.validation.judge' says it; None when it states none.

    'facts' is what PartCAD knows of the object itself ('partcad.subject_facts'),
    which a criterion reads beside what the plugin reported.
    """

    def unknown(whose, name):
        sentence = not_known(whose, name) if not_known is not None else None
        return None if sentence is None else (sentence, None)

    return pc_validation.judge(
        declaration.validation,
        {**(facts or {}), "before": result.get("before"), "after": result.get("after"), "result": result},
        # The label every problem starts with, which the sheet of a run takes
        # off again ('validation_problem_prefix'): one spelling of it.
        label or validation_problem_prefix(object_name, declaration.name).rstrip(),
        source="<validation:%s>" % declaration.name,
        resolve=resolve,
        # 'result["after"]' is 'after', and is said to have been read as that.
        aliases={"result": ("before", "after")},
        unknown=unknown,
    )


async def _judge_async(
    ctx: Context, shape: Shape, scene: Scene, world, declaration, result: dict, object_name: str, label=None
):
    """'_judge' with what its criteria read of the object, and over the object's parameters: 'shape', as it is made."""
    if not declaration.validation:
        return None

    def placed(point):
        """A point of the object in the world, where the scene puts the object as it is told to."""
        parameters = (getattr(scene, "config", None) or {}).get("parameters") or {}
        if SUBJECT_OFFSET_PARAMETER not in parameters:
            raise ValueError("the scene %s says itself where the object goes" % declaration.scene)
        # In 'wrappers', which 'partcad.physics' puts on the path.
        import urdf_common  # pyright: ignore[reportMissingImports]

        rotation, translation = urdf_common.from_packed(declaration.offset)
        turned = urdf_common.rotate_vec(rotation, point)
        return [turned[axis] + translation[axis] for axis in range(3)]

    facts, not_known = await subject_facts.read_async(
        ctx,
        shape,
        declaration.validation,
        gravity=(world or {}).get("gravity"),
        placed=placed,
        but=("before", "after", "result"),
    )
    verdict = _judge(
        declaration,
        result,
        object_name,
        resolve=subject_facts.resolver(shape),
        facts=facts,
        not_known=not_known,
        label=label,
    )
    if verdict is not None and facts:
        verdict["facts"] = facts
    return verdict


async def judge_async(
    ctx: Context, shape: Shape, declaration: SimulationDeclaration, result: dict, validation, label: str
) -> dict:
    """What a run of 'declaration' comes to by criteria other than its own: those a requirement states.

    'result' is what the engine returned, and 'label' what a sentence about a
    criterion starts with.
    """
    declaration = copy.copy(declaration)
    declaration.validation = validation
    scene = _resolve_scene_of(ctx, shape, getattr(shape, "kind", None) or cae_kinds.PART, declaration)
    await scene.prepare_async()
    object_name = "%s:%s" % (shape.project_name, shape.name)
    verdict = await _judge_async(
        ctx,
        await _as_made_async(ctx, shape, object_name),
        scene,
        scene.world_facts(ctx),
        declaration,
        result,
        object_name,
        label=label,
    )
    assert verdict is not None  # it states criteria
    return verdict


# ---------------------------------------------------------------------------
# Saying what came of it
# ---------------------------------------------------------------------------


def dysfunction_report(
    object_name: str, simulation_name: str, plugin: str, error, remedy: typing.Optional[str] = None
) -> str:
    """Why a simulation produced no answer, as the failure a user has to act on.

    The report 'partcad.cae.dysfunction_report()' writes for an analysis and
    'partcad.cam.dysfunction_report()' for a route, and for the same reason:
    what the plugin said is relayed verbatim, because only it knows what went
    wrong, and what PartCAD adds is the two things the sentence usually omits
    and the reader always needs -- which plugin was asked, and which machine it
    did not work on. "No module named 'mujoco'" is a puzzle; the same sentence
    under '//...:mujoco' on Windows-AMD64 is an answer.
    """
    import platform

    lines = [
        "%s: the simulation '%s' could not be run by %s" % (object_name, simulation_name, plugin),
        "\t%s" % str(error).replace("\n", "\n\t"),
        "\tplatform: %s-%s, Python %s" % (platform.system(), platform.machine(), platform.python_version()),
    ]
    if remedy:
        lines.append("\t%s" % remedy)
    return "\n".join(lines)


async def analyze_async(
    ctx: Context,
    shape: Shape,
    scenario: typing.Optional[str] = None,
    implementation: typing.Optional[str] = None,
    impl_params: typing.Optional[dict] = None,
    viewport: typing.Optional[dict] = None,
    listener: typing.Optional[pc_feeds.Listener] = None,
    stored: bool = False,
) -> dict:
    """One scenario of an object's multibody, answered as every analysis is: 'Shape.analyze_async' for 'multibody'.

    What an analysis answers with - 'scenario', 'desc', 'validation' with its
    criteria, 'implementation', 'findings', 'record', 'kept' - and, as what was
    measured, the state the run began in and the one it ended in ('before',
    'after'), everything the engine returned ('result'), and the pictures and the
    video it took. A run has no model of its own, so 'filepath' is None. 'run' is
    the run itself ('SimulationResult'), for a caller that draws it: not data,
    and in no answer to a client.

    Raises:
        CaeConfigError: the object declares no such scenario, or names a scene
            or an engine that is not there.
        CaeFailed: the engine was asked and did not deliver.
        runtime.SandboxUnavailable: there is nothing to run it in.
    """
    what = "%s:%s" % (shape.project_name, shape.name)
    scenarios = of_shape(shape)
    if not scenarios:
        raise pc_cae.CaeConfigError("%s declares no '%s' section, so there is nothing to simulate" % (what, SECTION))
    # One of its own scenarios, which are declarations.
    chosen = typing.cast(SimulationDeclaration, pc_cae.choose(scenarios, scenario, what, pc_cae.MULTIBODY))
    chosen.conditions()
    # Unreported: whoever asked says what came of it, as for every analysis.
    result = await run_async(
        ctx,
        shape,
        getattr(shape, "kind", None) or cae_kinds.PART,
        chosen,
        report=False,
        plugin=implementation,
        viewport=viewport,
        impl_params=impl_params,
        listener=listener,
        **({"cached_only": True} if stored else {}),
    )
    if result.uncached:
        raise pc_cae.NotRun("%s: %s has not been run" % (what, pc_cae.titled(pc_cae.MULTIBODY, chosen.name)))
    if result.error is not None:
        if isinstance(result.exception, pc_runtime.SandboxUnavailable):
            raise result.exception
        if isinstance(result.exception, cae_from.ProducerFailed):
            raise result.exception
        if result.misconfigured or result.plugin is None:
            raise pc_cae.CaeConfigError(
                "%s: %s could not be run: %s" % (what, pc_cae.titled(pc_cae.MULTIBODY, chosen.name), result.error)
            )
        raise pc_cae.CaeFailed(
            pc_cae.dysfunction_report(
                what, pc_cae.MULTIBODY, result.plugin_name, result.exception or result.error, scenario=chosen.name
            )
        )
    if result.state_problem:
        # Said here: the run was asked not to report.
        pc_logging.warning(result.state_problem)
    answer = result.result if isinstance(result.result, dict) else {}
    made_of = result.made_of
    return {
        "scenario": chosen.name,
        "desc": chosen.desc,
        "implementation": result.plugin_name,
        "filepath": None,
        "extension": None,
        "findings": result.findings,
        pc_cae.VALIDATION: result.verdict,
        "scene": chosen.scene,
        "before": answer.get("before"),
        "after": answer.get("after"),
        "result": answer,
        "snapshots": dict(result.snapshots),
        "video": result.video,
        "notes": cae_from.said_of(made_of) + output.messages(answer, output.NOTES_KEY),
        **({cae_from.MADE_OF: made_of} if made_of else {}),
        "kept": list(result.kept),
        records.KEY: result.record,
        RUN_KEY: result,
    }


# Under what 'analyze_async' hands over the run itself, beside the data of it.
RUN_KEY = "run"


def validation_report(result: SimulationResult) -> str:
    """Why a run that happened is not what the declaration said would happen.

    The expression is quoted, because it is the claim that failed and the reader
    has to see which one -- an object can declare several, and the package may
    have been edited since anybody last read it. What the plugin reported is
    not: it is the plugin's own vocabulary and often long, and ``pc qual test --simulation --json``
    prints the whole of it for the one run somebody wants to look into.
    """
    declaration = result.declaration
    if result.problem:
        # The expression never reached a verdict, which says more about it than
        # "does not hold" would.
        head = result.problem
    else:
        head = "%s: the simulation '%s' ran, and its 'validation' does not hold" % (
            result.object_name,
            declaration.name,
        )
    expression = "\n\t\t".join(pc_validation.criteria_lines(result.verdict)) or pc_validation.quoted(
        pc_validation.text_of(declaration.validation)
    )
    return "%s\n\tvalidation:\n\t\t%s\n\t'pc qual test --simulation --json' prints what %s reported" % (
        head,
        expression,
        result.plugin_name,
    )
