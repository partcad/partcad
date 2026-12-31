###########################
Use what others have made
###########################

A package can use the objects of any package it depends on, by name, as ``//<dependency>/<path>:<object>``.
PartCAD has no dependency built in, not even on the public repository: a package sees only what its
``partcad.yaml`` declares.

.. _howto-dependency:

===================
Use another package
===================

In the IDE
  Display the package itself and open **Operations** > **Dependencies**: what the package declares, each with the
  branch it tracks and the commit it is pinned to, and the packages its objects use without declaring them, each
  with a **Declare…**. **Add dependency…** adds one; **Update** moves the pin of one that tracks a branch, and
  **Remove** takes one out. The Explorer lists a dependency's objects under it once it is declared.

On the command line
  .. code-block:: shell

    pc ops deps add sim-mujoco https://github.com/partcad/partcad-sim-mujoco.git    # tracks the default branch, pinned
    pc ops deps add pub https://github.com/partcad/partcad-index.git --track main   # tracks the branch you name
    pc ops deps add parts ../shared-parts                                            # a directory on this machine
    pc ops deps list                     # what is declared, and what is used without being declared
    pc ops deps update sim-mujoco        # move one pin to where its branch is now; --all moves every one
    pc ops deps remove sim-mujoco

  A ``git`` dependency is pinned to the commit its branch is at when it is added, and stays there -- loading a
  package never moves it -- until ``pc ops deps update`` does. See :ref:`pinning-dependencies` for why, and
  :doc:`/config_package` for every kind of dependency. To see what the package sees without one, comment it out
  (prepend ``#``) and run ``pc list packages`` again.

With an agent
  ``/pc:ops-deps-add`` adds the dependency, pins it, fetches it, and checks that the objects you meant to use
  resolve through it.

.. _howto-search:

=======================
Find an object to reuse
=======================

Before modelling a fastener, a motor or a profile, look for one: the public repository holds thousands, and a
part from it comes with its interfaces, its materials and its supplier.

In the IDE
  Browse the packages in the Explorer and click a part to see it in the Digital Thread. For example, open
  ``//pub/std/metric/cqwarehouse`` and click ``fastener/hexhead-din931``: **Parameters**, at the top of the Digital
  Thread, lists its parameters, and **Apply** redraws it with the values you set.

On the command line
  .. code-block:: shell

    pc list all                               # everything this package declares
    pc list packages                          # the packages it can use
    pc list parts //pub/std/metric/cqwarehouse
    pc search parts -k "hex bolt" -n 10       # by keyword, ranked
    pc search parts -i //<package>:<interface>  # by an interface it connects by
    pc info //pub/std/metric/cqwarehouse:fastener/hexhead-din931

With an agent
  ``/pc:des-search`` searches the packages you depend on, renders what it finds so that it can be looked at, and
  says which one fits and why.
