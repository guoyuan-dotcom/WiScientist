"""The single source of Matplotlib typography for result figures.

Call apply_ieee_style(), then fig, ax = new_figure(width=3.45, aspect=0.75).
Width is in inches and height is width times aspect; use aspect=1 for a square.
Render scripts expose --figure-width and read results.json without simulation.
Each figure has
ONE axes/panel, no axes title or suptitle: the manuscript caption carries
the message. A two-panel comparison becomes two figures. Save vector PDF
at natural size with fig.savefig(path); do not use bbox_inches='tight' or
resize the asset in LaTeX. PNG companions are previews, not manuscript art.

Axis and tick labels are 8 pt; legends are 7 pt. LaTeX uses Times with amsmath/mathptmx. A real PDF-render
probe selects this mode; if unavailable, a warning explains the failure and
Computer Modern serif/mathtext is used instead (never DejaVu or Helvetica).
Axes are boxed, ticks inward, grid light/dotted, legend opaque/black-framed.
Place the legend inside the axes where no curve passes: look at the rendered
figure, find the empty region (usually the side where the curves are flat),
and put it there; when two columns fit better along the top or bottom, use
ncol=2. A legend is part of the figure's composition, chosen by looking, not
by a default. Call inside_legend(ax, loc=...) with an explicit location,
fontsize=7, frameon=True, framealpha=1, edgecolor='black',
handlelength=1.6, labelspacing=0.3, borderpad=0.4.
Use two columns only when one column would cover data; record that reason.
At most five series per panel and at most three words per legend label; both are enforced by inside_legend.
The four-color IEEE palette repeats with distinct open markers. Ordered
empirical samples are joined by straight segments, not smoothed curves.
Keep scheme styles consistent across figures. Do not invent/extrapolate
points, bridge missing observations, join categorical alternatives, or draw
error bars. Separately identify theoretical curves. A degenerate all-flat
figure is not a finding. Captions explain that connecting segments guide
the eye when needed.

Import from a sim script by putting the run root on sys.path. Provisioning
copies this module into run/vendor/ and protects it as a control artifact.
apply_ieee_style() returns the selected mode and any fallback reason for
the run record. It is safe to call repeatedly; the TeX probe is cached.
"""
from __future__ import annotations

from functools import lru_cache
from io import BytesIO
import math
import warnings

import matplotlib as mpl
from cycler import cycler

WIDTH, ASPECT = 3.45, .75
HEIGHT = WIDTH * ASPECT
PALETTE = ('#0072BD', '#D95319', '#77AC30', 'black')
PREAMBLE = r'\usepackage{amsmath}\usepackage{mathptmx}'


