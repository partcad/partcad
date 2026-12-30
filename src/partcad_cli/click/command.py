#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import atexit
import locale
import logging
import platform
import re
import sys

import rich_click as click
import yaml
import yaml.parser
import yaml.scanner

import partcad_utils
import partcad_utils.logging_remote_client as logging_remote_client
from partcad_cli.click.cli_context import CliContext
from partcad_cli.click.loader import Loader
from partcad_utils import ansi
from partcad_utils import logging as pc_logging
from partcad_utils import telemetry as pc_telemetry
from partcad_utils.parameters import parse_override
from partcad_utils.user_config import user_config as pc_user_config

# partcad's package __init__ used to run this when the CLI imported it; the CLI
# no longer imports the heavy partcad package, so initialize telemetry here.
pc_telemetry.init(partcad_utils.__version__)

global cli_span
cli_span: pc_telemetry.trace.Span | None = None

try:
    locale.setlocale(locale.LC_ALL, "en_US.UTF-8")
except locale.Error:
    # A machine that carries no en_US.UTF-8 locale must not fail before the
    # first command runs. Minimal container images and the bare machines the
    # standalone bundle targets frequently have only "C" generated.
    try:
        locale.setlocale(locale.LC_ALL, "C.UTF-8")
    except locale.Error:
        pass

if True:
    # IMPORTANT:
    # We need to maintain setting default values in both the CLI and the user_config, because of:
    # 1) CLI needs default values to show them to the user
    # 2) CLI pushes the default values to user_config unconditionally (if no user values are set)
    # 3) user_config is used outside of CLI, where CLI default values are not available
    from . import __spec__

    # If the module is loaded from a file, then we are in development mode
    if __spec__.loader.__class__.__name__ == "SourceFileLoader":
        default_environment = "dev"
    else:
        default_environment = "prod"

help_config = click.RichHelpConfiguration(
    color_system="windows" if platform.system() == "Windows" else "auto",
    force_terminal=platform.system() != "Windows",
    show_arguments=True,
    text_markup="rich",
    use_markdown_emoji=False,
)
help_config.dump_to_globals()

