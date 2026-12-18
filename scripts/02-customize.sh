#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=../config/os.env
source "${ROOT_DIR}/config/os.env"

export SOURCE_DATE_EPOCH
BUILD_DIR="${BUZZ_WORK_DIR:-${ROOT_DIR}/build}"
OUT_DIR="${BUZZ_OUT_DIR:-${ROOT_DIR}/build}"
ROOTFS_DIR="${BUILD_DIR}/rootfs"

if [[ ! -d "${ROOTFS_DIR}/etc" ]]; then
    echo "[ERROR] Rootfs not found at ${ROOTFS_DIR}. Run 01-bootstrap.sh first." >&2
    exit 1
fi
mkdir -p "${OUT_DIR}"

echo "[02-customize] Generating Sleek Modern Dark & KWin Aura themes..."
python3 "${ROOT_DIR}/branding/generate_themes.py"

mkdir -p "${ROOTFS_DIR}/usr/share/color-schemes"
cp -f "${ROOT_DIR}/branding/generated/plasma/"*.colors "${ROOTFS_DIR}/usr/share/color-schemes/"

mkdir -p "${ROOTFS_DIR}/etc/xdg/autostart" "${ROOTFS_DIR}/etc/sddm.conf.d" \
    "${ROOTFS_DIR}/usr/share/wayland-sessions" "${ROOTFS_DIR}/etc/usbguard" \
    "${ROOTFS_DIR}/etc/systemd/zram-generator.conf.d" \
    "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants" \
    "${ROOTFS_DIR}/etc/repart.d" \
    "${ROOTFS_DIR}/usr/share/wallpapers/BuzzFortress/contents/images" \
    "${ROOTFS_DIR}/etc/sysupdate.d" "${ROOTFS_DIR}/usr/share/buzz-catalog/entries" \
    "${ROOTFS_DIR}/usr/share/applications" "${ROOTFS_DIR}/etc/skel/Desktop"
cp -f "${ROOT_DIR}/branding/generated/kwin/buzz-domain-aura.kwinrules" \
    "${ROOTFS_DIR}/etc/xdg/buzz-domain-aura.kwinrules"
cp -f "${ROOT_DIR}/branding/generated/xdg/"* "${ROOTFS_DIR}/etc/xdg/"

# GRUB theme for the installed system (the live ISO writes its own grub.cfg).
mkdir -p "${ROOTFS_DIR}/usr/share/grub/themes/buzz" "${ROOTFS_DIR}/etc/default"
cp -f "${ROOT_DIR}/branding/generated/grub/theme.txt" \
    "${ROOTFS_DIR}/usr/share/grub/themes/buzz/theme.txt"
GRUB_DEFAULTS="${ROOTFS_DIR}/etc/default/grub"
touch "${GRUB_DEFAULTS}"
if ! grep -q '^GRUB_THEME=' "${GRUB_DEFAULTS}"; then
    cat >> "${GRUB_DEFAULTS}" <<'EOF'

# Buzz OS
GRUB_THEME="/usr/share/grub/themes/buzz/theme.txt"
GRUB_TIMEOUT=3
GRUB_DISABLE_OS_PROBER=true
EOF
fi

# Portal allowlist: one trusted backend on a KDE-only desktop.
mkdir -p "${ROOTFS_DIR}/etc/xdg/xdg-desktop-portal"
cat > "${ROOTFS_DIR}/etc/xdg/xdg-desktop-portal/portals.conf" <<'EOF'
[preferred]
default=kde
EOF
cp -f "${ROOT_DIR}/branding/generated/wallpaper/buzz-fortress-dark.svg" \
    "${ROOTFS_DIR}/usr/share/wallpapers/BuzzFortress/contents/images/1920x1080.svg"
cp -f "${ROOT_DIR}/config/sysupdate.d/"*.transfer "${ROOTFS_DIR}/etc/sysupdate.d/"
cp -f "${ROOT_DIR}/config/repart.d/"*.conf "${ROOTFS_DIR}/etc/repart.d/"
cp -f "${ROOT_DIR}/config/systemd/"* "${ROOTFS_DIR}/etc/systemd/system/"
ln -sf /etc/systemd/system/buzzd.service \
    "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants/buzzd.service"
