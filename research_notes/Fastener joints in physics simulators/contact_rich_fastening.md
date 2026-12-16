# Contact-rich simulation of the fastening process (threading, screwing, inserting, nailing) in robotics simulators

Scope note: this file covers fastening simulated *as a contact problem* (thread geometry colliding with thread geometry, penetration of a nail into wood, etc.), and the simplified process models used when that is too expensive. Idealised joints (fixed/screw/breakable joints in individual engines) are covered elsewhere. State is as of 16 December 2026; dated items are marked. Where a figure came from a paper's PDF, the PDF URL is cited. Isaac Lab facts were read from the `main` branch of `isaac-sim/IsaacLab` at commit `ccdfc72` (committed 2026-12-15).

## 1. NVIDIA's line of work: Factory, IndustReal, AutoMate, FORGE, Isaac Lab, Newton

### Takeaway
NVIDIA's stack is the only one with a long, quantified record of simulating real threads (ISO-style M4–M20 nuts and bolts) at GPU scale. Factory (RSS 2022) does it with SDF collisions, contact reduction and a Gauss-Seidel solver in PhysX: 1,024 M4 nut-bolt pairs in real time on one GPU. IndustReal (RSS 2023), AutoMate (RSS 2024) and FORGE (2024/25) build on it. FORGE gave the first sim-to-real transfer of M16 nut threading (69% real success). As of December 2026, Isaac Lab ships the Factory, Forge and AutoMate tasks under `isaaclab_tasks.contrib`, plus a newer NIST task (from AlphaNIST, October 2026) that threads M4/M8/M12/M16 nuts on Newton/MuJoCo-Warp with SDF contacts. Isaac Sim 6.x documents hydroelastic contact for a nut and bolt, on Newton only.

### Cited Findings

**Factory (Narang et al., RSS 2022; arXiv submitted 7 May 2022)**
- Authors: Narang, Storey, Akinola, Macklin, Reist, Wawrzyniak, Guo, Moravanszky, State, Lu, Handa, Fox. Accepted to RSS 2022. The paper provides 60 part models, 3 robotic assembly environments and 7 robot controllers, and claims "simultaneous simulation of 1000 nut-and-bolt interactions" in real time or faster — [arXiv abs](https://arxiv.org/abs/2205.03532)
- Why threads are hard: real nuts and bolts have finite clearances, so they move in 6 DOF rather than along a helix. They show pathologies such as cross-threading and jamming. A nut-and-bolt mesh "may consist of 10k-50k triangles". The Factory models follow ISO 965 at maximum clearance, and thread roots are not modelled — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- Prior art the paper surveys, with its speeds:
  - FEM of one nut-bolt pair takes "~1-10 min" on CPU.
  - A hex bolt screwed into a threaded hole ran at 1/460 real time (6.0 h for 47 s).
  - An SPH-based quasi-static nut-and-bolt ran at 1/20 real time.
  - An IPC-based rigid method simulated a frictionless nut-and-bolt at 1/350 real time. In that comparison Bullet and MuJoCo showed instabilities, and Chrono and Houdini showed interpenetrations.
  - A configuration-space contact model ran one large M48 nut-and-bolt at 4× real time.
  - "the prior state-of-the-art was a single nut-and-bolt assembly at 1/20 real-time"
  
  — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- Earlier MuJoCo/robosuite and PyBullet assembly work, per Factory, was limited to large pegs and lap joints, with clearances of "0.5-10 mm" (MuJoCo/robosuite) or "~1 mm" (PyBullet). Factory set realistic clearances as its target, e.g. "~0.1 mm diametral clearance for a 4 mm peg" — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- SDF method: discrete voxel SDFs are generated from the triangle mesh at initialisation and stored as GPU 3D textures, giving trilinear-filtered O(1) lookups. Resolution is typically "256³ or greater". Contacts are generated one per triangle face, by projected gradient descent to the closest point. Detailed M4 nut-and-bolt meshes generate 16k contacts in under 1 ms — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- Why contact reduction is needed: each contact plus its constraints is about 160 bytes, so 16k contacts per M4 pair is about 2.5 MB per timestep. A Jacobi solver at Δt = 1/60 s needs 8 substeps and 64 iterations, about 76.8 GB/s of memory traffic, which allows only about 20 parallel nut-bolt pairs. Reducing to 300 contacts (2%) needs about 48 kB, and the Gauss-Seidel solver then needs 1 substep and 16 iterations, enough for over 1,000 assemblies in real time — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- Contact reduction runs entirely in GPU shared memory, by patches with a deepest-contact rule plus normal-similarity binning. It cuts the M4 nut-bolt contacts from 16k to 300. On an NVIDIA A5000, 1,024 assemblies run in real time: 11 ms to generate and reduce contacts plus 3 ms to solve — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- Table I/II (1,024 parallel envs unless noted, baseline Δt = 1/60 s):

  | Scene | Contacts per pair, before → after | Patches | Substeps / position iterations | Real time |
  |---|---|---|---|---|
  | M16 nut-and-bolt | 16,930 → 195 | 53 | 1 / 20 | 1219× |
  | Peg-in-hole | 576 → 46 | — | — | 5689× |
  | D-sub connector | 11,746 → 175 | — | 4 / 4 | 305× |
  | Gear assembly | 14,172 avg / 31,568 max → 83 | — | 4 / 4 | 102× |
  | Franka + M16 nut-and-bolt (128 envs) | 9,285 → 147 | — | 4 / 16 | 121× |

  In the M16 scene, friction is lowered to 0.05 so the nuts spin down the bolts under gravity. A 2e-6 m clearance is added for D-sub mating — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- RL nut-and-bolt (FrankaNutBoltEnv; M4, M8, M12, M16, M20 available). The task is split into three sub-policies:
  - Pick reached 100% success.
  - Place reached 98.4% success.
  - Screw (success = nut less than 1 thread from the bolt base) reached 85.6% over 1,024 episodes, after 4,096 gradient updates. It used an OSC controller with low gains and a 2-DOF action space (Z translation + yaw). The end-effector joint limit was removed to avoid regrasping.
  
  Pathologies in training were high-energy collisions with the bolt shank, roll-pitch misalignment at thread engagement, jamming, and gripper precession that made the nut slip. "collisions between the complex geometries of the nut and bolt remained stable during exploration" — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- Contact forces simulated during Screw were compared with human wrench-tightening forces from the DIM dataset: MMD 0.01269, against about 0.1–1.0 for less related tasks — [Factory PDF](https://arxiv.org/pdf/2205.03532)

**IndustReal (Tang et al., RSS 2023; arXiv submitted 26 May 2023)**
- Uses Factory in Isaac Gym, which "can solve contact dynamics between highly-complex geometries without simplification". Part clearances are realistic: ≤0.5–0.6 mm pegs/holes, at the upper bound of ISO 286, and 0.5 mm diametral clearance on the gearshafts — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)
- Baseline Factory-style rewards gave about 12% success for Insert policies, which motivated the new algorithms — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)
- SAPU (simulation-aware policy update): a GPU interpenetration checker samples N = 1000 points on the plug mesh, finds the maximum interpenetration depth, and filters and weights policy updates by it. "Filter and Weight" reached 84.9–87.6% success. Success was also scored counting only episodes with max interpenetration < 0.5 mm — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)
- SDF-based dense reward: the reward is the plug's surface points queried in the socket-aligned SDF. This reached 88.6% success and 96.6% engagement, against 1.8–54.2% for other reward formulations (chamfer distance was worst). SBC (sampling-based curriculum) moves to the next stage at 80% success and steps back below 10% — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)
- Results: 82–99% success in simulation over 265k trials, and 83–99% in the real world over 600 trials. The policy-level action integrator (PLAI) reduces steady-state error. Policies trained at 120 Hz were deployed at 60–100 Hz — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)
- IndustReal covers pegs, gears and NEMA connectors only. It has no threaded task — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)

