# Fastened joints (screws, bolts, nails) in MuJoCo, MJX, MuJoCo Warp and MuJoCo Playground

Scope and version note: this covers the state as of December 2026. The newest releases are MuJoCo **4.0.0 (6 November 2026)**, **4.0.1 (11 November 2026)** and **4.1.0 (1 December 2026)**. The `main` branch also documents an "Upcoming Version (not yet released)" — [changelog](https://mujoco.readthedocs.io/en/latest/changelog.html). The MuJoCo 4 announcement says: "Since `3.5`, the middle version number simply marks breaking changes" — [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773). Most findings below come from the documentation sources on `main` (the `doc/*.rst` files behind mujoco.readthedocs.io/en/latest), from the C headers and from the engine source. Where a feature is listed only under "Upcoming", that is flagged.

---

## 1. Rigid connections: same kinematic tree vs `<equality><weld>` / `<equality><connect>`

### Takeaway
A fastened joint whose two parts never separate is best modelled by putting the child body inside the parent body with **no joint** element. That is exact, faster and adds no constraint rows. `<equality><weld>` (6 rows) and `<equality><connect>` (3 rows, a ball joint) join bodies in separate trees, or close loops. They are always *soft* constraints, and they can be switched on and off at runtime. That makes them the tool for fasteners that must be added, removed or broken.

### Cited Findings
- **Rigid weld by tree structure:** "two bodies can also be welded together rigidly, by defining one body as a child of the other body, without any joint elements in the child body" — [XML reference: weld](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld).
- **Performance of the tree weld:** "if one body is a child of the other body, a faster and more accurate way to implement the weld constraint is to simply remove all joints defined in the child body" — [Computation: Equality](https://mujoco.readthedocs.io/en/latest/computation/index.html#coequality).
- **Joints as constraints are discouraged except for softness:** loop joints built from equality constraints are "not recommended -- because it leads to both slower and less accurate simulation, effectively turning MuJoCo into a gaming engine. The only reason to represent joints with equality constraints would be to model soft joints" — [Computation: Equality](https://mujoco.readthedocs.io/en/latest/computation/index.html#coequality).
- **Tree-welded parts do not collide:** "parent and child bodies don't collide, so there is usually no problem" with parts fitting together (yuvaltassa, 2021) — [Issue #61](https://github.com/google-deepmind/mujoco/issues/61).
- **Mocap bodies (MuJoCo 3.12.0, Aug 2026):** "Mocap bodies and their dof-less descendants are now the root of their own weld group: `mjModel.body_weldid` of a mocap body equals its own id rather than 0." Their children also now get standard parent-child collision filtering — [changelog 3.12.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Equality types:** `mjtEq` defines `mjEQ_CONNECT`, `mjEQ_WELD`, `mjEQ_JOINT`, `mjEQ_TENDON`, `mjEQ_FLEX` and `mjEQ_FLEXSTRAIN`. `mjEQ_FLEXVERT` and `mjEQ_DISTANCE` are marked "unsupported, will cause an error if used" — [mjtype.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjtype.h).
- **`connect` semantics:** "connects two bodies at a point. The constraint effectively defines a ball joint outside the kinematic tree." There are two ways to specify it:
  - `body1` plus `anchor` (and optionally `body2`), assumed satisfied at `qpos0`.
  - `site1` plus `site2`, which "will be pulled together by the constraint, regardless of their position in the default configuration."
  — [XML reference: connect](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-connect).
- **`connect` anchor and `body2`:** `anchor` is "Coordinates of the 3D anchor point where the two bodies are connected, in the local coordinate frame of body1"; the compiler computes body2's anchor from `qpos0`. If `body2` is omitted, the second body is the world — [XML reference: connect](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-connect).
- **Hinge and weld from connects:** "two connect constraints for the same pair of bodies can be used to model a hinge joint outside the kinematic tree." Three or more non-collinear connects are "mathematically equivalent to a weld constraint but less efficient" — [Computation: Equality](https://mujoco.readthedocs.io/en/latest/computation/index.html#coequality).
- **`weld` semantics:** a weld "attaches two bodies to each other, removing all relative degrees of freedom between them (softly of course, like all other constraints in MuJoCo). The two bodies are not required to be close to each other" — [XML reference: weld](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld).
- **Weld specification forms:**
  - Body form: `body1`, plus optional `anchor`, `relpose`, `body2`.
  - Site form: `site1` + `site2`. "the frames of the two sites will be aligned by the constraint, regardless of their position in the default configuration."
  - Example model: [equality_site.xml](https://github.com/google-deepmind/mujoco/blob/main/test/engine/testdata/equality_site.xml).
  — [XML reference: weld](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld).
- **`relpose`:**
  - Type and default: `real(7)`, default `"0 1 0 0 0 0 0"`, giving 3D position then quaternion.
  - Meaning: "The position part ... gives the anchor coordinates in the local frame of body1, and the quaternion part ... gives the relative orientation of body2 relative to body1."
  - Default case: if the quaternion is all zeros (the default), "this attribute is ignored and the relative pose is the one corresponding to the model reference pose in qpos0, which `mj_setConst` recomputes; `mjModel.eq_data[11]` marks such welds."
  — [XML reference: weld relpose](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld-relpose).
- **Weld `anchor`:** default `"0 0 0"`, "Coordinates of the weld point relative to body2. If relpose is not specified, the meaning of this parameter is the same as for connect constraints, except that is relative to body2" — [XML reference: weld anchor](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld-anchor).
- **`torquescale`:**
  - Default 1. It "scales the angular residual (angular constraint violation). Notionally in units of torque/force=length."
  - "Setting this value to 0 makes the weld behave like a connect constraint."
  - "Imagining that the weld is implemented by a flat patch of glue sticking the two bodies together, torquescale can be interpreted as the diameter of this glue patch."
  — [XML reference: torquescale](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld-torquescale).
- **When `torquescale` and `anchor` appeared:** they were added to weld in **MuJoCo 2.2.2 (7 Sep 2022)**. `torquescale` "sets the torque-to-force ratio exerted by the constraint, `anchor` sets the point at which the weld wrench is applied." A `torquescale` bug was fixed in 3.0.1 — [changelog](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Weld residual:** 6D. The position part is identical to connect. The orientation part is `sin(θ/2)(x,y,z)`. "when the angle approaches 180 deg the constraint becomes weak" — [Computation: Equality](https://mujoco.readthedocs.io/en/latest/computation/index.html#coequality).
- **Site-based welds and connects:** added in **MuJoCo 3.2.3 (Sep 2024)**. "changing the site positions (`mjModel.site_pos`) and orientations (`mjModel.site_quat`) at runtime will correctly modify the constraint definition" — [changelog 3.2.3](https://mujoco.readthedocs.io/en/latest/changelog.html).
  - Bugs in their `eq_obj1id`/`eq_obj2id` handling were fixed later — [changelog, issue #2179 fix](https://mujoco.readthedocs.io/en/latest/changelog.html).
  - In the site form, `mjModel.eq_data` "has no effect ... with the exception of torquescale" — [XML reference: weld site1](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld-site1).
- **`eq_data` layout for a weld (engine source):**
  - `eq_data[10]` is `torquescale`; `eq_data[6:10]` is the `relpose` quaternion — [engine_core_constraint.c](https://github.com/google-deepmind/mujoco/blob/main/src/engine/engine_core_constraint.c).
  - "connect anchor is eq_data[0..2]; weld anchor is eq_data[3..5]" — [engine_core_smooth.c](https://github.com/google-deepmind/mujoco/blob/main/src/engine/engine_core_smooth.c).
  - `mjNEQDATA` is 12 — [mjmodel.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjmodel.h).
- **Breaking ABI change in 3.17.0 (22 Oct 2026):** for body-based welds without `relpose`, the qpos0 relative pose "is now recomputed by `mj_setConst` when the model is modified after compilation". `mjNEQDATA` went from 11 to 12. "Zero `eq_data[11]` before calling `mj_setConst` to set the relative pose of such a weld directly" — [changelog 3.17.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Coriolis term (3.7.0, Apr 2026):** the centripetal/Coriolis term `J̇v` was added to the solver bias for connect and weld constraints, which "significantly improves the stability of constrained mechanisms like four-bar linkages" — [changelog 3.7.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Welding to the world:** if `body2` is omitted it is the world body. "Welding a body to the world and changing the corresponding component of mjData.eq_active at runtime can be used to fix the body temporarily" — [XML reference: weld body2](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-weld-body2).
- **MJX and MuJoCo Warp support:** both support equality types `CONNECT`, `WELD`, `JOINT` and `TENDON` (MJX-Warp: "All"; MJX-JAX: those four) — [MJX feature parity](https://mujoco.readthedocs.io/en/latest/mjx.html#mjxfeatureparity).

### Inferences
- For a permanently bolted assembly in a PartCAD → MuJoCo export, the natural mapping is: each rigid sub-assembly becomes one body tree with jointless children, or even one body with several geoms. Inertia stays exact and no constraint rows are added.
- Use a `weld` only when the fastener must be removable or breakable, must carry measurable compliance, or joins two separately articulated trees.
- A *single* bolt that allows rotation about its axis (a pivot bolt) maps to a `hinge` in the tree. Outside the tree it maps to two `connect`s on the axis.
- Because `torquescale` has units of length, a weld's angular-vs-linear stiffness ratio can be tied to a physical joint dimension, such as the bolt-pattern or flange diameter. This follows from the documented "glue patch diameter" reading.

### Gaps
- The docs give no guidance on picking `torquescale` from bolt-pattern geometry beyond the glue-patch analogy.

---

## 2. Soft constraints: `solref` / `solimp`, mapping physical stiffness, and alternatives

### Takeaway
Every MuJoCo constraint — equality, joint limit or contact — is softened by `solref` (a reference spring-damper) and `solimp` (an impedance in (0,1)). The direct format `solref="-stiffness -damping"` gives explicit control. But that "stiffness" acts in *constraint-space acceleration* and is normalised by an approximate effective inertia. It is therefore not a physical N/m or N·m/rad, and the realised compliance depends on the mass and configuration of what it connects. For a physically meaningful bolted-joint stiffness, the documented physical springs are better. These are joint `stiffness`/`damping`/`springref` (now polynomial, and elasto-plastic via `springyield` since 4.0.0), tendon `stiffness`, and flex elasticity.

### Cited Findings
- **Where `solref`/`solimp` are set:** they "are available in all MJCF elements involving constraints." They can be set per constraint, per defaults class, or left to internal defaults. `<option>` has an override mechanism for contacts — [Modeling: Solver parameters](https://mujoco.readthedocs.io/en/latest/modeling.html#csolver).
- **The soft constraint model:** constraint-space dynamics are approximately `a1 + d·(b·v + k·r) = (1 − d)·a0`. Here `d` is impedance, `k` and `b` are the stiffness and damping of the "virtual spring used to define the reference acceleration `aref = −b v − k r`", `r` is the residual and `a0` the unconstrained acceleration — [Modeling: Solver parameters](https://mujoco.readthedocs.io/en/latest/modeling.html#csolver).
- **`solimp`:**
  - Format: `real(5)`, default `"0.9 0.95 0.001 0.5 2"`, meaning (`d0`, `dwidth`, `width`, `midpoint`, `power`).
  - Range: `d` is clamped to [0.0001, 0.9999].
  - Use: position-dependent impedance can "define equality constraints that become stronger with larger violation (so as to approximate backlash, for example)."
  — [Modeling: Impedance](https://mujoco.readthedocs.io/en/latest/modeling.html#csolverimpedance).
- **`solref`, positive format:** default `"0.02 1"` = (timeconst, dampratio). `b = 2/(dwidth·timeconst)` and `k = d(r)/(dwidth²·timeconst²·dampratio²)`. Timeconst "should be at least two times larger than the simulation time step ... This is enforced internally, unless the refsafe attribute of flag is set to false" — [Modeling: Reference](https://mujoco.readthedocs.io/en/latest/modeling.html#csolverreference).
- **`solref`, direct format:** negative numbers mean (−stiffness, −damping), with `b = damping/dwidth` and `k = stiffness·d(r)/dwidth²`. At constant impedance the rest violation is `r = a0(1 − d)/stiffness`. It "is the recommended format for system identification." Also: "A dampratio of 1 in the positive-value format is equivalent to damping = 2√stiffness in the direct format" — [Modeling: Reference](https://mujoco.readthedocs.io/en/latest/modeling.html#csolverreference).
- **Scaling by approximate inertia:**
  - The regulariser is `R_ii = (1 − d_i)/d_i · Â_ii`, where `Â` is a diagonal approximation of `A = J M⁻¹ Jᵀ` "constructed using the 'end-effector' inertias of all bodies, joints and tendons when the model is in the initial configuration `mjModel.qpos0`."
  - Its errors: "(i) it is frozen at qpos0 ... (ii) it averages the directional inverse inertia into a scalar ... (iii) it treats the contributions of different bodies as independent."
  - The `diagexact` flag computes the exact diagonal at the current configuration (added in **3.9.0, May 2026**).
  — [Computation: Parameters](https://mujoco.readthedocs.io/en/latest/computation/index.html#soparameters); [changelog 3.9.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Softness is a modelling choice, not a defect:** "This model is inherently soft, in the sense that pushing harder against a constraint will always result in larger acceleration ... once we allow soft constraints, we are effectively creating a new type of dynamics -- namely deformation dynamics" — [Overview: Softness and slip](https://mujoco.readthedocs.io/en/latest/overview.html#soft).
- **Friction constraints have no position term:** friction loss constraints (joints and tendons) and the friction dimensions of elliptic cones have `r ≡ 0`, so "the stiffness k is always 0." They are first-order, which means "a persistent tangential load can produce a nonzero steady slip velocity." The fixes are elliptic cones with higher `impratio`, or `noslip_iterations` — [Modeling: Friction](https://mujoco.readthedocs.io/en/latest/modeling.html#csolverfriction); [Modeling: slow slippage](https://mujoco.readthedocs.io/en/latest/modeling.html#cslowslippage).
- **Gradual slip under gravity:** "gradual contact slip cannot be avoided. Similarly, frictional joints will gradually yield under gravity." Recommended: Newton solver, elliptic cones and a large `impratio`; or the NoSlip post-processor, after which "MuJoCo is no longer solving the convex optimization problem it was designed to solve" — [Overview: Softness and slip](https://mujoco.readthedocs.io/en/latest/overview.html#soft).
- **Joint `stiffness`:**
  - `real(3)` "a, b, c". "A positive a produces the standard restorative linear spring force f = −a x, where x is the joint displacement from equilibrium given by springref." b and c add `−(a x + b x² + c x³)`.
  - Polynomial stiffness and damping profiles (`jnt_stiffnesspoly` etc.) arrived in **3.7.0 (Apr 2026)**.
  — [XML reference: joint stiffness](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-joint-stiffness); [changelog 3.7.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Joint `springref` and `damping`:** `springref` is the spring's equilibrium position, stored in `mjModel.qpos_spring`. Joint `damping` is `f = −a v` (polynomial optional). "our Euler integrator handles damping implicitly" — [XML reference: springref](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-joint-springref); [XML reference: damping](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-joint-damping).
- **Joint `springyield` (new in 4.0.0, Nov 2026):**
  - "Elastic yield threshold for the joint spring. Available on slide, hinge, and ball joints (not supported on free joints)."
  - When positive, the spring reference lives in `mjData.plastic` "and shifts permanently whenever the spring displacement exceeds springyield (ideal elasto-plasticity)."
  - Example: [model/plastic/wire.xml](https://github.com/google-deepmind/mujoco/blob/main/model/plastic/wire.xml) uses `stiffness="35" damping="1.0" springyield="0.5"` on hinges.
  — [XML reference: springyield](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-joint-springyield); [changelog 4.0.0](https://mujoco.readthedocs.io/en/latest/changelog.html); [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773).
- **Tendon springs:** tendon `stiffness` gives `f = −a x` along the tendon, measured from `springlength`. Two `springlength` values define a dead-band — [XML reference: tendon stiffness](https://mujoco.readthedocs.io/en/latest/XMLreference.html#tendon-spatial-stiffness).
  - Tendon springs also take `springyield` since 4.0.0 — [changelog 4.0.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Joint `frictionloss`:** "Friction loss due to dry friction" — [XML reference: frictionloss](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-joint-frictionloss).
- **Joint `armature`:** extra inertia; with a geared `joint` equality, the reflected inertia equals the gear ratio squared times the rotor inertia — [XML reference: armature](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-joint-armature).
- **Deformables:**
  - The elasticity plugins (`cable`, `shell`) were the 3.0 migration path for removed composite types — [changelog 3.0.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
  - In MuJoCo 4, "`dim="1"` flexes provide bending and twist, replacing `<composite>` and the cable plugin." Shells and solids get von Mises plasticity — [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773).
  - `equality/flex` and `equality/flexstrain` constrain flex edges or strain — [XML reference: equality flex](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-flex).
- **Community experience with weld softness:**
  - A user needed `solimp=[0.9, 0.99, 1e-6, 0.9, 6]`, `solref=[0.0001, 1e6]` (direct-style values) to stabilise a runtime docking weld, and still found it "too soft" — [Discussion #2323](https://github.com/google-deepmind/mujoco/discussions/2323).
  - Another user's rule of thumb: "the equality solref should be at least 2 times the timestep" — [Discussion #1963](https://github.com/google-deepmind/mujoco/discussions/1963).

### Inferences
- **Mapping a physical stiffness `K` to `solref` (derived, not documented as a recipe).** `aref = −b v − k r` is an acceleration, so the direct "stiffness" has units of 1/s² per unit residual. The documented "critical damping = 2√stiffness", with no mass term, confirms it is normalised by mass.
  - With constant impedance `d` and an exact `Â`, the documented rest violation `r = a0(1 − d)/stiffness`, together with `a0 = F/m_eff` (where `m_eff = 1/A_ii` is the effective mass seen by that constraint row), gives `K_phys ≈ m_eff · stiffness / (1 − d)`.
  - So `solref = (−K(1 − d)/m_eff, −B(1 − d)/m_eff)` approximately. In timeconst form: `K_phys ≈ m_eff / ((1 − d)·timeconst²·dampratio²)`.
  - Because `m_eff` differs per row (translation vs rotation, and with configuration), one `solref` cannot reproduce an anisotropic bolted-joint stiffness matrix. Only translation-vs-rotation is adjustable, through `torquescale`. The approximation errors in `Â` (frozen at qpos0 unless `diagexact`) carry straight into this mapping.
- **A physically parameterised compliant fastener ("bushing")** is better built inside the kinematic tree. Give the child body slide and hinge joints, or slide plus ball, with `stiffness`/`damping` (N/m, N·m/rad, or polynomial), `springref` and optionally `springyield`. Joint stiffness is a true passive force in SI units, independent of the mass-normalised solver regularisation.
- **Bolt preload** could be approximated with a spatial tendon between head and nut sites. Its `stiffness` would be the bolt's axial stiffness, and a `springlength` shorter than the assembled length would generate the clamp force. Clamped-joint friction would still show the documented slow slip unless `noslip` or a high `impratio` is used.

### Gaps
- There is no official documentation or example that maps engineering joint stiffness (for example a VDI 2230 bolt/clamp stiffness) to `solref`. The formula above is my derivation from the documented equations.
- No source verifies whether free joints honour `stiffness`.

---

## 3. Breaking connections: `eq_active`, force-based breaking, adhesion

### Takeaway
MuJoCo has no built-in breakable joint, break force or fracture criterion for rigid bodies. The supported mechanism is to toggle `mjData.eq_active[i]` at runtime. It was introduced in MuJoCo 3.0.0, when `mjModel.eq_active` was renamed `eq_active0` and became the initial value. A breakable fastener is therefore user code: read the weld's constraint force (efc rows or `cfrc_int`), compare it to a threshold, and set `eq_active` to 0. No official or community worked example of a breakable weld was found. Two contact-level alternatives exist for "stickiness that can be pulled off":
- the **adhesion actuator** (since 2.2.2), a controllable force injected at contacts;
- **passive `geom/adhesion`** (since 3.11.0), a per-contact tensile strength that breaks once exceeded.

### Cited Findings
- **The `active` attribute:** default `"true"`. "The field `mjModel.eq_active0` corresponds to this value, and is used to initialize `mjData.eq_active`, which is user-settable at runtime" — [XML reference: connect active](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-connect-active).
- **When it changed (3.0.0, 18 Oct 2023):** "Added `mjData.eq_active` user input variable, for enabling/disabling the state of equality constraints. Renamed `mjModel.eq_active` to `mjModel.eq_active0`, which now has the semantic of 'initial value of `mjData.eq_active`'." Migration: "Replace uses of `mjModel.eq_active` with `mjData.eq_active`" — [changelog 3.0.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Header declarations:**
  - `mjtBool* eq_active; // enable/disable constraints (neq x 1)` in mjData — [mjdata.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjdata.h).
  - `mjtBool* eq_active0; // initial enable/disable constraint state` in mjModel — [mjmodel.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjmodel.h).
- **Inactive equalities produce no rows:** the engine skips them when building constraints (`if (!d->eq_active[i]) ...`) — [engine_core_constraint.c](https://github.com/google-deepmind/mujoco/blob/main/src/engine/engine_core_constraint.c).
- **Origin of the feature:** it came from a request to treat `eq_active`/`eq_data` as runtime inputs, because "using equality constraints to simulate simplified grasping is very handy" (rope manipulation).
  - emotodorov rejected a float "weakening" value: the solver computes constraint forces, so scaling them afterwards is unsound.
  - He noted that soft-body tearing would need a similar enable flag.
  - Resolved by commit ee78b8f (Oct 2023).
  — [Issue/Discussion #876](https://github.com/google-deepmind/mujoco/issues/876).
- **Recommended pattern for runtime welds:** "declaring the weld in the XML, disabling it, and toggling it through `eq_active`." MjSpec-added welds may not compute the q0-satisfying offset, so `eq_data` might need to be set by hand. The accepted answer: use overlapping sites, or better, bodies with the relative pose set in `eq_data` — [Discussion #2323](https://github.com/google-deepmind/mujoco/discussions/2323).
- **Industrial example (PickNik MoveIt Pro tool changing):**
  - Welds are declared `active="false"` with `torquescale="5"`.
  - A controller enables a weld only when the bodies are in collision, "at their current relative pose", without snapping flush; disabling releases the tool.
  — [PickNik docs](https://docs.picknik.ai/how_to/robotics_applications/tool_changing/).
- **Python API:** named access, e.g. `m.equality('name').id` / `d.equality('name')`, replaces `mj_name2id` — [Python bindings: named access](https://mujoco.readthedocs.io/en/latest/python.html#pynamed).
- **MJX and MuJoCo Warp:**
  - `mjx.Data` has `eq_active` ("enable/disable equality constraints"), used when building constraint rows — [mjx types.py](https://github.com/google-deepmind/mujoco/blob/main/mjx/mujoco/mjx/_src/types.py); [mjx constraint.py](https://github.com/google-deepmind/mujoco/blob/main/mjx/mujoco/mjx/_src/constraint.py).
  - MuJoCo Warp's `Data.eq_active` has shape `(nworld, neq)` and `Model.eq_solref`/`eq_data` are per-world batchable (`"*"` leading dimension). Each parallel world can break its own fasteners and randomise their stiffness — [mujoco_warp types.py](https://github.com/google-deepmind/mujoco_warp/blob/main/mujoco_warp/_src/types.py).
- **Adhesion actuator (2.2.2, Sep 2022):**
  - It "injects forces at contacts in the normal direction ... adhesive forces are injected into all contacts involving geoms which belong to this body. The force is divided equally between multiple contacts."
  - Without `gap` it "requires active contacts and cannot apply a force at a distance". A positive geom `gap` allows "suction at a distance".
  - `ctrlrange` is required and nonnegative; `gain` is in force units.
  - Example: [model/adhesion](https://github.com/google-deepmind/mujoco/tree/main/model/adhesion), whose `active_adhesion.xml` uses a 1 cm `gap` class.
  — [XML reference: adhesion actuator](https://mujoco.readthedocs.io/en/latest/XMLreference.html#actuator-adhesion); [changelog 2.2.2](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Passive `geom/adhesion` (3.11.0, Jul 2026):**
  - Units: "in units of force ... each contact can pull with up to adhesion before breaking, and the friction budget becomes μ(f_N + adhesion). Contacts resist sliding even under zero normal force."
  - It is "per contact: a box face resting on a plane generates four contact points and therefore four times the pull-off force."
  - `mj_contactForce` reports a net normal force that can be negative under tension.
  - There is also `pair/adhesion`.
  — [XML reference: geom adhesion](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-geom-adhesion); [changelog 3.11.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **`gap` semantics redesigned (3.9.0, May 2026):** `margin` is now geometric inflation, and `gap` is an extra detection band whose contacts are "inactive" (`efc_address = −1`). Models with `gap > 0` need migrating — [changelog 3.9.0](https://mujoco.readthedocs.io/en/latest/changelog.html); [XML reference: gap](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-geom-gap).
- **No fracture in MuJoCo 4:** the announcement says nothing about breakable joints or fracture; plasticity is the closest feature — [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773).

### Inferences
- **A breakable-bolt loop:**
  1. After `mj_step`/`mj_forward`, find the weld's six rows: `efc_type == mjCNSTR_EQUALITY` and `efc_id == eq_id`.
  2. Split them into axial/shear force and bending/torsion moment, converting the angular rows (see §5).
  3. Compare against a failure envelope, possibly filtered over several steps, since soft-constraint forces are noisy at impact.
  4. Set `d.eq_active[eq_id] = 0`.

  In MJX/Warp the same logic can be vectorised with `jnp.where` or a Warp kernel over `(nworld, neq)`.
- **Re-attaching** (for example re-inserting a screw) needs the weld's `relpose`/`eq_data[3:10]` updated to the current relative pose before re-enabling it. Otherwise the bodies snap back to the qpos0 relation. That is what PickNik's "current relative pose" behaviour implies.
- **Gradual loosening** (rather than sudden breaking) can be emulated with a jointed bushing using `springyield`, which gives permanent set, or by ramping `eq_solref` towards softer values at runtime. Neither has an official example for fasteners.
- **`geom/adhesion`** gives a cheap "pull-off strength" for snap-fits, glued joints or press-fits, but its strength scales with the number of contact points, which is mesh-dependent.

### Gaps
- No official MuJoCo, MJX, Warp or Playground example of a breakable weld or a force-thresholded `eq_active` was found, nor a community library implementing one.
- No documented behaviour (impulse or transient) was found for toggling `eq_active` while the constraint carries large force.

---

## 4. Screw (helical) motion

### Takeaway
MuJoCo has no screw or helical joint type. The documented way is a `hinge` and a `slide` on the same axis, coupled by `<equality><joint polycoef="0 p/(2π) 0 0 0">`. The docs state that joint coupling "is useful for modeling helical joints". A fixed tendon plus a tendon equality is an equivalent alternative. Because the coupling is a soft equality constraint, the helix is only approximately enforced. Load-dependent violation is governed by `solref`/`solimp`, and a known interaction with joint `frictionloss` plus `noslip` breaks the coupling outright.

### Cited Findings
- **Joint types:** joints are free, ball, slide and hinge — [MJX feature parity](https://mujoco.readthedocs.io/en/latest/mjx.html#mjxfeatureparity) (Joint row: `FREE, BALL, SLIDE, HINGE`).
- **`equality/joint`:**
  - "constrains the position or angle of one joint to be a quartic polynomial of another joint. Only scalar joint types (slide and hinge) can be used."
  - `polycoef` default `"0 1 0 0 0"`: `y − y0 = a0 + a1(x − x0) + … + a4(x − x0)⁴`, where `y` is `joint1`, `x` is `joint2` and the reference values come from the initial configuration.
  - Omitting `joint2` fixes `joint1`.
  — [XML reference: equality/joint](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-joint).
- **Helical joints, explicitly:** "Coupling of two joints is useful for modeling helical joints, or other forms of mechanical coupling." Also: "Locking a joint is better achieved by removing the joint, however it can be useful in special cases such as modeling backlash (via a soft equality constraint)" — [Computation: Equality](https://mujoco.readthedocs.io/en/latest/computation/index.html#coequality).
- **`equality/tendon`:** constrains a tendon's length to a quartic of another tendon's length; omitting `tendon2` fixes the tendon length to a constant. Tendon equalities were added to MJX in 3.2.1 — [XML reference: equality/tendon](https://mujoco.readthedocs.io/en/latest/XMLreference.html#equality-tendon); [changelog 3.2.1](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Header comments:** `mjEQ_JOINT` / `mjEQ_TENDON` are described as "couple the values of two scalar joints with cubic" — the header still says "cubic" though the XML docs say quartic — [mjtype.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjtype.h).
- **Known failure mode (hinge+slide helical mimic, Feb 2025):**
  - Adding `frictionloss` to the slide made it lag (small friction) or stall while the hinge spun (large friction).
  - Maintainer: "You have two forces fighting each other, one is going to win ... Equality constraints, like all constraints in MuJoCo, are soft."
  - The reporter traced the hard break to `noslip` zeroing `qfrc_constraint` on the friction DOF only. Maintainer: the problem "is basically due to how `noslip` is implemented ... I currently don't see a way to avoid it."
  - Workarounds: a harder equality `solref` (impractically small timestep), a large `armature`, or replacing `frictionloss` with a constant force.
  — [Issue #2430](https://github.com/google-deepmind/mujoco/issues/2430).
- **Equality-joint solver support:** MJX added joint equality constraints in 3.0.1. Both MJX implementations support `JOINT` and `TENDON` equalities today — [changelog 3.0.1](https://mujoco.readthedocs.io/en/latest/changelog.html); [MJX feature parity](https://mujoco.readthedocs.io/en/latest/mjx.html#mjxfeatureparity).
- **Other engines for comparison:** helical joints are native in Ansys Motion's "Screw Joint", which couples translation to rotation by a pitch ([Ansys help](https://ansyshelp.ansys.com/public/Views/Secured/corp/v251/en/motion_pre/Screw_Joint.html)), and in nphysics' `HelicalJoint` ([docs.rs](https://docs.rs/crate/nphysics2d/latest/source/src/joint/helical_joint.rs)). This is only to underline that MuJoCo lacks one.

### Inferences
- **Recipe:** a nut body carries `<joint name="turn" type="hinge" axis="0 0 1"/>` and `<joint name="adv" type="slide" axis="0 0 1"/>`, plus `<equality><joint joint1="adv" joint2="turn" polycoef="0 P/(2π) 0 0 0"/>`. Here P is the lead in metres (negative for left-hand threads). `polycoef` acts on internal joint values, which are radians regardless of `compiler angle="degree"`. That is my reading of "joint values"; it is not stated explicitly.
- **Tendon alternative:** `<tendon><fixed><joint joint="adv" coef="1"/><joint joint="turn" coef="-P/(2π)"/></fixed>` plus `<equality><tendon tendon1="..."/>`, which holds the tendon length constant. It is equivalent, but the coupling also shows up as a tendon length that can be sensed (`tendonpos`).
- **Accuracy and stability:**
  - The helix error grows with axial load, roughly `(1 − d)·a0·timeconst²` per the rest-violation formula.
  - Tightening `solref` requires a smaller timestep (refsafe enforces timeconst ≥ 2·dt).
  - Thread friction (self-locking, preload-torque relation) is not modelled by the kinematic coupling. It needs `frictionloss`, which triggers the #2430 noslip problem if noslip is on, or an actuator or passive torque.
  - A torque-tension relation like T = K·D·F would have to be implemented in user code.
- **Exact helical motion** with no constraint softness is possible with a single hinge plus a scripted slide (a mocap or kinematic update), but that removes axial dynamics.

### Gaps
- No official MuJoCo example model of a helical joint built with `equality/joint` was found.
- No quantitative study of helix-tracking error vs `solref` was found.

---

## 5. Measuring the load carried by a connection

### Takeaway
There are three routes:
1. **Tree weld.** Mount a `force` and/or `torque` sensor on a site of the child body. These report the parent-child interaction wrench in the site frame, computed by `mj_rnePostConstraint` from `cfrc_int`.
2. **Equality weld or connect.** Read its rows in `mjData.efc_force`. The rows are found through `efc_type == mjCNSTR_EQUALITY` and `efc_id`. Equality rows come first; a weld has 6 rows (3 world-frame force rows, then 3 rotational rows that need conversion) and a connect has 3. `mj_rnePostConstraint` also folds those forces into `cfrc_ext`.
3. **Contact-based fasteners.** Use `mj_contactForce` per contact (a 6D wrench in the contact frame) or the `contact` sensor with `reduce="netforce"`.

The weld-torque path in `mj_rnePostConstraint` was wrong until **3.14.0 (Sep 2026)**.

### Cited Findings
- **`force` sensor:** a "3-axis force sensor. The sensor outputs three numbers, which are the interaction force between a child and a parent body, expressed in the site frame defining the sensor."
  - "the site is attached to the child body, and the force points from the child towards the parent."
  - It "takes into account all forces acting on the system, including contacts as well as external perturbations."
  - "Using this sensor often requires creating a dummy body welded to its parent (i.e., having no joint elements)."
  - Its presence "triggers a call to `mj_rnePostConstraint`."
  - The `torque` sensor is the same for torque.
  — [XML reference: force](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor-force); [XML reference: torque](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor-torque).
- **`cacc`, `cfrc_int`, `cfrc_ext`:** `mj_step` computes them, "corresponding to body accelerations and interaction forces ... even if no such sensors are defined in the model, these quantities themselves are 'features' that could be of interest to the user" — [XML reference: sensor](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor).
  - Header: `cfrc_int` is "com-based interaction force with parent (nbody x 6)"; `cfrc_ext` is "com-based external force on body (nbody x 6)" — [mjdata.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjdata.h).
- **Sensor frame and meaning (maintainer):** "It is not the torque applied by the actuator, but the total torque between the parent and the child." "The output of the sensor is in the frame of the site it's defined in, not the body." `cfrc_int` is not exactly world-frame (it is com-based) — [Issue #2533](https://github.com/google-deepmind/mujoco/issues/2533).
- **The weld-torque bug fix (3.14.0, 22 Sep 2026):** "Fixed the torque applied by weld constraints in `mj_rnePostConstraint`. The rotational constraint force was used directly as a world-frame torque, missing the scaling by `0.5 * torquescale` and the rotation into the world frame. Force and torque sensors on bodies held by a weld that carries torque were wrong (issue #2533)." The same release made `mj_rnePostConstraint` include spatial tendon forces (issue #832) — [changelog 3.14.0](https://mujoco.readthedocs.io/en/latest/changelog.html); [Issue #2533](https://github.com/google-deepmind/mujoco/issues/2533).
- **Historical MJX limitation:** older MJX docs said FORCE and TORQUE sensors were "not supported with connect or weld equality constraints" (quoted in May 2025) — [Issue #2533](https://github.com/google-deepmind/mujoco/issues/2533).
  - The current table lists `FORCE`, `TORQUE`, `FRAMELINACC`, `JOINTACTFRC` etc. as supported in MJX-JAX, with the note that "`rne_postconstraint` does not include tendon forces" — [MJX feature parity](https://mujoco.readthedocs.io/en/latest/mjx.html#mjxfeatureparity).
- **How `mj_rnePostConstraint` turns equality rows into wrenches (engine source):**
  - It loops over `i < d->ne` rows, asserting `efc_type[i] == mjCNSTR_EQUALITY`.
  - For connect and weld it copies `efc_force[i:i+3]` as a world-oriented force.
  - For a weld it converts the rotational rows into a torque. The comment reads: "the rotational rows are 0.5*torquescale * neg(q1)*(jac0-jac1)*q0*relpose ..., so the torque is the adjoint applied to the multiplier". In code: `quat = q1 * efc_force[i+3:i+6] * neg(q0*relpose)`, scaled by `eq_data[10]/2`.
  - It applies the wrench at each body's anchor, with opposite signs on body1 and body2, through `addExternal` into `cfrc_ext`.
  - It increments by 6 for a weld and 3 for a connect.
  — [engine_core_smooth.c](https://github.com/google-deepmind/mujoco/blob/main/src/engine/engine_core_smooth.c).
- **Row identification:**
  - `efc_type` is "constraint type (mjtConstraint)" and `efc_id` is "id of object of specified type".
  - `efc_force` is "constraint force in constraint space (nefc x 1)".
  - `ne` is the "number of equality constraints" rows.
  — [mjdata.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjdata.h).
  - `mjtConstraint` values: `mjCNSTR_EQUALITY = 0`, `FRICTION_DOF`, `FRICTION_TENDON`, `LIMIT_JOINT`, `LIMIT_TENDON`, `CONTACT_FRICTIONLESS`, `CONTACT_PYRAMIDAL`, `CONTACT_ELLIPTIC`, `FRICTION_CAPSTAN` — [mjtype.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjtype.h); [API types: mjtConstraint](https://mujoco.readthedocs.io/en/latest/APIreference/APItypes.html#mjtconstraint).
- **Generalised constraint force:** `qfrc_constraint` is the constraint force in joint space (nv). Total joint load also needs `qfrc_passive` and `qfrc_actuator` (Balint-H) — [mjdata.h](https://github.com/google-deepmind/mujoco/blob/main/include/mujoco/mjdata.h); [Discussion #1963](https://github.com/google-deepmind/mujoco/discussions/1963).
- **Contact force extraction:**
  - Contact `i`'s forces start at `d->efc_force + d->contact[i].efc_address`.
  - For pyramidal cones the components lie along pyramid edges, so use `mj_contactForce`, which returns "a 3D force followed by a 3D torque" in the contact frame `mjContact.frame`. That frame is stored transposed: normal = `frame[0:3]`.
  - The torque is zero for `condim` 1 or 3.
  — [Programming: Simulation (contacts)](https://mujoco.readthedocs.io/en/latest/programming/simulation.html).
- **`contact` sensor (3.3.5, Aug 2025):** matches contacts by `geom1/geom2/body1/body2/subtree1/subtree2/site`. `reduce="netforce"` "returns one new 'synthetic' contact, located at the force-weighted centroid of all matched contacts ... The frame of the contact is the global frame" — [XML reference: contact sensor](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor-contact); [changelog 3.3.5](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **Other sensors:**
  - `jointactuatorfrc`: "the generalized force contributed by all actuators to a single scalar joint (hinge or slider)."
  - `jointlimitfrc` / `tendonlimitfrc`: copied from `mjData.efc_force`.
  - `framelinacc`: "3D linear acceleration of the spatial frame of the object, in global coordinates", and it triggers `mj_rnePostConstraint`.
  — [XML reference: jointactuatorfrc](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor-jointactuatorfrc); [XML reference: jointlimitfrc](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor-jointlimitfrc); [XML reference: framelinacc](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor-framelinacc).
- **No sensor for equality-constraint force** in the sensor list: touch, accelerometer, …, force, torque, …, jointlimitfrc, tendonlimitfrc, …, contact, tactile, e_potential, e_kinetic, clock, user, plugin — [XML reference: sensors](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor).
- **MuJoCo Warp layout:** `Data.efc.force` has shape `(nworld, njmax)`; `cfrc_int`/`cfrc_ext` have shape `(nworld, nbody, 6)` — [mujoco_warp types.py](https://github.com/google-deepmind/mujoco_warp/blob/main/mujoco_warp/_src/types.py).
  - When the island solver is active and `Data.island_order` is `True`, "rows in `Data.efc` are grouped by island (with contacts last inside each island) rather than ordered globally by constraint type." `get_data_into` restores MuJoCo's ordering — [MuJoCo Warp: Differences from MuJoCo](https://mujoco.readthedocs.io/en/latest/mjwarp/index.html).
- **Third-party bindings:** a Rust binding (mujoco-rs) added an `equality_forces` helper that lists each active equality's rows with its id, noting that a weld's six rows give its load — [mujoco-rs PR #7](https://github.com/Peppy-bot/mujoco-rs/pull/7).

### Inferences
- **For a weld `w` (body form)**, in MuJoCo ≥ 3.14:
  - The rows are `i0..i0+6` with `efc_type == 0` and `efc_id == w`.
  - `F_world = efc_force[i0:i0+3]` is the force on body1 at its anchor (`eq_data[3:6]` in body1's frame); body2 gets `−F`.
  - The moment is `τ_world = (torquescale/2) · rotate(q1, efc_force[i0+3:i0+6])`, with the `neg(q0·relpose)` conjugation as in the source.
  - Projecting `F` and `τ` onto the bolt axis gives axial (tension) force, shear, torsion and bending moment.
  - Units: N and N·m in SI models. Frame: world, unlike the force/torque sensors, which are in the site frame.
- **For a tree weld**, add a site at the joint interface (the bolt's bearing face) on the child body and attach `force` + `torque` sensors. The wrench is about the site origin, in the site frame, pointing child→parent.
- **Units and sign:** forces are in model units (N if the model is SI). `efc_force` for equalities is a Lagrange multiplier in the residual's units. The translational rows are therefore forces, but the rotational rows are torque/(torquescale/2), which is why the conversion is needed.
- **Soft-constraint force noise:** at impact or on activation, soft-constraint forces may spike. A breaking criterion should probably low-pass filter or use a sustained-load window. This is not documented.

### Gaps
- No official helper function returns the wrench of a given equality constraint. Users must replicate the source logic or diff `cfrc_ext`.
- Whether MJX-JAX's and MuJoCo Warp's `rne_postconstraint` include the 3.14.0 weld-torque fix was not verified.

---

## 6. Contact-based fastening: threads and nails through collision

### Takeaway
MuJoCo collides meshes as convex hulls. A tapped hole or nut collides as a solid, so threads must be built either:
- **(a)** from many convex pieces, as the third-party generators `mjfit` and `quincaillerie` do (hundreds to about 1000 convex geoms per thread), or
- **(b)** with signed-distance-field (SDF) geoms, introduced in MuJoCo 3.0.0, whose first-party `mujoco.sdf.nut` / `mujoco.sdf.bolt` plugins and `model/plugin/sdf/nutbolt.xml` are the official nut-and-bolt demo.

SDFs are CPU MuJoCo and MuJoCo Warp only: unsupported in MJX-JAX, and in Warp the plugin must be rewritten as a Warp function. Convex-piece threads run on GPU: a MuJoCo Warp nut-threading benchmark merged in Oct 2026 runs 8,192 worlds. No Menagerie, Playground or robosuite task performs real threading or nailing. robosuite's NutAssembly places nuts over pegs, and Playground's closest task is peg insertion.

### Cited Findings
- **Convex hulls:** "collision detection is limited to *convex* geoms ... Meshes specified by the user can be non-convex, and are rendered as such. For collision purposes however they are replaced with their convex hulls ... computed by the qhull library." SDF plugins are "the notable exception" — [Computation: Collision](https://mujoco.readthedocs.io/en/latest/computation/index.html#cochecking).
  - Nearly coplanar hull faces (normals within 0.01 rad) are merged, so "the collision shape can be slightly smaller than the convex hull" — [XML reference: mesh](https://mujoco.readthedocs.io/en/latest/XMLreference.html#asset-mesh).
- **Convex decomposition:** "In order to model a non-convex object other than a height field, the user must decompose it into a union of convex geoms ... and attach them to the same body." The docs now point to "CoACD (for general approximate mesh decomposition) and mjfit (for exact convex assemblies such as pegs and holes, threads, and gears)." "all built-in collision functions can be replaced with custom callbacks" — [Computation: Convex decomposition](https://mujoco.readthedocs.io/en/latest/computation/index.html#coccd).
- **Issue #61 (Nov 2021 →):** a user noted a nut's convex hull makes a bolt impossible to insert. Later users reported the same with bolt preload ("can not get correct result"). The maintainer pointed to convex decomposition (Jul 2023) and to the new SDF collisions (Aug 2023). The thread ends without a documented working thread model — [Issue #61](https://github.com/google-deepmind/mujoco/issues/61).
- **SDF introduction (3.0.0, Oct 2023):** "Added new signed distance field (SDF) collision primitive. SDFs can take any shape and are not constrained to be convex." The MuJoCo 3 discussion advertised examples including "tori, gears, nuts and bolts" — [changelog 3.0.0](https://mujoco.readthedocs.io/en/latest/changelog.html); [Discussion #1101](https://github.com/google-deepmind/mujoco/discussions/1101).
  - 3.3.5 (Aug 2025) removed the SdfLib plugin: "SDFs are now supported natively in mjModel" — [changelog 3.3.5](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **The `sdf` geom type:** "defines a signed distance field ... In order to visualize the SDF, a custom mesh must be specified using the mesh/plugin attribute" — [XML reference: geom type](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-geom-type).
- **Writing an SDF plugin:** a plugin implements `sdf_distance`, `sdf_staticdistance`, `sdf_gradient` and `sdf_aabb`. "While exact SDFs ... are preferred, collisions are possible with approximate SDFs." Keep "‖∇f‖ ≈ 1 (and at most 1.5) near the surface" — [Extensions: sdf](https://mujoco.readthedocs.io/en/latest/programming/extension.html#exsdf).
- **First-party plugins:** `plugin/sdf/` provides Bolt ("a bolt with a hexagonal head", parameter `radius` [m], default 0.26), Nut (`radius`, default 0.26), Bowl, Gear and Torus. The README explains how to add your own — [plugin/sdf/README.md](https://github.com/google-deepmind/mujoco/blob/main/plugin/sdf/README.md).
- **Bolt plugin source:**
  - The distance is a shadertoy-derived thread: `screw = 12` (a hard-coded 12 turns per unit length) and a triangle-wave profile spun around the axis.
  - The gradient is a forward finite difference with `eps = 1e-8`.
  — [plugin/sdf/bolt.cc](https://github.com/google-deepmind/mujoco/blob/main/plugin/sdf/bolt.cc).
- **The official demo:** `model/plugin/sdf/nutbolt.xml` declares `mujoco.sdf.nut` (radius 0.26) and `mujoco.sdf.bolt` (radius 0.255). It sets:
  - `<option sdf_iterations="10" sdf_initpoints="20"/>`;
  - default geom `solref="0.01 1" solimp=".95 .99 .0001" friction="0.01"`;
  - a nut on a `free` joint with `damping="30"`;
  - a bolt welded to the world (`euler="180 0 0"`).
  — [nutbolt.xml](https://github.com/google-deepmind/mujoco/blob/main/model/plugin/sdf/nutbolt.xml).
- **SDF narrowphase evolution:**
  - 3.1.0 (Dec 2023) improved SDF convergence with a line search — [changelog 3.1.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
  - The *Upcoming* (post-4.1.0) changelog unifies SDF, Mesh-SDF and Flex-SDF narrowphase into "a two-phase surface-seeded algorithm in MuJoCo and MuJoCo Warp". `sdf_iterations` is now capped internally at 3, and `sdf_initpoints` is "now ignored; all SDF pairs cap at `mjMAXCONPAIR`" — [changelog, Upcoming](https://mujoco.readthedocs.io/en/latest/changelog.html); [XML reference: sdf_iterations](https://mujoco.readthedocs.io/en/latest/XMLreference.html#option-sdf-iterations).
  - So the shipped `nutbolt.xml` still sets the now-ignored `sdf_initpoints`.
- **Mesh SDFs:** a mesh can carry an SDF octree. "Static cylinders, ellipsoids and SDFs (both mesh octree SDFs and analytic plugin...)" are referenced in collision options. `mjsMesh.needsdf` requests a precomputed octree, as needed for example by the `tactile` sensor — [XML reference](https://mujoco.readthedocs.io/en/latest/XMLreference.html#sensor-tactile).
- **GPU support:**
  - MJX-JAX: "Geom unsupported: `SDF`." Convex mesh collisions should have about ≤200 vertices against primitives and fewer than 32 for convex-convex; `maxhullvert` ≤ 64 is recommended. "MJX-Warp also fully supports mesh collisions" — [MJX feature parity](https://mujoco.readthedocs.io/en/latest/mjx.html#mjxfeatureparity).
  - MuJoCo Warp: "SDF collisions support plugins." The example re-implements the `bowl` SDF as a `@wp.func`. Its overflow warnings note that the SDF pair pool is sized from `naconmax`, and `PLANE<>SDF` contact counts differ from MuJoCo — [MuJoCo Warp docs](https://mujoco.readthedocs.io/en/latest/mjwarp/index.html).
- **Speculative contacts (4.0.0, Oct–Nov 2026):** they prevent tunnelling of thin or fast geoms, but "Height fields, SDFs and flexes are not supported" (CPU only for now) — [Modeling: Preventing tunneling](https://mujoco.readthedocs.io/en/latest/modeling.html#ctunneling); [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773).
  - Collisions default to `nativeccd`/`multiccd` in MuJoCo 4 — [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773).
- **mjfit (third-party, 2026):** "builds each part from convex prisms whose union is the exact part". Bolt and nut are "swept from" ISO metric, trapezoidal, ACME, square, buttress and other tooth profiles, single or multi-start, left or right handed. Example: `mjfit thread --config m10` — [mjfit README](https://github.com/younghyopark/mjfit).
  - Wedge construction: "each short angular slice of one turn is a twisted prism, which is convex". The default is `segments_per_turn = 24`, and discretisation "can only add play, not interference". 48–96 segments without seam relief "became unstable at 20 µm clearance" — [mjfit threads.md](https://github.com/younghyopark/mjfit/blob/main/docs/threads.md).
  - Seam catching: "MuJoCo collides every pair of convex pieces separately," so teeth can "catch on [the] end face" of the next wedge. `seam_relief` of about 5 µm "suits MuJoCo's default contact softness" — [mjfit threads.md](https://github.com/younghyopark/mjfit/blob/main/docs/threads.md).
  - Friction: "For parts that should spin in freely, use friction 0.1 to 0.3 with condim=3." A thread self-locks once friction exceeds the tangent of its lead angle, "about 0.05 for an M10".
  - Measured with MuJoCo 3.8: advance as a fraction of ideal lead was 97–100% at μ = 0.1/condim 3, but only 14–15% at μ = 1.0/condim 4 with 20 µm clearance.
  - An M10 with 20 mm of thread is "about 500 meshes", compiled "in a few tens of milliseconds".
  — [mjfit threads.md](https://github.com/younghyopark/mjfit/blob/main/docs/threads.md).
  - It is associated with arXiv:2610.23849 ("Blind Precise Assembly"), and claims to be "an order of magnitude faster than MuJoCo's mesh SDF at equal or better accuracy" — but for pegs, not threads — [mjfit README](https://github.com/younghyopark/mjfit).
- **quincaillerie (third-party, MIT):** collision is "a core cylinder plus one convex piece per 10° of helix (≈ 800 per screw, 200 per nut)" with 0.05 mm radial clearance, so "a nut really screws on". A torque-driven nut "advances 1.5 mm per turn". "A thread is about 1000 convex pieces: exact enough to screw, heavy for large scenes". The simple collider means "nothing screws or jams" — [quincaillerie](https://github.com/drscaon/quincaillerie).
- **MuJoCo Warp nut-threading benchmark (PR #1841, merged 27 Oct 2026):**
  - The scene is a Franka threading one full turn.
  - Threads are mjfit convex geometry: `bolt_thread_0..316`, `nut_thread_0..173`, `nut_shell_0..37`, 614 geoms in total.
  - Settings: timestep 0.001 s, Newton, elliptic cone, `implicitfast`, dense matrices; `nworld 8192`, `nconmax 4096`, `njmax 4096`.
  - Result: "all worlds converged and no overflow at 204,794 world-steps/s on an RTX PRO 6000 Blackwell".
  — [mujoco_warp PR #1841](https://github.com/google-deepmind/mujoco_warp/pull/1841).
- **Contact parameters:**
  - `friction` is `real(3)` "1 0.005 0.0001" = sliding, torsional and rolling — [XML reference: geom friction](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-geom-friction).
  - `condim` combines by priority, otherwise the maximum is used — [Modeling: Contact parameters](https://mujoco.readthedocs.io/en/latest/modeling.html#ccontact).
  - `margin`/`gap` combine by sum — [Modeling: Contact parameters](https://mujoco.readthedocs.io/en/latest/modeling.html#ccontact).
  - Contact `solref`/`solimp` mix by `option/solmix`; per-geom `solmix` was removed in 4.1.0 — [XML reference: geom solref](https://mujoco.readthedocs.io/en/latest/XMLreference.html#body-geom-solref).
  - 3.1.4 made margin/gap with convex mesh collisions an error in MJX ("since they are not supported") — [changelog 3.1.4](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **robosuite NutAssembly:** the robot "must fit the square nut onto the square peg and the round nut onto the round peg" — placement, not threading. TwoArmPegInHole is the other insertion task — [robosuite environments](https://robosuite.ai/docs/modules/environments.html).
- **MuJoCo Playground:** the RSS-2025 MJX manipulation registry is AlohaHandOver, AlohaSinglePegInsertion, PandaPickCube(+Orientation, Cartesian), PandaOpenCabinet, PandaRobotiqPushCube, LeapCubeReorient, LeapCubeRotateZAxis and AeroCubeRotateZAxis. There is no screwing task — [Playground rss2025 registry](https://github.com/google-deepmind/mujoco_playground/blob/main/rss2025/mujoco_playground/_src/manipulation/__init__.py).
  - The repo was restructured around 1.0 (released with MuJoCo 4). It now lists SO101 pick-cube, pick-mesh and agentic tabletop tasks, again with no fastening task — [mujoco_playground](https://github.com/google-deepmind/mujoco_playground); [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773).
- **Nailing in MuJoCo (Varin, Grossman, Kuindersma, 2019):** the "nail" is "20 cm long and experiences static friction that can resist 20 N of force ... sufficiently high to require multi-impact hammering strategies." The arm is a KUKA IIWA 14, "All experiments were simulated in MuJoCo", and success is 80% average nail depth — [arXiv:1908.08659](https://arxiv.org/abs/1908.08659).
- **Context from other simulators:** NVIDIA's Factory (Isaac Gym/PhysX, 2022) simulated "1000 nut-and-bolt interactions" simultaneously. It notes that real nuts and bolts have finite thread clearances and so show 6-DOF rather than pure helical motion. It is the standard nut-and-bolt RL reference, but it is not MuJoCo — [Factory arXiv:2205.03532](https://arxiv.org/abs/2205.03532).

### Inferences
- **For PartCAD-style exported fasteners,** three tiers are available:
  - **(i)** kinematic: a hinge+slide `equality/joint` helix (§4), with an exact path but no thread contact;
  - **(ii)** convex-piece threads (mjfit or quincaillerie style, about 500–1000 geoms each), which run on CPU, MJX-Warp and MuJoCo Warp, and are the only GPU-proven route;
  - **(iii)** SDF threads (CPU and Warp; a custom plugin, or a mesh-SDF octree).
- The first-party nut/bolt SDF plugin is a **demo**. Its pitch is hard-coded (12 turns per unit length), only `radius` is configurable, and its thread is a triangle-wave approximation rather than an ISO profile. Real fasteners would need a custom SDF plugin, or a mesh-SDF.
- **Nail insertion** has no documented first-party model. The common approach — a slide joint with `frictionloss` (static friction) and possibly `damping` or a polynomial `stiffness` — matches the Varin et al. description at the level of "static friction that can resist 20 N". The exact MJCF they used is not published in the paper text.
- **Thread friction is per contact:** μ, `condim` (3 vs 4 adds torsional friction) and `solref`/`solimp` strongly change advance per turn and self-locking. mjfit's measurements show this sensitivity. Calibration against the torque–tension behaviour of real fasteners would be needed.

### Gaps
- No peer-reviewed paper was found that performs MuJoCo screwing or threading with SDFs. arXiv:2610.23849 (via mjfit) uses convex pieces; its contents were not read directly.
- No official guidance was found on SDF contact parameters for threads beyond the `nutbolt.xml` values.
- No Menagerie model of fasteners was found: the README contains no bolt, screw, nut or nail entries.

---

## 7. Relevant GitHub issues and discussions (google-deepmind/mujoco and related)

### Takeaway
The most relevant threads cover:
- weld torque in force/torque sensors and `mj_rnePostConstraint` (#2533, fixed 3.14.0);
- runtime enabling/disabling of equalities (#876 → `eq_active`, 3.0.0);
- a hinge+slide helical mimic broken by `frictionloss` + `noslip` (#2430, a known limitation);
- bolts in nuts versus convex hulls (#61 → SDF);
- runtime docking welds (#2323) and total joint load (#1963).

No issue or discussion about breakable welds was found.

### Cited Findings
- **#2533 "torque/force sensor bug in closed loop system with weld constraints"** (opened 26 Mar 2025, MuJoCo 3.3.0): the reporter's sensor readings disagreed with Simscape for a dual-arm loop closed by a weld. Closed 16 Sep 2026 after commit ac329bd, "Fix the torque of weld constraints in mj_rnePostConstraint." Maintainer: "Ok now actually fixed" — [Issue #2533](https://github.com/google-deepmind/mujoco/issues/2533).
- **#876 "Move some aspects of `eq` from Model to Data"** (May 2023): the request to make `eq_active`/`eq_data` runtime inputs for grasping. Fixed by ee78b8f, which became `mjData.eq_active` and `mjModel.eq_active0` in 3.0.0 — [Issue #876](https://github.com/google-deepmind/mujoco/issues/876); [changelog 3.0.0](https://mujoco.readthedocs.io/en/latest/changelog.html).
- **#2430 "Setting frictionloss breaks joint equality constraint"** (Feb 2025): hinge+slide helical coupling plus `frictionloss`. The `noslip` implementation is the cause, with no fix planned ("I currently don't see a way to avoid it") — [Issue #2430](https://github.com/google-deepmind/mujoco/issues/2430).
- **#61 "STL objects ... are convex hulls"** (Nov 2021, with comments into 2023): bolt-in-nut blocked by the convex hull. Answers: convex decomposition, then SDFs — [Issue #61](https://github.com/google-deepmind/mujoco/issues/61).
- **Discussion #2323** (Jan 2025): docking two robots with a weld added through MjSpec. Advice: define it in XML, disable it, toggle `eq_active`, and set `eq_data` by hand — [Discussion #2323](https://github.com/google-deepmind/mujoco/discussions/2323).
- **Discussion #1963** (Jul 2024): total joint force = `qfrc_constraint + qfrc_bias + qfrc_passive + qfrc_actuator`; equality softness tuning — [Discussion #1963](https://github.com/google-deepmind/mujoco/discussions/1963).
- **Discussion #1101 (MuJoCo 3) and #3773 (MuJoCo 4, 7 Nov 2026):** #1101 announced SDF nuts and bolts. #3773 announced speculative contacts (not yet for SDFs), `springyield` plasticity, `geom/adhesion` and `surfacevel` — [Discussion #1101](https://github.com/google-deepmind/mujoco/discussions/1101); [Discussion #3773](https://github.com/google-deepmind/mujoco/discussions/3773).
- **mujoco_warp PR #1841** (Oct 2026): the Franka nut-threading benchmark with mjfit convex threads — [PR #1841](https://github.com/google-deepmind/mujoco_warp/pull/1841).

### Inferences
- The absence of a breakable-weld issue suggests users implement it ad hoc. Before the 3.14.0 fix, though, any breaking criterion based on `force`/`torque` sensors or `cfrc_*` for bodies held by a torque-carrying weld would have used wrong torques. Reading `efc_force` directly was unaffected.

### Gaps
- GitHub search was done through web search, not through the GitHub API, which was unavailable in this session. Some relevant discussions, for example about screws, bolt preload or weld-force thresholds, may have been missed.
