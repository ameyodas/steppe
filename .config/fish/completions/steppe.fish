# steppe: the desktop's scripts by name (steppe/steppe)
complete -c steppe -f -n __fish_is_first_arg -a "(steppe --list 2>/dev/null | string replace -r '^\S+\s+(\S+)\s+(.*)' '\$1\t\$2')"
complete -c steppe -f -n __fish_is_first_arg -l list -d "every command and what it does"
complete -c steppe -f -n __fish_is_first_arg -l path -d "the file a command runs"
complete -c steppe -f -n __fish_is_first_arg -l check -d "lint and check the scripts"
complete -c steppe -f -n __fish_is_first_arg -l index -d "rewrite steppe/README.md"
complete -c steppe -f -n "__fish_seen_subcommand_from open" -a "clipboard wallpapers snippets characters ask shelf widget" -d "show or hide it"
complete -c steppe -f -n "__fish_seen_subcommand_from app" -a "browser files music show" -d "from me/me.toml"
