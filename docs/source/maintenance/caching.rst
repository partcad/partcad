.. _caching:

#######
Caching
#######


PartCAD is capable of caching intermediate and final results of all model compilations.
This can be particularly useful when working with large models or when scripting languages
(like OpenSCAD, CadQuery, build123d, Chili3D or sdf) are used.

Anything PartCAD produces in a sandbox is cached under the environment that
produced it as well as under its own inputs: the interpreter version and the
versions of the CAD libraries installed alongside it. That covers parts and
sketches written as scripts, and equally parts read from CAD files, since the
importer that turns a ``STEP`` file into geometry is itself a script in a
sandbox. Moving a package to another Python or Node.js, or to another version of
Chili3D, therefore re-renders rather than serving what the previous environment
built. ``pc info`` reports that environment for the objects that have one; an
assembly does not, because it is composed from objects that each carry theirs.

That environment is the one the package *declares*, not the sandbox that
happened to run: its interpreter version, its requirements, and the
``dockerImage`` it names, if any. The sandbox types (``conda``, ``venv``,
``none``, ``docker``, ``remote``) are expected to be reproducible and
equivalent, so switching between them, or between machines that use different
ones through a shared cache tier, finds the entries the other one wrote. A
``none`` sandbox running a host interpreter other than the one declared warns
about it and is cached as the declared one.

At the moment code-CAD caching is experimental and can be enabled by using the following configuration:

  .. code-block:: yaml

    # ~/.partcad/config.yaml
    cacheDependenciesIgnore: True

Cache tiers
===========

The cache is a hierarchy of tiers, each with its own switch, because what is
worth keeping in memory is not what is worth a file, and neither is what is
worth a network round trip:

======================= ============================================================ ==========
Tier                    Where it keeps things                                        Default
======================= ============================================================ ==========
``cacheMem``            This process's memory. Nearest, and lost on exit.            on
``cacheFiles``          A directory under the internal state directory. Local.       on
``cacheRemote``         A memcached server, shared by a team or a CI fleet.          off
``cacheBucket``         A bucket in S3, Google Cloud Storage or Azure Blob Storage.  off
                        Outlives all of the above.
======================= ============================================================ ==========

A read walks them in that order and stops at the first hit; a write offers the
entry to every tier whose size window accepts it. The two shared tiers are off
by default because they need an address that only a deployment can supply:

  .. code-block:: yaml

    # ~/.partcad/config.yaml
    cacheRemote: True
    cacheRemoteServer: memcached.example.com:11211

    cacheBucket: s3://my-partcad-cache/partcad/
    cacheBucketRegion: us-east-1

Each tier also takes ``...MaxEntrySize`` and ``...MinEntrySize`` to set the
window of object sizes it accepts, and ``...MinBuildTime`` -- in seconds -- for
how long an object has to have taken to build for the tier to keep it:

=========================== =======
Setting                     Default
=========================== =======
``cacheFilesMinBuildTime``  0.01
``cacheRemoteMinBuildTime`` 0.05
``cacheBucketMinBuildTime`` 0.05
=========================== =======

Reading an entry back costs time of its own -- a file read is a millisecond or
two, a round trip to memcached or a bucket tens of them -- so an object built faster than
that is kept in the process's memory instead, and a shared tier is spared an
entry nobody would gain by fetching. Nought keeps everything, as before these
settings existed. An object that memory will not hold either (larger than
``cacheMemoryMaxEntrySize``, or with ``cacheMem`` off) is kept by every tier
whose size window takes it, however fast it was built. A ``basic`` sketch or
part is built in a fraction of a millisecond and is never looked up in or
written to these tiers at all; what is derived from it -- a render, an export,
a test result -- is cached as usual.

The memcached tier takes
``cacheRemoteNamespace`` and ``cacheRemoteExpiration``. The bucket is the next section's.

``cacheRemote`` needs nothing installed, and neither does a bucket of Google's or Azure's. One in S3 needs the ``aws``
extra (``pip install -U 'partcad[aws]'``); enabling it without that reports an error
naming the package to install and leaves the remaining tiers working. See
:doc:`/installation` for both.

A hit in a farther tier is copied into the nearer tiers that missed it, so an
entry another machine put in a bucket is downloaded once and is a local file from
then on. Writes to the two shared tiers are sent in the background: a build
does not wait for memcached or a bucket, what is still waiting to be sent is visible
to the process that wrote it, and it is sent before PartCAD exits. What a
shared tier answered it does not hold is believed for a minute, so the many
lookups of entries that are usually absent -- a part's components, its
properties -- cost a round trip a minute rather than one each.

