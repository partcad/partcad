#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import pytest
from packaging.specifiers import SpecifierSet

from partcad import sandbox_versions


def test_cad_pins_are_exact():
    """The CAD stack has to be pinned, not floated.

    Two different OCP builds in one sandbox crash the wrapper process with no
    traceback, so these may not drift apart on their own.

    NLOPT is deliberately absent: the rule is about the packages that write the
    OCP native module, and nlopt writes none of it. The test below explains why
    it cannot be a single version.
    """
    for pin in (
        sandbox_versions.CADQUERY_OCP,
        sandbox_versions.OCPSVG,
        sandbox_versions.BUILD123D,
        sandbox_versions.CADQUERY,
        sandbox_versions.OCP_TESSELLATE,
    ):
        assert "==" in pin, pin


def test_nlopt_spans_the_platform_gap():
    """nlopt is the one CAD requirement no single version can satisfy.

    2.10.0 and 2.11.0 publish no macOS x86_64 wheel and no sdist either, so an
    exact pin at one of them leaves pip with no candidate at all and every
    script-defined part on an Intel Mac dies on a missing import. 2.9.1 is the
    last release that does publish one, so the specifier has to admit both ends
    and let each platform resolve to the newest it can install.

    Asserted on the parsed specifier rather than on the text. Both bounds have to
    be *inclusive*: '>2.9.1,<2.11.0' reads almost the same and contains both
    version numbers, so a substring check passes for it while it admits neither
    the version Intel macOS needs nor the one every other platform gets.
    """
    specifier = SpecifierSet(sandbox_versions.NLOPT.partition("nlopt")[2])
    # The two that matter, each the answer on some platform.
    assert "2.9.1" in specifier
    assert "2.11.0" in specifier
    # And both bounds still bite, so this stays a closed range rather than drift.
    # The ceiling is the half that is easy to lose: without it the specifier
    # admits whatever nlopt publishes next, sight unseen, which is the opposite
    # of the "as deterministic as an exact pin" property the comment beside
    # NLOPT claims for it.
    assert "2.8.0" not in specifier
    assert "2.11.1" not in specifier
    assert "==" not in sandbox_versions.NLOPT


def test_a_request_the_default_satisfies_is_the_default():
    """So that everything that can share the default stack does, however it was spelled."""
    for request in ["cadquery", "CadQuery", "cadquery>=2.5", "cadquery~=2.8", str(sandbox_versions.CADQUERY)]:
        assert sandbox_versions.resolve_requirement(request) == sandbox_versions.CADQUERY, request
        assert not sandbox_versions.departs_from_defaults(request), request


@pytest.mark.parametrize(
    "request_",
    [
        "cadquery==2.7.0",
        "cadquery<2.8",
        "cadquery_ocp==7.7.2",
        "CadQuery.OCP==7.7.2",
        "cadquery_.-ocp==7.7.2",
        "OCP_Tessellate==3.0.9",
        "build123d[ocp_vscode]==0.8.0",
        "cadquery @ git+https://github.com/CadQuery/cadquery.git",
    ],
)
def test_a_request_the_default_does_not_satisfy_is_kept_as_it_is(request_):
    """Never exchanged for the default: it departs from it, and is met or is an error.

    Whatever the spelling: pip takes '.', '-' and '_' for one another and
    collapses runs of them.
    """
    assert sandbox_versions.resolve_requirement(request_) == request_
    assert sandbox_versions.departs_from_defaults(request_)
    assert request_ in sandbox_versions.own_requirements([sandbox_versions.CADQUERY, request_])


def test_what_a_request_says_besides_its_version_is_kept():
    """The extras and the condition are part of what was asked for."""
    marked = 'build123d; sys_platform == "linux"'
    assert sandbox_versions.resolve_requirement(marked) == '%s; sys_platform == "linux"' % sandbox_versions.BUILD123D
    extra = sandbox_versions.resolve_requirement("build123d[ocp_vscode]")
    assert extra == str(sandbox_versions.BUILD123D).replace("==", "[ocp_vscode]==")


def test_what_is_not_the_stack_departs_from_nothing():
    """Other packages are the package's own business, and are laid over the default stack."""
    for request in ["sdf-fork", "numpy>=2.2,<3", "requests", "nlopt==2.9.1"]:
        assert sandbox_versions.resolve_requirement(request) == request
        assert not sandbox_versions.departs_from_defaults(request)


