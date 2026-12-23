#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import pytest
from packaging.specifiers import SpecifierSet

from partcad import sandbox_versions


@pytest.mark.parametrize(
    "asked, minimum, expected",
    [
        # Below the floor: the floor wins.
        ("3.10", "3.11", "3.11"),
        # At or above it: what the package asked for wins.
        ("3.11", "3.11", "3.11"),
        ("3.12", "3.11", "3.12"),
        ("3.14", "3.11", "3.14"),
        # Compared numerically, not lexicographically -- "3.9" sorts after
        # "3.11" as a string, which is exactly the bug this guards against.
        ("3.9", "3.11", "3.11"),
        ("3.100", "3.11", "3.100"),
    ],
)
def test_at_least(asked, minimum, expected):
    assert sandbox_versions.at_least(asked, minimum) == expected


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


def test_nlopt_range_still_reconciles_like_a_pin():
    """A range must not weaken the guard that forces the CAD stack's versions.

    'reconcile_requirement' finds a pin by distribution name, so the specifier
    has to stay parseable by 'distribution_name' -- a range written in a way that
    did not would silently stop overriding a package's own nlopt version, which
    is the drift PINNED_REQUIREMENTS exists to prevent.
    """
    assert sandbox_versions.distribution_name(sandbox_versions.NLOPT) == "nlopt"
    reconciled, superseded = sandbox_versions.reconcile_requirement("nlopt==2.7.1")
    assert reconciled == sandbox_versions.NLOPT
    assert superseded == "nlopt==2.7.1"
    # And an environment marker the caller attached still survives the override.
    reconciled, _ = sandbox_versions.reconcile_requirement('nlopt==2.7.1; sys_platform == "linux"')
    assert reconciled == '%s; sys_platform == "linux"' % sandbox_versions.NLOPT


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
    "asked, maximum, expected",
    [
        # Above the ceiling: the ceiling wins.
        ("3.15", "3.14", "3.14"),
        ("4.0", "3.14", "3.14"),
        # At or below it: what the package asked for wins.
        ("3.14", "3.14", "3.14"),
        ("3.11", "3.14", "3.11"),
        # A patch component compares numerically, the way at_least's does: as
        # strings "3.9" would sort above "3.14".
        ("3.9", "3.14", "3.9"),
    ],
)
def test_at_most(asked, maximum, expected):
    assert sandbox_versions.at_most(asked, maximum) == expected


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
        (">=3.12", True),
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
    """Otherwise every package that names no interpreter is silently held down."""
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
