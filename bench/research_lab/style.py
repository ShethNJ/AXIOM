"""One visual system for every Research Lab static figure (orchestration/RESEARCH_LAB_BRIEF.md section 5).

Emphasis form, not a categorical palette: Axiom is the only hue (amber accent); comparison systems are neutral warm
greys told apart by marker shape and direct labels, never by hue. The oracle / reference policy is a dashed outline
with no fill. Status colours appear only where a mark means a state (outcome stacks), always with a legend label.

Palette validation (dataviz `scripts/validate_palette.js`, light mode, white surface) is recorded in FIGURES.md.
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

# --------------------------------------------------------------------------- colour tokens
AXIOM = "#d97706"          # --chart-accent (amber)
AXIOM_LIGHT = "#fcd9a8"    # amber wash for fills behind Axiom marks (~10-20 % visual weight)
GREY_1 = "#57534e"         # comparator, darkest
GREY_2 = "#78716c"         # comparator
GREY_3 = "#a8a29e"         # comparator, light (below 3:1 on white: always paired with a label / marker)
GREY_4 = "#d6d3d1"         # comparator, lightest / fills
WHISKER = "#44403c"        # CI whiskers
TEXT = "#1c1917"           # text-primary
TEXT_2 = "#57534e"         # text-secondary
GRID = "#e7e5e4"           # hairline grid, one step off the surface
AXIS = "#a8a29e"           # axis spines
SURFACE = "#ffffff"
ORACLE_EDGE = "#44403c"    # dashed outline, no fill

# Outcome (state) tokens, used only by outcome stacks: an ordinal stone ramp (best = darkest) so that the Axiom
# row can carry its best outcome in amber without a status hue competing with the accent.
OUTCOME = {
    "near_optimal": "#44403c",
    "feasible_suboptimal": "#a8a29e",
    "invalid": "#e7e5e4",
    "no_answer": "#ffffff",      # drawn with a 45-degree hatch in WHISKER
    "not_attempted": "#ffffff",  # drawn as a dashed outline, empty
}

# Comparators are distinguished by marker, in this fixed order (never cycled by rank).
MARKERS = ["o", "s", "D", "^", "v", "P", "X", "<", ">", "h", "p", "*"]
GREYS = [GREY_1, GREY_2, GREY_3]

SINGLE_COL = 3.5
DOUBLE_COL = 7.2


def font_family() -> str:
    names = {f.name for f in font_manager.fontManager.ttflist}
    return "Inter" if "Inter" in names else "DejaVu Sans"


def apply() -> None:
    """Global rcParams: one sans family, 8-9 pt, thin recessive chrome, text kept as text in SVG/PDF."""
    plt.rcdefaults()
    plt.rcParams.update({
        "font.family": font_family(),
        "font.size": 7.5,
        "axes.titlesize": 8.5,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.labelsize": 7.5,
        "axes.labelcolor": TEXT_2,
        "axes.edgecolor": AXIS,
        "axes.linewidth": 0.6,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": False,
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "grid.linestyle": "-",
        "xtick.color": TEXT_2,
        "ytick.color": TEXT_2,
        "xtick.labelsize": 7,
        "ytick.labelsize": 7,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 2.5,
        "ytick.major.size": 2.5,
        "legend.fontsize": 6.8,
        "legend.frameon": False,
        "lines.linewidth": 1.4,
        "lines.solid_capstyle": "round",
        "lines.solid_joinstyle": "round",
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "svg.fonttype": "none",       # SVG text stays text
        "svg.hashsalt": "research-lab",  # deterministic element ids
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "text.parse_math": False,   # "$" is money in every figure, never mathtext
        "hatch.linewidth": 0.5,
        "hatch.color": WHISKER,
    })


def grid_x(ax) -> None:
    ax.grid(True, axis="x", color=GRID, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)


def grid_y(ax) -> None:
    ax.grid(True, axis="y", color=GRID, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)


def wrap(text: str, width_in: float, pt: float, em: float = 0.53) -> str:
    """Wrap each paragraph to the printable width (average DejaVu Sans glyph ~0.56 em)."""
    import textwrap

    chars = max(20, int(width_in / (pt * em / 72.0)))
    return chr(10).join(textwrap.fill(par, chars) if par else "" for par in text.split(chr(10)))


def new_figure(width: float, height: float, title: str, subtitle: str, foot: str = "", legend_row: bool = False):
    """A figure with an inch-based header (finding title + subtitle, wrapped to the width), an optional legend row
    under it (`fig.legend_y` = its figure-fraction y) and an optional footer.
    Returns (fig, top, bottom): the figure-fraction band left for the panels."""
    fig = plt.figure(figsize=(width, height))
    usable = width - 0.2
    title = wrap(title, usable, 9.5, em=0.62)
    n_title = title.count(chr(10)) + 1
    fig.text(0.10 / width, 1 - 0.08 / height, title, ha="left", va="top", fontsize=9.5, fontweight="bold",
             color=TEXT, linespacing=1.2)
    y_in = 0.08 + 0.165 * n_title + 0.05
    if subtitle:
        subtitle = wrap(subtitle, usable, 6.9)
        fig.text(0.10 / width, 1 - y_in / height, subtitle, ha="left", va="top", fontsize=6.9, color=TEXT_2,
                 linespacing=1.4)
        y_in += 0.134 * (subtitle.count(chr(10)) + 1)
    if legend_row:
        fig.legend_y = 1 - (y_in + 0.06) / height
        y_in += 0.22
    top_in = y_in + 0.24
    bottom_in = 0.10
    if foot:
        foot = wrap(foot, usable, 6.2)
        fig.text(0.10 / width, 0.06 / height, foot, ha="left", va="bottom", fontsize=6.1, color=TEXT_2,
                 linespacing=1.35)
        bottom_in = 0.06 + 0.122 * (foot.count(chr(10)) + 1) + 0.12
    return fig, 1 - top_in / height, bottom_in / height


def legend_row(fig, handles, ncol=None, x: float = None) -> None:
    """Horizontal legend in the row reserved by new_figure(legend_row=True)."""
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.10 / fig.get_figwidth() if x is None else x,
               fig.legend_y), ncol=ncol or len(handles), fontsize=6.3, handletextpad=0.35, columnspacing=1.3,
               borderaxespad=0.0, frameon=False)


def split_badge(ax, label: str, x: float = 1.0, y: float = 1.02, ha: str = "right") -> None:
    """Visible split label on a panel (held-out / diagnostic (items exposed during development) / dev)."""
    ax.text(x, y, label, transform=ax.transAxes, ha=ha, va="bottom", fontsize=6.4, color=TEXT_2,
            bbox=dict(boxstyle="round,pad=0.25", fc="#f5f5f4", ec="none"))


def axiom_style(**kw) -> dict:
    return dict(color=AXIOM, markerfacecolor=AXIOM, markeredgecolor=SURFACE, markeredgewidth=0.8, **kw)


def comparator_style(i: int, **kw) -> dict:
    c = GREYS[i % len(GREYS)]
    return dict(color=c, marker=MARKERS[i % len(MARKERS)], markerfacecolor=c, markeredgecolor=SURFACE,
                markeredgewidth=0.6, **kw)


def oracle_style(**kw) -> dict:
    return dict(color=ORACLE_EDGE, markerfacecolor="none", markeredgecolor=ORACLE_EDGE, linestyle="--", **kw)


def point(ax, x, y, lo=None, hi=None, kind: str = "comp", i: int = 0, filled: bool = True, ms: float = 4.6,
          orient: str = "h", zorder: int = 3):
    """One estimate with an optional CI whisker. kind: 'axiom' (amber), 'comp' (grey, marker by index i),
    'oracle' (dashed outline, no fill). orient 'h': value on x, row on y; 'v': value on y."""
    if lo is not None and hi is not None:
        if orient == "h":
            ax.plot([lo, hi], [y, y], color=WHISKER, lw=0.8, zorder=zorder - 1, solid_capstyle="butt")
        else:
            ax.plot([x, x], [lo, hi], color=WHISKER, lw=0.8, zorder=zorder - 1, solid_capstyle="butt")
    if kind == "axiom":
        c, m = AXIOM, "o"
    elif kind == "oracle":
        c, m = ORACLE_EDGE, "o"
    else:
        c, m = GREYS[i % len(GREYS)], MARKERS[i % len(MARKERS)]
    if kind == "oracle":  # dashed outline, no fill
        return ax.scatter([x], [y], s=(ms * 1.15) ** 2, marker="o", facecolors="none", edgecolors=c,
                          linewidths=0.9, linestyles=(0, (1.6, 1.1)), zorder=zorder)
    if filled:
        return ax.plot([x], [y], marker=m, ms=ms, mfc=c, mec=SURFACE, mew=0.7, ls="none", zorder=zorder)[0]
    return ax.plot([x], [y], marker=m, ms=ms * 0.85, mfc=SURFACE, mec=c, mew=0.9, ls="none", zorder=zorder)[0]