A bucket
========

``cacheBucket`` names it, whichever cloud it is in:

============================================ =====================================================================
``cacheBucket``                              Who PartCAD is there
============================================ =====================================================================
``s3://<bucket>/<prefix>``                   Whoever the AWS tools would be: ``AWS_PROFILE``, ``aws sso login``, a
                                             machine's role. ``cacheBucketProfile`` names a profile for the cache
                                             alone. ``cacheBucketRegion`` is the bucket's, and
                                             ``cacheBucketEndpointUrl`` an S3-compatible store that is not AWS.
``gs://<bucket>/<prefix>``                   The machine or the pod it runs on, else ``gcloud auth
                                             application-default login``.
``az://<account>/<container>/<prefix>``      The pod's or the machine's identity, else ``az login``.
============================================ =====================================================================

For the last two, ``cacheBucketCredentialCommand`` is a command that prints a token instead, or JSON with ``token`` and
``expiry``. A credential in the URL is refused.

**Whoever can write the bucket is trusted by everybody who reads it.** An entry is found by the hash of what it was built
from, and what is stored under that name is taken for the result. So let a server or a CI fleet write it, and have
everybody else read it alone:

  .. code-block:: yaml

    cacheBucketWrite: False

Whoever may read the bucket may read everything that was built into it. Reading takes two permissions, an object's and the
listing of what is under the prefix: without the second a store answers "not allowed" where it means "not there".

A bucket that cannot be reached is not an error: what is in it is built instead. One that does not let you in, or that
there is no credential for, is said once in the log, and ``pc healthcheck --filters cache`` says which it is.

A PartCAD server can keep its cache in one, and ``pc remote use`` has a workspace read it: see :doc:`/server/clients`.

``cacheS3``, ``cacheS3Bucket``, ``cacheS3Prefix``, ``cacheS3Region`` and ``cacheS3EndpointUrl`` are the older way to say an
``s3://`` one, and mean what they did. Where they name one place and ``cacheBucket`` another, the second is used.

Cache keys
==========

An object is cached under a hash of what produces it: its configuration (less
the keys that only describe it, such as ``desc``), the environment it is built
in, and the files it is built from. A file contributes a digest of all of its
content, but never its path or its modification time, so a fresh clone on
another machine produces the same keys and a shared tier is shared. The digest
is worked out again only when the file changes, and a file of 1 MB or more is
not read again by the next process either.

