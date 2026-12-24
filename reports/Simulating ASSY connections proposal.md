# Simulating ASSY connections: a proposal

Proposal only; no code is changed. It is written against PartCAD `devel` at 0.10.134 and `partcad-index` `devel` at
`6ddfcce` (24 December 2026), and against the six simulation plugins at the revisions the index pins. The engine
background is in [Fastener joints in physics simulators](./Fastener%20joints%20in%20physics%20simulators.md).

## 1. Where things stand

### What a connection can say

| | `connect:` | `connectPorts:` | `alsoConnectPorts:` |
|---|---|---|---|
| Places the link | yes | yes | no: it states a further joint of a link already placed |
| `how:` (push, turn, thread, `selfScrew`, `snapIn`, hold) | yes, and from the mating and the interfaces | yes, and `selfScrew` from the port | no |
| `interferes:` | yes | yes | no |
| `motion:`, `physics:`, `joint:` | yes, and from the mating and the interfaces | **no**: "a connection by ports is not a joint" | no |
| What it holds once made | nothing says | nothing says | nothing says |

### What a simulation does with it

The body rule (`wrappers/kinematics.py`, design record section 7) decides everything:

- A connection that keeps a degree of freedom is a **joint**. Every engine runs the joint types it has, and five of
  the six report what a joint carries (`loads`, `kind: joint`).
- A connection that keeps none **merges** the part into its target's body. PartCAD has no fixed joints. The node
  carries only the label of what it is attached to (`KEY_ATTACHED`).
- A further joint (`alsoConnectPorts`) is checked where the mechanism starts and is not held closed as it moves
  (section 8.9, roadmap step 18).
- In a scene a connection places and attaches nothing.

So a screw, a nail, a snap fit, a press fit and a glued face are all the same thing to a run: nothing. Four
consequences follow.

1. **No load is reported at a rigid connection.** The design record says so itself: the loads that reach a part
   "through the parts it is welded to" are ones "a rigid simulation does not see" (4.2.1).
2. **Nothing a connection says about how it is made reaches a run.** `turnTorqueMax`, `pushForceMin`, `threadStep`,
   `selfScrew` and `snapIn` are read by the instruction book and by the interference check only.
3. **A rigid connection cannot give, loosen or fail**, and no claim about it can be written as a `validation:`.
4. **What a fastener fastens is known to one reader.** `assembly_guide._fastens` works it out for the instruction
   book (a `selfScrew` or `snapIn` link whose target, or an `interferes:` entry, is the item just placed). Nothing
   else reads it, and a machine screw in a tapped hole is not a fastener by that rule.

### What the six engines can do