# First-boot TPM2 enrollment; conditions keep it inert on the live ISO.
ln -sf /etc/systemd/system/buzz-tpm2-enroll.service \
    "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants/buzz-tpm2-enroll.service"
# Confirm a good boot so the slot manager can reset A/B tries.
ln -sf /etc/systemd/system/buzz-boot-good.service \
    "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants/buzz-boot-good.service"
cp -f "${ROOT_DIR}/catalog/entries/"*.json "${ROOTFS_DIR}/usr/share/buzz-catalog/entries/"

# NetworkManager: override Ubuntu 10-globally-managed-devices so Ethernet & Wi-Fi auto-connect via DHCP
mkdir -p "${ROOTFS_DIR}/etc/NetworkManager/conf.d" "${ROOTFS_DIR}/etc/netplan"
cat > "${ROOTFS_DIR}/etc/NetworkManager/conf.d/zz-buzz-managed.conf" <<'EOF'
[main]
dns=systemd-resolved

[keyfile]
unmanaged-devices=none
EOF
cat > "${ROOTFS_DIR}/etc/netplan/01-buzz-nm.yaml" <<'EOF'
network:
  version: 2
  renderer: NetworkManager
EOF
chmod 600 "${ROOTFS_DIR}/etc/netplan/01-buzz-nm.yaml"

# Waydroid upstream repository (public key only; private keys never enter git).
mkdir -p "${ROOTFS_DIR}/usr/share/keyrings" "${ROOTFS_DIR}/etc/apt/sources.list.d"
cp -f "${ROOT_DIR}/config/apt/keys/waydroid.gpg" "${ROOTFS_DIR}/usr/share/keyrings/waydroid.gpg"
cp -f "${ROOT_DIR}/config/apt/sources.list.d/waydroid.sources" \
    "${ROOTFS_DIR}/etc/apt/sources.list.d/waydroid.sources"
chmod 644 "${ROOTFS_DIR}/usr/share/keyrings/waydroid.gpg" \
    "${ROOTFS_DIR}/etc/apt/sources.list.d/waydroid.sources"

# Enable core desktop services (NetworkManager, printing, nftables base).
# Bluetooth is intentionally NOT enabled at boot: the radio stays soft-blocked
# until the user opens Settings (bluetooth.service is D-Bus activated).
mkdir -p "${ROOTFS_DIR}/etc/systemd/system/printer.target.wants"
mkdir -p "${ROOTFS_DIR}/etc/bluetooth"
if [[ -f "${ROOTFS_DIR}/etc/bluetooth/main.conf" ]]; then
    sed -i 's/^#*AutoEnable.*/AutoEnable=false/' "${ROOTFS_DIR}/etc/bluetooth/main.conf"
fi
[[ -f "${ROOTFS_DIR}/usr/lib/systemd/system/NetworkManager.service" ]] && \
    ln -sf /usr/lib/systemd/system/NetworkManager.service "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants/NetworkManager.service"
[[ -f "${ROOTFS_DIR}/usr/lib/systemd/system/nftables.service" ]] && \
    ln -sf /usr/lib/systemd/system/nftables.service "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants/nftables.service"
[[ -f "${ROOTFS_DIR}/usr/lib/systemd/system/cups.service" ]] && \
    ln -sf /usr/lib/systemd/system/cups.service "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants/cups.service"
mkdir -p "${ROOTFS_DIR}/etc/NetworkManager/conf.d" "${ROOTFS_DIR}/etc/sysctl.d"
cp -f "${ROOT_DIR}/config/NetworkManager/00-buzz-mac.conf" \
    "${ROOTFS_DIR}/etc/NetworkManager/conf.d/00-buzz-mac.conf"
cp -f "${ROOT_DIR}/config/sysctl/90-buzz-hardening.conf" \
    "${ROOTFS_DIR}/etc/sysctl.d/90-buzz-hardening.conf"
# Security services must actually run, not just be installed.
for svc in usbguard apparmor systemd-resolved; do
    if [[ -f "${ROOTFS_DIR}/usr/lib/systemd/system/${svc}.service" ]]; then
        ln -sf "/usr/lib/systemd/system/${svc}.service" \
            "${ROOTFS_DIR}/etc/systemd/system/multi-user.target.wants/${svc}.service"
    fi
