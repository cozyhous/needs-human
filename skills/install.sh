#!/bin/sh
# Installs the needs-human skills as symbolic links in ~/.agents/skills and ~/.claude/skills.
#
# Usage: skills/install.sh [--dry-run] [--uninstall] [--source <checkout>]
#   --source <checkout>  the needs-human checkout that the links point to. Without it, the main checkout of this
#                        repository, also when the script runs in a worktree.
#   --dry-run            print what would be done, and change nothing
#   --uninstall          remove only the links that this script made
#   NH_SKILLS_HOME       home folder to install into (default: $HOME), for tests
#
# The links:
#   <home>/.agents/skills/<skill> -> <checkout>/skills/<skill>
#   <home>/.claude/skills/<skill> -> <home>/.agents/skills/<skill>
# A real file or folder with that name is left alone, and so is a link that leads to something else than a needs-human checkout. The
# script then ends with 1.
set -eu

SKILLS="needs-human-agent needs-human-operator needs-human-setup"

usage() {
  sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
}

dry_run=0
uninstall=0
source_dir=""
while [ $# -gt 0 ]; do
  case $1 in
    --dry-run) dry_run=1 ;;
    --uninstall) uninstall=1 ;;
    --source)
      if [ $# -lt 2 ]; then
        echo "install.sh: --source needs a path." >&2
        exit 2
      fi
      source_dir=$2
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "install.sh: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

# Find the real place of the script, also when it was called through a symbolic link.
script=$0
while [ -L "$script" ]; do
  target=$(readlink "$script")
  case $target in
    /*) script=$target ;;
    *) script=$(dirname "$script")/$target ;;
  esac
done
here=$(cd "$(dirname "$script")" && pwd -P)

# With environment variables that point to another repository, git would answer for that one instead of this folder.
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_PREFIX

if [ -n "$source_dir" ]; then
  source_dir=$(cd "$source_dir" && pwd -P)
elif top=$(cd "$here" && git rev-parse --show-toplevel 2>/dev/null); then
  # When the tool folder was unpacked inside another repository, git answers with the outer one. The links must not point there.
  if ! [ "$top" -ef "$(dirname "$here")" ]; then
    echo "install.sh: $(dirname "$here") is a folder inside another git repository ($top), so nothing was installed." >&2
    echo "  Clone needs-human outside of that repository and run this again, or name a checkout with --source." >&2
    exit 1
  fi
  # The main checkout is the parent of the common git folder (.git). A worktree may be deleted, so the links do not point to one.
  source_dir=$(dirname "$(cd "$here" && cd "$(git rev-parse --git-common-dir)" && pwd -P)")
else
  source_dir=$(dirname "$here")
fi

# The former name of NH_SKILLS_HOME. If it were ignored, a trial would change the links of the real home folder.
if [ -n "${CP_SKILLS_HOME+set}" ]; then
  echo "install.sh: The environment variable CP_SKILLS_HOME is no longer used. Unset it and use NH_SKILLS_HOME." >&2
  exit 1
fi
home=${NH_SKILLS_HOME:-$HOME}
agents_dir=$home/.agents/skills
claude_dir=$home/.claude/skills
failed=0

run() {
  if [ "$dry_run" -eq 1 ]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

# Says what was done. A dry run has already printed the command and did nothing.
report() {
  [ "$dry_run" -eq 1 ] || echo "$*"
}

# is_ours <path of the link>: whether the link leads to this skill in a needs-human checkout, or to one that is gone.
is_ours() {
  target=$(readlink "$1")
  case $target in
    /*) ;;
    *) target=$(dirname "$1")/$target ;;
  esac
  case $target in
    */skills/"$(basename "$1")") ;;
    *) return 1 ;;
  esac
  [ ! -e "$target" ] || [ -e "$(dirname "$(dirname "$target")")/bin/nhctl" ]
}

# link <target> <path of the link>
link() {
  if [ -L "$2" ]; then
    current=$(readlink "$2")
    if [ "$current" = "$1" ]; then
      echo "Unchanged: $2 -> $1"
      return
    fi
    if ! is_ours "$2"; then
      echo "install.sh: $2 leads to $current. That is something else, so it was left alone." >&2
      failed=1
      return
    fi
    run ln -sfn "$1" "$2"
    report "Changed: $2 -> $1 (before: $current)"
  elif [ -e "$2" ]; then
    echo "install.sh: $2 is a file or folder, not a link, so it was left alone." >&2
    failed=1
  else
    run ln -s "$1" "$2"
    report "Created: $2 -> $1"
  fi
}

# unlink_if <target> <path of the link>: removes the link only if it points to that target.
unlink_if() {
  if [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ]; then
    run rm "$2"
    report "Removed: $2"
  elif [ -e "$2" ] || [ -L "$2" ]; then
    echo "Kept: $2 (this script did not make that link)"
  fi
}

if [ "$uninstall" -eq 1 ]; then
  for skill in $SKILLS; do
    unlink_if "$agents_dir/$skill" "$claude_dir/$skill"
    unlink_if "$source_dir/skills/$skill" "$agents_dir/$skill"
  done
  exit 0
fi

for skill in $SKILLS; do
  if [ ! -f "$source_dir/skills/$skill/SKILL.md" ]; then
    echo "install.sh: $source_dir/skills/$skill/SKILL.md does not exist." >&2
    echo "  If the main checkout is out of date, update it with nhctl self-update, or name a checkout with --source." >&2
    exit 1
  fi
done

echo "checkout: $source_dir"
run mkdir -p "$agents_dir" "$claude_dir"
for skill in $SKILLS; do
  link "$source_dir/skills/$skill" "$agents_dir/$skill"
  link "$agents_dir/$skill" "$claude_dir/$skill"
done
exit "$failed"
