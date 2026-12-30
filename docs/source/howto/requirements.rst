############
Requirements
############

What an object was asked to be, written down before what it is, so that what it is can be checked against it.
This is the **Requirements** tab of the Digital Thread, in front of Design, and the skill is ``req-``. See
:doc:`/digital_thread/lifecycle/requirements` for what a requirement can say.

.. _howto-requirements:

==========================
Write down what it must be
==========================

A requirement is a feature in words ("takes an M3 screw from either side"), a port or an interface the object must
have, a physical property within limits (a mass, a centre of mass, its overall dimensions), a match against another
object, what buying one may cost (in a currency), or something it must or must not have (a material, a private
dependency). A feature about how the object behaves can say when it has to hold and what has to be measured then, and
is then checked by the analyses and simulations that name it. Any value may be a constraint on the object's parameters, worked out with ``%...%`` for every instance
that is checked: ``mass: "<=%width * 0.0005%"``.

In the IDE
  Display the object and open **Requirements**. Each list has an **Add** button, whose form writes the
  requirement into the object's ``partcad.yaml`` on **Save**; the pencil and the bin on a row edit and remove it, and
  **Undo** puts the last change back. Each
  port, interface and physical property gets a green or a red mark for whether the object meets it -- **Show only
  unmet** lists the red ones alone -- and each
  feature says what validates it: a simulation, an analysis scenario, or **Needs review** -- a person, or an agent,
  reading the evidence with ``/pc:qual-test``. One that states its conditions says which scenario ensures it, or why
  none does.

On the command line
  .. code-block:: shell

    pc req add feature bracket mount "Takes an M3 screw from either side"
    pc req add feature bracket holds "Carries a full shelf" --condition kind=fea \
        --condition 'load.shelf=>=200 N' --expect 'peak_displacement <= 1'   # a scenario has to ensure it
    pc req add port bracket top --direction 0 0 -1              # faces down
    pc req add interface bracket m3-hole --instance left --instance right
    pc req add physics bracket mass --value '>0,<=0.05'         # kg
    pc req add physics bracket dimensions --vector '%width%' null '<=5'   # mm, as wide as it is asked to be
    pc req add price bracket USD --value '<=12'                 # what buying one may cost
    pc req add has bracket material                             # it must say what it is made of
    pc req list --verify bracket                                # every requirement, and whether it holds
    pc req test bracket                                         # the same, as a check that fails

  ``--replace`` rewrites a requirement that is there already, and ``pc req remove <kind>`` takes one out. See
  :ref:`pc-req` for every kind and its options.

With an agent
  ``/pc:req-add`` writes the requirements of an existing object in terms of what it is for rather than how it is
  modelled now, and checks which of them the object meets. ``/pc:des-part-gen`` writes a new part's requirements
  before its geometry, the same way.
