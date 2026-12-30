#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-04-20
#
# Licensed under Apache License, Version 2.0.
#

import typing

from partcad_utils import expression_sites

from . import interface_config, telemetry
from .interface import Interface, port_location

if typing.TYPE_CHECKING:
    from .project import Project


def port_info(port) -> dict:
    """What 'pc info' says about one port.

    The location as the packed form a configuration file spells it with - plain
    data, so that it survives the trip to a client over JSON-RPC - and the
    boundary sketch only where the port has one. A port may have neither: a port
    declared by name alone is a frame at the origin of whatever declares it, and
    nothing else. 'selfScrew' likewise appears only on a port that says it.
    """
    info: dict[str, typing.Any] = {"location": port_location(port).as_packed()}
    if port.sketch is not None:
        info["sketch"] = f"{port.sketch.project_name}:{port.sketch.name}"
    if getattr(port, "self_screw", False):
        info["selfScrew"] = True
    return info


@telemetry.instrument(exclude=["info"])
class WithPorts(Interface):
    interfaces: typing.Optional[dict[str, dict[str, dict[str, str]]]]

    def __init__(
        self,
        name: str,
        project: "Project",
        config: dict = {},
    ):
        super().__init__(name, project, config, config_section="implements")
        self.interfaces = None
        # What this object's 'map:' externalizes, once somebody has resolved it.
        # None until then, and None forever for the objects that declare no
        # 'map:' at all - which is every part, every sketch, and every assembly
        # that states its ports itself. See 'partcad.assembly_ports'.
        self.mapped = None

    def map_resolved(self) -> bool:
        """Whether somebody has already worked out what this object's 'map:' names."""
        return self.mapped is not None

    def has_loose_ports(self) -> bool:
        """Whether this object has ports that belong to no interface it implements.

        Asked where a connection is being worked out from one end: an object
        that implements exactly one interface and nothing else is unambiguous,
        and one that also carries a port of its own is not. A mapped port is
        such a port - the map's two-element form externalizes a port rather than
        an interface - so it counts the same way a 'ports:' section does.
        """
        if "ports" in self.config:
            return True
        return bool(self.mapped.ports) if self.mapped is not None else False

    def set_mapped(self, mapped) -> None:
        """Take the resolved 'map:' and let the ports be built again with it.

        Resetting rather than merging: an object whose ports were read before
        its map was resolved read them without it, and those are the very
        dictionaries the map has to appear in. Rebuilding them is what
        'get_ports()' does for an object that has none yet, so this is the same
        work rather than a second way of doing it.
        """
        with self.lock:
            self.mapped = mapped
            self.ports = None
            self.interfaces = None
            self.inherits = None

    def inherited_from_elsewhere(self) -> dict:
        """The interfaces this object implements because something inside it does."""
        return self.mapped.inherits if self.mapped is not None else {}

    def instantiate_ports(self):
        """This object's ports: the ones it externalizes, then the ones it declares."""
        # Externalized first, declared second: 'ports:' and 'implements:' are
        # this object's own statements about itself and get the last word, and
        # they are entitled to name what the map has produced (an 'implements:'
        # instance may sit at a mapped port - see 'InterfaceInherits').
        self.ports = {}
        if self.mapped is not None:
            self.ports.update(self.mapped.ports)
        self.instantiate_declared_ports()

    # Where a shape's declaration has its expressions resolved: where its ports
    # are, which interfaces it implements and, for an assembly, which of the
    # ones inside it are its own -- not its prose or its URLs. See
    # 'partcad_utils.expression_sites', which 'pc lint' reads too.
    EXPRESSION_SECTIONS = expression_sites.SHAPE_SECTIONS

    def declared_construction_params(self, config: dict) -> dict:
        """A shape's 'parameters:', all of it.

        The section is split in two on an *interface*, where it has always also
        meant the freedom of movement a connection keeps. On a shape it never
        did: 'parameters:' is what 'cube;width=20' sets and what a CAD script is
        handed, and that is the whole of it. So a part whose parameter happens
        to be called 'moveX' keeps it as the value it is.

        A reference ('enrich', 'alias') declares no parameters: it asks for an
        instance of what it points at, and the values that instance has are
        the ones in its 'with' - which is also where a parametrized instance of
        the reference gets its values put ('Project.get_object'). So those are
        what its own 'ports:' and 'implements:' are written in terms of: a leg
        cut to length from a post has its top end wherever that length says.
        A 'parameters:' section on a reference is ignored when it is built
        ('enrich.ENRICH_IGNORED_PROPERTIES'), so it is ignored here as well:
        reading it would put the ports where the instance is not.
        """
        if config.get("type") in ("alias", "enrich"):
            # Untyped: the types are declared by what this points at, which
            # need not be loaded yet. A value from the declaration is the type
            # YAML gave it, and one from a parametrized name ('leg;length=20')
            # is the text it was written as, which is read as the number it
            # spells so that an expression can do arithmetic with it.
            return {name: _as_written(value) for name, value in (config.get("with") or {}).items()}
        return config.get(interface_config.PARAMETERS) or {}

    def declared_movement_params(self, config: dict) -> dict:
        """None: a shape states the freedom of movement in the interfaces it implements.

        What it gets is whatever those interfaces declare, merged in as they are
        inherited (see 'Interface.instantiate'). A shape's own 'parameters:' used
        to be read as freedom of movement as well, which turned every dimension a
        part was built from into an offset that composed into nothing.
        """
        return {}

    def get_interfaces(self) -> dict[str, dict[str, dict[str, str]]]:
        with self.lock:
            if self.interfaces is None:
                self.instantiate_interfaces()
            assert self.interfaces is not None
            return self.interfaces

    def get_interface(self, interface_name: str):
        if interface_name.startswith("/") and not interface_name.startswith("//"):
            # Workaround the old syntax for absolute package paths
            interface_name = "/" + interface_name
        return self.get_interfaces()[interface_name]

    def implemented_name(self, interface_name: str):
        """The name this object implements 'interface_name' under, or None if it does not.

        An interface built from parameters is implemented under the name of
        what it was built with - '//pub/std/imperial/dimensional-lumber:cuboid;
        x=88.9,y=743.7,z=88.9' for a post of one length - which a connection to
        a part of any length cannot spell. So the bare name stands for the one
        parametrization the object implements, as long as there is only one:
        two would leave it to the connection to say which, by its parameters.
        """
        if interface_name.startswith("/") and not interface_name.startswith("//"):
            interface_name = "/" + interface_name
        interfaces = self.get_interfaces()
        if interface_name in interfaces:
            return interface_name
        if ";" in interface_name:
            return None
        built = [name for name in interfaces if name.split(";", 1)[0] == interface_name]
        return built[0] if len(built) == 1 else None

    def instantiate_interfaces(self):
        interfaces: dict[str, dict[str, dict[str, str]]] = {}
        self.interfaces = interfaces

        # Recursively merge the inherited interfaces
        @telemetry.instrument_function("WithPorts.instantiate_interfaces.merge_inherits")
        def merge_inherits(inherits, interface_state: str = "", top_level=False):
            if not top_level and len(inherits.keys()) == 1 and (len(list(inherits.values())[0].instances.keys()) == 1):
                compatible = True
            else:
                compatible = False

            for interface_name, inherit in inherits.items():
                interface = inherit.interface

                # Ignore abstract interfaces
                if interface.abstract:
                    continue

                if ":" not in interface_name:
                    interface_name = self.project.name + ":" + interface_name

                if not compatible and interface_name not in interfaces:
                    interfaces[interface_name] = {}

                for instance_name in inherit.instances.keys():
                    if instance_name != "" and interface_state != "":
                        instance_full_name = interface_state + "-" + instance_name
                    elif instance_name != "":
                        instance_full_name = instance_name
                    elif interface_state != "":
                        instance_full_name = interface_state
                    else:
                        instance_full_name = ""

                    if not compatible:
                        if instance_name not in interfaces[interface_name]:
                            interfaces[interface_name][instance_full_name] = {}

                        for port_name in interface.get_ports().keys():
                            if instance_full_name != "" and port_name != "":
                                port_full_name = instance_full_name + "-" + port_name
                            elif instance_full_name != "":
                                port_full_name = instance_full_name
                            elif port_name != "":
                                port_full_name = port_name
                            else:
                                port_full_name = ""

                            interfaces[interface_name][instance_full_name][port_name] = port_full_name

                    merge_inherits(interface.get_parents(), instance_full_name)

        merge_inherits(self.get_parents(), top_level=True)

    def info(self):
        return {
            "interfaces": dict(
                (
                    interface_name,
                    dict(
                        (
                            instance_name,
                            dict((port_name, port) for port_name, port in instance.items()),
                        )
                        for instance_name, instance in interface.items()
                    ),
                )
                for interface_name, interface in self.get_interfaces().items()
            ),
            "ports": dict((port_name, port_info(port)) for port_name, port in self.get_ports().items()),
        }


def _as_written(value):
    """A parameter value from a reference's 'with', as the number it spells if it is one."""
    if not isinstance(value, str):
        return value
    for parse in (int, float):
        try:
            return parse(value)
        except ValueError:
            pass
    return value
