# 'import_scene' is the 'pc import scene' entry point and 'convert' is the
# 'pc convert scene' one. Both read their input through a sandbox -- the reader
# named by the format's own 'import:' declaration -- so neither needs a CAD
# library in the core process and both are safe to import here. They are still
# loaded lazily, on first access rather than at 'import partcad' time, to keep
# the import graph shallow. 'from ...scene import import_scene_action' resolves
# through the module __getattr__ below.

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # What '__getattr__' below loads on first use, said where a type checker can read it.
    from .convert import convert_scene_action
    from .import_scene import import_scene_action
    from .import_scene import import_scene_file_action
    from .import_scene import import_scene_file_action as import_world_action

__all__ = [
    "convert_scene_action",
    "import_scene_action",
    "import_scene_file_action",
    # The name 'import_scene_file_action' had while a Gazebo world was the only
    # arrangement PartCAD could read.
    "import_world_action",
]


def __getattr__(name):
    if name in ("import_scene_file_action", "import_world_action"):
        from .import_scene import import_scene_file_action

        return import_scene_file_action
    if name == "import_scene_action":
        from .import_scene import import_scene_action

        return import_scene_action
    if name == "convert_scene_action":
        from .convert import convert_scene_action

        return convert_scene_action
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
