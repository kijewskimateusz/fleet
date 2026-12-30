zstyle :compinstall filename "$HOME/.zshrc"
autoload -Uz compinit
compinit

for conf in "$HOME/zshrc/"*.zsh(N); do
  case "${conf:t}" in
    direnv.zsh|starship.zsh|zoxide.zsh)
      command -v "${conf:t:r}" >/dev/null || continue ;;
  esac
  source "$conf"
done
unset conf
if [[ -r "$HOME/.zshrc.local" ]]; then source "$HOME/.zshrc.local"; fi
