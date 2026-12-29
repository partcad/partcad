"""A file type's own script: writes what it was handed, so that a reader sees which layers reached it."""

import json


def process(path, request):
    said = {key: request.get(key) for key in ("flavour", "line_weight", "title") if key in request}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(said, f, sort_keys=True)
    return {"success": True, "files": []}
