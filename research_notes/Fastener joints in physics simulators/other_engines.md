# Fastened joints (screws, bolts, nails) in physics engines other than Gazebo and MuJoCo

Scope note: for each engine the notes cover (a) the rigid fastened connection, (b) making it compliant, (c) a dedicated screw/helical joint, (d) breaking at force/torque thresholds, and (e) measuring the transmitted load. Research date: 2026-12-16. Contact-rich nut-and-bolt threading for RL is out of scope; the one pointer is that Genesis now has a kinematic `add_screw_constraint` (bolt/nut) that avoids thread contact entirely (see the Genesis section).

## PyBullet / Bullet

### Takeaway
In Bullet a fastener is a `btFixedConstraint` (which is a fully locked `btGeneric6DofSpring2Constraint`), or in PyBullet a `createConstraint(..., JOINT_FIXED, ...)`. Compliance comes from 6DoF-Spring2 springs or per-axis ERP/CFM. Breaking is a per-constraint *impulse* threshold (`setBreakingImpulseThreshold`) that the solver checks itself. Loads are read through `btJointFeedback`, PyBullet's `getConstraintState`, or `enableJointForceTorqueSensor` + `getJointState`. Neither Bullet nor PyBullet has a helical (screw) joint, only a gear constraint.

### Cited Findings
**(a) Rigid connection**
- PyBullet `createConstraint` accepts `jointType` "JOINT_PRISMATIC, JOINT_FIXED, JOINT_POINT2POINT, JOINT_GEAR". The guide says constraints exist to close loops that URDF/SDF/MJCF tree structures cannot express. JOINT_FIXED is demonstrated in `examples/pybullet/examples/constraint.py`. The function returns an integer unique id used to change or remove the constraint — [PyBullet Quickstart Guide](https://docs.google.com/document/d/10sXEhzFRSnvFcl3XxNGhnD4N2SedqwdAvK3dsihxVUA)
- A fixed joint can also be a `<joint type="fixed">` inside the URDF tree, which is a reduced-coordinate (multibody) fixed joint rather than a solver constraint. On the PyBullet forum, a user reported a dynamically created fixed constraint that behaved "like a spring" even with `changeConstraint(maxForce=9e20)`. Erwin Coumans (Bullet author) answered that it is better to attach the fixed joint as part of the URDF than to use a constraint. This is from a search-result summary; the forum page itself could not be fetched — [pybullet.org forum](https://pybullet.org/Bullet/phpBB3/viewtopic.php?p=42368)
- In Bullet C++, `class btFixedConstraint : public btGeneric6DofSpring2Constraint` takes `(btRigidBody& rbA, btRigidBody& rbB, const btTransform& frameInA, const btTransform& frameInB)` (copyright 2013 Erwin Coumans) — [btFixedConstraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btFixedConstraint.h)
- The `btTypedConstraintType` enum: POINT2POINT, HINGE, CONETWIST, D6, SLIDER, CONTACT, D6_SPRING, GEAR, FIXED, D6_SPRING_2. No screw/helical type exists — [btTypedConstraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btTypedConstraint.h)

**(b) Compliance**
- `btGeneric6DofSpring2Constraint` limit semantics: "upper < lower means free", "upper == lower means locked", "upper > lower means limited". It has a per-DOF spring API (indices 0–2 linear, 3–5 angular): `enableSpring(int index, bool onOff)`, `setStiffness(int index, btScalar stiffness, bool limitIfNeeded = true)`, `setDamping(int index, btScalar damping, bool limitIfNeeded = true)`, and `setEquilibriumPoint()` / `setEquilibriumPoint(int index)` / `setEquilibriumPoint(int index, btScalar val)`. With `limitIfNeeded` set, the stiffness and damping are automatically capped "to prevent the spring from blowing up". The header claims a "stable and accurate spring with minimal energy loss that works with all of the solvers", but says it is slower than the original 6DOF and that one rotation axis is still limited to pi/2 — [btGeneric6DofSpring2Constraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btGeneric6DofSpring2Constraint.h)
- Every typed constraint has `setParam(int num, btScalar value, int axis = -1)` with `BT_CONSTRAINT_ERP`, `BT_CONSTRAINT_STOP_ERP`, `BT_CONSTRAINT_CFM`, `BT_CONSTRAINT_STOP_CFM`. These override the global ERP/CFM per axis (0..5). A non-zero CFM softens a constraint — [btTypedConstraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btTypedConstraint.h)
- PyBullet `changeConstraint` parameters: `maxForce` ("maximum force that constraint can apply"), `erp` ("constraint error reduction parameter"), `gearRatio`, `gearAuxLink`, `relativePositionTarget`. The guide warns that the ERP values "for contact, friction and non-contact joints are related to the time step" — [PyBullet Quickstart Guide](https://docs.google.com/document/d/10sXEhzFRSnvFcl3XxNGhnD4N2SedqwdAvK3dsihxVUA)

**(c) Screw joint**
- PyBullet's JOINT_GEAR sets "the ratio between the rates at which the two gears rotate" (example `mimicJointConstraint.py`), with an optional `gearAuxLink` "such as a differential drive". It couples rotation rates, not rotation to translation — [PyBullet Quickstart Guide](https://docs.google.com/document/d/10sXEhzFRSnvFcl3XxNGhnD4N2SedqwdAvK3dsihxVUA)
- Bullet has `GEAR_CONSTRAINT_TYPE` and `SLIDER_CONSTRAINT_TYPE` but no helical constraint type — [btTypedConstraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btTypedConstraint.h)

**(d) Breaking**
- `btTypedConstraint` has `setBreakingImpulseThreshold(btScalar)`, `getBreakingImpulseThreshold()`, `isEnabled()` and `setEnabled(bool)` — [btTypedConstraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btTypedConstraint.h)
- In `btSequentialImpulseConstraintSolver::writeBackJoints()` the check is `if (btFabs(solverConstr.m_appliedImpulse) >= constr->getBreakingImpulseThreshold()) { constr->setEnabled(false); }`. The threshold is therefore an **impulse** (N·s per step), so the force at which a joint breaks scales with 1/timestep — [btSequentialImpulseConstraintSolver.cpp](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btSequentialImpulseConstraintSolver.cpp)

**(e) Load measurement**
- `btJointFeedback` has `m_appliedForceBodyA`, `m_appliedTorqueBodyA`, `m_appliedForceBodyB`, `m_appliedTorqueBodyB` and is attached with `setJointFeedback()`. `enableFeedback(bool)` enables `getAppliedImpulse()`, which is "an estimated total applied impulse… could be used to determine breaking constraints" — [btTypedConstraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btTypedConstraint.h)
- The solver fills the feedback as impulse divided by `infoGlobal.m_timeStep` (e.g. `fb->m_appliedForceBodyA += solverConstr.m_contactNormal1 * solverConstr.m_appliedImpulse * … / infoGlobal.m_timeStep`) — [btSequentialImpulseConstraintSolver.cpp](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btSequentialImpulseConstraintSolver.cpp)
- PyBullet `getConstraintState(uid)` returns "the applied constraint forces in the most recent simulation step". Its dimension is the number of constrained DOF ("a fixed constraint affects 6 DoF"). `getConstraintInfo` also returns `maxAppliedForce`, `gearRatio`, etc. — [PyBullet Quickstart Guide](https://docs.google.com/document/d/10sXEhzFRSnvFcl3XxNGhnD4N2SedqwdAvK3dsihxVUA)
- For URDF joints, `enableJointForceTorqueSensor` makes `getJointState` report `jointReactionForces` [Fx, Fy, Fz, Mx, My, Mz]. Without the sensor this is [0,0,0,0,0,0]. "A fixed joint will measure all 6DOF joint forces/torques"; a revolute joint's sensor measures 5 DOF (all but the hinge axis). The motor force is reported separately as `appliedJointMotorTorque` — [PyBullet Quickstart Guide](https://docs.google.com/document/d/10sXEhzFRSnvFcl3XxNGhnD4N2SedqwdAvK3dsihxVUA)

### Inferences
- PyBullet exposes no breaking-threshold API. Bullet C++ `setBreakingImpulseThreshold` is not wrapped in the pybullet functions documented above. A Python user would poll `getConstraintState` and call `removeConstraint` or `changeConstraint(maxForce=…)` when a force limit is exceeded. Note that `maxForce` *caps* the force; it does not break the joint.
- A breaking *force* F_break needs a threshold of F_break·dt. The threshold must be rescaled whenever the timestep or substep count changes.
- A screw can be approximated in Bullet by a slider (cylindrical: 2 DOF) plus a user-side coupling (e.g. a gear constraint or a scripted force), or by a 6DoF-Spring2 with a servo. None of this is native, and its accuracy is unverified.

### Gaps
- I did not find whether recent Bullet 3.x releases expose `setBreakingImpulseThreshold` to pybullet. The quickstart excerpt I read (first 100k characters) did not mention it.
- I did not verify the `btGearConstraint` header comments (ratio semantics) or the `btSliderConstraint` details.

## NVIDIA Isaac Sim / Isaac Lab / PhysX / OpenUSD Physics

### Takeaway
USD Physics offers `UsdPhysics.FixedJoint` with the base-joint attributes `physics:breakForce` / `physics:breakTorque`. PhysX implements those as breakable *maximal-coordinate* joints (`PxFixedJoint`, `setBreakForce`) with force readback via `getConstraint().getForce()`. Compliance comes from D6 drives (`PxD6JointDrive`, `UsdPhysics.DriveAPI` stiffness/damping) or soft limits. **Articulation (reduced-coordinate) joints are not breakable.** Their transmitted wrench is read with `get_link_incoming_joint_force()` in Isaac Sim 6.x. PhysX has gear and rack-and-pinion joints, but no screw/helical joint was found in UsdPhysics or PhysX.

### Cited Findings
**(a) Rigid connection**
- `UsdPhysicsJoint` connects `physics:body0` / `physics:body1`, with local frames `physics:localPos0/1` and `physics:localRot0/1`; an undefined body rel means the world. `PhysicsFixedJoint` "locks all relative degrees of freedom" and has no extra properties. A generic (D6-style) joint is the base Joint with per-axis `PhysicsLimitAPI:{transX…rotZ,distance}`; "low > high" locks the axis — [OpenUSD UsdPhysics overview](https://openusd.org/release/api/usd_physics_page_front.html)
- `PxFixedJoint` "locks the orientations and origins rigidly together". Joints are enforced by the solver, so some drift can occur. PhysX notes that fixed joints are useful when a joint must be breakable or must report its constraint force — [PhysX 5.6.1 Joints](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Joints.html)
- Articulation joint types: `PxArticulationJointType::eFIX` (0 DOF), `ePRISMATIC`, `eREVOLUTE`, `eREVOLUTE_UNWRAPPED`, `eSPHERICAL`. Articulations must be trees; loops are closed with regular rigid-body joints between links — [PhysX 5.6.1 Articulations](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Articulations.html)
- USD's `excludeFromArticulation` flag keeps a joint as a maximal joint so it can break a loop in an articulation — [OpenUSD UsdPhysics overview](https://openusd.org/release/api/usd_physics_page_front.html)

**(b) Compliance**
- `PhysicsDriveAPI:<dof>` (multi-apply) is either a force or an acceleration drive. It has a target position or velocity, a max force, and stiffness/damping, with output ∝ `stiffness*(targetPosition - p) + damping*(targetVelocity - v)` — [OpenUSD UsdPhysics overview](https://openusd.org/release/api/usd_physics_page_front.html)
- PhysX D6 drive: `PxD6JointDrive drive(stiffness, damping, forceLimit, isAcceleration)` applied with `setDrive(PxD6Drive::eX, drive)`; targets are set with `setDrivePosition()` / `setDriveVelocity()`. PhysX "strongly recommends" `PxD6JointDriveFlag::eACCELERATION` for springs because it scales the spring by the masses and inertias. Soft limits are set via `PxJointAngularLimitPair.stiffness` / `.damping` — [PhysX 5.6.1 Joints](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Joints.html)
- On the Isaac Sim forum, a soft wire built from spherical joints behaved like a spring. The reply recommended D6 joints, since "Drive is only supported on D6" — [NVIDIA forum](https://forums.developer.nvidia.com/t/spherical-joint-moves-like-spring/335011)
- Articulation drives (`PxArticulationDrive`, `setDriveParams()`) are implicit PD drives, which are more stable at high gains, with `PxArticulationDriveType::eFORCE`/`eACCELERATION`. Mimic joints (`createMimicJoint(..., gearRatio, offset, naturalFrequency, dampingRatio)`) are hard by default (-1) and compliant when the natural frequency and damping ratio are set — [PhysX 5.6.1 Articulations](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Articulations.html)

**(c) Screw joint**
- PhysX provides `PxGearJoint` (`setHinges`, `setGearRatio`) and `PxRackAndPinionJoint` (`setJoints(hinge, prismatic)`, `setData(nbRackTeeth, nbPinionTeeth, rackLength)`). The rack-and-pinion joint couples rotation of one body to translation of *another* body, with a ratio of rotation/distance. The Joints page does not mention a screw joint — [PhysX 5.6.1 Joints](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Joints.html)
- The articulations page does not mention a screw joint either — [PhysX 5.6.1 Articulations](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Articulations.html)
- The UsdPhysics subtypes are Fixed, Revolute, Prismatic, Spherical, Distance and generic; there is no screw/helical type — [OpenUSD UsdPhysics overview](https://openusd.org/release/api/usd_physics_page_front.html)

**(d) Breaking**
- `physics:breakForce` / `physics:breakTorque` on `UsdPhysicsJoint`: the force or torque beyond which the joint breaks. "Breaking is irreversible within a simulation run", unlike the joint-enabled toggle — [OpenUSD UsdPhysics overview](https://openusd.org/release/api/usd_physics_page_front.html)
- PhysX `setBreakForce(forceThreshold, torqueThreshold)` defaults both to `PX_MAX_REAL`. Breakage is checked after the constraint is applied, so no excess force causes post-break acceleration. A broken joint stays attached until deleted and is flagged `PxConstraintFlag::eBROKEN` (`getConstraintFlags()`); `onConstraintBreak()` fires with `PxConstraintInfo::type` / `externalReference`. Actuation (drive) force is excluded from the break check — [PhysX 5.6.1 Joints](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Joints.html)
- "Articulation joints are not breakable like rigid-body joints." — [PhysX 5.6.1 Articulations](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Articulations.html)
- Forum reports, which are anecdotal: break-force attributes on robot finger joints "did not seem to have any influence", and a Franka finger joint detached even with an infinite break force, which a moderator linked to a possible known issue in Isaac Sim 4.5 — [NVIDIA forum: humanoid hand](https://forums.developer.nvidia.com/t/humanoid-hand-explodes-on-collision/359794); [NVIDIA forum: Franka finger](https://forums.developer.nvidia.com/t/franka-finger-joint-detaches-from-hand-during-grasping/335580)

**(e) Load measurement**
- Maximal joints: after `fetchResults()`, call `joint->getConstraint()->getForce(force, torque)`. The result is in the world frame and updates only while the actors are awake. Drive force is excluded — [PhysX 5.6.1 Joints](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Joints.html)
- Articulations: `PxArticulationCacheFlag::eLINK_INCOMING_JOINT_FORCE` gives each link's incoming joint wrench in the joint frame, averaged over the step. The older `eJOINT_SOLVER_FORCES` is deprecated "because its reported forces are incorrect" — [PhysX 5.6.1 Articulations](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Articulations.html)
- Isaac Sim 6.2.0 (`isaacsim.core.experimental.prims.Articulation`): `get_link_incoming_joint_force()` returns force and torque of shape `(N, L, 3)` each and "can mimic a force-torque sensor when read from a fixed joint". `get_dof_projected_joint_forces()` returns the effort projected onto each DOF. The values are those of "the joint connecting the child link to the parent link" — [Isaac Sim 6.2 Articulation joint sensors](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/sensors/isaacsim_sensors_physics_articulation_force.html)
- API naming by version: Isaac Sim 5.x documented `get_measured_joint_forces` (6-D spatial force per joint) and `get_measured_joint_efforts`. The 4.0 docs deprecated `get_force_sensor_forces()` — [Isaac Sim 5.1 docs](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/sensors/isaacsim_sensors_physics_articulation_force.html); [Isaac Sim 4.0 docs](https://docs.isaacsim.omniverse.nvidia.com/4.0.0/features/sensors_simulation/isaac_sim_sensors_physics_articulation_force.html)
- Users report joint force readings that are "unreasonably high" compared with the real setup — [NVIDIA forum](https://forums.developer.nvidia.com/t/the-forces-read-with-the-joint-force-sensor-are-unreasonably-high/285425)
- Isaac Lab `ContactSensorCfg` measures **contact** (not joint) forces: `net_forces_w`, plus a per-partner `force_matrix_w` when `filter_prim_paths_expr` is set (many-to-one filtering only). Isaac Lab 3.x docs mention PhysX 6.2+, Newton and OvPhysX backends and split the matrix into `normal_force_matrix_w` / `friction_force_matrix_w` — [Isaac Lab 3.0 contact sensor](https://isaac-sim.github.io/IsaacLab/v3.0.0/source/concepts/sensors/contact_sensor.html); [Isaac Lab 2.2 contact sensor](https://docs.nvidia.com/isaaclab/2.2/overview/contact-sensor.md)

### Inferences
- **A breakable bolt in Isaac Sim must be a maximal joint**: a `FixedJoint` between two rigid bodies that are not one articulation, or a joint with `excludeFromArticulation=true`, with `physics:breakForce/breakTorque` set. A fixed joint inside an articulation is a reduced-coordinate `eFIX` joint, which PhysX does not break. This likely explains the forum reports of break force "having no influence" on robot finger joints.
- A compliant bolted interface (a bushing) is a D6 joint whose 6 axes are left free (or limited) with acceleration- or force-type drives targeting zero offset. Axes that should stay stiff are simply locked.
- An approximate screw can be made from a revolute joint plus a prismatic joint on an intermediate body, coupled by a PhysX gear/rack-and-pinion or a mimic joint (gear ratio = 2π/pitch). This is a composition, not a native joint.

### Gaps
- The exact USD attribute names for drive stiffness, damping and maxForce (likely `drive:<dof>:physics:stiffness`, etc.) were not spelled out in the overview page I read.
- I did not determine whether Isaac Lab 3.x on the Newton backend supports breakable joints or screw joints. The Omniverse ext_physics joints page returned HTTP 403.
- The units of `physics:breakForce` follow the stage's mass/length units; the overview did not state them.

## Drake

### Takeaway
Drake offers a rigid `WeldJoint` (tree, reduced coordinates; `WeldFrames`) or a SAP `AddWeldConstraint` (loop-closing). Compliance comes from `LinearBushingRollPitchYaw` (a 6-axis linear spring-damper force element) or from a finite-stiffness `AddDistanceConstraint`. Drake has a native `ScrewJoint` with `screw_pitch` in m/rev, added in v0.32.0 (July 2021) and extended in v1.10.0. No break-threshold mechanism was found. Loads are read from `get_reaction_forces_output_port()` (one `SpatialForce` per joint) or the bushing's `CalcBushingSpatialForceOnFrameA/C`.

### Cited Findings
**(a) Rigid connection**
- `WeldFrames(frame_on_parent_F, frame_on_child_M, X_FM = Identity())` returns a `WeldJoint` with the relative pose X_FM — [MultibodyPlant docs](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_multibody_plant.html)
- `AddWeldConstraint(body_A, X_AP, body_B, X_BQ)` keeps frame P on A coincident with Q on B. Discrete plants use SAP; continuous plants can use CENIC (which needs `SetUseSampledOutputPorts(true)` before `Finalize()`). The other SAP-supported constraints are `AddBallConstraint`, `AddDistanceConstraint` and `AddCouplerConstraint` — [MultibodyPlant docs](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_multibody_plant.html)

**(b) Compliance**
- `LinearBushingRollPitchYaw(frameA, frameC, torque_stiffness_constants [N·m/rad], torque_damping_constants [N·m·s/rad], force_stiffness_constants [N/m], force_damping_constants [N·s/m])`: a massless spring-damper with diagonal stiffness/damping. Torques are linear in the roll-pitch-yaw angles and their rates, and the model is described as "quasi-symmetric". It "is often used to approximate ideal joints (revolute, prismatic, ball-and-socket, weld)". The docs say to "consider a penalty method if you want a bushing to substitute for a 'hard' constraint" and warn that "a stiffer bushing usually increases numerical integration time". Constants are estimated from static experiments or FEA, and the damping is chosen from a target damping ratio. The force is computed near gimbal lock (pitch ≈ π/2) throws. The parameters can be changed per context via `Set{Torque,Force}{Stiffness,Damping}Constants`. The energy and power calculations are not implemented — [LinearBushingRollPitchYaw](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_linear_bushing_roll_pitch_yaw.html)
- `AddDistanceConstraint(body_A, p_AP, body_B, p_BQ, distance, stiffness = infinity, damping = 0.0)`: the stiffness defaults to infinite (hard), and a finite value makes the constraint soft — [MultibodyPlant docs](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_multibody_plant.html)
- Hydroelastic contact is compliant contact for "nominally rigid" bodies. Shapes are tagged `compliant_hydroelastic` / `rigid_hydroelastic`, with `hydroelastic_modulus` (Pa), `hunt_crossley_dissipation` (s/m) and `mesh_resolution_hint`. SAP uses `relaxation_time` (Kelvin–Voigt damping) and ignores Hunt–Crossley — [Drake hydroelastic user guide](https://drake.mit.edu/doxygen_cxx/group__hydroelastic__user__guide.html)

**(c) Screw joint**
- `ScrewJoint(name, frame_on_parent, frame_on_child, double screw_pitch, double damping)` uses the z axis by default; an overload takes `const Vector3<double>& axis`. It has one DOF (rotation θ coupled to translation z). `screw_pitch` is in **meters per revolution**, may be negative, and zero makes the joint behave as revolute. `damping` is rotational viscous damping in N·m·s/rad, and negative values throw. Accessors: `get_translation`, `get_rotation`, `set_translation`, `set_rotation`, `get_translational_velocity`, `get_angular_velocity`, `screw_pitch()`, `screw_axis()`, `GetDamping/SetDamping`, `set_default_translation`, `set_default_rotation`. `type_name()` returns `"screw"`. Limits use the base `Joint::set_position_limits` etc. — [ScrewJoint docs](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_screw_joint.html)
- Added in Drake **v0.32.0** ("Add screw mobilizer (#15104)", "Add screw joint (#15105)"); the binaries of that release are dated 20210714 — [Drake v0.32.0 release notes](https://drake.mit.edu/release_notes/v0.32.0.html)
- v1.10.0 added the axis-vector constructor (#18019), SDFormat parsing of screw joints (#18127) and a Python binding (#18049), and fixed the spatial-velocity calculation (#18019). This is per a search-result summary of the notes — [Drake v1.10.0 release notes](https://drake.mit.edu/release_notes/v1.10.0.html)
- `AddCouplerConstraint(joint0, joint1, gear_ratio, offset)` enforces q₀ = ρ·q₁ + Δq between two single-DOF joints, i.e. a gear-type coupling — [MultibodyPlant docs](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_multibody_plant.html)

**(d) Breaking**
- None of the pages read (MultibodyPlant constraint section, ScrewJoint, LinearBushingRollPitchYaw) documents a force/torque break threshold — [MultibodyPlant docs](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_multibody_plant.html)

**(e) Load measurement**
- `get_reaction_forces_output_port()` "reports joint reaction forces as an abstract-valued output port" holding `std::vector<SpatialForce<T>>` with one entry per joint. On discrete plants it is sampled by default; `SetUseSampledOutputPorts()` switches it to live — [MultibodyPlant docs](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_multibody_plant.html)
- Bushing loads come from `CalcBushingSpatialForceOnFrameC` (moment + force on C) and `CalcBushingSpatialForceOnFrameA` (the negated quantities on A) — [LinearBushingRollPitchYaw](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_linear_bushing_roll_pitch_yaw.html)

### Inferences
- `WeldJoint` is a reduced-coordinate joint with zero constraint drift. Its load appears in the reaction-forces port, which makes it a natural virtual F/T sensor for a bolted interface. For break behaviour a user must monitor that port and rebuild or switch the model, for example by swapping to a bushing whose stiffness is set to zero in the context, since the bushing constants are context parameters.
- The bushing's diagonal, roll-pitch-yaw formulation cannot represent cross-coupled stiffness (e.g. a bolted flange's coupled bending/shear). Chrono's `ChLoadBodyBodyBushingGeneric` (full 6×6) can.

### Gaps
- The frame and sign convention of the reaction-force entries were not confirmed. From memory the entry is the spatial force on the child body at the joint's child frame, but I did not verify this in the docs.
- I did not confirm whether SAP constraints (e.g. `AddWeldConstraint`) report their forces through `get_reaction_forces_output_port` or need another query, nor whether constraints can be deactivated at runtime (which would emulate breaking).
- The v1.27/v1.30 notes list `ScrewJoint::damping()` in conflicting sections (a deprecation vs. an addition); not resolved — [v1.27.0](https://drake.mit.edu/release_notes/v1.27.0.html), [v1.30.0](https://drake.mit.edu/release_notes/v1.30.0.html)

## Project Chrono

### Takeaway
Chrono has the richest built-in fastener vocabulary of the open-source engines. Rigid connections are `ChLinkMateFix` (preferred) or `ChLinkLockLock`. Compliant ones are `ChLinkBushing` (Mount = 6 compliant DOF, Spherical = 3) and `ChLoadBodyBodyBushingGeneric` (full 6×6 K and D, with cross-coupling, stiff Jacobians for implicit solvers). The helical joint is `ChLinkLockScrew` (`SetThread`/`GetThread`). Links have `IsBroken()`/`SetBroken()`, but breaking is user-triggered. Reactions come from `GetReaction1()/GetReaction2()`, which return a `ChWrenchd` in the link frames. Chrono::FEA can attach beams or solids to bodies when the bolt itself has to deform.

### Cited Findings
**(a) Rigid connection**
- The quick reference lists `ChLinkMateFix / ChLinkLockLock` (6 constrained DOF); ChLinkLockLock "can also impose a motion between bodies". "The ChLinkMate version should be preferred, in general" because it is more efficient; ChLinkLock classes are more flexible and support limits. Reaction forces and axis directions are computed with respect to the link's reference (master) marker — [Chrono links reference](https://api.projectchrono.org/links.html)

**(b) Compliance**
- `ChLinkBushing` is "linear compliance, with an optional spherical joint" (6|3 DOF). `Type::Mount` gives 6 compliant DOF and `Type::Spherical` gives 3. The signature is `Initialize(body1, body2, const ChFrame<>& frame, const ChMatrix66d& K, const ChMatrix66d& R)`, and `GetForce()` / `GetTorque()` return the current bushing force and torque. It derives from `ChLinkLock` — [ChLinkBushing](https://api.projectchrono.org/classchrono_1_1_ch_link_bushing.html); [links reference](https://api.projectchrono.org/links.html)
- `ChLoadBodyBodyBushingGeneric(body A, body B, abs_application frame, 6×6 stiffness, 6×6 damping)`, with the matrices local to the application frame. Unlike `ChLoadBodyBodyBushingMate` / `ChLoadBodyBodyBushingSpherical`, it "can represent coupled effects, by using extra-diagonal terms in [K] and/or [D]". The load is flagged stiff so that `InjectKRMmatrices` provides Jacobians to implicit solvers (6.0.0 docs); 9.0 uses `ChMatrix66d` — [current docs](https://api.projectchrono.org/classchrono_1_1_ch_load_body_body_bushing_generic.html); [6.0.0 docs](https://api.projectchrono.org/6.0.0/classchrono_1_1_ch_load_body_body_bushing_generic.html); [9.0.0 docs](https://api.projectchrono.org/9.0.0/classchrono_1_1_ch_load_body_body_bushing_generic.html)
- `ChLinkTSDA` (translational spring-damper-actuator) and `ChLinkRSDA` (rotational) accept custom force functors — [links reference](https://api.projectchrono.org/links.html)
- FEA variants exist for node–body bushings, e.g. `ChLoadNodeXYZRotBodyBushingGeneric` — [9.0.0 docs](https://api.projectchrono.org/9.0.0/classchrono_1_1fea_1_1_ch_load_node_x_y_z_rot_body_bushing_generic.html)

**(c) Screw joint**
- `ChLinkLockScrew` is a "screw joint between two rigid bodies… able to couple translation and rotation". It has `GetThread()` / `SetThread(double)` and `GetTransmissionRatio()` / `SetTransmissionRatio(double)`, with a protected `tau` ("transmission coeff") — [ChLinkLockScrew](https://api.projectchrono.org/classchrono_1_1_ch_link_lock_screw.html)
- Related couplers: `ChLinkMateRackPinion`, `ChLinkLockGear` and `ChLinkLockPulley` (1 constrained DOF each) — [links reference](https://api.projectchrono.org/links.html)

**(d) Breaking**
- `IsBroken()` (from `ChLinkBase`) "tells whether the link is broken from excessive pulling or pushing". `SetBroken(bool)` (from `ChLinkLock`) lets "a third-party software" set the status. `IsActive()` reports whether the link is included in the solver — [ChLinkLockScrew (inherited members)](https://api.projectchrono.org/classchrono_1_1_ch_link_lock_screw.html)

**(e) Load measurement**
- `GetReaction1()` returns the force and torque on body 1 in link frame 1, and `GetReaction2()` those on body 2 in link frame 2, as a `ChWrenchd` — [ChLinkLockScrew](https://api.projectchrono.org/classchrono_1_1_ch_link_lock_screw.html); [ChLinkBushing](https://api.projectchrono.org/classchrono_1_1_ch_link_bushing.html)

**FEA bolts / beams**
- `ChLinkNodeFrame` joins a `ChNodeFEAxyz` node to a `ChBodyFrame`; translations are locked by default and can be released per axis. `ChLinkNodeSlopeFrame` constrains the direction of a `ChNodeFEAxyzD` node, and `ChLinkBeamIGAFrame` lets an IGA beam slide relative to a body — [Chrono FEA constraints](https://api.projectchrono.org/group__fea__constraints.html); [ChLinkNodeFrameGeneric](https://api.projectchrono.org/classchrono_1_1fea_1_1_ch_link_node_frame_generic.html)
- On the forum, a beam end is clamped with a `ChLinkMateGeneric` between the node frame and a body, all 6 DOF locked. One user reported HHT step-size failures (Dec 2025) when a rigid link joined a lumped mass to a cantilever beam end. No Chrono bolt-preload element was found — [Chrono forum: rigid link to beam](https://groups.google.com/g/projectchrono/c/lpAbkNUja9o); [Chrono forum: beam BCs](https://groups.google.com/g/projectchrono/c/ZgupvjaKfFg)

### Inferences
- A breakable bolt in Chrono is a `ChLinkMateFix` or `ChLinkLockLock` whose `GetReaction2()` user code checks every step, calling `SetBroken(true)` (or deactivating the link) past a threshold. No automatic threshold parameter is documented.
- `ChLoadBodyBodyBushingGeneric` is the closest open-source analogue to an Adams-style 6×6 bushing for bolted-joint stiffness, including off-diagonal coupling.
- A preloaded flexible bolt could be an Euler/IGA beam (the shank) tied to the clamped bodies with node–frame links. Preload would need to be applied by the user (e.g. thermal strain or an initial offset); this is not documented.

### Gaps
- The units and semantics of `SetThread` (m/rev vs. m/rad) and how it relates to `SetTransmissionRatio` are not documented on the class page.
- I did not confirm whether the older `Get_react_force()` name (pre-9.0 API) still exists. The current docs show `GetReaction1/2`.
- I did not find a `ChLoadBodyBodyBushingPlastic` doc page.

## SOFA Framework

### Takeaway
SOFA is FEM-first. A "fastened" connection is expressed with Lagrangian constraints (`BilateralLagrangianConstraint`, which needs `FreeMotionAnimationLoop` + a constraint solver + `ConstraintCorrection`), projective `AttachConstraint`, or mappings (a `RigidMapping` from a rigid frame to FEM points). No dedicated screw joint, break-threshold mechanism or bolt example was found.

### Cited Findings
- `BilateralLagrangianConstraint` is a holonomic equality constraint between two bodies, "suited for attachment cases or sliding joints". For Vec3 it imposes x1(i) − x2(j) = 0. It requires `FreeMotionAnimationLoop`, a constraint solver (the examples use `BlockGaussSeidelConstraintSolver`) and a `ConstraintCorrection` per object (`LinearSolverConstraintCorrection`). Data: `first_point`, `second_point`, `rest_vector`, `keepOrientationDifference` (rigids only), `activate`. It is templated for `Rigid3d` and `Vec3d` — [SOFA docs: BilateralLagrangianConstraint](https://sofa-framework.github.io/doc/components/constraint/lagrangian/model/bilaterallagrangianconstraint)
- The community attaches a rigid plate to an FEM body as `[Rigid] <- RigidMapping -> [Vec3d points] <- AttachConstraint -> [FEM Vec3d]`. Reported pitfalls are AttachConstraint not working when Vec3d and Rigid3d objects are mixed, and BoxROI not attaching several points in one constraint. These are search-result summaries of forum threads; I did not verify which thread said which — [SOFA forum](https://www.sofa-framework.org/?p=15215); [SOFA forum](https://www.sofa-framework.org/?p=17391)

### Inferences
- In SOFA a bolt is naturally modelled as FEM: a tetrahedral or beam bolt mapped to the clamped parts, with compliance coming from the material model rather than from a joint parameter. Load is read from the constraint impulses (λ) via the constraint solver, or as internal FEM stress.

### Gaps
- I did not find documentation on reading λ (constraint forces) from `BilateralLagrangianConstraint`, nor any SOFA screw/helical constraint, breakable constraint or bolt/fastener tutorial. The searches returned nothing bolt-specific.

## MATLAB Simscape Multibody and MSC Adams

### Takeaway
Simscape Multibody has dedicated blocks for every role: `Weld Joint` (0 DOF), `Bushing Joint` (3 prismatic + 3 revolute primitives with linear spring/damper per primitive), and `Lead Screw Joint` (1 DOF, `Lead` + `Direction`). All of them can output constraint force/torque (`fc`, `tc`) and total force/torque (`ft`, `tt`). Adams-style practice models bolted joints as BUSHING force elements: a linear diagonal 6×6 K and C, plus a preload in the J marker frame; FIELD or GFORCE is used for coupled or nonlinear stiffness. No breaking feature was found for either tool.

### Cited Findings
- **Simscape Weld Joint**: "a joint with zero degrees of freedom". Composite Force/Torque Sensing outputs `fc` (constraint force, N), `tc` (constraint torque, N·m), `ft` (total force) and `tt` (total torque). Direction is `Follower on Base` (default) or `Base on Follower`, and the Resolution Frame is `Base` or `Follower` — [MathWorks Weld Joint](https://www.mathworks.com/help/sm/ref/weldjoint.html)
- **Simscape Bushing Joint**: 3 translational + 3 rotational DOF in sequence, so gimbal lock is possible. Each primitive (Px, Py, Pz, Rx, Ry, Rz) has Internal Mechanics `Equilibrium Position`, `Spring Stiffness` and `Damping Coefficient`, all defaulting to 0 ("strictly linear"). Optional smoothed limits per primitive (Bound, Spring Stiffness, Damping Coefficient, Transition Region Width). Actuation: Force/Torque `None` / `Provided by Input` / `Automatically Computed`. Sensing covers per-primitive position, velocity, acceleration and limit forces, plus the composite `fc`, `tc`, `ft`, `tt`. Modes: `Normal`, `Locked`, `Disengaged`, `Provided by Input` — [MathWorks Bushing Joint](https://www.mathworks.com/help/sm/ref/bushingjoint.html)
- **Simscape Lead Screw Joint**: 1 DOF coupling rotation and translation along the base z-axis. `Direction` is `Right-Hand` (default) or `Left-Hand`; `Lead` defaults to `1 mm/rev`. It supports position/velocity state targets (based on Translation or Rotation). Outputs: q, w, b (rotation), p, v, a (translation), and the composite `fc`, `tc`, `ft`, `tt`. It has the same Mode options — [MathWorks Lead Screw Joint](https://www.mathworks.com/help/sm/ref/leadscrewjoint.html)
- **Adams-style BUSHING** (as documented by Altair MotionSolve, which reads Adams datasets): a linear force and torque between markers I and J, with components in the J frame. Stiffness K / KT and damping C / CT are three non-negative values each (diagonal, no cross-coupling). FORCE / TORQUE preloads default to zero. Nonlinear behaviour needs `Force_Field` or `Force_Vector_TwoBody`. Altair notes its implementation is "slightly different" from Adams' — [Altair MotionSolve Force_Bushing](https://help.altair.com/hwsolvers/ms/topics/solvers/ms/xml-format_56.htm)
- Altair's solver-support table maps bushing forces onto Adams `GFORCE` (forces and moments on the I and J bodies) — [Altair bushing model supported solvers](https://help.altair.com/hwdesktop/altair_help/topics/tools/bushing_model_supported_solvers_r.htm)
- MotionView separates "compliant joints", "identical to bushings" (6-DOF relative motion), from non-compliant joints that are pure constraints — [Altair MotionView joints](https://help.altair.com/hwdesktop/hwx/topics/motionview/joints_r.htm)
- In an Abaqus paper (2012 SIMULIA conference) on a bushing connector plus a bolt joint in a suspension, the bolt pretension is always a preceding analysis step. The bolt can be modelled with beam + gap elements or with solid elements — [3DS paper](https://www.3ds.com/assets/invest/2023-11/bushing-connector-suspension-modeling-12.pdf)

### Inferences
- In Simscape, a "bolted joint" that should report its load is a Weld Joint with `fc`/`tc` sensing. A compliant joint is a Bushing Joint with per-axis stiffness, and a threaded drive is a Lead Screw Joint. A break would be emulated with the `Provided by Input` mode switching to `Disengaged` when the sensed force exceeds a threshold, via a Simulink comparator. That is inferred from the documented mode port; no break feature exists.

### Gaps
- **No primary Hexagon/MSC Adams documentation was retrieved.** The BUSHING, FIELD and GFORCE details come from Altair's Adams-compatible documentation. Adams' own bolted-joint guidance (e.g. flexible-body MNF bolts, Adams/Machinery fastener modules) was not found.
- The Simscape release that introduced the Lead Screw Joint was not established.

## Genesis, RaiSim, Webots, CoppeliaSim

### Takeaway
- **Genesis**: runtime `add_weld_constraint` (6-DOF freeze of the current relative pose) and, notably, `add_screw_constraint(link1, link2, axis, pitch, pos, limit, frictionloss)`, an explicit bolt/nut helical equality constraint. No break threshold was found.
- **RaiSim**: `World::joinObjects` with `Joint::FIXED` merges bodies (exact, generalized coordinates). Runtime joints (`addRuntimeJoint`, Type Fixed/Ball/Hinge/Slider) have `breakForce`/`breakTorque`, `isBroken()` and `getForce()/getTorque()`.
- **Webots**: the `Connector` node has `tensileStrength`/`shearStrength` (N) break limits.
- **CoppeliaSim**: a native screw joint (lead parameter). Force sensors act as rigid links that measure 6-axis loads and can be broken on threshold triggers.

### Cited Findings
**Genesis**
- `add_weld_constraint(link1_idx, link2_idx, envs_idx=None)`, `delete_weld_constraint(...)`, `get_weld_constraints(...)` — [Genesis rigid_solver API](https://genesis-world.readthedocs.io/en/latest/api_reference/engine/solvers/rigid_solver.html)
- A weld freezes all 6 DOF at the relative pose at the instant it is added. It is called via `scene.sim.rigid_solver` after `scene.build()` and is per-environment through `envs_idx`. The dynamic-constraint pool is fixed in size: a weld added when the pool is full is ignored with a warning. Equality constraints are solved with contacts "the way MuJoCo does" (search-result summary) — [Genesis constraints guide](https://genesis-world.readthedocs.io/en/latest/user_guide/robot_control/constraints.html); [Genesis rigid constraint model](https://genesis-world.readthedocs.io/en/latest/user_guide/theory/rigid_collision/rigid_constraint_model.html)
- `add_screw_constraint(link1_idx, link2_idx, axis, pitch, pos=None, limit=None, frictionloss=0.0, envs_idx=None)` makes link2 (e.g. the nut) "screw along an axis attached to" link1 (e.g. the bolt), starting from the current relative pose. Collisions between the two are disabled while it holds. `pitch` is meters per full turn (0 → revolute, ∞ → prismatic); `limit` is the travel range from the current pose; `frictionloss` is the dry friction torque about the axis. Also `delete_screw_constraint` — [Genesis rigid_solver API](https://genesis-world.readthedocs.io/en/latest/api_reference/engine/solvers/rigid_solver.html)
- The docs disagree on the count of equality types: one latest page says four types (including screw), another says three. v1.2.1 documents connect (3-DOF) and weld — [Genesis constraints guide](https://genesis-world.readthedocs.io/en/latest/user_guide/robot_control/constraints.html); [Genesis v1.2.1 constraints](https://genesis-world.readthedocs.io/en/v1.2.1/user_guide/getting_started/constraints.html)
- Load readout: `get_dofs_force(...)`, `get_dofs_actuator_force(...)` and `get_dofs_control_force`. No dedicated constraint-force getter is listed — [Genesis rigid_solver API](https://genesis-world.readthedocs.io/en/latest/api_reference/engine/solvers/rigid_solver.html)

**RaiSim**
- `World::joinObjects()` "connects two objects with a joint and replaces them with one articulated system". `Joint::type` is FIXED, REVOLUTE, PRISMATIC or SPHERICAL. FIXED merges the child into the parent body, with "no position error, no stiffness to tune, and costs no extra solver work". Joint springs (`stiffness`, `springMount`) exist; related calls are `World::detachJoint()` and `ArticulatedSystem::getLoopJointNames()` — [RaiSim Joining Objects](https://raisim.com/sections/ArticulatedJoins.html)
- Runtime joints, created with `world.addRuntimeJoint(...)` using `RuntimeJoint::Attachment` and `RuntimeJoint::Properties`, connect rigid objects or links (even across robots) between steps. Types: Fixed, Ball, Hinge, Slider. Their impulses are solved together with contacts. `breakForce` / `breakTorque` default to infinity; the joint breaks when the solved force or couple exceeds the threshold, stays latched until `resetBreakage()`, and `isBroken()` reports it. The breaking step still applies its impulse. `getForce()` / `getTorque()` give the load on endpoint A in world coordinates (B gets the opposite). `positionCorrection` defaults to 0.2, range [0, 0.3]. There is no stiffness/damping parameter — [RaiSim Runtime joints](https://raisim.com/sections/RuntimeJoints.html)
- Closed loops are pin constraints (3-axis) or 1–2-axis equality constraints, declared in URDF `<constraints>`, MJCF `<equality><connect>`, or USD joints with `physics:excludeFromArticulation`. A USD fixed loop joint becomes three pins. Softness is limited to `World::setERP` (default 1.5; correction clamp(0.2·erp, 0, 0.3)/Δt). Loop impulses are in `World::getContactProblem()` entries of rank `PROJECTED_PIN_CONSTRAINT` (`imp_i`; divide by dt for force) — [RaiSim Closed-Loop Systems](https://raisim.com/sections/articulated_system/ClosedLoopSystems.html)
- A RaiSim "body" is one or more links rigidly connected via fixed joints — [RaiSim ArticulatedSystem](https://raisim.com/sections/ArticulatedSystem.html)

**Webots**
- `Connector` fields: `type` (symmetric/active/passive), `isLocked`, `autoLock`, `unilateralLock`, `unilateralUnlock`, `distanceTolerance` (0.01 m), `axisTolerance` (0.2 rad), `rotationTolerance` (0.2 rad), `numberOfRotations` (4), `snap`. **`tensileStrength`** (N, default -1 = never breaks) is the maximum pull along −x; **`shearStrength`** (N, default -1) is the maximum sliding force in the yz-plane. If both connectors are locked their values are summed. "When the tensile force exceeds the tensile strength, the link breaks." When linked, the bodies "keep a constant distance and orientation" — [Webots Connector reference](https://github.com/cyberbotics/webots/blob/master/docs/reference/connector.md)

**CoppeliaSim**
- Joint types are revolute, prismatic, **screw** and spherical. A screw has one DOF: "A lead parameter defines the amount of translation for a full rotation" — [CoppeliaSim Joints](https://manual.coppeliarobotics.com/en/joints.htm)
- Dynamic joint control modes: Free, Force/torque (`joint.dynamics.targetForce`), Velocity, Position, **Spring-damper** (`joint.dynamics.springDamper`) and Custom (callback), selected via `joint.dynamics.ctrlMode` — [CoppeliaSim Joint dynamics](https://manual.coppeliarobotics.com/en/jointDynamicsProperties.htm)
- A **force sensor** "acts as a rigid connection between two shapes" and measures 3 forces and 3 torques (`forceSensor.dynamics.force`, `torque`, `filteredForce`, `filteredTorque`). It can be "broken" during simulation by detaching from its parent, on a force/torque threshold or user conditions. Joints, by contrast, measure only along or about their z-axis — [CoppeliaSim Force sensors](https://manual.coppeliarobotics.com/en/forceSensors.htm)
- Trigger settings: `forceSensor.dynamics.forceThreshold` / `forceThresholdEnabled`, `torqueThreshold` / `torqueThresholdEnabled`, and `consecutiveViolationsToTrigger`. A trigger calls the trigger callback, where one can e.g. "break the force sensor". A filter (sample size; average or median) reduces jitter — [CoppeliaSim Force sensor properties](https://manual.coppeliarobotics.com/en/forceSensorPropertiesDialog.htm)
- Supported engines: Bullet, ODE, MuJoCo, Vortex, Newton. Bullet and ODE often need mass/inertia balancing, while MuJoCo, Vortex and Newton tolerate realistic values. Consecutive dynamically enabled joints are supported only with MuJoCo (other engines need auxiliary masses) — [CoppeliaSim Physics engine differences](https://manual.coppeliarobotics.com/en/physicsEngineDifferences.htm)
- A forum answer (older version) says joints are modelled as constraints in most engines except MuJoCo — [CoppeliaSim forum](https://forum.coppeliarobotics.com/viewtopic.php?p=40427)

### Inferences
- Webots and CoppeliaSim are the two engines whose *native* breakable connector is named after the failure physics. Webots separates tensile from shear strength, which maps directly onto bolt tension vs. joint slip. CoppeliaSim uses a magnitude threshold with a consecutive-violation debounce.
- Genesis's screw constraint is the only GPU-parallel engine here with a documented helical constraint. It is a kinematic stand-in for threading (no thread contact) and a pointer for the nut-bolt RL topic covered elsewhere.

### Gaps
- Genesis: the version that introduced `add_screw_constraint` and whether weld/screw constraints have tunable softness (solref/solimp-style) were not found; the latest constraints guide page could not be fetched in full.
- Webots: whether it has a helical joint (HingeJoint/SliderJoint only, as far as I know) was not verified, nor how Connector forces can be read.
- CoppeliaSim: which engines support the screw joint in dynamic mode was not found. Also unverified: whether force sensors still break automatically (older behaviour) or only through the trigger callback in the current version, and the exact name of the break API (historically `sim.breakForceSensor`).
- RaiSim: the version (RaiSim 2.x?) in which runtime joints with break thresholds appeared is not stated on the page.

## Stability and accuracy pitfalls of stiff fastened constraints (cross-engine)

### Takeaway
Maximal-coordinate (solver-enforced) fixed joints drift, go spring-like and jitter. The causes are large mass ratios, too few solver (position) iterations, large timesteps and timestep-dependent ERP. Reduced-coordinate welds (URDF fixed joints, PhysX articulation `eFIX`, Drake `WeldJoint`, RaiSim `joinObjects` FIXED) avoid drift but cannot break. Compliant bushings trade accuracy for stiffness-limited timesteps. Breaking thresholds expressed as impulses (Bullet) are timestep-dependent.

### Cited Findings
- PhysX remedies for unstable jointed objects: enable TGS; raise position iterations; take N substeps of dt/N with 1 iteration ("can be an expensive solution"); duplicate constraints in interleaved ABCDABCD order; add extra distance constraints; use `PxJoint::setInvMassScale()` / `setInvInertiaScale()`; compute the inertia with inflated mass and then set the true mass — [PhysX 5.6.1 Best Practices](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/BestPractices.html)
- PhysX joint mass/inertia scaling is "fundamentally nonphysical": momentum may not be conserved, energy may increase, and the **reported joint force may be incorrect**. Joints are solver-enforced and can drift — [PhysX 5.6.1 Joints](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Joints.html)
- PhysX articulation drives are implicit (stable at high gains), but stiff drives combined with mimic joints, limits or contacts may be unstable. Mimic joints may need many position iterations — [PhysX 5.6.1 Articulations](https://nvidia-omniverse.github.io/PhysX/physx/5.6.1/docs/Articulations.html)
- PyBullet: the ERPs are related to the timestep and must be retuned when it changes — [PyBullet Quickstart Guide](https://docs.google.com/document/d/10sXEhzFRSnvFcl3XxNGhnD4N2SedqwdAvK3dsihxVUA). A dynamically created fixed constraint was reported to behave like a spring; the advice was to use a URDF fixed joint (search summary) — [pybullet forum](https://pybullet.org/Bullet/phpBB3/viewtopic.php?p=42368)
- Bullet 6DoF-Spring2 auto-limits stiffness and damping (`limitIfNeeded=true`) to prevent blow-up, so a user-specified "bolt stiffness" may silently not be the stiffness simulated — [btGeneric6DofSpring2Constraint.h](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btGeneric6DofSpring2Constraint.h)
- Drake bushing: stiffer means slower integration, and the force computation throws near gimbal lock (pitch ≈ π/2) — [Drake LinearBushingRollPitchYaw](https://drake.mit.edu/doxygen_cxx/classdrake_1_1multibody_1_1_linear_bushing_roll_pitch_yaw.html)
- Simscape Bushing Joint: sequential rotations are prone to gimbal lock — [MathWorks Bushing Joint](https://www.mathworks.com/help/sm/ref/bushingjoint.html)
- CoppeliaSim: Bullet and ODE need mass/inertia balancing, and chains of consecutive dynamic joints work only on MuJoCo — [CoppeliaSim Physics engine differences](https://manual.coppeliarobotics.com/en/physicsEngineDifferences.htm)
- RaiSim: generalized-coordinate joins have "no position error". Runtime joints correct at most 30% of the position error per step (`positionCorrection` ≤ 0.3) — [RaiSim Joining Objects](https://raisim.com/sections/ArticulatedJoins.html); [RaiSim Runtime joints](https://raisim.com/sections/RuntimeJoints.html)
- Chrono: HHT step-size failures were reported with a rigid link attached to a flexible beam end, while the static solve worked — [Chrono forum](https://groups.google.com/g/projectchrono/c/lpAbkNUja9o)
- Isaac Sim: users report unreasonably high joint-force readings and stale reads before the physics simulation view exists — [NVIDIA forum](https://forums.developer.nvidia.com/t/the-forces-read-with-the-joint-force-sensor-are-unreasonably-high/285425)

### Inferences — comparison matrix (each cell is drawn from the findings above)

| Engine | (a) Rigid fastened | (b) Compliant | (c) Screw/helical joint | (d) Break at threshold | (e) Load readout |
|---|---|---|---|---|---|
| PyBullet / Bullet | URDF fixed joint; `createConstraint(JOINT_FIXED)`; `btFixedConstraint` | `btGeneric6DofSpring2Constraint` springs; ERP/CFM via `setParam` | None (gear constraint only) | Bullet C++ `setBreakingImpulseThreshold` (impulse); not found in pybullet | `getConstraintState`; `enableJointForceTorqueSensor`+`getJointState`; `btJointFeedback` |
| Isaac Sim / PhysX / USD | `UsdPhysics.FixedJoint`/`PxFixedJoint`; articulation `eFIX` | D6 + `DriveAPI`/`PxD6JointDrive`; soft limits; compliant mimic | None (gear, rack-and-pinion only) | `physics:breakForce/breakTorque`, `setBreakForce`; **not for articulation joints** | `getConstraint()->getForce`; `get_link_incoming_joint_force()` (6.x); `eLINK_INCOMING_JOINT_FORCE` |
| Drake | `WeldJoint`/`WeldFrames`; SAP `AddWeldConstraint` | `LinearBushingRollPitchYaw`; soft `AddDistanceConstraint` | **`ScrewJoint`** (`screw_pitch` m/rev; since v0.32.0, 2021) | Not found | `get_reaction_forces_output_port`; `CalcBushingSpatialForceOnFrameA/C` |
| Chrono | `ChLinkMateFix`/`ChLinkLockLock` | `ChLinkBushing`; `ChLoadBodyBodyBushingGeneric` (6×6 coupled); TSDA/RSDA | **`ChLinkLockScrew`** (`SetThread`) | `IsBroken`/`SetBroken` (user-triggered) | `GetReaction1/2` (`ChWrenchd`); bushing `GetForce/GetTorque` |
| SOFA | `BilateralLagrangianConstraint`, `AttachConstraint`, `RigidMapping` | FEM material itself | Not found | Not found | Not found in docs read |
| Simscape | `Weld Joint` | `Bushing Joint` (per-primitive k, c) | **`Lead Screw Joint`** (`Lead`, `Direction`) | No; emulate via Mode `Disengaged` (inference) | `fc`, `tc`, `ft`, `tt` ports |
| Adams (via Altair docs) | Fixed joint (not researched) | BUSHING (diag. K, C, preload), FIELD/GFORCE | Not researched | Not found | Bushing force in J frame |
| Genesis | `add_weld_constraint` | Not found | **`add_screw_constraint`** (`pitch` m/turn) | Not found | `get_dofs_force` (no constraint-force getter) |
| RaiSim | `joinObjects` FIXED (merged); runtime Fixed joint | Joint springs; ERP only for constraints | Not found | Runtime joints `breakForce/breakTorque`, `isBroken` | `getForce/getTorque`; pin `imp_i` |
| Webots | `Connector` lock | Not found | Not verified | `tensileStrength`, `shearStrength` (N) | Not verified |
| CoppeliaSim | Force sensor as rigid link | Spring-damper joint mode | **Screw joint** (lead) | Force-sensor thresholds + consecutive violations, then break in callback | `forceSensor.dynamics.force/torque` (filtered) |

- An emulated break threshold set as an impulse must be scaled by dt (Bullet). PhysX, RaiSim and Webots compare forces, so their thresholds are timestep-independent by design.
- For a breakable bolt in GPU or robot-learning stacks, a maximal joint is required in PhysX/Isaac, RaiSim runtime joints, or a CoppeliaSim force sensor. Reduced-coordinate welds are exact but unbreakable.

### Gaps
- No quantitative mass-ratio limit (e.g. "keep below 10:1") was found in the official PhysX pages read; I did not cite one.
- No engine-specific guidance on bolt preload as a modelling feature was found, except Adams-style bushing preloads; for every other engine, preload would have to be modelled with an offset equilibrium or an applied force.
