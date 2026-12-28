#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os
import typing

import rich_click as click

import partcad as pc
from partcad import docker_prune, runtime

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.option(
    "--stale",
    is_flag=True,
    default=False,
    help=(
        "Remove only what is out of date: images built for another PartCAD release, and containers nothing is "
        "using. The records of runs are left"
    ),
)
@click.command(
    help=(
        "Remove the containers and images PartCAD created, and the records analyses and simulations left under "
        "its state directory"
    )
)
@click.pass_obj
def cli(cli_ctx: "CliContext", stale: bool) -> None:
    """Clean up after the ``docker`` sandbox, and the records runs left.

    A record - what an analysis or a simulation kept of its run, for an
    export - is derived data under PartCAD's state directory ('analyze/' and
    'simulate/', see 'partcad.records'): removing it costs the next export a
    run, or a read from the cache. Left alone by '--stale', which removes what
    is out of date, and a record is not. A record a run holds ('records.hold')
    is left, and said.

    Only what carries PartCAD's labels, and that is the whole point: a machine
    running PartCAD is a machine somebody also uses for other things, and a
    command that removed an image it did not put there is one nobody dares run
    twice. An unlabelled image -- a third-party one whose author did not adopt
    the convention -- is left alone and has to be removed by hand.
    """
    with pc.telemetry.set_context(cli_ctx.otel_context):
        with pc.logging.Process("Prune", "global"):
            if not stale:
                _remove_records(pc.user_config.internal_state_dir)
            # A serving process's copies of models are no record anybody keeps:
            # those of one that has ended go whatever was asked (review R5 of
            # the N re-check).
            _remove_held_models(pc.user_config.internal_state_dir)
            # And the cache entries a process killed while it stored them left
            # half written, whatever was asked (review G5 of the D re-check).
            _remove_partial_cache_entries(pc.user_config.internal_state_dir)
            if not runtime.docker_available():
                pc.logging.info("No container runtime here, so there is nothing of PartCAD's to remove.")
                return

            import docker
            import docker.errors

            client = docker.from_env()

            # Containers first. An image cannot be removed while a container
            # made from it exists, so the other order removes nothing and says
            # so once per image.
            containers = docker_prune.managed_containers(client, stale_only=stale)
            for container in containers:
                name = docker_prune.name_of(container)
                with pc.logging.Action("Container", name):
                    try:
                        container.remove(force=True)
                        pc.logging.info("Removed container: %s" % name)
                    except docker.errors.NotFound:
                        # Somebody else removed it between the listing and here,
                        # which is the outcome this asked for.
                        pc.logging.info("Already gone: %s" % name)
                    except Exception as e:
                        # Anything else left the machine holding what the user
                        # asked to be rid of. 'error' rather than 'warning'
                        # because that is what makes 'pc' exit non-zero; the
                        # loop goes on, so one stuck container does not keep the
                        # rest.
                        pc.logging.error("Could not remove container %s: %s" % (name, e))

            images = docker_prune.managed_images(client, stale_only=stale, version=pc.__version__)
            for image in images:
                name = docker_prune.name_of(image)
                with pc.logging.Action("Image", name):
                    try:
                        client.images.remove(image.id, force=False)
                        pc.logging.info("Removed image: %s" % name)
                    except docker.errors.ImageNotFound:
                        pc.logging.info("Already gone: %s" % name)
                    except docker.errors.APIError as e:
                        # "still in use", by a container this run did not choose
                        # -- a running one under `--stale`. Not a failure: the
                        # user asked for what is safe to remove, and this is the
                        # answer to that.
                        pc.logging.warning("Kept image %s: %s" % (name, e))
                    except Exception as e:
                        # Not the registry saying no, then. Something else went
                        # wrong, and the command should say so on the way out.
                        pc.logging.error("Could not remove image %s: %s" % (name, e))

            if not containers and not images:
                pc.logging.info("Nothing to remove%s." % (" that is out of date" if stale else " that PartCAD created"))


# What the records of runs are kept under, in the state directory: an
# analysis's ('records.analysis_directory') and a simulation's
# ('simulation.run_directory').
RECORD_DIRECTORIES = ("analyze", "simulate")
# And where a run's feed is spooled ('partcad.feeds.SPOOLS'): a spool no run
# holds is a dead run's, and a link or anything else there is what a plugin left
# in a spool's place.
SPOOL_DIRECTORY = os.path.join("cache", "feeds")


