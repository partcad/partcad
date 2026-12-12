#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What `pc qual test --pre-commit` asks of the receipts a run left: whether the commit about to be made carries them.

The daemon writes a package's qualification receipt and says whether that
changed it ('partcad.qual.receipt', the `receipts` of 'qual.run'); whether the
file is in the commit is a question about the git index on *this* machine,
which is the client's to ask -- the daemon serving a workspace can be somewhere
else, and has no business with whatever commit somebody is making.

A receipt the run did not change can still be one the commit does not carry:
written by an earlier `pc qual test` and never staged, or staged before the
run and edited by hand since. Either way the commit would record verdicts
that are not the ones beside it, so `--pre-commit` refuses it as it refuses a
receipt the run has just rewritten. A receipt git ignores is nobody's to commit,
and one outside any repository (or on a machine with no git) is judged by
whether the run changed it alone.
"""

import os
import subprocess
import typing

# The variables naming a path that git hands a hook, which it may hand
# relative to the directory the hook was started in -- the top of the work tree.
# A plain `git commit` exports `GIT_INDEX_FILE=.git/index`; a commit in a linked
# worktree exports `GIT_DIR` as well, and then the work tree is that directory.
GIT_PATH_VARIABLES = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")

# How long a single `git status` of one file may take before it is not asked.
GIT_TIMEOUT_SECONDS = 60

# What `staged` answers.
STAGED = "staged"
UNSTAGED = "unstaged"
IGNORED = "ignored"


def git_environment(cwd: str) -> dict:
    """This process's environment, with each git path variable made absolute against `cwd`."""
    env = dict(os.environ)
    for name in GIT_PATH_VARIABLES:
        value = env.get(name)
        if value and not os.path.isabs(value):
            env[name] = os.path.join(cwd, value)
    return env


def staged(path: str) -> typing.Optional[str]:
    """Whether the commit being made carries the file at `path` as it is: `STAGED`, `UNSTAGED`, `IGNORED` or None.

    None when git cannot say: no git, no repository, or a file that is not on
    this machine (a daemon elsewhere wrote it there).

    Asked from the directory this process was started in when git said which
    repository it is (`GIT_DIR`, as a commit in a linked worktree does: the work
    tree is then the current directory), and from the file's own directory
    otherwise. `--no-optional-locks`, because during `git commit -a` the index a
    hook is given is the commit's own lock file, which a status that refreshed
    it would write.
    """
    if not os.path.isfile(path):
        return None
    path = os.path.abspath(path)
    cwd = os.getcwd()
    where = cwd if os.environ.get("GIT_DIR") else os.path.dirname(path)
    try:
        answer = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "status",
                "--porcelain=v1",
                "-z",
                "--ignored=matching",
                "--untracked-files=all",
                "--",
                path,
            ],
            cwd=where,
            env=git_environment(cwd),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if answer.returncode != 0:
        return None
    return state_of(answer.stdout.decode("utf-8", errors="replace"))


def state_of(porcelain: str) -> str:
    """What `git status --porcelain=v1 -z` of one file says about whether a commit carries it as it is.

    Nothing at all is a file whose index matches it; a change staged in the
    index ('M ', 'A ') is one the commit carries. Untracked ('??'), changed
    since it was staged (anything in the second column) or staged as deleted is
    one it does not; ignored ('!!') is one nobody commits.
    """
    codes = [entry[:2] for entry in porcelain.split("\0") if len(entry) > 3 and entry[2] == " "]
    if not codes:
        return STAGED
    if all(code == "!!" for code in codes):
        return IGNORED
    for code in codes:
        if code == "??" or code[0] == "D" or code[1] != " ":
            return UNSTAGED
    return STAGED


def stale(receipts: typing.Iterable[dict]) -> typing.List[str]:
    """Why each receipt the commit does not carry as it now is, one line per receipt; empty when it carries all.

    `receipts` is what 'qual.run' answered under that name. A receipt that
    could not be written is one, whatever git says; so is one the run changed
    (unless git ignores it), and one git has staged otherwise than it is.
    """
    lines = []
    for receipt in receipts:
        where = "%s (of %s)" % (receipt.get("file"), receipt.get("package"))
        if receipt.get("error"):
            lines.append("%s could not be written: %s" % (where, receipt["error"]))
            continue
        state = staged(receipt.get("path") or "")
        if state == IGNORED:
            continue
        if receipt.get("changed"):
            lines.append("%s changed" % where)
        elif state == UNSTAGED:
            lines.append("%s is not staged as it is" % where)
    return lines
