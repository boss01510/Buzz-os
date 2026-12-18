#!/usr/bin/env python3
"""Generate Buzz OS Plasma, KWin Aura, GRUB, SDDM, Plymouth, and Calamares themes from tokens.json."""

from __future__ import annotations

import json
from pathlib import Path


def _hex_to_rgb_tuple(hex_color: str) -> str:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return f"{r},{g},{b}"


def _hex_to_float_rgb(hex_color: str) -> str:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return f"{r:.3f}, {g:.3f}, {b:.3f}"


def generate_plasma_color_scheme(tokens: dict[str, str], high_contrast: bool = False) -> str:
    """Render a KDE Plasma .colors INI file from design tokens."""
    name = "BuzzHighContrast" if high_contrast else "BuzzSleekDark"
    bg = tokens["background"]
    surface = tokens["background"] if high_contrast else tokens["surface"]
    elevated = tokens["surface"] if high_contrast else tokens["elevated_surface"]
    fg = tokens["text"]
    muted = tokens["text"] if high_contrast else tokens["text_muted"]
    accent = tokens["accent"]
    accent_fg = tokens["background"]

    return "\n".join(
        [
            "[General]",
            f"ColorScheme={name}",
            f"Name={name}",
            "shadeSortColumn=true",
            "",
            "[Colors:Window]",
            f"BackgroundNormal={_hex_to_rgb_tuple(bg)}",
            f"BackgroundAlternate={_hex_to_rgb_tuple(surface)}",
            f"ForegroundNormal={_hex_to_rgb_tuple(fg)}",
            f"ForegroundInactive={_hex_to_rgb_tuple(muted)}",
            f"ForegroundLink={_hex_to_rgb_tuple(accent)}",
            f"ForegroundPositive={_hex_to_rgb_tuple(tokens['success'])}",
            f"ForegroundNeutral={_hex_to_rgb_tuple(tokens['warning'])}",
            f"ForegroundNegative={_hex_to_rgb_tuple(tokens['error'])}",
            f"DecorationFocus={_hex_to_rgb_tuple(tokens['outline'])}",
            f"DecorationHover={_hex_to_rgb_tuple(tokens['accent_hover'])}",
            "",
            "[Colors:View]",
            f"BackgroundNormal={_hex_to_rgb_tuple(surface)}",
            f"BackgroundAlternate={_hex_to_rgb_tuple(elevated)}",
            f"ForegroundNormal={_hex_to_rgb_tuple(fg)}",
            f"ForegroundInactive={_hex_to_rgb_tuple(muted)}",
            "",
            "[Colors:Button]",
            f"BackgroundNormal={_hex_to_rgb_tuple(elevated)}",
            f"BackgroundAlternate={_hex_to_rgb_tuple(accent)}",
            f"ForegroundNormal={_hex_to_rgb_tuple(fg)}",
            f"DecorationFocus={_hex_to_rgb_tuple(tokens['outline'])}",
            f"DecorationHover={_hex_to_rgb_tuple(tokens['accent_hover'])}",
            "",
            "[Colors:Selection]",
            f"BackgroundNormal={_hex_to_rgb_tuple(accent)}",
            f"BackgroundAlternate={_hex_to_rgb_tuple(tokens['accent_hover'])}",
            # WCAG 2.2 AA rule: dark background text on amber accent (10.08:1)
            f"ForegroundNormal={_hex_to_rgb_tuple(accent_fg)}",
            f"ForegroundInactive={_hex_to_rgb_tuple(accent_fg)}",
            "",
            "[WM]",
            f"activeBackground={_hex_to_rgb_tuple(bg)}",
            f"activeForeground={_hex_to_rgb_tuple(fg)}",
            f"inactiveBackground={_hex_to_rgb_tuple(surface)}",
            f"inactiveForeground={_hex_to_rgb_tuple(muted)}",
            "",
        ]
    )


def generate_kwin_aura_rules(aura: dict[str, str]) -> str:
    """Generate KWin window rules for Security Aura borders by domain class."""
    entries = [
        ("1", "Buzz Domain: APP-LINUX", "app-linux-*", aura["app_linux"]),
        ("2", "Buzz Domain: APP-WINE (Offline)", "app-wine-offline-*", aura["app_wine_offline"]),
        ("3", "Buzz Domain: APP-WINE (Online)", "app-wine-online-*", aura["app_wine_online"]),
        ("4", "Buzz Domain: APP-ANDROID", "app-android-*", aura["app_android"]),
        ("5", "Buzz Domain: Burner Throwaway", "app-burner-*", aura["burner"]),
    ]
    lines = ["[General]", f"count={len(entries)}", ""]
    for idx, desc, wmclass, color in entries:
        lines.extend(
            [
                f"[{idx}]",
                f"Description={desc}",
                f"wmclass={wmclass}",
                "wmclassmatch=3",
                "noborder=false",
                f"decocolor={color}",
                "decocolorrule=2",
                "",
            ]
        )
    return "\n".join(lines)


