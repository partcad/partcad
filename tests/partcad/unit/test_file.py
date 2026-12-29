#!/usr/bin/env python3
#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2024-04-17
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import hashlib
import os

import pytest
from http_server import serve as _serve

import partcad as pc


def test_file_url_part_1():
    """Download a STEP file from a URL.

    From a server of this test's own: GitHub's answered 503 for longer than a
    download is retried, on one version update after another.
    """
    # TODO(clairbee): make this test work with no parameter passed into "Context": the root package may be broken or the absent config is not a broken package?
    ctx = pc.Context("examples")
    pkg = ctx.get_project(".")
    assert pkg is not None

    with _serve(os.path.join("examples", "produce_part_step")) as url:
        _downloads_a_bolt(ctx, pkg, url)


def _downloads_a_bolt(ctx, pkg, url):
    config = {
        "name": "boltFromUrl",
        "orig_name": "boltFromUrl",
        "type": "step",
        "path": "bolt.step",
        "fileFrom": "url",
        "fileUrl": url + "/bolt.step",
    }
    pkg.init_part_by_config(config)
    # See if it worked
    assert "boltFromUrl" in pkg.parts
    assert pkg.parts["boltFromUrl"] is not None
    bolt = pkg.get_part("boltFromUrl")

    assert bolt is not None
    assert os.path.exists(bolt.path) is False

    bolt.cacheable = False
    try:
        wrapped = asyncio.run(bolt.get_wrapped(ctx))
        assert wrapped is not None
        assert os.path.exists(bolt.path) is True
    finally:
        # Removed however this ended, not only when it worked. The download
        # lands in 'examples', which is a checked-in tree that CI compares
        # against what 'pc render -r' produces -- so a file left behind here by
        # a failure fails a different job than the one that failed, in a run
        # nobody would think to connect to this test.
        if os.path.exists(bolt.path):
            os.unlink(bolt.path)


def test_file_url_assembly_1(tmp_path):
    """Download an ASSY file from a URL"""
    served = tmp_path / "served"
    served.mkdir()
    (served / "downloaded.assy").write_bytes(b"links:\n  - part: cube\n")

    pkg = tmp_path / "pkg"
    pkg.mkdir()
    # The geometry is never built: this test only walks the assembly tree.
    (pkg / "cube.py").write_text(
        "import cadquery as cq\n\nshape = cq.Workplane('XY').box(1, 1, 1)\nshow_object(shape)  # noqa: F821\n"
    )

    with _serve(served) as url:
        (pkg / "partcad.yaml").write_text(
            "parts:\n"
            "  cube:\n"
            "    type: cadquery\n"
            "assemblies:\n"
            "  downloaded:\n"
            "    type: assy\n"
            "    fileFrom: url\n"
            "    fileUrl: %s/downloaded.assy\n" % url
        )

        # The package loads even though the ASSY file is not in it yet
        ctx = pc.Context(str(pkg))
        assembly = ctx._get_assembly(":downloaded")
        assert assembly is not None
        assert os.path.exists(assembly.path) is False

        # Instantiating the assembly downloads the ASSY file and follows it
        bom = asyncio.run(assembly.get_bom())
        assert os.path.exists(assembly.path) is True
        assert sum(bom.values()) == 1


def test_file_url_without_url_1(tmp_path):
    """'fileFrom: url' without 'fileUrl' names the object it came from"""
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "partcad.yaml").write_text("parts:\n  bolt:\n    type: step\n    fileFrom: url\n")

    # The package still loads: a declaration PartCAD cannot use costs the user
    # that one object, not the package (see Project.record_broken_object). The
    # diagnostic is kept verbatim against the object it came from, which is
    # what the extension shows and what a bare 'get_part()' logs.
    ctx = pc.Context(str(pkg))
    project = ctx.get_project("//")
    # A declaration is read when its kind is created, which is when something
    # asks for that kind (see 'Project.LAZY_OBJECT_KINDS').
    project.parts
    reason = project.get_broken_object_reason("part", "bolt")
    assert reason is not None
    assert "'bolt' declares 'fileFrom: url' but no 'fileUrl'" in reason
    assert ctx.get_part(":bolt") is None


