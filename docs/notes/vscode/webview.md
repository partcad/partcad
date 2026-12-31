# The webview: bundles, wire format and 3D panes

How the viewer is built, what it may load, and how every 3D pane draws. A note of [ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md).

What holds for every pane, each of them load-bearing:

- **Three webpack bundles, two tsconfigs.** The extension host is CommonJS; a webview is a browser context and
  three.js ships its addons as ES modules only, so `src/webview` compiles under `tsconfig.webview.json` (and is
  excluded from `tsconfig.json`). `dist/viewer.js` is the Digital Thread and `dist/quotes.js` the Quotes view (see
  [shops](./shops.md)), which has no three.js in it: do not import from `viewer.ts` or `scene.ts` there. `npm run compile`
  builds all three.
- **The listen options are platform-specific, and getting that wrong is silent.** `SO_REUSEPORT` lets a second
  window share the viewer port instead of losing it, and libuv implements it only where it also load-balances
  — Linux and the BSDs — *rejecting the bind with ENOTSUP everywhere else*. Asking for it unconditionally
  therefore took the whole viewer down on Windows and macOS, with one line in the output channel to show for
  it, from the moment VS Code shipped a Node new enough to pass the option through (22.12). There is nothing
  to ask for instead on Windows: `listen` has no `reuseAddr` (that is `dgram`, for UDP), and libuv sets
  neither `SO_REUSEADDR` nor `SO_EXCLUSIVEADDRUSE` for a TCP server there on purpose, since `SO_REUSEADDR` on
  Windows means "take a port another process is using". `listenOptions` decides, and the second window falls
  back to the `EADDRINUSE` branch, which is what it always did.
- **The panel's CSP forbids network access.** Geometry arrives over `postMessage` and is parsed from memory;
  three.js is bundled rather than loaded from a CDN. Do not add an asset that is fetched at runtime — that is
  what rules out drei's `environment` presets, and why the renderer uses `RoomEnvironment`. It also admits
  only the one script its nonce names, so the viewer bundle is held to a single chunk
  (`LimitChunkCountPlugin`): a dependency's dynamic import split off into a file of its own would never load.
  `connect-src blob:` is the one fetch it admits, and it reaches nothing outside the page: three's `GLTFLoader`
  decodes an image embedded in a glb (a colour drawn with a texture) by fetching a `blob:` URL it made of those
  bytes itself, and without it the face is drawn with no image and nothing but a console line says why.
- **A file a tab shows is posted as a `Uint8Array` and shown through a Blob URL.** `src/viewer/payloads.ts`
  makes every file in a tab's answer bytes before it is posted -- a render, a model, a run's pictures and its
  video, the Build vs Buy thumbnails, a document's pictures (asked for with `image_bytes`) -- whether the daemon
  sent them as attachments or as base64, so the panel has one way to show each and no `atob` loop. `postMessage`
  hands a typed array over as it is. The CSP allows `blob:` for images, and a Blob URL holds its bytes until it
  is revoked, in a panel kept alive while hidden: so `src/webview/blobs.ts`'s `ObjectUrls` is owned by the view
  that shows the pictures and revoked when what it showed goes. A document from a daemon too old to send bytes
  still carries data URIs in `src`, which are shown as they were. The video is the exception to the Blob URL: a
  webview will not play one, so `videoPlayer.ts` feeds it to a `MediaSource` instead.
- **The wire format is shared with Python.** `src/viewer/protocol.ts` mirrors
  `src/partcad_ide_client/protocol.py`, which is the normative description. Changing one
  means changing both. `src/test/suite/viewerProtocol.test.ts` covers this side, and a Python test reads
  `protocol.ts` for the frame kinds and the capability names. **Every acknowledgement says what this side
  accepts** (`CAPABILITIES`), and that is the only way PartCAD learns it may send a binary frame or an offer:
  something new this side can read is a new capability, never a change to what an existing one means.
