#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""
The git pre-commit hook `pc init` installs: `pc qual test --pre-commit` before every commit.

Every `pc qual test` leaves a qualification receipt in the package it qualified
('partcad.qual.receipt'), and the receipt is meant to be committed beside what
it is the receipt of. The hook is what keeps the two in step. It qualifies the
PartCAD root of the repository the package is in, and stops the commit when a
test does not pass -- `pc qual test` exits non-zero, `--pre-commit` or not --
and when a receipt the run left has changes that are not staged: `--pre-commit`
prints where each receipt is, and the hook asks git of each whether the index
holds it as it is (tracked, or ignored, and no change since it was staged). So
a commit cannot carry parts without the verdicts on them. `git commit
--no-verify` skips it, as it skips every pre-commit hook.

The hook file belongs to the repository's owner, not to PartCAD: it may already
exist and do other things. So PartCAD's part of it is a block between two
marker lines ('BEGIN' and 'END'), put right after the first line of a shell
script that is there already, or alone in a new one; written again, the block
is replaced where it is and nothing else is touched. A hook that is not a shell
script is not something a block of shell can be added to, and is left alone
with a warning saying what to add, as is a repository whose hooks are somewhere
`core.hooksPath` says -- a directory another tool manages, or one shared by
every repository of the machine.

The hook is per clone (`.git` is not committed), so unlike what `pc init`
writes for an editor it may name this machine's paths: it runs the `pc` on the
`PATH`, and the PartCAD that installed it when there is none -- which is what a
git client started from a desktop, with a `PATH` of its own, is left with.
"""

import os
import re
import shlex
import sys
from typing import Optional

from partcad_utils import app_image
from partcad_utils.workspace import determine_root_path

from . import logging as pc_logging
from .launch_config import find_repository_root

HOOK_NAME = "pre-commit"

BEGIN = "# >>> PartCAD: qualification receipt >>>"
END = "# <<< PartCAD: qualification receipt <<<"

# What the hook runs, after `pc` and the root it names.
QUAL_ARGUMENTS = ("qual", "test", "--pre-commit")

# The first line of a script a block of POSIX shell can go into.
_SHELL_SHEBANG = re.compile(r"^#!\s*(\S*/)?(env\s+(-\S+\s+)*)?(sh|bash|dash|ksh|zsh|ash)(\s.*)?$")


class HookError(Exception):
    """The hook cannot be written where it is: the message says why."""


def hooks_dir(repository: str) -> str:
    """The directory git runs the hooks of the repository whose work tree is at `repository` from.

    That of the repository proper, which a linked worktree shares
    (`commondir`), and a submodule has in its superproject's `.git/modules`.
    Raises 'HookError' when `core.hooksPath` says the hooks are elsewhere.
    """
    import pygit2

    try:
        repo = pygit2.Repository(repository)
    except (pygit2.GitError, KeyError, ValueError) as e:
        raise HookError("%s cannot be opened as a git repository: %s" % (repository, e))
    try:
        hooks_path = repo.config["core.hooksPath"]
    except (KeyError, pygit2.GitError):
        hooks_path = None
    if hooks_path:
        raise HookError(
            "git runs this repository's hooks from '%s' (core.hooksPath), which PartCAD leaves to whoever set it up"
            % hooks_path
        )
    git_dir = os.path.normpath(repo.path)
    common = git_dir
    commondir_file = os.path.join(git_dir, "commondir")
    if os.path.isfile(commondir_file):
        with open(commondir_file, "r", encoding="utf-8") as f:
            named = f.read().strip()
        if named:
            common = os.path.normpath(os.path.join(git_dir, named))
    return os.path.join(common, "hooks")


def _quote(value: str) -> str:
    # The hook is run by `sh`, the one git for Windows brings included, which
    # reads a forward slash in a Windows path as well and a backslash as an escape.
    if os.name == "nt":
        value = value.replace("\\", "/")
    return shlex.quote(value)


def fallback_command() -> list:
    """How the hook starts the PartCAD running now, for a machine on whose `PATH` it finds no `pc`."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "partcad_cli.click.command"]


# The variables git sets for the commit it runs a hook for, which the PartCAD
# the hook starts is run without: a daemon it starts outlives the commit, and the
# git commands that daemon runs later (fetching a package, say) are not this
# commit's. In a linked worktree 'GIT_DIR' names the worktree's directory, and
# during 'git commit -a' 'GIT_INDEX_FILE' names the commit's own lock file.
GIT_COMMIT_VARIABLES = (
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_PREFIX",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
)