Four of the six are new: the index added PhysX, PyBullet, Webots and Isaac Sim on 22 December
(partcad-index #77). Three of them read PartCAD's own URDF and its names sidecar; Webots has an exporter of its
own.

| Engine (plugin) | Scene format | Joints it runs | Loads it reports | Could hold a rigid connection as a constraint | Could break one |
|---|---|---|---|---|---|
| MuJoCo | MJCF, own exporter | every type, a screw included | joint, weld to world, contact, weight, lift; they add up | equality `weld`/`connect`, soft | by switching the equality off (`eq_active`) |
| Gazebo Harmonic (DART) | SDFormat, own exporter | revolute, prismatic, screw, universal, ball | joint and weight only: **no contacts, no acceleration** | fixed joint; no closed loops in a loaded model | by a detachable joint, on command |
| PhysX through SAPIEN (CPU) | URDF + sidecar | revolute, prismatic | all five; they add up | PhysX joints outside the articulation | PhysX break force, on such joints only |
| Isaac Sim 6.2 (PhysX, GPU) | URDF, converted to USD | revolute, prismatic | all five; they add up exactly | USD fixed joint, excluded from the articulation | `breakForce`/`breakTorque`, natively |
| PyBullet (Bullet) | URDF + sidecar | revolute, prismatic | all five; they add up | `createConstraint(JOINT_FIXED)` | by polling the constraint and removing it |
| Webots (ODE) | `.wbt`, own exporter | revolute, prismatic, ball | **weight and lift only** | `Connector`, locked | `Connector` tensile and shear strength, natively |

The first four columns are from each plugin's README and code. The last two are what the engine offers, from the
research report; no plugin uses them today. Three plugin facts matter below:

- Every plugin adds contacts up **per pair of bodies**, not per part.
- sim-mujoco pins `mujoco>=3.2,<4`. MuJoCo reported a weld's torque wrongly before 3.14.0, and joint springs that
  yield arrived in 4.0.0.
- PhysX and Isaac Sim report a joint's stated friction and do not model it. Gazebo reads a `mimic` and does not
  enforce it.

## 2. The proposal

One sentence states the gap: **a simulation knows a connection only if it moves.** The steps below close it in an
order where each is useful alone. Steps 1 to 4 keep "PartCAD has no fixed joints" true: nothing new is written into
any engine's model.

### Step 1. Report every connection's load, moving or not

Add `connections` to a reading, one entry per connection of the assembly, under the name the connection already has
(`joint:`, else `<link>-<target>`):

```json
"connections": {
  "motor-bracket": {
    "kind": "rigid", "from": "bracket", "to": "motor",
    "at": [12.0, 0.0, 3.0],
    "force": [0.1, 0.0, -4.9], "torque": [0.0, 0.21, 0.0],
    "axial": -4.9, "shear": 0.1, "bending": 0.21, "torsion": 0.0
  }
}
```

`at` is the contact frame's origin, where the two ports meet. `force` and `torque` are in the world's frame, as every
load is. `axial`, `shear`, `bending` and `torsion` are the same wrench resolved along and across the contact frame's
Z, which is what a fastener check reads.

**No engine has to change for this.** A link is placed once, against a link already placed, so the connections
inside one rigid body form a tree. Cutting that tree at a connection leaves a set of parts S on the far side, and
what the connection carries is what makes S move as it does:

- force: the sum over S of each part's mass times its acceleration, less every outside load on S;
- moment about `at`: the same balance for rotation.

A run already reports all of it: the body's `acc`, `angvel` and `angacc`, each part's placement in its body
(`parts`), and the outside loads with where they act. PartCAD holds each part's mass properties. The result is
exact, and it is free of the artefact the research report warns about, where a weld's reaction depends on solver
settings: no weld is solved.

What it needs:

- **The sidecar says how a body hangs together.** Each rigid node carries its connection's name, the contact
  frame, and its resolved `how:`, beside the label it carries now.
- **Contacts are attributed to parts**, where the engine knows which shape touched: per pair of *parts*, with the
  per-body total kept. This is the one change in each plugin.
- **One helper computes it**, `wrappers/connections.py`, beside `kinematics` and called by every plugin the same
  way. No plugin carries a copy.
- **A joint is reported the same way**, from the `joint` load it has today.

A part placed by `location:` has no connection to report; it stays on the near side of every cut. Where the tree is
not a tree, the run says so and does not guess. Step 3 is the rule for the common case, a seam held by several
fasteners.

### Step 2. Hand the connection loads to FEA

The `/pc:cae-fea-from-sim` skill builds a part's FEA scenario from the loads whose `at` is on the part. With step 1
it also has the wrench at each of the part's connections, so a part in the middle of a body gets a complete free
body. This is the gap section 4.2.1 names, and it costs nothing beyond step 1.

### Step 3. Let a connection say what it holds

Add `strength:` to an interface, a mating and a connection, with the precedence `motion:`, `physics:` and `how:`
already share, and to a port for `connectPorts:`, as `selfScrew` is:

```yaml
strength:
  axial: 2900     # N, pulled apart along the contact frame's Z: tension, withdrawal, pull-out
  shear: 200      # N, across it: slip of clamped faces, a nail's lateral capacity
  bending: 1.2    # N·m about an axis across Z (optional)
  torsion: 0.4    # N·m about Z (optional): what loosens a thread
  preload: 1000   # N the made connection clamps with (optional)
```

Three rules make it PartCAD's rather than a table to fill in:

- **Derived, with the stated value as the override.** A standard interface states its strength as a `%...%`
  expression, as it already states a port's position over its size. The expression may read the mating's
  parameters, the resolved `how:` and the two parts' materials. Two sketches, both illustrative:
  - an M3 mating: `preload: "%turnTorqueMax / (0.2 * 0.003)%"` (T = K·F·d), and `shear` as that preload times the
    friction of the two faces, which materials state per finish since #1062;
  - a nail target: `axial: "%20e-6 * density**2 * d * drive%"`, Eurocode 5's withdrawal of a smooth nail, from
    the wood's density and the `drive` the connection already states.
- **The standards live in the packages, not in the wheel.** `//pub/std/metric/m` and `//pub/std/fastener/nail`
  state their own rules and name the edition. The two Eurocode 5 editions give different withdrawal strengths, so
  the edition is part of the claim.
- **A fastener holds a seam.** A link that is connected to one node and is driven into or through another
  (`interferes:`, or an `alsoConnectPorts:` to the thread it engages) fastens the seam between those two. That is
  `_fastens`, widened to any link whose `how:` says it is screwed, driven, snapped or pressed, and moved into the
  core so that the instruction book and the simulation read one rule.

A seam held by several fasteners shares its wrench by the rigid-plate rule of a fastener group: shear equally,
torsion by distance from the group's centre, axial load and bending linearly across it. The run reports the seam's
total, which is exact, and each fastener's share, which is that rule's, and says which rule it used.

Each connection that states a strength also reports `utilization`, its load over its strength, worst case first.
The judgement stays where the design puts every judgement, in the package's `validation:`:

```yaml
validation: |
  max(c["utilization"] for c in after["connections"].values() if "utilization" in c) < 0.5
```

### Step 4. One connection model for `connect:`, `connectPorts:` and `alsoConnectPorts:`

- **`connectPorts:` takes `motion:`, `physics:` and `joint:`** over the six predefined parameters it already
  takes values for. A hinge between two ports then needs no interface pair, which is what an IFC import and a quick
  mechanism want. This retires "a connection by ports is not a joint".
- **`alsoConnectPorts:` takes `motion:`, `how:` and `strength:`**, fixed by default, and is **held closed** in a
  run. MJCF writes an equality. The design record plans an SDFormat joint between two links of one model, but the
  research found Gazebo's DART refusing a closed loop in a model it loads, so Gazebo may need a detachable joint
  made as the run starts. A URDF cannot state a loop, so the sidecar carries it and each URDF plugin makes its
  engine's constraint. A plugin that cannot hold one refuses, naming it.

This is roadmap step 18, brought forward because steps 1 and 3 need it: a bolt's second end is a further joint.

### Step 5. On request, simulate a rigid connection as one that gives or lets go

For the cases where rigid is the wrong answer: a nailed frame racking (a nail's slip stiffness is about a thousand
times lower than a bolted joint's), a shear pin, a snap fit that releases, a drop test.

- **Gives.** A connection that states a stiffness is a joint whose freedoms are held by springs. PartCAD has both
  halves already: `motion:` and `physics.springStiffness`. MuJoCo runs it, in physical units; engines that cannot
  run a joint of several freedoms refuse it, as they refuse any composite.
- **Lets go.** `strength: {onOverload: release}` asks the run to detach the connection when its utilization passes
  one for several steps in a row. The watching uses the step 1 helper in every engine; the detaching is the
  engine's own (the last column of the table above).
- **One constraint per seam, not per fastener.** Several welds between the same two bodies share load as the solver
  pleases, so a seam is held once, at its group's centre, with the group's strength.

This is the only step that writes something new into a model, and it is opt-in per connection. It needs sim-mujoco
to move its floor to MuJoCo 3.14 or later.

### Step 6. Simulate making the connection

`how:` already says everything a driven step needs: where the item starts (`pushDistance` back along
`pushDirection`), the most force and torque (`pushForceMax`, `turnTorqueMax`), the thread (`threadStep`) and what
holds each end. A check can run it: the item on a slide or a screw joint along the insertion axis, driven within
those limits, and the claim is that it seats.

- A thread is the ideal screw joint MuJoCo and Gazebo already run, with friction on its turn.
- A nail or a self-tapping screw needs a resistance that grows with depth. No engine ships one, so it is a force
  law in the core that a plugin applies each step.
- It needs roadmap step 13 (`drive:` inputs) first.

Real thread contact stays out of scope. It works only with signed-distance collision on a GPU, which depends on
collision geometry (section 5.4), and its settings are tuned for stability rather than validated.

## 3. What each step asks of each engine

| | MuJoCo | PhysX, Isaac Sim, PyBullet | Gazebo | Webots |
|---|---|---|---|---|
| 1. Connection loads | contacts per part | contacts per part | needs contact forces and acceleration first; until then only bodies nothing touches | cannot: reports no forces, and says so |
| 3. Strength, utilization | none beyond step 1 | none beyond step 1 | as step 1 | cannot |
| 4. Further joints held | equality | a constraint from the sidecar | a joint in the model, or a detachable joint | `SolidReference` |
| 5. Gives | joint springs | one freedom only | one freedom only | one freedom only |
| 5. Lets go | switch the equality off | break force, or remove the constraint | detach | `Connector` strengths |
| 6. Driving | slide and screw | slide only | slide and screw | slide only |

## 4. Order and size

| Step | Where the work is | Size |
|---|---|---|
| 1 | core helper, sidecar, a small change in each plugin | medium |
| 2 | the skill | small |
| 3 | schema, connection resolution, expressions, the two standard packages | medium |
| 4 | schema, joint builder, three exporters, sidecar | medium |
| 5 | exporters and every plugin | large |
| 6 | core force law, plugins, and roadmap step 13 before it | large |

I recommend 1, 2 and 3 first: they answer "does this connection hold?" for every screw and nail in every engine
that reports forces, without changing how anything is simulated.

## 5. Decisions

1. **Where the judgement goes.** I propose `utilization` as a number a `validation:` reads, as the design has it.
   The alternative is a built-in failure when any stated strength is exceeded.
2. **Where the fastener rules live.** I propose `%...%` expressions in the standard packages. The alternative is a
   plugin kind of its own, as FEA has.
3. **Whether `connectPorts:` may be a joint** (step 4). It reverses a documented rule.
4. **Whether step 5 is wanted at all yet**, or whether reporting is enough for now.

## 6. What I did not verify

- The engine constraint and break APIs in the last two table columns are from the research report, not from a run.
  SAPIEN's way of making a joint outside an articulation is the one I am least sure of.
- Whether each engine can name the shape a contact touched, which step 1's per-part contacts depend on. MuJoCo
  can; I did not check the other three.
- Nothing here was run. The free-body arithmetic in step 1 is standard, but it has not been tried against a
  reading.

## 7. Two things found on the way

- The design record's engine table (section 11) lists MuJoCo and Gazebo only; the index now has six.
- The nail package says `snapIn` for a nail and states no strength; its lumber states the wood, so step 3 has what
  it needs there.
