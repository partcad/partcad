#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-03-24
#
# Licensed under Apache License, Version 2.0.
#

import typing

from .plugin_request_repository import PluginRequestRepository


class PluginRequestRepositoryList(PluginRequestRepository):
    sub_packages: list[str]
    result: object = None

    def __init__(self, sub_packages: typing.Optional[list[str]] = None):
        super().__init__()
        self.sub_packages = sub_packages if sub_packages is not None else []

    def compose(self):
        composed = {}
        if self.result is not None:
            composed["result"] = self.result
        return composed