- **A crash on the way up used to look like an idle panel.** The HTML's resting state is "Nothing to display
  yet.", and the renderer replaces it once geometry arrives -- so a renderer that never ran left exactly the
  message shown before the user has asked for anything. `scene.ts` builds its `THREE.WebGLRenderer` at module
  scope, and that constructor throws in a window with no WebGL, during `viewer.ts`'s *import*: no `message`
  handler registered, no `ready` posted, nothing logged. `host.ts` traps `error`/`unhandledrejection` and puts
  the reason in the overlay; it lives there because every webview module imports it, and a module's
  dependencies are evaluated before its own body, so it is installed before anything can throw.
- **No WebGL is not no 3D view -- in any pane.** Every pane that draws in 3D -- the 3D view (`scene.ts`) and the
  analysis result model (`cae.ts`) -- gets what it draws with from `surface.ts` (`createSurface`), the first of
  three backends the window can give: WebGL; else WebGPU, through three's `WebGPURenderer` (loaded from
  `three/webgpu` only then, which shares `three.core.js` with the `three` build the scene is made of, so the
  same meshes and materials draw); else the **canvas painter** (`painter.ts`), which projects the scene on the
  CPU with three's `Projector` and fills its triangles into a 2D canvas, far to near. Do not construct a
  `THREE.WebGLRenderer` in a pane: that is how the FEA tab drew nothing in a window where the 3D view coped. A
  backend that failed once is not tried again by the next pane, so a window says why once. The painter is
  2.5-3.5x faster than three's `SVGRenderer` on the same scene (one DOM element per triangle is what that
  costs), which is why it is ours rather than theirs. It is a different renderer with different limits, and
  the panes say where they differ: the model does not turn on its own until asked; it lights with ambient,
  hemisphere and directional lights only, without three's 1/pi Lambert term and with no light probe, so the
  3D view replaces its rig with a light
  that moves with the camera and the analysis view gives it the same flat light over pi; a solid (and an
  analysis result, which is the surface of a part) is drawn front-side only, because it orders whole triangles
  by depth and a far face would stripe the near one; a face is one colour, so a result's per-vertex colours
  are taken at its first vertex, after `cae.ts` has rewritten glTF's RGBA or normalised-integer `COLOR_0` as
  the three floats `Projector` reads; it converts colours to sRGB itself, as the GPU renderers do on the way
  out; and a model over `SOFTWARE_TRIANGLE_BUDGET` triangles is drawn as boxes (`boxesOf`) while the camera
  moves. The advice for getting the GPU back (`host.ts` `noWebGL`) is the tooltip of every such pane's
  `softwareNotice`. A WebGPU adapter is asked for before three is, because `WebGPURenderer` falls back to
  WebGL 2 by itself, and there is none. **An adapter and a successful `init()` do not make a WebGPU renderer
  that draws**, so `surface.ts` draws a probe first -- each kind of material the panes make, lines, each kind
  of light, inside a validation error scope -- and takes the painter if it fails. Two windows fail it
  for real: a Chromium older than the WebGPU specification three is written against (three since r185 sends a texture
  view's `swizzle` as a string, and Chromium 141 refuses that from every `createView`, so every frame threw),
  and one whose GPU process cannot present a WebGPU canvas, where the device is lost on the first frame. A lost
  device also rejects every error scope three left open with no `catch`, which reached `host.ts`'s trap and
  wrote "The Digital Thread hit an error" over a view that was drawing fine; `watchDevice` turns those into
  "the device was lost". **A device lost on the probe is a window that cannot present, not one that cannot
  draw**: Chromium's software adapter (SwiftShader) loses its device the moment any canvas - on the page or
  not, an `OffscreenCanvas` too - asks it for a frame, and draws into a texture perfectly well. So the probe is
  drawn again by a second renderer into a render target three treats as the screen (`setOutputRenderTarget`,
  so tone mapping and the colour space still apply), and if that passes the pane draws every frame that way
  and copies it into a 2D canvas (`offscreenSurface`, `readback.ts`): the same renderer, materials and lights
  as on a GPU - finishes, images and depth included, which the painter has none of - at about 50 ms a frame
  for a 640 by 420 view, one readback in flight at a time. Keep one output target for the life of the
  renderer and resize it: three keeps what it set up for the first, and never draws into a second. A surface
  whose adapter is the CPU's says `onCpu`, as the painter does, which is what shows `softwareNotice` and keeps
  the model still until it is turned. Where WebGL fails because the GPU process did, WebGPU often fails with
  it - Chromium then offers the API and no adapter at all - and the painter is what such a window ends up
  with. **three is at r187 or later on purpose**: r185's WebGPU renderer noticed a change to a material shared by
  several meshes on the first of them only (its `NodeMaterialObserver` checked a material once a frame and
  answered for the rest from the first), so the Opacity slider faded one instance of a part, and a finish
  switched off, or a CMF choice taken away, came back on one. Every face material here is shared by every
  instance of its colour.
- **WebGL that dies while a pane is open is replaced by the painter, in place.** A GPU process that crashes takes
  every WebGL context with it, and Chromium stops using the graphics card once it has crashed a few times; the canvas
  is then a broken page's icon. `contextLoss.ts` decides when a loss is for good - not given back within 3 s, or lost
  again within 5 s of being given back - because one that passes (a laptop woken from sleep) is no reason to give up
  the GPU. A shader that does not link counts as a loss: with no log from the compiler, it is what a GPU process
  that died in the middle of a frame looks like. `Surface.onReplaced` then hands the pane a painter, an error says so
  once per window (`reportMessage`), and no pane opened later tries WebGL or WebGPU again. **Whatever a pane does
  differently for the painter it has to be able to do to what is already on the stage** - the light, which side
  of a face is drawn, the boxes, a section being previewed - so nothing may be decided once from `software` as a module
  loads or a pane is attached: see `drawInSoftware` in `scene.ts`, `cae.ts` and `simulation3d.ts`. The canvas is
  another element afterwards, so a listener on `surface.domElement` has to be added again. A WebGPU surface that stops
  drawing is not replaced: it reports, and stays as it is. `tests/ide/test_viewer_render.py` takes WebGL away from
  each pane.
- **Every 3D pane draws only when something changed, on every backend -- not every frame.** The render loop
  runs at the display's rate and draws only when `invalidate` (`scene.ts`) or `dirty` (`cae.ts`) says the
  picture changed: the camera moved (OrbitControls' `change`, which auto-rotation and damping fire too), a
  SpaceMouse moved it, the pane was resized, what is shown or how it is drawn changed, the context was given
  back, the page was shown again. GPU panes used to draw every frame, and the painter alone did not: a complex
  assembly sitting still kept a CPU core busy for as long as the panel was open (#838), all of it CPU where
  Chromium draws WebGL with SwiftShader. Anything new that changes what a pane shows has to invalidate it,
  or it reaches the screen only with the next turn of the camera.
- **A shape is drawn in its own colour, and in goldenrod when it has none -- in every 3D pane, on every
  backend.** The colour is a node's `properties.color` (`#RRGGBB`, or `#RRGGBBAA` for a see-through one), or
  the nearest ancestor's, and `appearance.ts` decides it -- except for a primitive whose glb gives it a material
  of its own, which is how a part that colours its faces one by one arrives (a mesh per colour; see
  `wrapper_gltf._colored` and docs/design/cmf.md): `parseTemplate` notes that colour on the mesh before it drops
  the file's materials (`keepOwnColors`, reading the loader's `associations`, because three gives a primitive
  with no material a white default), and `paint` draws it in that colour with this viewer's material, so it is
  shaded, faded and flickered like the rest. A primitive drawn with an image (a colour whose display is a texture;
  `wrapper_gltf._with_looks`) keeps that image the same way, as the material's `map` with white under it --
  but by its geometry in `ownTextures`, not in `userData`: a clone copies `userData` through JSON, which a
  texture does not survive, while every clone shares the geometry. The image is the template's and is freed with
  it (`releaseTemplate`); `disposeMaterial` leaves a texture marked `cached` alone. A primitive whose CMF set says
  a finish (`extras.partcadFinish`, also written by `_with_looks`) keeps it in `userData` beside its colour, and is
  still drawn with the viewer's Phong material -- set as `finish.ts` says, to agree with a shaded `pc render`'s
  `finished_light`: shininess `2 / r^4 - 2` (three's 30 at the default 0.5), the specular colour what a dielectric
  reflects head on (`dielectricF0`: `((n - 1) / (n + 1))^2` times the specular strength, the 0.04 of the defaults)
  blended into the colour by the metalness, three's `specularStrength` the share reflected at a glance
  (`(1 - metallic) * specular + metallic`), the diffuse colour times `(1 - metallic) * (1 - transmission)`, the
  emission as three's `emissive` (linear, times its strength), and the room's reflection - the rig's lights
  evaluated along the mirrored view direction. `extras.partcadFinish` says the roughness and metallic always and the
  specular, ior, transmission and emission only where they are said; `parseFinish` fills in the defaults, and
  `finishKey` (`appearance.ts`) adds to a material's key only what differs from them, so a finish that says no more
  than before shares the material it did. What a face lets through is a blend, not a refraction (`transmissionBlend`):
  `CustomBlending` with `SrcAlphaFactor` and `ConstantColorFactor`, the constant `(1 - opacity) + opacity *
  transmission * (1 - metallic) * colour` - not `ConstantAlphaFactor`, which three's WebGPU backend maps to the whole
  constant colour - and the alpha left alone. Every pane draws its background into the frame, opaque
  (`Surface.setBackground`, from `look.ts`), rather than leaving the page to show through: the painter multiplies, then
  adds, over it, since a multiply over a transparent pixel is the tint itself and painted clear glass white; and on
  WebGPU it is what lets a clear face's light reach the screen at all, since three's output pass unpremultiplies before
  it tone maps and a pixel of alpha 0 - glass with nothing behind it - came out empty. WebGPU clears to the colour the
  Neutral tone mapping turns back into the background (`untoneMapped`), WebGL clears to it untouched (its clear colour
  is not tone mapped), and the browser render test checks both the background and a glow over it. WebGPU blends into a
  linear target before tone mapping, so what shows through differs from WebGL there, and the finish render test leaves
  transmission out. Not `MeshStandardMaterial`: a different
  lighting model would make a finished face of the default roughness look unlike an unfinished one beside it. That
  last term is one formula given to each renderer its own way, and **all three have to keep agreeing**: WebGL by a
  shader patch (`ROOM_REFLECTION`, `onBeforeCompile`), WebGPU by a lighting model of its own (`finishNode.ts`, loaded
  only on that backend: three's node materials drop `onBeforeCompile`, and its WebGPU build is ES modules only, which
  the extension host's tests cannot load), the painter per triangle (`painter.ts`, `roomFresnel`, `blinnPhong`).
  Under WebGPU a finished material reads its own values through `materialReference`, not uniform nodes made per
  material: three builds one program for every material whose nodes look alike and keeps the first one's nodes, so
  per-material uniforms drew every finish as the first. Below 100% on the Opacity slider a finish is drawn plain, with no
  glow and nothing let through (`setFinishShown`, a change of values and never of program). A primitive with no finish is drawn exactly as
  before. **A set chosen in the CMF tab** ("Show in 3D", `choice.ts`) is drawn as it always is and everything else
  faint, by swapping in a faded material per material (`Geometry.fadedMaterial`) and back; the Opacity slider goes on
  setting the swapped-out ones meanwhile. A set's faces are found by the mesh `extras.partcadSets` PartCAD writes for
  a payload whose section addresses faces or solids (`wrapper_gltf._split_by_set`), an item by node name. A face is
  more specific than
  its part or an assembly, so it wins
  over the node's colour; a node that nothing colours is `DEFAULT_COLOR`,
  `0xdaa520` -- OCCT's `Quantity_NOC_GOLDENROD`, and the colour PartCAD's own 2D projections draw an
  uncoloured shape in. That constant is the twin of `DEFAULT_COLOR` in `src/partcad/wrappers/appearance.py`,
  and a test on the Python side reads `appearance.ts` to hold the two together: change both. The 3D view
  keeps one material per colour per show (`Geometry.faceMaterial`), and paints every node as it is handed
  out, because geometry is shared between instances and the colour belongs to the instance. The FEA/CFD view
  gives the default to a mesh that brings no colour (an STL, a glTF primitive with no material) and leaves a
  result's own colours alone. Two things keep the colour *the* colour rather than one near it, and both were
  measured, not guessed: the 3D view tone-maps with PBR Neutral, because ACES Filmic paled goldenrod to yellow,
  and it is lit by a light probe of three's `RoomEnvironment` (`ROOM_LIGHT`) rather than by
  `scene.environment`, because three's WebGL renderer lights a Phong material with an environment and its
  WebGPU renderer only reflects it -- the same model was half as bright under WebGPU.
- **A shape that states `oneSided: true` is drawn from the front of its faces only.** That is what a wall
  reports (`src/partcad/surface.py`), and it is the whole of what a wall is for: from outside a room, its near
  walls are looked through. `appearance.ts` reads it beside the colour and hands it down the tree the same
  way and independently of it, and `Geometry.faceMaterial` gives such a shape a material of its own with
  `side: FrontSide` whatever the show draws everything else with -- a key of its own too (`/front`), so a
  wall never shares a material with a two-sided shape of its colour. Which side is the front is the
  triangles' winding, and the glTF PartCAD sends winds every triangle the way its face's normal points.
- **Nothing is escaped on its way into a pane.** What the tabs display is text out of a package's
  configuration -- a description, a part name, a supplier's answer, the name of a port -- so every pane builds
  its DOM node by node through `src/webview/dom.ts` rather than assigning `innerHTML`. `textContent` cannot be
  talked into being markup; a template literal can. The Contents tab is the one pane drawn from markup, a
  README's markdown with HTML in it, and it keeps the rule too: `marked` turns it into HTML, `DOMParser` into a
  document of its own that is never shown (nothing in one runs or loads), and `contents.ts` copies that node by
  node -- an element it lists is made anew with the attributes it lists, what runs, styles, embeds or is a form
  is dropped with what is in it, and any other element is reduced to its text. The parser is handed to the view
  rather than imported because `marked` is an ES module, which the suite's CommonJS compilation cannot load.
- **The webview has one test suite, and it brings its own DOM.** `src/test/suite/viewerTree.test.ts` runs in the
  extension host, which has none, so it installs a stand-in with the handful of methods `dom.ts` asks of an
  element and exercises what the pane lists for a node tree, which of it ends up drawn, what the render tabs'
  boxes resolve to, and that the three tabs share one answer, through it. Note that `tsc -p .` does **not**
  compile `src/webview` as a root, so a type error reachable only from there -- a use before declaration, say
  -- surfaces in `npm run compile` (webpack, over `tsconfig.webview.json`) and nowhere else. Run both. That is as far as this reaches: a test
  that imported anything else of `src/webview` would import `scene.ts`, which builds its renderer as it
  loads. Note that `tsconfig.json` excludes `src/webview` as a *root* -- an imported module is still compiled,
  which is why this works, and why what it imports has to be free of three.js.

**A SpaceMouse arrives by two roads, and `src/webview/spacemouse.ts` is the only file that knows what its axes
mean.** On Windows and macOS the renderer reads it through the Gamepad API; on Linux the extension host reads
spacenavd's socket (`src/viewer/spacenav.ts`) and forwards the events untouched, because spacenavd holds the
device and Chromium sees nothing of it. Do not convert spacenavd's values in the host: the test that holds the
two roads to each other (`src/test/suite/viewerSpaceMouse.test.ts`) can only do so while both conversions sit
side by side. The extension host runs where the workspace is, so in this repository's dev container spacenavd
is the host's, bound in by `.devcontainer/host-sockets-init.sh`. Every 3D pane attaches to the panel's one
`spaceMouse` as a `Navigable` and drives it from its own render loop, and only the pane on screen moves; a new
3D pane that does not attach is one the device does nothing in. See "A SpaceMouse" in
[docs/partcad-viewer.md](../../../ide/vscode/docs/partcad-viewer.md).

Geometry reaches the viewer already tessellated: `partcad` renders to binary glTF in a sandbox and sends it
as it is, so the extension never needs a CAD library. It used to hand live OCP objects to the third-party
`OCP CAD Viewer` extension, which is why that dependency is gone.
