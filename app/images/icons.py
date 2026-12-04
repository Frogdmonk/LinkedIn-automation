"""A small, closed icon set drawn as stroked paths on a 24x24 grid (D-020).

The icons are authored here, never taken from the LLM. A spec can only name an icon from
`IconName`, so a "missing icon" is impossible at render time, and a test checks that every
name has a drawing.
"""

from app.schemas.image import IconName

GRID = 24
STROKE = 2

_PATHS: dict[IconName, str] = {
    IconName.DATABASE: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    IconName.SERVER: '<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>',
    IconName.AGENT: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V5M9 13h.01M15 13h.01M9 17h6"/><circle cx="12" cy="3.5" r="1.5"/>',
    IconName.DOCUMENT: '<path d="M6 2h9l5 5v15H6z"/><path d="M14 2v6h6M9 13h8M9 17h8"/>',
    IconName.SEARCH: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    IconName.GEAR: '<circle cx="12" cy="12" r="3.5"/><circle cx="12" cy="12" r="7.5"/><path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3M4.6 4.6l2.1 2.1M17.3 17.3l2.1 2.1M4.6 19.4l2.1-2.1M17.3 6.7l2.1-2.1"/>',
    IconName.CODE: '<path d="M8 6l-6 6 6 6M16 6l6 6-6 6M14 4l-4 16"/>',
    IconName.CLOUD: '<path d="M7 19h10a5 5 0 0 0 .8-9.9A6.5 6.5 0 0 0 5.3 10.5 4.3 4.3 0 0 0 7 19z"/>',
    IconName.LOCK: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    IconName.CHART: '<path d="M3 3v18h18"/><path d="M7 15v3M12 10v8M17 6v12"/>',
    IconName.LIGHTNING: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    IconName.CHECK: '<path d="M5 12.5l4.5 4.5L19 7"/>',
    IconName.CROSS: '<path d="M6 6l12 12M18 6L6 18"/>',
    IconName.LAYERS: '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    IconName.LINK: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2"/>',
    IconName.MESSAGE: '<path d="M4 4h16v12H9l-5 4z"/>',
    IconName.TARGET: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    IconName.CLOCK: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    IconName.NETWORK: '<circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="5" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M7.3 11l9.4-4.8M7.3 13l9.4 4.8"/>',
    IconName.WARNING: '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>',
    IconName.CHIP: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
}  # fmt: skip


def icon_markup(name: IconName, cx: float, cy: float, size: float, color: str) -> str:
    """The icon centred on (cx, cy), scaled to `size` pixels."""
    scale = size / GRID
    x, y = cx - size / 2, cy - size / 2
    return (
        f'<g transform="translate({x:.1f} {y:.1f}) scale({scale:.3f})" fill="none" '
        f'stroke="{color}" stroke-width="{STROKE}" stroke-linecap="round" '
        f'stroke-linejoin="round" data-icon="{name.value}">{_PATHS[name]}</g>'
    )