option_groups = [
    {
        "name": "Output options",
        "options": ["--verbose", "--quiet", "--no-ansi"],
    },
    {
        "name": "Dependency management options",
        "options": ["--force-update", "--offline", "--devel-index", "--internal-state-dir", "--remote"],
    },
    {
        "name": "Sandbox options",
        "options": ["--python-sandbox", "--javascript-sandbox", "--ignore-bundled-openscad"],
    },
    {
        "name": "Telemetry options",
        "options": [
            "--telemetry-type",
            "--telemetry-env",
            "--telemetry-performance",
            "--telemetry-failures",
            "--telemetry-debug",
            "--telemetry-sentry-dsn",
            "--telemetry-sentry-shutdown-timeout",
            "--telemetry-sentry-attach-stacktrace",
            "--telemetry-sentry-traces-sample-rate",
        ],
    },
    {
        "name": "Performance options",
        "options": ["--threads-max"],
    },
    {
        "name": "Caching options",
        "options": [
            "--cache-mem",
            "--cache",
            "--cache-max-entry-size",
            "--cache-min-entry-size",
            "--cache-memory-max-entry-size",
            "--cache-memory-double-cache-max-entry-size",
            "--cache-remote",
            "--cache-remote-server",
            "--cache-bucket",
            "--cache-s3",
            "--cache-s3-bucket",
            "--cache-s3-endpoint-url",
            "--cache-dependencies-ignore",
            "--cache-bypass",
        ],
    },
    {
        "name": "Other options",
        "options": ["--path", "--help"],
    },
]
# Every top-level command belongs in exactly one of these panels. A command that
# is in none of them is not hidden -- rich-click appends it to a trailing,
# unnamed "Commands" panel below the named ones, which reads as an afterthought
# and is where `search` and `upgrade` sat. `tests/partcad_cli/unit/test_command_help.py`
# fails when a command is listed here twice, is listed but does not exist, or
# exists and is listed nowhere.
command_groups = [
    {
        # `version` and `upgrade` are about this installation of PartCAD;
        # `config`, `system` and `daemon` about the host it runs on, and `login`
        # writes the credentials of a plugin into that host's configuration.
        "name": "Host commands",
        # 'server' and 'remote' beside 'daemon': all three are about which PartCAD
        # does the work, here or on another machine.
        "commands": ["version", "upgrade", "config", "login", "system", "daemon", "server", "remote"],
    },
    {
        "name": "Package commands",
        # 'update' is 'pc ops deps update --all' now, kept for those who know it.
        "commands": ["init", "install", "lint"],
    },
    {
        # `search` sits beside `list`: both enumerate the objects in a package,
        # one filtered by keyword and one not.
        "name": "Object commands",
        "commands": [
            "list",
            "search",
            "add",
            "import",
            # `req` says what an object is required to be, which is written
            # before what it is, and `pc req test` holds the model to it.
            "req",
            # `qual` asks whether an object is what it claims to be, a subtype
            # at a time: its tests (`pc qual test`), its simulations among them.
            "qual",
            # Beside `qual`: the engine a simulation of `qual: sim:` runs in --
            # what it is (`pc sim info`) and what it can be tuned with
            # (`pc sim params`).
            "sim",
            "info",
            # Beside `info`: of everything `info` says about an object, the
            # parameters it takes, which is what `-p` sets.
            "params",
            # Beside `info`: what people said about an object, where `info`
            # says what it is (`pc comment list`), and writing one more
            # (`pc comment add`) -- what the 3D view's "Comments" shows.
            "comment",
            # Beside `info`: `info` says what one object is, and `compare`
            # reads one against another -- the 3D counterpart of the des-sketch-gen
            # skill's `measure.py compare`, which reads two drawings.
            "compare",
            "bom",
            # Beside `bom`: how the user makes things -- what is built and what is
            # bought (`pc manuf bvb`), which decides what `bom` lists, and the
            # shops and the tools it is built with. `pc bvb` is what the first
            # was called before, hidden and silent (see `shims.py`).
            "manuf",
            "convert",
            # Beside `convert`: both leave the package holding something it did
            # not hold before, made out of an object it did. `convert` rewrites
            # one object into another format; `filter` writes a second object
            # made of some of the first one's links.
            "filter",
            # Beside `filter`: a second object out of the first, all of it, and
            # written as the context holds it rather than as the file says it.
            "copy",
            # The IDE's Operations tabs: the revisions of a package or an object,
            # what it depends on, what uses it, and what a change reaches.
            "ops",
            # The IDE's Design tabs: an object written out as data for the next
            # tool (`pc design export`), as a view for a person (`pc design
            # render`) and as the program a machine cuts it with (`pc design
            # cam`). `pc export`, `pc render` and `pc cam` are what the three
            # were called before, hidden and silent (see `shims.py`), and so in
            # no panel.
            "design",
            # Beside `design` because `pc design render -t pdf` writes the same
            # book: this is the one that asks which parts of it to write, and
            # that reads the Build vs Buy choices of this machine.
            "instructions",
            # Beside `design` because that is what it is: the third thing a
            # script produces from a shape, configured in a section of
            # `partcad.yaml` of the same shape as `export:` and `render:`.
            "cae",
        ],
    },
    {
        # Putting an object in front of a person -- `pc ide view` in the Digital
        # Thread, `pc ide open` in another application on this machine -- and
        # asking the IDE what it shows, `pc ide state`. None of them makes
        # anything a package keeps, which is what the panel above is for.
        "name": "Interacting with IDE",
        "commands": ["ide"],
    },
    {
        # The same objects in front of an agent instead of a person: `pc mcp`
        # is what an MCP client starts to drive PartCAD with.
        "name": "Interacting with AI agents",
        "commands": ["mcp"],
    },
    {
        "name": "Workflow commands",
        "commands": ["supply"],
    },
    {
        "name": "Other commands",
        "commands": ["adhoc", "healthcheck"],
    },
]
click.rich_click.OPTION_GROUPS = {
    "partcad": option_groups,
    "pc": option_groups,
    "partcad_cli.click.command": option_groups,
}
click.rich_click.COMMAND_GROUPS = {
    "partcad": command_groups,
    "pc": command_groups,
    "partcad_cli.click.command": command_groups,
}