def _package_with_downloaded_assembly(tmp_path, url, extra=""):
    """A package whose ASSY file is fetched from 'url', with 'extra' declared on it."""
    pkg = tmp_path / "pkg"
    pkg.mkdir(exist_ok=True)
    # The geometry is never built: these tests only walk the assembly tree.
    (pkg / "cube.py").write_text(
        "import cadquery as cq\n\nshape = cq.Workplane('XY').box(1, 1, 1)\nshow_object(shape)  # noqa: F821\n"
    )
    (pkg / "partcad.yaml").write_text(
        "parts:\n"
        "  cube:\n"
        "    type: cadquery\n"
        "assemblies:\n"
        "  downloaded:\n"
        "    type: assy\n"
        "    fileFrom: url\n"
        "    fileUrl: %s/downloaded.assy\n"
        "%s" % (url, extra)
    )
    return pkg


# Bytes, and written out as bytes, because these tests hash them. A text-mode
# handle translates '\n' to '\r\n' on Windows, so the file the server serves
# would not be the file that was hashed here, and every 'fileHash' assertion
# below would fail there and only there.
ASSY_SOURCE = b"links:\n  - part: cube\n"
# sha256 of ASSY_SOURCE, which is what the server below serves.
ASSY_SHA256 = hashlib.sha256(ASSY_SOURCE).hexdigest()


def test_file_url_hash_accepts_the_file_it_pins(tmp_path):
    """'fileHash' pins the bytes a URL serves, for any object, not only software."""
    served = tmp_path / "served"
    served.mkdir()
    (served / "downloaded.assy").write_bytes(ASSY_SOURCE)

    with _serve(served) as url:
        pkg = _package_with_downloaded_assembly(tmp_path, url, "    fileHash: sha256:%s\n" % ASSY_SHA256)
        assembly = pc.Context(str(pkg))._get_assembly(":downloaded")
        assert sum(asyncio.run(assembly.get_bom()).values()) == 1
        assert os.path.exists(assembly.path)


def test_file_url_hash_may_omit_the_algorithm(tmp_path):
    """A bare digest is read as the algorithm its length names."""
    served = tmp_path / "served"
    served.mkdir()
    (served / "downloaded.assy").write_bytes(ASSY_SOURCE)

    with _serve(served) as url:
        pkg = _package_with_downloaded_assembly(tmp_path, url, "    fileHash: %s\n" % ASSY_SHA256)
        assembly = pc.Context(str(pkg))._get_assembly(":downloaded")
        assert sum(asyncio.run(assembly.get_bom()).values()) == 1


def test_file_url_hash_refuses_what_the_server_actually_served(tmp_path):
    """The whole point: a URL serves whatever it serves, and the hash decides."""
    served = tmp_path / "served"
    served.mkdir()
    (served / "downloaded.assy").write_bytes(b"links:\n  - part: cube\n  - part: cube\n")

    with _serve(served) as url:
        # Pinned to the one-cube file above; the server has a two-cube one.
        pkg = _package_with_downloaded_assembly(tmp_path, url, "    fileHash: sha256:%s\n" % ASSY_SHA256)
        assembly = pc.Context(str(pkg))._get_assembly(":downloaded")

        with pytest.raises(Exception) as excinfo:
            asyncio.run(assembly.get_bom())
        assert "does not match the declared 'fileHash'" in str(excinfo.value)

        # And the bytes that were refused are gone: the download is skipped when
        # the file is already there, so keeping them would mean every later run
        # reused the file the hash had just rejected.
        assert not os.path.exists(assembly.path)


def test_file_url_without_a_hash_is_downloaded_unchecked(tmp_path):
    """'fileHash' is optional here. Only what is to be made has to be pinned."""
    served = tmp_path / "served"
    served.mkdir()
    (served / "downloaded.assy").write_bytes(ASSY_SOURCE)

    with _serve(served) as url:
        pkg = _package_with_downloaded_assembly(tmp_path, url)
        assembly = pc.Context(str(pkg))._get_assembly(":downloaded")
        assert sum(asyncio.run(assembly.get_bom()).values()) == 1