@lru_cache(maxsize=1)
def _tex_probe():
    """Exercise the PDF backend (including font embedding), not just latex -v."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_pdf import FigureCanvasPdf
    try:
        with mpl.rc_context({'text.usetex': True, 'font.family': 'serif',
                             'font.serif': ['Times'], 'font.size': 8,
                             'text.latex.preamble': PREAMBLE}):
            figure = Figure(figsize=(1, 1))
            FigureCanvasPdf(figure)
            figure.text(.05, .5, r'IEEE $x^2+\alpha=1$')
            figure.savefig(BytesIO(), format='pdf')
        return True, None
    except (RuntimeError, OSError, ValueError) as exc:
        return False, f'{type(exc).__name__}: {exc}'


def apply_ieee_style():
    """Install the shared style; return {'mode', 'fallback_reason'}."""
    usetex, reason = _tex_probe()
    if not usetex:
        warnings.warn('IEEE figure TeX unavailable; using Computer Modern mathtext. '
                      + str(reason), RuntimeWarning, stacklevel=2)
    # Twelve combinations repeat each palette color with a distinct marker.
    mpl.rcParams.update({
        'text.usetex': usetex, 'text.latex.preamble': PREAMBLE,
        'font.family': 'serif', 'font.serif': ['Times'] if usetex else ['cmr10'],
        'mathtext.fontset': 'cm', 'axes.formatter.use_mathtext': True,
        'axes.unicode_minus': False,
        'font.size': 8, 'axes.labelsize': 8, 'axes.titlesize': 8,
        'xtick.labelsize': 8, 'ytick.labelsize': 8, 'legend.fontsize': 7,
        'figure.titlesize': 8, 'figure.labelsize': 8,
        'figure.figsize': (WIDTH, HEIGHT), 'figure.autolayout': False,
        'figure.constrained_layout.use': False,
        'axes.spines.left': True, 'axes.spines.bottom': True,
        'axes.spines.top': True, 'axes.spines.right': True,
        'axes.linewidth': .6, 'axes.axisbelow': True, 'axes.grid': True,
        'axes.grid.which': 'major', 'grid.color': '.7', 'grid.alpha': .6,
        'grid.linestyle': ':', 'grid.linewidth': .5,
        'xtick.direction': 'in', 'ytick.direction': 'in',
        'xtick.top': True, 'ytick.right': True,
        'lines.linewidth': 1, 'lines.linestyle': '-', 'lines.marker': 'o',
        'lines.markersize': 3.5, 'lines.markerfacecolor': 'none',
        'axes.prop_cycle': cycler(color=list(PALETTE) * 3) +
                           cycler(marker=['o', 's', '^', 'D', 'v', 'p', 'h', '<', '>', '*', '8', 'd']),
        'legend.frameon': True, 'legend.framealpha': 1, 'legend.fancybox': False,
        'legend.facecolor': 'white', 'legend.edgecolor': 'black',
        'legend.handlelength': 1.6,
        'legend.labelspacing': .3, 'legend.borderpad': .4,
        'savefig.format': 'pdf', 'savefig.bbox': None, 'pdf.fonttype': 42,
        'pdf.use14corefonts': False, 'ps.useafm': False,
    })
    return {'mode': 'usetex' if usetex else 'mathtext-cm', 'fallback_reason': reason}


def new_figure(width=3.45, aspect=0.75):
    """Return one panel at its natural width (inches), height=width*aspect."""
    import matplotlib.pyplot as plt
    if not all(math.isfinite(v) and v > 0 for v in (width, aspect)):
        raise ValueError('figure width and aspect must be positive and finite')
    apply_ieee_style()
    figure, axes = plt.subplots(figsize=(width, width * aspect))
    figure.subplots_adjust(left=.19, right=.97, bottom=.19, top=.96)
    return figure, axes


def inside_legend(ax, loc, *, anchor=None, ncol=1, two_column_reason=None):
    """Place a manually inspected legend inside the axes at explicit ``loc``."""
    handles, labels = ax.get_legend_handles_labels()
    if len(labels) > 5:
        raise ValueError(f'{len(labels)} legend entries: a panel draws at most five series '
                         '(proposed, up to three baselines, one bound); report the rest in a table')
    if any(len(label.split()) > 3 for label in labels):
        raise ValueError('legend labels are at most three words; teach the full scheme name in the text')
    if not isinstance(loc, str) or not loc.strip() or loc == 'best':
        raise ValueError('inside_legend requires an explicit non-best location')
    if anchor is not None and (len(anchor) != 2 or not all(0 <= value <= 1 for value in anchor)):
        raise ValueError('legend anchor must lie inside the axes')
    if ncol not in (1, 2) or (ncol == 2 and not two_column_reason):
        raise ValueError('two columns require a recorded one-column data-overlap reason')
    kwargs = {'loc': loc, 'fontsize': 7, 'frameon': True, 'framealpha': 1,
              'edgecolor': 'black', 'handlelength': 1.6, 'labelspacing': .3,
              'borderpad': .4, 'ncol': ncol}
    if anchor is not None:
        kwargs['bbox_to_anchor'] = anchor
    return ax.legend(**kwargs)


def plot_common_cohort(ax, points, schemes, metric, *, geometry_key="seed",
                       labels=None, styles=None):
    """Plot per-geometry comparisons on one intersection at each x.

    points: [{value: x, rows: [{seed: id, schemes: {name: {status: "ok",
    ...}}}], paired_differences: [{left: name, right: name, mean: delta}]}].
    metric is a field name or callable(record, point), e.g. to select an
    existing detection-array element. Do not pass independently averaged
    summaries. Missing returns remove that geometry from EVERY scheme.
    An empty intersection produces NaN for every line, breaking segments.
    Optional frozen paired-difference records reject contradictory orderings.
    Returns a JSON-safe research record containing the actual plotted values.
    """
    schemes = tuple(schemes)
    if len(schemes) < 2 or len(set(schemes)) != len(schemes):
        raise ValueError("comparison needs distinct schemes")
    points = list(points)
    labels, styles = labels or {}, styles or {}
    records = []
    for point in points:
        rows = point["rows"]
        ids, common = set(), []
        returned = {name: [] for name in schemes}
        samples = {name: [] for name in schemes}
        for row in rows:
            identity = row[geometry_key]
            if identity in ids:
                raise ValueError("duplicate geometry identifier")
            ids.add(identity)
            values = {}
            for name in schemes:
                record = row["schemes"].get(name, {})
                if record.get("status") != "ok":
                    continue
                returned[name].append(identity)
                value = metric(record, point) if callable(metric) else record[metric]
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError("returned geometry has a nonfinite metric")
                values[name] = value
            if len(values) == len(schemes):
                common.append(identity)
                for name in schemes:
                    samples[name].append(values[name])
        means = {name: math.fsum(samples[name]) / len(common) if common else None
                 for name in schemes}
        if common:
            for pair in point.get("paired_differences", []):
                left, right = pair["left"], pair["right"]
                if left not in means or right not in means:
                    continue
                actual, expected = means[left] - means[right], float(pair["mean"])
                if not math.isfinite(expected):
                    raise ValueError("nonfinite paired difference")
                tol = 1e-10
                if ((abs(expected) <= tol and abs(actual) > tol)
                        or (expected > tol and actual < -tol)
                        or (expected < -tol and actual > tol)):
                    raise ValueError("plotted ordering contradicts frozen paired difference")
        records.append({"x": point["value"], "common_ids": common,
                        "returned_ids": returned, "means": means})
    for name in schemes:
        ax.plot([r["x"] for r in records],
                [r["means"][name] if r["means"][name] is not None else math.nan
                 for r in records],
                label=labels.get(name, name), **styles.get(name, {}))
    return records


def plot_analysis_validation(ax, x, analytical, monte_carlo, *,
                             monte_carlo_x=None, asymptote=None,
                             label="Analysis", color=None, marker="o"):
    """Draw existing analytical values as lines and Monte Carlo as markers.

    Call apply_ieee_style() and new_figure() first. This function performs no
    simulation, fitting, smoothing or extrapolation. Monte Carlo may use a
    separate, coarser grid. Optional asymptotes use the analytical grid and
    dashed lines. Use inside_legend with an explicit inspected location, then
    save the figure as vector PDF at natural size. Returned artists support
    captions/legends and deterministic tests. No title or error bars are added.
    """
    import numpy as np

    def values(sequence, name):
        result = np.asarray(sequence, dtype=float)
        if result.ndim != 1 or not len(result) or not np.isfinite(result).all():
            raise ValueError(name + " must be a non-empty finite one-dimensional array")
        return result

    x = values(x, "x")
    analytical = values(analytical, "analytical")
    monte_carlo = values(monte_carlo, "monte_carlo")
    mc_x = x if monte_carlo_x is None else values(monte_carlo_x, "monte_carlo_x")
    if len(x) != len(analytical) or len(mc_x) != len(monte_carlo):
        raise ValueError("Each curve must match its grid length")
    if (np.diff(x) <= 0).any() or (np.diff(mc_x) <= 0).any():
        raise ValueError("Grids must be strictly increasing")
    asymptotic = None if asymptote is None else values(asymptote, "asymptote")
    if asymptotic is not None and len(asymptotic) != len(x):
        raise ValueError("Asymptote must match the analytical grid length")
    color = color or PALETTE[0]
    artists = {
        "analytical": ax.plot(x, analytical, color=color, linestyle="-",
                              marker="", label=label)[0],
        "monte_carlo": ax.plot(mc_x, monte_carlo, color=color, linestyle="None",
                               marker=marker, markerfacecolor="none",
                               label=label + " (Monte Carlo)")[0],
    }
    if asymptotic is not None:
        artists["asymptote"] = ax.plot(x, asymptotic, color=color,
                                      linestyle="--", marker="",
                                      label=label + " (asymptote)")[0]
    return artists