def test_a_default_is_only_what_nobody_asked_for():
    """The same text written by somebody is a request."""
    assert isinstance(sandbox_versions.CADQUERY, sandbox_versions.Default)
    assert not isinstance(str(sandbox_versions.CADQUERY), sandbox_versions.Default)


def test_an_environment_of_its_own_is_given_one_ocp():
    """The one its libraries bring, or the one asked for; never the default beside either."""
    own = sandbox_versions.own_requirements(
        [sandbox_versions.CADQUERY, sandbox_versions.CADQUERY_OCP, "cadquery==2.7.0", sandbox_versions.OCP_TESSELLATE]
    )
    assert own == ["cadquery==2.7.0", "ocp-tessellate"]
    # Where nothing brings one, the default is asked for by its name.
    own = sandbox_versions.own_requirements([sandbox_versions.OCP, "ocp-tessellate==3.3.0"])
    assert own == ["cadquery-ocp-novtk", "ocp-tessellate==3.3.0"]


def test_what_goes_with_each_ocp():
    installed = {"cadquery-ocp": "7.8.1.1.post1", "ocpsvg": "0.7.0", "ocp-gordon": "0.1.18"}
    assert sandbox_versions.companions_out_of_step(installed) == ["ocpsvg>=0.4,<0.6"]
    assert sandbox_versions.companions_out_of_step({**installed, "ocpsvg": "0.5.0"}) == []
    assert sandbox_versions.companions_out_of_step({"ocpsvg": "0.7.0"}) == []
    of_ocp_8 = {"cadquery-ocp-novtk": "8.0.1.2.0", "ocpsvg": "0.7.0", "ocp-gordon": "0.3.1", "build123d": "0.14.0"}
    assert sandbox_versions.companions_out_of_step(of_ocp_8) == []


def test_a_build123d_that_bounds_no_ocp_is_given_one_it_runs_on():
    installed = {"build123d": "0.8.0", "cadquery-ocp": "8.0.1.2.0", "ocpsvg": "0.7.0"}
    assert "cadquery-ocp<7.8" in sandbox_versions.companions_out_of_step(installed)
    assert sandbox_versions.companions_out_of_step({**installed, "cadquery-ocp": "7.7.2"}) == ["ocpsvg<0.4"]
    assert sandbox_versions.companions_out_of_step({**installed, "cadquery-ocp": "7.7.2", "ocpsvg": "0.3.4"}) == []
    # One that does bound it is pip's to match.
    assert sandbox_versions.companions_out_of_step({"build123d": "0.9.0", "cadquery-ocp": "7.8.1.1"}) == []


def test_what_is_on_nanocct_goes_with_a_build123d_that_is():
    installed = {"cadquery-ocp": "7.9.3.1.1", "nanocct": "8.0.2.2", "ocpsvg": "0.8.0", "ocp-gordon": "0.4.0"}
    assert sandbox_versions.companions_out_of_step({**installed, "build123d": "0.15.0"}) == []
    assert sandbox_versions.companions_out_of_step({**installed, "build123d": "0.12.0"}) == [
        "ocpsvg>=0.6,<0.7",
        "ocp-gordon>=0.2,<0.3",
    ]


def test_nanocct_by_name_is_a_part_of_the_stack():
    """It is installed with the build123d that is on it, and never beside the default one."""
    assert sandbox_versions.departs_from_defaults("nanocct==8.0.2.2")


def test_which_defaults_gave_way():
    own = sandbox_versions.own_requirements([sandbox_versions.CADQUERY, sandbox_versions.NLOPT, "numpy==1.26.4"])
    held = {"cadquery": "2.4.0", "nlopt": "2.10.0", "numpy": "1.26.4"}
    assert sandbox_versions.defaults_given_way(own, held) == [(sandbox_versions.CADQUERY, "2.4.0")]


@pytest.mark.parametrize("python, has_one", [("3.10", False), ("3.11", True), ("3.14", True), ("3.15", False)])
def test_whether_the_default_cadquery_can_be_had(python, has_one):
    said = sandbox_versions.unavailable(sandbox_versions.CADQUERY, python)
    assert (said is None) is has_one
    # What somebody asked for is pip's to find or not.
    assert sandbox_versions.unavailable("cadquery==2.8.0", python) is None


def test_default_python_version_is_supported():
    """The default sandbox interpreter has to be one PartCAD itself supports."""
    major, minor = (int(part) for part in sandbox_versions.DEFAULT_PYTHON_VERSION.split("."))
    assert (major, minor) >= (3, 10)
    assert (major, minor) <= (3, 14)


