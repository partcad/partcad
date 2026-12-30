#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-03-31
#
# Licensed under Apache License, Version 2.0.
#

import abc
import typing

from partcad_utils import ask_again


class PluginRequest(abc.ABC):
    def __init__(self):
        # This class is a base class for all plugin requests
        # It should not be instantiated directly
        # Instead, use one of the child classes
        self.result = None
        # Whether whoever asks can be told to ask again later, and what the script
        # answered last time to continue from: see 'partcad_utils.ask_again'.
        self.can_wait = False
        self.resume: typing.Any = None

    def patience(self) -> dict:
        """What a request that can wait says of it, for 'compose()' to add. Nothing, for one that cannot."""
        if not self.can_wait:
            return {}
        said: dict = {ask_again.CAN_WAIT: True}
        if self.resume is not None:
            said[ask_again.RESUME] = self.resume
        return said

    def compose(self) -> dict:
        # This method must be implemented in the child class
        raise NotImplementedError()

    def set_result(self, result: object):
        self.result = result

    def __repr__(self):
        return str(self.compose())
