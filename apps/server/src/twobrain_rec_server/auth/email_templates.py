"""Unified 2BRAIN × GRAF transactional email renderer.

Design principles (derived from https://2brain.pro/):
- Pure HTML/CSS table layout (`role="presentation"`) with inline styles — zero
  external images or SVGs so messages render identically when images are blocked.
- Complete, scannable plain-text twin for every email when HTML is disabled.
- Signature 2BRAIN palette: deep plum obsidian header (#140d1c), acid-lime top
  stripe (#cde568), royal purple accent/CTA (#6b25b5), calm light card (#ffffff)
  on soft neutral backdrop (#f4f1f8), dark plum ink (#21162f).
- Bulletproof CTA buttons plus explicit fallback URLs for stripped clients.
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
BRAND_LAVENDER = "#b68af3"
BRAND_INK = "#21162f"
BRAND_BODY = "#3b3048"
BRAND_MUTED = "#66586f"
BRAND_PANEL_BG = "#f8f5fb"
BRAND_PANEL_BORDER = "#e6dfec"
BRAND_FOOTER_BG = "#faf8fc"

FONT_STACK = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
PLAIN_DIVIDER = "────────────────────────────"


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
) -> str:
    """Render a compact, image-free, table-based HTML email in 2BRAIN × GRAF style."""
    preview_text = escape(" ".join((preheader or heading).split())[:160])
    eyebrow_block = (
        f'<div style="margin:0 0 10px;font-size:11px;line-height:1.2;font-weight:700;'
        f'letter-spacing:0.08em;text-transform:uppercase;color:{BRAND_PURPLE};">'
        f"{escape(eyebrow)}</div>"
        if eyebrow
        else ""
    )
    intro_markup = "".join(
        f'<p style="margin:0 0 14px;font-size:15px;line-height:1.6;color:{BRAND_BODY};">{chunk}</p>'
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
                f'<a href="{escape(secondary_url, quote=True)}" '
                f'style="color:{BRAND_PURPLE};font-weight:600;text-decoration:underline;">'
                f"{escape(secondary_label)}</a></td></tr>"
            )
        cta_markup = (
            '<table role="presentation" cellspacing="0" cellpadding="0" border="0" '
            'style="margin:22px 0 18px;">'
            "<tr>"
            f'<td align="center" bgcolor="{BRAND_PURPLE}" style="border-radius:8px;background-color:{BRAND_PURPLE};">'
            f'<a href="{safe_url}" target="_blank" style="display:inline-block;padding:13px 26px;'
            f'font-family:{FONT_STACK};font-size:15px;line-height:1.2;font-weight:700;'
            f'color:#ffffff;text-decoration:none;border-radius:8px;">{safe_label}</a>'
            "</td>"
            "</tr>"
            f"{secondary_markup}"
            "</table>"
            f'<p style="margin:0 0 16px;font-size:12px;line-height:1.5;color:{BRAND_MUTED};">'
            f'Если кнопка не открывается, перейдите по ссылке:<br>'
            f'<a href="{safe_url}" style="color:{BRAND_PURPLE};text-decoration:underline;word-break:break-all;">{safe_url}</a></p>'
        )
    elif secondary_label and secondary_url:
        cta_markup = (
            f'<p style="margin:18px 0 16px;font-size:14px;line-height:1.5;">'
            f'<a href="{escape(secondary_url, quote=True)}" '
            f'style="color:{BRAND_PURPLE};font-weight:600;text-decoration:underline;">'
            f"{escape(secondary_label)}</a></p>"
        )

    footnote_markup = (
        f'<p style="margin:16px 0 0;font-size:13px;line-height:1.55;color:{BRAND_MUTED};">'
        f"{footnote_html}</p>"
        if footnote_html
        else ""
    )

    footer_extra = ""
    if footer_note:
        footer_extra += (
            f'<div style="margin:0 0 8px;font-size:12px;line-height:1.5;color:{BRAND_BODY};">'
            f"{footer_note}</div>"
        )
    if footer_link_label and footer_link_url:
        footer_extra += (
            f'<div style="margin:0 0 14px;font-size:12px;line-height:1.5;">'
            f'<a href="{escape(footer_link_url, quote=True)}" '
            f'style="color:{BRAND_MUTED};text-decoration:underline;">{escape(footer_link_label)}</a></div>'
        )

    return (
        "<!doctype html>"
        '<html lang="ru">'
        "<head>"
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        '<meta name="supported-color-schemes" content="light dark">'
        f"<title>{escape(heading)}</title>"
        "</head>"
        f'<body style="margin:0;padding:0;background-color:{BRAND_BG_OUTER};'
        f'font-family:{FONT_STACK};color:{BRAND_INK};-webkit-font-smoothing:antialiased;">'
        '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;opacity:0;'
        f'font-size:1px;line-height:1px;color:{BRAND_BG_OUTER};">{preview_text}'
        "&#847;&zwnj;&nbsp;&#847;&zwnj;&nbsp;&#847;&zwnj;&nbsp;</div>"
        f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
        f'bgcolor="{BRAND_BG_OUTER}" style="background-color:{BRAND_BG_OUTER};">'
        "<tr>"
        '<td align="center" style="padding:28px 14px;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
        f'style="max-width:580px;background-color:{BRAND_CARD_BG};border:1px solid {BRAND_CARD_BORDER};'
        'border-radius:12px;border-collapse:separate;overflow:hidden;">'
        # Deep obsidian plum wordmark header + straight acid-lime 2brain.pro divider (no corner clipping)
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
        # Body
        '<tr><td style="padding:28px 28px 24px;">'
        f"{eyebrow_block}"
        f'<h1 style="margin:0 0 16px;font-size:22px;line-height:1.28;font-weight:700;'
        f'letter-spacing:-0.015em;color:{BRAND_INK};">{escape(heading)}</h1>'
        f"{intro_markup}"
        f"{blocks_markup}"
        f"{cta_markup}"
        f"{footnote_markup}"
        "</td></tr>"
        # Footer
        f'<tr><td bgcolor="{BRAND_FOOTER_BG}" style="background-color:{BRAND_FOOTER_BG};'
        f'border-top:1px solid {BRAND_PANEL_BORDER};padding:18px 28px;'
        f'font-size:12px;line-height:1.5;color:{BRAND_MUTED};">'
        f"{footer_extra}"
        f'<div style="font-weight:700;color:{BRAND_INK};">GRAF &middot; продукт '
        f'<a href="https://2brain.pro" style="color:{BRAND_PURPLE};text-decoration:none;">2BRAIN</a></div>'
        "<div>Запись, расшифровка и итоги встреч без ботов в звонке</div>"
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
        f'<div style="margin:4px 0 0;font-size:13px;line-height:1.5;color:{BRAND_MUTED};">'
        f"{escape(row)}</div>"
        for row in rows
        if row
    )
    quote_html = (
        f'<div style="margin:12px 0 0;padding:10px 0 0;border-top:1px solid {BRAND_PANEL_BORDER};'
        f'font-size:15px;line-height:1.58;color:{BRAND_BODY};">{escape(quote)}</div>'
        if quote
        else ""
    )
    return (
        f'<div style="margin:16px 0 18px;padding:16px 18px;background-color:{BRAND_PANEL_BG};'
        f'border:1px solid {BRAND_PANEL_BORDER};border-left:3px solid {BRAND_PURPLE};'
        'border-radius:8px;">'
        f'<div style="font-size:16px;line-height:1.38;font-weight:700;color:{BRAND_INK};">'
        f"{escape(title)}</div>"
        f"{rows_html}"
        f"{quote_html}"
        "</div>"
    )


def render_code_box(code: str) -> str:
    """Render a crisp, high-contrast one-time login code box."""
    return (
        '<div style="margin:18px 0 22px;padding:18px 24px;text-align:center;'
        f'background:#f0f0f2;border:1px solid {BRAND_CARD_BORDER};border-radius:8px;'
        f'font-size:30px;line-height:1;font-weight:700;letter-spacing:6px;color:{BRAND_INK};">'
        f"{escape(code)}</div>"
    )


def render_notice_box(title: str, body: str) -> str:
    """Render a compact subtle highlight card without bold borders."""
    return (
        f'<div style="margin:16px 0;padding:14px 16px;background-color:{BRAND_PANEL_BG};'
        f'border:1px solid {BRAND_PANEL_BORDER};border-radius:8px;'
        f'font-size:14px;line-height:1.55;color:{BRAND_BODY};">'
        f'<strong style="color:{BRAND_INK};">{escape(title)}</strong><br>{escape(body)}</div>'
    )


def render_plain_email(
    *,
    heading: str,
    lines: Sequence[str] = (),
    footer_lines: Sequence[str] = (),
) -> str:
    """Build a crisp, scannable plain-text email twin for non-HTML clients."""
    parts = ["GRAF — продукт 2BRAIN", PLAIN_DIVIDER, heading, ""]
    parts.extend(lines)
    parts.extend(["", PLAIN_DIVIDER])
    if footer_lines:
        parts.extend(footer_lines)
    parts.append("GRAF · Запись, расшифровка и итоги встреч без ботов в звонке (https://2brain.pro)")
    return "\n".join(parts)