@pytest.mark.parametrize(
    "version, minimum, expected",
    [
        ("3.10", "3.11", False),
        ("3.11", "3.11", True),
        ("3.14", "3.11", True),
        # Numeric, not lexicographic: "3.9" > "3.11" as strings.
        ("3.9", "3.11", False),
    ],
)
def test_is_at_least(version, minimum, expected):
    assert sandbox_versions.is_at_least(version, minimum) is expected


@pytest.mark.parametrize(
    "python_version, expected",
    [
        # Below 3.10 no release of the backport at its floor installs, so it is
        # not asked for: a 3.9 sandbox failed to provision over it (with a
        # failed install failing the sandbox), 'python --version' and all.
        ("3.9", None),
        # Below 3.14 the backport is what provides 'compression.zstd'...
        ("3.10", sandbox_versions.ZSTD),
        ("3.13", sandbox_versions.ZSTD),
        # ...and from 3.14 the standard library has it, while the backport
        # refuses to install there at all.
        ("3.14", None),
        ("3.15", None),
    ],
)
def test_zstd_requirement(python_version, expected):
    assert sandbox_versions.zstd_requirement(python_version) == expected


@pytest.mark.parametrize(
    "python_version, exact, expected",
    [
        # No free-threaded CPython below 3.13, and conda-forge's build strings
        # there end in "_cpython" rather than "_cp312" -- a pin would match
        # nothing and fail the solve, so there must not be one.
        ("3.10", True, None),
        ("3.11", True, None),
        ("3.12", True, None),
        # From 3.13 on, conda-forge carries "*_cp313"/"*_cp313t" builds of the
        # very same release and the GIL one has to be named.
        ("3.13", True, "python_abi==3.13=*_cp313"),
        ("3.14", True, "python_abi==3.14=*_cp314"),
        # conda takes the single-'=' spelling that the python spec uses there.
        ("3.14", False, "python_abi=3.14=*_cp314"),
        # A patch version is only documented away, not prevented: the package
        # schema's 'pythonVersion' pattern accepts "3.13.1" and nothing between
        # it and the sandbox trims it. python_abi is versioned by ABI, so both
        # halves have to come out "3.13"/"cp313" all the same -- "==3.13.1" names
        # a release conda-forge never published and "*_cp3131" names no ABI at
        # all, and the pair fails the solve rather than anything actionable.
        ("3.13.1", True, "python_abi==3.13=*_cp313"),
        ("3.14.0", False, "python_abi=3.14=*_cp314"),
    ],
)
def test_python_abi_requirement(python_version, exact, expected):
    assert sandbox_versions.python_abi_requirement(python_version, exact=exact) == expected


def test_python_abi_requirement_never_names_the_free_threaded_abi():
    """The whole point: the pin must not end in the 't' suffix.

    A "*_cp314t" sandbox has no CAD wheels at all -- cadquery-ocp and nlopt
    publish "cp314-cp314" and nothing else -- so every script-defined part in it
    dies with "No module named 'OCP'".
    """
    for python_version in ("3.13", "3.14"):
        requirement = sandbox_versions.python_abi_requirement(python_version)
        assert requirement is not None
        assert not requirement.endswith("t")


def test_cadquery_floor_excludes_the_oldest_supported_python():
    """CadQuery publishes nothing for 3.10, so sandboxes there must skip it."""
    assert not sandbox_versions.is_at_least("3.10", sandbox_versions.MIN_PYTHON_VERSION_CADQUERY)
    assert sandbox_versions.is_at_least("3.11", sandbox_versions.MIN_PYTHON_VERSION_CADQUERY)