done

# AppArmor profiles: base helper confinement + generated domain profiles.
mkdir -p "${ROOTFS_DIR}/etc/apparmor.d"
if compgen -G "${ROOT_DIR}/config/apparmor/*" >/dev/null; then
    cp -f "${ROOT_DIR}/config/apparmor/"* "${ROOTFS_DIR}/etc/apparmor.d/"
    # Disable Ubuntu's stock bwrap-userns-restrict so it does not collide with bwrap-buzz on /usr/bin/bwrap.
    if [[ -f "${ROOTFS_DIR}/etc/apparmor.d/bwrap-buzz" && -f "${ROOTFS_DIR}/etc/apparmor.d/bwrap-userns-restrict" ]]; then
        mkdir -p "${ROOTFS_DIR}/etc/apparmor.d/disable"
        ln -sf ../bwrap-userns-restrict "${ROOTFS_DIR}/etc/apparmor.d/disable/bwrap-userns-restrict"
    fi
fi

# Default browser: Flatpak Firefox. The exported desktop id is
# org.mozilla.firefox.desktop (a plain firefox.desktop never exists because
# snapd is held at -1 and there is no Firefox deb). Flatpak Firefox is
# Wayland-native, so no MOZ_ENABLE_WAYLAND override is needed.
cat > "${ROOTFS_DIR}/etc/xdg/mimeapps.list" <<'EOF'
[Default Applications]
text/html=org.mozilla.firefox.desktop
x-scheme-handler/http=org.mozilla.firefox.desktop
x-scheme-handler/https=org.mozilla.firefox.desktop
x-scheme-handler/about=org.mozilla.firefox.desktop
x-scheme-handler/unknown=org.mozilla.firefox.desktop
EOF

# Feather profile: disable Baloo file indexing system-wide to hold 2 GB floor
cat > "${ROOTFS_DIR}/etc/xdg/baloofilerc" <<'EOF'
[Basic Settings]
Indexing-Enabled=false
EOF

# Plasma Wayland session descriptor (needed when Recommends=false omits meta-packages)
cat > "${ROOTFS_DIR}/usr/share/wayland-sessions/plasma.desktop" <<'EOF'
[Desktop Entry]
Exec=/usr/bin/startplasma-wayland
TryExec=/usr/bin/startplasma-wayland
DesktopNames=KDE
Name=Plasma (Wayland)
Comment=Buzz OS Feather Plasma Wayland
Type=Application
EOF

# FD1 fallback session (labwc) stays selectable if Plasma misses the RAM gate.
if compgen -G "${ROOT_DIR}/config/wayland-sessions/*.desktop" >/dev/null; then
    cp -f "${ROOT_DIR}/config/wayland-sessions/"*.desktop \
        "${ROOTFS_DIR}/usr/share/wayland-sessions/"
fi

# Live session Wayland autologin for SDDM (casper creates user "ubuntu")
rm -f "${ROOTFS_DIR}/etc/sddm.conf.d/buzz-theme.conf" \
    "${ROOTFS_DIR}/etc/sddm.conf.d/zz-buzz-login.conf" \
    "${ROOTFS_DIR}/usr/share/sddm/themes/breeze/theme.conf.user" \
    "${ROOTFS_DIR}/etc/xdg/kscreenlockerrc" \
    "${ROOTFS_DIR}/usr/local/libexec/buzz-user-init"
cat > "${ROOTFS_DIR}/etc/sddm.conf.d/buzz-live.conf" <<'EOF'
[General]
DisplayServer=wayland

[Wayland]
CompositorCommand=kwin_wayland --drm --no-lockscreen --no-global-shortcuts --locale1
SessionDir=/usr/share/wayland-sessions

[Autologin]
User=ubuntu
Session=plasma
Relogin=false
EOF

