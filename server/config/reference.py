#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Writes `docs/source/server/configuration_keys.txt`: every key of `server.yaml`, out of the server's own schema.

So that the documentation has the keys the server takes, and says of each what the schema says. Run this from the
repository's root after a change to the schema::

    poetry run python server/config/reference.py
"""

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "src" / "partcad_utils" / "schema" / "server.schema.json"
WRITTEN = ROOT / "docs" / "source" / "server" / "configuration_keys.txt"


def _whole(node: dict, schema: dict) -> dict:
    """A node, with what it refers to under what it says itself."""
    reference = node.get("$ref")
    if not reference:
        return node
    named = schema["$defs"][reference.rpartition("/")[2]]
    return {**_whole(named, schema), **{key: value for key, value in node.items() if key != "$ref"}}


def _kind(node: dict, schema: dict) -> str:
    if "enum" in node:
        return " or ".join("``%s``" % value for value in node["enum"])
    kind = node.get("type")
    if isinstance(kind, list):
        return " or ".join(kind)
    if kind == "array":
        return "list of %s" % _kind(_whole(node["items"], schema), schema)
    if kind == "object" and isinstance(node.get("additionalProperties"), dict):
        return "map"
    return kind


def _keys(node: dict, schema: dict, prefix: str):
    """Every key under a node, with its path: a section's own description first, and what is a value of it after."""
    for name, said in node["properties"].items():
        said = _whole(said, schema)
        path = prefix + name
        inner = said
        if said.get("type") == "array":
            inner, path = _whole(said["items"], schema), path
        described = said.get("description")
        if "properties" not in inner:
            if not described:
                raise SystemExit("%s: the schema does not say what %r is" % (SCHEMA, path))
            yield path, _kind(said, schema), described
            continue
        if described:
            yield path, _kind(said, schema), described
        yield from _keys(inner, schema, path + ("[]." if said.get("type") == "array" else "."))


def _text(said: str) -> str:
    # The design is this repository's, and a reader of the documentation has the page.
    return said.replace("*", "\\*").replace("`", "\\`")


def rendered() -> str:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    lines = [".. Written by server/config/reference.py out of the server's schema: do not edit.", ""]
    for path, kind, described in _keys(schema, schema, ""):
        lines += ["``%s`` (%s)" % (path, kind), "  %s" % _text(described), ""]
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    WRITTEN.write_text(rendered(), encoding="utf-8")
