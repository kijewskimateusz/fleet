# Set terminal tab title to current working directory
function set_terminal_title() {
  print -Pn "\e]2;%1~\a"
}

autoload -Uz add-zsh-hook
add-zsh-hook precmd set_terminal_title
add-zsh-hook chpwd set_terminal_title
