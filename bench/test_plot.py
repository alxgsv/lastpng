from pathlib import Path
import sqlite3
import tempfile
import unittest
from importlib.util import find_spec

import plot


class PlotTests(unittest.TestCase):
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

    def test_speed_uses_total_pixels_and_interpolated_per_image_percentiles(self):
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
                    CREATE TABLE images(corpus,path,width,height);
                    INSERT INTO images VALUES ('corpus','small',1000,1000);
                    INSERT INTO images VALUES ('corpus','large',3000,3000);
                ''')
            comparison = plot.load_comparison(database, [], speed=True)
            point, = comparison.points
            self.assertEqual(comparison.images, 2)
            self.assertEqual(point.mpx_per_second, 2.5)
            self.assertAlmostEqual(point.p10, 1.2)
            self.assertAlmostEqual(point.p90, 2.8)
            with sqlite3.connect(database) as db:
                db.execute("DELETE FROM measurements WHERE path='large'")
            point, = plot.load_comparison(database, [], speed=True).points
            self.assertEqual((point.mpx_per_second, point.p10, point.p90), (1, 1, 1))
            with sqlite3.connect(database) as db:
                db.executemany('INSERT INTO measurements VALUES (?,1,\'ok\',1000000000,100)',
                               [(str(i),) for i in range(9)])
                db.executemany('INSERT INTO images VALUES (\'corpus\',?,1000,1000)',
                               [(str(i),) for i in range(9)])
                db.execute("INSERT INTO measurements VALUES ('huge',1,'ok',10000000000,100)")
                db.execute("INSERT INTO images VALUES ('corpus','huge',10000,100000)")
            point, = plot.load_comparison(database, [], speed=True).points
            self.assertEqual((point.mpx_per_second, point.p10, point.p90), (50.5, 1, 1))
            with sqlite3.connect(database) as db:
                db.execute("DELETE FROM images WHERE path='small'")
            with self.assertRaisesRegex(ValueError, 'requires image dimensions'):
                plot.load_comparison(database, [], speed=True)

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

    def test_size_axis_starts_at_zero_only_within_half_its_height(self):
        self.assertEqual(plot.size_limits([40, 100]), (0, 104.8))
        lower, upper = plot.size_limits([80, 100])
        self.assertGreater(lower, 0)
        self.assertLess(lower, 80)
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
