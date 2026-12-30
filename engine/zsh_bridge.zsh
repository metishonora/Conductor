# Invoked as zsh -fi +m <script> <operation> <name> [args...].
# Keep the prompt off the command line and away from startup files. There is
# no eval or dynamic command string. Aliases need a literal command token on
# a line parsed AFTER the user's Zsh configuration has loaded.
typeset -r _cd_operation=$1 _cd_name=$2 _cd_start=$PWD
shift 2
if [[ ${1-} == --frame ]]; then
  [[ ${#2} == 32 && $2 != *[^0-9a-f]* ]] || exit 117
  typeset -r _cd_frame=$2
  shift 2
else
  typeset -r _cd_frame=''
fi
if [[ ${1-} == --encoded ]]; then
  # A Windows parent uses nonempty ASCII tokens. Decode exactly once, before
  # loading aliases. No external programs or shell evaluation are involved.
  shift
  [[ ${1-} == <-> && $1 == $(( $# - 1 )) ]] || exit 117
  shift
  typeset -a _cd_args=()
  for _cd_word in "$@"; do
    [[ $_cd_word == x* && $_cd_word != *[^a-zA-Z0-9_.%~-]* && $_cd_word != *%00* ]] || exit 117
    [[ ${_cd_word//\%[0-9A-F][0-9A-F]/} != *%* ]] || exit 117
    _cd_word=${_cd_word#x}
    builtin printf -v _cd_value '%b' "${_cd_word//\%/\\x}" || exit 117
    _cd_args+=( "$_cd_value" )
  done
  unset _cd_word _cd_value
else
  typeset -a _cd_args=( "$@" )
fi
typeset -r _cd_args
set --
{
  builtin setopt rcs
  for _cd_init in .zshenv .zshrc; do
    # .zshenv may change ZDOTDIR. Never source a relative file from the work tree.
    _cd_base=${ZDOTDIR:-$HOME}
    [[ $_cd_base == /* || $_cd_base == [a-zA-Z]:[\\/]* ]] || exit 120
    if [[ -f "$_cd_base/$_cd_init" ]]; then
      builtin source "$_cd_base/$_cd_init" || {
        [[ $_cd_init == .zshenv ]] && exit 118
        exit 119
      }
    fi
  done
} </dev/null >/dev/null 2>&1
\builtin unsetopt monitor
\builtin setopt aliases
\builtin cd -q -- "$_cd_start" || exit 121
[[ $PWD == "$_cd_start" ]] || exit 121

# Parse the literal commands after .zshrc. Keep the entire dispatch inside one
# top-level statement so preexec hooks cannot run between the two delimiters.
function _cd_dispatch {
  if [[ $_cd_operation == check ]]; then
    # Use exactly the same expansion as a real wrapper, even with KSH_ARRAYS.
    \builtin \print -rl -- 'conductor:check' "${_cd_args[@]}"
    IFS= \builtin \read -ru 0 _cd_line || exit 116
    \builtin \print -rl -- "$_cd_line" 'conductor:end'
    return 0
  fi

  _cd_kind="$(\builtin \whence -w -- "$_cd_name")"
  case "$_cd_kind" in
    "$_cd_name: alias") _cd_type=alias ;;
    "$_cd_name: function") _cd_type=function ;;
    *) \builtin \print -ru2 -- 'conductor: wrapper missing'; exit 122 ;;
  esac
  case "$_cd_operation" in
    help)
      \builtin \print -r -- "conductor:$_cd_type"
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
  return $?
}

if [[ -z $_cd_frame ]]; then
  _cd_dispatch
  exit $?
fi
# This is a disposable piped shell. Run EXIT hooks once in its parent, outside
# the payload. A wrapper using exec or exit cannot skip the closing delimiter.
\builtin \trap - DEBUG
{
  \builtin \print -rn -- "conductor:${_cd_frame}:begin"
  (
    \builtin \trap - EXIT
    _cd_dispatch
  )
  _cd_status=$?
  \builtin \print -rn -- "conductor:${_cd_frame}:end"
  exit $_cd_status
}