def generate_grub_theme(tokens: dict[str, str]) -> str:
    """Generate GRUB2 theme.txt from tokens."""
    return "\n".join(
        [
            "# Generated from branding/tokens.json",
            'title-text: "Buzz OS Fortress"',
            f'desktop-color: "{tokens["background"]}"',
            f'title-color: "{tokens["text"]}"',
            "+ boot_menu {",
            '  left = 18%',
            '  top = 30%',
            '  width = 64%',
            '  height = 42%',
            f'  item_color = "{tokens["text_muted"]}"',
            f'  selected_item_color = "{tokens["accent"]}"',
            "  item_height = 36",
            "  item_spacing = 10",
            "}",
            "",
        ]
    )


def generate_sddm_theme_conf(tokens: dict[str, str]) -> str:
    """Generate SDDM theme.conf from tokens."""
    return "\n".join(
        [
            "[General]",
            f"BackgroundColor={tokens['background']}",
            f"SurfaceColor={tokens['surface']}",
            f"TextColor={tokens['text']}",
            f"MutedTextColor={tokens['text_muted']}",
            f"AccentColor={tokens['accent']}",
            f"AccentTextColor={tokens['background']}",
            f"OutlineColor={tokens['outline']}",
            "",
        ]
    )


def generate_plymouth_script(tokens: dict[str, str]) -> str:
    """Generate Plymouth boot splash color snippet from tokens."""
    bg_rgb = _hex_to_float_rgb(tokens["background"])
    accent_rgb = _hex_to_float_rgb(tokens["accent"])
    return "\n".join(
        [
            "// Generated from branding/tokens.json",
            f"Window.SetBackgroundTopColor({bg_rgb});",
            f"Window.SetBackgroundBottomColor({bg_rgb});",
            f"// Accent progress bar RGB: {accent_rgb}",
            "",
        ]
    )


def generate_calamares_qss(tokens: dict[str, str]) -> str:
    """Generate sleek borderless Calamares stylesheet.qss from Sleek Modern Dark tokens."""
    bg = tokens["background"]
    surface = tokens["surface"]
    elevated = tokens["elevated_surface"]
    text = tokens["text"]
    muted = tokens["text_muted"]
    accent = tokens["accent"]
    accent_hover = tokens["accent_hover"]
    return "\n".join(
        [
            "/* Generated from branding/tokens.json — Buzz OS Sleek Modern Dark */",
            f"QWidget {{ background-color: {bg}; color: {text}; font-size: 13px; }}",
            "QFrame { border: none; background-color: transparent; }",
            f"#mainApp {{ background-color: {bg}; }}",
            f"#sidebarApp {{ background-color: {surface}; border-right: 1px solid #2A2F3A; padding-top: 10px; }}",
            "#logoApp { padding: 14px 10px 8px 10px; background-color: transparent; }",
            f"#navigation {{ background-color: {surface}; border-top: 1px solid #2A2F3A; padding: 8px 14px; }}",
            "QLabel { background-color: transparent; }",
            (
                f"QGroupBox {{ background-color: {surface}; border: 1px solid #2E3440; "
                f"border-radius: 8px; margin-top: 14px; padding: 16px 12px 10px 12px; }}"
            ),
            f"QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {accent}; font-weight: bold; }}",
            (
                f"QPushButton {{ background-color: {elevated}; color: {text}; border: 1px solid #3A404D; "
                f"border-radius: 8px; padding: 7px 18px; font-weight: 600; min-height: 20px; }}"
            ),
            f"QPushButton:hover {{ background-color: #2F3542; border-color: {accent}; }}",
            (
                f"QPushButton:default {{ background-color: {accent}; color: {bg}; "
                f"border: none; font-weight: bold; }}"
            ),
            f"QPushButton:default:hover {{ background-color: {accent_hover}; }}",
            f"QPushButton:disabled {{ background-color: #1A1D23; color: #686E7A; border-color: #252932; }}",
            (
                f"QLineEdit, QComboBox, QSpinBox {{ background-color: {surface}; color: {text}; "
                f"border: 1px solid #353B46; border-radius: 6px; padding: 6px 10px; }}"
            ),
            f"QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {accent}; }}",
            "QComboBox::drop-down { border: none; width: 22px; }",
            (
                f"QAbstractItemView, QListView, QTreeView {{ background-color: {surface}; color: {text}; "
                f"border: 1px solid #2E3440; border-radius: 6px; outline: 0; "
                f"selection-background-color: {accent}; selection-color: {bg}; }}"
            ),
            (
                f"QProgressBar {{ background-color: {surface}; border: 1px solid #2E3440; "
                f"border-radius: 6px; text-align: center; color: {text}; height: 14px; }}"
            ),
            f"QProgressBar::chunk {{ background-color: {accent}; border-radius: 5px; }}",
            f"QCheckBox, QRadioButton {{ spacing: 8px; background-color: transparent; color: {text}; }}",
            f"QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; border: 2px solid #717782; background-color: {surface}; }}",
            "QCheckBox::indicator { border-radius: 4px; }",
            "QRadioButton::indicator { border-radius: 9px; }",
            f"QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background-color: {accent}; border-color: {accent}; }}",
            f"QScrollBar:vertical {{ background: {bg}; width: 8px; margin: 0; }}",
            "QScrollBar::handle:vertical { background: #3A404D; border-radius: 4px; min-height: 24px; }",
            f"QScrollBar::handle:vertical:hover {{ background: {muted}; }}",
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }",
            "",
        ]
    )


