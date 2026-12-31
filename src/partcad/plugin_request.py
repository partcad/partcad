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
        # Whether the script is to answer at once, with how far it is, what it said
        # the last time to go on from, and what the request is called: see
        # 'partcad_utils.ask_again'.
        self.non_blocking = False
        self.state: typing.Any = None
        self.request_id: typing.Optional[str] = None

    def protocol(self) -> dict:
        """What of a request is about how it is answered, for 'compose()' to add. Nothing, for one that waits."""
        if not self.non_blocking:
            return {}
        said: dict = {ask_again.NON_BLOCKING: True}
        if self.state is not None:
            said[ask_again.STATE] = self.state
        if self.request_id:
            said[ask_again.REQUEST_ID] = self.request_id
        return said

    def compose(self) -> dict:
        # This method must be implemented in the child class
        raise NotImplementedError()

    def set_result(self, result: object):
        self.result = result

    def __repr__(self):
        return str(self.compose())
