"""Unified 2BRAIN × GRAF transactional email renderer.

Design principles (derived from https://2brain.pro/):
- Pure HTML/CSS table layout (`role="presentation"`) with inline styles — zero
  external images or SVGs so messages render identically when images are blocked.
- Complete, scannable plain-text twin for every email when HTML is disabled.
- Explicit `bgcolor` + inline `background-color` on EVERY cell so no client can
  half-invert one surface to dark while leaving nested cards bright white.
- Full `@media (prefers-color-scheme: dark)` stylesheet (plus `[data-ogsb]` /
  `[data-ogsc]` for Outlook.com) so Apple Mail, iOS Mail, Outlook, and
  Thunderbird render an intentional 2BRAIN dark plum theme instead of dark-on-dark
  text.
- Compact HTML output (well below the 12 KB billing notification ceiling).
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

BRAND_BG_OUTER = "#f4f1f8"
BRAND_CARD_BG = "#ffffff"
BRAND_CARD_BORDER = "#e3dceb"
BRAND_HEADER_BG = "#140d1c"
BRAND_ACID = "#cde568"
BRAND_PURPLE = "#6b25b5"
BRAND_PURPLE_DARK_MODE = "#7c3aed"
BRAND_LAVENDER = "#b68af3"
BRAND_INK = "#21162f"
BRAND_BODY = "#3b3048"
BRAND_MUTED = "#66586f"
BRAND_PANEL_BG = "#f8f5fb"
BRAND_PANEL_BORDER = "#e6dfec"
BRAND_FOOTER_BG = "#faf8fc"

DARK_OUTER = "#0e0914"
DARK_CARD = "#1a1224"
DARK_BORDER = "#352844"
DARK_PANEL = "#241933"
DARK_PANEL_BORDER = "#3c2f48"
DARK_FOOTER = "#150f1d"
DARK_INK = "#f8f5fa"
DARK_BODY = "#d9d1e3"
DARK_MUTED = "#aba0b9"
DARK_LINK = "#c9a8ff"

FONT_STACK = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
PLAIN_DIVIDER = "────────────────────────────"

_DARK_MODE_CSS = (
    ":root{color-scheme:light dark;supported-color-schemes:light dark;}"
    "@media (prefers-color-scheme:dark){"
    f"body,.em-outer{{background-color:{DARK_OUTER}!important;color:{DARK_INK}!important;}}"
    f".em-card{{background-color:{DARK_CARD}!important;border-color:{DARK_BORDER}!important;}}"
    f".em-body{{background-color:{DARK_CARD}!important;color:{DARK_INK}!important;}}"
    f".em-eyebrow{{color:{DARK_LINK}!important;}}"
    f".em-heading,.em-panel-title,.em-brand-ink{{color:{DARK_INK}!important;}}"
    f".em-text,.em-panel-quote,.em-footer-note{{color:{DARK_BODY}!important;}}"
    f".em-muted,.em-panel-row,.em-footer{{color:{DARK_MUTED}!important;}}"
    f".em-panel,.em-notice{{background-color:{DARK_PANEL}!important;border-color:{DARK_PANEL_BORDER}!important;border-left-color:#9b6bf2!important;color:{DARK_BODY}!important;}}"
    f".em-panel-quote{{border-top-color:{DARK_PANEL_BORDER}!important;}}"
    f".em-code{{background-color:{DARK_PANEL}!important;border-color:#4b3a5f!important;color:{DARK_INK}!important;}}"
    f".em-footer{{background-color:{DARK_FOOTER}!important;border-top-color:{DARK_PANEL_BORDER}!important;}}"
    f".em-btn-cell{{background-color:{BRAND_PURPLE_DARK_MODE}!important;}}"
    f".em-btn-link{{color:#ffffff!important;}}"
    f".em-link{{color:{DARK_LINK}!important;}}"
    f".em-footer-link{{color:{DARK_MUTED}!important;}}"
    "}"
    f"[data-ogsb] .em-outer{{background-color:{DARK_OUTER}!important;}}"
    f"[data-ogsb] .em-card,[data-ogsb] .em-body{{background-color:{DARK_CARD}!important;border-color:{DARK_BORDER}!important;}}"
    f"[data-ogsb] .em-panel,[data-ogsb] .em-notice,[data-ogsb] .em-code{{background-color:{DARK_PANEL}!important;border-color:{DARK_PANEL_BORDER}!important;}}"
    f"[data-ogsb] .em-footer{{background-color:{DARK_FOOTER}!important;border-top-color:{DARK_PANEL_BORDER}!important;}}"
    f"[data-ogsc] .em-heading,[data-ogsc] .em-panel-title,[data-ogsc] .em-brand-ink,[data-ogsc] .em-code{{color:{DARK_INK}!important;}}"
    f"[data-ogsc] .em-text,[data-ogsc] .em-panel-quote,[data-ogsc] .em-footer-note{{color:{DARK_BODY}!important;}}"
    f"[data-ogsc] .em-muted,[data-ogsc] .em-panel-row,[data-ogsc] .em-footer{{color:{DARK_MUTED}!important;}}"
    f"[data-ogsc] .em-eyebrow,[data-ogsc] .em-link{{color:{DARK_LINK}!important;}}"
)


def render_brand_email(
    *,
    heading: str,
    preheader: str = "",
    eyebrow: str | None = None,
    intro_html: Sequence[str] = (),
    blocks_html: Sequence[str] = (),
    cta_label: str | None = None,
    cta_url: str | None = None,
    secondary_label: str | None = None,
    secondary_url: str | None = None,
    footnote_html: str | None = None,
    footer_note: str | None = None,
    footer_link_label: str | None = None,
    footer_link_url: str | None = None,
    lang: str = "ru",
) -> str:
    """Render a compact, image-free, dark-mode-safe HTML email in 2BRAIN × GRAF style."""
    is_en = lang == "en"
    html_lang = "en" if is_en else "ru"
    fallback_link_copy = (
        "If the button doesn't open, use this link:"
        if is_en
        else "Если кнопка не открывается, перейдите по ссылке:"
    )
    brand_byline = (
        'GRAF &middot; a product by <a class="em-link" href="https://2brain.pro" '
        f'style="color:{BRAND_PURPLE};text-decoration:none;">2BRAIN</a>'
        if is_en
        else 'GRAF &middot; продукт <a class="em-link" href="https://2brain.pro" '
        f'style="color:{BRAND_PURPLE};text-decoration:none;">2BRAIN</a>'
    )
    brand_tagline = (
        "Bot-free meeting recording, transcription, and AI Notes"
        if is_en
        else "Запись, расшифровка и итоги встреч без ботов в звонке"
    )
    preview_text = escape(" ".join((preheader or heading).split())[:160])
    eyebrow_block = (
        f'<div class="em-eyebrow" style="margin:0 0 10px;font-size:11px;line-height:1.2;'
        f'font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:{BRAND_PURPLE};">'
        f"{escape(eyebrow)}</div>"
        if eyebrow
        else ""
    )
    intro_markup = "".join(
        f'<p class="em-text" style="margin:0 0 14px;font-size:15px;line-height:1.6;'
        f'color:{BRAND_BODY};">{chunk}</p>'
        for chunk in intro_html
    )
    blocks_markup = "".join(blocks_html)

    cta_markup = ""
    if cta_label and cta_url:
        safe_url = escape(cta_url, quote=True)
        safe_label = escape(cta_label)
        secondary_markup = ""
        if secondary_label and secondary_url:
            secondary_markup = (
                f'<tr><td style="padding:12px 0 0;font-size:14px;line-height:1.5;">'
                f'<a class="em-link" href="{escape(secondary_url, quote=True)}" '
                f'style="color:{BRAND_PURPLE};font-weight:600;text-decoration:underline;">'
                f"{escape(secondary_label)}</a></td></tr>"
            )
        cta_markup = (
            '<table role="presentation" cellspacing="0" cellpadding="0" border="0" '
            'style="margin:22px 0 18px;">'
            "<tr>"
            f'<td class="em-btn-cell" align="center" bgcolor="{BRAND_PURPLE}" '
            f'style="border-radius:8px;background-color:{BRAND_PURPLE};">'
            f'<a class="em-btn-link" href="{safe_url}" target="_blank" '
            f'style="display:inline-block;padding:13px 26px;font-family:{FONT_STACK};'
            'font-size:15px;line-height:1.2;font-weight:700;color:#ffffff;'
            f'text-decoration:none;border-radius:8px;">{safe_label}</a>'
            "</td>"
            "</tr>"
            f"{secondary_markup}"
            "</table>"
            f'<p class="em-muted" style="margin:0 0 16px;font-size:12px;line-height:1.5;'
            f'color:{BRAND_MUTED};">'
            f"{fallback_link_copy}<br>"
            f'<a class="em-link" href="{safe_url}" style="color:{BRAND_PURPLE};'
            f'text-decoration:underline;word-break:break-all;">{safe_url}</a></p>'
        )
    elif secondary_label and secondary_url:
        cta_markup = (
            f'<p style="margin:18px 0 16px;font-size:14px;line-height:1.5;">'
            f'<a class="em-link" href="{escape(secondary_url, quote=True)}" '
            f'style="color:{BRAND_PURPLE};font-weight:600;text-decoration:underline;">'
            f"{escape(secondary_label)}</a></p>"
        )

    footnote_markup = (
        f'<p class="em-muted" style="margin:16px 0 0;font-size:13px;line-height:1.55;'
        f'color:{BRAND_MUTED};">{footnote_html}</p>'
        if footnote_html
        else ""
    )

    footer_extra = ""
    if footer_note:
        normalized_note = footer_note.replace(
            "<a ", '<a class="em-link" '
        )
        footer_extra += (
            f'<div class="em-footer-note" style="margin:0 0 8px;font-size:12px;'
            f'line-height:1.5;color:{BRAND_BODY};">{normalized_note}</div>'
        )
    if footer_link_label and footer_link_url:
        footer_extra += (
            f'<div style="margin:0 0 14px;font-size:12px;line-height:1.5;">'
            f'<a class="em-footer-link" href="{escape(footer_link_url, quote=True)}" '
            f'style="color:{BRAND_MUTED};text-decoration:underline;">'
            f"{escape(footer_link_label)}</a></div>"
        )

    return (
        "<!doctype html>"
        f'<html lang="{html_lang}">'
        "<head>"
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        '<meta name="supported-color-schemes" content="light dark">'
        f"<title>{escape(heading)}</title>"
        f"<style>{_DARK_MODE_CSS}</style>"
        "</head>"
        f'<body class="em-outer" bgcolor="{BRAND_BG_OUTER}" style="margin:0;padding:0;'
        f'background-color:{BRAND_BG_OUTER};font-family:{FONT_STACK};'
        f'color:{BRAND_INK};-webkit-font-smoothing:antialiased;">'
        '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;opacity:0;'
        f'font-size:1px;line-height:1px;color:{BRAND_BG_OUTER};">{preview_text}'
        "&#847;&zwnj;&nbsp;&#847;&zwnj;&nbsp;&#847;&zwnj;&nbsp;</div>"
        f'<table class="em-outer" role="presentation" width="100%" cellspacing="0" '
        f'cellpadding="0" border="0" bgcolor="{BRAND_BG_OUTER}" '
        f'style="background-color:{BRAND_BG_OUTER};">'
        "<tr>"
        '<td align="center" style="padding:28px 14px;">'
        f'<table class="em-card" role="presentation" width="100%" cellspacing="0" '
        f'cellpadding="0" border="0" bgcolor="{BRAND_CARD_BG}" '
        f'style="max-width:580px;background-color:{BRAND_CARD_BG};'
        f'border:1px solid {BRAND_CARD_BORDER};border-radius:12px;'
        'border-collapse:separate;overflow:hidden;">'
        # Deep obsidian plum wordmark header + straight acid-lime 2brain.pro divider
        f'<tr><td bgcolor="{BRAND_HEADER_BG}" style="background-color:{BRAND_HEADER_BG};'
        'border-radius:11px 11px 0 0;padding:18px 28px;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">'
        "<tr>"
        f'<td align="left" style="font-family:{FONT_STACK};font-size:20px;line-height:1;'
        'font-weight:800;letter-spacing:0;color:#f8f5fa;">GRAF</td>'
        f'<td align="right" style="font-family:{FONT_STACK};font-size:11px;line-height:1;'
        f'font-weight:700;letter-spacing:0.08em;color:{BRAND_LAVENDER};">'
        f'<a href="https://2brain.pro" style="color:{BRAND_LAVENDER};text-decoration:none;">'
        f'2BRAIN<span style="color:{BRAND_ACID};">.PRO</span></a></td>'
        "</tr>"
        "</table>"
        "</td></tr>"
        f'<tr><td height="3" bgcolor="{BRAND_ACID}" style="height:3px;line-height:3px;'
        f'font-size:3px;background-color:{BRAND_ACID};">&nbsp;</td></tr>'
        # Body — explicit bgcolor + background-color so clients never half-invert
        f'<tr><td class="em-body" bgcolor="{BRAND_CARD_BG}" '
        f'style="background-color:{BRAND_CARD_BG};padding:28px 28px 24px;">'
        f"{eyebrow_block}"
        f'<h1 class="em-heading" style="margin:0 0 16px;font-size:22px;line-height:1.28;'
        f'font-weight:700;letter-spacing:-0.015em;color:{BRAND_INK};">{escape(heading)}</h1>'
        f"{intro_markup}"
        f"{blocks_markup}"
        f"{cta_markup}"
        f"{footnote_markup}"
        "</td></tr>"
        # Footer
        f'<tr><td class="em-footer" bgcolor="{BRAND_FOOTER_BG}" '
        f'style="background-color:{BRAND_FOOTER_BG};border-top:1px solid {BRAND_PANEL_BORDER};'
        'border-radius:0 0 11px 11px;padding:18px 28px;font-size:12px;line-height:1.5;'
        f'color:{BRAND_MUTED};">'
        f"{footer_extra}"
        f'<div class="em-brand-ink" style="font-weight:700;color:{BRAND_INK};">'
        f"{brand_byline}</div>"
        f"<div>{brand_tagline}</div>"
        "</td></tr>"
        "</table>"
        "</td></tr></table>"
        "</body></html>"
    )


def render_meta_card(
    *,
    title: str,
    rows: Sequence[str] = (),
    quote: str | None = None,
) -> str:
    """Render a soft plum-bordered summary/meeting detail card."""
    rows_html = "".join(
        f'<div class="em-panel-row" style="margin:4px 0 0;font-size:13px;line-height:1.5;'
        f'color:{BRAND_MUTED};">{escape(row)}</div>'
        for row in rows
        if row
    )
    quote_html = (
        f'<div class="em-panel-quote" style="margin:12px 0 0;padding:10px 0 0;'
        f'border-top:1px solid {BRAND_PANEL_BORDER};font-size:15px;line-height:1.58;'
        f'color:{BRAND_BODY};">{escape(quote)}</div>'
        if quote
        else ""
    )
    return (
        f'<div class="em-panel" style="margin:16px 0 18px;padding:16px 18px;'
        f'background-color:{BRAND_PANEL_BG};border:1px solid {BRAND_PANEL_BORDER};'
        f'border-left:3px solid {BRAND_PURPLE};border-radius:8px;">'
        f'<div class="em-panel-title" style="font-size:16px;line-height:1.38;'
        f'font-weight:700;color:{BRAND_INK};">{escape(title)}</div>'
        f"{rows_html}"
        f"{quote_html}"
        "</div>"
    )


def render_code_box(code: str) -> str:
    """Render a crisp, high-contrast one-time login code box."""
    return (
        '<div class="em-code" style="margin:18px 0 22px;padding:18px 24px;text-align:center;'
        f'background:#f0f0f2;border:1px solid {BRAND_CARD_BORDER};border-radius:8px;'
        f'font-size:30px;line-height:1;font-weight:700;letter-spacing:6px;color:{BRAND_INK};">'
        f"{escape(code)}</div>"
    )


def render_notice_box(title: str, body: str) -> str:
    """Render a compact subtle highlight card without bold borders."""
    return (
        f'<div class="em-notice" style="margin:16px 0;padding:14px 16px;'
        f'background-color:{BRAND_PANEL_BG};border:1px solid {BRAND_PANEL_BORDER};'
        f'border-radius:8px;font-size:14px;line-height:1.55;color:{BRAND_BODY};">'
        f'<strong class="em-panel-title" style="color:{BRAND_INK};">{escape(title)}</strong>'
        f"<br>{escape(body)}</div>"
    )


def render_plain_email(
    *,
    heading: str,
    lines: Sequence[str] = (),
    footer_lines: Sequence[str] = (),
    lang: str = "ru",
) -> str:
    """Build a crisp, scannable plain-text email twin for non-HTML clients."""
    is_en = lang == "en"
    brand_header = "GRAF — by 2BRAIN" if is_en else "GRAF — продукт 2BRAIN"
    brand_footer = (
        "GRAF · Bot-free meeting recording, transcription, and AI Notes (https://2brain.pro)"
        if is_en
        else "GRAF · Запись, расшифровка и итоги встреч без ботов в звонке (https://2brain.pro)"
    )
    parts = [brand_header, PLAIN_DIVIDER, heading, ""]
    parts.extend(lines)
    parts.extend(["", PLAIN_DIVIDER])
    if footer_lines:
        parts.extend(footer_lines)
    parts.append(brand_footer)
    return "\n".join(parts)
