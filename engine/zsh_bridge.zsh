# Invoked as zsh -fi +m <script> <operation> <name> [args...].
# Keep the prompt off the command line and away from startup files. There is
# no eval or dynamic command string. Aliases need a literal command token on
# a line parsed AFTER the user's Zsh configuration has loaded.
typeset -r _cd_operation=$1 _cd_name=$2 _cd_start=$PWD
typeset -ar _cd_args=( "${@:3}" )
set --
{
  builtin setopt rcs
  for _cd_init in .zshenv .zshrc; do
    # .zshenv may change ZDOTDIR. Never source a relative file from the work tree.
    _cd_base=${ZDOTDIR:-$HOME}
    [[ $_cd_base == /* || $_cd_base == [a-zA-Z]:[\\/]* ]] || exit 120
    if [[ -f "$_cd_base/$_cd_init" ]]; then
      builtin source "$_cd_base/$_cd_init" || exit 120
    fi
  done
} </dev/null >/dev/null 2>&1
\builtin unsetopt monitor
\builtin setopt aliases
\builtin cd -q -- "$_cd_start" || exit 121
[[ $PWD == "$_cd_start" ]] || exit 121

if [[ $_cd_operation == check ]]; then
  \builtin print -r -- "${#_cd_args}:${_cd_args[1]}:${_cd_args[2]}"
  IFS= \builtin read -r _cd_line || exit 121
  \builtin print -r -- "$_cd_line"
  exit 0
fi

_cd_kind="$(\builtin whence -w -- "$_cd_name")"
case "$_cd_kind" in
  "$_cd_name: alias") _cd_type=alias ;;
  "$_cd_name: function") _cd_type=function ;;
  *) \builtin print -ru2 -- 'conductor: wrapper missing'; exit 122 ;;
esac
case "$_cd_operation" in
  help)
    \builtin print -r -- "conductor:$_cd_type"
    # Some CLIs send help to stderr. Only join the streams for this diagnostic.
    exec 2>&1 ;;
  run) ;;
  *) exit 123 ;;
esac

case "$_cd_name" in
  codex) codex "${_cd_args[@]}" ;;
  claude) claude "${_cd_args[@]}" ;;
  agy) agy "${_cd_args[@]}" ;;
  *) exit 123 ;;
esac
exit $?