def generate_fortress_wallpaper_svg(tokens: dict[str, str]) -> str:
    """Generate a lightweight vector dark charcoal + amber Fortress wallpaper."""
    bg = tokens["background"]
    surface = tokens["surface"]
    elevated = tokens["elevated_surface"]
    accent = tokens["accent"]
    muted = tokens["text_muted"]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080" preserveAspectRatio="xMidYMid slice">
  <defs>
    <radialGradient id="glow" cx="50%" cy="46%" r="55%">
      <stop offset="0%" stop-color="{elevated}"/>
      <stop offset="55%" stop-color="{surface}"/>
      <stop offset="100%" stop-color="{bg}"/>
    </radialGradient>
    <pattern id="grid" width="60" height="60" patternUnits="userSpaceOnUse">
      <path d="M 60 0 L 0 0 0 60" fill="none" stroke="{elevated}" stroke-width="1" opacity="0.45"/>
    </pattern>
  </defs>
  <rect width="1920" height="1080" fill="url(#glow)"/>
  <rect width="1920" height="1080" fill="url(#grid)"/>
  <g transform="translate(960 490)" fill="none">
    <polygon points="0,-130 112,-65 112,65 0,130 -112,65 -112,-65" stroke="{accent}" stroke-width="4"/>
    <polygon points="0,-92 80,-46 80,46 0,92 -80,46 -80,-46" stroke="{muted}" stroke-width="2" opacity="0.7"/>
    <circle cx="0" cy="0" r="18" fill="{accent}"/>
  </g>
  <text x="960" y="680" text-anchor="middle" fill="{muted}" font-family="sans-serif" font-size="24" letter-spacing="8">BUZZ OS FORTRESS</text>
</svg>
"""


def generate_xdg_kdeglobals() -> str:
    """Generate system-wide Plasma Feather dark defaults (/etc/xdg/kdeglobals)."""
    return "\n".join(
        [
            "[General]",
            "ColorScheme=BuzzSleekDark",
            "Name=BuzzSleekDark",
            "widgetStyle=Breeze",
            "BrowserApplication=firefox.desktop",
            "",
            "[KDE]",
            "LookAndFeelPackage=org.kde.breezedark.desktop",
            "SingleClick=false",
            "",
            "[Icons]",
            "Theme=breeze-dark",
            "",
        ]
    )


def generate_xdg_kwinrc() -> str:
    """Generate KWin Feather defaults: basic compositing, blur/translucency off (Rev 4 Table 11)."""
    return "\n".join(
        [
            "[Compositing]",
            "Enabled=true",
            "OpenGLIsUnsafe=false",
            "",
            "[Plugins]",
            "blurEnabled=false",
            "contrastEnabled=false",
            "translucencyEnabled=false",
            "",
            "[KDE]",
            "AnimationDurationFactor=0.5",
            "",
        ]
    )


def generate_xdg_plasmarc() -> str:
    """Generate Plasma shell theme defaults (/etc/xdg/plasmarc)."""
    return "\n".join(
        [
            "[Theme]",
            "name=breeze-dark",
            "",
        ]
    )


def generate_all(tokens_path: Path, out_dir: Path) -> list[Path]:
    """Compile tokens.json into all Buzz OS theme and Feather XDG artifacts."""
    data = json.loads(tokens_path.read_text(encoding="utf-8"))
    tokens = data["tokens"]
    aura = data["domain_aura"]
    out_dir.mkdir(parents=True, exist_ok=True)

    outputs = {
        out_dir / "plasma" / "BuzzSleekDark.colors": generate_plasma_color_scheme(tokens, False),
        out_dir / "plasma" / "BuzzHighContrast.colors": generate_plasma_color_scheme(tokens, True),
        out_dir / "kwin" / "buzz-domain-aura.kwinrules": generate_kwin_aura_rules(aura),
        out_dir / "grub" / "theme.txt": generate_grub_theme(tokens),
        out_dir / "sddm" / "theme.conf": generate_sddm_theme_conf(tokens),
        out_dir / "plymouth" / "buzz-os.script": generate_plymouth_script(tokens),
        out_dir / "calamares" / "stylesheet.qss": generate_calamares_qss(tokens),
        out_dir / "wallpaper" / "buzz-fortress-dark.svg": generate_fortress_wallpaper_svg(tokens),
        out_dir / "xdg" / "kdeglobals": generate_xdg_kdeglobals(),
        out_dir / "xdg" / "kwinrc": generate_xdg_kwinrc(),
        out_dir / "xdg" / "plasmarc": generate_xdg_plasmarc(),
    }

    written: list[Path] = []
    for path, content in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    files = generate_all(base / "tokens.json", base / "generated")
    for f in files:
        print(f"Generated {f}")