def block(root: str) -> str:
    """PartCAD's part of the hook, for the PartCAD root at `root` relative to the top of the work tree.

    Git runs a hook from the top of the work tree, so that is what the root is
    named relative to, and what the receipts are printed relative to. The hook
    names the root with `-p` rather than going there, because the git it then
    asks about each receipt is asked from there: the index git hands a plain
    `git commit`'s hook is named relative to it (`GIT_INDEX_FILE=.git/index`).

    The names it sets start with `partcad_`, since the block is one part of a
    script that may have names of its own.
    """
    arguments = " ".join(["--no-ansi", "-p", _quote(root.replace(os.sep, "/") or "."), *QUAL_ARGUMENTS])
    fallback = " ".join(_quote(part) for part in fallback_command())
    return "\n".join(
        [
            BEGIN,
            "# Written by 'pc init', which rewrites what is between these two lines and leaves the rest alone.",
            "# Qualifies the PartCAD package here, and stops the commit when a test does not pass or when the",
            "# qualification receipt the run leaves has changes that are not staged: review the receipt, 'git add'",
            "# it and commit again. 'git commit --no-verify' skips every pre-commit hook, this one included.",
            "# PartCAD is run without the variables git sets for this commit, since a daemon it starts outlives it.",
            "partcad_receipts=$(",
            "    unset %s" % " ".join(GIT_COMMIT_VARIABLES),
            "    if command -v pc >/dev/null 2>&1; then",
            "        pc %s" % arguments,
            "    else",
            "        %s %s" % (fallback, arguments),
            "    fi",
            ") || exit 1",
            "partcad_unstaged=$(printf '%s\\n' \"$partcad_receipts\" | while IFS= read -r partcad_receipt; do",
            '    [ -n "$partcad_receipt" ] || continue',
            '    if git ls-files --error-unmatch -- "$partcad_receipt" >/dev/null 2>&1; then',
            '        git diff --quiet --no-ext-diff -- "$partcad_receipt" || printf \'%s\\n\' "$partcad_receipt"',
            '    elif ! git check-ignore -q -- "$partcad_receipt"; then',
            "        printf '%s\\n' \"$partcad_receipt\"",
            "    fi",
            "done)",
            'if [ -n "$partcad_unstaged" ]; then',
            '    echo "The qualification receipt has changes that are not staged:" >&2',
            "    printf '%s\\n' \"$partcad_unstaged\" | sed 's/^/    /' >&2",
            "    echo \"Review it, 'git add' it and commit again.\" >&2",
            "    exit 1",
            "fi",
            "unset partcad_receipts partcad_unstaged",
            END,
        ]
    )


def merged(existing: Optional[str], new_block: str) -> str:
    """The hook's text with PartCAD's block in it: in place of the one there, or after a shell script's first line.

    Raises 'HookError' for a file a block of shell cannot go into: a script of
    another language, or one with half of the block's markers.
    """
    if not existing or not existing.strip():
        return "#!/bin/sh\n" + new_block + "\n"
    lines = existing.splitlines(keepends=True)
    begins = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == BEGIN]
    ends = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == END]
    if begins or ends:
        if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
            raise HookError("it holds a PartCAD block whose marker lines are not one '%s' and one '%s'" % (BEGIN, END))
        return "".join(lines[: begins[0]]) + new_block + "\n" + "".join(lines[ends[0] + 1 :])
    first = lines[0].rstrip("\r\n")
    if first.startswith("#!"):
        if not _SHELL_SHEBANG.match(first):
            raise HookError("it is not a shell script (%s)" % first)
        head, rest = lines[0], lines[1:]
        if not head.endswith("\n"):
            head += "\n"
        return head + new_block + "\n" + "".join(rest)
    # No interpreter line: git runs such a file with `sh`.
    return new_block + "\n" + existing


def _made_executable(path: str) -> bool:
    """Make the hook at 'path' executable by whoever can read it, as git runs only such a hook; whether it had to be.

    Not on Windows, where a file has no such bits to set and Git for Windows
    runs a hook by the '#!' it starts with.
    """
    if os.name == "nt":
        return False
    mode = os.stat(path).st_mode
    executable = mode | ((mode & 0o444) >> 2)
    if executable == mode:
        return False
    os.chmod(path, executable)
    return True


def install(package_dir: str = ".") -> bool:
    """Install the pre-commit hook into the git repository holding the PartCAD root of `package_dir`.

    Returns True when the hook is in place afterwards, written now or found as
    it would be written. Anything that keeps it from being written -- no
    repository, hooks that are somebody else's, a file it cannot go into -- is
    reported and returns False, and none of it is a reason for `pc init` to
    fail: the package is created either way.
    """
    root = determine_root_path(os.path.abspath(package_dir))
    repository = find_repository_root(root)
    if repository is None:
        pc_logging.info("Not installing a git pre-commit hook: '%s' is not in a git repository" % root)
        return False
    if app_image.running_in_image():
        # The hook would be run by the git outside the image, which has no
        # PartCAD to run.
        pc_logging.info(
            "Not installing a git pre-commit hook: PartCAD runs in its container image here, and the git that runs "
            "hooks does not; add 'pc qual test --pre-commit' to the hook of a machine that has PartCAD installed"
        )
        return False
    advice = (
        "add 'pc --no-ansi -p <PartCAD root> qual test --pre-commit' to it yourself, and fail when a receipt it "
        "prints has changes that are not staged"
    )
    try:
        path = os.path.join(hooks_dir(repository), HOOK_NAME)
    except HookError as e:
        pc_logging.warning("Not installing a git pre-commit hook: %s; %s" % (e, advice))
        return False
    existing = None
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8", newline="") as f:
                existing = f.read()
        text = merged(existing, block(os.path.relpath(root, repository)))
        unchanged = text == existing
        if not unchanged:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        # Made executable even when its text is as it would be written: a hook
        # git skips is no hook at all, whatever it says.
        if not _made_executable(path) and unchanged:
            pc_logging.info("The git pre-commit hook is in place already: %s" % path)
            return True
    except HookError as e:
        pc_logging.warning("Not installing a git pre-commit hook: %s: %s; %s" % (path, e, advice))
        return False
    except (OSError, UnicodeDecodeError) as e:
        pc_logging.warning("Not installing a git pre-commit hook: %s cannot be written: %s" % (path, e))
        return False
    pc_logging.info(
        "%s the git pre-commit hook that runs 'pc qual test --pre-commit' and checks the receipt is staged: %s"
        % ("Updated" if existing and BEGIN in existing else "Installed", path)
    )
    return True
