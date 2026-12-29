# partcad-render-vdmc: MPEG V-DMC of a mesh sequence

A render type a package supplies, `vmesh` ("MPEG V-DMC"): the frames of a mesh PartCAD hands a
type that says `frames: mesh`, encoded as an MPEG V-DMC bitstream (video-based dynamic mesh
coding, ISO/IEC 23090-29) by the reference software, `MPEGGroup/mpeg-vdmc-tm`, in this package's
container. Two subjects have such frames:

* a simulation whose plugin hands over a mesh (`feed: mesh`): `pc qual sim render -t <this package>:vmesh`;
* an analysis's result with steps or modes, which PartCAD's reader of results makes frames of in the
  type's own sandbox (a transient through its steps, a mode swinging): `pc cae render -t <this package>:vmesh`.

In the index this package will be `//pub/render/vdmc`. It is incubated in PartCAD's repository
(`incubator/partcad-render-vdmc`) until it has a repository of its own; nothing here publishes
anything, its image included.

```shell
PC_TELEMETRY_TYPE=none pc --no-ansi qual sim render plate -t //pub/render/vdmc:vmesh -O out/
PC_TELEMETRY_TYPE=none pc --no-ansi cae render bracket --fea --step 2 --fps 10 --duration 1 -t //pub/render/vdmc:vmesh -O out/
```

## What goes in, and what comes out

**What the encoder reads**, verified from the reference software's source at v14.0
(`ecffe4212e5e956761c4fa14a17c453ae916b0b1`) and by running it, which corrects what PartCAD's design
record first inferred from the README (a numbered OBJ sequence *with PNG textures*):

* a numbered sequence of OBJ, PLY or VMB meshes, named by a printf pattern (`srcMesh`, with
  `startFrameIndex` and `frameCount`; `encodeParams.h:224-227`, `:323-330`; the files by
  `vmesh::expandNum`, `source/lib/vmeshCommon/util/mesh.hpp:1454-1471`). OBJ faces must be
  triangles: a quad is silently dropped (`mesh.cpp:310-327`);
* **a texture only while `encodeTextureVideo` is on**, which is the default (`encoder.hpp:315`). With it
  off nothing of an attribute is checked or coded (`encodeParams.h:161`, `:1350`);
* **positions as they are, not normalised by a box**: each is scaled by (2^qp - 1) / (2^B - 1), where
  `qp` is `baseMeshPositionBitDepth` and `B` `positionBitDepth`, rounded and **clamped** to
  [0, 2^qp - 1] (`source/lib/basemeshEncoder/baseMeshEncoder.cpp:740-743`, `:822-828`), and the decoder
  multiplies back (`source/lib/vmeshDecoder/conversionAnnex.cpp:54-66`). A negative coordinate
  silently comes back as nought.
