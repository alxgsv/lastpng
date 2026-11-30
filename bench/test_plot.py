from pathlib import Path
import sqlite3
import tempfile
import unittest
from importlib.util import find_spec
from unittest.mock import patch

import plot


class PlotTests(unittest.TestCase):
    def test_help_lists_all_shared_encoders_and_presets(self):
        import io
        with patch('sys.argv', ['plot.py', '--help']), patch('sys.stdout', new_callable=io.StringIO) as stdout:
            with self.assertRaises(SystemExit) as caught:
                plot.main()
            self.assertEqual(caught.exception.code, 0)
        help_text = stdout.getvalue()
        self.assertRegex(help_text, r'^usage: .* database(?: \[|\n)')
        options = help_text.split('options:', 1)[1]
        self.assertNotIn('{' + ','.join(plot.PRESETS) + '}', options)
        self.assertIn('--encoder NAME[:PRESET,...]', options)
        self.assertIn('{' + ','.join(plot.PRESETS) + '}[:PRESET,...]', help_text)
        for encoder, presets in plot.PRESETS.items():
            self.assertIn(f"{encoder}:{','.join(presets)}", [line.strip() for line in help_text.splitlines()])

    def test_tradeoff_table_compares_against_last_retained_pareto_point(self):
        comparison = plot.Comparison([
            plot.Point('a', '1', 1, 100),
            plot.Point('a', 'same-time-worse', 1, 110),
            plot.Point('b', '2', 2, 99.5),
            plot.Point('c', '3', 4, 98),
            plot.Point('d', 'dominated', 5, 99),
            plot.Point('e', '4', 8, 97.51),
        ], 10, 'CPU', 'linux/amd64')
        table = plot.tradeoff_table(comparison)
        lines = [line for line in table.splitlines() if line.startswith('|')]
        cells = [[cell.strip() for cell in line.split('|')[1:-1]] for line in lines]
        self.assertEqual(cells[0], ['Encoder', 'Preset', 'Encode (s)', 'MB'])
        self.assertEqual(cells[2:], [['a', '1', '1.00', '100'], ['c', '3', '4.00', '98']])
        separators = [[i for i, character in enumerate(line) if character == '|'] for line in lines]
        self.assertTrue(all(positions == separators[0] for positions in separators))
        self.assertNotIn('Compared with', table)
        self.assertNotIn('Skip', table)
        self.assertNotIn('same-time-worse', table)
        self.assertNotIn('dominated', table)

    def test_tradeoff_table_keeps_exactly_one_percent_per_doubling(self):
        comparison = plot.Comparison([plot.Point('a', '1', 1, 100), plot.Point('b', '2', 2, 99)],
                                     10, 'CPU', 'linux/amd64')
        last_row = plot.tradeoff_table(comparison).splitlines()[-1]
        self.assertEqual([cell.strip() for cell in last_row.split('|')[1:-1]], ['b', '2', '2.00', '99'])

    def test_tradeoff_table_formats_whole_mb_and_at_least_three_significant_time_digits(self):
        points = [plot.Point('encoder', str(i), seconds, size)
                  for i, (seconds, size) in enumerate(zip((.01234, 1.234, 12.34, 123.4, 1234),
                                                         (1000.4, 800.4, 600.4, 400.4, 200.4)))]
        table = plot.tradeoff_table(plot.Comparison(points, 10, 'CPU', 'linux/amd64'))
        rows = [line for line in table.splitlines() if line.startswith('|')][2:]
        self.assertEqual([[cell.strip() for cell in line.split('|')[1:-1]][2:] for line in rows],
                         [['0.0123', '1000'], ['1.23', '800'], ['12.3', '600'], ['123', '400'], ['1234', '200']])

    @unittest.skipUnless(find_spec('matplotlib'), 'requires the plot extra')
    def test_size_axis_marks_its_lower_bound_in_bold(self):
        import matplotlib
        matplotlib.use('Agg')
        from matplotlib import pyplot as plt

        for minimum, maximum in ((20, 100), (80, 100), (75, 165), (111, 317)):
            comparison = plot.Comparison([plot.Point('lastpng', '1', 1, minimum),
                                          plot.Point('lastpng', '2', 2, maximum)], 2, 'CPU', 'linux/amd64')
            def check_figure(fig, *args, **kwargs):
                ax, = fig.axes
                raw_lower, raw_upper = plot.size_limits([minimum, maximum])
                lower, upper = ax.get_ylim()
                self.assertLessEqual(lower, raw_lower)
                self.assertEqual(upper, raw_upper)
                self.assertEqual(lower % 5, 0)
                if (minimum, maximum) == (75, 165):
                    self.assertEqual(lower, 60)
                if (minimum, maximum) == (111, 317):
                    self.assertEqual(lower, 100)
                self.assertEqual(ax.get_yticks()[0], ax.get_ylim()[0])
                self.assertEqual(ax.get_yticklabels()[0].get_fontweight(), 'bold')
                self.assertTrue(all(label.get_fontweight() == 'normal' for label in ax.get_yticklabels()[1:]))
                self.assertTrue(all(label.get_fontweight() == 'normal' for label in ax.get_xticklabels()))
            with self.subTest(minimum=minimum), patch.object(plt.Figure, 'savefig', check_figure):
                plot.render(comparison, Path(tempfile.gettempdir()) / 'boundary-check.svg', 'test.sqlite')

    @unittest.skipUnless(find_spec('matplotlib'), 'requires the plot extra')
    def test_coincident_presets_do_not_prevent_plotting(self):
        import matplotlib
        matplotlib.use('Agg')
        from matplotlib import pyplot as plt

        fig, ax = plt.subplots(figsize=(4, 3))
        self.addCleanup(plt.close, fig)
        points = [plot.Point('webp', str(i), 1, 1) for i in range(20)]
        ax.set(xlim=(0, 2), ylim=(0, 2))
        plot.place_labels(fig, ax, {'webp': points}, {'webp': '#C52B36'})
        self.assertEqual({text.get_text() for text in ax.texts}, {'webp', *map(str, range(20))})

    def test_speed_uses_per_image_medians_and_original_packed_raster_size(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'speed.sqlite'
            with sqlite3.connect(database) as db:
                db.executescript('''
                    CREATE TABLE benchmark_series(id,corpus,os,arch,cpu,encoder,preset);
                    INSERT INTO benchmark_series VALUES (1,'corpus','linux','amd64','CPU','lastpng','1');
                    CREATE TABLE measurements(path,series_id,status,encode_ns,png_bytes);
                    INSERT INTO measurements VALUES ('small',1,'ok',1000000000,100);
                    INSERT INTO measurements VALUES ('large',1,'ok',3000000000,200);
                    INSERT INTO measurements VALUES ('failed',1,'error',1,1);
                    CREATE TABLE images(corpus,path,width,height,color,depth);
                    INSERT INTO images VALUES ('corpus','small',1000,1000,2,8);
                    INSERT INTO images VALUES ('corpus','large',3000,3000,2,8);
                ''')
            comparison = plot.load_comparison(database, [], speed=True)
            point, = comparison.points
            self.assertEqual(comparison.images, 2)
            self.assertEqual(point.mpx_per_second, 2)
            self.assertAlmostEqual(point.percent, (100 / 3000000 + 200 / 27000000) * 50)
            with sqlite3.connect(database) as db:
                db.execute("DELETE FROM measurements WHERE path='large'")
            point, = plot.load_comparison(database, [], speed=True).points
            self.assertEqual(point.mpx_per_second, 1)
            with sqlite3.connect(database) as db:
                db.execute("UPDATE images SET width=9,height=2,color=0,depth=1 WHERE path='small'")
            point, = plot.load_comparison(database, [], speed=True).points
            self.assertEqual(point.percent, 2500)
            with sqlite3.connect(database) as db:
                db.execute("UPDATE images SET width=1000,height=1000,color=2,depth=8 WHERE path='small'")
            with sqlite3.connect(database) as db:
                db.executemany('INSERT INTO measurements VALUES (?,1,\'ok\',1000000000,100)',
                               [(str(i),) for i in range(9)])
                db.executemany('INSERT INTO images VALUES (\'corpus\',?,1000,1000,2,8)',
                               [(str(i),) for i in range(9)])
                db.execute("INSERT INTO measurements VALUES ('huge',1,'ok',10000000000,100)")
                db.execute("INSERT INTO images VALUES ('corpus','huge',10000,100000,2,8)")
            point, = plot.load_comparison(database, [], speed=True).points
            self.assertEqual(point.mpx_per_second, 1)
            self.assertAlmostEqual(point.percent, 100 / 3000000 * 100)
            with sqlite3.connect(database) as db:
                db.execute("DELETE FROM images WHERE path='small'")
            with self.assertRaisesRegex(ValueError, 'requires image dimensions'):
                plot.load_comparison(database, [], speed=True)

    @unittest.skipUnless(find_spec('matplotlib'), 'requires the plot extra')
    def test_speed_connects_median_points_without_intervals(self):
        import matplotlib
        matplotlib.use('Agg')
        from matplotlib import pyplot as plt

        comparison = plot.Comparison([plot.Point('lastpng', '1', 1, 2, 50, 12.5),
                                      plot.Point('lastpng', '2', 2, 1, 25, 6.25)],
                                     10, 'CPU', 'linux/amd64')
        def check_figure(fig, *args, **kwargs):
            ax, = fig.axes
            self.assertEqual(len(ax.patches), 0)
            point, = ax.lines
            self.assertEqual(list(point.get_xdata()), [25, 50])
            self.assertEqual(list(point.get_ydata()), [6.25, 12.5])
            self.assertEqual(point.get_linestyle(), '-')
            self.assertEqual(point.get_marker(), 'o')
        with patch.object(plt.Figure, 'savefig', check_figure):
            plot.render(comparison, Path(tempfile.gettempdir()) / 'interval-check.svg', 'test.sqlite', speed=True)

    @unittest.skipUnless(find_spec('matplotlib'), 'requires the plot extra')
    def test_clustered_preset_labels_stay_nearest_their_own_points(self):
        import matplotlib
        matplotlib.use('Agg')
        from matplotlib import pyplot as plt

        fig, ax = plt.subplots(figsize=(6, 4))
        self.addCleanup(plt.close, fig)
        points = [plot.Point('webp', str(i), x, 1 - (x - 1) * .08)
                  for i, x in enumerate((1, 1.025, 1.05), 3)]
        ax.set(xlim=(.5, 2), ylim=(.5, 1.5))
        ax.plot([p.seconds for p in points], [p.megabytes for p in points], marker='o')
        plot.place_labels(fig, ax, {'webp': points}, {'webp': '#C52B36'})
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        positions = ax.transData.transform([(p.seconds, p.megabytes) for p in points])
        for point, position in zip(points, positions):
            label = next(text for text in ax.texts if text.get_text() == point.preset)
            box = label.get_window_extent(renderer)
            center = ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
            own_distance = sum((a - b) ** 2 for a, b in zip(center, position))
            for other in positions:
                self.assertLessEqual(own_distance, sum((a - b) ** 2 for a, b in zip(center, other)) + 1e-6)

    def test_selectors_default_to_all_and_merge_explicit_presets(self):
        self.assertEqual(plot.parse_selectors(['lastpng:1,2', 'lastpng:3', 'rust-png']),
                         {'lastpng': {'1', '2', '3'}, 'rust-png': None})
        self.assertEqual(plot.parse_selectors(['lastpng:1', 'lastpng', 'lastpng:2']),
                         {'lastpng': None})
        for selector in ('lastpng:', ':1', 'lastpng:1,,2'):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                plot.parse_selectors([selector])

    def test_size_axis_starts_at_zero_only_within_33_percent_of_its_height(self):
        self.assertEqual(plot.size_limits([30, 100]), (0, 105.6))
        self.assertGreater(plot.size_limits([40, 100])[0], 0)
        lower, upper = plot.size_limits([80, 100])
        self.assertGreater(lower, 0)
        self.assertEqual(lower, 80)
        self.assertGreater(upper, 100)
        self.assertGreater(plot.size_limits([100])[0], 0)

    def test_intersection_uses_every_selected_preset_and_ignores_retired(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'results.sqlite'
            with sqlite3.connect(database) as db:
                db.executescript('''
                    CREATE TABLE benchmark_series(id INTEGER, corpus TEXT, os TEXT, arch TEXT,
                        cpu TEXT, encoder TEXT, preset TEXT);
                    CREATE TABLE measurements(path TEXT, series_id INTEGER, status TEXT,
                        encode_ns INTEGER, png_bytes INTEGER);
                ''')
                db.executemany('INSERT INTO benchmark_series VALUES (?,?,?,?,?,?,?)',
                               [(i, 'corpus', 'linux', 'amd64', 'CPU', encoder, preset)
                                for i, encoder, preset in [(1, 'lastpng', '1'), (2, 'lastpng', '2'),
                                                           (3, 'other', 'default'), (4, 'lastpng', 'retired-1')]])
                db.executemany('INSERT INTO measurements VALUES (?,?,?,?,?)',
                               [(path, series, status, ns, size)
                                for series in (1, 2, 3)
                                for path, status, ns, size in [
                                    ('shared', 'ok', series * 1000000000, series * 1000000),
                                    ('failed', 'error' if series == 2 else 'ok', 100, 100),
                                    ('zero', 'ok', 0 if series == 3 else 100, 100),
                                    ('null', 'ok', 100, None if series == 1 else 100)]])
                db.execute("INSERT INTO measurements VALUES ('extra',1,'ok',100,100)")
            comparison = plot.load_comparison(database, ['lastpng', 'other'])
            self.assertEqual(plot.load_comparison(database, []), comparison)
            self.assertEqual(comparison.images, 1)
            self.assertEqual([(p.encoder, p.preset, p.seconds, p.megabytes) for p in comparison.points],
                             [('lastpng', '1', 1, 1), ('lastpng', '2', 2, 2), ('other', 'default', 3, 3)])
            self.assertEqual(plot.load_comparison(database, ['lastpng:1']).images, 4)
            for selectors in (['missing'], ['lastpng:9'], ['lastpng:retired-1']):
                with self.subTest(selectors=selectors), self.assertRaises(ValueError):
                    plot.load_comparison(database, selectors)
            with sqlite3.connect(database) as db:
                db.execute("UPDATE benchmark_series SET cpu='different CPU' WHERE id=3")
            with self.assertRaisesRegex(ValueError, 'different corpora, platforms or CPUs'):
                plot.load_comparison(database, ['lastpng', 'other'])


if __name__ == '__main__':
    unittest.main()
