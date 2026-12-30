#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Another tool's CMF, in PartCAD's convention (docs/design/cmf.md, section 7).

A source - a STEP file, a script, an OpenSCAD model, an LDraw file - states CMF
in its own terms: a colour's RGB and maybe a name, a material's designation, a
finish's. The wrapper that reads it writes those into the payload's CMF section
as they were stated, in sets whose origin is 'raw:<convention>' (see
'cmf_section'), and nothing outside the core ever sees such a set: the core
converts every one of them here, as the part is built, before the part's own
parameters complete them ('partcad.cmf.apply_declared'). A colour a source
states as its value and names nothing - which a part type's script may - is
the display-only '//builtin/color:rgba' of that value from the start: there
is no name to look up, and nothing to report.

Converting is looking up. A convention says which key of a declaration's 'ids'
holds what its tool calls it, whether that tool's names are folded to one case,
and which packages beside the part's own to look in ('catalogs'). A colour
nothing claims becomes the display-only '//builtin/color:rgba' of the value the
source stated, so the part still looks as its source drew it and is not
manufacturable on that face; a material or a finish nothing claims stays unset,
for the part's parameters to complete. Each is reported once per part.

The conventions PartCAD knows are in BUILTIN. A package declares more in its
'cmfConventions:' section, each a variation on one of those:

    cmfConventions:
      solidworks:
        extends: step          # whose facts it reads; the builtin of its name by default
        ids: solidworks        # the 'ids' key its names are looked up under; its own name by default
        catalogs: [//pub/acme] # packages to look in beside the part's own
        caseFold: true         # whether names are compared folded to lower case

and a part names one in its 'cmfConvention' parameter: a builtin by name, one
of its package's by name, or another package's by reference ('//pkg:name').
"""

import typing

from . import cmf as pc_cmf
from . import logging as pc_logging

if typing.TYPE_CHECKING:
    from .context import Context
    from .shape import Shape

RAW = "raw:"
SOURCE = "source:"
SECTION = "cmfConventions"


class Convention:
    """How one tool's CMF is read into PartCAD's: where its names are looked up, and how."""

    def __init__(
        self,
        name: str,
        ids: typing.Optional[str],
        case_fold: bool,
        catalogs=(),
        extends=None,
        package="",
        appearance: bool = False,
    ):
        self.name = name
        self.ids = ids
        self.case_fold = case_fold
        self.catalogs = tuple(catalogs or ())
        self.extends = extends or name
        self.package = package
        # Whether the name a source states for how a surface looks is one name
        # for all three: what an OBJ's '.mtl', a glTF or a USD file calls a
        # material is its colour, its finish and what it is made of at once.
        # Its reader states it as the colour; a colour, a material and a finish
        # declaration may each claim it, and it is unclaimed only when none
        # does. See 'convert'.
        self.appearance = appearance

    def key(self, value) -> str:
        text = str(value).strip()
        return text.casefold() if self.case_fold else text


# 'partcad' is PartCAD's own: what the source states is a reference already, as
# 'set_cmf' writes it and as PartCAD's own exports carry it. Every other one
# looks the source's names up under the 'ids' key of its name.
BUILTIN = {
    "partcad": Convention("partcad", None, False),
    "step": Convention("step", "step", True),
    "build123d": Convention("build123d", "build123d", True),
    "cadquery": Convention("cadquery", "cadquery", True),
    "openscad": Convention("openscad", "openscad", True),
    "3mf": Convention("3mf", "3mf", False),
    # glTF: a material's name (see 'Convention.appearance').
    "gltf": Convention("gltf", "gltf", False, appearance=True),
    # Wavefront OBJ: the name of a material its '.mtl' library declares (see the 'obj' part type).
    "obj": Convention("obj", "obj", False, appearance=True),
    # OpenUSD: a material's name, as USD names it (see the 'usd' part type).
    "usd": Convention("usd", "usd", False, appearance=True),
    # MagicaVoxel: a palette index, '1' to '255' (see the 'voxels' part type).
    "vox": Convention("vox", "vox", False),
    "ldraw": Convention("ldraw", "ldraw", False),
    # IFC: the name of the 'IfcMaterial' an element is made of, and of the
    # 'IfcSurfaceStyle' it is drawn in (see the 'ifc' part type). Folded to one
    # case, as STEP's are: what one tool writes 'Steel' another writes 'STEEL'.
    "ifc": Convention("ifc", "ifc", True),
}


# How a surface looks that its finish says too, and how far what a source or a
# face states of each may be from what the finish's declaration displays and
# still be the same: a file writes these as 8-bit channels (a step of 0.004),
# and an OBJ library as a specular exponent PartCAD turns into a roughness and
# back ('wrapper_obj.roughness_of_exponent'), so a value that went through a
# file is never exactly the one that came in.
FINISH_VALUES = ("roughness", "metallic", "specular")
FINISH_TOLERANCE = 0.01


def finish_disagreements(stated, finish) -> typing.List[typing.Tuple[str, float, float]]:
    """'[(name, stated, displayed)]' for each of FINISH_VALUES 'stated' says otherwise than 'finish' displays.

    'stated' is anything with those attributes - a 'cmf_section.CmfSet' - and
    'finish' a finish declaration, or a set its values were read into. What
    either leaves unsaid disagrees with nothing.
    """
    found = []
    for name in FINISH_VALUES:
        said = getattr(stated, name, None)
        displayed = getattr(finish, name, None)
        if said is None or displayed is None:
            continue
        if abs(float(said) - float(displayed)) > FINISH_TOLERANCE:
            found.append((name, float(said), float(displayed)))
    return found


def say_disagreements(shape: "Shape", disagreements, remedy: str) -> None:
    """One error for a part whose faces are drawn otherwise than the finish they are in says.

    'disagreements' is '[(what, finish, [(name, stated, displayed)])]': what
    states the values (a face set, by what its source calls it), the finish
    it is in, and what 'finish_disagreements' found. An error, since it is one
    of the two that is wrong and PartCAD cannot tell which; the finish's values
    are drawn, which is what declaring it says.
    """
    if not disagreements:
        return
    said = []
    for what, finish, values in disagreements:
        said.append(
            "%s in %s: %s"
            % (
                what,
                finish,
                ", ".join("%s %s, which it displays as %s" % (name, _number(a), _number(b)) for name, a, b in values),
            )
        )
    pc_logging.error(
        "%s:%s: its faces state how they look otherwise than the finish they are in says - %s. The finish's values "
        "are drawn; %s" % (shape.project_name, shape.name, "; ".join(said), remedy)
    )


def _number(value: float) -> str:
    return ("%.3f" % value).rstrip("0").rstrip(".") if value != int(value) else "%d" % value


def is_raw(origin) -> bool:
    return isinstance(origin, str) and origin.startswith(RAW)


def needs_converting(summary) -> bool:
    """Whether a CMF summary has a set still in its source's terms (see the module docstring)."""
    if not isinstance(summary, dict):
        return False
    return any(isinstance(entry, dict) and is_raw(entry.get("origin")) for entry in summary.get("sets") or [])


def _declared(ctx: typing.Optional["Context"], package: str, name: str) -> typing.Optional[Convention]:
    project = ctx.get_project(package) if ctx is not None else None
    section = getattr(project, "config_obj", {}).get(SECTION) if project is not None else None
    if not isinstance(section, dict) or not isinstance(section.get(name), dict):
        return None
    config = section[name]
    base = BUILTIN.get(config.get("extends", name)) or BUILTIN.get("step")
    assert base is not None
    return Convention(
        name,
        config.get("ids", name),
        bool(config.get("caseFold", base.case_fold)),
        catalogs=config.get("catalogs") or (),
        extends=base.name,
        package=package,
        appearance=base.appearance,
    )


def resolve(ctx: "Context", name: typing.Optional[str], package: str, default: str) -> Convention:
    """The convention 'name' names as 'package' sees it; 'default' for None.

    'default' is what the source's reader stated: a builtin by name, or - for a
    package's own part type - a convention that package declares, by reference
    ('//pub/universe/lego:ldraw'), so that its declarations are in scope for the
    parts its part type builds in packages below it.
    """
    if not name:
        if ":" in default:
            owner, _, own = default.rpartition(":")
            found = _declared(ctx, owner or package, own)
            if found is not None:
                return found
            pc_logging.warning(
                "The convention '%s' a part's source names is not declared; reading it as '%s'" % (default, own)
            )
            return BUILTIN.get(own) or BUILTIN["partcad"]
        return BUILTIN.get(default) or BUILTIN["partcad"]
    if ":" in name:
        owner, _, own = name.rpartition(":")
        found = _declared(ctx, owner or package, own)
    else:
        found = _declared(ctx, package, name) or BUILTIN.get(name)
    if found is None:
        pc_logging.error(
            "'cmfConvention: %s' names no convention: one of %s, or one a package declares under '%s:'; reading "
            "the source as '%s'" % (name, ", ".join(sorted(BUILTIN)), SECTION, default)
        )
        # As though it named none: what the source's reader stated, which may
        # be a package's convention as much as a builtin.
        return resolve(ctx, None, package, default)
    return found


class _Index:
    """What every declaration in scope is called under one 'ids' key, by kind."""

    def __init__(self, ctx: typing.Optional["Context"], convention: Convention, package: str):
        self.found = {}
        for scope in (package, convention.package, *convention.catalogs):
            if not scope:
                continue
            project = ctx.get_project(scope) if ctx is not None else None
            if project is None:
                pc_logging.warning("CMF convention '%s': no package '%s' to look in" % (convention.name, scope))
                continue
            for kind in pc_cmf.KINDS:
                for name in project.object_names(kind):
                    declaration = project.get_cmf(kind, name, quiet=True)
                    if declaration is not None:
                        self._add(kind, declaration, convention)

    def _add(self, kind, declaration, convention):
        if getattr(declaration, "is_alias", False):
            return
        ids = getattr(declaration, "ids", None) or {}
        values = ids.get(convention.ids)
        if values is None:
            return
        for value in values if isinstance(values, (list, tuple)) else [values]:
            # The first declaration to claim a name keeps it: the part's own
            # package is looked in first, so it can say what a catalog's name
            # means in it.
            self.found.setdefault((kind, convention.key(value)), declaration.reference())

    def get(self, kind, value, convention):
        return self.found.get((kind, convention.key(value)))


def convert(ctx: "Context", shape: "Shape", section, convention_name: typing.Optional[str], drops=()):
    """'section' with every set still in its source's terms converted into PartCAD's.

    'convention_name' is the part's 'cmfConvention', None for the one each set's
    reader stated ('raw:<convention>'). What nothing claims is reported once,
    for the whole part. 'drops' is what of the source the part's 'sourceCmf'
    drops after this: a finish it drops is not held to the declaration
    claiming its name, since it is not drawn.
    """
    import cmf_section  # pyright: ignore[reportMissingImports]

    package = shape.project_name
    conventions = {}
    sources = {}
    indices = {}
    unmatched = []
    disagreements = []
    sets = []
    for cmf_set in section.sets:
        if not is_raw(cmf_set.origin):
            sets.append(cmf_set)
            continue
        default = cmf_set.origin[len(RAW) :]
        # The part's 'cmfConvention' says how its source's tool is read, and so
        # never applies to what was stated in PartCAD's own terms ('set_cmf').
        asked = None if default == "partcad" else convention_name
        key = asked or default
        if key not in conventions:
            conventions[key] = resolve(ctx, asked, package, default)
        convention = conventions[key]
        # Whether the source's names are appearances is the source's to say,
        # whichever convention they are looked up in.
        if default not in sources:
            sources[default] = convention if asked is None else resolve(ctx, None, package, default)
        appearance = sources[default].appearance
        values = {}

        def claimed(kind, stated):
            if convention.ids is None:
                found = pc_cmf.lookup(ctx, kind, stated, package, quiet=True)
                return found.reference() if found is not None else None
            if convention.name not in indices:
                indices[convention.name] = _Index(ctx, convention, package)
            return indices[convention.name].get(kind, stated, convention)

        for kind in pc_cmf.KINDS:
            stated = getattr(cmf_set, kind)
            if stated is None:
                values[kind] = None
                continue
            reference = claimed(kind, stated)
            if reference is None and not appearance:
                unmatched.append((kind, stated))
            values[kind] = reference
        name = cmf_set.color if appearance else None
        if name is not None:
            # One name for how the surface looks: a material or a finish may
            # claim it as well as a colour, and nothing is unclaimed unless no
            # declaration of any kind claims it.
            for kind in ("material", "finish"):
                if values[kind] is None and getattr(cmf_set, kind) is None:
                    values[kind] = claimed(kind, name)
            if not any(values[kind] for kind in pc_cmf.KINDS):
                unmatched.extend((kind, name) for kind in pc_cmf.KINDS)
        rgba, texture = cmf_set.rgba, cmf_set.texture
        if texture is not None and texture.laid == cmf_section.UV:
            # The file's own image is drawn as the file draws it, multiplied by
            # the factor it said beside it ('Kd', 'baseColorFactor'): wherever
            # only a colour can be, as the mean colour of that - as a colour
            # declaration's image is - with the opacity the file said.
            from . import cmf_texture

            mean = cmf_texture.mean_of(texture.image)
            if mean is not None:
                rgba = texture.tinted(mean[:3]) + ((rgba[3] if rgba is not None else 1.0),)
        # The rest of how the source draws it - the light it gives off and lets
        # through, its index - is the source's own unless a declaration claiming
        # its name says otherwise, as its finish's roughness is below.
        look = {key: getattr(cmf_set, key) for key in ("emission", "transmission", "ior")}
        material = (
            pc_cmf.lookup(ctx, "material", values["material"], package, quiet=True)
            if values["material"] is not None
            else None
        )
        if values["color"] is None and rgba is not None and cmf_set.color is not None:
            # Still the colour the source drew, and now said to be only that -
            # under the source's name for it, where the source named it rather
            # than stating its value, so that the name is not lost on the way.
            values["color"] = pc_cmf.rgba_reference(rgba, name=_source_name(cmf_set.color, appearance))
        elif values["color"] is None and rgba is not None:
            # A colour the source drew and named nothing: a part type's script
            # may say only what colour a face is. It is display-only from the
            # start, as one nothing claims ends up, and is no name to claim, so
            # nothing is said of it; and it is the source's colour, which a
            # material claiming a colour does not draw over, as it does not draw
            # over a named one.
            values["color"] = pc_cmf.rgba_reference(rgba)
        elif values["color"] is not None and pc_cmf.rgba_of_reference(values["color"]) is None:
            # Drawn as its declaration says, which is what claiming the name
            # means - with the image it is drawn with, if it is one.
            color = pc_cmf.lookup(ctx, "color", values["color"], package, quiet=True)
            declared = pc_cmf.display(ctx, color)
            rgba = declared if declared is not None else rgba
            texture = pc_cmf.texture_of(ctx, color)
            # 'emission: 0' included: a colour that says it gives off nothing
            # puts out what the source's glowed.
            look.update(pc_cmf.look_of(ctx, color, said_none=True))
        if values["color"] is None and material is not None:
            claim = getattr(material, "color_claim", None)
            if claim:
                values["color"] = pc_cmf.canonical(ctx, "color", claim, package, quiet=True)
                color = pc_cmf.lookup(ctx, "color", values["color"], package, quiet=True)
                rgba = pc_cmf.rgba_of_reference(values["color"]) or pc_cmf.display(ctx, color)
                texture = pc_cmf.texture_of(ctx, color)
            if cmf_set.color is None:
                # Nothing of the source colours it: drawn as its material comes.
                look.update(
                    {key: value for key, value in pc_cmf.look_of(ctx, material, said_none=True).items() if key != "ior"}
                )
        if material is not None and getattr(material, "ior", None) is not None:
            look["ior"] = material.ior
        roughness, metallic, specular = cmf_set.roughness, cmf_set.metallic, cmf_set.specular
        if values["finish"] is not None:
            # What the finish's declaration says to draw it as, and the
            # source's own values for what it leaves unsaid.
            finish = pc_cmf.lookup(ctx, "finish", values["finish"], package, quiet=True)
            # What the source states of it, said to be otherwise by the
            # declaration claiming its name, is one of the two being wrong.
            found = finish_disagreements(cmf_set, finish) if "finish" not in drops else []
            if found:
                disagreements.append((_stated_as(cmf_set), values["finish"], found))
            declared = getattr(finish, "roughness", None)
            roughness = declared if declared is not None else roughness
            declared = getattr(finish, "metallic", None)
            metallic = declared if declared is not None else metallic
            declared = getattr(finish, "specular", None)
            specular = declared if declared is not None else specular
        sets.append(
            cmf_section.CmfSet(
                color=values["color"],
                material=values["material"],
                finish=values["finish"],
                origin=SOURCE + convention.name,
                rgba=rgba,
                roughness=roughness,
                metallic=metallic,
                texture=texture,
                specular=specular,
                ior=look["ior"],
                transmission=look["transmission"],
                emission=look["emission"],
            )
        )
    say_disagreements(
        shape,
        disagreements,
        "make them agree - the finish's 'display:', or what the source states - or claim the source's name with "
        "another finish ('ids:')",
    )
    if unmatched:
        pc_logging.warning(
            "%s:%s: nothing in scope claims %s of its source (convention '%s'); a colour is drawn as stated and is "
            "display-only, a material or finish is left for the part's parameters. Declare it with 'ids: {%s: ...}'"
            % (package, shape.name, _unmatched(unmatched), ", ".join(sorted(conventions)), _ids_key(conventions))
        )
    # Where on its image each face is goes with the faces: what a converter
    # changes is what they are in, and only an image the file lays is laid by
    # it ('Section.compacted' keeps the maps of the faces still drawn so).
    return cmf_section.Section(sets, section.default, section.solids, section.faces, section.uvs).compacted()


def _stated_as(cmf_set) -> str:
    """What a set is called where its values are said to be wrong: what its source calls its finish, else its colour."""
    for name in (cmf_set.finish, cmf_set.color, cmf_set.material):
        if not isinstance(name, str) or not name.strip():
            continue
        if name.startswith(pc_cmf.RGBA + ";"):
            # A display-only colour: by the name its source gave it, else its value.
            kept = pc_cmf.rgba_name_of_reference(name)
            value = pc_cmf.rgba_of_reference(name)
            return "'%s'" % kept if kept else "the faces in #%02X%02X%02X" % tuple(typing.cast(tuple, value)[:3])
        return "'%s'" % name.strip()
    return "a set of its faces"


def inherited_disagreements(ctx: "Context", section, declared, package: str) -> list:
    """What 'say_disagreements' takes, for the sets of 'section' that name no finish and take the one they are in.

    A face set that states a roughness, a metalness or a specular strength and
    names no finish is completed by the finish it is in: the part's own
    ('declared', from its 'finish' parameter), or the one its source states for
    the whole part where it does ('Section.face_set'), which then says those
    values instead. Each is compared with what that finish displays. A set
    naming a finish of its own was compared with it as it was claimed
    ('convert'), and the part's own set is completed as a face set is.
    """
    own = section.own()
    found = []
    for cmf_set in section.sets:
        if cmf_set.finish is not None or not any(getattr(cmf_set, name) is not None for name in FINISH_VALUES):
            continue
        if own is not None and own.finish is not None and cmf_set is not own:
            reference = own.finish
            finish = pc_cmf.lookup(ctx, "finish", reference, package, quiet=True)
        elif declared is not None and declared.finish is not None:
            # The part's own set carries what its finish displays ('cmf.declared_set').
            reference, finish = declared.finish, declared
        else:
            continue
        values = finish_disagreements(cmf_set, finish)
        if values:
            found.append((_stated_as(cmf_set), reference, values))
    return found


def _source_name(stated, appearance: bool):
    """The name a display-only colour keeps of what its source called it: an appearance's name, and not a colour's value.

    Only an appearance (see 'Convention.appearance') is a name of the source's
    own: what another tool states as a colour is its value or a name for that
    value ('#C91A09', 'red'), which the reference states already. One that is
    a value - a glTF material with no name is called after its colour - is not
    kept either.
    """
    if not appearance or not isinstance(stated, str):
        return None
    text = stated.strip()
    if not text or text.startswith("#"):
        return None
    return text


def _unmatched(unmatched) -> str:
    """'(kind, designation)' pairs nothing claims, said once per designation: "color '#123456', material and finish '17'".

    A source that states one designation as several kinds - a MagicaVoxel
    palette index is a colour, a material and a finish at once - would
    otherwise be said three times over for every index nobody claims.
    """
    kinds_of = {}
    for kind, stated in unmatched:
        kinds_of.setdefault(str(stated), set()).add(kind)
    groups = {}
    for stated, kinds in kinds_of.items():
        groups.setdefault(tuple(kind for kind in pc_cmf.KINDS if kind in kinds), []).append(stated)
    said = []
    for kinds, designations in sorted(groups.items()):
        named = kinds[0] if len(kinds) == 1 else ", ".join(kinds[:-1]) + " and " + kinds[-1]
        said.append("%s %s" % (named, ", ".join("'%s'" % stated for stated in sorted(designations))))
    return "; ".join(said)


def _ids_key(conventions) -> str:
    keys = sorted({convention.ids for convention in conventions.values() if convention.ids})
    return keys[0] if len(keys) == 1 else "<tool>"


def reference_for(ctx: "Context", package: str, kind: str, designation: str, rgba=None, convention: str = "step"):
    """The reference 'designation' - a source's name for a colour, material or finish - converts to in 'package'.

    One fact at a time, for a reader that writes CMF rather than carrying it in
    a payload: 'pc import' of a STEP assembly writing an instance's overriding
    colour as its link's 'params:'. A colour nothing claims is the display-only
    'rgba' of 'rgba'; anything else nothing claims is None.
    """
    found = resolve(ctx, convention, package, convention)
    if found.ids is None:
        declaration = pc_cmf.lookup(ctx, kind, designation, package, quiet=True)
        reference = declaration.reference() if declaration is not None else None
    else:
        reference = _Index(ctx, found, package).get(kind, designation, found)
    if reference is None and kind == "color" and rgba is not None:
        return pc_cmf.rgba_reference(tuple(rgba))
    return reference