@click.command(cls=Loader)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    help="Increase verbosity level",
    show_envvar=True,
)
@click.option(
    "-q",
    "--quiet",
    is_flag=True,
    help="Decrease verbosity level",
    show_envvar=True,
)
@click.option(
    "--no-ansi",
    is_flag=True,
    help="Produce plain text logs without colors or animations",
    show_envvar=True,
)
@click.option(
    "-p",
    "--path",
    show_envvar=True,
    type=click.Path(exists=True),
    help="Specify the package path (YAML file or directory with 'partcad.yaml')",
)
@click.option(
    "--threads-max",
    type=int,
    default=None,
    show_envvar=True,
    help=(
        "How much of the machine to use: the size of the thread pools (not a strict limit) and how many sandbox "
        "processes run at once. At least 4; a lower value is raised to 4"
    ),
)
@click.option(
    "--cache-mem",
    # The destination is what the configuration loop below reads, and the
    # environment variable is named after it unless it is given here.
    "cache_memory",
    is_flag=True,
    default=None,
    envvar="PC_CACHE_MEM",
    show_envvar=True,
    help="Enable caching of intermediate results in memory",
)
@click.option(
    "--cache",
    is_flag=True,
    default=None,
    show_envvar=True,
    help="Enable caching of intermediate results to the filesystem",
)
@click.option(
    "--cache-max-entry-size",
    type=int,
    default=None,
    show_envvar=True,
    help="Maximum size of a single file cache entry in bytes (defaults to 52428800 or 50MB)",
)
@click.option(
    "--cache-min-entry-size",
    type=int,
    default=None,
    show_envvar=True,
    help="Minimum size of a single file cache entry (except test results) in bytes (defaults to 104857600 or 100MB)",
)
@click.option(
    "--cache-memory-max-entry-size",
    type=int,
    default=None,
    show_envvar=True,
    help="Maximum size of a single memory cache entry in bytes (defaults to 104857600 or 100MB)",
)
@click.option(
    "--cache-memory-double-cache-max-entry-size",
    type=int,
    default=None,
    show_envvar=True,
    help="Maximum size of a single memory cache entry in bytes(defaults to 1048576 or 1MB)",
)
@click.option(
    "--cache-remote",
    is_flag=True,
    default=None,
    show_envvar=True,
    help="Enable the shared remote cache (memcached protocol)",
)
@click.option(
    "--cache-remote-server",
    type=str,
    default=None,
    show_envvar=True,
    help='The memcached server backing the remote cache, "host" or "host:port"',
)
@click.option(
    "--cache-bucket",
    type=str,
    default=None,
    show_envvar=True,
    help="The bucket of the object store cache: s3://BUCKET/PREFIX (needs the 'aws' extra), gs://BUCKET/PREFIX or "
    "az://ACCOUNT/CONTAINER/PREFIX",
)
@click.option(
    "--cache-s3",
    is_flag=True,
    default=None,
    show_envvar=True,
    help="Enable the object store cache in Amazon S3; needs the 'aws' extra. '--cache-bucket s3://...' says the same",
)
@click.option(
    "--cache-s3-bucket",
    type=str,
    default=None,
    show_envvar=True,
    help="The bucket holding the object store cache",
)
@click.option(
    "--cache-s3-endpoint-url",
    type=str,
    default=None,
    show_envvar=True,
    help="An S3 endpoint other than AWS's own (a MinIO or Ceph deployment)",
)
@click.option(
    "--cache-dependencies-ignore",
    is_flag=True,
    default=None,
    show_envvar=True,
    help="Ignore broken dependencies and cache at your own risk",
)
@click.option(
    "--cache-bypass",
    "cache_bypass",
    is_flag=True,
    default=None,
    envvar="PC_CACHE_BYPASS",
    show_envvar=True,
    help="Bypass every cache tier: build everything afresh, and keep nothing that was built",
)
@click.option(
    "--python-sandbox",
    default=None,
    show_envvar=True,
    # Every sandbox 'runtime_python_all.create' knows. A choice list missing one
    # is a documented value the command line refuses, which is how '--python-sandbox
    # docker' was rejected on a machine running Docker.
    type=click.Choice(["docker", "conda", "venv", "remote", "none", "pypy"]),
    help="Sandboxing environment for invoking python scripts (defaults to docker where one answers, else conda, else venv)",
)
@click.option(
    "--javascript-sandbox",
    default=None,
    show_envvar=True,
    type=click.Choice(["none", "conda"]),
    help="Sandboxing environment for invoking JavaScript scripts (defaults to the host's Node.js)",
)
@click.option(
    "--ignore-bundled-openscad",
    is_flag=True,
    default=None,
    # The env var is IGNORE_BUNDLED_OPENSCAD, read by user_config directly, so it
    # works for the standalone bundle and for `import partcad` alike. show_envvar
    # is off to avoid advertising the PC_ form that click would otherwise infer.
    show_envvar=False,
    help="Ignore the OpenSCAD bundled into the standalone build and use the host's "
    "instead (env: IGNORE_BUNDLED_OPENSCAD=1). No effect outside the bundle.",
)
@click.option(
    "--internal-state-dir",
    type=str,
    default=None,
    show_envvar=True,
    help=(
        "Where PartCAD keeps its caches, sandboxes, Build vs Buy choices and daemons. Default: 'internalStateDir' in "
        "~/.partcad/config.yaml ('pc system set internal-state-dir'), else ~/.partcad. Each directory has daemons "
        "of its own, with their sockets under DIR/workspaces/, so DIR can be at most about 60 characters long on "
        "macOS and 65 on Linux for a daemon to serve from it"
    ),
)
@click.option(
    "--remote",
    type=str,
    default=None,
    show_envvar=True,
    help=(
        "Run against the PartCAD server of this name ('pc remote list'), whatever serves the workspace otherwise; "
        "'local' is the daemon of this machine. Default: the remote the workspace was given to ('pc remote use'), if any"
    ),
)
@click.option(
    "--force-update",
    is_flag=True,
    show_envvar=True,
    default=None,
    help="Force auto-update: fetch every git dependency again as it is loaded, following 'track:' past "
    "the pinned 'revision:' (without it, only 'pc update' moves a dependency)",
)
@click.option(
    "--offline",
    is_flag=True,
    show_envvar=True,
    default=None,
    help="Operate in offline mode, without any repo updates",
)
@click.option(
    "--devel-index",
    is_flag=True,
    show_envvar=True,
    default=None,
    help="Use the 'devel' branch of the public index instead of the released one",
)
@click.option(
    "--telemetry-type",
    type=click.Choice(["none", "sentry"]),
    show_envvar=True,
    help="Telemetry type to use",
)
@click.option(
    "--telemetry-env",
    type=click.Choice(["dev", "test", "prod"]),
    show_envvar=True,
    help="Telemetry environment to use",
)
@click.option(
    "--telemetry-performance",
    is_flag=True,
    default=True,
    show_envvar=True,
    help="Use telemetry for performance reporting",
)
@click.option(
    "--telemetry-failures",
    is_flag=True,
    default=True,
    show_envvar=True,
    help="Use telemetry for failure reporting",
)
@click.option(
    "--telemetry-debug",
    is_flag=True,
    default=False,
    show_envvar=True,
    help="Enable telemetry debug mode",
)
@click.option(
    "--telemetry-sentry-dsn",
    type=str,
    show_envvar=True,
    help="Sentry DSN for error reporting",
)
@click.option(
    "--telemetry-sentry-shutdown-timeout",
    type=float,
    default=3.0,
    show_envvar=True,
    help="Shutdown timeout for Sentry in seconds",
)
@click.option(
    "--telemetry-sentry-attach-stacktrace",
    type=bool,
    default=False,
    show_envvar=True,
    help="Attach stacktrace to Sentry events",
)
@click.option(
    "--telemetry-sentry-traces-sample-rate",
    type=float,
    default=1.0,
    show_envvar=True,
    help="Traces sample rate for Sentry in percent",
)
@click.option(
    "--extra-param",
    type=str,
    multiple=True,
    default=(),
    show_envvar=True,
    help=(
        "Override a parameter of an object: <object>.<parameter>=<value>, e.g. "
        "//pub/furniture:desk.length=60. The object's name may have dots of its own; the value is read "
        "as the type the parameter declares. May be repeated."
    ),
)
@click.pass_context
def cli(ctx: click.Context, verbose: bool, quiet: bool, no_ansi: bool, path: str, **kwargs):
    """
    \b
    ██████╗  █████╗ ██████╗ ████████╗ ██████╗ █████╗ ██████╗
    ██╔══██╗██╔══██╗██╔══██╗╚══██╔══╝██╔════╝██╔══██╗██╔══██╗
    ██████╔╝███████║██████╔╝   ██║   ██║     ███████║██║  ██║
    ██╔═══╝ ██╔══██║██╔══██╗   ██║   ██║     ██╔══██║██║  ██║
    ██║     ██║  ██║██║  ██║   ██║   ╚██████╗██║  ██║██████╔╝
    ╚═╝     ╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝    ╚═════╝╚═╝  ╚═╝╚═════╝

    """

    # Pull the parameters from the environment before doing anything
    user_config_options = [
        ("PC_THREADS_MAX", "threads_max"),
        ("PC_CACHE_FILES", "cache"),
        ("PC_CACHE_FILES_MAX_ENTRY_SIZE", "cache_max_entry_size"),
        ("PC_CACHE_FILES_MIN_ENTRY_SIZE", "cache_min_entry_size"),
        ("PC_CACHE_MEMORY_MAX_ENTRY_SIZE", "cache_memory_max_entry_size"),
        ("PC_CACHE_MEMORY_DOUBLE_CACHE_MAX_ENTRY_SIZE", "cache_memory_double_cache_max_entry_size"),
        ("PC_CACHE_MEM", "cache_memory"),
        ("PC_CACHE_REMOTE", "cache_remote"),
        ("PC_CACHE_REMOTE_SERVER", "cache_remote_server"),
        ("PC_CACHE_BUCKET", "cache_bucket"),
        ("PC_CACHE_S3", "cache_s3"),
        ("PC_CACHE_S3_BUCKET", "cache_s3_bucket"),
        ("PC_CACHE_S3_ENDPOINT_URL", "cache_s3_endpoint_url"),
        ("PC_CACHE_DEPENDENCIES_IGNORE", "cache_dependencies_ignore"),
        ("PC_PYTHON_SANDBOX", "python_sandbox"),
        ("PC_JAVASCRIPT_SANDBOX", "javascript_sandbox"),
        ("IGNORE_BUNDLED_OPENSCAD", "ignore_bundled_openscad"),
        ("PC_INTERNAL_STATE_DIR", "internal_state_dir"),
        ("PC_REMOTE", "remote"),
        ("PC_FORCE_UPDATE", "force_update"),
        ("PC_OFFLINE", "offline"),
        ("PC_DEVEL_INDEX", "devel_index"),
        ("PC_TELEMETRY_TYPE", "telemetry_type"),
        ("PC_TELEMETRY_ENV", "telemetry_env"),
        ("PC_TELEMETRY_PERFORMANCE", "telemetry_performance"),
        ("PC_TELEMETRY_FAILURES", "telemetry_failures"),
        ("PC_TELEMETRY_DEBUG", "telemetry_debug"),
        ("PC_TELEMETRY_SENTRY_DSN", "telemetry_sentry_dsn"),
        ("PC_TELEMETRY_SENTRY_SHUTDOWN_TIMEOUT", "telemetry_sentry_shutdown_timeout"),
        ("PC_TELEMETRY_SENTRY_ATTACH_STACKTRACE", "telemetry_sentry_attach_stacktrace"),
        ("PC_TELEMETRY_SENTRY_TRACES_SAMPLE_RATE", "telemetry_sentry_traces_sample_rate"),
    ]

    # The settings of the workspace this command is about, over the user's and under
    # what the command line says next. Where they are is in the state directory, so
    # that is applied first (see 'partcad_utils.workspace_config').
    if kwargs.get("internal_state_dir") is not None:
        pc_user_config.apply("internal_state_dir", kwargs["internal_state_dir"])
    from partcad_client.client import follow_workspace

    follow_workspace(path)

    for _env_var, attrib in user_config_options:
        value = kwargs.get(attrib, None)
        if value is not None:
            if "telemetry" in attrib:
                key = re.sub(r"_([a-z])", lambda x: x.group(1).upper(), attrib.replace("telemetry_", ""))
                pc_user_config.apply_telemetry(key, value)
            else:
                # Through the option, not only the attribute: see
                # "UserConfig.apply" -- the daemon is handed the options.
                pc_user_config.apply(attrib, value)
    _bypass_cache(ctx, pc_user_config, kwargs)

    # `pc mcp` speaks the Model Context Protocol on stdout, and the ANSI renderer
    # draws on stdout. An MCP client starts the server with whatever arguments
    # its configuration names, and a configuration that forgot `--no-ansi` must
    # not corrupt the protocol with a progress bar, so the choice is not offered.
    if ctx.invoked_subcommand == "mcp":
        no_ansi = True
    # Nor may a log line land in the one JSON object `pc ide open --json` writes
    # there -- neither one the daemon forwards while it runs, nor a warning
    # released below, before it runs (see 'Loader.stdout_is_a_document').
    if getattr(ctx.command, "document_on_stdout", False):
        no_ansi = True
    # 'NO_COLOR' asks for what '--no-ansi' does ('PC_NO_ANSI' click has read
    # into 'no_ansi' already): the ANSI renderer is colour and cursor movement,
    # and has no colourless mode short of the plain one.
    if ansi.no_color_requested():
        no_ansi = True

    # Initialize logging before using telemetry, as telemetry may use logging.
    # The remote-log client wraps logging_ansi_terminal (ANSI) or a plain stderr
    # handler (--no-ansi); it is the same renderer the migrated commands feed
    # their daemon-forwarded log events into, so in-process and thin-client
    # commands render identically.
    logging_remote_client.init(want_ansi=not no_ansi)
    # Whatever it installed comes back off however this command ends. The
    # 'result_callback' below calls fini() too, and deliberately: it has a last
    # thing to say before the renderer goes away. But a result callback only
    # runs when the command *returns* - a 'ClickException', a 'ctx.exit(1)' or
    # any other exception skips it - and the renderer holds the stream it was
    # given when it was installed, while init() is a no-op once something is
    # installed. So a command that failed would leave that renderer attached to
    # a stream nobody reads any more, and the next command in the same process
    # would render into it and appear to print nothing at all. One process per
    # command hides this from users; the test suite runs many through one
    # process and does not (see tests/partcad_cli/unit/test_logging_teardown.py).
    # fini() is idempotent, so being called twice on the way out costs nothing.
    ctx.call_on_close(logging_remote_client.fini)

    if quiet:
        pc_logging.setLevel(logging.CRITICAL + 1)
    else:
        if verbose:
            pc_logging.setLevel(logging.DEBUG)
        else:
            pc_logging.setLevel(logging.INFO)

    # What the configuration had to say before there was anywhere to say it --
    # a 'threadsMax' below the minimum, found while 'partcad_utils.user_config'
    # was imported or as the loop above applied '--threads-max' -- said now,
    # through the renderer and at the verbosity just chosen (see
    # 'partcad_utils.logging.warning_once').
    pc_logging.release_held_warnings()

    # Start telemetry as soon as the config and logging are initialized
    flat_params: dict[str, str | None] = {k: str(v) for k, v in ctx.params.items()}
    flat_params["args"] = str(ctx.args)
    flat_params["argv"] = str(sys.argv)
    flat_params["command"] = ctx.command.name
    flat_params["subcommand"] = ctx.invoked_subcommand
    flat_params["action"] = "cli " + " ".join(sys.argv[1:])
    with pc_telemetry.start_as_current_span("cli", attributes=flat_params, end_on_exit=False) as span:
        global cli_span
        cli_span = span

        # Finish the span on exit only, as the command handler are called outside of the current stack
        def telemetry_atexit():
            pc_logging.debug("Flushing Sentry SDK events")
            global cli_span
            if cli_span:
                # There was no clean exit
                cli_span.set_attribute("aborted", True)
                cli_span.set_status(pc_telemetry.trace.StatusCode.ERROR)
                cli_span.end()
                cli_span = None
            # TODO(clairbee): investigate how is this value related to PC_TELEMETRY_SENTRY_SHUTDOWN_TIMEOUT and make it configurable
            pc_telemetry.flush(timeout=1.5)

        atexit.register(telemetry_atexit)

        # (Logging was already initialized above; init() is idempotent.)
        logging_remote_client.init(want_ansi=not no_ansi)

        if quiet:
            pc_logging.setLevel(logging.CRITICAL + 1)
        else:
            if verbose:
                pc_logging.setLevel(logging.DEBUG)
            else:
                pc_logging.setLevel(logging.INFO)

        user_config_options = [
            ("PC_THREADS_MAX", "threads_max"),
            ("PC_CACHE_FILES", "cache"),
            ("PC_CACHE_FILES_MAX_ENTRY_SIZE", "cache_max_entry_size"),
            ("PC_CACHE_FILES_MIN_ENTRY_SIZE", "cache_min_entry_size"),
            ("PC_CACHE_MEMORY_MAX_ENTRY_SIZE", "cache_memory_max_entry_size"),
            ("PC_CACHE_MEMORY_DOUBLE_CACHE_MAX_ENTRY_SIZE", "cache_memory_double_cache_max_entry_size"),
            ("PC_CACHE_MEM", "cache_memory"),
            ("PC_CACHE_REMOTE", "cache_remote"),
            ("PC_CACHE_REMOTE_SERVER", "cache_remote_server"),
            ("PC_CACHE_BUCKET", "cache_bucket"),
            ("PC_CACHE_S3", "cache_s3"),
            ("PC_CACHE_S3_BUCKET", "cache_s3_bucket"),
            ("PC_CACHE_S3_ENDPOINT_URL", "cache_s3_endpoint_url"),
            ("PC_CACHE_DEPENDENCIES_IGNORE", "cache_dependencies_ignore"),
            ("PC_PYTHON_SANDBOX", "python_sandbox"),
            ("PC_JAVASCRIPT_SANDBOX", "javascript_sandbox"),
            ("IGNORE_BUNDLED_OPENSCAD", "ignore_bundled_openscad"),
            ("PC_INTERNAL_STATE_DIR", "internal_state_dir"),
            ("PC_REMOTE", "remote"),
            ("PC_FORCE_UPDATE", "force_update"),
            ("PC_OFFLINE", "offline"),
            ("PC_DEVEL_INDEX", "devel_index"),
            ("PC_TELEMETRY_TYPE", "telemetry_type"),
            ("PC_TELEMETRY_ENV", "telemetry_env"),
            ("PC_TELEMETRY_PERFORMANCE", "telemetry_performance"),
            ("PC_TELEMETRY_FAILURES", "telemetry_failures"),
            ("PC_TELEMETRY_DEBUG", "telemetry_debug"),
            ("PC_TELEMETRY_SENTRY_DSN", "telemetry_sentry_dsn"),
            ("PC_TELEMETRY_SENTRY_SHUTDOWN_TIMEOUT", "telemetry_sentry_shutdown_timeout"),
            ("PC_TELEMETRY_SENTRY_ATTACH_STACKTRACE", "telemetry_sentry_attach_stacktrace"),
            ("PC_TELEMETRY_SENTRY_TRACES_SAMPLE_RATE", "telemetry_sentry_traces_sample_rate"),
        ]

        # TODO(clairbee): revisit why envionment variables are not used
        for _env_var, attrib in user_config_options:
            value = kwargs.get(attrib, None)
            if value is not None:
                if "telemetry" in attrib:
                    key = re.sub(r"_([a-z])", lambda x: x.group(1).upper(), attrib.replace("telemetry_", ""))
                    pc_user_config.apply_telemetry(key, value)
                else:
                    pc_user_config.apply(attrib, value)
        _bypass_cache(ctx, pc_user_config, kwargs)

        # Parameter overrides, onto the ones the user's configuration file
        # already has: written back whole, one object at a time, so that two
        # for one object both stand -- each used to replace the object's
        # overrides with a set of its own.
        for override in kwargs["extra_param"]:
            try:
                object_id, key, value = parse_override(override)
            except ValueError as e:
                raise click.BadParameter(str(e), ctx=ctx, param_hint="'--extra-param'") from e
            pc_user_config.override_parameter(object_id, key, value)

        # Prepare the callboack to be used by command handlers should they need a PartCAD context object
        def get_partcad_context():
            from partcad.globals import init

            try:
                return init(path, user_config=pc_user_config)
            except (yaml.parser.ParserError, yaml.scanner.ScannerError) as e:
                # Said of the option that named the file, as click says its
                # other errors of it ("Invalid value for '-p' / '--path'"). It
                # used to be given the path itself, a 'str', and showing the
                # error asked that for its hint: AttributeError, and a traceback
                # where the message should have been.
                option = next((param for param in ctx.command.params if param.name == "path"), None)
                raise click.BadParameter("Invalid configuration file", ctx=ctx, param=option) from e
            except Exception as e:
                pc_logging.error(e)
                # Keep the traceback for troubleshooting, but do not dump it at
                # the user during normal operation.
                if logging.getLogger("partcad").isEnabledFor(logging.DEBUG):
                    import traceback

                    traceback.print_exc()
                raise click.Abort from e

        # Pass everything the commands might need through the context object
        ctx.obj = CliContext(
            otel_context=pc_telemetry.context.get_current(),
            get_partcad_context=get_partcad_context,
            path=path,
        )