**AutoMate (Tang et al., RSS 2024; arXiv 2407.08028)**
- 100 simulation-compatible, 3D-printable assemblies derived from an Autodesk assembly dataset. The method is assembly-by-disassembly (100 disassembly demos per assembly), RL with a DeepMimic-style imitation term, and DTW to select the closest demo. Generalists are trained by BC, then DAgger, then RL fine-tuning — [NVIDIA blog](https://developer.nvidia.com/blog/training-sim-to-real-transferable-robotic-assembly-skills-over-diverse-geometries); [arXiv](https://arxiv.org/abs/2407.08028); [RSS 2024](https://roboticsproceedings.org/rss20/p064.html)
- Specialists: about 80%+ simulated success on 80 assemblies and about 90%+ on 55. Real-world mean on 20 assemblies is 86.5%, "a drop of only 4.2%". The generalist reaches 80.4% in simulation on 20 assemblies and 84.5% in the real world — [NVIDIA blog](https://developer.nvidia.com/blog/training-sim-to-real-transferable-robotic-assembly-skills-over-diverse-geometries)
- The blog does not say that any AutoMate assembly is threaded. Its tasks are plug/socket insertions — [NVIDIA blog](https://developer.nvidia.com/blog/training-sim-to-real-transferable-robotic-assembly-skills-over-diverse-geometries)

**FORGE (Noseworthy et al.; arXiv 2408.04587, v1 8 Aug 2024, v2 2 Jan 2025)**
- Tests three Factory tasks: peg insertion, gear meshing and nut threading. It claims the first sim-to-real transfer of threading a small M16 nut, against M48 in prior work. Success means the nut "cannot be lifted by a vertical motion"; lowering by a quarter-thread (2.5 mm below the bolt tip) suffices. Simulation is IsaacGym with Factory methods — [FORGE HTML](https://arxiv.org/html/2408.04587v2)
- M16 domain randomisation:

  | Parameter | Range |
  |---|---|
  | Part friction | [0.1, 0.38] |
  | Controller kp | [400, 800] |
  | Action scale | [1.6, 2.5] cm |
  | Force dead zone | [0, 5] N |
  | Training force threshold | [5, 10] N |

  Position-estimate noise was 2.5 mm and force noise 1 N. A coarse-to-fine keypoint reward was needed at this scale — [FORGE HTML](https://arxiv.org/html/2408.04587v2)
- Real M16 threading over 45 trials each:

  | Method | Success |
  |---|---|
  | FORGE | 0.69 (SE 0.07), mean 11.38 s |
  | FORGE (No DR) | 0.56 |
  | FORGE (No Force) | 0.40 |
  | Baseline | 0.40 |
  | IndustReal | 0.36 |

  The main failure was the arm rotating before the nut contacted the bolt, so the threads failed to align. Across all tasks the paper reports over 1,000 real trials — [FORGE HTML](https://arxiv.org/html/2408.04587v2)

**Isaac Lab, current state (main branch, December 2026)**
- Factory, Forge and AutoMate now live in `isaaclab_tasks/contrib/`. The registered IDs are:
  - `IsaacContrib-Factory-PegInsert-Direct`, `IsaacContrib-Factory-GearMesh-Direct`, `IsaacContrib-Factory-NutThread-Direct`
  - `IsaacContrib-Forge-PegInsert-Direct`, `IsaacContrib-Forge-GearMesh-Direct`, `IsaacContrib-Forge-NutThread-Direct`
  - `IsaacContrib-AutoMate-Assembly-Direct`, `IsaacContrib-AutoMate-Disassembly-Direct`
  
  — [factory/__init__.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/__init__.py); [forge/__init__.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/forge/__init__.py); [automate/__init__.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/automate/__init__.py)
- Factory simulation config:
  - `dt=1/120`, `decimation=8`, 128 envs by default.
  - PhysX (`OvPhysxCfg`) with `max_position_iteration_count=192` (commented "Important to avoid interpenetration") and `max_velocity_iteration_count=1`.
  - `gpu_max_num_partitions=1` (commented "Important for stable simulation").
  - `gpu_max_rigid_contact_count=2**23`, `gpu_collision_stack_size=2**28`.
  - `contact_offset=0.005`, `rest_offset=0.0`, `max_depenetration_velocity=5.0`.
  - Episode lengths are 10, 20 and 30 s for peg, gear and nut.
  
  — [factory_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/factory_env_cfg.py)
- NutThread task config:
  - `factory_nut_m16.usd`: diameter 0.024, height 0.01, mass 0.03, friction 0.01. A code comment says the effective friction is 0.25.
  - `factory_bolt_m16.usd`: `thread_pitch = 0.002`.
  - `success_threshold = 0.375` as a "fraction of thread-height", `engage_threshold = 0.5`, `unidirectional_rot = True`, `duration_s = 30`.
  
  — [factory_tasks_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/factory_tasks_cfg.py)
- AutoMate's Isaac Lab port still computes the IndustReal SDF-based dense reward, from asset meshes loaded into Warp — [automate/assembly_env.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/automate/assembly_env.py)
- Changelog history (`isaaclab_tasks`):
  - 16.2.0 (2026-08-14) added `IsaacContrib-Factory-Franka`, covering "12 NIST taskboard variants for nut threading, gear meshing, and round or rectangular insertion", with `isaacsim_physx`, `physx` and `newton_mjwarp` presets.
  - 32.0.0 (2026-12-03) renamed it `IsaacContrib-NIST-Franka`, extended it to 20 variants, and removed the old static Factory-Franka IDs.
  - A fix corrected the nut-thread rotation success check: with the signed Euler range, yaws between 180° and 235° were miscounted.
  
  — [CHANGELOG.rst](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/docs/CHANGELOG.rst)
- NIST task physics (Newton):
  - `MJWarpSolverCfg(solver="newton", integrator="implicitfast", njmax=1024, nconmax=256, impratio=1.0, cone="pyramidal", use_mujoco_contacts=False)`.
  - A Newton collision pipeline with SAP broad phase and `sdf_all_shapes` (`sdf_max_resolution=256`, narrow band ±0.005 m).
  - `max_triangle_pairs=90_000_000`, `rigid_contact_max=5_000_000`, `speculative_contact_gap_max=0.01`.
  - `num_substeps=8`, `sim.dt = 0.04/4` (0.01 s per physics step, so 1.25 ms substeps), CUDA graphs, 14 s episodes.
  - The task terminates and zeroes rewards on "solver fault".
  
  — [nist_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_env_cfg.py)
- Disabling static/kinematic-vs-kinematic SDF pairs and reducing the MJWarp capacities (`njmax=1024`, `nconmax=256`) improved "4,096-env training throughput by ~31% with zero solver overflows" — [CHANGELOG.rst](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/docs/CHANGELOG.rst)
- The NIST variants include `nut_thread_m4/m8/m12/m16`. The success profile is an incremental helical segment whose `screw_ratio` values are 0.0007, 0.00125, 0.00175 and 0.002 m, i.e. the ISO coarse pitches of M4/M8/M12/M16, used per revolution — [nist_presets.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_presets.py); [assembly_keypoints.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/assembly_keypoints.py)

**AlphaNIST (Zhang, Akinola, … Macklin, … Narang; arXiv 2610.13354, v1 9 Oct 2026; comments list ICRA)**
- One policy trained from scratch, with a sparse binary reward, on all 20 NIST Assembly Task Board #1 tasks, in Isaac Lab. It reaches 98.2% training success in 410 GPU-hours. Twenty separate policies average 81.4% and cost 16.1K GPU-hours, about 39.3× more — [AlphaNIST HTML](https://arxiv.org/html/2610.13354); [abs](https://arxiv.org/abs/2610.13354)
- Separate dense-reward policies range from 45.0% on M4 threading to 93.6% on the medium gear. Separate sparse-reward policies reach about 0.3% or less on M4 threading. Shared-policy success scales with parallelism: 38.6% at 1K envs, 78.9% at 4K, 86.9% at 8K, and 97.4% at 256K with beta sampling (84.3% uniform). There is no real-robot result yet. The failure modes named are nuts tilting, cross-threading and jamming — [AlphaNIST HTML](https://arxiv.org/html/2610.13354)
- The Isaac Lab NIST task docstring says it is "adapted from AlphaNIST" — [nist/__init__.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/__init__.py)

**Hydroelastic nut-and-bolt in Isaac Sim 6.x / Newton (2026)**
- "Hydroelastic contact is available only with the Newton physics engine". Both colliders need `NewtonSDFCollisionAPI` and `newton:hydroelasticEnabled = true`. The walkthrough uses `factory_bolt_m16.usd` (static) and `factory_nut_m16.usd` (dynamic) — [Isaac Sim 6.2 walkthrough](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html)
- Recommended settings:

  | Setting | Value and reason given |
  |---|---|
  | Hydroelastic stiffness | 1e11; the default 1e10 is "too compliant for reliable thread engagement at this scale" |
  | SDF max resolution | 128 |
  | Contact margin and gap | 0.0; a 5 mm gap "spans several 2 mm thread pitches" |
  | Friction | 0.01; the default 1.0 made the nut wedge after a few mm |
  | Contact stiffness / damping | 1e7 / 1e4 |
  | Physics rate | 240 Hz with 2 substeps, i.e. 480 Hz for the 2 mm pitch |
  | Friction cone | elliptic; pyramidal "introduces directional bias" |
  | `rigid_contact_max` / `njmax` / `nconmax` | 40,000; the defaults of 1000/200 drop contacts |
  | `mc_edge_clamp_min` | 0.0 |

  — [Isaac Sim 6.2 walkthrough](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html)
- Version conflict: the 6.1 walkthrough reportedly set a contact gap of 0.005, and 6.2 changed it to 0.0 — [Isaac Sim 6.1 walkthrough](https://docs.isaacsim.omniverse.nvidia.com/6.1.0/physics/hydroelastic_contact_walkthrough.html), contradicted by [6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html)
- Newton ships `example_nut_bolt_sdf.py` (SDF mesh contacts) and `example_nut_bolt_hydro.py` (hydroelastic). Mesh SDFs are built once with `max_resolution` (must be divisible by 8) and a `narrow_band_range` (the example uses ±0.005 against a default of ±0.1). Effective hydroelastic stiffness is the harmonic mean of the pair. Contact reduction bins contacts by normal and scores them by spread and depth — [Newton 1.2 collisions](https://newton-physics.github.io/newton/1.2.0/concepts/collisions.html)
- For threading "scenarios like `nut_bolt_hydro`", set `mc_edge_clamp_min=0.0`, "where the surface bias measurably damps the contact response". Contact IDs use 9 bits per voxel axis, so grids over 512 voxels per axis can collide IDs and hurt warm-starting — [Newton HydroelasticSDF API](https://newton-physics.github.io/newton/1.2.0/api/_generated/newton.geometry.HydroelasticSDF.html)
- Newton's documented limitations:
  - Hydroelastic contact excludes planes, heightfields and non-watertight meshes.
  - It is "not yet covered by deterministic ordering".
  - Running collide once per frame instead of every substep "can significantly improve performance".
  
  — [Newton 1.2 collisions](https://newton-physics.github.io/newton/1.2.0/concepts/collisions.html)
- HolidayFactory 1.0 (Holiday Robotics, arXiv 2611.11789, 9 Nov 2026) extends Newton's "SDF-based hydroelastic contact with additional constitutive laws". It is evaluated on a 7-task persistent "24/7-BENCH". The abstract does not say whether fastening is included — [arXiv](https://arxiv.org/abs/2611.11789)

### Inferences
- By 2026 the NVIDIA pipeline has moved its contact-rich assembly tasks from PhysX to Newton (MuJoCo-Warp solver plus Newton SDF/hydroelastic collision). Factory's three ideas — SDF narrow-phase, heavy contact reduction, and many solver iterations with small steps — carry over unchanged.
- Thread engagement in all these setups rests on four things: true thread geometry (ISO clearances, no roots), SDF resolution around 128–256 per longest axis, very low friction on the nut (0.01–0.38), and an elevated iteration count (192 PhysX position iterations) or substep rate (480–800 Hz).
- Measured success on threading lags insertion. Factory Screw reached 85.6% in simulation, M4 threading is the hardest AlphaNIST task (45% dense, separately trained), and FORGE got 69% real M16. Threading remains the hardest of the canonical assembly primitives.

### Gaps
- I did not verify the pre-`contrib` Isaac Lab IDs (widely reported as `Isaac-Factory-NutThread-Direct-v0`, etc.) or the exact release that moved them.
- I found no published throughput figure (envs × FPS) for the Isaac Lab NIST Newton task beyond the "~31%" relative improvement.
- AlphaNIST's per-size threading numbers for M8/M12/M16 appear only in a figure I could not read.
- I found no quantitative comparison of hydroelastic against point/SDF contact for threading accuracy (e.g. torque-angle against real hardware).

## 2. MuJoCo approaches (SDF plugins, nut/bolt example, convex decomposition, MJX/Warp)

### Takeaway
MuJoCo supports threaded-like contact through its SDF plugin mechanism. Official `bolt`/`nut` plugins (analytic SDFs taken from a Shadertoy) with a `nutbolt.xml` example demonstrate a nut screwing onto a bolt. However, I found no peer-reviewed paper that does robotic nut threading in vanilla MuJoCo or MJX with real thread geometry, and older literature reports MuJoCo as unstable or too slow for nut-bolt contact. The most significant 2026 "MuJoCo" threading setup is the hybrid one in Isaac Lab: Newton's SDF collision pipeline feeding the MuJoCo-Warp constraint solver (`use_mujoco_contacts=False`).

### Cited Findings
- SDF plugins "specify custom shapes in a mesh-free manner, by defining methods computing a signed distance field". Each becomes a new geom type in the collision table. A plugin implements `sdf_distance`, `sdf_staticdistance`, `sdf_gradient` and `sdf_aabb`, and the compiler builds a visual mesh with marching cubes — [MuJoCo extension docs](https://mujoco.readthedocs.io/en/latest/programming/extension.html)
- Current SDF collision pipeline:
  - Phase 1 seeds both surfaces in the overlapping bounding region (plugin SDFs use a marching-cubes BVH, mesh SDFs an octree).
  - Phase 2 picks candidates by farthest-point sampling and "tangent-polishes" them onto the zero-isosurface.
  - Contacts are reduced to at most `mjMAXCONPAIR`.
  - `sdf_iterations` is "capped internally at 3; `0` skips polishing".
  - The gradient norm should stay near 1 (≤1.5), or BVH culling over-prunes and penetration depth scales wrongly.
  
  — [MuJoCo extension docs](https://mujoco.readthedocs.io/en/latest/programming/extension.html)
- The official SDF plugins are Bolt (hex head, `radius` default 0.26 m), Nut (hexagonal nut "identical to the bolt head", `radius` 0.26), Gear, Torus and Bowl. Bolt and Nut share the example `nutbolt.xml` — [plugin/sdf README](https://github.com/google-deepmind/mujoco/blob/main/plugin/sdf/README.md)
- `nutbolt.xml` uses `<option sdf_iterations="10" sdf_initpoints="20"/>`, a free joint with `damping="30"` on the nut, nut radius 0.26 and bolt radius 0.255. It is a demo at roughly metre scale, not an ISO fastener — [nutbolt.xml](https://github.com/google-deepmind/mujoco/blob/main/model/plugin/sdf/nutbolt.xml)
- Engine defaults are `sdf_initpoints = 40` and `sdf_iterations = 10`. This was read from a Hugging Face mirror of the MuJoCo source, not upstream. The current docs' "capped internally at 3" suggests the pipeline has since changed — [HF mirror engine_io.c](https://huggingface.co/datasets/introvoyz041/mujoco/blob/main/data/src/engine/engine_io.c); compare [MuJoCo docs](https://mujoco.readthedocs.io/en/latest/programming/extension.html)
- Older reports of MuJoCo on threads:
  - The IPC comparison cited by Factory observed "instabilities" with MuJoCo and Bullet on a nut-and-bolt — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - Son, Yang and Lee (SNU) write that in Bullet and MuJoCo "nut tightening is hard to be simulated in real-time", because mesh-based collision detection does not scale with face count — [SNU paper PDF](https://www.inrol.snu.ac.kr/_files/ugd/313661_a626352a83bb4fff8c283d6381f883ba.pdf)
- Son, Yang, Lee, "Sim-to-Real Transfer of Bolting Tasks with Tight Tolerance" (Seoul National University; venue/year not on the PDF), is a non-MuJoCo alternative:
  - It replaces mesh collision detection with a configuration-space (C-space) abstraction: a learned collision boundary h(q) over the nut's 6-DOF pose. The nut is represented by spheres rather than points, since point contacts penetrated severely. A passive midpoint integrator keeps stiff contact stable.
  - M48 bolt-nut, ~0.3 mm tolerance; mesh faces 5,020 (bolt) and 5,972 (nut).
  - Collision detection is about 460× faster than FCL, and about 90× faster including contact information. The simulator runs 4× faster than real time at a 1 ms step.
  - PPO over an LQT low-level controller trained in about 3 h (3.2×10⁶ steps). On a real Franka, the hierarchical controller succeeded 4/4 at 3 mm offset and 3/4 at 4 mm.
  
  — [SNU paper PDF](https://www.inrol.snu.ac.kr/_files/ugd/313661_a626352a83bb4fff8c283d6381f883ba.pdf)
- Isaac Lab's NIST task couples Newton collision with the MuJoCo-Warp solver for nut threading (M4–M16), as configured in §1 — [nist_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_env_cfg.py)
- In a student MuJoCo/robosuite screwing project, the two-DOF screw problem (rotation and advance) was simplified to one DOF — [Twist RL report](https://chrisliang33.github.io/files/twist-rl-report.pdf)
- A 2024 bimanual twisting paper notes that "accurately modeling friction and contact with revolute joints and threaded structure has traditionally been a hard problem" — [arXiv 2403.02338](https://arxiv.org/pdf/2403.02338v1)

### Inferences
- In practice, MuJoCo users who need real thread contact either (a) write an analytic SDF plugin (good for idealised helical geometry), (b) use mesh SDFs, or (c) drop to an abstraction: a 1-DOF coupled joint or a helical equality constraint, which is covered elsewhere.
- Convex decomposition of threads is generally avoided. Factory notes that decompositions of concave shapes produce "undesirable contact normals" and "snagging" — [Factory PDF](https://arxiv.org/pdf/2205.03532)

### Gaps
- I found no paper reporting MJX (JAX) nut-bolt threading with real thread meshes, and no quantitative MuJoCo convex-decomposition threading benchmark.
- I did not verify when MuJoCo changed its SDF pipeline (the iteration cap at 3 and farthest-point sampling); the changelog was not read.

## 3. Drake hydroelastic and other compliant contact models for threaded or press-fit insertion

### Takeaway
Drake's hydroelastic (pressure-field) contact is the best-known compliant-contact model in robotics, and has been used for peg-in-hole insertion planning. I found no published Drake simulation of threaded fastening or press fits. The concrete 2026 application of hydroelastic contact to threads is NVIDIA Newton's hydroelastic nut-and-bolt (§1).

### Cited Findings
- Drake offers point contact and hydroelastic contact, and recommends hydroelastic unless speed rules it out. Geometries need proximity properties; enabling hydroelastic without configuring them "will lead to either simulation crashes or point contact-based forces". Compliant geometries need tetrahedral meshes. The tutorial example uses `<drake:hydroelastic_modulus>` of 1e7 Pa — [Drake hydroelastic user guide](https://drake.mit.edu/doxygen_cxx/group__hydroelastic__user__guide.html); [Drake tutorial](https://drake.mit.edu/tutorials/hydroelastic_contact_basics.html)
- Drake's hydroelastic model does not include FEA-style deformation and is slower than point contact. Against tessellation artifacts the guide suggests more compliance or a finer mesh — [Drake hydroelastic user guide](https://drake.mit.edu/doxygen_cxx/group__hydroelastic__user__guide.html)
- Drake also has a non-convex mesh tutorial for hydroelastic contact, relevant to concave parts such as threads — [Drake tutorial (non-convex)](https://drake.mit.edu/tutorials/hydroelastic_contact_nonconvex_mesh.html)
- An MDPI *Machines* paper uses the hydroelastic model in simulation to plan robotic insertion. It combines DMPs with black-box optimisation and validates the contact model against a benchmark peg-in-hole task. The search snippet called it "2020", but the URL is volume 11, i.e. 2023 — [MDPI Machines 11(7):741](https://mdpi.com/2075-1702/11/7/741); a related NTU record: [A planning framework for robotic insertion tasks via hydroelastic contact model](https://libmast.utm.my/Record/ntu-10356%2F171062/Details)
- Newton's hydroelastic contact, used for the Isaac Sim nut-and-bolt, is SDF-based (marching cubes on an octree), not tetrahedral, and its stiffness `kh` defaults to 1e10 — [Newton 1.2 collisions](https://newton-physics.github.io/newton/1.2.0/concepts/collisions.html); [Newton HydroelasticSDF API](https://newton-physics.github.io/newton/1.2.0/api/_generated/newton.geometry.HydroelasticSDF.html)

### Inferences
- Hydroelastic contact gives a patch-based pressure distribution along the flank. That is physically attractive for threads, where load is shared across several turns, and for press fits, where the interference pressure sets the insertion force. But a rigid-core pressure field does not model plastic thread forming or the elastic radial interference of a press fit.

### Gaps
- I found no Drake example or paper simulating threaded insertion, screw driving or press-fit force-displacement curves. Whether anyone has validated hydroelastic thread contact against measured torque remains unanswered.
- FEM-based press-fit or thread simulation in robotics simulators (e.g. IPC-based approaches beyond Tac2Real's tactile use) was not found in this pass.

## 4. Simplified screw-driving models and how robotics handles screwdriving and unscrewing

### Takeaway
Outside NVIDIA's thread-geometry approach, screw driving is modelled analytically (mechanics-based insertion-torque models for self-tapping screws), empirically (torque-angle signatures from industrial tools and datasets), or not at all: RLBench's `screw_nail`, for example, is a joint-angle threshold. Disassembly research (unscrewing for EV batteries and e-waste) relies on real force/torque control and digital twins rather than physics simulation of the threads.

### Cited Findings
- Analytical model: Seneviratne et al., "Theoretical modelling of the self-tapping screw fastening process" (Proc. IMechE Part C, vol. 215, 2001). It derives insertion torque from screw, hole and material properties and validates it against measured torque signatures, as a basis for automated monitoring — [Khalifa Univ. record](https://khazna.ku.ac.ae/en/publications/theoretical-modelling-of-the-self-tapping-screw-fastening-process/)
- Follow-up work identifies the model's hard-to-measure parameters online (friction coefficient, hole diameter, screw major diameter) with Newton-Raphson — [Khalifa Univ. record](https://khazna.ku.ac.ae/en/publications/identification-of-threaded-fastening-parameters-using-the-newton-/)
- The same group notes that "there is little research reported on automating screw insertions", most assembly research being peg-in-hole — [Khalifa Univ. record](https://khazna.ku.ac.ae/en/publications/on-the-use-of-mechatronics-for-intelligent-screw-insertions/)
- Torque-angle phases, from industry:
  - The rundown/prevailing zone is where thread forming or locking happens. A clean joint shows a line there.
  - Stripping appears after peak torque, often as a non-vertical drop.
  
  — [PCB white paper](https://www.pcb.com/Resources/White-Papers/WPL_23_Understand_Torque-Angle)
- Atlas Copco's "seating control" step targets high-rundown-friction joints such as thread-forming screws. It watches the torque gradient against angle to find head contact, then applies the target torque or angle — [Atlas Copco docs](https://picontent.atlascopco.com/cont/external/dir/4e/1275008523__html5_external/en-US/1279440779.html)
- A US patent describes the thread-forming region as an initial portion, a roughly linear section, and then a non-linear section. Torque after forming may drop, stay flat or rise — [US 4163310](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/4163310)
- Another patent describes robot-driven screwdriver signature analysis that records torque point by point against rotation angle — [US 4639996](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/4639996)
- PyScrew (arXiv 2505.11925, 2025) is a dataset collection from industrial screw-driving experiments. It splits the process into finding, driving-in, pre-tightening and final tightening, with combined torque and angle limits — [PyScrew](https://arxiv.org/pdf/2505.11925)
- A CMU RI master's thesis (2019) covers robotic screwdriving with a stage transition graph and a screwdriving dataset. Only the search snippet was seen — [CMU thesis](https://www.ri.cmu.edu/app/uploads/2019/08/master_thesis-4.pdf)
- Human haptics: axial force is proportional to the required torque and helps prevent cam-out — [Mironov et al., arXiv 1801.10386](https://arxiv.org/pdf/1801.10386)
- Disassembly and unscrewing:
  - A digital twin plus MPC for robotic screw unfastening of degraded fasteners, e.g. in EV battery packs, using real-time F/T data (Gbadebo, Altumi, Liang, Pham, *Automation* 7(1):20, 2026) — [PDF](https://pure-oai.bham.ac.uk/ws/files/295037946/GbadeboA2026Digital.pdf)
  - A screw-unfastening method mixing torque, position and active-compliance control — [Birmingham](https://research.birmingham.ac.uk/en/publications/a-screw-unfastening-method-for-robotic-disassembly)
  - Nut unfastening by surface exploration with torque monitoring (2021) — [Aston](https://publications.aston.ac.uk/id/eprint/48012/1/Nut_Unfastening_by_Robotic_Surface_Exploration.pdf)
  - Common failures are a missing head, a slipping driver and an over-tight screw — [Springer chapter](https://link.springer.com/chapter/10.1007/978-3-030-72632-4_7)
  - Cobot screw removal from EV batteries with a spindle and F/T sensor — [PMC12383408](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12383408/)
  - Vision-plus-force e-waste unscrewing (2025) — [Zenodo](https://zenodo.org/records/15736105)
- Contact-rich NVIDIA policies effectively drive the screw by commanding Z and yaw:
  - Factory Screw used a 2-DOF action space — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - Isaac Lab NutThread sets `unidirectional_rot=True` — [factory_tasks_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/factory_tasks_cfg.py)

### Inferences
- A practical "process model" for simulation would combine a helical kinematic constraint (pitch p) with a torque law τ(θ) built from these phases: a free-running/prevailing torque during rundown (constant, or rising for thread forming), a steep gradient at seating (joint stiffness), and a drop on stripping past peak torque. The Seneviratne-type mechanics model supplies τ for the self-tapping rundown. No robotics simulator I found ships such a model as a built-in contact model.
- Nut-runner-based robotic screwdriving (spindle with torque control) is usually modelled as a tool primitive, and the learned or analytical models serve monitoring and fault classification, not physics simulation.

### Gaps
- I found no robotics paper that simulates thread forming, seating and stripping together in a physics engine, nor a learned torque-angle simulator used for RL. The WPI self-tapping torque-model projects ([WPI CIMS](https://labs.wpi.edu/cims/?p=572)) were not read in full.
- I did not read the CMU thesis itself, so its stages and accuracies are unknown here.

## 5. Nailing: robotic nailing and nail-penetration models

### Takeaway
Robotic nailing in construction (timber framing, trusses) is engineered at the hardware and workflow level: vacuum grippers plus pneumatic nail guns, BIM-driven path planning, COMPAS FAB. It is simulated kinematically (reach, collisions, sequencing), not as a penetration process. Physics of nail driving exists only in offline FEM and empirical studies (penetration resistance, shank friction). I found no physics-based nail-penetration model inside a robot simulator.

### Cited Findings
- Timber-frame assembly is "commonly done with a vacuum gripper" on the robot, and elements are then fixed with a pneumatic nail gun. Joint insertion is harder because its tolerances are much smaller than nailing's. Purdue's end-effector integrates suction plates with a nail gun mounted on a metal bar because of kickback — [ISARC 071 (Purdue)](https://www.iaarc.org/./publications/fulltext/071_Adjustments_and_Assembly_of_a_Novel_Robotic_End-effector_for_Construction_Automation.pdf)
- An ISARC 2025 multi-tool end-effector holds a timber element and nails it at the same time, adjusting the nail gun with closed-loop linkages and linear actuators — [ISARC 2025 paper](https://www.iaarc.org/./publications/fulltext/006_Mobility-added_multi_tool_end-effector_for_picking_and_nailing_applications_in_robotic_timber_assembly.pdf)
- Simulation in this literature means BIM-based robotic simulation of wood-frame assembly ([NSF PAR record](https://par.nsf.gov/biblio/10346842)) and COMPAS FAB for parametric design and path planning ([TUM thesis](https://mediatum.ub.tum.de/1780532))
- ETH Zurich / Gramazio Kohler's Spatial Timber Assemblies (DFAB House, 2018) used robots to saw beams and drill holes for *bolting*, not nailing — [Dezeen](https://www.dezeen.com/2018/04/16/robotic-construction-architecture-technology-eth-zurich-switzerland-spatial-timber-assemblies/amp/)
- Other ETH work uses distributed robotic clamps for crossed-half-lap joints — [ETH research collection](https://www.research-collection.ethz.ch/entities/publication/f6e4c6c6-c02c-42be-8656-082c5c15a202)
- House of Design patents cover robots that place truss members and install nail plates at joints, motorised robotic jack stands, and pre-plating conveyors — [US 12358178](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/12358178); [US 11986951](https://patents.google.com/patent/US11986951)
- Nail-driving physics (offline):
  - A 2024 FEM study in *Wood Material Science and Engineering* treats nailing as quasi-static full sliding frictional contact, displacement-driven, into polyurethane and spruce. It uses Coulomb friction with measured coefficients and von Mises plasticity for PU. The spruce simulation fails prematurely from mesh distortion — [Taylor & Francis](https://informahealthcare.com/doi/full/10.1080/17480272.2023.2296676); [TU Dresden](https://fis.tu-dresden.de/portal/en/publications/experimental-study-and-numerical-simulation-of-the-nailing-process-as-a-full-sliding-frictional-contact-problem-using-a-displacementdriven-approach(bc1cca8a-07d8-4d73-85a5-19bc3a73bc9d).html)
  - A 1989 study found the driving-force curve splits into a fibre-separation (point) region and a shank-friction region. Peak force scales roughly linearly with nail diameter and wood specific gravity — [J-STAGE](https://www.jstage.jst.go.jp/article/jsms1963/38/430/38_430_747/_article/-char/en)
  - There is also an empirical law for quasi-static nail-plywood penetration resistance — [record](https://katalog.lib.cas.cz/KNAV/EdsRecord/edsair,edsair.doi...........ef95cb3f1eca66cfe934ce6aab331b43)

### Inferences
- If a robot simulator needed nail driving, the literature supports a 1-D model along the nail axis: a penetration-resistance force F(d), with a point/fibre-separation term plus shank friction growing with embedded length and scaling with diameter and density, applied as a prismatic constraint with friction, plus nail-gun recoil as an impulse. No source here implements it.

### Gaps
- I found no robot-simulation paper on hammering or nail driving with a physics penetration model. I also found no published simulation details from House of Design, nor ETH NCCR work on nailing specifically.

## 6. Benchmarks and datasets: which model actual threads and which use abstractions

### Takeaway
Only the NVIDIA family uses real thread geometry with contact: Factory, the Isaac Lab Factory/Forge NutThread tasks, the Isaac Lab NIST task and AlphaNIST, and FurnitureSim, which is built on Factory. robosuite NutAssembly, ManiSkill PegInsertionSide/AssemblingKits, RLBench `screw_nail` and ARIAC assembly are abstractions: peg-over-ring, cylinder-in-hole with 3 mm clearance, a joint-angle threshold, and insert placement with no fastening.

### Cited Findings
- Factory provides simulation and RL environments for all NIST Task Board 1 parts, including M4–M20 nuts and bolts (FrankaNutBoltEnv), plus insertion and gear environments — [Factory PDF](https://arxiv.org/pdf/2205.03532)
- Isaac Lab's NIST task covers 20 NIST board variants, including nut threading at M4/M8/M12/M16 — [CHANGELOG](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/docs/CHANGELOG.rst); [nist_presets.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_presets.py)
- robosuite NutAssembly: "Two colored pegs (one square and one round) are mounted on the tabletop", and the robot must fit the square nut onto the square peg and the round nut onto the round one. There are no threads; it is a peg-and-ring placement — [robosuite docs](https://robosuite.ai/docs/modules/environments.html)
- ManiSkill PegInsertionSide-v1: peg radius 0.015–0.025 m, and the hole is the peg radius "+ 0.003m of clearance" (`_clearance = 0.003`). Success is the peg inserted halfway (within 0.015 m) — [ManiSkill source](https://maniskill.readthedocs.io/en/latest/_modules/mani_skill/envs/tasks/tabletop/peg_insertion_side.html)
- ManiSkill AssemblingKits-v1 is shape-into-slot kitting (200 steps) — [ManiSkill source](https://maniskill.readthedocs.io/en/latest/_modules/mani_skill/envs/tasks/tabletop/assembling_kits.html)
- FurnitureBench / FurnitureSim (RSS 2023):
  - FurnitureSim "is built upon Isaac Gym and Factory, which provides a fast and accurate simulation of screws", and its furniture models are converted to SDF format. The paper text does not say explicitly that threads are modelled geometrically.
  - Real screwing through 540° needs at least five 90° screw-and-regrasp motions.
  - IQL screwing success at low randomness: 90% (square_table), 70% (desk), 10% (lamp), 0% (round_table).
  - Tasks: lamp, square_table, desk, drawer, cabinet, round_table, stool, chair.
  
  — [FurnitureBench (ar5iv)](https://ar5iv.labs.arxiv.org/html/2305.12821)
- RLBench `screw_nail` ("screw the nail in to the block"): success is `GraspedCondition(gripper, screw_driver)` followed by `JointCondition(screw_joint, 1.4)`, about 90°. The screw is a joint — [RLBench source](https://github.com/stepjam/RLBench/blob/master/rlbench/tasks/screw_nail.py)
- ARIAC (NIST, Gazebo/ROS 2): the assembly task places four part types (battery, pump, regulator, sensor) into an "insert", "a container that holds parts", at assembly stations. The docs mention no fasteners or screws — [ARIAC 2024 terminology](https://pages.nist.gov/ARIAC_docs/en/2024.1.0/competition/terminology.html)
- Lian et al. (2021) benchmarked off-the-shelf industrial solutions on the physical NIST Assembly Task Boards. The abstract mentions no simulator — [arXiv 2103.05140](https://arxiv.org/abs/2103.05140)
- AutoMate's 100-assembly dataset is plug/socket insertions, with no threaded fasteners mentioned — [NVIDIA blog](https://developer.nvidia.com/blog/training-sim-to-real-transferable-robotic-assembly-skills-over-diverse-geometries)
- Tac2Real (arXiv 2603.28475, March 2026) is a PNCG-IPC visuotactile simulator. Its abstract evaluates peg insertion; a search snippet mentioned a nut-threading task with success "at a depth of 1.5 pitches", which I did not confirm in the paper — [arXiv](https://arxiv.org/abs/2603.28475)

### Inferences
- When a paper says "screwing" or "nut assembly", check whether threads exist. Outside Factory-derived environments the answer has almost always been no.

### Gaps
- I did not inspect FurnitureSim's assets to confirm whether its table legs carry modelled threads or a simplified screw geometry.
- I did not verify whether ARIAC's assembly uses a Gazebo attach plugin.
- I found no NIST ATB simulation in Gazebo or MuJoCo with real threads beyond the NVIDIA family.

## 7. Practical guidance: geometry simplification, timesteps, contact parameters, GPU vs CPU, failure modes

### Takeaway
The recipes that work for thread contact are consistent across sources:
- Accurate thread geometry at the clearance limit, with roots dropped.
- An SDF narrow-phase at 128–256 voxels per longest axis with a thin (±5 mm) band.
- Aggressive contact reduction, to about 2% of raw contacts.
- Zero contact gap or margin relative to the pitch.
- Very low friction.
- Small effective steps (480–800 Hz substeps, or 1/120 s with 192 position iterations in PhysX).
- Large contact buffers.

GPU parallelism only pays once contact counts per pair are cut to the low hundreds. Jamming, interpenetration, contact dropping and solver faults are the recurring failure modes.

### Cited Findings
- Geometry:
  - Factory's nut/bolt models sit at maximum ISO 965 clearance with thread roots not modelled, and Factory warns that inaccurate CAD (interpenetrating or incomplete models) "will lead to unstable or inaccurate dynamics" regardless of simulator — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - Convex decompositions of concave parts produce bad normals and snagging — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - IndustReal uses ISO 286 upper-bound clearances (0.5–0.6 mm) — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)
- SDF resolution and band:
  - Factory used 256³ or more — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - Isaac Lab NIST uses `sdf_max_resolution=256` with a ±0.005 m band — [nist_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_env_cfg.py)
  - The Isaac Sim hydroelastic nut-bolt starts at 128 — [Isaac Sim 6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html)
  - Newton requires resolution divisible by 8 and warns of ID collisions above 512 voxels per axis — [Newton collisions](https://newton-physics.github.io/newton/1.2.0/concepts/collisions.html); [HydroelasticSDF](https://newton-physics.github.io/newton/1.2.0/api/_generated/newton.geometry.HydroelasticSDF.html)
- Gap and margin relative to pitch: "a 5 mm gap spans several 2 mm thread pitches", so set gap and margin to 0 for M16 — [Isaac Sim 6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html). By contrast, the Isaac Lab Factory PhysX config uses `contact_offset=0.005`, `rest_offset=0.0` — [factory_tasks_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/factory_tasks_cfg.py)
- Friction:

  | Source | Friction | Note |
  |---|---|---|
  | Factory M16 gravity scene | 0.05 | lets nuts spin down the bolt |
  | Isaac Lab NutM16 | 0.01 | commented effective 0.25 |
  | FORGE randomisation | 0.1–0.38 | |
  | Isaac Sim hydroelastic | 0.01 | default 1.0 "made the nut wedge after a few millimeters" |

  — [Factory PDF](https://arxiv.org/pdf/2205.03532); [factory_tasks_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/factory_tasks_cfg.py); [FORGE](https://arxiv.org/html/2408.04587v2); [Isaac Sim 6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html)
- Timestep and iterations:

  | Setup | Step | Solver effort |
  |---|---|---|
  | Factory | 1/60 s baseline | 1–4 substeps, 16–20 Gauss-Seidel position iterations |
  | Isaac Lab Factory | 1/120 s | 192 position iterations ("Important to avoid interpenetration"), 1 partition ("Important for stable simulation") |
  | Isaac Lab NIST | 0.01 s, 8 substeps (1.25 ms) | implicitfast integrator |
  | Isaac Sim hydroelastic | 1/240 s, 2 substeps (480 Hz) | |
  | SNU C-space model | 1 ms | |

  — [Factory PDF](https://arxiv.org/pdf/2205.03532); [factory_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/factory_env_cfg.py); [nist_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_env_cfg.py); [Isaac Sim 6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html); [SNU PDF](https://www.inrol.snu.ac.kr/_files/ugd/313661_a626352a83bb4fff8c283d6381f883ba.pdf)
- Friction cone: elliptic, because pyramidal "introduces directional bias" in the nut-bolt walkthrough — [Isaac Sim 6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html). Isaac Lab's NIST task nonetheless uses `cone="pyramidal"`, `impratio=1.0` — [nist_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_env_cfg.py)
- Contact buffers:
  - The defaults (1000 pipeline / 200 solver contacts) drop contacts on one nut-bolt pair; 40,000 is recommended — [Isaac Sim 6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html)
  - Isaac Lab Factory sets `gpu_max_rigid_contact_count=2**23` — [factory_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/factory/factory_env_cfg.py)
  - AutoMate's GPU collision stack had to grow "to avoid dropped contacts at the default 128 environments" — [CHANGELOG](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/docs/CHANGELOG.rst)
- GPU vs CPU:
  - Without reduction, memory bandwidth limits one GPU to about 20 nut-bolt pairs. With reduction, over 1,000 run in real time — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - CPU alternatives: FEM at 1–10 min per pair, and the SNU C-space model at 4× real time for one pair on an 8-core Ryzen — [Factory PDF](https://arxiv.org/pdf/2205.03532); [SNU PDF](https://www.inrol.snu.ac.kr/_files/ugd/313661_a626352a83bb4fff8c283d6381f883ba.pdf)
  - Newton advises running collide once per frame instead of per substep for SDF or hydroelastic scenes — [Newton collisions](https://newton-physics.github.io/newton/1.2.0/concepts/collisions.html)
  - AlphaNIST's success rises from 38.6% at 1K envs to 97.4% at 256K envs — [AlphaNIST](https://arxiv.org/html/2610.13354)
- Failure modes:
  - Cross-threading and jamming from 6-DOF play — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - Roll-pitch misalignment at engagement, gripper precession and nut slip — [Factory PDF](https://arxiv.org/pdf/2205.03532)
  - The arm rotating before contact, so threads fail to align (real) — [FORGE](https://arxiv.org/html/2408.04587v2)
  - Interpenetration exploited by RL, which motivates SAPU — [IndustReal PDF](https://arxiv.org/pdf/2305.17110)
  - Point-contact penetration in C-space models, fixed with sphere representations — [SNU PDF](https://www.inrol.snu.ac.kr/_files/ugd/313661_a626352a83bb4fff8c283d6381f883ba.pdf)
  - Wedging at high friction — [Isaac Sim 6.2](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/physics/hydroelastic_contact_walkthrough.html)
  - Solver faults handled by terminating episodes and zeroing rewards (`solver_fault` terms) — [nist_env_cfg.py](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/isaaclab_tasks/contrib/nist/nist_env_cfg.py)
  - Yaw-wrap bugs in thread-rotation success checks — [CHANGELOG](https://github.com/isaac-sim/IsaacLab/blob/main/source/isaaclab_tasks/docs/CHANGELOG.rst)
- MuJoCo SDF specifics: keep the SDF gradient norm near 1 (≤1.5) to avoid over-pruning and wrong penetration depth — [MuJoCo extension docs](https://mujoco.readthedocs.io/en/latest/programming/extension.html)

### Inferences
- A rule of thumb that follows from these settings: contact gap and margin, and SDF voxel size, should be a small fraction of the thread pitch. A 2 mm pitch over a 24 mm M16 at 128–256 voxels gives roughly 0.1–0.2 mm voxels, about 1/10–1/20 of the pitch.
- For a CAD-oriented tool deciding how to export fasteners to simulators: real thread geometry is only worth exporting for SDF-capable GPU engines (Isaac Lab/Newton, MuJoCo SDF plugins). For everything else, a helical constraint or a joint with a torque-angle law is the realistic target.

### Gaps
- I found no cross-engine benchmark (PhysX vs Newton vs MuJoCo vs Drake) on one standard M-size nut-bolt with the same metrics.
- Most sources give stability-oriented parameters, not accuracy-validated ones; torque-angle validation against hardware is largely missing.
