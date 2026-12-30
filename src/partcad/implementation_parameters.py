#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The parameters an implementation declares: what they are, and the values one run gives them.

An implementation -- an engineering analysis in an 'analysis:' section, a simulation
engine in a 'simulation:' one -- is a file type of the package that supplies it,
and its fields are its parameters (see 'partcad.output'), so the package
declares one by writing it, with its default:

    analysis:
      fea:
        path: fea_calculix.py
        extension: glb
        mesh_size: 0.05

That is the short form a part's 'parameters:' take, and it says a name, a type
(the default's) and a default. The long form says more -- a description, bounds,
the values allowed -- and is written under 'parameters:' on the file type, which
PartCAD keeps for itself rather than handing on, and reads each declaration's
'default' out of:

    analysis:
      fea:
        parameters:
          mesh_size:
            type: float
            default: 0.05
            min: 0.001
            max: 1
            desc: How fine the mesh is, as a fraction of the part's largest dimension

Both are read from the implementing package alone: a package that re-tunes a
parameter in its own section is giving it a value, not declaring it.

What 'pc cae params', 'pc sim params' and the 'Parameters' of 'pc cae info' and
'pc sim info' print is read here; so is what a run gives -- '--impl-param' on
'pc cae' and 'pc qual test' -- checked: an unknown name is refused rather than
handed to a script that would never read it, and a value is read as the type
declared and held to the bounds and the 'enum'. 'timeout' is PartCAD's own and
always accepted, since it is PartCAD that reads it (see
'partcad_utils.timeouts').

A value may also be **the user's**, for every run of the implementation on this
machine, under its '<package>:<file type>' in the 'parameters:' section of the
user configuration -- where the parameters of every other plugin are kept too::

    parameters:
      //pub/feature/cae/dawn:warpage:
        license_key: ...

It outranks what packages say and is outranked by what a scenario or a run says
('user_values'). It is also the only place for a **credential**: a parameter
whose name says so ('partcad_utils.config_report.is_credential_parameter'). One
written in a 'partcad.yaml' is refused ('refuse_written_credentials'), since a
package is what is shared; and one an implementation is handed is kept out of
what is logged and remembered ('credentials_in', 'keyed').
"""

from __future__ import annotations

import decimal
import math
import typing
from typing import Optional

from partcad_utils import parameters as pc_parameters
from partcad_utils import timeouts
from partcad_utils.config_report import SCRUBBED, is_credential_parameter

from . import cae as pc_cae
from . import logging as pc_logging
from . import output

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# The sections whose file types are implementations with parameters to list.
SECTIONS = (output.CAE, output.SIMULATE)

# What an implementation that hands back its result as values ('result: values') takes besides, by PartCAD's word:
# the flag a command line asked for its model up to the allowable with before it moved ('cae.take_scale_to_allowable').
SCALE_TO_ALLOWABLE = pc_cae.SCALE_TO_ALLOWABLE
SCALE_TO_ALLOWABLE_DECLARATION = {
    "type": "bool",
    "default": False,
    "desc": "Draw the model up to the allowable: read by PartCAD as 'range: allowable', not passed to the solver",
}

# The field of such a file type holding the long form of its declarations.
PARAMETERS_KEY = output.IMPLEMENTATION_PARAMETERS_KEY

# What PartCAD reads of the parameters itself, whichever implementation runs.
PARTCAD_PARAMETERS = {
    timeouts.KEY: {
        "type": "float",
        "min": 0,
        "desc": "How long one run may take, in seconds (read by PartCAD)",
    },
}

# Of an inferred declaration: the type was read off the default rather than said.
INFERRED = "inferred"
# Of a declaration PartCAD makes rather than the implementation ('timeout').
PARTCAD = "partcad"


def _own_declaration(project: Project, format_name: str, section: str) -> dict:
    """The file type as the implementing package itself writes it."""
    declared = {}
    config_obj = getattr(project, "config_obj", None) or {}
    for section_name in output.config_sections(section, format_name):
        section_obj = config_obj.get(section_name)
        if isinstance(section_obj, dict) and format_name in section_obj:
            declared = output.merge(declared, output.normalize(section_obj[format_name]))
    return declared


def _long_form(value) -> Optional[dict]:
    """One declaration under 'parameters:', expanded; None for one that is not a mapping or a short form."""
    if isinstance(value, dict):
        declaration = dict(value)
        declaration.setdefault("type", "float")
        return declaration
    expanded = pc_parameters.normalize_parameters({"value": value}).get("value")
    return dict(expanded) if isinstance(expanded, dict) else None


def declared_in(project: Project, format_name: str, section: str = output.CAE) -> bool:
    """Whether the package declares the file type in the section at all."""
    config_obj = getattr(project, "config_obj", None) or {}
    return any(
        isinstance(config_obj.get(name), dict) and format_name in config_obj[name]
        for name in output.config_sections(section, format_name)
    )


def declarations(project, format_name: str, section: str = output.CAE) -> dict:
    """Every parameter the implementation declares, by name, each as a long-form declaration.

    In the order the package writes them: the long forms under 'parameters:'
    first, then each other field that is not PartCAD's own (see
    'Implementation.reserved'). A field written in both places keeps the long
    form and takes its default from the field. PartCAD's own ('timeout') comes
    last, unless the implementation declares it itself.
    """
    config = _own_declaration(project, format_name, section)
    reserved = output.Implementation(section, format_name, {}).reserved
    result = {}
    long_forms = config.get(PARAMETERS_KEY)
    if isinstance(long_forms, dict):
        for name, value in long_forms.items():
            declaration = _long_form(value)
            if declaration is not None:
                result[str(name)] = declaration
    for name, value in config.items():
        if name in reserved:
            continue
        if name in result:
            result[name]["default"] = value
            continue
        declaration = _long_form(value)
        if declaration is None:
            continue
        if not isinstance(value, dict):
            declaration[INFERRED] = True
        result[name] = declaration
    for name, declaration in _proxied_declarations(project, format_name, section, config).items():
        # A value of its own is another default of the same parameter.
        own = result.get(name)
        if own is None or own.get(INFERRED):
            result[name] = {**declaration, "default": own["default"]} if own else declaration
    for name, declaration in PARTCAD_PARAMETERS.items():
        result.setdefault(name, {**declaration, PARTCAD: True})
    if section == output.CAE and config.get(output.RESULT_DECLARED_KEY) == output.RESULT_VALUES:
        # What a command line passed before the package handed its result over
        # as values, and passes still (review K5): read by PartCAD as the range
        # the model is drawn over - 'range: allowable' - never by the solver.
        result.setdefault(SCALE_TO_ALLOWABLE, {**SCALE_TO_ALLOWABLE_DECLARATION, PARTCAD: True})
    return result


def _proxied_declarations(project, format_name: str, section: str, config: dict) -> dict:
    """The parameters of the route implementation this one hands its requests on to ('output.PROXY_KEY'), if it does."""
    try:
        proxied = output.Implementation(section, format_name, config, project=project).proxied
    except ValueError as e:
        # Running it is what fails; what it says itself can be read all the same.
        pc_logging.warning("%s:%s: %s" % (project.name, format_name, e))
        return {}
    if proxied is None:
        return {}
    declared = declarations(proxied.project, proxied.format_name, section)
    return {name: declaration for name, declaration in declared.items() if not declaration.get(PARTCAD)}


_TRUE = {"true", "yes", "on", "1"}
_FALSE = {"false", "no", "off", "0"}


def _coerce(declaration: dict, value, name: str, implementation: str):
    """One value as the type its declaration says; raises ``ValueError`` saying why it is not one."""
    kind = declaration.get("type", "float")
    if kind == "bool":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise ValueError("The parameter '%s' of '%s' is a flag, and '%s' is not one" % (name, implementation, value))
    if kind in pc_parameters.NUMERIC_TYPES:
        if isinstance(value, bool):
            raise ValueError(
                "The parameter '%s' of '%s' is a number, and %s is not one" % (name, implementation, value)
            )
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(
                "The parameter '%s' of '%s' is a number, and '%s' is not one" % (name, implementation, value)
            ) from None
        if not math.isfinite(number):
            # NaN passes every bound, being neither below nor above one.
            raise ValueError(
                "The parameter '%s' of '%s' is a number, and '%s' is not one" % (name, implementation, value)
            )
        if kind == "int" and declaration.get(INFERRED):
            # Only the default was written, and it happened to be whole:
            # 'density: 7850' does not say a density is a whole number. A whole
            # value is still read exactly, through 'Decimal' rather than the
            # float, which rounds a large one.
            try:
                exact = decimal.Decimal(str(value).strip())
                whole = exact == exact.to_integral_value()
            except ArithmeticError:
                # An exponent past what 'Decimal' holds ('1e-9999999999999999999'):
                # the float has already read it, as the fraction it is.
                return number
            return int(exact) if whole else number
        # A declared 'int' exactly, through 'Decimal': no float rounds a large
        # one, or a fraction small enough, into a whole number.
        return pc_parameters.coerce_parameter_value(kind, value, name, implementation)
    item_type = pc_parameters.array_item_type(declaration) if kind == "array" else None
    if kind == "array" and item_type in ("bool", "int", "float"):
        # Each item held to what its type is, as a value on its own would be:
        # 'switches=true,maybe' is refused rather than read as [True, False],
        # and a number that is not finite is refused in an array as well.
        item = {"type": item_type, INFERRED: declaration.get(INFERRED)}
        return [
            _coerce(item, each, "%s[%d]" % (name, index), implementation)
            for index, each in enumerate(pc_parameters.as_list(value))
        ]
    return pc_parameters.coerce_parameter_value(kind, value, name, implementation, item_type=item_type)


def check(
    declared: dict,
    values: dict,
    implementation: str,
    error: type[Exception] = pc_cae.CaeConfigError,
    listed_by: str = "pc cae params",
) -> dict:
    """The values one run gives, each read as its declaration says; ``error`` for any that cannot be.

    ``implementation`` is the '<package>:<file type>' the messages name, and
    ``error`` what is raised: an analysis's 'CaeConfigError' by default, since
    the run's values are refused as the part's own section is when it is wrong.
    ``listed_by`` is the command an unknown name's message sends the reader to.
    """
    unknown = sorted(name for name in values if name not in declared)
    if unknown:
        raise error(
            "'%s' declares no parameter %s. It declares: %s ('%s' lists them)"
            % (
                implementation,
                ", ".join("'%s'" % name for name in unknown),
                ", ".join(declared) or "none",
                listed_by,
            )
        )
    result = {}
    for name, value in values.items():
        declaration = declared[name]
        # What is said of a credential does not say what it is.
        secret = is_credential_parameter(name) and value not in (None, "")
        refused = "What is given as the parameter '%s' of '%s' is not a value it takes ('%s' says what is)" % (
            name,
            implementation,
            listed_by,
        )
        try:
            coerced = _coerce(declaration, value, name, implementation)
        except ValueError as e:
            if secret:
                raise error(refused) from None
            raise error(str(e)) from e
        problem = pc_parameters.value_problem(declaration, coerced, name, implementation)
        if problem is not None:
            raise error(refused if secret else problem)
        result[name] = coerced
    return result


def user_values(
    ctx: Context,
    project: Project,
    format_name: str,
    section: str = output.CAE,
    error: type[Exception] = pc_cae.CaeConfigError,
) -> dict:
    """What this user's configuration gives the implementation, checked as a run's values are.

    Refused rather than ignored when the implementation has no such parameter: a
    'licence_key' it does not declare is a licence it would run without, saying
    nothing.
    """
    from .config import parameter_overrides

    implementation = "%s:%s" % (project.name, format_name)
    values = parameter_overrides(getattr(ctx, "user_config", None)).get(implementation)
    if not values:
        return {}
    pc_logging.never_report(credentials_in(values))
    try:
        return check(declarations(project, format_name, section), values, implementation, error)
    except error as e:
        raise error("'parameters: %s:' in the user configuration: %s" % (implementation, e)) from None


def credentials_in(values: dict) -> list:
    """The credentials among 'values': what is not to be said, logged or remembered."""
    return [str(value) for name, value in values.items() if is_credential_parameter(name) and value not in (None, "")]


def refuse_written_credentials(
    written: dict, implementation: str, error: type[Exception] = pc_cae.CaeConfigError
) -> None:
    """Refuse a credential a package states: 'written' is what the packages, the object and its scenario say."""
    names = [name for name, value in written.items() if is_credential_parameter(name) and value not in (None, "")]
    if names:
        raise error(
            "%s of '%s' is written in a package, which is shared, and it is a credential. Put it in the "
            "'parameters:' of the user configuration instead, under '%s:', and withdraw the one that was written"
            % (" and ".join("'%s'" % name for name in names), implementation, implementation)
        )


def keyed(values: dict) -> dict:
    """'values' as a cache key takes them: whether a credential is set, and never what it is."""
    return {
        name: "<set>" if is_credential_parameter(name) and value not in (None, "") else value
        for name, value in values.items()
    }


def rows(declared: dict) -> list:
    """The declarations as plain data, one per parameter, in order: what 'cae.params' and the rest answer with.

    Serves an object's own 'parameters:' as well as an implementation's: both
    are the long form 'partcad_utils.parameters.normalize_parameters' expands.
    """
    result = []
    for name, declaration in declared.items():
        row = {"name": name, "type": declaration.get("type", "float")}
        if "default" in declaration:
            row["default"] = reported(name, declaration["default"])
        for key in ("min", "max", "enum"):
            if key in declaration:
                row[key] = declaration[key]
        desc = declaration.get("desc") or declaration.get("description")
        if desc:
            row["desc"] = str(desc).strip()
        if declaration.get("shared"):
            # A package-level parameter of an object (see 'partcad_utils.parameters.is_shared').
            row["shared"] = True
        if declaration.get(PARTCAD):
            row["partcad"] = True
        result.append(row)
    return result


def reported(name: str, value):
    """One parameter's value as it is shown: scrubbed when it is a credential that is set."""
    return SCRUBBED if is_credential_parameter(name) and value not in (None, "") else value