def _bypass_cache(ctx: click.Context, user_config, kwargs) -> None:
    """Apply '--cache-bypass' to this command, where the daemon will see it too.

    Written into the configuration's settings as well as its attribute: a
    context built in this process reads the attribute, and what travels to the
    daemon is the settings (see 'UserConfig.to_dict'). Both belong to the
    process-wide configuration, so both are put back as the command finishes -
    or every later command run by the same process would bypass the cache too.
    """
    if not kwargs.get("cache_bypass") or ctx.meta.get("partcad.cache_bypass"):
        # Not asked for, or applied already: 'cli' calls this twice, and a
        # second pass would record the bypass as what to restore.
        return
    ctx.meta["partcad.cache_bypass"] = True
    setting, attribute = user_config.get("cacheBypass"), user_config.cache_bypass
    user_config.set("cacheBypass", True)
    user_config.cache_bypass = True

    def restore():
        user_config.set("cacheBypass", setting)
        user_config.cache_bypass = attribute

    ctx.call_on_close(restore)


cli.context_settings = {
    "show_default": True,
    "auto_envvar_prefix": "PC",
    "help_option_names": ["-h", "--help"],
}


@cli.result_callback()
@click.pass_context
def process_result(click_ctx: click.Context, result, verbose, quiet, no_ansi, path, **kwargs):
    global cli_span

    # Say why the command is about to fail, and say it *before* fini() detaches
    # the renderer and click prints its bare "Aborted.". This callback runs after
    # the command has done all of its work, so the error that set the flag can be
    # thousands of lines back -- and where the code recovered from it, the log
    # ends with the work succeeding and then an abort that names nothing at all.
    if pc_logging.had_errors:
        logging.getLogger("partcad").error(
            "Exiting with an error status because of: %s",
            pc_logging.first_error or "an error reported above",
        )

    logging_remote_client.fini()

    # Abort if there was at least one error reported during the execution time.
    # `result` is needed for the case when the command was not correct.
    if pc_logging.had_errors or result:
        if cli_span:
            cli_span.set_attribute("failed", True)
            cli_span.set_status(pc_telemetry.trace.StatusCode.ERROR)
        raise click.Abort()

    if cli_span:
        cli_span.set_attribute("success", True)
        cli_span.set_status(pc_telemetry.trace.StatusCode.OK)
        cli_span.end()
        cli_span = None


def main():
    try:
        cli()
    except Exception as e:
        pc_telemetry.capture_exception(e)
        # When a clean error was already reported to the user (for example a
        # repository that could not be cloned), do not additionally dump a
        # traceback. Unexpected failures stay loud so that real bugs are not
        # hidden, and the traceback remains available under '-v'.
        if pc_logging.had_errors and not logging.getLogger("partcad").isEnabledFor(logging.DEBUG):
            pc_logging.error(str(e) if str(e) else type(e).__name__)
            sys.exit(1)
        raise e


if __name__ == "__main__":
    main()
