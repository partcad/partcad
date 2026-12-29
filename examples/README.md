# PartCAD Examples

## Publish (produce) models

There are many ways to produce a PartCAD model that can be consumed by others.

- Create and use 2D blueprints (sketches):

  - [Primitive sketches](./produce_sketch_basic/)
  - [DXF files](./produce_sketch_dxf/)
  - [SVG files](./produce_sketch_svg/)
  - [CadQuery scripts](./produce_sketch_cadquery/)
  - [Build123d scripts](./produce_sketch_build123d/)
  - [A sketch type the package defines itself](./produce_sketch_wrapper/)
  - [Parts (3D shapes) using 2D sketch and extrude](./produce_part_extrude/)
  - [Parts (3D shapes) using 2D sketch and sweep](./produce_part_sweep/)
  - [Subtractive: parts cut out of stock, on a router, a laser and a drill](./produce_part_subtractive/)
  - [Sheet metal: one blank, and the drawing that says where each part is bent](./produce_part_sheet_metal/)

- Declare parts by their dimensions alone:

  - [Cuboids and cylinders](./produce_part_basic/)

- Import parts defined using Python CAD frameworks:

  - [Primitive shapes using CadQuery](./produce_part_cadquery_primitive/)
  - [PartCAD logo using CadQuery](./produce_part_cadquery_logo/)
  - [Primitive shapes using build123d](./produce_part_build123d_primitive/)

- Import parts defined using CAD scripting languages:

  - [Primitive shapes using OpenSCAD](./produce_part_openscad/)
  - [Primitive shapes using Chili3D](./produce_part_chili3d_primitive/)
  - [Shapes defined by signed distance functions (SDF)](./produce_part_sdf/)

- Import parts defined using CAD Files:
  - [STEP files](./produce_part_step/)
  - [BREP files](./produce_part_brep/)
  - [STL files](./produce_part_stl/)
  - [3MF files](./produce_part_3mf/)
  - [OBJ files](./produce_part_obj/)
  - [IFC files (BIM): elements, their materials and the ports they connect by](./produce_part_ifc/)
  - [KiCad PCBs](./produce_part_kicad/)

- Combine parts into assemblies:
  - [Assembly YAML (ASSY) files](./produce_assembly_assy/)
  - [URDF files](./produce_assembly_urdf/)
  - [IFC files: a part per element, connected by the ports the file connects](./produce_assembly_ifc/)
  - [STEP files: a supplier's assembly used as it is, and imported](./produce_assembly_step/)

- Place objects into scenes (where things are, not how they got there):
  - [Assembly YAML (ASSY) files read as a scene](./produce_scene_assy/)
  - [Walls standing on a floor plan, seen into from outside](./produce_scene_walls/)
  - [Historic estates of more than 20 acres: the house's outside as one solid, its rooms and furniture inside,
    on the ground where it stands, from the survey's measured drawings](./produce_scene_estates/)

- Ship software with the hardware:
  - [Firmware images and other files a product ships with](./produce_software/)

## Get (consume) existing models

Below are some examples of consuming existing modules:

- Python scripts that use CadQuery:

  - [Import PartCAD parts in CadQuery scripts](./consume_cadquery/)

- Python scripts that use build123d:

  - [Import PartCAD parts in build123d scripts](./consume_build123d/)

- Any other Python script:
  - [Import PartCAD parts in Python scripts](./consume_standalone/)

## Misc Features

These examples showcase particular PartCAD features:

- [Render 2D projections, and configure each of them on its own](./feature_render)
- [Technical drawings, from a render implementation another package supplies](./feature_render_custom)
- [Export to 3D and CAD files](./feature_export)
- [Export parameters, and an export implementation of one's own](./feature_export_custom)
- [Convert parts inside a package or standalone (ad-hoc)](./feature_convert_part)
- [Convert sketch inside a package or standalone (ad-hoc)](./feature_convert_sketch)
- [Import parts or assemblies (with optional format conversion)](./feature_import)
- [Interfaces and mating](./feature_interface)
- [Build vs Buy: a sub-assembly that is sold assembled, and can be put together too](./feature_bvb)
- [Inventory: what is on your shelf first, and the rest of it from a store](./feature_inventory)
- [Tools: a screwdriver and a vise, and the step of an assembly that is done with them](./feature_tools)
- [Engineering analysis (FEA, dynamic FEA, heat transfer and CFD), against cases whose answer is known](./feature_cae)
- [Route files: the program a machine cuts an object with](./feature_cam)
- [Simulate a part or an assembly, validate what happened, and let the material decide it](./feature_simulate)
- [Simulate a mechanism on its joints - one of every kind - and hold each to its closed form](./feature_simulate_joints)
- [Hold a flow around an object to what a wind tunnel measured - a cube, a plate and the Ahmed body](./feature_cae_flow)
- [A garden chair that has to stay where it is in a gale](./wind_garden_chair)
- [A carport that has to stay down in a storm, and the sign beside it](./wind_carport)
- [The drag of a delivery van, and what a crosswind does to it](./drag_van)
- [A quadcopter's frame: what it takes to hover, and how fast it can go](./quadcopter_frame)
- [A glider that flies straight once its battery is where it belongs](./glider)
- [A boat that comes back up, and a submersible that hangs level](./boat_and_submersible)
- [Analyse a part under the loads a simulation of its mechanism measured - the worm gear in a robot arm's knee](./feature_simulate_fea)
- [Part enrichment](./feature_enrich)
- [Parts built by a part type the package defines itself](./produce_part_wrapper)
- [Mono-repo and Multi-repo](./feature_monorepo)
- [Show packages on a website of your own, with React](./feature_web_react)

## External integrations

### Repositories with Existing Part Designs

PartCAD uses `plugins` to integrate with external repositories of part designs.

- [PartCAD parts from a CSV file](./plugin_repository_basic/)
- [External repository with multiple packages](./plugin_repository_tree/)
- [Fully featured external repository](./plugin_repository_full/)

The integrations to external repositories can't be accessed explicitly. They can only be used implicitly when a
reference to packages from this repository is used. Examples of such packages can be found in `//pub/ext`.

```bash
pc init
pc list packages -r //pub/ext
```

### Supply Chain

PartCAD uses `providers` to implement supply chain operations. Below are some examples of part providers:

- [Buy off-the-shelf parts by SKU (provider of the type "store")](./provider_store/)
- [Manufacture parts following given instructions (provider of the type "manufacturer")](./provider_manufacturer/)

The existing providers in PartCAD's public repository can be listed using the following command:

```bash
pc init
pc list providers -r //pub/svc/commerce
```
