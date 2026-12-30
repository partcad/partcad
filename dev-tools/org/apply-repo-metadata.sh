#!/usr/bin/env bash
# Applies descriptions, homepages and topics to the repositories of the "partcad" GitHub organization.
# Needs: gh (authenticated as an org admin, `gh auth status`) and jq.
# Usage: ./apply-repo-metadata.sh            # apply everything
#        ./apply-repo-metadata.sh --dry-run  # print what would change
set -euo pipefail
ORG=partcad
DRY=${1:-}
DATA=$(cat <<'JSON'
{
 "partcad": {
  "description": "PartCAD: open-source engineering harness for AI agents and command center for humans. CAD as code and a package manager for parts and assemblies, with PLM and digital thread: render, simulate, analyse, source, document and manufacture hardware from one text source.",
  "topics": [
   "cad",
   "cad-as-code",
   "plm",
   "digital-thread",
   "digital-twin",
   "package-manager",
   "ai-agents",
   "mcp-server",
   "gemini-cli-extension",
   "build123d",
   "cadquery",
   "openscad",
   "kicad",
   "step",
   "stl",
   "3d-models",
   "3d-printing",
   "manufacturability",
   "mechanical-engineering",
   "python"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-index": {
  "description": "The public PartCAD package index: a registry of open-source CAD parts, assemblies, standards, materials, stores and plugins, each pinned to a Git commit and browsable at partcad.org.",
  "topics": [
   "partcad",
   "cad",
   "package-index",
   "registry",
   "3d-models",
   "cad-library",
   "parts-library",
   "digital-thread",
   "open-hardware",
   "mechanical-engineering"
  ],
  "homepage": "https://partcad.org/repository"
 },
 "partcad-sim-mujoco": {
  "description": "MuJoCo for PartCAD: import and export MJCF models and run CAD parts, assemblies and scenes in MuJoCo physics simulation, with results checked as qualification tests.",
  "topics": [
   "partcad",
   "simulation",
   "physics-simulation",
   "robotics",
   "rigid-body-dynamics",
   "digital-twin",
   "cad",
   "plugin",
   "mujoco",
   "mjcf"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-sim-isaac": {
  "description": "NVIDIA Isaac Sim plugin for PartCAD: run CAD parts, assemblies and scenes headless in GPU-accelerated PhysX 5 and validate the simulation as a qualification test.",
  "topics": [
   "partcad",
   "simulation",
   "physics-simulation",
   "robotics",
   "rigid-body-dynamics",
   "digital-twin",
   "cad",
   "plugin",
   "isaac-sim",
   "nvidia",
   "physx",
   "omniverse"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-sim-pybullet": {
  "description": "PyBullet plugin for PartCAD: simulate CAD parts, assemblies and scenes in the Bullet physics engine and validate the results as qualification tests.",
  "topics": [
   "partcad",
   "simulation",
   "physics-simulation",
   "robotics",
   "rigid-body-dynamics",
   "digital-twin",
   "cad",
   "plugin",
   "pybullet",
   "bullet-physics"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-sim-physx": {
  "description": "NVIDIA PhysX 5 plugin for PartCAD, through SAPIEN: simulate CAD parts, assemblies and scenes on the CPU, no GPU needed, and validate the results as qualification tests.",
  "topics": [
   "partcad",
   "simulation",
   "physics-simulation",
   "robotics",
   "rigid-body-dynamics",
   "digital-twin",
   "cad",
   "plugin",
   "physx",
   "sapien",
   "nvidia"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-sim-webots": {
  "description": "Webots plugin for PartCAD: export CAD assemblies and scenes as Webots worlds (.wbt) and run them as physics simulations checked by qualification tests.",
  "topics": [
   "partcad",
   "simulation",
   "physics-simulation",
   "robotics",
   "rigid-body-dynamics",
   "digital-twin",
   "cad",
   "plugin",
   "webots",
   "cyberbotics"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-sim-gazebo": {
  "description": "Gazebo for PartCAD: import and export Gazebo worlds (SDF) and run CAD parts, assemblies and scenes in Gazebo physics simulation, checked as qualification tests.",
  "topics": [
   "partcad",
   "simulation",
   "physics-simulation",
   "robotics",
   "rigid-body-dynamics",
   "digital-twin",
   "cad",
   "plugin",
   "gazebo",
   "sdf",
   "ros"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-capytaine": {
  "description": "Seakeeping analysis for PartCAD with Capytaine: how a floating hull moves in waves, by the boundary element method (BEM) - RAOs, added mass and roll period from CAD geometry.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "capytaine",
   "hydrodynamics",
   "seakeeping",
   "boundary-element-method",
   "naval-architecture",
   "cfd"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-aerosandbox": {
  "description": "Aerodynamic analysis for PartCAD with AeroSandbox: lift, drag and static stability of wings and aircraft from CAD geometry, by the vortex lattice method, in seconds.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "aerosandbox",
   "aerodynamics",
   "vortex-lattice-method",
   "aircraft-design",
   "cfd",
   "aerospace"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-screening": {
  "description": "Fast screening analyses for PartCAD: closed-form drag on bluff bodies, rotor thrust and hydrostatics over exact CAD geometry - answers in seconds, with no mesh and no solver.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "cfd",
   "aerodynamics",
   "hydrostatics",
   "drag",
   "rotor",
   "naval-architecture"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-openfoam": {
  "description": "OpenFOAM CFD for PartCAD: steady incompressible flow through a part and around an object (RANS), run from CAD geometry in a container with `pc cae cfd`.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "openfoam",
   "cfd",
   "computational-fluid-dynamics",
   "fluid-dynamics",
   "rans"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-moose": {
  "description": "MOOSE multiphysics for PartCAD: static stress (FEA), modal, steady heat transfer and laminar flow (CFD) analysis of CAD parts with INL's MOOSE framework.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "moose",
   "fea",
   "finite-element-analysis",
   "multiphysics",
   "cfd",
   "thermal-analysis",
   "modal-analysis"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-elmer": {
  "description": "Elmer FEM for PartCAD: static stress (FEA), modal, steady heat transfer and laminar flow (CFD) analysis of CAD parts with the open-source Elmer solver.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "elmer",
   "elmerfem",
   "fea",
   "finite-element-analysis",
   "cfd",
   "thermal-analysis",
   "modal-analysis"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-code-saturne": {
  "description": "code_saturne CFD for PartCAD: steady, laminar, incompressible flow analysis of CAD parts with EDF's open-source finite volume solver.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "code-saturne",
   "cfd",
   "computational-fluid-dynamics",
   "fluid-dynamics",
   "finite-volume"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-code-aster": {
  "description": "Code_Aster for PartCAD: static stress (FEA), modal and steady heat transfer analysis of CAD parts with EDF's open-source structural and thermal solver.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "code-aster",
   "fea",
   "finite-element-analysis",
   "structural-analysis",
   "thermal-analysis",
   "modal-analysis"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cae-calculix": {
  "description": "CalculiX for PartCAD: the default finite element stress analysis (FEA) and CFD of CAD parts, run in a container or sandbox with `pc cae fea` and `pc cae cfd`.",
  "topics": [
   "partcad",
   "cae",
   "simulation",
   "engineering-analysis",
   "cad",
   "plugin",
   "calculix",
   "fea",
   "finite-element-analysis",
   "cfd",
   "structural-analysis"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-orca": {
  "description": "OrcaSlicer for PartCAD: slice a CAD part into 3D printing G-code with OrcaSlicer, from the printer and material the part declares, with `pc cam`.",
  "topics": [
   "partcad",
   "cam",
   "3d-printing",
   "slicer",
   "gcode",
   "fdm",
   "additive-manufacturing",
   "cad",
   "plugin",
   "orcaslicer"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cura": {
  "description": "UltiMaker Cura for PartCAD: slice a CAD part into 3D printing G-code with CuraEngine, from the printer and material the part declares, with `pc cam`.",
  "topics": [
   "partcad",
   "cam",
   "3d-printing",
   "slicer",
   "gcode",
   "fdm",
   "additive-manufacturing",
   "cad",
   "plugin",
   "cura",
   "curaengine",
   "ultimaker"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-prusa": {
  "description": "PrusaSlicer for PartCAD: slice a CAD part into 3D printing G-code with PrusaSlicer, from the printer and material the part declares, with `pc cam`.",
  "topics": [
   "partcad",
   "cam",
   "3d-printing",
   "slicer",
   "gcode",
   "fdm",
   "additive-manufacturing",
   "cad",
   "plugin",
   "prusaslicer",
   "prusa"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cam-gscrib": {
  "description": "G-code for PartCAD with gscrib: slice a CAD part into layers, perimeters and infill and write the G-code program an FDM 3D printer runs.",
  "topics": [
   "partcad",
   "cam",
   "3d-printing",
   "slicer",
   "gcode",
   "fdm",
   "additive-manufacturing",
   "cad",
   "plugin",
   "gscrib"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-inventory-inventree": {
  "description": "InvenTree for PartCAD: use the stock on your shelves and the vendors InvenTree knows as suppliers for a CAD bill of materials, and raise purchase orders.",
  "topics": [
   "partcad",
   "inventory",
   "inventory-management",
   "procurement",
   "purchasing",
   "bom",
   "erp",
   "digital-thread",
   "supply-chain",
   "plugin",
   "inventree"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-inventory-erpnext": {
  "description": "ERPNext for PartCAD: use the stock on your shelves and the vendors ERPNext knows as suppliers for a CAD bill of materials, and raise purchase orders.",
  "topics": [
   "partcad",
   "inventory",
   "inventory-management",
   "procurement",
   "purchasing",
   "bom",
   "erp",
   "digital-thread",
   "supply-chain",
   "plugin",
   "erpnext",
   "frappe"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-inventory-odoo": {
  "description": "Odoo for PartCAD: use the stock on your shelves and the vendors Odoo knows as suppliers for a CAD bill of materials, and raise purchase orders.",
  "topics": [
   "partcad",
   "inventory",
   "inventory-management",
   "procurement",
   "purchasing",
   "bom",
   "erp",
   "digital-thread",
   "supply-chain",
   "plugin",
   "odoo"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-inventory-zoho": {
  "description": "Zoho Inventory for PartCAD: use the stock on your shelves and the vendors Zoho knows as suppliers for a CAD bill of materials, and raise purchase orders.",
  "topics": [
   "partcad",
   "inventory",
   "inventory-management",
   "procurement",
   "purchasing",
   "bom",
   "erp",
   "digital-thread",
   "supply-chain",
   "plugin",
   "zoho",
   "zoho-inventory"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-svc-commerce-digikey": {
  "description": "DigiKey for PartCAD: quote a bill of materials at DigiKey's prices and stock, and browse DigiKey's product catalogue as PartCAD parts, through the DigiKey API.",
  "topics": [
   "partcad",
   "electronics",
   "electronic-components",
   "procurement",
   "bom",
   "pricing",
   "supply-chain",
   "digital-thread",
   "parts-catalog",
   "plugin",
   "digikey",
   "digikey-api"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-svc-commerce-mouser": {
  "description": "Mouser for PartCAD: quote a bill of materials at Mouser's prices and stock, and search Mouser's catalogue of electronic components, through the Mouser Search API.",
  "topics": [
   "partcad",
   "electronics",
   "electronic-components",
   "procurement",
   "bom",
   "pricing",
   "supply-chain",
   "digital-thread",
   "parts-catalog",
   "plugin",
   "mouser",
   "mouser-api"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-svc-commerce-octopart": {
  "description": "Octopart for PartCAD: quote any manufacturer's part at the cheapest authorized offer among the distributors Octopart indexes, and search its catalogue (Nexar API).",
  "topics": [
   "partcad",
   "electronics",
   "electronic-components",
   "procurement",
   "bom",
   "pricing",
   "supply-chain",
   "digital-thread",
   "parts-catalog",
   "plugin",
   "octopart",
   "nexar"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-svc-commerce-mscmaster-carr": {
  "description": "McMaster-Carr for PartCAD: McMaster-Carr parts by part number with their 3D STEP models, and bill of materials quotes at McMaster-Carr's prices.",
  "topics": [
   "partcad",
   "mcmaster-carr",
   "hardware",
   "fasteners",
   "procurement",
   "bom",
   "pricing",
   "supply-chain",
   "digital-thread",
   "parts-catalog",
   "step",
   "3d-models",
   "cad",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-snapmagic": {
  "description": "SnapMagic Search (formerly SnapEDA) for PartCAD: 3D STEP models of electronic components as parts, named by manufacturer part number and ready to quote and buy.",
  "topics": [
   "partcad",
   "snapmagic",
   "snapeda",
   "electronics",
   "electronic-components",
   "3d-models",
   "step",
   "cad-library",
   "eda",
   "pcb",
   "parts-catalog",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-sendcutsend": {
  "description": "SendCutSend for PartCAD: design-for-manufacturability checks of laser cut, waterjet and bent sheet metal parts against SendCutSend's catalogue, materials and specifications.",
  "topics": [
   "partcad",
   "sendcutsend",
   "sheet-metal",
   "laser-cutting",
   "waterjet",
   "dfm",
   "manufacturability",
   "manufacturing",
   "cad",
   "digital-thread",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-manufacture-additive-materialise": {
  "description": "i.materialise for PartCAD: instant 3D printing quotes for CAD parts and assemblies through the i.materialise manufacturing API.",
  "topics": [
   "partcad",
   "materialise",
   "i-materialise",
   "3d-printing",
   "additive-manufacturing",
   "manufacturing",
   "instant-quote",
   "procurement",
   "digital-thread",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-volition": {
  "description": "VOLITION for PartCAD: price hardware and fasteners for a CAD bill of materials through the VOLITION (govolition.com) marketplace API.",
  "topics": [
   "partcad",
   "volition",
   "fasteners",
   "hardware",
   "procurement",
   "bom",
   "pricing",
   "supply-chain",
   "digital-thread",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-torchcad": {
  "description": "TorchCAD part type for PartCAD: a solid written as a TorchCAD program (YAML) renders, exports and goes into assemblies like any other CAD part.",
  "topics": [
   "partcad",
   "cad",
   "cad-as-code",
   "code-cad",
   "parametric-cad",
   "3d-modeling",
   "plugin",
   "torchcad",
   "differentiable-cad",
   "cad-kernel"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-3d-builds": {
  "description": "Claude's 3D Builds in PartCAD: read Partdown designs (.part) and assemblies (.asm) as exact CAD solids, compiled locally with UpPart - render, export to STEP or STL, and assemble.",
  "topics": [
   "partcad",
   "cad",
   "cad-as-code",
   "code-cad",
   "parametric-cad",
   "3d-modeling",
   "plugin",
   "claude",
   "3d-builds",
   "partdown",
   "uppart",
   "ai-cad",
   "text-to-cad",
   "step",
   "rust"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-bob": {
  "description": "Bob for PartCAD: parts and assemblies written as Bob scripts, and photorealistic renders of any PartCAD object with Bob, the 3D modeller and rendering engine for AI agents.",
  "topics": [
   "partcad",
   "cad",
   "cad-as-code",
   "code-cad",
   "parametric-cad",
   "3d-modeling",
   "plugin",
   "bob",
   "rendering",
   "photorealistic-rendering",
   "ai-agents"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-mucad": {
  "description": "\u00b5cad (microcad) for PartCAD: parts written in the \u00b5cad declarative CAD programming language (.mu), compiled by \u00b5cad's own compiler, with parameters and colours.",
  "topics": [
   "partcad",
   "cad",
   "cad-as-code",
   "code-cad",
   "parametric-cad",
   "3d-modeling",
   "plugin",
   "mucad",
   "microcad",
   "rust"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-csgrs": {
  "description": "csgrs for PartCAD: parts and sketches by the Rust exact-arithmetic CSG kernel - gears, racks, TPMS lattices, NACA airfoils - and hyperdrc design rule checks for PCBs.",
  "topics": [
   "partcad",
   "cad",
   "cad-as-code",
   "code-cad",
   "parametric-cad",
   "3d-modeling",
   "plugin",
   "csgrs",
   "csg",
   "constructive-solid-geometry",
   "rust",
   "gears",
   "tpms",
   "pcb",
   "drc"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-examples-csgrs": {
  "description": "Worked examples of the csgrs plugin for PartCAD: gears, gyroid lattices, airfoils, CSG parts, sketches, text and PCB checks built with the Rust csgrs kernel.",
  "topics": [
   "partcad",
   "csgrs",
   "csg",
   "constructive-solid-geometry",
   "rust",
   "examples",
   "cad",
   "cad-as-code",
   "gears",
   "tpms",
   "airfoil",
   "3d-models"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cadcraft": {
  "description": "CADCraft for PartCAD: read AutoCAD DWG and DXF drawings as parts and assemblies, and write technical drawings of any CAD object as DWG or DXF.",
  "topics": [
   "partcad",
   "cadcraft",
   "dwg",
   "dxf",
   "autocad",
   "technical-drawing",
   "drafting",
   "2d-cad",
   "cad",
   "rust",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-solidcraft": {
  "description": "SolidCraft for PartCAD: read SolidCraft parametric designs, Rhino (.3dm) and IGES files as CAD parts, and export drawings with the open-source Rust CAD application.",
  "topics": [
   "partcad",
   "solidcraft",
   "rhino",
   "3dm",
   "iges",
   "parametric-cad",
   "cad",
   "technical-drawing",
   "rust",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-quadwild-bimdf": {
  "description": "Quad remeshing for PartCAD with QuadWild Bi-MDF: export any CAD part as a quad mesh (OBJ) that follows its feature lines, or import STEP, STL and OBJ files remeshed into quads.",
  "topics": [
   "partcad",
   "quadwild",
   "quad-mesh",
   "remeshing",
   "quad-remeshing",
   "mesh-processing",
   "geometry-processing",
   "obj",
   "cad",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-render-draftwright": {
  "description": "Technical drawings for PartCAD with draftwright: orthographic views, dimensions, section views with ISO hatching and a title block, as PDF, SVG or DXF.",
  "topics": [
   "partcad",
   "draftwright",
   "technical-drawing",
   "engineering-drawing",
   "drafting",
   "pdf",
   "svg",
   "dxf",
   "cad",
   "build123d",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-qual-lockwire": {
  "description": "Lockwire for PartCAD: run Lockwire's preflight check of a robot design's power, weight, bus and torque budgets as a PartCAD qualification test.",
  "topics": [
   "partcad",
   "lockwire",
   "robotics",
   "qualification",
   "design-verification",
   "preflight-check",
   "digital-thread",
   "cad",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-scan-pdal": {
  "description": "Point clouds for PartCAD with PDAL: turn lidar and 3D laser scans in any format PDAL reads (PCD, PTX, E57, EPT, COPC) into solid CAD parts.",
  "topics": [
   "partcad",
   "pdal",
   "point-cloud",
   "lidar",
   "3d-scanning",
   "laser-scanning",
   "copc",
   "e57",
   "reverse-engineering",
   "cad",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-volume-openvdb": {
  "description": "OpenVDB for PartCAD: turn .vdb volumes - level sets, fog volumes, CT scans and simulation fields - into exact solid CAD parts.",
  "topics": [
   "partcad",
   "openvdb",
   "vdb",
   "voxels",
   "volumetric",
   "level-set",
   "ct-scan",
   "cad",
   "3d-models",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-printables": {
  "description": "Printables for PartCAD: search Printables and use its 3D printable models as CAD parts, fetched on demand with nothing vendored.",
  "topics": [
   "partcad",
   "3d-models",
   "3d-printing",
   "stl",
   "cad",
   "cad-library",
   "model-repository",
   "plugin",
   "printables",
   "prusa"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-sketchfab": {
  "description": "Sketchfab for PartCAD: search Sketchfab and use its downloadable 3D models as CAD parts, fetched on demand through the Sketchfab API.",
  "topics": [
   "partcad",
   "sketchfab",
   "3d-models",
   "gltf",
   "cad",
   "cad-library",
   "model-repository",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-cults3d": {
  "description": "Cults3D for PartCAD: search Cults3D and use your own creations as CAD parts, through the Cults3D API.",
  "topics": [
   "partcad",
   "3d-models",
   "3d-printing",
   "stl",
   "cad",
   "cad-library",
   "model-repository",
   "plugin",
   "cults3d"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-grabcad": {
  "description": "GrabCAD for PartCAD: search the GrabCAD Community Library and use its CAD models as parts, fetched on demand with nothing vendored.",
  "topics": [
   "partcad",
   "grabcad",
   "3d-models",
   "step",
   "cad",
   "cad-library",
   "model-repository",
   "mechanical-engineering",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-makerworld": {
  "description": "MakerWorld for PartCAD: search MakerWorld and use its 3D printable models as CAD parts, fetched on demand with nothing vendored.",
  "topics": [
   "partcad",
   "3d-models",
   "3d-printing",
   "stl",
   "cad",
   "cad-library",
   "model-repository",
   "plugin",
   "makerworld",
   "bambu-lab"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-thingiverse": {
  "description": "Thingiverse for PartCAD: search Thingiverse and use its 3D printable models as CAD parts, fetched on demand through the Thingiverse API.",
  "topics": [
   "partcad",
   "3d-models",
   "3d-printing",
   "stl",
   "cad",
   "cad-library",
   "model-repository",
   "plugin",
   "thingiverse"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-repo-google-earth": {
  "description": "Google Earth for PartCAD: terrain elevation and photorealistic 3D tiles of any place on Earth as CAD parts, built from Google Maps Platform data with your own API key.",
  "topics": [
   "partcad",
   "google-earth",
   "google-maps",
   "terrain",
   "elevation",
   "3d-tiles",
   "heightmap",
   "gis",
   "geospatial",
   "3d-models",
   "cad",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-collection-openusd-nvidia": {
  "description": "NVIDIA Omniverse sample content for PartCAD: the OpenUSD asset packs - ArchVis props, industrial assets and more - served as PartCAD parts on demand.",
  "topics": [
   "partcad",
   "openusd",
   "usd",
   "usdz",
   "3d-models",
   "3d-assets",
   "cad",
   "plugin",
   "nvidia",
   "omniverse",
   "digital-twin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-collection-openusd-disney-moana": {
  "description": "Disney's Moana Island Scene for PartCAD: the island and each of its 20 OpenUSD elements, served as PartCAD parts on demand.",
  "topics": [
   "partcad",
   "openusd",
   "usd",
   "usdz",
   "3d-models",
   "3d-assets",
   "cad",
   "plugin",
   "moana-island-scene",
   "disney",
   "computer-graphics"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-collection-openusd-pixar": {
  "description": "Pixar's OpenUSD sample assets for PartCAD: the Kitchen Set, the City Set and the other openusd.org downloads, served as PartCAD parts on demand.",
  "topics": [
   "partcad",
   "openusd",
   "usd",
   "usdz",
   "3d-models",
   "3d-assets",
   "cad",
   "plugin",
   "pixar",
   "kitchen-set",
   "computer-graphics"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-collection-openusd-apple": {
  "description": "Apple's AR Quick Look gallery for PartCAD: the USDZ example models from Apple's ARKit gallery, served as PartCAD parts on demand.",
  "topics": [
   "partcad",
   "openusd",
   "usd",
   "usdz",
   "3d-models",
   "3d-assets",
   "cad",
   "plugin",
   "apple",
   "arkit",
   "ar-quick-look",
   "augmented-reality"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-collection-openusd-aswf-dpel": {
  "description": "ASWF Digital Production Example Library for PartCAD: Animal Logic's ALab and Intel's 4004 Moore Lane OpenUSD scenes, served as PartCAD parts on demand.",
  "topics": [
   "partcad",
   "openusd",
   "usd",
   "usdz",
   "3d-models",
   "3d-assets",
   "cad",
   "plugin",
   "aswf",
   "dpel",
   "alab",
   "computer-graphics",
   "vfx"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-collection-openusd-usd-wg": {
  "description": "ASWF USD Working Group assets for PartCAD: the OpenUSD sample and test assets of usd-wg/assets - chess set, teapots and more - served as PartCAD parts on demand.",
  "topics": [
   "partcad",
   "openusd",
   "usd",
   "usdz",
   "3d-models",
   "3d-assets",
   "cad",
   "plugin",
   "aswf",
   "usd-wg",
   "test-assets",
   "computer-graphics"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-ldraw": {
  "description": "LDraw for PartCAD: the whole LDraw library of LEGO parts as parametric CAD parts, meshed on demand from LDraw .dat files, with colours and connections.",
  "topics": [
   "partcad",
   "lego",
   "ldraw",
   "bricks",
   "cad",
   "3d-models",
   "lego-parts",
   "parts-library",
   "moc",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-ldraw-examples": {
  "description": "LEGO models as PartCAD assemblies built from LDraw parts: a gothic castle and an F1 car, with renders, bills of materials and price quotes.",
  "topics": [
   "partcad",
   "lego",
   "ldraw",
   "bricks",
   "cad",
   "3d-models",
   "moc",
   "lego-castle",
   "examples",
   "assembly"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-brickowl": {
  "description": "Brick Owl for PartCAD: price a LEGO model's bill of materials at the lots Brick Owl's sellers have for sale, by LDraw part number.",
  "topics": [
   "partcad",
   "lego",
   "ldraw",
   "bricks",
   "cad",
   "3d-models",
   "brickowl",
   "bom",
   "pricing",
   "procurement",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-bricklink": {
  "description": "BrickLink for PartCAD: price a LEGO model's bill of materials from BrickLink's price guide of lots for sale, by LDraw part number.",
  "topics": [
   "partcad",
   "lego",
   "ldraw",
   "bricks",
   "cad",
   "3d-models",
   "bricklink",
   "bom",
   "pricing",
   "procurement",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-lego-pick-a-brick": {
  "description": "LEGO Pick a Brick for PartCAD: price a LEGO model's bill of materials at LEGO's own Pick a Brick shop, by LDraw part number.",
  "topics": [
   "partcad",
   "lego",
   "ldraw",
   "bricks",
   "cad",
   "3d-models",
   "pick-a-brick",
   "bom",
   "pricing",
   "procurement",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-simpson-strong-tie": {
  "description": "Simpson Strong-Tie for PartCAD: structural connectors, fasteners and anchors as CAD parts built from the products' own 3D models (IFC), in US and European catalogues.",
  "topics": [
   "partcad",
   "simpson-strong-tie",
   "structural-connectors",
   "fasteners",
   "construction",
   "timber-framing",
   "ifc",
   "bim",
   "3d-models",
   "cad",
   "parts-catalog",
   "procurement",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-sick": {
  "description": "SICK for PartCAD: over 36,000 SICK sensors, safety systems and automation products as CAD parts built from SICK's own STEP models, by product category.",
  "topics": [
   "partcad",
   "sick",
   "sick-sensors",
   "sensors",
   "industrial-automation",
   "step",
   "3d-models",
   "cad",
   "cad-library",
   "parts-catalog",
   "procurement",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-sap": {
  "description": "SAP Commerce catalogues for PartCAD: products of manufacturers whose stores run on SAP Commerce (Hybris) as CAD parts with their own 3D models and categories.",
  "topics": [
   "partcad",
   "sap-commerce",
   "hybris",
   "product-catalog",
   "3d-models",
   "cad",
   "parts-catalog",
   "procurement",
   "digital-thread",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-svc-commerce-ikea": {
  "description": "IKEA for PartCAD: IKEA products as CAD parts by IKEA's own categories, price quotes at your nearest store, and furnished room scenes with floor plans.",
  "topics": [
   "partcad",
   "ikea",
   "furniture",
   "interior-design",
   "floor-plan",
   "3d-models",
   "cad",
   "parts-catalog",
   "procurement",
   "pricing",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-homedepot": {
  "description": "The Home Depot for PartCAD: dimensional lumber, plywood and hardware as CAD parts with SKUs, and cost estimates for assemblies built from them.",
  "topics": [
   "partcad",
   "homedepot",
   "home-depot",
   "lumber",
   "hardware",
   "diy",
   "woodworking",
   "procurement",
   "bom",
   "pricing",
   "digital-thread",
   "cad",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-lowes": {
  "description": "Lowe's for PartCAD: dimensional lumber, plywood and hardware as CAD parts with SKUs, and cost estimates for assemblies at your Lowe's store's prices.",
  "topics": [
   "partcad",
   "lowes",
   "lumber",
   "hardware",
   "diy",
   "woodworking",
   "procurement",
   "bom",
   "pricing",
   "digital-thread",
   "cad",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "svc-commerce-gobilda": {
  "description": "goBILDA store for PartCAD: cost estimates for robot assemblies built from goBILDA parts, priced at the goBILDA online store.",
  "topics": [
   "partcad",
   "gobilda",
   "robotics",
   "ftc",
   "first-tech-challenge",
   "procurement",
   "bom",
   "pricing",
   "digital-thread",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-furniture-basic": {
  "description": "DIY furniture as code with PartCAD: a workspace desk made of standard dimensional lumber and plywood, cut to size with just a saw and priced at The Home Depot or Lowe's.",
  "topics": [
   "partcad",
   "furniture",
   "diy",
   "woodworking",
   "desk",
   "lumber",
   "plywood",
   "cad",
   "cad-as-code",
   "bom"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-robotics-part-vendor-gobilda": {
  "description": "goBILDA parts for PartCAD: structure, motion and hardware components of the goBILDA robotics build system as CAD parts (STEP) with example assemblies.",
  "topics": [
   "partcad",
   "gobilda",
   "robotics",
   "ftc",
   "first-tech-challenge",
   "3d-models",
   "step",
   "cad",
   "cad-library",
   "parts-library",
   "mechanical-engineering"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-robotics-part-vendor-dfrobot": {
  "description": "DFRobot parts for PartCAD: DFRobot robotics components, such as the 136x24 mm rubber wheel, as CAD parts (STEP) with vendor SKUs.",
  "topics": [
   "partcad",
   "dfrobot",
   "robotics",
   "3d-models",
   "step",
   "cad",
   "cad-library",
   "parts-library"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-standard-imperial-dimensional-lumber": {
  "description": "US dimensional lumber and plywood for PartCAD: parametric CAD parts in nominal imperial sizes (2x4, 2x6, 4x4, sheet goods) with actual dressed dimensions per ALSC PS 20.",
  "topics": [
   "partcad",
   "lumber",
   "dimensional-lumber",
   "plywood",
   "2x4",
   "woodworking",
   "construction",
   "imperial",
   "3d-models",
   "cad",
   "parametric-design",
   "standards"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-standard-metric-m": {
  "description": "Metric M-size interfaces for PartCAD: standard holes, openings, shafts and screws in every metric size, declared parametrically so that parts mate by interface.",
  "topics": [
   "partcad",
   "metric",
   "metric-fasteners",
   "screws",
   "iso-metric",
   "interfaces",
   "standards",
   "mechanical-engineering",
   "cad",
   "parametric-design"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-standard-metric-nema": {
  "description": "NEMA stepper motor interfaces for PartCAD: NEMA 17 motor, motor mount and bracket hole patterns, so that motors and brackets mate by interface.",
  "topics": [
   "partcad",
   "nema",
   "nema17",
   "stepper-motor",
   "motor-mount",
   "interfaces",
   "standards",
   "mechanical-engineering",
   "cad"
  ],
  "homepage": "https://partcad.org"
 },
 "std-fastener-nail": {
  "description": "Nails for PartCAD: parametric nails for timber construction per ASTM F1667 and EN 14592, imperial and metric, with the interfaces they are driven through and held by.",
  "topics": [
   "partcad",
   "nails",
   "fasteners",
   "timber-construction",
   "woodworking",
   "astm-f1667",
   "en-14592",
   "eurocode-5",
   "standards",
   "3d-models",
   "cad",
   "parametric-design"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-cqwarehouse": {
  "description": "cq_warehouse for PartCAD: parametric metric and imperial fasteners - screws, nuts and washers - from the CadQuery cq_warehouse library as PartCAD packages.",
  "topics": [
   "partcad",
   "cq-warehouse",
   "cadquery",
   "fasteners",
   "screws",
   "nuts",
   "washers",
   "metric",
   "imperial",
   "parametric-design",
   "3d-models",
   "cad",
   "cad-library"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-bosl2": {
  "description": "BOSL2 for PartCAD: the Belfry OpenSCAD Library v2 as a catalogue of parametric CAD parts, generated on demand from BOSL2 module signatures.",
  "topics": [
   "partcad",
   "bosl2",
   "openscad",
   "parametric-design",
   "3d-models",
   "3d-printing",
   "cad",
   "cad-library",
   "plugin"
  ],
  "homepage": "https://partcad.org"
 },
 "std-manufacturing-materials-wood": {
  "description": "Wood for PartCAD: North American softwood species groups for dimensional lumber and plywood - density, modulus and more - as PartCAD materials.",
  "topics": [
   "partcad",
   "materials",
   "material-properties",
   "material-database",
   "manufacturing",
   "engineering",
   "cad",
   "wood",
   "lumber",
   "softwood",
   "woodworking"
  ],
  "homepage": "https://partcad.org"
 },
 "std-manufacturing-materials-fluid": {
  "description": "Fluids for PartCAD: air, fresh water and seawater with temperature-dependent density and viscosity (ITTC), as PartCAD materials for CFD and hydrostatics.",
  "topics": [
   "partcad",
   "materials",
   "material-properties",
   "material-database",
   "manufacturing",
   "engineering",
   "cad",
   "fluids",
   "water",
   "seawater",
   "air",
   "cfd"
  ],
  "homepage": "https://partcad.org"
 },
 "std-manufacturing-materials-plastic": {
  "description": "Plastics for PartCAD: thermoplastics, composites and elastomers - PLA, PETG, ABS, nylon, TPU and more - with mechanical properties, as materials for 3D printing and FEA.",
  "topics": [
   "partcad",
   "materials",
   "material-properties",
   "material-database",
   "manufacturing",
   "engineering",
   "cad",
   "plastics",
   "polymers",
   "3d-printing",
   "filament",
   "pla"
  ],
  "homepage": "https://partcad.org"
 },
 "std-manufacturing-materials-metals": {
  "description": "Metals for PartCAD: standard metals and alloys - aluminium, steels, stainless, titanium and more - with mechanical properties, as PartCAD materials for manufacturing and FEA.",
  "topics": [
   "partcad",
   "materials",
   "material-properties",
   "material-database",
   "manufacturing",
   "engineering",
   "cad",
   "metals",
   "alloys",
   "aluminium",
   "steel"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-electronics-sbcs-raspberrypi": {
  "description": "Raspberry Pi for PartCAD: 3D CAD models (STEP) of Raspberry Pi 3B, 3B+, 4B and the 7 inch touchscreen, for enclosure and assembly design.",
  "topics": [
   "partcad",
   "3d-models",
   "step",
   "cad",
   "cad-library",
   "electronics",
   "single-board-computer",
   "raspberry-pi",
   "raspberrypi",
   "enclosure-design"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-electronics-sbcs-intel": {
  "description": "Intel NUC for PartCAD: 3D CAD models (STEP) of Intel NUC boards as single-solid envelopes, for enclosure design, clearance and interference checks.",
  "topics": [
   "partcad",
   "3d-models",
   "step",
   "cad",
   "cad-library",
   "electronics",
   "single-board-computer",
   "intel",
   "nuc",
   "intel-nuc",
   "enclosure-design"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-electronics-sbcs-arduino": {
  "description": "Arduino for PartCAD: 3D CAD models (STEP) of Arduino Uno R3 and Mega 2560 boards, for enclosure and assembly design.",
  "topics": [
   "partcad",
   "3d-models",
   "step",
   "cad",
   "cad-library",
   "electronics",
   "single-board-computer",
   "arduino",
   "arduino-uno",
   "mega2560",
   "enclosure-design"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-electromechanics-towerpro": {
  "description": "TowerPro for PartCAD: 3D CAD models (STEP) of the TowerPro MG90S digital servo, with an example assembly.",
  "topics": [
   "partcad",
   "towerpro",
   "mg90s",
   "servo",
   "servo-motor",
   "robotics",
   "3d-models",
   "step",
   "cad",
   "cad-library"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-electromechanics-stepperonline": {
  "description": "STEPPERONLINE for PartCAD: 3D CAD models (STEP) of a NEMA 17 stepper motor, planetary gearboxes, and stepper and brushless motor drivers, with vendor SKUs.",
  "topics": [
   "partcad",
   "stepperonline",
   "stepper-motor",
   "nema17",
   "gearbox",
   "motor-driver",
   "cnc",
   "robotics",
   "3d-models",
   "step",
   "cad",
   "cad-library"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-electromechanics-cloudray": {
  "description": "Cloudray for PartCAD: 3D CAD model (STEP) of the Cloudray DM556SX2 dual stepper motor driver, with vendor SKU.",
  "topics": [
   "partcad",
   "cloudray",
   "stepper-driver",
   "stepper-motor",
   "cnc",
   "laser-cutter",
   "3d-models",
   "step",
   "cad",
   "cad-library"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-electrical-ego": {
  "description": "EGO POWER+ for PartCAD: a 3D CAD model (STEP) of the EGO POWER+ 7.5 Ah battery, for designing mounts and battery-powered equipment.",
  "topics": [
   "partcad",
   "ego",
   "ego-power-plus",
   "battery",
   "3d-models",
   "step",
   "cad",
   "cad-library"
  ],
  "homepage": "https://partcad.org"
 },
 "partcad-examples-competition-tootalltoby": {
  "description": "Too Tall Toby CAD practice models, built from drawings by AI coding agents with PartCAD's gen-part skill: a benchmark for AI CAD modelling from technical drawings.",
  "topics": [
   "partcad",
   "tootalltoby",
   "cad",
   "ai-cad",
   "text-to-cad",
   "benchmark",
   "ai-agents",
   "llm",
   "technical-drawing",
   "build123d",
   "cadquery",
   "3d-models"
  ],
  "homepage": "https://partcad.org"
 },
 ".github": {
  "description": "PartCAD organization profile: community health files and the README shown at github.com/partcad.",
  "topics": [
   "partcad",
   "organization-profile",
   "community-health"
  ],
  "homepage": "https://partcad.org"
 },
 "devcontainers-features": {
  "description": "Dev Container Features used by PartCAD: install apt packages, pip packages and the Starship prompt in a development container.",
  "topics": [
   "devcontainer",
   "devcontainer-features",
   "devcontainers",
   "apt",
   "pip",
   "starship",
   "partcad"
  ],
  "homepage": ""
 },
 "devcontainer-dotfiles": {
  "description": "Dotfiles applied to PartCAD's development container.",
  "topics": [
   "dotfiles",
   "devcontainer",
   "partcad"
  ],
  "homepage": ""
 },
 "dotfiles": {
  "description": "Dotfiles for PartCAD development: terminal, Starship prompt and bash completion configuration, with a dev container install script.",
  "topics": [
   "dotfiles",
   "starship",
   "bash",
   "devcontainer",
   "partcad"
  ],
  "homepage": ""
 }
}
JSON
)
for r in $(jq -r 'keys[]' <<<"$DATA"); do
  if [ "$DRY" = "--dry-run" ]; then
    jq -r --arg r "$r" '.[$r] | "\($r)\n  \(.description)\n  \(.homepage)\n  \(.topics|join(" "))"' <<<"$DATA"
    continue
  fi
  jq --arg r "$r" '.[$r] | {description, homepage}' <<<"$DATA" | gh api -X PATCH "repos/$ORG/$r" --input - --silent
  jq --arg r "$r" '{names: .[$r].topics}' <<<"$DATA" | gh api -X PUT "repos/$ORG/$r/topics" --input - --silent
  echo "updated $ORG/$r"
done
