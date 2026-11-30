"""Plot encoder size/time comparisons on one shared set of successful samples."""
import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import sqlite3
from statistics import quantiles


@dataclass(frozen=True)
class Point:
    encoder: str
    preset: str
    seconds: float
    megabytes: float
    mpx_per_second: float | None = None
    p10: float | None = None
    p90: float | None = None


@dataclass(frozen=True)
class Comparison:
    points: list[Point]
    images: int
    cpu: str
    platform: str


def parse_selectors(values):
    selected = {}
    for value in values:
        encoder, separator, presets = value.partition(':')
        names = presets.split(',') if separator else None
        if not encoder or (names is not None and any(not name for name in names)):
            raise ValueError(f'invalid encoder selector: {value!r}; use encoder or encoder:preset,preset')
        if encoder not in selected:
            selected[encoder] = set(names) if names is not None else None
        elif names is None:
            selected[encoder] = None
        elif selected[encoder] is not None:
            selected[encoder].update(names)
    return selected


def load_comparison(database, selectors, speed=False):
    selected = parse_selectors(selectors)
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        db.execute('BEGIN')
        if not selected:
            selected = dict.fromkeys(row[0] for row in db.execute(
                "SELECT DISTINCT encoder FROM benchmark_series WHERE preset NOT LIKE 'retired-%' ORDER BY encoder"))
        placeholders = ','.join('?' for _ in selected)
        rows = db.execute(f'''SELECT id,corpus,os,arch,cpu,encoder,preset FROM benchmark_series
            WHERE encoder IN ({placeholders}) ORDER BY encoder,preset''', tuple(selected)).fetchall()
        series = []
        for encoder, presets in selected.items():
            available = [row for row in rows if row[5] == encoder]
            if not available:
                raise ValueError(f'no series for encoder {encoder!r} in {database}')
            if presets is not None:
                missing = presets - {row[6] for row in available}
                if missing:
                    raise ValueError(f'unknown presets for {encoder}: {", ".join(sorted(missing))}')
            if presets is None:
                series.extend(row for row in available if not row[6].startswith('retired-'))
            else:
                series.extend(row for row in available if row[6] in presets)
        if not series:
            raise ValueError('no active presets selected')
        environments = {tuple(row[1:5]) for row in series}
        if len(environments) != 1:
            raise ValueError('selected series span different corpora, platforms or CPUs; use one environment')
        _, operating_system, architecture, cpu = environments.pop()
        ids = [row[0] for row in series]
        placeholders = ','.join('?' for _ in ids)
        shared_sql = f'''WITH shared AS (
                SELECT path FROM measurements
                WHERE series_id IN ({placeholders}) AND status='ok' AND encode_ns>0 AND png_bytes>0
                GROUP BY path HAVING count(*)=?
            )'''
        parameters = (*ids, len(ids), *ids)
        totals = db.execute(shared_sql + f'''
            SELECT series_id,count(*),sum(encode_ns),sum(png_bytes)
            FROM measurements JOIN shared USING(path)
            WHERE series_id IN ({placeholders}) GROUP BY series_id''', parameters).fetchall()
        speeds = {}
        if speed and totals:
            samples = {series_id: [] for series_id in ids}
            for series_id, pixels, ns in db.execute(shared_sql + f'''
                    SELECT m.series_id,i.width*i.height,m.encode_ns
                    FROM measurements m JOIN shared ON shared.path=m.path
                    JOIN benchmark_series s ON s.id=m.series_id
                    JOIN images i ON i.corpus=s.corpus AND i.path=m.path
                    WHERE m.series_id IN ({placeholders})''', parameters):
                samples[series_id].append((pixels, ns))
            for series_id, count, ns, _ in totals:
                values = samples[series_id]
                if len(values) != count or any(pixels is None or pixels <= 0 for pixels, _ in values):
                    raise ValueError('speed mode requires image dimensions for every shared sample')
                rates = [pixels * 1000 / elapsed for pixels, elapsed in values]
                percentiles = quantiles(rates, n=10, method='inclusive') if count > 1 else rates * 9
                speeds[series_id] = (sum(pixels for pixels, _ in values) * 1000 / ns,
                                    percentiles[0], percentiles[-1])
    if not totals:
        raise ValueError('selected presets have no shared successful samples')
    counts = {row[1] for row in totals}
    if len(totals) != len(series) or len(counts) != 1:
        raise ValueError('selected presets do not have one common sample set')
    aggregate = {row[0]: row[2:] for row in totals}
    points = [Point(row[5], row[6], aggregate[row[0]][0] / 1e9, aggregate[row[0]][1] / 1e6,
                    *speeds.get(row[0], (None, None, None)))
              for row in series]
    return Comparison(points, counts.pop(), cpu, f'{operating_system}/{architecture}')


