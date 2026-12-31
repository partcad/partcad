#!/bin/bash
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Bump the version on top of 'devel' and push it: the whole of
# ".github/workflows/version-bump.yml" that is not setting up.
#
#     TRIGGERING_SHA=<commit> dev-tools/ci/bump-version.sh
#
# A version bump is what CI builds, tests and publishes, and that is some 200
# jobs. So a burst of merges gets one bump rather than one each:
#
#   * It waits until 'devel' has been quiet for a while, and what lands in the
#     meantime is in the same bump.
#   * It does nothing when no commit has landed since the last bump. GitHub
#     keeps one run waiting while another runs, and what that run was started
#     for was often in the bump the first one made: 11 of the 232 bumps from
#     2026-10-20 to 2026-12-27 changed nothing but the version.
#
# The bump's message is "Version <version>" and a list of the pull requests since
# the last release, which is what 'main' is at -- not since the last bump. Any
# bump may be the one released, and "deploy.yml" makes that list the notes of the
# GitHub release.
#
#   TRIGGERING_SHA    the commit this run was started for.
#   PC_BUMP_QUIET     optional. How long 'devel' has to be quiet, in seconds.
#   PC_BUMP_MAX_WAIT  optional. How long to wait for that at most, in seconds.
#   PC_BUMP_POLL      optional. How often to look, in seconds.
#
# The whole script is one function, called on the last line: bash reads a script
# as it runs it, and "git reset --hard" below may rewrite this very file.

set -euo pipefail

# Whether this is the subject of a version bump. The second form is what they were
# called until 0.10.170.
is_bump() {
  [[ "$1" =~ ^Version\ [0-9]+\.[0-9]+\.[0-9]+$ || "$1" == 'Version updated from '* ]]
}

# The subjects of what landed after the last bump and asks for a release, one a
# line. A commit marked [SKIP] does not ask for one.
unreleased() {
  local subject history
  # Said outright: "set -e" does not reach into the "$(...)" this is called in.
  history="$(git log --first-parent --format=%s FETCH_HEAD)" || return 1
  while IFS= read -r subject; do
    if is_bump "${subject}"; then
      break
    fi
    case "${subject}" in
      '[SKIP]'*) ;;
      *) printf '%s\n' "${subject}" ;;
    esac
  done <<<"${history}"
}

# What landed since the last release, as a Markdown list, the newest first. All of
# it, [SKIP] included: that asks for no release, but is in the next one.
changes() {
  local subject history
  local -a range=(FETCH_HEAD)
  if git rev-parse --quiet --verify refs/remotes/origin/main >/dev/null; then
    range+=(^refs/remotes/origin/main)
  else
    # A fork may have no 'main', and so no release to count from.
    echo "::warning::There is no 'main'; listing what landed since the last bump." >&2
  fi
  history="$(git log --first-parent --format=%s "${range[@]}")" || return 1
  while IFS= read -r subject; do
    if is_bump "${subject}"; then
      if [ "${#range[@]}" -eq 1 ]; then break; fi
    elif [ -n "${subject}" ]; then
      printf -- '- %s\n' "${subject}"
    fi
  done <<<"${history}" |
    # GitHub runs no workflow for a commit with one of these anywhere in its
    # message, and a title that has one must not do that to the bump. Parentheses
    # rather than nothing, so that no brackets around it make another one.
    sed -E 's/\[(skip ci|ci skip|no ci|skip actions|actions skip)\]/(\1)/Ig'
}

# Return once 'devel' has not moved for PC_BUMP_QUIET seconds.
wait_until_quiet() {
  local quiet="${PC_BUMP_QUIET:-600}" max_wait="${PC_BUMP_MAX_WAIT:-1800}" poll="${PC_BUMP_POLL:-30}"
  local started=${SECONDS} moved=${SECONDS} tip now
  tip="$(git rev-parse FETCH_HEAD)"
  echo "Waiting for 'devel' to be quiet for ${quiet}s, from ${tip}."
  while [ $((SECONDS - started)) -lt "${max_wait}" ]; do
    sleep "${poll}"
    # Not worth failing over: the attempts below fetch again. It is no evidence
    # of quiet either, so only a fetch that worked ends the wait.
    git fetch --quiet origin devel || continue
    now="$(git rev-parse FETCH_HEAD)"
    if [ "${now}" != "${tip}" ]; then
      echo "'devel' moved to ${now}; waiting for it to be quiet again."
      tip="${now}"
      moved=${SECONDS}
    elif [ $((SECONDS - moved)) -ge "${quiet}" ]; then
      return 0
    fi
  done
  echo "'devel' has not been quiet for ${quiet}s in ${max_wait}s; bumping what is there."
}