@pytest.mark.parametrize(
    "asked, default, expected, minimum",
    [
        # A version is a request, and comes out as it went in.
        ("3.12", "3.11", "3.12", None),
        ("=3.12", "3.11", "3.12", None),
        ("3.12.4", "3.11", "3.12.4", None),
        ("3.9", "3.11", "3.9", None),
        (3.12, "3.11", "3.12", None),
        # Nothing asked for: the default.
        (None, "3.11", sandbox_versions.Default("3.11"), None),
        # A range: the default where that is in it, and its oldest where not.
        (">=3.10", "3.11", sandbox_versions.Default("3.11"), "3.10"),
        (">= 3.11", "3.11", sandbox_versions.Default("3.11"), "3.11"),
        (">=3.13", "3.11", sandbox_versions.Default("3.13"), "3.13"),
        # Compared as numbers: as strings "3.9" sorts after "3.11".
        (">=3.9", "3.11", sandbox_versions.Default("3.11"), "3.9"),
        (">3.12", "3.11", sandbox_versions.Default("3.13"), "3.13"),
        (">=3.11.4", "3.11", sandbox_versions.Default("3.11.4"), "3.11.4"),
        # One resolved already, against a default of its own.
        (sandbox_versions.Default("3.14"), "3.13", sandbox_versions.Default("3.13"), None),
        (sandbox_versions.Default("3.14", minimum="3.14"), "3.13", sandbox_versions.Default("3.14"), "3.14"),
    ],
)
def test_the_python_that_is_asked_for_is_the_one_or_a_default(asked, default, expected, minimum):
    resolved = sandbox_versions.resolve_python_version(asked, default=default)
    assert resolved == expected
    assert isinstance(resolved, sandbox_versions.Default) == isinstance(expected, sandbox_versions.Default)
    assert getattr(resolved, "minimum", None) == minimum


@pytest.mark.parametrize("asked", ["newest", "3", "<3.12", ">=3.11,<3.13", "", "3.12rc1"])
def test_a_python_that_cannot_be_read_is_an_error(asked):
    with pytest.raises(ValueError, match="not a Python version"):
        sandbox_versions.resolve_python_version(asked)


@pytest.mark.parametrize(
    "asked, actual, expected",
    [("3.12", "3.12", True), ("3.12", "3.12.4", True), ("3.12.4", "3.12.4", True), ("3.12.4", "3.12.5", False)]
    + [("3.1", "3.12", False), ("3.12", "3.13", False)],
)
def test_which_python_is_the_one_asked_for(asked, actual, expected):
    assert sandbox_versions.python_is(asked, actual) is expected


@pytest.mark.parametrize(
    "asked, expected",
    [
        # Below the floor no wheel of the stack exists either.
        ("3.9", False),
        ("3.9.18", False),
        (sandbox_versions.MIN_PYTHON_VERSION_CAD, True),
        ("3.10", True),
        ("3.11", True),
        (sandbox_versions.MAX_PYTHON_VERSION_CAD, True),
        # A patch release of the ceiling is the ceiling.
        (sandbox_versions.MAX_PYTHON_VERSION_CAD + ".2", True),
        ("3.15", False),
        ("3.15.1", False),
        ("4.0", False),
        # Unreadable: given the stack, as every sandbox was before the ceiling.
        ("3", True),
    ],
)
def test_carries_cad_stack(asked, expected):
    assert sandbox_versions.carries_cad_stack(asked) is expected


def test_the_default_python_carries_the_cad_stack():
    """What a package that names no Python renders on cannot be a sandbox without the stack."""
    assert sandbox_versions.carries_cad_stack(sandbox_versions.DEFAULT_PYTHON_VERSION)


def test_the_cad_ceiling_is_above_the_cadquery_floor():
    """The two bounds have to leave a sandbox somewhere to be.

    They move for unrelated reasons - the floor when CadQuery drops a Python,
    the ceiling when the pinned wheels gain one - so nothing but this says they
    have not crossed.
    """
    assert sandbox_versions.is_at_least(
        sandbox_versions.MAX_PYTHON_VERSION_CAD, sandbox_versions.MIN_PYTHON_VERSION_CADQUERY
    )
    # And CadQuery's floor is inside the stack's: a CadQuery sandbox has a stack.
    assert sandbox_versions.is_at_least(
        sandbox_versions.MIN_PYTHON_VERSION_CADQUERY, sandbox_versions.MIN_PYTHON_VERSION_CAD
    )


def test_the_default_python_is_one_the_pins_cover():
    """Otherwise every package that names no interpreter is given a sandbox without them."""
    assert sandbox_versions.is_at_least(
        sandbox_versions.MAX_PYTHON_VERSION_CAD, sandbox_versions.DEFAULT_PYTHON_VERSION
    )


# --------------------------------------------------------------------------- #
# The order several file types' requirements are installed in                 #
# --------------------------------------------------------------------------- #

OCP = sandbox_versions.CADQUERY_OCP
B3D = sandbox_versions.BUILD123D


def test_a_union_installs_what_build123d_overwrites_after_it():
    """STEP's list and then glTF's, each requirement once where it first appears, would end in build123d.

    Which leaves the sandbox's OCP without VTK: the very thing every single
    list is written to avoid, undone by putting two of them together.
    """
    order = sandbox_versions.install_order([OCP, B3D, OCP])
    assert order == [B3D, OCP]


