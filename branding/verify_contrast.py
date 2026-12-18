#!/usr/bin/env python3
"""Verify WCAG 2.2 AA contrast ratios for Buzz OS design tokens."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def srgb_to_linear(channel: int) -> float:
    c = channel / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return (
        0.2126 * srgb_to_linear(r)
        + 0.7152 * srgb_to_linear(g)
        + 0.0722 * srgb_to_linear(b)
    )


def contrast_ratio(fg: str, bg: str) -> float:
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    bright, dark = max(l1, l2), min(l1, l2)
    return (bright + 0.05) / (dark + 0.05)


def verify_tokens(tokens_path: Path) -> bool:
    data = json.loads(tokens_path.read_text(encoding="utf-8"))
    t = data["tokens"]

    # Pairs required to pass WCAG 2.2 AA (4.5:1 text, 3.0:1 UI boundary/focus)
    required_pairs = [
        ("text", "background", 4.5),
        ("text", "surface", 4.5),
        ("text", "elevated_surface", 4.5),
        ("accent", "background", 4.5),
        ("accent", "surface", 4.5),
        ("accent", "elevated_surface", 4.5),
        ("accent_hover", "background", 4.5),
        ("accent_hover", "surface", 4.5),
        ("accent_hover", "elevated_surface", 4.5),
        ("background", "accent", 4.5),  # dark text on amber buttons
        ("text_muted", "background", 4.5),
        ("text_muted", "surface", 4.5),
        ("text_muted", "elevated_surface", 4.5),
        ("outline", "background", 3.0),
        ("outline", "surface", 3.0),
        ("outline", "elevated_surface", 3.0),
        ("success", "elevated_surface", 4.5),
        ("warning", "elevated_surface", 4.5),
        ("error", "elevated_surface", 4.5),
    ]

    all_ok = True
    for fg_name, bg_name, min_ratio in required_pairs:
        ratio = contrast_ratio(t[fg_name], t[bg_name])
        passed = ratio >= min_ratio
        status = "PASS" if passed else "FAIL"
        print(f"[{status}] {fg_name} on {bg_name}: {ratio:.2f}:1 (min {min_ratio:.1f}:1)")
        if not passed:
            all_ok = False

    # Guardrail check from Rev 3 §9.2 / Rev 5: light text on amber MUST fail
    # (< 4.5:1) and must remain forbidden. If the token palette ever changes so
    # this pair becomes legible, someone can accidentally use it.
    forbidden_ratio = contrast_ratio(t["text"], t["accent"])
    if forbidden_ratio >= 4.5:
        print(
            f"[FAIL] Forbidden pair text on accent = {forbidden_ratio:.2f}:1 "
            "(must remain < 4.5:1 so it can never be used)"
        )
        all_ok = False
    else:
        print(
            f"[INFO] Forbidden pair text on accent = {forbidden_ratio:.2f}:1 "
            "(must never be used)"
        )

    # Domain aura colors are non-text UI borders/badges: WCAG 2.2 AA requires
    # at least 3:1 against adjacent surfaces.
    for aura_name, aura_color in data.get("domain_aura", {}).items():
        for surface_name in ("background", "surface", "elevated_surface"):
            ratio = contrast_ratio(aura_color, t[surface_name])
            passed = ratio >= 3.0
            status = "PASS" if passed else "FAIL"
            print(
                f"[{status}] domain_aura.{aura_name} on {surface_name}: "
                f"{ratio:.2f}:1 (min 3.0:1)"
            )
            if not passed:
                all_ok = False
    return all_ok


if __name__ == "__main__":
    path = Path(__file__).with_name("tokens.json")
    sys.exit(0 if verify_tokens(path) else 1)
