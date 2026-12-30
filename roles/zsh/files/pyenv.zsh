export PYENV_ROOT="$HOME/.pyenv"
export PATH="$PYENV_ROOT/bin:$PATH"
if (( $+commands[pyenv] )); then
  export PIPENV_PYTHON="$PYENV_ROOT/shims/python"
  if [[ -n "$(print -r -- "$PYENV_ROOT"/versions/3.14*(N/))" ]]; then
    export PYENV_VERSION=3.14
  fi
  eval "$(pyenv init -)"
fi
