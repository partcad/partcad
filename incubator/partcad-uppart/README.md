# Parts of Claude's 3D Builds, by UpPart

A part type that builds a **Partdown** design, the text Claude's 3D Builds describes a part in (`partdown 2`, in a
`.part` file), with [UpPart](https://github.com/pzfreo/uppart): an independent compiler for it, written in Rust, that
runs on your own machine. The part is an exact solid like any other of PartCAD's: it renders, exports, goes into
assemblies and is checked.

```yaml
dependencies:
  uppart:
    type: git
    url: https://github.com/partcad/partcad-uppart

parts:
  bracket:
    type: uppart:partdown      # reads bracket.part

  wide_bracket:
    type: uppart:partdown
    path: bracket.part         # the same design...
    parameters:                # ...with its own parameters set
      width:
        type: float
        default: 60.0
```

Save the design's `.part` file beside `partcad.yaml`, with every file it names (`use lid = part("lid.part")`, a mesh, a
STEP file) in the same directory. `pc info :bracket` lists the parameters the design has, with the range it allows.
`tests/` is a workspace with one part of each kind.

| Of the design | What becomes of it |
|---|---|
| Geometry | The part. A sculpted surface, and one taken from a mesh, is faceted: UpPart says so, and PartCAD repeats it |
| `param` | Set by the part's `parameters` of the same names: numbers, in mm and degrees. One the design does not have, or a value outside its range, fails the part |
| `color "#rrggbb"` | The colour the part is drawn in. One given to some of its features is not read |
| `material "..."` | Shown by `pc info`. It is a name and not a PartCAD material, so give the part a `material` parameter for its mass |
| `use`, meshes, STEP files | Read, and the part is built again when one of them changes |
| An assembly (`.asm`) | With `path: stack.asm`, one part of all its solids, at the pose it declares. Its joints are not read, and it takes no parameters |
| Frames, tolerances, `made by` | Not read |

UpPart is made from public designs rather than from a specification, and is not Anthropic's. It fails what it does not
know, but it can read a feature otherwise than 3D Builds does: compare a part with the original before making it. This
package checks what it can, that the solid OpenCASCADE reads has the volume and the bodies UpPart measured.

A modelled thread is read rightly, but PartCAD's volume and mass of it come from OpenCASCADE's integration over its
faces, which was 3 % off for the one in `tests/`.

## Where UpPart comes from

It is a native program with no releases and no package on PyPI, so it is not installed by itself:

* **In the `docker` sandbox**, from this package's image (`Dockerfile`), which builds it at a pinned commit. The image is
  not published while the package is incubated here. Build it with
  `docker build -t ghcr.io/partcad/partcad-uppart:$(./image-tag.sh)-amd64 .`, or with `--build-arg ARCH=arm64` and
  `-arm64`.
* **In any other sandbox** (`PC_PYTHON_SANDBOX=venv`, or `conda`), the machine's own: the one `PARTCAD_UPPART` names, or
  `uppart` on `PATH`, or in `~/.cargo/bin`, where this puts it in about three minutes:

  ```shell
  cargo install --locked --git https://github.com/pzfreo/uppart --rev ae36e5355917d935195341b9d9c9820191a03b41 uppart
  ```

UpPart says `0.1.0` whichever commit it is built from, so a copy at another commit cannot be told from the pinned one,
and the parts it builds are cached as if it were. After replacing it, build them anew (`pc system reset --cache-only`).

To move to another commit, change it in `partdown_part.py`, `Dockerfile` and here, raise `CACHE_VERSION`, and put what
`./image-tag.sh` prints into `partcad.yaml`.

## Testing

```shell
pytest                  # with UpPart, PartCAD and OpenCASCADE; what is missing is skipped
pytest -m "not slow"    # without PartCAD's sandbox
```

## Before this has a repository of its own

A `LICENSE` (Apache 2.0) and a `.gitignore`, and workflows that run the tests and publish the image for both
architectures. `partcad/partcad-csgrs`, which also wraps a Rust program, has both, and one that publishes the program
for every platform, which would spare users without Docker the Rust build.
