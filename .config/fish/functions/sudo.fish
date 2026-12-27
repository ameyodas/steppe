function sudo --description 'sudo; asks for the password on a screen of its own (steppe sudo-screen)'
    # not for sudo's own errands (-k, -n, -l, -v …), and `command sudo` is always the plain one
    if status is-interactive; and set -q argv[1]; and not string match -qr -- '^-([knKlSAhVv]|-)' $argv[1]; and command -q steppe
        steppe sudo-screen $argv; or return 1
    end
    command sudo $argv
end
