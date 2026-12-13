#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The garage: Build vs Buy choices saved on the client, as the IDE saves them."""

import json
import os

from behave import given

from partcad_utils import garage


@given('the Build vs Buy choices of "{object_name}" are')
def step_impl(context, object_name):
    """Save an object's choices, one '<line> <build|buy>' per line, in this scenario's $HOME.

    Written where 'partcad_utils.garage' looks, under the temporary home the
    scenario runs 'pc' with, and in the layout the IDE writes.
    """
    choices = {}
    for line in (context.text or "").splitlines():
        if line.strip():
            name, choice = line.split()
            choices[name] = choice
    directory = os.path.join(context.user_config_dir, "garage", garage.DEFAULT_GARAGE, "bvb")
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, garage.escape(object_name) + ".json"), "w", encoding="utf-8") as f:
        json.dump({"object": object_name, "choices": choices}, f)