* **no colour per point.** The OBJ reader takes the first three numbers of a `v` line
  (`mesh.cpp:298-301`); the PLY reader loads `red green blue`, but the Edgebreaker coder's wrapper hands on
  positions, texture coordinates, normals and face ids only
  (`source/wrapper/geometryEncoder/mpegGeometryEncoder.cpp:50-160`; "COLOR attributes are not implemented
  in current MEB version", `:202`), and the syntax's `BASEMESH_ATTRIBUTE_COLOR` is used by no encoder
  source. The only way to colour is a texture with a parameterisation.

So `render_vmesh.py`:

1. reads the frames as `partcad_utils.feed` writes them (the copy beside PartCAD's wrappers): each held
   to its own counts, a point at NaN or a triangle on a point it does not have refused, a frame that says
   no triangles taking the last ones said;
2. puts every frame on **one grid** - the box of all of them, 2^`position_bits` - 1 steps along its
   longest side - and writes each as an OBJ of grid coordinates and triangles;
3. runs `encode` with what keeps the input's connectivity (`baseIsSrc: 1`, `subdivIsBase: 1`,
   `subdivisionIterationCount: 0`, `encodeDisplacements: 0`), no texture (`encodeTextureVideo: 0`), and
   each frame on its own (`analyzeGof: 0`);
4. writes the bitstream, and beside it **`<file>.json`** - `run.vmesh.json` beside `run.vmesh` - with what
   the bitstream does not say: the grid, as `offset_mm` and `step_mm`, each the very float the frames were
   moved onto it with (JSON's spelling of a number reads back as that number); `rate` and each frame's
   time in seconds (`times_s`), since the bitstream is a sequence of frames at the feed's rate; and the
   frame, point and triangle counts, `position_bits` and the encoder. **Undoing the grid:** a decoded
   point is in millimetres `offset_mm + coordinates x step_mm`, axis by axis. A note says the same, each
   number spelled as it reads back, and names the file. A client writes the two as one directory,
   `<run>.vmesh/`, holding `render.vmesh` and `render.vmesh.json`.

What it does not carry, and says so in a warning when the frames had it: **a value or a colour per
point** (a mesh run's or a result's field). PartCAD's own `png`, `webm` and `glb` of the same frames are
coloured by it.

| Setting | Default | |
| --- | --- | --- |
| `position_bits` | 16 | the grid: 2^bits - 1 steps along the longest side of the box of every frame (8 to 20). 16 is 1.5 um on a 100 mm part |

A package that wants another sets it in its own `analysis:` section, under `render: vmesh:`
for a result and `multibody: render: vmesh:` for a run, which is layered over this one for its
objects, or for any object with `-e <that package>`.

## Limits of the reference software at v14.0

* **Inter-frame coding crashes** on meshes without texture coordinates: `analyzeGof: 1` ends in a
  segmentation fault in `referencable()` (`source/lib/vmeshCommon/sequenceInfo.cpp:78-79`). So every frame
  is coded on its own, and a run is about as many bytes a frame as its first.
* The decoder must be given `--decTex` even when there is no texture: without it,
  `Sequence::save` takes a substring at `npos` of an empty path and the decoder aborts with
  `std::out_of_range` (exit 134) after the first group (`source/lib/vmeshCommon/vmc.hpp:570-571`). No
  image is written.
* The decoder's OBJ is written at six significant digits (`mesh.cpp:378`), which can exceed the grid's
  half step; its PLY is binary, in doubles. Decode to PLY.
* Draco is not compiled in (`--meshCodecId=DRACO` exits 255).

Decoding, then, is

```shell
decode --compressed=run.vmesh --decMesh=frame_%04d.ply --decTex=frame_%04d.png --decMat=frame_%04d.mtl --startFrameIndex=0
```

and each `frame_NNNN.ply`'s points, times `step_mm` plus `offset_mm` of `run.vmesh.json`, are the frame
in millimetres; frame `N` is at `times_s[N]`.

## The round trip

`tests/test_render_vmesh.py::test_a_deforming_plate_comes_back_through_the_reference_decoder` encodes a
deforming plate (21 x 21 points, 800 triangles, 100 mm across, its far edge coming down 20 mm over eight
frames) through this package's script and the reference `encode`, decodes it with the reference
`decode`, and holds what comes back to what was sent: the frame count; each frame's points and triangles,
the same triangles turning the same way, matched by position (the coder numbers the points in its own
order); and every point within half a step of the grid on every axis. At 16 bits that is
0.00153 mm a step, and the worst axis came back 0.00076 mm off - half a step - in a 3,181-byte bitstream.

Run through PartCAD's daemon, from a run of the 50-frame bending plate PartCAD's tests have, it came to
20,118 bytes, all 50 frames back with their 800 triangles, the worst point again half a step off; and a
mode of an analysis swinging, ten frames of a cube, to 816 bytes.

## The container

The type runs in `ghcr.io/partcad/partcad-render-vdmc:tmm-v14.0`, built from this directory's
`Dockerfile`: the reference software at the pinned commit, built with its own CMake, which fetches and
patches HM, its metric library, UVAtlas, DirectX-Mesh and the rest as it configures; then a runtime of
Ubuntu's `python3` with NumPy - which is all PartCAD's wrapper and this script need - and `libx11-6`, which
the binaries link through the metric's GLFW. Nothing publishes the image yet: the package's own repository
will. Until then build it here:

```shell
docker build -t ghcr.io/partcad/partcad-render-vdmc:tmm-v14.0 .
```

The reference software's CMake applies its patches to DirectXMath, DirectX-Mesh, UVAtlas and Draco with
`git am`, which commits each one and stops ("Committer identity unknown", then "Error during the dxmath patch
process") where git has no identity - which a fresh image has not. The build stage gives git one of its own
(`GIT_AUTHOR_*` and `GIT_COMMITTER_*`, `image-build@partcad.invalid`); nothing it commits leaves that stage. It
needs nothing else of where it runs: `HOME` is the one `docker build` gives (`/root`), no locale is set or
read, and the network it uses is `github.com`, `gitlab.com` and `vcgit.hhi.fraunhofer.de`, which configure
clones from.

`docker build` itself has not been run on this Dockerfile: there was no Docker where it was written. What was
run instead, at the pinned commit:

* the build stage's commands, in order, under an environment as empty as a build's (`env -i`, an empty `HOME`,
  `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_SYSTEM=/dev/null`): without the identity, configure stops at the
  dxmath patch as above; with it, all nine patches apply and `encode` and `decode` are built, with the
  eighteen licence files;
* the same in a chroot of the `ubuntu:24.04` image's own layer (amd64,
  `sha256:2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a`), each `RUN` as written with the
  environment `docker build` gives one - so with no package but those the Dockerfile installs - to the two
  binaries;
* the runtime stage in a second chroot of that layer: its packages, the two `COPY`s, and then this package's
  script in that image's own Python (3.12.3, NumPy 1.26.4) on an 8-frame plate and `decode` on what it wrote:
  no library missing, the 8 frames back, each one's 800 triangles as sent, every point within half a step.

Only this machine's network settings were passed in each: its proxy and the certificate it re-signs TLS with,
which a build behind that proxy needs whatever runs it. What none of that tests is Docker's own part - the
`COPY --from` between stages, the layer cache - and that is what the package's own repository's CI will build.

The frames reach the container both ways files reach any container PartCAD starts: mounted where PartCAD
has them, or (`useDockerRemote`) sent as the directory the command line names (`request_paths`), with the
request pointed at where they landed.

## Licences

This package's own files are under the Apache License 2.0, as PartCAD is.

**The reference software is not**: MPEGGroup/mpeg-vdmc-tm is under a BSD licence, copyright (c) ISO/IEC,
which says "this software may be subject to other third party and contributor rights, including patent
rights, and no such rights are granted under this licence". A redistribution in binary form must
reproduce its notice, so the image keeps it, and the licence of every dependency built into the
binaries, **beside the binaries, in `/opt/vdmc/licenses`**:

| In `/opt/vdmc/licenses` | Of | Licence |
| --- | --- | --- |
| `mpeg-vdmc-tm.COPYING` | the reference software | BSD, (c) ISO/IEC |
| `hm.COPYING` | HM, the HEVC reference software | BSD, (c) ITU/ISO/IEC |
| `mmetric.LICENSE.md`, `mmetric.dependencies.dmetric.LICENSE.md` | the mesh metric and its point cloud metric | BSD, (c) InterDigital, MERL, ISO/IEC |
| `mmetric.dependencies.glfw.LICENSE.md` | GLFW | zlib |
| `uvatlas.LICENSE`, `directx-headers.LICENSE`, `directx-math.LICENSE`, `directx-mesh.LICENSE` | UVAtlas and DirectX's headers, math and mesh libraries | MIT, (c) Microsoft |
| `schroedinger.COPYING` and its `.MPL`, `.LGPL`, `.GPL`, `.MIT` | Schroedinger | any one of MPL 1.1, LGPL, GPL or MIT |
| `nanoflann.nanoflann.hpp`, `libmd5.MD5.h`, `program-options-lite.program_options_lite.h`, `tinyply.readme.md` | the four that keep their licence in a source file, kept whole | BSD (nanoflann; libmd5 and program-options-lite (c) ITU/ISO/IEC); tinyply public domain (Unlicense) |

## Tests

Run by hand, as every package here is, with PartCAD's sources on the path:

```shell
cd incubator/partcad-render-vdmc
PC_TELEMETRY_TYPE=none PYTHONPATH=<checkout>/src pytest -c /dev/null --rootdir . tests
```

Two kinds, and they are not the same thing. The **plumbing** runs against a stand-in for the encoder -
a script of the test's own that writes down what the real one would be handed - and proves what the
script hands it (the grid, the triangles, the configuration) and every refusal, and that the frames go
by `request_paths` to a container that is sent files (PartCAD's own container service, in the test's
process, with the frames deleted here first). It encodes nothing. The **round trip** runs the reference
software itself, and is skipped, saying why, unless `PC_VDMC_BIN` names a directory holding `encode` and
`decode` (the image has them at `/opt/vdmc/bin`; a native build at
`build/Release/source/app` of a checkout of the pinned commit). `PC_VMESH_TEST_PYTHON` names the
interpreter the container test runs the wrapper with, to try it with what the image has: a `python3`
with NumPy and nothing else.
