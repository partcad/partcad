#
# PartCAD, 2025
# OpenVMP, 2023
#
# Author: Roman Kuzmenko, Aleksandr Ilin
# Created: 2023-12-23
#
# Licensed under Apache License, Version 2.0.
#

import os

import rich_click as click
from packaging.specifiers import InvalidSpecifier, SpecifierSet

import partcad as pc
from partcad_utils.agent_config import WORKSPACE_FOLDER_ENV

from ..cli_context import CliContext


class DynamicPromptOption(click.Option):
    def prompt_for_value(self, ctx):
        interactive = ctx.params.get("interactive")
        if not interactive:
            return self.default
        assert self.prompt is not None
        if self.type is click.STRING:
            suffix = f" [default: {self.default if self.default else 'empty'}] : "
            user_ipt = input(self.prompt + suffix)
            if user_ipt:
                return user_ipt
        elif self.type is click.BOOL:
            suffix = f" (y/N) [default: {'n/N' if not self.default else 'y/Y'}] : "
            user_ipt = input(self.prompt + suffix)
            if user_ipt:
                return user_ipt.lower() in ["y", "yes"]
        return self.default


@click.command(help="Create a new PartCAD package in the current directory")
@click.option(
    "-i",
    "--interactive",
    is_flag=True,
    default=False,
    show_envvar=True,
    help="Enable interactive mode",
)
@click.option(
    "-n",
    "--name",
    type=str,
    cls=DynamicPromptOption,
    help="The assumed package path for standalone development(for advanced users)",
    prompt="Enter package name",
    show_envvar=True,
)
@click.option(
    "-d",
    "--desc",
    type=str,
    cls=DynamicPromptOption,
    help="Short description of the package",
    prompt="Enter a short description of the package",
    show_envvar=True,
)
@click.option(
    "-mnf",
    "--manufacturable",
    is_flag=True,
    default=False,
    cls=DynamicPromptOption,
    help="Whether or not the objects in this package are manufacturable",
    prompt="Are the objects in this package manufacturable?",
    show_envvar=True,
)
@click.option(
    "-u",
    "--url",
    type=str,
    cls=DynamicPromptOption,
    help="The package or maintainer's url",
    prompt="Enter the package or maintainer's URL",
    show_envvar=True,
)
@click.option(
    "-P",
    "--poc",
    type=str,
    cls=DynamicPromptOption,
    help="Point of contact, maintainer's email",
    prompt="Enter point of contact (maintainer's email)",
    show_envvar=True,
)
@click.option(
    "-pv",
    "--partcad",
    type=str,
    default=f">={pc.__version__}",
    cls=DynamicPromptOption,
    help="Required PartCAD version spec string",
    prompt="Enter the required PartCAD version spec string",
    show_envvar=True,
)
@click.option(
    "--skills/--no-skills",
    "skills",
    is_flag=True,
    default=True,
    show_envvar=True,
    help="Install the PartCAD AI agent skills into this repository",
)
@click.option(
    "--skills-only",
    is_flag=True,
    default=False,
    show_envvar=True,
    help="Install the AI agent skills only, leaving any package alone",
)
@click.option(
    "--agents",
    type=str,
    default="default",
    show_default=True,
    show_envvar=True,
    help="Which agents to install the skills for: 'default' (Claude Code, Cursor, GitHub Copilot, and every other "
    "agent this repository already has a directory for), 'all', or a comma-separated list (claude, cursor, copilot, "
    "codex, gemini, zed, opencode, devin or windsurf, kiro)",
)
@click.option(
    "--mcp/--no-mcp",
    "mcp",
    is_flag=True,
    default=True,
    show_envvar=True,
    help="With the skills, add the PartCAD MCP server (pc mcp) to each agent's project configuration "
    "(.mcp.json, .cursor/mcp.json, .codex/config.toml, ...)",
)
@click.option(
    "--instructions/--no-instructions",
    "instructions",
    is_flag=True,
    default=True,
    show_envvar=True,
    help="With the skills, write a PartCAD section into the repository's AGENTS.md, which most coding agents read",
)
@click.option(
    "--mcp-via",
    "mcp_via",
    type=click.Choice(["pc", "docker"]),
    default=None,
    show_envvar=True,
    help="How the agents start the MCP server: the installed 'pc', or 'docker run' of the PartCAD image "
    "(ghcr.io/partcad/partcad). Default: 'docker' when this runs in that image, 'pc' otherwise",
)
@click.option(
    "--pre-commit-hook/--no-pre-commit-hook",
    "pre_commit_hook",
    is_flag=True,
    default=True,
    show_envvar=True,
    help="Install a git pre-commit hook that runs 'pc qual test --pre-commit', which stops a commit whose "
    "qualification receipt is not staged as the run left it",
)
@click.option(
    "--pre-commit-hook-only",
    is_flag=True,
    default=False,
    show_envvar=True,
    help="Install the git pre-commit hook only, leaving any package alone",
)
@click.option(
    "--editor-folder",
    "editor_folder",
    type=click.Path(exists=True, file_okay=False),
    default=None,
    show_envvar=True,
    help="The folder your editor or agent opens, where the launch configuration, the skills and the MCP server go. "
    "Default: the folder the PartCAD editor extension says this terminal's window has open, if the package is in "
    "it; otherwise the git repository's root, or the PartCAD root outside one",
)
@click.option(
    "-p",
    "--private",
    is_flag=True,
    default=False,
    cls=DynamicPromptOption,
    help="Initialize this package as private",
    prompt="Do you want this package to be private?",
    show_envvar=True,
)
@click.pass_context
@click.pass_obj
def cli(cli_ctx: CliContext, click_ctx: click.RichContext, **kwargs):
    with pc.telemetry.set_context(cli_ctx.otel_context):
        # ctx: pc.Context = cli_ctx.get_partcad_context()

        # The global `-p`/`--path`, which `pc` stores as "path": a directory to
        # create the package in, or the `partcad.yaml` itself. This used to ask
        # for "package" -- the name `pc add` gives its own option -- which the
        # top-level command has no parameter of, so `pc -p <dir> init` wrote
        # into the current directory instead, skills and all.
        assert click_ctx.parent is not None
        package_path = click_ctx.parent.params.get("path")
        if package_path is not None:
            if os.path.isdir(package_path):
                dst_path = os.path.join(package_path, "partcad.yaml")
            else:
                dst_path = package_path
        else:
            dst_path = "partcad.yaml"

        # None of these is part of the package configuration: "interactive"
        # decided how the options above were collected, and the other two are
        # about the repository around the package rather than the package.
        install_skills = kwargs.pop("skills")
        skills_only = kwargs.pop("skills_only")
        # "default" and "all" rather than literal lists, so that an agent added
        # to "partcad.ai_agents.AGENT_SPECS" is installed for without touching
        # the CLI. "default" is None: which agents that is depends on the
        # repository, which is only known once the package's directory is.
        agents = kwargs.pop("agents").strip()
        if agents == "default":
            agents = None
        elif agents == "all":
            agents = list(pc.ai_agents.AGENT_SPECS)
        else:
            agents = [a.strip() for a in agents.split(",") if a.strip()]
        mcp = kwargs.pop("mcp")
        instructions = kwargs.pop("instructions")
        mcp_via = kwargs.pop("mcp_via")
        # The hook goes into the repository around the PartCAD root, which is
        # this machine's: written here, by the client (see 'partcad.pre_commit_hook').
        install_hook = kwargs.pop("pre_commit_hook")
        hook_only = kwargs.pop("pre_commit_hook_only")
        # The folder the editor opens: `--editor-folder`, else the one the
        # PartCAD extension advertises to this terminal, else the default --
        # read here, by the client, and handed on (see `choose_editor_folder`).
        explicit_folder = kwargs.pop("editor_folder")
        advertised_folder = os.environ.get(WORKSPACE_FOLDER_ENV) or None

        if hook_only:
            # The whole command, for a package that exists already, as
            # '--skills-only' is below.
            if not install_hook:
                pc.logging.error("'--pre-commit-hook-only' and '--no-pre-commit-hook' ask for opposite things")
                return
            if skills_only:
                pc.logging.error("'--pre-commit-hook-only' and '--skills-only' each ask for that alone")
                return
            if not pc.install_pre_commit_hook(os.path.dirname(os.path.abspath(dst_path))):
                pc.logging.error("Failed installing the git pre-commit hook!")
            return

        if skills_only:
            # The whole command, for a repository that has a package already --
            # which is the common case for this, since the skills are installed
            # by the "pc init" that created it. Nothing is written to
            # "partcad.yaml", so an existing one is neither read nor replaced,
            # and the package need not exist at all.
            if not install_skills:
                pc.logging.error("'--skills-only' and '--no-skills' ask for opposite things")
                return
            package_dir = os.path.dirname(os.path.abspath(dst_path))
            folder = pc.launch_config.choose_editor_folder(package_dir, explicit_folder, advertised_folder)
            if not pc.install_agent_skills(
                package_dir, agents, mcp, instructions, mcp_via=mcp_via, editor_folder=folder
            ):
                # An error here, unlike below: installing them is the whole of
                # what was asked for, so there is nothing left that succeeded.
                pc.logging.error("Failed installing the AI agent skills!")
            return

        if kwargs.get("interactive"):
            pc.logging.info("Validating package configuration...")
            for key in kwargs:
                if isinstance(kwargs[key], str) and "default: " in kwargs[key]:
                    kwargs[key] = kwargs[key].replace("default: ", "")
                value = kwargs[key]
                if value is not None and key.endswith("version"):
                    try:
                        SpecifierSet(value)
                    except InvalidSpecifier:
                        pc.logging.error(f"'{value}' is not a valid version string")
                if key == "name" and value is not None and not value.startswith(pc.ROOT):
                    kwargs[key] = f"{pc.ROOT}{value}"

            if pc.logging.had_errors:
                pc.logging.error(f"Failed creating '{dst_path}'!")
                return

        pc.logging.info(f"Creating package configuration at '{dst_path}'...")
        # "interactive" decided how the options above were collected; it is not
        # part of the package configuration either.
        config_options = {key: value for key, value in kwargs.items() if key != "interactive"}
        if pc.create_package(dst_path, config_options):
            # The dependencies the template tracks are pinned already, to the
            # commits their branches are at now -- or, where that could not be
            # found out, a warning has said to run 'pc update'.
            pc.logging.info(f"Successfully created package at '{dst_path}'")
            # A button to press next to the package that was just created: the
            # "Render" command, in the launch configuration of the repository
            # this was run in. It reports what it did, and a failure to add it
            # is not a failure to create the package.
            package_dir = os.path.dirname(os.path.abspath(dst_path))
            folder = pc.launch_config.choose_editor_folder(package_dir, explicit_folder, advertised_folder)
            pc.add_render_configuration(package_dir, folder)
            # And what the agent in the editor needs to press it: the skills
            # that teach it to drive PartCAD, for whichever agents are used here.
            # Reported the same way, and a failure to install them is not a
            # failure to create the package either.
            if install_skills:
                pc.install_agent_skills(package_dir, agents, mcp, instructions, mcp_via=mcp_via, editor_folder=folder)
            # And the hook that keeps the qualification receipt 'pc qual test'
            # writes in step with what is committed. Reported the same way.
            if install_hook:
                pc.install_pre_commit_hook(package_dir)
        else:
            pc.logging.error(f"Failed creating '{dst_path}'!")
