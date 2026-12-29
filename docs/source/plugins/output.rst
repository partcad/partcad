#################
Output file types
#################

An **output plugin** teaches PartCAD to write a file. ``pc design export`` writes 3D
and CAD files, ``pc design render`` writes 2D projections, and which file types either
of them knows is an ``export:`` or a ``render:`` section -- one subsection per
file type, each naming the script that writes it and the sandbox that script
needs.

PartCAD ships implementations for the formats everybody uses (STEP, BREP, STL,
3MF, OBJ, IGES, glTF, three.js, PNG, SVG, DXF, ...), so a package usually writes
these sections only to **configure** a built-in type -- where its files go, at
what resolution, from which viewpoint. Declaring a ``path`` is what turns the
same section into a plugin.

:ref:`output-files` is the reference for every field and for how the two
sections fall back on each other. This chapter is about the plugin case.

What an output type is for
==========================

- **A format PartCAD does not write** -- a vendor's exchange format, a simulator's
  scene file, a format with a license PartCAD cannot carry.
- **A document rather than a shape**: a report, a label, a cut list, a packing
  slip. Anything a command can be asked to write for an object is a render type.
- **The other half of an** :doc:`importer </plugins/importers>`. Reading a
  format and writing it are one piece of knowledge, so the package that declares
  the reader declares the writer beside it, and ``pc convert`` then moves
  objects between the two.
- **A dialect of a format PartCAD already writes**, where a particular
  downstream tool wants something specific.

Using one
=========

Import the package and name the type, with that package's name in front of it:

.. code-block:: shell

  pc design export -t sim-mujoco:mjcf :cell      # a scene, as a MuJoCo model
  pc design render -t svg :bracket               # a built-in type

A type can also be declared for an object so that it is produced whenever the
object is, with its own parameters -- which is the usual way to use one:

.. code-block:: yaml

  parts:
    panel:
      render:
        sim-mujoco:mjcf:
          prefix: models/

Writing one
===========

.. code-block:: yaml

  export:
    demo:
      path: write_demo.py          # the script that writes the file
      package: <(optional) the package holding it, when not this one>
      extension: demo              # used when the file name is derived
      prefix: <(optional) where the file goes, relative to the package>
      exclude: <(optional) kinds of object not to write this type for>
      reproducible: <(optional) true to require the same bytes every time>
      pythonVersion: <(optional) the sandbox interpreter>
      pythonRequirements:          # what that sandbox needs
        - trimesh==4.5.3
      precision: 6                 # anything else is a parameter of this type

**Which section to declare it in is a promise, not a detail.** An ``export:``
type promises geometry another tool can go on working with; a ``render:`` type
promises an output file and nothing more. A drawing, a picture or a report is the
latter -- declare it under ``render:``, where it stays reachable from both
commands, rather than under ``export:``, where it would promise a part it cannot
deliver.

Two fields are worth dwelling on:

``reproducible``
  Whether the same object has to produce the same bytes every time. It is
  ``false`` by default because the reproducible path is often the slower one;
  every drawing checked in under ``examples/`` sets it, because a checked-in
  file that changes on every run is a diff rather than a baseline. See
  ``output.REPRODUCIBLE_KEY``.

``exclude``
  The object kinds this type is not written for. A sketch has no business being
  exported as an STL, and saying so once here is better than failing per object.

Every request of a ``render:`` type also carries ``credit``: whether the picture
says who drew it, "Rendered by PartCAD" -- ``true``
unless the type declares ``credit: false`` or the run says ``--no-credit``, and
``false`` in every ``export:`` request. PartCAD stamps no file somebody else drew,
so a script that wants its pictures to carry the line draws it, with what
``wrapper_common`` offers, which is what PartCAD's own render types draw it with:

.. code-block:: python

    import wrapper_common

    def process(path, request):
        ...                                       # write the picture at 'path'
        if wrapper_common.credit_wanted(request):
            wrapper_common.draw_credit_svg(path)  # an SVG, in a strip under the drawing
        return {"success": True}

``draw_credit_dxf(document, extents)`` draws it into an ezdxf document, in a strip
under the extents; ``draw_credit_image(image, background)`` into a Pillow image, in
its bottom left corner, read against ``background`` - the ``(r, g, b)`` the picture
was drawn on, or None to take it from what is under the line - with every letter
outlined in it; ``credit_drawer(background)`` is that as a function of the image
alone, which is what renderPM's ``preConvertCB`` takes; and
``credit_frame_drawer(width, height, background)`` hands back a function that draws
it into each RGB frame of a video, its look decided once for all of them. A drawing grows downward by the strip and
nothing in it moves; a raster keeps its size, and the line is drawn smaller in a
small one and left out of one too small for it, which
``credit_left_out(width, height)`` says in words for the result's ``notes``.