# USBGuard policy: allow HID keyboards/mice/tablets while blocking untrusted USB classes
cat > "${ROOTFS_DIR}/etc/usbguard/rules.conf" <<'EOF'
allow with-interface one-of { 03:00:00 03:01:01 03:01:02 }
allow with-interface equals { 09:00:00 }
EOF
chmod 600 "${ROOTFS_DIR}/etc/usbguard/rules.conf"

# Phase F8 privilege hardening: strip unnecessary setuid from mount.cifs & ssh-keysign
if [[ -f "${ROOTFS_DIR}/usr/sbin/mount.cifs" ]]; then
    chmod u-s "${ROOTFS_DIR}/usr/sbin/mount.cifs"
fi
if [[ -f "${ROOTFS_DIR}/usr/lib/openssh/ssh-keysign" ]]; then
    chmod u-s "${ROOTFS_DIR}/usr/lib/openssh/ssh-keysign"
fi

# Skip live ISO md5check service when md5sum.txt is absent
ln -sf /dev/null "${ROOTFS_DIR}/etc/systemd/system/casper-md5check.service"

# zram compressed swap: 50% RAM with zstd (Rev 4 §10)
cat > "${ROOTFS_DIR}/etc/systemd/zram-generator.conf" <<EOF
[zram0]
zram-size = ram / 2
compression-algorithm = ${ZRAM_ALGO}
EOF

echo "[02-customize] Installing buzz-pkg, D-Bus/polkit policy, QML store, and nftables perimeter..."
mkdir -p "${ROOTFS_DIR}/usr/lib/buzz" "${ROOTFS_DIR}/usr/share/buzz-store" \
    "${ROOTFS_DIR}/usr/local/libexec/buzz-runtimes" "${ROOTFS_DIR}/usr/share/buzz-catalog/entries" \
    "${ROOTFS_DIR}/etc/nftables.d" "${ROOTFS_DIR}/etc/dbus-1/system.d" \
    "${ROOTFS_DIR}/usr/share/polkit-1/actions" "${ROOTFS_DIR}/usr/local/bin"

cp -r "${ROOT_DIR}/buzz-pkg/buzzd" "${ROOTFS_DIR}/usr/lib/buzz/"
cp -r "${ROOT_DIR}/buzz-pkg/backends" "${ROOTFS_DIR}/usr/lib/buzz/"
cp -r "${ROOT_DIR}/buzz-pkg/store-gui/"* "${ROOTFS_DIR}/usr/share/buzz-store/"
# Materialize the store's catalog data next to the QML so it can load it.
python3 - "${ROOTFS_DIR}" "${ROOT_DIR}" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[2]) / "buzz-pkg" / "buzzd"))
from compat import load_catalog_directory
from store_model import build_store_rows, write_store_catalog
root = Path(sys.argv[1])
catalog = Path(sys.argv[2]) / "catalog" / "entries"
entries = load_catalog_directory(catalog) if catalog.is_dir() else []
write_store_catalog(root / "usr/share/buzz-store/catalog.json", build_store_rows(entries))
PY
cp -f "${ROOT_DIR}/runtimes/"*.sh "${ROOTFS_DIR}/usr/local/libexec/buzz-runtimes/"
chmod 755 "${ROOTFS_DIR}/usr/local/libexec/buzz-runtimes/"*.sh
cp -f "${ROOT_DIR}/scripts/enroll-tpm2.sh" "${ROOTFS_DIR}/usr/local/libexec/buzz-enroll-tpm2"
chmod 755 "${ROOTFS_DIR}/usr/local/libexec/buzz-enroll-tpm2"
cp -f "${ROOT_DIR}/scripts/buzz-calamares-fortress.sh" "${ROOTFS_DIR}/usr/local/libexec/buzz-calamares-fortress"
chmod 755 "${ROOTFS_DIR}/usr/local/libexec/buzz-calamares-fortress"
cp -f "${ROOT_DIR}/catalog/entries/"*.json "${ROOTFS_DIR}/usr/share/buzz-catalog/entries/"
cp -f "${ROOT_DIR}/buzz-pkg/buzz" "${ROOTFS_DIR}/usr/local/bin/buzz"
chmod 755 "${ROOTFS_DIR}/usr/local/bin/buzz"