def size_limits(sizes):
    low, high = min(sizes), max(sizes)
    padding = (high - low if high > low else high) * .08
    upper = high + padding
    lower = 0 if low <= upper / 2 else max(0, low - padding)
    return lower, upper


def place_labels(fig, ax, groups, colors, speed=False):
    from matplotlib.path import Path as PlotPath
    from matplotlib.transforms import Bbox

    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    bounds = ax.bbox
    xvalue = lambda point: point.mpx_per_second if speed else point.seconds
    vertices = {encoder: ax.transData.transform([(xvalue(p), p.megabytes) for p in points])
                for encoder, points in groups.items()}
    curves = [] if speed else [PlotPath(points) for points in vertices.values() if len(points) > 1]
    occupied = [Bbox.from_bounds(x - 6, y - 6, 12, 12) for points in vertices.values() for x, y in points]

    def available(box):
        return (bounds.contains(*box.min) and bounds.contains(*box.max)
                and not any(box.overlaps(other) for other in occupied)
                and not any(curve.intersects_bbox(box, filled=False) for curve in curves))

    def curve_distance(box, points):
        if len(points) > 1 and PlotPath(points).intersects_bbox(box, filled=False):
            return 0
        distance = min(math.hypot(max(box.x0 - x, 0, x - box.x1),
                                  max(box.y0 - y, 0, y - box.y1)) for x, y in points)
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            if length:
                for x, y in ((box.x0, box.y0), (box.x0, box.y1),
                             (box.x1, box.y0), (box.x1, box.y1)):
                    fraction = min(1, max(0, ((x - ax) * dx + (y - ay) * dy) / length))
                    distance = min(distance, math.hypot(x - ax - fraction * dx, y - ay - fraction * dy))
        return distance

    names = {'lastpng': 'LastPNG', 'imagezero': 'ImageZero', 'oxipng': 'OxiPNG', 'zopflipng': 'ZopfliPNG'}
    for encoder in sorted(groups, key=lambda name: len(groups[name])):
        artist = ax.text(0, 0, names.get(encoder, encoder), fontsize=15, weight='bold',
                         color=colors[encoder], ha='center', va='center')
        extent = artist.get_window_extent(renderer)
        points = vertices[encoder]
        center = (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
        anchors = [(0, points[0]), (0, points[-1])]
        anchors.extend((1, point) for point in points[1:-1])
        anchors.extend((1, (a + b) / 2) for a, b in zip(points, points[1:]))
        candidates = []
        for priority, (x, y) in anchors:
            anchor = Bbox.from_bounds(x, y, 0, 0)
            anchor_crowding = sum(max(0, 100 - curve_distance(anchor, line)) ** 2
                                  for name, line in vertices.items() if name != encoder)
            for gap in (12, 22, 36, 54, 76):
                for angle in (90, -90, 0, 180, 45, -45, 135, -135):
                    radians = math.radians(angle)
                    cx = x + (extent.width / 2 + gap) * math.cos(radians)
                    cy = y + (extent.height / 2 + gap) * math.sin(radians)
                    cx = min(bounds.x1 - extent.width / 2 - 4,
                             max(bounds.x0 + extent.width / 2 + 4, cx))
                    cy = min(bounds.y1 - extent.height / 2 - 4,
                             max(bounds.y0 + extent.height / 2 + 4, cy))
                    box = Bbox.from_bounds(cx - extent.width / 2, cy - extent.height / 2,
                                           extent.width, extent.height)
                    own_distance = curve_distance(box, points)
                    foreign_distance = min((curve_distance(box, line) for name, line in vertices.items()
                                            if name != encoder), default=math.inf)
                    score = (4 * anchor_crowding + own_distance ** 2
                             + 4 * max(0, 45 - foreign_distance) ** 2
                             + 8 * max(0, own_distance + 15 - foreign_distance) ** 2)
                    candidates.append((priority, score, cx, cy))
        # A dense group can leave more readable space away from its curve.
        candidates.extend((2, (x - center[0]) ** 2 + (y - center[1]) ** 2, x, y)
                          for x in [bounds.x0 + bounds.width * i / 30 for i in range(1, 30)]
                          for y in [bounds.y0 + bounds.height * i / 20 for i in range(1, 20)])
        for _, _, x, y in sorted(candidates):
            artist.set_position(ax.transData.inverted().transform((x, y)))
            box = artist.get_window_extent(renderer).padded(3)
            if available(box):
                occupied.append(box)
                break
        else:
            raise ValueError(f'cannot place the {encoder} title without overlap; select fewer presets')

    for encoder, points in groups.items():
        for index, point in enumerate(points):
            label = ax.annotate(point.preset, (xvalue(point), point.megabytes), xytext=(0, 0),
                                textcoords='offset points', ha='center', va='center',
                                fontsize=11, color=colors[encoder],
                                bbox=dict(boxstyle='round,pad=.04', fc='white', ec='none', alpha=.94))
            best = None
            for radius in (12, 17, 23, 31, 42, 55, 72):
                for angle in (90, -90, 45, -45, 135, -135, 0, 180, *range(-180, 180, 15)):
                    radians = math.radians(angle)
                    offset = (radius * math.cos(radians), radius * math.sin(radians))
                    label.set_position(offset)
                    box = label.get_window_extent(renderer).padded(2)
                    center = ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
                    distances = [sum((a - b) ** 2 for a, b in zip(center, position))
                                 for position in vertices[encoder]]
                    overlap = sum(intersection.width * intersection.height for other in occupied
                                  if (intersection := Bbox.intersection(box, other)) is not None)
                    outside = not (bounds.contains(*box.min) and bounds.contains(*box.max))
                    score = (outside, distances[index] > min(distances) + 1e-6, overlap, radius)
                    if best is None or score < best[0]:
                        best = (score, offset, box)
                    if distances[index] <= min(distances) + 1e-6 and available(box):
                        occupied.append(box)
                        break
                else:
                    continue
                break
            else:
                label.set_position(best[1])
                occupied.append(best[2])


def render(comparison, output, database_name, speed=False, linear=False):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    from matplotlib.colors import to_hex
    from matplotlib.ticker import FuncFormatter, LogLocator

    plt.rcParams.update({
        'svg.fonttype': 'none', 'svg.hashsalt': 'encoder-comparison', 'font.size': 11,
        'axes.edgecolor': '#a6b2bd', 'xtick.color': '#445260', 'ytick.color': '#445260',
        'axes.labelcolor': '#334655',
    })
    fig, ax = plt.subplots(figsize=(14.6, 8))
    fig.subplots_adjust(left=.085, right=.977, bottom=.14, top=.865)
    png_encoders = {'lastpng', 'png-zlib', 'png-ng', 'rust-png', 'oxipng', 'zopflipng'}
    prefix = 'PNG' if all(p.encoder in png_encoders for p in comparison.points) else 'Shared samples:'
    title = f'{prefix} size and encoding {"speed" if speed else "time"}'
    fig.text(.085, .94, title, fontsize=24,
             weight='bold', color='#172b3b')
    fig.text(.085, .897, f'{comparison.cpu}   ·   {comparison.platform}   ·   '
             f'{comparison.images:,} shared images   ·   {len(comparison.points)} presets',
             fontsize=12, color='#4d5c66')
    xvalue = lambda point: point.mpx_per_second if speed else point.seconds
    times = ([value for p in comparison.points for value in (p.mpx_per_second, p.p10, p.p90)]
             if speed else [p.seconds for p in comparison.points])
    logarithmic = speed or not linear
    xlimits = (min(times) / 1.45, max(times) * 1.5) if logarithmic else (0, max(times) * 1.08)
    ax.set(xscale='log' if logarithmic else 'linear', xlim=xlimits,
           ylim=size_limits([p.megabytes for p in comparison.points]),
           xlabel=('Encoding speed (MPx/s, log scale)' if speed else
                   'Total encoding time (seconds)' if linear else 'Total encoding time (seconds, log scale)'),
           ylabel='Total encoded size (MB)')
    if logarithmic:
        ax.xaxis.set_major_locator(LogLocator(base=10))
        ax.xaxis.set_minor_locator(LogLocator(base=10, subs=range(2, 10)))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:,.6g}'))
    if logarithmic:
        minor_labels = (2, 3, 5) if math.log10(xlimits[1] / xlimits[0]) < 1 else (3,)
        ax.xaxis.set_minor_formatter(FuncFormatter(lambda value, _: f'{value:,.6g}' if
            any(math.isclose(value / 10 ** math.floor(math.log10(value)), digit) for digit in minor_labels) else ''))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:,.6g}'))
    ax.grid(axis='y', color='#dae1e7', linewidth=.55)
    ax.grid(axis='x', which='major', color='#bdc8d1', linewidth=.45)
    ax.grid(axis='x', which='minor', color='#dae1e7', linewidth=.25)
    ax.set_axisbelow(True)
    ax.tick_params(which='both', length=0, pad=5)
    ax.spines[['top', 'right']].set_visible(False)
    groups = {name: sorted((p for p in comparison.points if p.encoder == name), key=xvalue)
              for name in dict.fromkeys(p.encoder for p in comparison.points)}
    known = {'lastpng': '#005EA7', 'imagezero': '#7052AA', 'rust-png': '#00795D',
             'png-zlib': '#B03279', 'png-ng': '#727B26', 'oxipng': '#B24A0C', 'zopflipng': '#433A31',
             'webp': '#C52B36', 'avif-aom': '#008C99'}
    palette = iter(to_hex(color) for color in plt.get_cmap('tab20').colors)
    colors = {}
    for name in groups:
        color = known.get(name)
        if color is None:
            color = next(palette)
            while color in colors.values():
                color = next(palette)
        colors[name] = color
        points = groups[name]
        if speed:
            for p in points:
                ax.plot([p.p10, p.p90], [p.megabytes, p.megabytes], color=color,
                        linewidth=.2, marker='|', markersize=5, markeredgewidth=.2, zorder=2)
        ax.plot([xvalue(p) for p in points], [p.megabytes for p in points],
                color=color, linewidth=.25, linestyle='none' if speed else '-',
                marker='o', markersize=5.7, markeredgewidth=0, zorder=3)
    spread = '   ·   Speed: total MPx / total seconds; bars: per-image p10–p90' if speed else ''
    fig.text(.085, .045, f'Same successful samples for every point   ·   Encoded file sizes   ·   {database_name}{spread}',
             fontsize=10, color='#62717c')
    place_labels(fig, ax, groups, colors, speed)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=175, facecolor='white', metadata={'Date': None} if output.suffix == '.svg' else None)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('--speed', action='store_true', help='plot MPx/s with per-image p10–p90 intervals')
    parser.add_argument('--linear', action='store_true', help='use a linear time axis (does not affect --speed)')
    parser.add_argument('--encoder', nargs='+', action='extend', default=[], metavar='NAME[:PRESET,...]',
                        help='encoders and optional presets; default: all current presets in the database')
    parser.add_argument('-o', '--output', type=Path, required=True, metavar='FILE.svg|FILE.png',
                        help='SVG or PNG output path')
    args = parser.parse_args()
    if args.output.suffix not in ('.svg', '.png'):
        parser.error('--output must end in .svg or .png')
    try:
        comparison = load_comparison(args.database, args.encoder, args.speed)
        render(comparison, args.output, args.database.name, args.speed, args.linear)
    except (ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(f'{comparison.images:,} shared images, {len(comparison.points)} presets -> {args.output}')


if __name__ == '__main__':
    main()
