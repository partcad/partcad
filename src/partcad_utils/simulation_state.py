#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A simulation's state as a file: what one run started from or ended at, written as YAML or JSON.

Two commands write one, and must write the same bytes for the same state:
`pc qual test --simulation --before|--after`, which the client writes from the
result the daemon answers with, and `pc qual sim export -t yaml|json --at
before|after`, which the daemon answers with the file's bytes. So the one way of
writing it is here, where both ends read it (the client cannot import
`partcad`, and the daemon has no business in the CLI's modules).

YAML by default, because a state is read by a person as often as by a script;
JSON for a script that wants it. Flow style for the innermost lists, so that a
position or a quaternion is a line rather than a column.
"""

import json

# The two a state is written as, YAML first: the default.
FORMATS = ("yaml", "json")

# The two moments a run has a state at.
MOMENTS = ("before", "after")


def text(state, fmt: str = "yaml") -> str:
    """'state' written as 'fmt', 'yaml' or 'json', ending in a newline."""
    if fmt == "json":
        return json.dumps(state, indent=2) + "\n"
    if fmt != "yaml":
        raise ValueError("A state is written as %s, not as '%s'" % (" or ".join(FORMATS), fmt))
    import yaml

    return yaml.safe_dump(state, sort_keys=False, default_flow_style=None, allow_unicode=True)


def format_of(path: str, as_json: bool = False) -> str:
    """What a state saved to 'path' is written as: JSON when asked for or when the name ends in '.json', else YAML."""
    return "json" if as_json or str(path).lower().endswith(".json") else "yaml"
