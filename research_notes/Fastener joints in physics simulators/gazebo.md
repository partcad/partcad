# Fastened joints (screws, bolts, nails) in Gazebo: Gazebo Classic (gazebo11) and Gazebo Sim (Fortress to Jetty)

Scope notes for the report writer:
- **Gazebo Classic** (gazebo11, ODE/Bullet/Simbody/DART built in) reached end of life in January 2025. The Classic force/torque tutorial carries that warning itself ([Classic FT tutorial](https://classic.gazebosim.org/tutorials?tut=force_torque_sensor)). Everything marked "Classic" below is frozen.
- **Gazebo Sim** (formerly Ignition) loads physics engines as gz-physics plugins: `dartsim` (the default), `bullet-featherstone`, the legacy `bullet` (btRigidBody), and `tpe`.
  - Version anchors taken from the changelogs: gz-physics 6.0.0 (2022-09-21) introduced the `bullet-featherstone` plugin ([gz-physics Changelog](https://github.com/gazebosim/gz-physics/blob/main/Changelog.md)).
  - gz-physics 9.0.0 shipped 2025-09-24 and gz-sim 10.0.0 shipped 2025-09-30. These are the Jetty-generation releases. gz-sim 10.1.1 (2026-02-03) is the newest dated entry in the gz-sim changelog on `main` ([gz-sim Changelog](https://github.com/gazebosim/gz-sim/blob/main/Changelog.md)).
  - Mapping between releases and library versions is not re-verified in this session: Fortress = gz-sim 6 / gz-physics 5 / sdformat 12; Garden = 7/6/13; Harmonic = 8/7/14; Ionic = 9/8/15; Jetty = 10/9/16.
- Most findings were read straight from the **source code** on GitHub (`main` / `gazebo11` branches, fetched December 2026), not from secondary documentation.

## 1. Rigid connections: fixed joints, URDF fixed-joint lumping, and welding at runtime

### Takeaway
A bolted or nailed connection that is never meant to move is modelled as an SDF `<joint type="fixed">`, and every engine supports it. There is one catch for URDF models: on conversion to SDF, a fixed joint is *lumped*. Its child link is merged into the parent and the joint disappears, so no sensor, plugin or wrench query can address it. You keep the joint with `<gazebo reference="J"><preserveFixedJoint>true</preserveFixedJoint></gazebo>`, or for every joint with `ParserConfig::URDFPreserveFixedJoint`.

Runtime welding:
- **Classic:** `Model::CreateJoint` / `Joint::Attach` / `Joint::Detach`.
- **Gazebo Sim:** the `DetachableJoint` system, or the `components::DetachableJoint` component, which the Physics system turns into a gz-physics `AttachFixedJoint`.

### Cited Findings
**SDF fixed joint**
- SDFormat 1.12 defines the joint type `fixed` as "a joint with zero degrees of freedom that rigidly connects two links". A joint's pose is expressed by default in the child link frame — [sdformat sdf/1.12/joint.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/joint.sdf)
- SDFormat 1.10 allows a joint directly inside `<world>`, which can join two separate models at load time ([sdformat Migration.md, "1.9 to 1.10"](https://github.com/gazebosim/sdformat/blob/main/Migration.md)).
  - gz-sim added "Support world joints (joints inside `<world>` tags)" in Gazebo Sim 7.6.0 (2023-09-26) ([gz-sim Changelog](https://github.com/gazebosim/gz-sim/blob/main/Changelog.md)).
  - gz-physics added "dartsim: Add support for joints in worlds" in 6.4.0 (2023-05-22) ([gz-physics Changelog](https://github.com/gazebosim/gz-physics/blob/main/Changelog.md)).

**Fixed joints in Classic**
- ODE: `ODEFixedJoint` is a native `dJointCreateFixed` joint ([ODEFixedJoint.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/ode/ODEFixedJoint.cc)).
- Bullet has its own `BulletFixedJoint` ([BulletFixedJoint.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/bullet/BulletFixedJoint.cc)).

**Fixed joints in gz-physics `dartsim`**
- A fixed joint becomes a DART `WeldJoint` (`_child->moveTo<dart::dynamics::WeldJoint>(_parent)`) ([dartsim SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/SDFFeatures.cc)).
- **An unsupported joint type silently falls back to FIXED**, with the log message "Asked to construct a joint of sdf::JointType [...] but that is not supported yet. Creating a FIXED joint instead".
- When a model is loaded from SDF, `dartsim` refuses closed chains: "Asked to create a closed kinematic chain ... but that is not supported by the dartsim wrapper yet". It also refuses a child link that already has a parent joint ([dartsim SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/SDFFeatures.cc)).

**Fixed joints in gz-physics `bullet-featherstone`**
- Only FIXED, REVOLUTE, PRISMATIC and BALL are supported. Any other type "is not supported by gz-physics-bullet-featherstone-plugin. Replaced by a fixed joint." ([bullet-featherstone SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/SDFFeatures.cc))
- A joint to `world` must be FIXED.
- "Multiple sub-trees / floating links detected in a model. This is not supported in bullet-featherstone implementation yet" ([gz-physics#550](https://github.com/gazebosim/gz-physics/issues/550), cited in that code).
- The legacy gz-physics `bullet` plugin only accepts REVOLUTE and FIXED joints ([bullet SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet/src/SDFFeatures.cc)).
- `tpe` (Trivial Physics Engine) implements no joint feature list at all. Its plugin only lists Entity Management, FreeGroup, Kinematics, SDF, Shape and Simulation features ([tpe plugin.cc](https://github.com/gazebosim/gz-physics/blob/main/tpe/plugin/src/plugin.cc)). The gz-physics docs list a joint's TPE equivalent as "N/A" ([gz-physics plugin docs](https://gazebosim.org/api/physics/9/physicsplugin.html)).

**URDF lumping (libsdformat's URDF parser, used by both Classic and Gazebo Sim)**
- What lumping does:
  - Fixed joints are "reduced": the child link's inertia, collisions, visuals and joints are merged into the parent ("reduce fixed joints: lump joints to parent link").
  - Merged elements get the prefix `_fixed_joint_lump__`.
  - Lumping is controlled by `g_reduceFixedJoints = !_config.URDFPreserveFixedJoint()`.
  - Source: [sdformat src/parser_urdf.cc](https://github.com/gazebosim/sdformat/blob/main/src/parser_urdf.cc)
- Two per-joint opt-outs, both read from `<gazebo reference="joint_name">`:
  - `<preserveFixedJoint>true</preserveFixedJoint>` keeps the joint as an SDF *fixed* joint.
  - The legacy `<disableFixedJointLumping>true</disableFixedJointLumping>` instead converts it to a **revolute joint with lower = upper = 0** "for backward compatibility".
  - If both are present, `preserveFixedJoint` wins ([parser_urdf.cc](https://github.com/gazebosim/sdformat/blob/main/src/parser_urdf.cc)).
- Version history:

  | Option | Added in libsdformat |
  |---|---|
  | `disableFixedJointLumping` | 3.0.0 (2015) |
  | `preserveFixedJoint` | 4.4.0 / 5.3.0 (2017) |
  | `ParserConfig` flag for `preserveFixedJoint` | 11.4.0 / 12.4.0 (2022) |

  Source: [sdformat Changelog](https://github.com/gazebosim/sdformat/blob/main/Changelog.md)
- The same `<gazebo reference="joint">` block also accepts these joint extensions, which are carried into SDF ([parser_urdf.cc](https://github.com/gazebosim/sdformat/blob/main/src/parser_urdf.cc)):
  - `stopCfm` and `stopErp`, which map to `physics/ode/limit/cfm|erp`
  - `springReference` and `springStiffness`
  - `fudgeFactor`
  - `provideFeedback`
  - `implicitSpringDamper` (`cfmDamping` is deprecated in its favour)

**What lumping loses**
- The joint itself, so there is nothing to attach a `force_torque` sensor to. The Classic tutorial says "the force/torque sensor only works on joints" ([Classic FT tutorial](https://classic.gazebosim.org/tutorials?tut=force_torque_sensor)).
- Any per-link identity of the child: sensors, lights and collisions are re-parented. libsdformat needed fixes for "sensor/light pose for links lumped by fixed joints" ([sdformat Changelog](https://github.com/gazebosim/sdformat/blob/main/Changelog.md)).

**Runtime welding**
- Classic:
  - `Model::CreateJoint(...)`: "Joint::Init() must be called on the returned joint to make it affect the simulation". Also `Model::RemoveJoint(name)`, `Joint::Attach(parent, child)` and `Joint::Detach()` ([Model.hh](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/Model.hh), [Joint.hh](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/Joint.hh)).
  - NIST's ARIAC plugins use exactly this pattern: `world->Physics()->CreateJoint("fixed", model)`, then `Load(...)`/`Init()` to attach and `Detach()` to release ([ARIAC 2023 assembly_lock_plugin.cpp](https://github.com/usnistgov/ARIAC/blob/ariac2023/ariac_plugins/src/assembly_lock_plugin.cpp), [ARIAC 2023 vacuum_gripper_plugin.cpp](https://github.com/usnistgov/ARIAC/blob/ariac2023/ariac_plugins/src/vacuum_gripper_plugin.cpp)).
- Gazebo Sim: the Physics system handles `components::DetachableJoint` entities through `AttachFixedJointFeature`, `DetachJointFeature` and `SetJointTransformFromParentFeature`.
  - Only `jointType == "fixed"` is accepted. Anything else logs "Detachable joint type [...] is currently not supported" ([gz-sim Physics.cc](https://github.com/gazebosim/gz-sim/blob/main/src/systems/physics/Physics.cc), [DetachableJoint component](https://github.com/gazebosim/gz-sim/blob/main/include/gz/sim/components/DetachableJoint.hh)).
- Which engines can weld at runtime:
  - Both `dartsim` and `bullet-featherstone` implement `AttachFixedJointFeature` and `DetachJointFeature` ([dartsim JointFeatures.hh](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/JointFeatures.hh), [bullet-featherstone JointFeatures.hh](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/JointFeatures.hh)).
  - "dartsim: support non-tree kinematics in AttachFixedJoint" arrived in gz-physics 5.2.0 (2022). bullet-featherstone fixes to attaching fixed joints landed in 7.2.0 and 7.3.0 (2024) ([gz-physics Changelog](https://github.com/gazebosim/gz-physics/blob/main/Changelog.md)).
- Stiffer welds on bullet-featherstone:
  - gz-physics 8.3.0 (2025-07-25) added a "feature to weld child to parent in a fixed joint" (`SetFixedJointWeldChildToParentFeature`, bullet-featherstone only) ([gz-physics Changelog](https://github.com/gazebosim/gz-physics/blob/main/Changelog.md)).
  - gz-sim's Physics system exposes this as the system parameter `<enforce_fixed_constraint>` (default false) or a per-joint `components::DetachableJointEnforceFixedConstraint`. If the engine lacks the feature, it logs that "The fixed constraint in detachable joints will not be enforced" ([gz-sim Physics.cc](https://github.com/gazebosim/gz-sim/blob/main/src/systems/physics/Physics.cc)).

### Inferences
- For the purposes of fastener modelling, a "rigid bolt" in either simulator is a plain constraint. No preload, clamp force, joint stiffness or slip exists unless you add it with the mechanisms in section 3.
- Loops are the practical trap in Gazebo Sim. A bolted frame whose members form a closed loop cannot be written as plain SDF fixed joints for `dartsim` or `bullet-featherstone`. Workarounds:
  - Lump the members into one link.
  - Close the loop at runtime with `AttachFixedJoint`, which `dartsim` supports for non-tree kinematics since gz-physics 5.2.
  - Use Classic ODE, which is maximal-coordinate and loop-tolerant (an inference from ODE's architecture; not checked in this session).
- The legacy `disableFixedJointLumping` creates a zero-range *revolute* joint rather than a true fixed joint. It is therefore enforced by joint limits (stop ERP/CFM in ODE) and can be softer or jitterier than `preserveFixedJoint`.

### Gaps
- I did not verify whether gz-sim's `DetachableJoint` *tutorial* statement that kinematic loops are unsupported (see section 4) is still true after the gz-physics 5.2 non-tree `AttachFixedJoint` change. The two sources appear to conflict.
- I did not confirm how Classic Simbody and DART implement SDF `fixed` joints (presumably weld mobilizers / `WeldJoint`).

## 2. The SDF `screw` joint type (`thread_pitch` vs `screw_thread_pitch`) and engine support

### Takeaway
SDF has had a 1-DOF `screw` joint for a long time.

Its parameter changed meaning in SDFormat 1.10 (libsdformat 13.2.0, Garden):
- **The old `<thread_pitch>`** was interpreted by Gazebo Classic as **rad/m, with a positive value meaning a left-handed thread**. It is now deprecated.
- **The new `<screw_thread_pitch>`** is **m/revolution, with positive meaning right-handed**.

Engine support:
- **Classic:** ODE, Bullet (custom constraint), Simbody and DART.
- **Gazebo Sim:** only `dartsim` (a DART `ScrewJoint`). `bullet-featherstone` and legacy `bullet` silently replace a screw joint with a fixed joint, and `tpe` has no joints.

### Cited Findings
**Spec and versions**
- SDF 1.12 describes `screw` as "a single degree of freedom joint with coupled sliding and rotational motion".
- `<thread_pitch>` (default 1.0, `required="-1"`, i.e. deprecated): "This parameter has been interpreted by gazebo-classic as having units of radians / meter with a positive value corresponding to a left-handed thread. The parameter is now deprecated in favor of `screw_thread_pitch`."
- `<screw_thread_pitch>` (default 1.0): "the axial distance traveled for each revolution of the joint, with units of meters / revolution with a positive value corresponding to a right-handed thread. This parameter supersedes `thread_pitch`."
- Sources: [sdformat sdf/1.12/joint.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/joint.sdf). In SDF 1.9, `thread_pitch` was still `required="0"` with no `screw_thread_pitch` ([sdf/1.9/joint.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.9/joint.sdf)).
- "sdf/1.10/joint.sdf: add `screw_thread_pitch`" landed in libsdformat 13.2.0 (2022-10-20), via [PR #1168](https://github.com/gazebosim/sdformat/pull/1168) ([sdformat Changelog](https://github.com/gazebosim/sdformat/blob/main/Changelog.md)). Migration.md (1.9 to 1.10): "thread_pitch is deprecated in favor of screw_thread_pitch" ([Migration.md](https://github.com/gazebosim/sdformat/blob/main/Migration.md)).
- More on PR #1168 ([PR #1168](https://github.com/gazebosim/sdformat/pull/1168)):
  - It was labelled for Ignition Garden and merged into `sdf13` on 2022-10-18.
  - It was driven by Drake's need for m/rev ([drake#18127](https://github.com/RobotLocomotion/drake/pull/18127)).
  - Removal of `thread_pitch` is tracked for SDFormat 1.12 in [sdformat#1401](https://github.com/gazebosim/sdformat/issues/1401). As of `main`, the 1.12 spec still contains the element, marked deprecated.
- Root issue [sdformat#1125](https://github.com/gazebosim/sdformat/issues/1125), "Clarify definition of //joint/thread_pitch for screw joints":
  - The ODE screw joint came from a Willow Garage ODE fork whose header "defines the thread pitch as radians / meter".
  - DART uses "translational pitch" (m/rev). Drake uses m/rev.
  - The issue also notes that "pitch" vs "lead" differs for multi-start threads, and only the single-start interpretation is documented.

**libsdformat conversion** ([sdformat src/Joint.cc](https://github.com/gazebosim/sdformat/blob/main/src/Joint.cc))
- Internally, libsdformat stores m/rev with right-handed positive.
- If `screw_thread_pitch` is present it wins. Otherwise `threadPitch = -2π / thread_pitch`.
- `Joint::ScrewThreadPitch()` returns m/rev. The legacy `Joint::ThreadPitch()` returns `-2π / threadPitch`.
- `ToElement()` still writes a `thread_pitch` element.
- The two **defaults are inconsistent**: `screw_thread_pitch` defaults to 1.0 m/rev, while the legacy `thread_pitch` default of 1.0 rad/m would mean about -6.28 m/rev.

**Sign confusion inside Classic itself**
- Classic's `ScrewJoint.hh` says thread pitch is "angular motion per linear motion or rad / m". It also says "these are modeling right handed threads with positive thread_pitch, i.e. the child Link is the nut (interior threads) while the parent Link is the bolt/screw" ([ScrewJoint.hh](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/ScrewJoint.hh)).
- The later SDF spec says Classic's actual behaviour is *left-handed* for positive values ([joint.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/joint.sdf)).
- So the header comment and the behaviour documented by the spec maintainers disagree.

**Classic per-engine implementation (gazebo11)**
- **ODE:** `dJointSetScrewThreadPitch(jointId, -_threadPitch)`, with TODOs saying "create an issue on making thread pitch = translation / angle" ([ODEScrewJoint.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/ode/ODEScrewJoint.cc)).
- **Bullet:** there is no native screw constraint, so Gazebo wraps a `btSliderConstraint` in a custom `btScrewConstraint` that stores `-_threadPitch`. `BulletScrewJoint::Anchor` and `SetAnchor` are "not implemented" ([BulletScrewJoint.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/bullet/BulletScrewJoint.cc)). Issue #1125 also describes it as a 2-DOF slider plus custom code ([sdformat#1125](https://github.com/gazebosim/sdformat/issues/1125)).
- **Simbody:** uses `MobilizedBody::Screw` with `setDefaultPitch(-1.0/_threadPitch)`, since "the way pitch is defined in simbody is -1.0 / gazebo thread pitch". Changing pitch after construction is "not yet tested" ([SimbodyScrewJoint.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/simbody/SimbodyScrewJoint.cc)).
- **DART:** `dtScrewJoint->setPitch(DARTTypes::InvertThreadPitch(_threadPitch))`, where `InvertThreadPitch(p) = -2π/p`, with the comment "Gazebo: NEGATIVE angular motion per linear motion. DART: linear motion per single rotation" ([DARTScrewJoint.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/dart/DARTScrewJoint.cc), [DARTTypes.hh](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/dart/DARTTypes.hh)).

**Gazebo Sim per-engine implementation (gz-physics main)**
- **dartsim:** builds a `dart::dynamics::ScrewJoint` with `screw->setPitch(InvertThreadPitch(_sdfJoint.ThreadPitch()))`, the same `-2π/p` inversion and the same comment. Combined with libsdformat's own inversion, DART ends up receiving `screw_thread_pitch` in m/rev ([dartsim SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/SDFFeatures.cc), [sdformat Joint.cc](https://github.com/gazebosim/sdformat/blob/main/src/Joint.cc)).
- gz-sim also carries a `components::ThreadPitch` on joints and calls `joint.SetThreadPitch(...)` when it builds joints for the physics engine ([gz-sim Physics.cc](https://github.com/gazebosim/gz-sim/blob/main/src/systems/physics/Physics.cc)).
- dartsim exposes no screw-specific *runtime* feature. Its `JointFeatureList` has revolute and prismatic property and attach features, but none for screws ([dartsim JointFeatures.hh](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/JointFeatures.hh)). So a screw joint can only be created from SDF.
- **bullet-featherstone:** a screw joint is not in the supported list and is "Replaced by a fixed joint" ([bullet-featherstone SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/SDFFeatures.cc)).
- **Legacy bullet:** only revolute and fixed ([bullet SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet/src/SDFFeatures.cc)).
- **TPE:** no joints ([tpe plugin.cc](https://github.com/gazebosim/gz-physics/blob/main/tpe/plugin/src/plugin.cc)).
- A search for a bullet-featherstone screw-joint issue or roadmap item found nothing. The gz-physics changelog through 9.x and 10.0.0 never mentions screw joints ([gz-physics Changelog](https://github.com/gazebosim/gz-physics/blob/main/Changelog.md)).

### Inferences
- **For a portable model on Gazebo Sim, use `<screw_thread_pitch>` (m/rev, + = right-hand) and run with dartsim.**
  - An M6 coarse thread is `<screw_thread_pitch>0.001</screw_thread_pitch>`.
  - If you write the deprecated form for Classic, the right-hand equivalent is `thread_pitch = -2π/0.001 ≈ -6283.2` rad/m. This follows from libsdformat's conversion formula.
- **Silent fallback is a real hazard.** On bullet-featherstone, or with an unsupported type on dartsim, a screw becomes a weld with only an error log, so a "loosening" simulation quietly turns rigid.
- **A screw joint does not lock itself.** It is an ideal kinematic coupling. Self-locking needs joint `<friction>`, damping or a controller (section 3), because thread friction and the lead angle are not modelled.

### Gaps
- No primary-source table of Classic per-engine screw-joint test status was found. I could not confirm whether ODE and Bullet produce the same handedness in practice for a given `thread_pitch`. The sign negations in the source suggest they do, but this is unverified.
- I found no GitHub issue specifically reporting a screw-joint bug in gz-sim/dartsim. The ROS Answers thread "screw joint in gazebo" (answers.ros.org/question/286329) was blocked by bot protection and could not be read.

## 3. Compliance and softness: ODE ERP/CFM, joint `<dynamics>`, limit stiffness/dissipation

### Takeaway
No engine has a "bolted joint stiffness" element.

Ways to emulate compliance:
- **Classic ODE, constrained directions:** joint-level `<physics><ode><cfm>/<erp>`, which act on the joint's constraint rows, mapped to a spring-damper through ODE's formulas.
- **Free axis, all engines:** `<axis><dynamics>` (`damping`, `friction`, `spring_stiffness`, `spring_reference`). Used on a revolute, prismatic or screw axis, this gives torsional or axial stiffness, Coulomb friction ("slip torque") and damping.
- **`<limit><stiffness>/<dissipation>`:** documented for Simbody only. gz-physics dartsim ignores them.

Engine notes:
- **dartsim (Gazebo Sim):** copies `damping`, `friction`, `spring_stiffness` and `spring_reference` into DART joint properties.
- **bullet-featherstone:** recent versions apply damping and spring stiffness as **explicit** torques every step.

### Cited Findings
**SDF elements, with spec defaults and descriptions** ([sdf/1.12/joint.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/joint.sdf))
- `<axis><dynamics>`:
  - `damping` (0): "physical velocity dependent viscous damping coefficient"
  - `friction` (0): "physical static friction value of the joint"
  - `spring_reference` (0)
  - `spring_stiffness` (0)
  - For `axis2` damping: "EXPERIMENTAL: if damping coefficient is negative and implicit_spring_damper is true, adaptive damping is used."
- `<axis><limit>`:
  - `lower`/`upper`: default ±inf since SDF 1.10; formerly ±1e16
  - `effort`/`velocity`: default inf; formerly -1
  - `stiffness` (1e8): "Joint stop stiffness"
  - `dissipation` (1.0). The `axis2` version says "Supported physics engines: SimBody".
- `<physics><ode>`:
  - `cfm_damping`
  - `implicit_spring_damper`: "ODE will use CFM, ERP to simulate stiffness and damping, allows for infinite damping, and one additional constraint row (previously used for joint limit) is always active"
  - `fudge_factor`
  - `cfm` (0): "Constraint force mixing for constrained directions"
  - `erp` (0.2): "Error reduction parameter for constrained directions"
  - `bounce`, `max_force`, `velocity`
  - `limit/cfm` (0) and `limit/erp` (0.2) for joint stops
  - `suspension/cfm` and `suspension/erp`
- `<physics><simbody><must_be_loop_joint>`: "Force cut in the multibody graph at this joint".
- The limit default changes are listed in [Migration.md, "1.9 to 1.10"](https://github.com/gazebosim/sdformat/blob/main/Migration.md).

**Classic ODE mapping** ([ODEJoint.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/ode/ODEJoint.cc))
- Joint-level `cfm`/`erp` go to `dParamCFM`/`dParamERP`. `limit/cfm|erp` go to `dParamStopCFM|StopERP`. `suspension` goes to `dParamSuspensionCFM|ERP`. `Joint::SetCFM`/`SetERP` set the *suspension* parameters.
- With `implicit_spring_damper=true`:
  - `ApplyImplicitStiffnessDamping()` converts kp/kd to CFM/ERP (`KpKdToCFMERP(dt, kp, kd, cfm, erp)`).
  - It then "fake-hits" a joint limit at `spring_reference` (`hi_stop = lo_stop = springReferencePosition`) so that the extra constraint row simulates the spring and damper.
  - When the predicted angle crosses a real limit, it restores the real stops.
  - It only works for `DOF() <= 2`.
- With `implicit_spring_damper=false`, damping and spring are applied as explicit forces (`ApplyExplicitStiffnessDamping`).

**ODE formulas** ([ODE user guide §3.8.2](https://ode.org/ode-latest-userguide.html))
- For step `h`, spring `kp` and damper `kd`: `ERP = h·kp/(h·kp + kd)` and `CFM = 1/(h·kp + kd)`. These "give the same effect as a spring-and-damper system" with implicit first-order integration.
- "If CFM is set to zero, the constraint will be hard"; a negative CFM can cause instability.

**gz-physics dartsim** ([dartsim SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/SDFFeatures.cc))
- `CopyStandardJointAxisProperties` sets `mDampingCoefficients`, `mFrictions`, `mRestPositions` (= `spring_reference`), `mSpringStiffnesses`, position limits (always enforced), and effort and velocity limits (negative means inf).
- It has the comment "TODO(MXG): Can dartsim support 'Stiffness' and 'Dissipation'?", so `<limit><stiffness>/<dissipation>` are ignored.
- dartsim also implements runtime `SetJointFrictionFeature`, `SetJointDampingCoefficientFeature`, `SetJointSpringStiffnessFeature` and `SetJointSpringReferenceFeature` ([dartsim JointFeatures.hh](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/JointFeatures.hh)).
- It reads no ODE `<cfm>/<erp>` joint parameters.

**gz-physics bullet-featherstone**
- From SDF it stores `damping`, `springStiffness` and `springReference` for revolute, prismatic and ball joints.
- The code notes that `m_jointFriction`, `m_jointMaxVelocity` and similar "are currently not supported by bullet-featherstone and so setting them does not have any effect"; limits are enforced with `btMultiBodyJointLimitConstraint` ([bullet-featherstone SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/SDFFeatures.cc)).
- Damping and spring are applied each step as an explicit torque, `-damping·q̇ - k·(q - q_ref)` (`AddJointDampingStiffnessTorque`), "once upstream Bullet supports internal joint damping and spring stiffness" ([bullet3#4709](https://github.com/bulletphysics/bullet3/issues/4709)) ([SimulationFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/SimulationFeatures.cc), [Base.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/Base.cc)).
- The changelog lists "Add joint damping support in bullet-featherstone plugin" in gz-physics 8.2.0 (2025-06-26) ([gz-physics Changelog](https://github.com/gazebosim/gz-physics/blob/main/Changelog.md)).

### Inferences
- **Joint stiffness emulation**
  - A bolted joint's *axial and shear* stiffness can only be approximated in Classic ODE, by setting joint `<cfm>`/`<erp>` from the target `kp`/`kd` with the ODE formulas. This works on a `fixed` joint's constrained rows, though it is not documented per-direction (one CFM value for all rows).
  - In Gazebo Sim with DART, there is no per-direction compliance on a weld. The usual workaround is to replace the fixed joint with a chain of prismatic and revolute joints, each with `spring_stiffness` and `damping`. This costs extra links and DOFs.
- **Slip or loosening of a threaded fastener** is modelled as a screw (or revolute) axis with `<dynamics><friction>` as the breakaway friction torque, plus `spring_stiffness` or damping. Explicit springs (bullet-featherstone, ODE without `implicit_spring_damper`) become unstable for high k·dt²/m, so high-stiffness bolts should use the implicit options (ODE `implicit_spring_damper`, or DART's joint springs).
- **No engine models preload, clamp load, gasket compression or thread stripping.** Those must be scripted in a plugin or system.

### Gaps
- I did not find authoritative documentation on whether DART integrates joint springs and damping implicitly. I also did not find gz-sim tutorials on joint-stiffness tuning for stiff connections.
- I could not confirm how Classic Bullet, Simbody and DART honour `<dynamics>`, beyond the SDF note that limit stiffness and dissipation are Simbody-only.

## 4. Breakable and detachable connections

### Takeaway
- **Classic (since Gazebo 3.0, 2014):** ships `libBreakableJointPlugin.so`, a *sensor* plugin on a joint's `force_torque` sensor. It detaches the joint once the **force magnitude** exceeds `<breaking_force_N>` (default 1.0 N; torque is ignored).
- **Gazebo Sim:** has no built-in break-force concept. Its `DetachableJoint` system creates and removes a fixed joint **on topic command**, so a breakable joint means a custom system: read the `force_torque` sensor or `JointTransmittedWrench` and publish to the detach topic.
- Runtime create and remove: Classic `CreateJoint`/`Detach`/`RemoveJoint`; Gazebo Sim `components::DetachableJoint`. Community ROS plugins wrap both.

### Cited Findings
**Classic `BreakableJointPlugin`** ([BreakableJointPlugin.hh](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/plugins/BreakableJointPlugin.hh), [BreakableJointPlugin.cc](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/plugins/BreakableJointPlugin.cc))
- It is "a plugin for breakable joints, based on a ForceTorque sensor plugin", of class `SensorPlugin`. If its parent is not a `force_torque` sensor, it errors "BreakableJointPlugin requires a force_torque sensor as its parent".
- It reads `breaking_force_N` (member default `1.0`).
- In `OnUpdate(msgs::WrenchStamped)`, if `force.Length() > breakingForce`, it schedules a world-update callback. That callback deactivates the sensor, calls `parentJoint->Detach()` and calls `SetProvideFeedback(false)`.
- Only the force vector is checked; torque is ignored.
- The feature was announced for **Gazebo 3.0** with a demo model `breakable_test`: blocks attached to the world with breakable joints, dislodged by heavy objects or higher gravity ([Gazebo blog, "Breakable joints"](https://classic.gazebosim.org/blog/feature_breakable)).

**Gazebo Sim `DetachableJoint`** (`gz::sim::systems::DetachableJoint`, filename `gz-sim-detachable-joint-system`) ([API docs](https://gazebosim.org/api/sim/9/classgz_1_1sim_1_1systems_1_1DetachableJoint.html), [DetachableJoint.cc](https://github.com/gazebosim/gz-sim/blob/main/src/systems/detachable_joint/DetachableJoint.cc))
- "A system that initially attaches two models via a fixed joint."
- Parameters:
  - `<parent_link>` (required)
  - `<child_model>` (required)
  - `<child_link>` (required)
  - `<initial_attach>` (default true)
  - `<topic>` (deprecated in favour of `<detach_topic>`)
  - `<detach_topic>`, `<attach_topic>`, `<output_topic>` (each required when one model has several such plugins)
  - `<suppress_child_warning>` (default false)
- Default topics:
  - `/model/<model>/detachable_joint/detach`
  - `/model/<model>/detachable_joint/attach`
  - `/model/<child_model>/detachable_joint/state`

**Tutorial caveats** ([Detachable joints tutorial](https://gazebosim.org/api/sim/9/detachablejoints.html))
- "the resulting kinematic topology has to be a tree, i.e., kinematic loops are not currently supported".
- "due to an issue in DART, the default physics engine", parent and child must not be in collision in their initial attached state.
- The parent needs `<self_collide>` if detached children must collide with it.
- Reattaching connects the child "at its current pose/configuration". To reattach at a specific pose, first move the child with a `set_pose` service call.
- "reattaching a child model is not currently supported while the child model and parent model are in contact."

**DetachableJoint version history** ([gz-sim Changelog](https://github.com/gazebosim/gz-sim/blob/main/Changelog.md))

| Change | Gazebo Sim release |
|---|---|
| DetachableJoint added | 2.16.0 (2020) and 3.1.0 |
| Suppress-warning option | 2.18.0 |
| "Allow re-attaching detached joint" | 6.15.0 (Fortress line) and 7.6.0 (2023) |
| "Detachable joint: support for nested models of the same name" | 6.17.0 (2025) |
| "Remove detachable joints when a model is removed" | 9.1.0 (2025) |
| "Suppress child link warning in DetachableJoint" | 10.1.0 (2026-01-20) |

**Lower-level path in Gazebo Sim** ([gz-sim Physics.cc](https://github.com/gazebosim/gz-sim/blob/main/src/systems/physics/Physics.cc))
- Any system can create an entity with `components::DetachableJoint{parentLink, childLink, "fixed"}`.
- Physics calls `AttachFixedJoint` and `SetTransformFromParent`. If the engine lacks the feature, it logs "...[AttachFixedJointFeature]. Detachable joints will be ignored".

**Built-in break threshold**
- Searches turned up no force-threshold breakable joint system for gz-sim. The only Gazebo break-force mechanism found is Classic's `BreakableJointPlugin` ([Gazebo blog](https://classic.gazebosim.org/blog/feature_breakable)).
- SDF has no `break_force` or `break_torque` element ([sdf/1.12/joint.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/joint.sdf)).

**Community runtime attach/detach tools**
- `gazebo_ros_link_attacher` is a ROS 1 world plugin with `/link_attacher_node/attach` and `/link_attacher_node/detach` services that join two models' links with a fixed joint ([pietrocima fork README](https://github.com/pietrocima/gazebo_ros_link_attacher)).
- Boeing's `gazebo_model_attachment_plugin` (ROS 1 and ROS 2, Classic) has an attach service that creates a joint between two links, keeping the current relative pose ([README](https://github.com/Boeing/gazebo_model_attachment_plugin/blob/humble/README.md)).
- A Gazebo Sim equivalent, `oKermorgant/gz_attach_links`, appeared in search results ([repo](https://github.com/oKermorgant/gz_attach_links)). Its contents were not read.

### Inferences
- **To get "breaks above F or T" in Gazebo Sim, write a small system** that does three things:
  1. Subscribes to the joint's `force_torque` sensor topic, or reads `components::JointTransmittedWrench`.
  2. Compares |F| and |T| against thresholds, ideally with a combined interaction criterion such as (F/F_max)² + (T/T_max)² ≥ 1.
  3. Removes the `DetachableJoint` entity, or publishes on the detach topic.

  The joint must be a `DetachableJoint` (runtime-created) to be removable, because no gz-physics feature detaches an SDF-loaded joint from gz-sim's user side.
- Classic's plugin can be extended in the same way. As shipped it ignores torque and shear/axial decomposition, so a bolt that fails in tension and one that fails in shear look identical.
- A noisy wrench reading (section 5) can cause premature breaking. Filtering, or requiring N consecutive samples, is advisable.

### Gaps
- No primary-source statement says whether gz-sim can remove an SDF-declared joint at runtime (outside `DetachableJoint`). I found only the DetachableJoint path.
- I did not inspect `gz_attach_links` or find any gz-sim breakable-joint example repository.

## 5. Load measurement: `force_torque` sensor, transmitted wrench APIs, feedback, ROS bridging, accuracy

### Takeaway
The load carried by a fastened joint is read with an SDF `<sensor type="force_torque">` placed *inside the `<joint>`*.
- `<frame>` is `child|parent|sensor`, default `child`. Torque is always taken about the joint origin.
- `<measure_direction>` is `child_to_parent` (default) or `parent_to_child`.
- Per-axis noise is optional.

Underlying APIs:
- **Classic:** `Joint::GetForceTorque()` returns a `JointWrench` (ODE needs `<provide_feedback>true</provide_feedback>`).
- **Gazebo Sim:** the `ForceTorque` system creates a `components::JointTransmittedWrench`, which the Physics system fills from gz-physics `GetJointTransmittedWrench`. This is implemented in `dartsim` and `bullet-featherstone`, but not in `tpe`.
- **ROS 2:** `ros_gz_bridge` maps `gz.msgs.Wrench` ↔ `geometry_msgs/msg/WrenchStamped`.

Accuracy caveats:
- Lumped joints give no reading.
- Readings jump near joint limits.
- They depend on solver and constraint settings.
- A reported ODE bug affects rotated joint frames.

### Cited Findings
**SDF `force_torque`** ([sdf/1.12/forcetorque.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/forcetorque.sdf))
- `frame` (default "child"): "parent", "child" or "sensor". "Note that for each option the point with respect to which the torque component of the wrench is expressed is the joint origin."
- `measure_direction` (default "child_to_parent"): "parent_to_child" is "the one applied by the parent link on the child link".
- `<force>/<torque>` with per-axis `<x|y|z><noise>`.
- The sensor element is included in `<joint>` (`<include filename="sensor.sdf" required="*"/>`) ([joint.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/joint.sdf)).

**Classic** ([Classic FT tutorial](https://classic.gazebosim.org/tutorials?tut=force_torque_sensor), [Joint.hh](https://github.com/gazebosim/gazebo-classic/blob/gazebo11/gazebo/physics/Joint.hh), [Changelog](https://github.com/gazebosim/sdformat/blob/main/Changelog.md))
- Tutorial (Version 7.0+):
  - "the force/torque sensor only works on joints". On a link it errors "A link cannot load a [force_torque] sensor".
  - It publishes on `/gazebo/default/<model>/<joint>/force_torque/wrench`, and `<topic>` is not supported.
  - "Measurements near joint limits may jump depending on physics engine parameters" ([gazebo issue #2209](https://github.com/osrf/gazebo/issues/2209)).
  - To mimic a real sensor mounted mid-body, split the body into two links with a fixed joint at the sensor location.
- `Joint::GetForceTorque(index)` returns a `JointWrench`:
  - `body1Force` is "the force applied by the parent Link on the Joint specified in the parent Link frame". `body2Force` is the child's force on the joint in the child frame.
  - "this sign convention is opposite of the reaction forces of the Joint on the Links".
  - "for ODE you must set `<provide_feedback>true<provide_feedback>` in the joint sdf".
  - `Joint::SetProvideFeedback(bool)` exists. `Joint::GetForce(index)` is marked "@todo: not yet implemented" for external forces.
- `<provide_feedback>` lives under `//joint/physics/` ("physics engine will compute the constraint forces at this joint"). It was generalized out of the ODE block in libsdformat 1.4.6 (2013), alongside Bullet support.
- ODE's underlying `dJointFeedback` (`f1, t1, f2, t2`) is user-allocated, off by default, and filled during the step ([ODE user guide §7.2](https://ode.org/ode-latest-userguide.html)).

**Gazebo Sim**
- The ForceTorque system ([ForceTorque.cc](https://github.com/gazebosim/gz-sim/blob/main/src/systems/force_torque/ForceTorque.cc)):
  - Plugin `gz-sim-forcetorque-system`; it must be loaded in the world.
  - For each FT sensor it adds `components::JointTransmittedWrench` to the joint ("Enable JointTransmittedWrench to get force-torque measurements").
  - It converts the wrench to the user frame, applies noise and publishes on `<scoped joint name>/forcetorque` unless `<topic>` is set.
  - Since Gazebo Sim 9.0.0 it also writes `components::WrenchMeasured` to the ECM ([gz-sim Changelog](https://github.com/gazebosim/gz-sim/blob/main/Changelog.md)).
- "Joint Force-Torque Systems Plugin" arrived in Gazebo Sim 6.0.0 (Fortress, 2021), and "Fix the force-torque sensor update rate" in 6.3.0 ([gz-sim Changelog](https://github.com/gazebosim/gz-sim/blob/main/Changelog.md)).
- The Physics system updates every joint that has a `JointTransmittedWrench` component from `GetTransmittedWrench()` ([Physics.cc](https://github.com/gazebosim/gz-sim/blob/main/src/systems/physics/Physics.cc)).

| Engine | How `GetJointTransmittedWrench` is computed |
|---|---|
| gz-physics core | Feature added in gz-physics 5.0.0 (2021) |
| dartsim | From the child BodyNode's `getBodyForce()`, transformed into the joint frame. Errors if the joint has no child link. |
| bullet-featherstone | Since gz-physics 6.4.0 (2023). Uses `btMultiBodyJointFeedback::m_reactionForces`. Since 7.4.0 / 8.2.0, adds the motor constraint's applied force and torque ("add applied constraint to joint transmitted wrench"). Feedback is zeroed for fully kinematic chains. |

Sources: [gz-physics Changelog](https://github.com/gazebosim/gz-physics/blob/main/Changelog.md), [dartsim JointFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/JointFeatures.cc), [bullet-featherstone JointFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/JointFeatures.cc), [SimulationFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/SimulationFeatures.cc)

**ROS 2 bridging** ([ros_gz_bridge README](https://github.com/gazebosim/ros_gz/blob/ros2/ros_gz_bridge/README.md))
- `geometry_msgs/msg/Wrench` ↔ `gz.msgs.Wrench`
- `geometry_msgs/msg/WrenchStamped` ↔ `gz.msgs.Wrench`
- `ros_gz_interfaces/msg/JointWrench` ↔ `gz.msgs.JointWrench`
- `ros_gz_interfaces/msg/EntityWrench` ↔ `gz.msgs.EntityWrench`

**Accuracy and pitfalls**
- **Lumped URDF fixed joints have no joint to sense.** libsdformat's warning text tells users to remove or add `<disableFixedJointLumping>`/`<preserveFixedJoint>` and refers to `ParserConfig::URDFPreserveFixedJoint` ([parser_urdf.cc](https://github.com/gazebosim/sdformat/blob/main/src/parser_urdf.cc)).
- Archived Gazebo Answers threads returned by search describe FT plugins failing on fixed joints until `preserveFixedJoint` was added ([answers 27420](https://answers.gazebosim.org/question/27420/), [answers 13639](https://answers.gazebosim.org/question/13639/)). These threads were not individually opened.
- A user-published reproduction claims `gazebo::physics::ODEJoint::GetForceTorque()` "calculates the wrong torque when the joint origin is rotated" (gazebo9, ODE). It says the bug can also be checked in Ignition, and links to frankaemika/franka_ros#160 ([rickstaa/gazebo-torque-calculation-bug](https://github.com/rickstaa/gazebo-torque-calculation-bug)). This is user-reported and not confirmed by maintainers in what I read.
- The Classic tutorial notes that a real sensor cannot measure at the joint origin, while Gazebo always reports torque about the joint origin ([Classic FT tutorial](https://classic.gazebosim.org/tutorials?tut=force_torque_sensor)).

### Inferences
- **To instrument a bolted joint:**
  1. Keep it as a real SDF `fixed` joint. With URDF, add `preserveFixedJoint`. In Classic ODE, also add `provide_feedback`.
  2. Put a `force_torque` sensor inside the joint, with the joint origin at the fastener's location, since torque is reported about the joint origin.
  3. In Gazebo Sim, add the `gz-sim-forcetorque-system` world plugin.
- Joint reaction forces on a weld come out of the constraint solver. With iterative solvers (ODE quickstep, Bullet sequential impulse) they depend on iteration count, ERP/CFM and step size, and are noisy for stiff contacts. Averaging over steps is advisable. This inference is consistent with the "may jump" note above, but I found no quantitative study.
- In statically indeterminate structures with several fasteners (more than one weld between two bodies, possible only in loop-tolerant setups), how load is shared among the welds is solver-arbitrary, not stiffness-based. That is a fundamental limitation for multi-bolt load distribution.

### Gaps
- No quantitative accuracy benchmark of Gazebo joint wrenches (vs analytic) for fixed joints was found.
- I could not verify the status of [osrf/gazebo#2209](https://github.com/osrf/gazebo/issues/2209) or of the rotated-frame torque report.

## 6. Contact-based fastening: simulating real threads, nails, peg-in-hole, and ARIAC assembly

### Takeaway
Simulating real thread flanks or nail friction through mesh contact is impractical in Gazebo. Collision meshes are usually convex-decomposed, which erases helical threads. Contacts are point-based with Coulomb friction (`mu`, `mu2`, optional torsional friction in ODE only), and are penalty- or soft-constraint based.

Practical assembly work replaces the fastening event with a **fixed joint created when a contact or pose condition is met**. NIST's ARIAC competition does exactly this for parts "installed" into assembly inserts (Gazebo Classic plugins).

### Cited Findings
**Friction parameters** ([sdf/1.12/surface.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/surface.sdf))
- `//surface/friction/ode/{mu (1), mu2 (1), fdir1, slip1, slip2}`
- `//surface/friction/torsional/{coefficient (1.0), use_patch_radius (true), patch_radius (0), surface_radius (0), ode/slip}`
- ODE contact: `soft_cfm`, `soft_erp` (0.2), `kp` (1e12), `kd` (1), `max_vel` (0.01), `min_depth` (0)
- Bullet contact: `soft_cfm`, `soft_erp`, `kp`, `kd`, `split_impulse`, `split_impulse_penetration_threshold`

**Torsional friction (Classic)** ([torsional friction tutorial](https://classic.gazebosim.org/tutorials?tut=torsional_friction))
- Version 7+: "Torsional friction currently works only with the ODE physics engine".
- T = (3π/16)·a·coefficient·N, with patch radius a, or a = √(R·d) when using `surface_radius`.
- It is off by default because both radii default to 0.

**gz-physics dartsim friction** ([dartsim SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/dartsim/src/SDFFeatures.cc))
- Reads `ode/mu`, `mu2`, `slip1`, `slip2` and `fdir1` (with `expressed_in` frame) into DART collision aspects.

**Mesh collision simplification**
- SDF 1.11+ adds `//mesh/@optimization` = `convex_hull` | `convex_decomposition`, with `<convex_decomposition><max_convex_hulls>` (default 16) and `<voxel_resolution>` (default 200000) ([sdf/1.12/mesh_shape.sdf](https://github.com/gazebosim/sdformat/blob/main/sdf/1.12/mesh_shape.sdf)).
- It was backported to libsdformat 14.2.0 (2024-04-23) ([sdformat Changelog](https://github.com/gazebosim/sdformat/blob/main/Changelog.md)).

**ARIAC (NIST Agile Robotics for Industrial Automation Competition)**
- The ARIAC 2023 environment has four assembly stations, each with "an insert where parts can be installed" ([ARIAC 2023 docs, Environment](https://pages.nist.gov/ARIAC_docs/en/2023.5.0/competition/environment.html)).
- The Gazebo Classic `AssemblyLock` model plugin ([ARIAC 2023 assembly_lock_plugin.cpp](https://github.com/usnistgov/ARIAC/blob/ariac2023/ariac_plugins/src/assembly_lock_plugin.cpp); same plugin on branch `ariac2024`):
  - Creates `world->Physics()->CreateJoint("fixed", model)` at load.
  - Subscribes to contacts. When a collision named `insert` touches a part of the configured `assembly_part_type`, it `Load()`s and `Init()`s the fixed joint between the insert surface link and the part.
  - Publishes the part's relative pose on `/gazebo/world/<model>/<link>/<part_type>_attached`.
  - A normal-alignment check is commented out ("Seems to cause issues for sensor insertion").
- The ARIAC vacuum gripper also picks parts by `CreateJoint("fixed", ...)` and releases them by `Detach()` ([vacuum_gripper_plugin.cpp](https://github.com/usnistgov/ARIAC/blob/ariac2023/ariac_plugins/src/vacuum_gripper_plugin.cpp)).

**Papers**
- Cavanagh and Trajkovic, SAE Technical Paper 2022-01-0012, use **ROS Kinetic + Gazebo 7** for multiple robotic arms that cooperate "to drive a screw into a plate" ([SAE Mobilus](https://saemobilus.sae.org/content/2022-01-0012)). The full text was not accessed, so how the screw was modelled is unknown.
- Tang and Jia, "Robotic Fastening with a Manual Screwdriver" (ICRA 2023), simulated screw driving in **MuJoCo, not Gazebo** ([paper PDF](https://robolab-iastate.github.io/papers/ICRA23.pdf), per search summary). This shows that recent screwing research often picks other simulators.

### Inferences
- **Recommended Gazebo pattern for fastening tasks** (an engineering inference from the mechanisms above and the ARIAC precedent):
  1. Use contact or pose checks to detect "inserted".
  2. Optionally switch to a `screw` joint, DART only in Gazebo Sim, while the tool drives it. Use joint friction as the tightening torque.
  3. Weld with a fixed or `DetachableJoint` once it is "tight", perhaps when a commanded torque or depth threshold is reached.
  4. Optionally break it later with an F/T threshold system.
- **Nails** are similar: axial friction pull-out resistance ≈ a prismatic joint with `<dynamics><friction>` equal to the pull-out force, plus `<limit>` for the depth, then welded. Mesh contact cannot reproduce wood fibre friction.
- **ARIAC's contact test is weak.** It needs only *any* contact of the right part type. `if (!msg->contact(i).position_size() > min_contacts)` evaluates `!size` first, so the minimum-contacts check is effectively inert. This is my reading of the code and illustrates how lenient "assembly" is.

### Gaps
- I found no published Gazebo example that simulates actual helical thread contact, and no benchmark of peg-in-hole or threaded insertion accuracy across Gazebo engines.
- The SAE paper's method could not be checked.
- I did not examine ARIAC 2025 or later (whether it moved to Gazebo Sim).
- I did not locate a gz-sim (non-Classic) assembly or insertion example.

## 7. Published papers, tutorials, community answers and GitHub issues about bolts, screws and nails in Gazebo

### Takeaway
Primary material is sparse and mostly developer-facing. The most relevant items:
- the sdformat issue and PR pair that redefined screw pitch;
- Classic's breakable-joint blog post and plugin;
- the gz-sim detachable joints tutorial;
- the Classic force/torque sensor tutorial;
- NIST ARIAC's assembly-lock plugin;
- one SAE paper that used Gazebo 7 for screw driving.

No Gazebo-specific study of bolted-joint stiffness, preload or failure was found.

### Cited Findings
**Spec and issue trail**
- [sdformat#1125](https://github.com/gazebosim/sdformat/issues/1125): ambiguity of `thread_pitch`.
- [sdformat PR #1168](https://github.com/gazebosim/sdformat/pull/1168): `screw_thread_pitch`, SDFormat 1.10.
- [sdformat#1401](https://github.com/gazebosim/sdformat/issues/1401): removal of `thread_pitch`, targeted at SDFormat 1.12.
- [drake#18127](https://github.com/RobotLocomotion/drake/pull/18127) and [drake#17765](https://github.com/RobotLocomotion/drake/issues/17765): Drake's SDF screw-joint support, which drove the m/rev unit (per the [PR #1168 page](https://github.com/gazebosim/sdformat/pull/1168)).

**Tutorials and blog posts**
- [Classic blog: Breakable joints (Gazebo 3.0)](https://classic.gazebosim.org/blog/feature_breakable)
- [Classic force/torque sensor tutorial](https://classic.gazebosim.org/tutorials?tut=force_torque_sensor)
- [Classic torsional friction tutorial](https://classic.gazebosim.org/tutorials?tut=torsional_friction)
- [gz-sim Detachable joints tutorial](https://gazebosim.org/api/sim/9/detachablejoints.html)
- [gz-sim DetachableJoint API](https://gazebosim.org/api/sim/9/classgz_1_1sim_1_1systems_1_1DetachableJoint.html)

**Engine and plugin issues referenced in code**
- [gz-physics#550](https://github.com/gazebosim/gz-physics/issues/550): bullet-featherstone cannot handle multiple sub-trees or floating links in a model ([bullet-featherstone SDFFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/SDFFeatures.cc)).
- [bullet3#4709](https://github.com/bulletphysics/bullet3/issues/4709): no native joint damping or spring in Bullet's multibody, hence gz-physics' explicit torques ([SimulationFeatures.cc](https://github.com/gazebosim/gz-physics/blob/main/bullet-featherstone/src/SimulationFeatures.cc)).
- [osrf/gazebo#2209](https://github.com/osrf/gazebo/issues/2209): F/T readings jump near joint limits (referenced by the [Classic FT tutorial](https://classic.gazebosim.org/tutorials?tut=force_torque_sensor)).

**Community tools**
- [gazebo_ros_link_attacher (fork)](https://github.com/pietrocima/gazebo_ros_link_attacher)
- [Boeing gazebo_model_attachment_plugin](https://github.com/Boeing/gazebo_model_attachment_plugin/blob/humble/README.md)
- [gz_attach_links](https://github.com/oKermorgant/gz_attach_links), not inspected
- [rickstaa/gazebo-torque-calculation-bug](https://github.com/rickstaa/gazebo-torque-calculation-bug), the ODE `GetForceTorque` rotated-frame report

**Applied work**
- [NIST ARIAC 2023 `AssemblyLock` plugin](https://github.com/usnistgov/ARIAC/blob/ariac2023/ariac_plugins/src/assembly_lock_plugin.cpp)
- [Cavanagh & Trajkovic, SAE 2022-01-0012 (Gazebo 7 screw driving)](https://saemobilus.sae.org/content/2022-01-0012)

### Inferences
- The Gazebo community treats fasteners as a *topology* problem (attach, detach, weld), not a *structural* one. For bolt stiffness, preload or fatigue, Gazebo is at best a kinematic and contact front end that feeds loads to an FEA or analytic bolt model. The joint wrench from section 5 is the hand-off quantity.
- The thread-pitch history is the main compatibility hazard for models moved between Classic, Gazebo Sim and Drake. Any converter should emit `screw_thread_pitch` and treat legacy `thread_pitch` as `-2π/value` m/rev.

### Gaps
- Robotics Stack Exchange / ROS Answers threads on screw joints (e.g. answers.ros.org/question/286329) were inaccessible because of bot protection, so community-reported screw-joint behaviour (URDF has no screw type; Classic screw-joint jitter) is unverified here.
- No ROS Discourse or Gazebo community thread on bolted-joint stiffness or breakable joints in gz-sim was found.
- No academic paper using Gazebo Sim (Fortress or later) for screwing or bolting was found.