def _remove_records(state_dir) -> None:
    """Remove the records analyses and simulations left under 'state_dir', saying what went and what is in use.

    One record at a time, each only if no run holds it ('records.hold'): a run
    in progress - an export reading its record after it ran - keeps its own, and
    is said. Nothing below the directory of records is reached through a link.
    """
    from partcad import records

    for name in RECORD_DIRECTORIES + (SPOOL_DIRECTORY,):
        path = os.path.join(state_dir, name)
        if not os.path.isdir(path) or os.path.islink(path):
            continue
        what = "spool(s) of runs' feeds" if name == SPOOL_DIRECTORY else "record(s) of runs"
        held = "spool(s) of runs' feeds" if name == SPOOL_DIRECTORY else "record(s)"
        with pc.logging.Action("Records", name):
            removed, in_use, failed = 0, [], []
            try:
                entries = sorted(os.listdir(path))
            except OSError as e:
                pc.logging.error("Could not list the records of runs in %s: %s" % (path, e))
                continue
            # A lock file is its record's, and goes with it.
            stems = sorted(
                {
                    entry[: -len(records.LOCK_SUFFIX)] if entry.endswith(records.LOCK_SUFFIX) else entry
                    for entry in entries
                }
            )
            for stem in stems:
                record = os.path.join(path, stem)
                try:
                    if records.removed_unless_in_use(record):
                        removed += stem in entries
                    else:
                        in_use.append(stem)
                except OSError as e:
                    failed.append("%s (%s)" % (stem, e))
            records.remove_empty_records_directory(path)
            if removed:
                pc.logging.info("Removed %d %s: %s" % (removed, what, path))
            if in_use:
                pc.logging.info("Left %d %s a run is using, in %s: %s" % (len(in_use), held, path, ", ".join(in_use)))
            if failed:
                pc.logging.error("Could not remove the records of runs in %s: %s" % (path, "; ".join(failed)))


def _remove_partial_cache_entries(state_dir) -> None:
    """Remove the cache entries processes killed while they stored them left half written ('sweep_partial')."""
    from partcad import cache_backend_files

    root = os.path.join(state_dir, "cache")
    count, size = cache_backend_files.sweep_partial(root)
    if count:
        pc.logging.info(
            "Removed %d partial cache entry(ies), %.1f MB, left by PartCAD processes that ended: %s"
            % (count, size / 1e6, root)
        )


def _remove_held_models(state_dir) -> None:
    """Remove the copies of models serving processes that have ended left, for each of this user's workspaces.

    Each process keeps its own directory of them in its workspace's daemon
    directory, held in use while it lives ('workspace.HELD_MODELS_DIR'): one
    nobody holds is a dead process's. One held is a live daemon's, and is left
    - and said.
    """
    from partcad import records
    from partcad_utils import workspace

    root = workspace.user_workspaces_dir(state_dir)
    try:
        workspaces = sorted(os.listdir(root)) if os.path.isdir(root) and not os.path.islink(root) else []
    except OSError:
        workspaces = []
    removed, in_use, failed = 0, 0, []
    for name in workspaces:
        parent = workspace.held_models_dir(os.path.join(root, name))
        if not os.path.isdir(parent) or os.path.islink(parent):
            continue
        try:
            entries = os.listdir(parent)
        except OSError as e:
            failed.append("%s (%s)" % (parent, e))
            continue
        stems = sorted(
            {entry[: -len(records.LOCK_SUFFIX)] if entry.endswith(records.LOCK_SUFFIX) else entry for entry in entries}
        )
        for stem in stems:
            try:
                if records.removed_unless_in_use(os.path.join(parent, stem)):
                    removed += stem in entries
                else:
                    in_use += 1
            except OSError as e:
                failed.append("%s (%s)" % (os.path.join(parent, stem), e))
        records.remove_empty_records_directory(parent)
    if removed:
        pc.logging.info(
            "Removed %d directory(ies) of model copies left by PartCAD processes that ended: %s" % (removed, root)
        )
    if in_use:
        pc.logging.info(
            "Left %d directory(ies) of model copies a running PartCAD process holds, in %s" % (in_use, root)
        )
    if failed:
        pc.logging.error("Could not remove the model copies in %s" % "; ".join(failed))