cat > "${ROOTFS_DIR}/usr/local/bin/buzz-first-session" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
STAMP="${HOME}/.config/.buzz-theme-applied"
[[ -f "${STAMP}" ]] && exit 0
plasma-apply-lookandfeel -a org.kde.breezedark.desktop >/dev/null 2>&1 || true
plasma-apply-colorscheme BuzzSleekDark >/dev/null 2>&1 || true
plasma-apply-wallpaperimage /usr/share/wallpapers/BuzzFortress/contents/images/1920x1080.svg >/dev/null 2>&1 || true
if [[ -f /etc/flatpak/remotes.d/flathub.flatpakrepo ]] && command -v flatpak >/dev/null 2>&1; then
    sudo -n flatpak remote-add --if-not-exists --system flathub /etc/flatpak/remotes.d/flathub.flatpakrepo >/dev/null 2>&1 || true
fi

# Wait for plasmashell D-Bus service, then center taskbar cleanly
for _ in $(seq 1 30); do
    if qdbus6 org.kde.plasmashell /PlasmaShell >/dev/null 2>&1; then
        break
    fi
    sleep 0.5
done

PLASMA_JS=$(cat <<'JS'
var allPanels = panels();
for (var i = 0; i < allPanels.length; i++) {
    var p = allPanels[i];
    p.location = "bottom";
    p.alignment = "center";
    p.floating = true;
    p.lengthMode = "fit";
}
var allDesktops = desktops();
for (var i = 0; i < allDesktops.length; i++) {
    var widgets = allDesktops[i].widgets();
    for (var j = 0; j < widgets.length; j++) {
        if (widgets[j].type === "org.kde.plasma.digitalclock") {
            widgets[j].remove();
        }
    }
}
JS
)

if qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript "${PLASMA_JS}" >/dev/null 2>&1; then
    mkdir -p "${HOME}/.config"
    touch "${STAMP}"
fi

# Auto-launch Calamares live installer once desktop panel & dark theme are ready.
# Only in the live session: /etc/calamares/settings.conf is also present on the
# installed system, where relaunching the installer every login is wrong.
if command -v calamares >/dev/null 2>&1 && [[ -f /etc/calamares/settings.conf ]] \
    && grep -q 'boot=casper' /proc/cmdline 2>/dev/null; then
    nohup sudo -E env \
        "WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-0}" \
        "XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" \
        "DISPLAY=${DISPLAY:-:0}" \
        "QT_QPA_PLATFORM=wayland;xcb" \
        calamares >/tmp/buzz-calamares.log 2>&1 </dev/null &
fi
EOF
chmod 755 "${ROOTFS_DIR}/usr/local/bin/buzz-first-session"

mkdir -p "${ROOTFS_DIR}/etc/calamares"
cp -r "${ROOT_DIR}/packages/buzz-os-installer-settings/calamares/"* "${ROOTFS_DIR}/etc/calamares/"
mkdir -p "${ROOTFS_DIR}/etc/calamares/branding/buzz-os"
cp -f "${ROOT_DIR}/branding/generated/calamares/stylesheet.qss" \
    "${ROOTFS_DIR}/etc/calamares/branding/buzz-os/stylesheet.qss"

cat > "${ROOTFS_DIR}/usr/share/applications/buzz-installer.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Install Buzz OS 26.04
GenericName=Buzz OS Installer
Comment=Install Buzz OS Fortress Edition to disk (Btrfs + LUKS2/TPM2)
Exec=sh -c "sudo -E env WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-0} XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)} DISPLAY=${DISPLAY:-:0} QT_QPA_PLATFORM='wayland;xcb' calamares"
Icon=calamares
Terminal=false
StartupNotify=true
Categories=Qt;System;
EOF
cp -f "${ROOTFS_DIR}/usr/share/applications/buzz-installer.desktop" \
    "${ROOTFS_DIR}/etc/skel/Desktop/Install-Buzz-OS.desktop"
chmod 755 "${ROOTFS_DIR}/etc/skel/Desktop/Install-Buzz-OS.desktop"

cat > "${ROOTFS_DIR}/etc/xdg/autostart/buzz-theme-apply.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Buzz OS Sleek Dark Initializer
Exec=/usr/local/bin/buzz-first-session
OnlyShowIn=KDE;
X-KDE-autostart-phase=2
EOF

