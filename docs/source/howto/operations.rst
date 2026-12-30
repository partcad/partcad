##########
Operations
##########

What becomes of an object once it exists: what people say about it, and what changing it reaches. These are the
**Operations** tabs of the Digital Thread and the comments drawn on the 3D view; the skills are ``ops-``. See
:doc:`/digital_thread/lifecycle/operations`. Adding a dependency, which is the **Dependencies** tab, is on
:doc:`packages`.

.. _howto-comments:

======================
Act on review comments
======================

A comment is a thread on a package or on any object in it, about the whole of it or about one face, edge or part,
written into the ``partcad.yaml`` that declares the object -- so it is reviewed, versioned and merged with the
design it is about (see :ref:`comments`).

In the IDE
  Tick **Comments** under the list down the left of the 3D view: every thread on what is on screen is written in a
  callout pinned to the face, edge or part it is about. A click on a face, an edge or a part starts a thread about
  it, and a click on a thread answers it. A comment is Markdown, may have files of the package attached, and is
  signed with ``git config user.name`` on your machine.

On the command line
  .. code-block:: shell

    pc comment list bracket                                         # every thread, with its index
    pc comment add bracket -m "This face is **too thin**." --ref face:12
    pc comment add bracket -m "Thickened to 3 mm." --reply 0       # answer thread 0
    pc comment add bracket -m "See the drawing." --attach drawing.pdf
    pc comment add -m "Ready for review."                          # on the package itself

  ``--ref`` takes a face or an edge by its index, a link path inside an assembly, or a CadQuery or build123d
  selection such as ``'faces(">Z")'``.

With an agent
  ``/pc:ops-comments`` reads the open threads on an object, makes the change each one asks for, checks it, and
  answers the thread saying what was changed -- signed as you, since you are the one it works for, and saying that
  an agent made the change.

.. _howto-impact:

=========================
See what a change reaches
=========================

A part is used by assemblies, an assembly by scenes and by other packages that pin it. Before a change is
committed -- or after, since a revision -- see everything it reaches, what each of those risks, and whether they
still pass their tests.

In the IDE
  Display the object, or the package, and open **Operations**:

  * **Impact** -- what a change reaches: not committed, staged, not staged, or since a revision, and what each
    object reached risks;
  * **Used By** -- what refers to it, how and how many times;
  * **Revisions** -- its revisions, newest first, any one compared side by side with another state; **Stage all**
    and **New revision…** commit the change, after the lint and the tests pass.

On the command line
  .. code-block:: shell

    pc ops used-by --load bracket          # what in this workspace uses the bracket
    pc ops impact --staged --load          # what the staged change reaches, and what it risks
    pc ops impact --since v1.2 --measure --json   # since a revision, and how far each changed part moved
    pc ops impact --test --exit-code       # test what the change reached; fail if anything breaks
    pc ops rev diff --since v1.2 bracket   # what changed in it, as a unified diff
    pc ops rev status                      # what is staged and what is not, by object
    pc ops rev stage bracket               # stage the bracket's files and its declaration
    pc ops rev new -m "Thicker flange"     # commit what is staged, once lint and the tests pass

  See :doc:`/digital_thread/lifecycle/operations` for the states a change can be compared at.

With an agent
  ``/pc:ops-impact`` finds what a change reaches, runs the tests of everything it reached, and says which of them
  the change breaks -- and makes a revision of it only when you ask.

.. _howto-ecn:

=====================
Write a change notice
=====================

The people a change reaches -- purchasing, quality, the shop floor, a supplier -- did not make it, and each of them
asks whether it affects them. A change notice says, from the same answers as the Impact tab: what changed and why,
what it reaches, what each bill of materials gains or loses, what is out of date, and who to tell.

In the IDE
  **Operations** > **Impact**, compared since the revision the notice is about, with **Measure** and **Test**;
  **Revisions** for the change itself, side by side.

On the command line
  .. code-block:: shell

    pc ops impact --since v1.2 --load --measure --test --json   # what changed, what it reaches, what fails
    pc ops rev diff --since v1.2 bracket                        # what changed in it
    pc bom --json //shop/robot@v1.2:robot                       # the bill of materials then
    pc bom --json //shop/robot@WORKTREE:robot                   # and now, with no Build vs Buy choices either
    mkdir -p before
    pc design render -t png --view iso -O before //shop/robot@v1.2:bracket   # and how it looked

With an agent
  ``/pc:ops-impact-ecn`` writes the notice into one folder -- ``ecn.md``, the bill-of-materials delta, the pictures
  before and after, and a manifest -- and names every request for quotation or cost sheet written from an older
  state whose parts have moved since. Whether parts already made are used, reworked or scrapped, and from when the
  change applies, are left to you.
