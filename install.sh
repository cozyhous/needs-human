#!/bin/sh
# Installs nhctl on this Mac: a Python environment in the tool folder and the link ~/.local/bin/nhctl.
#
# Usage: ./install.sh [--dry-run] [--python <path>]
#   --python <path>  the Python 3.11 or later that the environment is made with. Without it: python3 in /opt/homebrew/bin, in
#                    /usr/local/bin and on PATH, then python3.N in these folders, the highest version first
#   --dry-run        only look, and say what would be done
#
# It changes two things, and it can be run again at any time:
#   <tool folder>/.venv    the environment with the packages cryptography and PyYAML, which pip downloads. It has a file
#                          needs-human.txt as its mark. An environment without that mark is never touched
#   ~/.local/bin/nhctl     a link to bin/nhctl of this folder. An nhctl that is there already is never replaced, and nothing at all
#                          is changed when the shell would run another program called nhctl
# It does not edit your shell profile, and it does not use sudo. Everything else of an installation is `nhctl setup status`.
set -eu

usage() {
  sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
}

stop() {
  printf '%s\n' "install.sh: $1" >&2
  shift
  [ $# -eq 0 ] || printf '  %s\n' "$@" >&2
  exit 1
}

dry_run=0
chosen=
while [ $# -gt 0 ]; do
  case $1 in
    --dry-run) dry_run=1 ;;
    --python)
      if [ $# -lt 2 ] || [ -z "$2" ]; then
        echo "install.sh: --python needs a path." >&2
        exit 2
      fi
      chosen=$2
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

# Without the Command Line Tools, git and /usr/bin/python3 only open a window that asks to install them.
xcode-select -p >/dev/null 2>&1 || stop "the Command Line Tools of Xcode are missing. Nothing was changed." \
  "Install them with: xcode-select --install" "Then run this again."

# Find the real place of the script, also when it was called through a symbolic link.
script=$0
while [ -L "$script" ]; do
  target=$(readlink "$script")
  case $target in
    /*) script=$target ;;
    *) script=$(dirname "$script")/$target ;;
  esac
done
root=$(CDPATH= cd "$(dirname "$script")" && pwd -P)

# With environment variables that point to another repository, git would answer for that one instead of this folder.
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_PREFIX
top=$(cd "$root" && git rev-parse --show-toplevel 2>/dev/null) || stop "$root is not a checkout of git, so nhctl could not update itself. Nothing was changed." \
  "Get it with git clone, as the manual shows (docs/manual/en/install.md)."
[ "$top" -ef "$root" ] || stop "$root is a folder inside another git repository ($top). Nothing was changed." \
  "Clone needs-human outside of that repository and run this there."
common=$(cd "$root" && cd "$(git rev-parse --git-common-dir)" && pwd -P)
[ "$common" -ef "$root/.git" ] || stop "$root is a worktree, which may be deleted one day. Nothing was changed." \
  "Run this in the main checkout: $(dirname "$common")"

# --- Every nhctl that is there already, before anything is changed

link=$HOME/.local/bin/nhctl
ours=$root/bin/nhctl
in_the_way=
newline='
'
# The place of the link: right when it is a link to our program. A file that only has the same content is another program.
right=0
if [ -L "$link" ] && [ "$link" -ef "$ours" ]; then
  right=1
elif [ -L "$link" ] || [ -e "$link" ]; then
  in_the_way="$link"
fi
# Every folder of PATH. A program that comes later would be run as soon as an earlier one is gone.
rest=${PATH:-}:
while [ -n "$rest" ]; do
  folder=${rest%%:*}
  rest=${rest#*:}
  [ -n "$folder" ] || folder=.
  found=$folder/nhctl
  if [ -f "$found" ] && [ -x "$found" ] && ! [ "$found" -ef "$ours" ] && ! [ "$folder" -ef "$HOME/.local/bin" ]; then
    in_the_way="$in_the_way${in_the_way:+$newline}$found"
  fi
done
if [ -n "$in_the_way" ]; then
  {
    echo "install.sh: An nhctl is already there. Nothing was changed."
    printf '%s\n' "$in_the_way" | while IFS= read -r found; do ls -ld "$found" | sed 's/^/  /'; done
    echo "  This tool may only be installed where no other program is called nhctl, because the agents and the scripts call it by"
    echo "  this name. When it is an old link of yours to a tool folder that you no longer use, delete the link and run this again."
  } >&2
  exit 1
fi

# --- The Python environment

venv=$root/.venv
mark=$venv/needs-human.txt

# works <python>: whether it has everything that nhctl needs. The working directory is not searched for modules.
works() {
  "$1" -c '
import sys
sys.path = [path for path in sys.path if path]
assert sys.version_info >= (3, 11)
import yaml
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa' </dev/null >/dev/null 2>&1
}

# can_make <python>: whether an environment can be made with it.
can_make() {
  "$1" -c 'import sys, ensurepip, venv; sys.exit(sys.version_info < (3, 11))' </dev/null >/dev/null 2>&1
}

# unfit <executable>: whether it is a shim of a version manager (pyenv, asdf, mise), whose version changes with the folder, or
# the environment itself, which is emptied before it is made.
unfit() {
  case $(CDPATH= cd -P "$(dirname "$1")" 2>/dev/null && pwd -P)/ in "$venv"/*) return 0 ;; esac
  case $(CDPATH= cd -P "$(dirname "$1")" 2>/dev/null && pwd -P)/ in */shims/*) return 0 ;; esac
  case $(readlink "$1" 2>/dev/null || :) in */shims/*) return 0 ;; esac
  return 1
}

find_python() {
  if [ -n "$chosen" ]; then
    ! unfit "$chosen" && can_make "$chosen" || stop "$chosen is not a Python 3.11 or later that can make an environment (or it is a shim, or in $venv). Nothing was changed."
    printf '%s\n' "$chosen"
    return
  fi
  first=$(command -v python3 2>/dev/null || :)
  for candidate in /opt/homebrew/bin/python3 /usr/local/bin/python3 ${first:+"$first"}; do
    if [ -x "$candidate" ] && ! unfit "$candidate" && can_make "$candidate"; then
      printf '%s\n' "$candidate"
      return
    fi
  done
  for folder in /opt/homebrew/bin /usr/local/bin ${first:+"${first%/*}"}; do
    minor=99
    while [ "$minor" -ge 11 ]; do
      candidate=$folder/python3.$minor
      minor=$((minor - 1))
      if [ -x "$candidate" ] && ! unfit "$candidate" && can_make "$candidate"; then
        printf '%s\n' "$candidate"
        return
      fi
    done
  done
  stop "there is no Python 3.11 or later. Nothing was changed." "Install one, for example with Homebrew: brew install python" \
    "or name one with --python <path>."
}

made_here="Made by install.sh of needs-human, which makes everything in this folder again when it is needed."
# has_mark: whether this script made the environment. A file that only has the name of the mark does not count.
has_mark() {
  [ -f "$mark" ] && [ ! -L "$mark" ] && [ "$(cat "$mark")" = "$made_here" ]
}

if [ -L "$venv" ]; then
  stop "$venv is a link, so this script did not make it. Nothing was changed." "Move it away and run this again."
elif [ -e "$venv" ] && ! has_mark; then
  if [ -d "$venv" ] && [ -z "$(ls -A "$venv")" ]; then
    # This script may have been stopped right after it made the folder, but it cannot know that.
    stop "$venv is an empty folder without the mark of this script. Nothing was changed." \
      "When nobody needs it, delete it with rmdir and run this again."
  fi
  stop "$venv is there, and this script did not make it. Nothing was changed." "Move it away and run this again."
elif has_mark && [ -z "$chosen" ] && works "$venv/bin/python3"; then
  echo "Unchanged: $venv"
else
  python=$(find_python)
  if [ "$dry_run" -eq 1 ]; then
    echo "Would make: $venv with $python, and download cryptography and PyYAML into it with pip"
  else
    echo "Making $venv with $python"
    # The mark comes first and stays, so that a run that was stopped is known as ours. Everything else in there is made again.
    [ -d "$venv" ] || mkdir "$venv"
    has_mark || printf '%s\n' "$made_here" >"$mark"
    find "$venv" -mindepth 1 -maxdepth 1 ! -name needs-human.txt -exec rm -rf {} +
    "$python" -m venv "$venv"
    "$venv/bin/python3" -m pip install --quiet --disable-pip-version-check cryptography PyYAML
    works "$venv/bin/python3" || stop "the environment in $venv does not work, although pip reported no error. Run this again, or name another Python with --python."
    echo "Made: $venv"
  fi
fi

# --- The link

if [ "$right" -eq 1 ]; then
  echo "Unchanged: $link -> $ours"
elif [ "$dry_run" -eq 1 ]; then
  echo "Would make: $link -> $ours"
else
  mkdir -p "$HOME/.local/bin"
  ln -s "$ours" "$link"
  echo "Made: $link -> $ours"
fi
[ "$dry_run" -eq 0 ] || exit 0

"$link" --version
case ":${PATH:-}:" in
  *":$HOME/.local/bin:"*) ;;
  *)
    echo "~/.local/bin is not in your PATH. Add this line to the profile of your shell (~/.zprofile for zsh) and open a new terminal:"
    echo '  export PATH="$HOME/.local/bin:$PATH"'
    ;;
esac
echo "Next: $link setup status"
