# Buzz OS Debian Source Packages (Rev 3 Chapter 10)

Planned source packages built in `buzz-os-builder` with `dpkg-buildpackage`:
- `buzz-os-branding`: theme tokens, GRUB/Plymouth/SDDM/Plasma/Calamares themes, `os-release`
- `buzz-os-desktop-settings`: Feather Plasma layout, `/etc/xdg` defaults, Baloo disablement, KWin rules
- `buzz-os-installer-settings`: Calamares branding and Btrfs/LUKS2 configuration
- `buzz-os-livecfg`: `casper` hooks, live-user cleanup, SDDM live Wayland autologin
- `buzz-os-keyring`: APT/sysupdate signing keys & TUF trust anchor
- `buzz-welcome`: First-run hardware/driver/runtime/privacy GUI
- `buzz-os-runtime-setup`: Wine/Waydroid/VM domain templates
- `buzz-pkg`: `buzzd`, `buzz` CLI, backends, eBPF/fanotify monitor
- `buzz-store`: Kirigami/QML store & Quarantine UX
- `buzz-os-desktop`: Meta-package pinning the curated desktop set