def test_a_union_already_in_order_is_left_alone():
    """The render package's own list and the PNG file type's, as every render installs them."""
    requirements = ["ocpsvg==0.6.0", B3D, OCP, "svglib==1.5.1", "reportlab==4.4.3"]
    assert sandbox_versions.install_order(requirements) == requirements


def test_a_requirement_is_installed_once_however_it_is_spelled():
    """Compared as it would be installed: an unpinned name is the pin PartCAD installs for it."""
    order = sandbox_versions.install_order(["cadquery-ocp", "ezdxf==1.4.4", OCP])
    assert order == ["cadquery-ocp", "ezdxf==1.4.4"]


def test_nothing_else_moves(monkeypatch):
    """Only what something after it overwrites is moved, and the rest keep their places."""
    monkeypatch.setitem(sandbox_versions.GUARD_INVALIDATED_BY, "b==1", ("a==1",))
    assert sandbox_versions.install_order(["x==1", "a==1", "y==1", "b==1", "z==1"]) == [
        "x==1",
        "y==1",
        "b==1",
        "a==1",
        "z==1",
    ]


def test_two_that_overwrite_each_other_are_left_as_they_came(monkeypatch):
    """There is no order that leaves both installed, and inventing one would hide that."""
    monkeypatch.setitem(sandbox_versions.GUARD_INVALIDATED_BY, "b==1", ("a==1",))
    monkeypatch.setitem(sandbox_versions.GUARD_INVALIDATED_BY, "a==1", ("b==1",))
    assert sandbox_versions.install_order(["a==1", "b==1", "c==1"]) == ["c==1", "a==1", "b==1"]


# --------------------------------------------------------------------------- #
# The one platform the default is too new for                                 #
# --------------------------------------------------------------------------- #


@pytest.fixture
def on_intel_macos(monkeypatch):
    """What 'sandbox_versions' is on an Intel Mac, where three of the wheels CadQuery needs stop at cp313."""
    newest = sandbox_versions.MAX_PYTHON_VERSION_CADQUERY_INTEL_MACOS
    monkeypatch.setattr(sandbox_versions, "MAX_PYTHON_VERSION_CADQUERY", newest)
    monkeypatch.setattr(
        sandbox_versions, "DEFAULT_PYTHON_VERSION_CADQUERY", sandbox_versions.Default(newest, maximum=newest)
    )


def test_cadquery_is_built_for_the_default_python_everywhere_but_on_intel_macos():
    newest = sandbox_versions.MAX_PYTHON_VERSION_CADQUERY
    assert newest == ("3.13" if sandbox_versions.is_intel_macos() else sandbox_versions.MAX_PYTHON_VERSION_CAD)
    assert sandbox_versions.is_at_least(newest, sandbox_versions.DEFAULT_PYTHON_VERSION_CADQUERY)
    assert isinstance(sandbox_versions.DEFAULT_PYTHON_VERSION_CADQUERY, sandbox_versions.Default)


@pytest.mark.parametrize("requirement", [sandbox_versions.CADQUERY, sandbox_versions.NLOPT])
def test_what_intel_macos_has_no_wheel_of_is_unavailable_there_and_in_no_container(on_intel_macos, requirement):
    """A container is Linux whatever the machine is."""
    assert sandbox_versions.unavailable(requirement, "3.13") is None
    assert "to 3.13" in sandbox_versions.unavailable(requirement, "3.14")
    assert sandbox_versions.unavailable(requirement, "3.14", here=False) is None
    # The rest of the stack has its wheels there.
    assert sandbox_versions.unavailable(sandbox_versions.BUILD123D, "3.14") is None


def test_a_default_narrowed_for_cadquery_stays_in_the_range_it_was_chosen_in(on_intel_macos):
    default = sandbox_versions.DEFAULT_PYTHON_VERSION_CADQUERY
    of_a_package = sandbox_versions.resolve_python_version(">=3.12")
    narrowed = sandbox_versions.resolve_python_version(of_a_package, default=default)
    assert (narrowed, narrowed.minimum, narrowed.maximum) == ("3.13", "3.12", "3.13")
    # What was asked for is not narrowed: it is met, or it is an error.
    assert sandbox_versions.resolve_python_version("3.14", default=default) == "3.14"
    newer = sandbox_versions.resolve_python_version(sandbox_versions.resolve_python_version(">=3.14"), default=default)
    assert (newer, newer.maximum) == ("3.14", None)
