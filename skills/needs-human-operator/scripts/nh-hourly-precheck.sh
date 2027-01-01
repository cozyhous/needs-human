#!/bin/zsh
# The hourly check of needs-human. `nh_watch_precheck.py --hourly` calls it.
#
# It runs `nhctl self-update --automatic` and `nhctl board sync` and keeps the results in the result folder.
# Exit codes: 0 wake the operator bot (something failed, sync changed a label, a comment of the owner has no answer yet, or there is a new version
# of the tool that the owner has to hear of, because update.automatic is false),
# 1 nothing to do, 2 the check did not run (the settings could not be read or the result folder could not be written). With 2 there was
# no board sync, and the reason is on stderr. The files in the result folder may be from the last check or only partly new.
# nh_watch_precheck.py puts that reason into error.txt and wakes the operator bot.
#
# The values come from the settings of the instance folder (config/instance.yaml), read once with `nhctl config show`. That happens after
# self-update, because an update can change the settings. With values from before and after it, the check could sync one repository and
# read the comments of another.
# An environment variable comes first.
#   NH_NHCTL           path of nhctl. Default: ~/.local/bin/nhctl
#   NH_OPERATOR_AGENT  Agent ID of the operator bot (operator.agent_id)
#   NH_HOURLY_DIR      result folder (paths.hourly_dir). Not the folder with the baseline of board sync
#   NH_OWNER           GitHub login of the owner (owner)
#   NH_PYTHON          Python for nh_hourly_attention.py. Default: /usr/bin/python3
# The repository cannot be changed: the check stops when NH_REPO or NH_REPOSITORY differs from the settings. For a trial with another
# repository, name another instance in NHCTL_INSTANCE_DIR.
set -u

: "${NH_NHCTL:=$HOME/.local/bin/nhctl}"
: "${NH_PYTHON:=/usr/bin/python3}"

# The real folder of the scripts, also when this file is called through a symbolic link (~/.agents/skills/...).
HERE="${0:A:h}"

# Stops because of an environment variable by a former name, before anything is updated or written.
"$NH_PYTHON" -I "$HERE/../../../nhctl/former.py" || exit 2

export NH_NHCTL NHCTL_NO_UPDATE_CHECK=1
# An automation may run with a short PATH, so the usual folders of gh are added at the end. At the start they would hide a gh put there for a trial.
export PATH="${PATH:-/usr/bin:/bin}:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"

update_rc=0
# stop <reason>: writes nothing more and ends. The output of a failed self-update is kept with it.
stop() {
  print -ru2 -- "$1"
  [[ $update_rc -eq 0 ]] || cat "$work/self-update.json" "$work/self-update.err" >&2
  exit 2
}

# The result folder is known only after self-update. Until then the output goes to a temporary folder.
work=$(mktemp -d) || stop "Could not create a temporary folder."
trap 'rm -rf "$work"' EXIT
# The working folder is outside the workspaces of the Registry, so that nhctl goes by --agent only.
cd "$work" || stop "Could not use the temporary folder."

"$NH_NHCTL" self-update --automatic --json >self-update.json 2>self-update.err
update_rc=$?

"$NH_NHCTL" config show >config.txt 2>config.err || stop "Could not read the instance settings. $(<config.err)"
typeset -A settings
while IFS=$'\t' read -r key value; do settings[$key]=$value; done <config.txt
for key in repository owner operator.agent_id paths.hourly_dir paths.instance_dir; do
  [[ -n ${settings[$key]:-} ]] || stop "The setting $key is missing."
done
repository=${settings[repository]}
# The same rule as in the watches that follow (nh_watch_common.py). An empty value counts as different.
[[ ${(L)${NH_REPO-$repository}} == ${(L)repository} && ${(L)${NH_REPOSITORY-$repository}} == ${(L)repository} ]] ||
  stop "NH_REPO (${NH_REPO-not set}) or NH_REPOSITORY (${NH_REPOSITORY-not set}) is not the repository of the instance ($repository). For a trial with another repository, name another instance in NHCTL_INSTANCE_DIR."
: "${NH_OPERATOR_AGENT:=${settings[operator.agent_id]}}"
: "${NH_HOURLY_DIR:=${settings[paths.hourly_dir]}}"
export NH_OWNER="${NH_OWNER:-${settings[owner]}}"
# From here on, nhctl uses the instance that was just read.
export NHCTL_INSTANCE_DIR=${settings[paths.instance_dir]}

[[ $NH_HOURLY_DIR == /* ]] || stop "The result folder must be an absolute path (NH_HOURLY_DIR: $NH_HOURLY_DIR)."
mkdir -p "$NH_HOURLY_DIR" && cd "$NH_HOURLY_DIR" || stop "Could not write to the result folder: $NH_HOURLY_DIR"
# Marks the repository that uses the folder first. ln fails when the mark exists, so only one of two repositories that start at once gets it.
owner_file=repository.txt
if [[ ! -e $owner_file && ! -L $owner_file ]]; then
  print -r -- "$repository" >".$owner_file.$$" || stop "Could not write to the result folder: $NH_HOURLY_DIR"
  ln ".$owner_file.$$" "$owner_file" 2>/dev/null
  rm -f ".$owner_file.$$"
fi
folder_owner=$(<$owner_file) || stop "Could not find out which repository uses the result folder: $NH_HOURLY_DIR/$owner_file"
[[ ${(L)folder_owner} == ${(L)repository} ]] ||
  stop "$NH_HOURLY_DIR is the result folder of $folder_owner, so it is not used for $repository."
cp "$work/self-update.json" "$work/self-update.err" . || stop "Could not write to the result folder: $NH_HOURLY_DIR"

"$NH_NHCTL" --agent "$NH_OPERATOR_AGENT" board sync --json >board-sync.json 2>board-sync.err
sync_rc=$?

date "+%Y-%m-%dT%H:%M:%S%z" >last-run

if [[ $update_rc -ne 0 || $sync_rc -ne 0 ]]; then
  exit 0
fi

"$NH_PYTHON" -I "$HERE/nh_hourly_attention.py" "$NH_HOURLY_DIR/board-sync.json" "$NH_HOURLY_DIR/self-update.json"
