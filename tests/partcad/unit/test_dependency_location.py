#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What `pc ops deps add NAME LOCATION` reads LOCATION as: `partcad.dependency_location`.

Pure string work, so every spelling is tested on every OS -- a Windows path
on Linux, a POSIX one on Windows.
"""

from pathlib import Path

import pytest
import yaml

import partcad as pc
from partcad import dependency_location as dl
from partcad.project_factory import ImportConfiguration
from partcad.user_config import UserConfig


@pytest.mark.parametrize(
    "location",
    [
        # Linux and macOS
        "../std",
        "std",
        "./std",
        "/opt/pkgs/std",
        "/Users/me/pkgs/std",
        "~/pkgs/std",
        "pkgs/odd:name",
        "./odd:name",
        "/srv/a:b",
        # Windows
        "C:\\pkgs\\foo",
        "C:/pkgs/foo",
        "c:\\pkgs\\foo",
        "D:",
        "..\\std",
        ".\\std",
        "pkgs\\odd:name",
        "\\\\server\\share\\std",
    ],
)
def test_a_path_is_local(location):
    assert dl.classify(location) == ("local", "path")


@pytest.mark.parametrize(
    "location",
    [
        "https://github.com/partcad/partcad-index.git",
        "https://github.com/partcad/partcad-index",
        "http://example.com/repo.git",
        "ssh://git@github.com/partcad/partcad.git",
        "ssh://git@github.com:2222/partcad/partcad.git",
        "git://example.com/repo.git",
        "git+ssh://git@example.com/repo.git",
        "file:///home/me/repo",
        "file:///C:/repos/std",
        "git@github.com:partcad/partcad.git",
        "git@github.com:partcad/partcad",
        "github.com:partcad/partcad.git",
        "https://example.com/archive.tar.gz.git",
    ],
)
def test_a_url_or_scp_spelling_is_git(location):
    assert dl.classify(location) == ("git", "url")


@pytest.mark.parametrize("suffix", dl.TARBALL_SUFFIXES)
@pytest.mark.parametrize(
    "template",
    [
        "https://example.com/pkg-1.0%s",
        "http://example.com/pkg%s",
        "file:///home/me/pkg%s",
        "https://example.com/pkg%s?raw=1",
        "https://example.com/pkg%s#top",
    ],
)
def test_a_tarball_the_import_unpacks_is_tar(template, suffix):
    assert dl.classify(template % suffix) == ("tar", "url")
    assert dl.classify(template % suffix.upper()) == ("tar", "url")
    assert dl.is_tarball_url(template % suffix)


def test_the_tarball_suffixes_are_what_the_import_opens():
    """The tar import opens a download as gzip ('r:gz'): exactly the suffixes classified as tar."""
    source = (Path(pc.__file__).parent / "project_factory_tar.py").read_text()
    assert 'mode="r:gz"' in source
    assert set(dl.TARBALL_SUFFIXES) == {".tar.gz", ".tgz"}


@pytest.mark.parametrize("suffix", dl.OTHER_ARCHIVE_SUFFIXES)
def test_an_archive_no_import_unpacks_is_refused(suffix):
    with pytest.raises(dl.UnsupportedLocation, match="cannot unpack"):
        dl.classify("https://example.com/pkg-1.0%s" % suffix)


def test_a_declaration_without_a_type_is_guessed_by_the_same_rule():
    assert ImportConfiguration({"url": "https://example.com/pkg.tgz"}).import_config_type == "tar"
    assert ImportConfiguration({"url": "https://example.com/pkg.tar.gz"}).import_config_type == "tar"
    assert ImportConfiguration({"url": "https://example.com/pkg.git"}).import_config_type == "git"
    assert ImportConfiguration({"path": "../std"}).import_config_type == "local"


@pytest.mark.parametrize("rel_path", ["examples", "a/b", "a\\b", "./examples"])
def test_a_relative_rel_path_is_accepted(rel_path):
    assert dl.rel_path_problem(rel_path) is None


@pytest.mark.parametrize(
    "rel_path",
    [
        "/abs",
        "\\abs",
        "C:\\x",
        "C:/x",
        "C:outside",
        "d:",
        "./C:/outside",
        ".\\d:x",
        "../up",
        "a/../../up",
        "a\\..\\..",
        ".",
        "/",
    ],
)
def test_a_rel_path_outside_the_archive_is_refused(rel_path):
    assert dl.rel_path_problem(rel_path) is not None


@pytest.mark.parametrize(
    "rel_path, written",
    [("examples", "examples"), ("./examples", "examples"), ("a\\b", "a/b"), ("a//b/", "a/b"), ("./a/./b", "a/b")],
)
def test_a_rel_path_is_written_as_the_archive_spells_its_members(rel_path, written):
    assert dl.normal_rel_path(rel_path) == written


def test_a_local_package_is_a_directory_with_a_config_or_the_config(tmp_path):
    (tmp_path / "std").mkdir()
    (tmp_path / "std" / "partcad.yaml").write_text("")
    (tmp_path / "empty").mkdir()
    (tmp_path / "notes.txt").write_text("")
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "package.yml").write_text("")
    here = str(tmp_path / "ws")

    # What 'ProjectLocal' parses: '.yaml' and '.json', and not '.yml', which it would load as an empty package.
    assert dl.local_package_problem(here, "../package.json") is None
    assert "not a PartCAD package" in dl.local_package_problem(here, "../package.yml")

    assert dl.local_package_problem(here, "../std") is None
    assert dl.local_package_problem(here, "../std/partcad.yaml") is None
    assert dl.local_package_problem(here, str(tmp_path / "std")) is None
    assert "does not exist" in dl.local_package_problem(here, "../nothere")
    assert "has no 'partcad.yaml'" in dl.local_package_problem(here, "../empty")
    assert "not a PartCAD package" in dl.local_package_problem(here, "../notes.txt")


# ---- Project.add_import -----------------------------------------------------


@pytest.fixture
def workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "partcad.yaml").write_text("dependencies:\n")
    (tmp_path / "std").mkdir()
    (tmp_path / "std" / "partcad.yaml").write_text("")
    config = UserConfig()
    config.internal_state_dir = str(tmp_path / "state")
    config.offline = False
    return ws, config


def add(workspace, location, **kwargs):
    ws, config = workspace
    ctx = pc.Context(str(ws), search_root=False, user_config=config)
    ok = ctx.get_project(ctx.name).add_import("dep", location, **kwargs)
    return ok, (yaml.safe_load((ws / "partcad.yaml").read_text()) or {}).get("dependencies")


def test_add_import_declares_a_local_package_that_exists(workspace):
    ok, dependencies = add(workspace, "../std")
    assert ok
    assert dependencies == {"dep": {"path": "../std", "type": "local"}}


@pytest.mark.parametrize("location", ["../nothere", "../ws/missing", "C:\\nothere\\std"])
def test_add_import_refuses_a_path_that_does_not_exist(workspace, location, caplog):
    ok, dependencies = add(workspace, location)
    assert not ok
    assert not dependencies
    assert "does not exist" in caplog.text


def test_add_import_refuses_a_directory_that_is_no_package(workspace, caplog):
    (workspace[0].parent / "plain").mkdir()
    ok, dependencies = add(workspace, "../plain")
    assert not ok and not dependencies
    assert "has no 'partcad.yaml'" in caplog.text


@pytest.mark.parametrize("suffix", dl.TARBALL_SUFFIXES)
def test_add_import_declares_a_tarball(workspace, suffix):
    url = "https://example.com/pkg%s" % suffix
    ok, dependencies = add(workspace, url, rel_path="examples")
    assert ok
    assert dependencies == {"dep": {"url": url, "type": "tar", "relPath": "examples"}}


@pytest.mark.parametrize("rel_path, written", [("./examples/", "examples"), ("on", "on"), ("a\\yes", "a/yes")])
def test_add_import_writes_a_rel_path_that_reads_back_as_itself(workspace, rel_path, written):
    url = "https://example.com/pkg.tgz"
    ok, dependencies = add(workspace, url, rel_path=rel_path)
    assert ok
    # Read back as YAML 1.1, as PartCAD reads 'partcad.yaml': a bare 'on' would be True.
    assert dependencies["dep"]["relPath"] == written


def test_add_import_refuses_an_archive_it_cannot_unpack(workspace, caplog):
    ok, dependencies = add(workspace, "https://example.com/pkg.tar.xz")
    assert not ok and not dependencies
    assert "cannot unpack" in caplog.text


def test_add_import_refuses_a_rel_path_for_a_local_package(workspace, caplog):
    ok, dependencies = add(workspace, "../std", rel_path="sub")
    assert not ok and not dependencies
    assert "relPath" in caplog.text


def test_add_import_refuses_a_rel_path_that_leaves_the_archive(workspace, caplog):
    ok, dependencies = add(workspace, "https://example.com/pkg.tgz", rel_path="../up")
    assert not ok and not dependencies
    assert "may not contain '..'" in caplog.text