cat > "${ROOTFS_DIR}/usr/share/applications/org.buzzos.fortress.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Buzz Fortress Console
Comment=Inspect domains, spawn burner apps, and test containment
Exec=konsole -e bash -c "echo '=== Buzz OS Fortress Control ==='; cat /etc/os-release; echo; buzz system status; echo; free -m; echo; echo 'Try: buzz domain spawn --world wine'; exec bash"
Icon=security-high
Terminal=false
Categories=System;Security;
EOF
cp -f "${ROOTFS_DIR}/usr/share/applications/org.buzzos.fortress.desktop" \
    "${ROOTFS_DIR}/etc/skel/Desktop/Buzz-Fortress.desktop"
chmod 755 "${ROOTFS_DIR}/etc/skel/Desktop/Buzz-Fortress.desktop"

if [[ -f "${ROOT_DIR}/buzz-pkg/buzzd/org.buzzos.pkg.conf" ]]; then
    cp -f "${ROOT_DIR}/buzz-pkg/buzzd/org.buzzos.pkg.conf" "${ROOTFS_DIR}/etc/dbus-1/system.d/"
fi
if [[ -f "${ROOT_DIR}/buzz-pkg/buzzd/org.buzzos.pkg.policy" ]]; then
    cp -f "${ROOT_DIR}/buzz-pkg/buzzd/org.buzzos.pkg.policy" "${ROOTFS_DIR}/usr/share/polkit-1/actions/"
fi

python3 - <<PY
import sys
from pathlib import Path
sys.path.insert(0, "${ROOT_DIR}/buzz-pkg/buzzd")
from domain_gen import DomainSpec, render_nftables_ruleset
rules = render_nftables_ruleset([DomainSpec(name="wine-default", world="wine", network_class="none")])
Path("${ROOTFS_DIR}/etc/nftables.d/buzz-fortress.nft").write_text(rules, encoding="utf-8")
PY

# Snapper retention for /var, /home, domains and session (plan §5.2). Timers are
# intentionally not enabled here: on the live squashfs root they have nothing to
# snapshot. The installed system activates them from these configs.
python3 - "${ROOTFS_DIR}" "${ROOT_DIR}" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[2]) / "buzz-pkg" / "buzzd"))
from snapshot_policy import write_snapper_configs
write_snapper_configs(Path(sys.argv[1]))
PY

cat > "${ROOTFS_DIR}/etc/os-release" <<EOF
NAME="${BUZZ_OS_NAME}"
PRETTY_NAME="${BUZZ_OS_NAME} ${BUZZ_OS_VERSION} (${BUZZ_OS_EDITION})"
ID=${BUZZ_OS_ID}
ID_LIKE="${BUZZ_OS_ID_LIKE}"
VERSION_ID="${BUZZ_OS_VERSION}"
EOF

# Enforce dm-verity on the live ISO casper squashfs mount AND installed EROFS A/B root.
mkdir -p "${ROOTFS_DIR}/etc/initramfs-tools/hooks" \
    "${ROOTFS_DIR}/etc/initramfs-tools/scripts/local-top"
cp -f "${ROOT_DIR}/config/initramfs-tools/hooks/buzz-verity" \
    "${ROOTFS_DIR}/etc/initramfs-tools/hooks/buzz-verity"
chmod 755 "${ROOTFS_DIR}/etc/initramfs-tools/hooks/buzz-verity"
cp -f "${ROOT_DIR}/config/initramfs-tools/scripts/local-top/buzz-verity-root" \
    "${ROOTFS_DIR}/etc/initramfs-tools/scripts/local-top/buzz-verity-root"
chmod 755 "${ROOTFS_DIR}/etc/initramfs-tools/scripts/local-top/buzz-verity-root"
echo "[02-customize] Rebuilding initramfs with casper + installed dm-verity hooks..."
chroot "${ROOTFS_DIR}" update-initramfs -u

echo "[02-customize] Generating rootfs manifest for reproducibility..."
(cd "${ROOTFS_DIR}" && find . -xdev | LC_ALL=C sort) > "${OUT_DIR}/rootfs.manifest"