# Fail unless the commit this run was started for is in 'devel'.
#
# A bump computed on a history that has already lost the commit that asked for
# it is not worth pushing. This cannot trip on its own -- something else has to
# have force-pushed 'devel' -- which is exactly the condition that went unnoticed
# four times, so it fails loudly instead of building on top of it. A legitimate
# force-push is not blocked: it triggers its own run, whose triggering commit
# *is* present.
require_trigger() {
  if ! git merge-base --is-ancestor "${TRIGGERING_SHA}" FETCH_HEAD; then
    echo "::error::${TRIGGERING_SHA} triggered this run but is no longer in 'devel'."
    echo "::error::Something force-pushed the branch and dropped it. Refusing to bump."
    return 1
  fi
}

main() {
  local attempt subjects part landed new_version=""

  git fetch origin devel
  require_trigger
  # Assigned rather than tested in place: a failure in here must stop the run, not
  # read as "nothing has landed".
  subjects="$(unreleased)"
  if [ -z "${subjects}" ]; then
    echo "::notice::Nothing has landed since the last version bump. Nothing to do."
    return 0
  fi
  wait_until_quiet

  for attempt in 1 2 3 4 5; do
    # Before 'devel', which has to be what FETCH_HEAD is. If this fails, the
    # 'main' of the checkout will do: at worst the list is longer than it has to be.
    git fetch --quiet origin +refs/heads/main:refs/remotes/origin/main || true
    git fetch origin devel
    require_trigger

    # Which part moves is the most that anything in this bump asks for. It used
    # to be what the triggering commit asked for, so a "[FEATURE]" that was
    # bumped together with a later merge moved the patch number.
    subjects="$(unreleased)"
    if [ -z "${subjects}" ]; then
      echo "::notice::Somebody else bumped the version in the meantime. Nothing to do."
      return 0
    elif grep -q '^\[MAJOR\]' <<<"${subjects}"; then
      part="major"
    elif grep -q '^\[FEATURE\]' <<<"${subjects}"; then
      part="minor"
    else
      part="patch"
    fi
    printf 'Bumping the %s version for:\n%s\n' "${part}" "${subjects}"

    # Start each attempt from the tip being pushed onto, discarding any bump a
    # previous attempt computed against an older one.
    git reset --hard FETCH_HEAD
    if [ -n "${new_version}" ]; then
      git tag -d "${new_version}" 2>/dev/null || true
    fi

    # The list goes in as a variable: "--message" is a template, and a title with
    # a brace in it would be read as one.
    landed="$(changes)"
    PC_BUMP_CHANGES="${landed}" bump-my-version bump --config-file dev-tools/bumpversion.toml \
      --message $'Version {new_version}\n\n{$PC_BUMP_CHANGES}' "${part}"
    new_version="$(git describe --tags --exact-match HEAD)"

    # No --force. If 'devel' moved while the lines above ran, this is rejected
    # and the next attempt recomputes from the new tip; it can never overwrite
    # what landed.
    #
    # --atomic makes the branch and the tag one unit. Without it a rejected
    # attempt still pushes its tag -- '--follow-tags' sends them independently
    # -- leaving '{new_version}' on a commit that was never merged, and the
    # retry cannot correct it because git will not move an existing remote tag
    # without a force. The release then builds from a tree nobody reviewed.
    if git push --atomic --follow-tags origin HEAD:devel; then
      echo "Pushed ${new_version} on attempt ${attempt}."
      return 0
    fi

    echo "::warning::'devel' moved while bumping to ${new_version}; retrying from its new tip."
  done

  # Five rejections in a row is not the ordinary race. Whatever the cause, it is
  # in the push output above, and failing is safe: no bump is not a problem, and
  # the next merge starts a fresh run.
  echo "::error::Could not push the version bump after 5 attempts; see the push errors above."
  return 1
}

main "$@"; exit
