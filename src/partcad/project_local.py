#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-03-24
#
# Licensed under Apache License, Version 2.0.
#

import json
import os
import sys
import typing

from jinja2 import ChoiceLoader, Environment, FileSystemLoader

from partcad_utils import config_yaml
from partcad_utils.source_version import compatibility_version

from . import config_template
from . import logging as pc_logging
from . import telemetry
from .cache_hash import file_fingerprint
from .project import Project

if typing.TYPE_CHECKING:
    from .context import Context


def partcad_version() -> str:
    """This PartCAD's version, read where it is defined rather than imported.

    'partcad/__init__.py' imports this module on its way up, so a module-level
    'from . import __version__' would be a circular import; 'sys.modules' is how
    the rest of the package reads it for the same reason (see
    'ProjectConfiguration', which checks a package's 'partcad:' requirement).
    """
    return sys.modules["partcad"].__version__


DEFAULT_CONFIG_FILENAME = "partcad.yaml"


def render_config(text: str, config_dir: str, include_paths, name: str) -> str:
    """The text of a package's 'partcad.yaml' as Jinja2 renders it on its way to being parsed.

    The one rendering of it: what loads the package and what asks, before it
    writes into one, which files its declarations name (see 'pc import
    assembly') must read the same declarations.
    """
    loaders = [FileSystemLoader(config_dir + os.path.sep)]
    # TODO(clairbee): mark the build as non-hermetic if includePaths is used
    for include_path in include_paths or []:
        include_path = os.path.join(config_dir, include_path) + os.path.sep
        loaders.append(FileSystemLoader(include_path))
    template = Environment(loader=ChoiceLoader(loaders)).from_string(text)
    # What the template may name, including which PartCAD is reading it -
    # see 'partcad.config_template', which is also where a package that has
    # to serve two of them is shown how.
    # Checked against the same version a package's 'partcad:' is, so that a
    # template asking 'partcad_version_at_least()' and a requirement agree about
    # a source checkout with changes in it (see 'partcad_utils.source_version').
    return template.render(config_template.render_context(name, compatibility_version(partcad_version())))


@telemetry.instrument()
class ProjectLocal(Project):
    def __init__(self, ctx: "Context", name, path, include_paths=None, inherited_config=None):
        self.is_local = True
        # Kept for a revision of this package, which is read with the same ones
        # (see 'Context._load_revision').
        self.include_paths = list(include_paths or [])
        # What 'partcad.yaml' is rendered with as 'package_name': where the
        # package is loaded, which for the root is not the name it then takes
        # (see 'ProjectConfiguration'). Kept so that whatever renders the file
        # again renders what loading it did ('render_config').
        self.render_name = name
        # 'partcad.yaml' as Jinja2 rendered it, before it was parsed: what the
        # Revisions tab compares two revisions of a package by, so that the text
        # it shows is the text PartCAD read rather than a second rendering of it.
        self.rendered_config = None

        # The 'path' parameter is either the configuration filename or the
        # directory where 'partcad.yaml' is present. 'self.path' (passed to the
        # base class below) has to be the directory, while 'self.config_path'
        # has to point at the configuration file itself.
        if os.path.isdir(path):
            config_dir = path
            config_path = os.path.join(path, DEFAULT_CONFIG_FILENAME)
        else:
            config_dir = os.path.dirname(os.path.abspath(path))
            config_path = path
        self.config_path = config_path
        # What the file was when it was read - None if it was not there - so
        # that a context kept warm can tell it has been edited, created or
        # removed since (see 'Context.reload_changed_packages'). Taken before
        # the read, so that an edit racing it is seen as one.
        self.config_fingerprint = file_fingerprint(config_path)

        if not os.path.isfile(config_path):
            pc_logging.error("PartCAD configuration file is not found: '%s'" % config_path)
            # Initialize the base classes anyway. Otherwise this object is left
            # without a name, a path or a config object, none of which the
            # handling of broken packages can do without - see
            # 'ProjectFactory._create()' and 'Context.import_project()'.
            super().__init__(ctx, name, config_dir, config_obj={}, inherited_config=inherited_config)
            self.broken = True
            return

        # Read the body of the configuration file
        fp = open(config_path, "r", encoding="utf-8")
        config = fp.read()
        fp.close()

        # Resolve Jinja templates
        config = render_config(config, config_dir, include_paths, name)
        self.rendered_config = config

        # Parse the config, an int keeping the text it was written as where
        # that is not its decimal text: see 'partcad_utils.config_yaml'.
        config_obj = None
        if config_path.endswith(".yaml"):
            config_obj = config_yaml.load(config)
        if config_path.endswith(".json"):
            # 'config' is the rendered text, not a file object, hence 'loads'
            config_obj = json.loads(config)

        # Recover from a broken or missing configuration
        # TODO(clairbee): add better error and exception handling (consider if it is needed)
        if config_obj is None:
            config_obj = {}

        super().__init__(ctx, name, config_dir, config_obj=config_obj, inherited_config=inherited_config)