Where an entry is keyed by geometry rather than by declaration -- the
tessellation the IDE draws, and the measurements and section views worked out
from a shape -- the key is a digest of the shape's BREP itself, and of the
colours and materials stated on its faces, never of the
compressed bytes it travels in, so machines whose compressors differ (Python
3.14's built-in zstd and the ``backports.zstd`` earlier Pythons use) share
those entries too.

An object made out of others is keyed on theirs as well: an ``extrude`` or
``sweep`` on its sketch, a ``boolean`` part on its two parts, a ``compound``
part on its assembly, an ``assy`` assembly on everything it links to. Editing a part rebuilds every assembly that
uses it, and an object with ``cache: false`` makes everything built out of it
uncached too.

Exports, renders, analyses, routes and simulations
==================================================

What ``pc design export``, ``pc design render``, ``pc cae``, ``pc design cam`` and ``pc qual test --simulation``
produce is cached in the same tiers: the result (the warnings, the findings,
what the route implementation counted, or what the simulator reported) together
with the files the run wrote -- the exported file or the picture, the analysis
model, the route program, or the whole run directory of a simulation, with the
scene, its meshes and whatever the plugin left there. Asking the same question
again puts the files back where that run asks for them and runs nothing. The
analysis, ``cam`` and ``sim`` checks of ``pc qual test``, the IDE's analysis tabs,
and ``pc convert`` go through the same cache.

An exported or rendered file is cached together with anything its
implementation wrote beside it -- the meshes a URDF file names, the ``.bin``
next to a ``.gltf`` -- and that is only possible because the implementation
says what it wrote: an implementation returns ``files``, a list of paths
relative to the directory of the file it was asked for, and an empty list when
it wrote nothing else. Every implementation PartCAD ships says so. One that does
not -- written before this existed -- still works, and runs every time.

The file's name is not part of the question. The files an implementation writes
are named after the one it was asked for -- ``logo.urdf`` and
``logo_meshes/bolt.stl`` -- so what is kept is the part each adds to the name
they share, and asking for ``robot.urdf`` puts back ``robot.urdf`` and
``robot_meshes/bolt.stl``. A name ending differently -- ``xyz.JPEG`` for a
picture kept as ``abc.jpg`` with ``abc.colors.txt`` beside it -- leaves nothing
to name the other files by (a difference of case does not count), and neither
does a new name for files that name each other inside them, as a URDF file names
its meshes: either is produced again. A filtered view (``--filter``) is keyed as
the object it is a view of plus the links it keeps, and the pictures of an
assembly instruction book as the assembly and the step.

PartCAD's own sandboxed steps are cached the same way: the tessellation the IDE
draws an object with, the PDF of an assembly instruction book, and the length a
connection is pushed through. Those are keyed on exactly what the sandbox is
handed -- the text and the pictures of the book, the geometry of each shape --
so showing an object again, or printing the same book again, starts no sandbox.
The tessellation is kept a shape at a time, keyed on that shape's exact geometry
and on how finely it is drawn, so an assembly shown after one of its parts was
edited sends that part, and nothing else, to be tessellated again.

The question is the object's own cache key plus everything the run adds to it:
the boundary conditions and where they landed, a route's job and the machine it
is cut on, the implementation and every option it resolved to, the sandbox it
runs in, the content of its script, and every Python module of the package it
comes from -- the helper a plugin's scripts share as much as the scripts -- with
the commit that package is at when it was fetched from a repository, and the
version its script and the wrapper that runs it report (the ``CACHE_VERSION``
each states). Changing any of those runs it again, so a plugin release that
changed only a helper is seen. What a run writes into a package, a model or a
picture, is not part of the question, and neither is where the package is on
disk or when its files were last touched. A simulation's ``validation:`` is not part
of the question: it is evaluated again on every run, so editing it re-judges the
cached run rather than repeating it. What a simulation's question is made of,
and how ``pc qual test``'s verdict on one is kept, are in :ref:`sim-caching`.

Only answers are cached: an export, an analysis, a route or a simulation that failed is run again
next time, since installing a missing solver changes no key. An object with
``cache: false`` has nothing derived from it cached either. The tiers' maximum
entry sizes apply as usual, to what is stored -- an answer is packed to see
whether it fits ``cacheFilesMaxEntrySize``, so an 85 MB model that packs to
30 MB is kept, and one whose files are more than eight times the limit is not
packed at all, since no real model or result packs that small -- but their
minimum sizes do not, because no solver's answer is too small to be worth
keeping.

``pc qual test`` also remembers each check's verdict on each object, and a failure it
remembers keeps what the check said about it, as does a pass that warned of
something (``defects``' faces and edges): read back, it repeats the reason or the
warning and says that it was remembered from an earlier run. ``pc --cache-bypass qual test``
works every verdict out again.

``pc --cache-bypass <command>`` (or ``PC_CACHE_BYPASS=1``, or ``cacheBypass: True``)
bypasses every tier for one run: nothing is read from a cache and nothing built
is written to one.

The daemon keeps packages loaded between commands. Before each command it
compares the ``partcad.yaml`` of the packages the command is about, and of every
package they declare as a dependency, with what it read, and reloads a package
that changed together with the packages underneath it. It does the same for a
package any of whose objects was made from a file that has changed since -- a
script, a STEP file, anything a part was read from -- and for every package
holding something made out of such an object, so that an assembly placing an
edited part is made again too. The packages the command is about are compared
before every command, so an edit you just saved is what the next command sees;
the packages they depend on, and in a recursive command the packages underneath
them, at most once every 15 seconds.

A file of up to 128 KiB is compared by all of its content, so that any edit is
seen however quickly it follows the last one, and a file saved again unchanged
is not a change. A bigger one is compared by its size, the times it was written
and changed, and its first and last 64 KiB, so that a STEP file of hundreds of
megabytes is not read whole before every command. The one edit that can go
unseen is one that keeps the size of such a file, touches only its middle, and
lands within one tick of the file system's clock (about 16 ms on Windows) of the
write before it. ``fileFingerprintSampleSize`` (``PC_FILE_FINGERPRINT_SAMPLE_SIZE``)
sets how much is read from each end, in bytes; a file of up to twice that much
is read whole:

.. code-block:: yaml

    # ~/.partcad/config.yaml
    fileFingerprintSampleSize: 262144  # 256 KiB; files of up to 512 KiB are read whole

A daemon reads it from the configuration it was started with, and restarts when
that file changes.

This is only how a change is noticed. What an object is cached under is a digest
of all of every file it was made from, whatever this is set to.