def _cell(value) -> str:
    if value is None:
        return ""
    return pc_parameters.format_assignment(value)


def table(implementation: str, rows_: list) -> str:
    """The parameters as 'pc cae params' prints them: a heading, and a line per parameter.

    The columns are tab-separated, as 'pc cae''s findings are, and the bounds and
    the 'enum' appear only where one is declared. A VALUE column is there when
    some row carries one: what a run would hand over where it is not the
    default (see 'partcad.implementation_info.describe').
    """
    valued = any("value" in row for row in rows_)
    lines = ["%s: %d parameter(s):" % (implementation, len(rows_))]
    if rows_:
        lines.append("\tNAME\tTYPE\tDEFAULT\t%sALLOWED\tDESCRIPTION" % ("VALUE\t" if valued else ""))
    for row in rows_:
        constraint = []
        if "min" in row:
            constraint.append("min %s" % _cell(row["min"]))
        if "max" in row:
            constraint.append("max %s" % _cell(row["max"]))
        if "enum" in row:
            constraint.append("one of %s" % ", ".join(_cell(each) for each in row["enum"]))
        line = "\t%s\t%s\t%s" % (row["name"], row["type"], _cell(row.get("default")))
        if valued:
            line += "\t%s" % _cell(row.get("value"))
        line += "\t%s" % ("; ".join(constraint))
        line += "\t%s" % row.get("desc", "")
        lines.append(line.rstrip("\t"))
    return "\n".join(lines)
