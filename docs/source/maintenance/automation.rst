##########
Automation
##########


PartCAD allows you to set CLI options and override user configurations specified in
``~/.partcad/config.yaml`` using environment variables. This can be particularly
useful for setting configurations dynamically or in environments where modifying
configuration files is not feasible.

Generally, all of PartCAD's environment variables are prefixed with ``PC``.

For CLI options, the environment variable prefix depends on the command being
used. You can use the `--help` option to determine the corresponding environment
variable for each CLI option.

    Here are some examples:

      .. code-block:: bash

        # Equivalent to: pc add part --desc "testing" scad test.scad
        PC_ADD_PART_DESC="testing" pc add part scad test.scad

Note that, these environment variables will be overridden if the CLI option is specified.

For user configurations, the environment variables are of the format ``PC_`` followed by the
configuration option name in upper snake case (camelCase word boundaries become underscores).
For example, to override the ``pythonSandbox`` configuration, you would set the environment
variable ``PC_PYTHON_SANDBOX``.

Note that environment variable names are case-sensitive. Always use uppercase letters
for the ``PC`` prefix and the rest of the variable name, as shown in the examples above.

In this case, these environment variables will take precedence over the values specified in
``~/.partcad/config.yaml``.


The settings of one workspace
=============================

A workspace can have settings of its own, over yours, in two files. They are read by every ``pc`` command run in that
workspace and, through ``pc``, by the editor extensions, and by nothing in any other workspace. From the weakest to the
strongest:

#. PartCAD's own defaults;
#. ``~/.partcad/config.yaml``, yours;
#. ``.partcad/config.yaml`` beside the workspace's ``partcad.yaml``, the repository's;
#. ``config.yaml`` in PartCAD's state directory, under ``workspaces``: yours again, for this one checkout;
#. the ``PC_*`` environment variables;
#. the command line.

``pc config`` names both, whether or not they are there, and says of each value whose it is.

**The checkout's** takes any option of ``~/.partcad/config.yaml`` but ``internalStateDir``, which says where the file is.
``pc remote use`` writes it, and you may edit it. It has to be yours, and writable by nobody else. It belongs to the checkout
by its path: a copy, or one that was moved, has none.

**The repository's** comes with a clone, for everybody who checks it out, and so says less: which PartCAD server serves the
workspace, and which cache. ``pc remote use --save`` writes it. Of it only these are taken, and any other option is passed
over with a warning that names it:

- ``remote``, ``remoteCacheOnly``, ``remoteNoCache``;
- ``remotes``, each with its ``url`` (``https://`` alone), ``workspace``, ``auth`` (``type`` as ``oidc`` or ``token``,
  ``issuer``, ``clientId``, ``loginToken``) and ``cache``;
- ``cacheBucket``, and with it ``cacheBucketRegion``, ``cacheBucketEndpointUrl`` and ``cacheBucketWrite``.

:doc:`/server/clients` says what else keeps a clone from doing harm with them.


Parameter Configuration
=======================


The configuration file (``~/.partcad/config.yaml``) allows users to define
reusable parameters, which can be accessed dynamically within the provider configurations.

In ``~/.partcad/config.yaml``, parameters are stored under a parameters section.

Example:

  .. code-block:: yaml

    # ~/.partcad/config.yaml
    parameters:
      object_id:
        <parameter name>: <parameter value>


Object IDs are used to reference different
types of objects within a package, such as sketches, parts,
assemblies, scenes, interfaces, and providers.


Accessing Parameters in Providers
=================================

In the providers section, parameters can be referenced dynamically
using a function ``get_from_config()``, ensuring that sensitive
or reusable values (e.g., API keys, URLs) do not need to be
hardcoded multiple times.

Example:

  .. code-block:: yaml

    # ~/.partcad/config.yaml
    providers:
      <provider name>:
        type: <store|manufacturer|enrich>
        url: <...>
        parameters:
          url:
            type: string
            default: {{ get_from_config() }}
