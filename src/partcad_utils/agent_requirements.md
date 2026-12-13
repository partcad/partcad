An object's `requirements:` are the requirements for its design -- what whoever asked for it needs -- and not a
description of the design. Never change a requirement you did not introduce yourself in the task at hand, whatever its
kind (a feature, a parameter, a port, an interface, a physical property, a match, a `has_` requirement): do not edit,
relax, tighten, rename or remove it -- in `partcad.yaml`, with `pc req`, or with any tool that writes it -- and never
to make a check pass. A requirement the design does not meet is a finding: change the design, or report it with what
was found instead. One that looks wrong, contradictory or impossible is for whoever wrote it to change: say why, and
ask.
