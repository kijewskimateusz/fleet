if [[ -x "${HOMEBREW_PREFIX:-/opt/homebrew}/bin/brew" ]]; then
  eval "$("${HOMEBREW_PREFIX:-/opt/homebrew}/bin/brew" shellenv)"
  FPATH="$HOMEBREW_PREFIX/share/zsh/site-functions:${FPATH}"
fi
