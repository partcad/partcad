#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the section reader refuses before it reads an array ('cae_section.split_file', 'cut_counts').

A result's file is somebody else's, and the drawing process reads it a piece
at a time: from its header, what its document says, and - before a cut - how
much a cut of it would make. Each way it is not what it says it is is a
CutError naming it, before any array is read: no binary glTF, a document that
is no JSON or none at all, a volume PartCAD did not write, a mesh or an
accessor it does not have, a count that is no count. Standard library only.
"""

import io
import json
import os
import struct
import sys

import pytest

import partcad

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
if WRAPPERS not in sys.path:
    sys.path.append(WRAPPERS)

import cae_section  # noqa: E402
import cae_support  # noqa: E402


def _glb(json_bytes, binary=b""):
    """A binary glTF of 'json_bytes' as its document chunk, padded as glTF pads it, and 'binary' after."""
    json_bytes += b" " * (-len(json_bytes) % 4)
    chunks = struct.pack("<I4s", len(json_bytes), b"JSON") + json_bytes
    if binary:
        binary += b"\0" * (-len(binary) % 4)
        chunks += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks


def _split_file(data):
    return cae_section.split_file(io.BytesIO(data), len(data))


def test_a_file_read_in_pieces_is_split_into_its_document_and_where_its_binary_is():
    data = _glb(b'{"asset": {"version": "2.0"}}', b"\1\2\3\4")
    document, start, length = _split_file(data)
    assert document == {"asset": {"version": "2.0"}}
    assert data[start : start + length] == b"\1\2\3\4"


@pytest.mark.parametrize(
    "data, said",
    [
        (b"glTF", "This result is not a binary glTF"),
        (b"PK\x03\x04" + b"\0" * 40, "This result is not a binary glTF"),
        (_glb(b"{not json"), "This result's glTF document is not JSON: "),
        (_glb(b"[1, 2]"), "This result's glTF has no document"),
        (
            b"glTF" + struct.pack("<II", 2, 20) + struct.pack("<I4s", 64, b"JSON"),
            "This result's glTF document is not JSON: ",
        ),
    ],
    ids=["too short", "no glTF", "not JSON", "no object", "a chunk cut off"],
)
def test_a_file_that_is_no_result_is_refused_before_anything_is_read(data, said):
    with pytest.raises(cae_section.CutError, match=said.replace("(", r"\(")):
        _split_file(data)


def test_a_document_nested_deeper_than_the_interpreter_reads_is_refused_and_raises_nothing_else():
    # How deep a document this interpreter's JSON reader goes is its own: a
    # depth it stops at is refused as no JSON - its RecursionError goes no
    # further - and one it reads is a list, so no document. Either way a
    # CutError, and nothing read.
    nested = b"[" * 100000 + b"]" * 100000
    try:
        json.loads(nested)
    except RecursionError:
        said = "This result's glTF document is not JSON: "
    else:
        said = "This result's glTF has no document"
    for split in (cae_section.split, _split_file):
        with pytest.raises(cae_section.CutError, match=said):
            split(_glb(nested))


def _document(**more):
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [{"count": 4}, {"count": 6}],
    }
    document.update(more)
    return document


def test_what_a_cut_works_over_is_read_from_the_header():
    counts = cae_section.cut_counts(cae_support.pack_glb(_document(), b""), "glb")
    assert counts["points"] == 4 and counts["triangles"] == 2
    as_text = cae_section.cut_counts(json.dumps(_document()).encode(), "gltf")
    assert as_text == counts


@pytest.mark.parametrize(
    "data, extension, solid, said",
    [
        (b"{not json", "gltf", False, "This result is not a glTF: "),
        (b"[]", "gltf", False, "This result's glTF has no document"),
        (json.dumps(_document(nodes=[{"mesh": 5}])).encode(), "gltf", False, "does not say where its meshes are"),
        (json.dumps(_document(accessors=[{"count": 4}])).encode(), "gltf", False, "names an accessor it does not have"),
        (json.dumps(_document(accessors=[{"count": -1}, {"count": 6}])).encode(), "gltf", False, "count is -1"),
        (json.dumps(_document(accessors=[{"count": True}, {"count": 6}])).encode(), "gltf", False, "count is True"),
    ],
    ids=[
        "not JSON",
        "no object",
        "a mesh it does not have",
        "an accessor it does not have",
        "negative",
        "no number",
    ],
)
def test_a_header_that_says_what_no_result_does_is_refused(data, extension, solid, said):
    with pytest.raises(cae_section.CutError, match=said):
        cae_section.cut_counts(data, extension, solid=solid)


def test_a_volume_partcad_did_not_write_is_refused_before_it_is_cut():
    document = _document()
    document["meshes"][0]["primitives"][0]["extras"] = {"partcad": {cae_support.VOLUME_KEY: {"cells": 0}}}
    with pytest.raises(cae_section.CutError, match="This result's volume is not one PartCAD wrote: "):
        cae_section.cut_counts(cae_support.pack_glb(document, b""), "glb", solid=True)
