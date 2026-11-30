from pathlib import Path
import sqlite3
import tempfile
import unittest

import plot


class PlotTests(unittest.TestCase):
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
