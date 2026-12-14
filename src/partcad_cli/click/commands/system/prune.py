#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os
import shutil

import rich_click as click

import partcad as pc
from partcad import docker_prune, runtime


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
def cli(cli_ctx, stale: bool) -> None:
    """Clean up after the ``docker`` sandbox, and the records runs left.

    A record - what an analysis or a simulation kept of its run, for an
    export - is derived data under PartCAD's state directory ('analyze/' and
    'simulate/', see 'partcad.records'): removing it costs the next export a
    run, or a read from the cache. Left alone by '--stale', which removes what
    is out of date, and a record is not.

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
            if not runtime.docker_available():
                pc.logging.info("No container runtime here, so there is nothing of PartCAD's to remove.")
                return

            import docker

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


def _remove_records(state_dir) -> None:
    """Remove the records analyses and simulations left under 'state_dir', saying what went."""
    for name in RECORD_DIRECTORIES:
        path = os.path.join(state_dir, name)
        if not os.path.isdir(path) or os.path.islink(path):
            continue
        with pc.logging.Action("Records", name):
            try:
                shutil.rmtree(path)
                pc.logging.info("Removed the records of runs: %s" % path)
            except OSError as e:
                pc.logging.error("Could not remove the records of runs in %s: %s" % (path, e))