.. _output-frames:

A type that takes frames
========================

A ``render:`` type of a simulation's run or of an analysis's result
(``analysis: multibody: render:``, ``analysis: render:``) that says ``frames: mesh`` is handed
the frames of a mesh rather than anything PartCAD drew: ``mesh_frames``, a
directory holding them as ``feed.py`` writes them -- a manifest and one file a
frame, each a header and its arrays (see :ref:`sim-feeds`). Of a run whose plugin
hands over a mesh, they are the stretch asked for (``--from``, ``--to``), with the
frame whose triangles they have; of an analysis's result, PartCAD's reader of
results makes them in the type's own sandbox -- a transient through its steps,
or a mode swinging over ``--duration`` at ``--fps``, the field and the
deformation as asked -- so the type reads one thing whichever it is. A run whose
plugin hands over anything else is refused before it is asked.

.. code-block:: yaml

  analysis:
    multibody:
      render:
        vmesh:
          path: render_vmesh.py
          extension: vmesh
          frames: mesh
    render:
      vmesh:
        path: render_vmesh.py
        extension: vmesh
        frames: mesh

.. code-block:: python

  import os

  import feed

  def process(path, request):
      directory = request["mesh_frames"]
      manifest = feed.decode_manifest(open(os.path.join(directory, feed.MANIFEST), "rb").read())
      for index in range(len(os.listdir(directory))):
          name = os.path.join(directory, feed.mesh_frame_name(index))
          if not os.path.exists(name):
              break
          data = open(name, "rb").read()
          header = feed.decode_mesh_header(data, index, len(data))   # its counts, held to its length
          ...                                                        # 'feed.mesh_sizes(header)' says where each array is
      return {"success": True}

In a container (``container:``) the directory reaches the type both ways files
reach any container: mounted where PartCAD has it, or sent, by its path on the
command line, with the request pointed at where it landed (``useDockerRemote``).
What the type writes is the render, cached under the run's or the result's key
like any other.

A type that writes a file beside its render lists it in its answer's ``files``,
named after the render's file: ``vmesh`` writes the grid it coded the bitstream
on as ``<file>.json``, and answers ``"files": ["run.vmesh.json"]`` for
``run.vmesh``. PartCAD draws every render of a run or a result in a directory of
its own, so what the type writes there comes back with the render from a
container that is sent files, is cached with it, and is handed to the client
beside it: a run of two files, which a client writes as one directory,
``<run>.vmesh/``, holding ``render.vmesh`` and ``render.vmesh.json``. A
listed file named otherwise is not cached, and one that did not come back is
said in a warning. What a type says beside its file -- its ``warnings`` -- is in
the method's answer too, said of the simulation or the scenario it drew, and the
Save dialog of the Digital Thread shows it.

``partcad-render-vdmc``, incubated in PartCAD's repository
(``incubator/partcad-render-vdmc``) until it has one of its own, is the one there
is: ``vmesh``, the frames encoded as MPEG V-DMC by the reference software, in a
container that builds it.

An example
==========

`partcad-sim-mujoco <https://github.com/partcad/partcad-sim-mujoco>`_ and
`partcad-sim-gazebo <https://github.com/partcad/partcad-sim-gazebo>`_ are the
pair to read. Each declares, for one format, all four of the plugins that format
needs: the :doc:`importer </plugins/importers>` that reads it, the output type
that writes it, the :doc:`application entry </plugins/applications>` that opens
it, and the :doc:`simulation plugin </plugins/simulations>` that runs it.

That is the point of the example rather than an accident of packaging. The
export is what the simulator is handed its scene through, so the two cannot
disagree about the format; and because the exporter for a simulation plugin's
``format:`` is looked up in the plugin's own package as well as in the scene's,
a plugin **implements the format it reads**:

.. code-block:: shell

  pc design export -t sim-gazebo:world :workcell    # writes workcell.world plus its meshes
  pc design export -t sim-mujoco:mjcf :cell         # a scene
  pc design export -t sim-mujoco:mjcf :arm          # or an assembly

A package that re-tunes that export for its own scenes still wins over the
plugin's own declaration, which is what ``formatOptions:`` on the simulation
declaration is for: a physics run wants every body free to move, the opposite of
what a scene means on its own.
