#########
Tutorials
#########

A tutorial builds one product from an empty directory to a verdict, a step at a time, and every step is shown three
ways: in the :ref:`PartCAD IDE <partcad-ide>`, on the command line, and through an AI agent's skills. Each one is
written to be followed from beginning to end; to look up how one particular thing is done, see the
the :doc:`how-to guides </howto/index>` instead.

.. toctree::
   :maxdepth: 1
   :hidden:

   printed_stand.rst
   garden_chair.rst
   carport.rst
   delivery_van.rst
   quadcopter.rst
   glider.rst
   boat.rst

:doc:`A printed stand under load <printed_stand>`
  A 3D-printed stand, shaped like a table, carries a block of steel in the middle of its top. You model the stand
  and the block, say how the stand is printed, put the two together in an assembly, show in a simulation that nothing
  moves, and turn what the simulation measured into a stress analysis of the stand. The analysis first finds that a
  light print would break, which printing denser fixes; then that the top sags too far, which no infill fixes and a
  thicker top does. It teaches materials and interfaces, ``basic`` and ``boolean`` parts, a part that *is* its print,
  an assembly, a simulation, an FEA scenario -- written by an agent skill or by hand -- strength and stiffness as two
  separate questions, and ``pc qual test`` failing and passing for the same reasons the IDE shows.

:doc:`A garden chair in a gale <garden_chair>`
  Does a plastic chair stay on the patio? You write the wind down as a requirement, are told first that nobody knows,
  because nobody said what the patio is made of, and then that a gale takes the chair, and give it a base that holds it. A
  solver of flows is asked the same question for comparison, and a simulation shows what the chair does when it goes. It
  teaches a flow *around* an object, the scene it is in, friction, a sweep, margins, and a requirement that states what it
  has to hold under.

:doc:`A carport in a storm <carport>`
  A roof on four posts is not pushed over but lifted, which the quick answer leaves out. You have the flow solved, hand what
  it does to one post to a stress analysis, and keep a sign's own frequency clear of the one the wind shakes it at. It
  teaches when a screening is not enough, a wind that is slower near the ground, and one analysis feeding another.

:doc:`A delivery van's drag <delivery_van>`
  What the air holds a van back with at 110 km/h, on a road that goes by under it; whether a lower tail helps; and what a
  crosswind does. It teaches coefficients, a moving ground, and how to tell a difference from the error of a mesh.

:doc:`A quadcopter's lift <quadcopter>`
  What hovering costs in watts, whether the battery lasts half an hour, what the arms take back of the thrust, and how fast
  the thing can go when it leans. It teaches rotors, stated by what they sweep and how hard they push.

:doc:`A glider that flies straight <glider>`
  An aeroplane with its battery in the wrong place turns over, whatever its wing is like. You find where the battery has to
  be, what it glides like and how slowly it can go, bend its spar with the lift of its own wing, and let it fly. It teaches a
  sweep of the nose, the static margin, and a flow handed to a simulation.

:doc:`A boat that comes back up <boat>`
  An open boat rights itself until water comes in over its side, and ballast does not move that. You give it side decks, ask
  what waves do to it, and trim a submersible until it hangs level. It teaches what floats: free surfaces, righting arms and
  still water.
