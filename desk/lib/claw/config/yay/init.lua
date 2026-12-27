-- yay's config when claw runs it, and only then: claw points XDG_CONFIG_HOME here (../../view.py), and
-- the first line below puts it back for everything yay starts. Typed by hand, yay is as it comes.
-- (doc: github.com/Jguer/yay/blob/next/doc/lua.md)
os.setenv("XDG_CONFIG_HOME", os.getenv("CLAW_XDG_CONFIG_HOME"))

local LIB = os.getenv("CLAW_LIB")
local VIEW = "python3 '" .. LIB:gsub("'", "'\\''") .. "/view.py' "

-- pacman and makepkg run behind the clean screen: a short plan, one question, one progress line
yay.opt.sudo_bin = LIB .. "/bin/sudo"
yay.opt.makepkg_bin = LIB .. "/bin/makepkg"

-- fewer questions; the review of AUR packages is below
yay.opt.clean_menu = false
yay.opt.diff_menu = false
yay.opt.remove_make = "yes"      -- packages only needed for building go again afterwards
yay.opt.clean_after = true       -- and so do the sources and the built package

-- ── updates: one short plan instead of the numbered list ──────────────────
-- e at the question opens yay's own menu, to leave packages out
yay.create_autocmd("UpgradeSelect", {
  desc = "the update plan",
  callback = function(event)
    local path = os.tmpname()
    local f = assert(io.open(path, "w"))
    for _, list in ipairs({ event.data.upgrades, event.data.pulled_dependencies }) do
      for _, p in ipairs(list) do
        f:write(table.concat({ p.name, p.repository, p.local_version, p.remote_version }, "\t"), "\n")
      end
    end
    f:close()
    os.setenv("PAC_CONF", yay.opt.pacman_conf or "/etc/pacman.conf")
    os.execute(VIEW .. "plan " .. path)
    f = assert(io.open(path))
    local answer = f:read("*a")
    f:close()
    os.remove(path)
    if answer == "exclude" then return end     -- yay's own menu, to leave packages out
    if answer ~= "yes" then yay.abort("Nothing changed.") end     -- no, or it was stopped before it could ask
    os.setenv("PAC_CONFIRMED", "1")            -- pacman's "Proceed?" is answered; its other questions aren't
    return { exclude = {}, skip_menu = true }
  end,
})

-- ── AUR packages: what's new in the build files, always shown before building ──
-- (yay's own version is a menu and a raw diff). No clear yes, or it can't be shown: nothing is built
yay.create_autocmd("AURPreInstall", {
  desc = "the AUR review",
  callback = function(event)
    local path = os.tmpname()
    local dir = "'" .. event.data.dir:gsub("'", "'\\''") .. "'"
    os.execute(VIEW .. "review " .. path .. " " .. dir)
    local f = assert(io.open(path))
    local answer = f:read("*a")
    f:close()
    os.remove(path)
    if answer ~= "yes" then yay.abort("not approved, so nothing was built.") end
    os.setenv("PAC_CONFIRMED_AUR", "1")        -- that was the question: pacman's isn't asked after the build
  end,
})
