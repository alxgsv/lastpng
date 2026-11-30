import io
import sqlite3
import unittest
from unittest.mock import patch

import benchmark
from zlib_ng import zlib_ng


class MeasurementTests(unittest.TestCase):
    def run_measurement(self, outcomes, stopped=lambda: False):
        outcomes = iter(outcomes)
        calls = 0

        def encode(*args):
            nonlocal calls
            calls += 1
            value = next(outcomes)
            if isinstance(value, Exception):
                raise value
            return value, bytes([value, calls])

        return benchmark.run_one(("file.png", "lastpng", "1", 3),
                                 lambda encoder, source, data: 7, encode, stopped)

    def test_fastest_success_counts_failed_attempts(self):
        result = self.run_measurement([20, ValueError("failed"), 10])
        self.assertEqual(result[:7], ("file.png", "lastpng", "1", 3, "ok", None, 10))
        self.assertEqual(result[7], bytes([10, 3]))

    def test_later_failure_preserves_success_and_equal_times_keep_first(self):
        result = self.run_measurement([10, 10, ValueError("failed")])
        self.assertEqual(result[3:7], (3, "ok", None, 10))
        self.assertEqual(result[7], bytes([10, 1]))

    def test_all_failures_produce_one_failed_measurement(self):
        result = self.run_measurement([ValueError("one"), ValueError("two"), ValueError("three")])
        self.assertEqual(result[3:6], (3, "error", "three"))
        self.assertEqual(result[6:], (None,) * 7)

    def test_interruption_discards_partial_measurement(self):
        checks = iter([False, True])
        self.assertIsNone(self.run_measurement([10], lambda: next(checks)))

    def test_failure_of_verification_is_counted(self):
        with patch.object(benchmark, "CORPUS", benchmark.HERE):
            values = iter([10, 20])
            result = benchmark.run_one(("file.png", "lastpng", "1", 2),
                                       lambda encoder, source, data: -1,
                                       lambda *args: (next(values), b"png"), lambda: False)
        self.assertEqual(result[3:6], (2, "error", "image decode or pixel verification failed"))

    def test_unsupported_input_is_not_retried_or_counted_as_an_encode(self):
        calls = []
        def encode(*args):
            calls.append(args)
            raise benchmark.UnsupportedInput('requires opaque RGB8')
        result = benchmark.run_one(('file.png', 'imagezero', 'default', 3),
                                   lambda *args: self.fail('unsupported input must not be verified'),
                                   encode, lambda: False)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result[:6], ('file.png', 'imagezero', 'default', 0, 'unsupported', 'requires opaque RGB8'))
        self.assertEqual(result[6:], (None,) * 7)


class MigrationTests(unittest.TestCase):
    def database(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE run(workers INTEGER);
            INSERT INTO run VALUES (4);
            CREATE TABLE measurements(path TEXT, encoder TEXT, preset TEXT,
                repeat INTEGER, filters BLOB, workers INTEGER);
            CREATE TABLE attempts(path TEXT, encoder TEXT, preset TEXT,
                repeat INTEGER, error TEXT, PRIMARY KEY(path,encoder,preset,repeat));
            INSERT INTO measurements VALUES ('file.png','lastpng','1',1,x'000104',4);
            INSERT INTO measurements VALUES ('unknown.png','lastpng','1',1,NULL,4);
            INSERT INTO attempts VALUES ('file.png','lastpng','1',1,NULL);
            INSERT INTO attempts VALUES ('file.png','lastpng','1',2,'failed');
        """)
        return db

    def test_migrate_counts_attempts_compresses_filters_and_is_idempotent(self):
        db = self.database()
        benchmark.migrate_filters(db)
        benchmark.migrate_attempts(db)
        rows = db.execute("SELECT path,attempts,filters_zcompressed FROM measurements ORDER BY path").fetchall()
        self.assertEqual(rows[0][:2], ("file.png", 2))
        self.assertEqual(zlib_ng.decompress(rows[0][2]), bytes([0, 1, 4]))
        self.assertEqual(rows[1], ("unknown.png", None, None))
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='attempts'").fetchone())
        benchmark.migrate_filters(db)
        benchmark.migrate_attempts(db)
        self.assertEqual(rows, db.execute("SELECT path,attempts,filters_zcompressed FROM measurements ORDER BY path").fetchall())

    def test_failed_attempt_migration_rolls_back(self):
        db = self.database()
        db.execute("ALTER TABLE measurements ADD COLUMN attempts INTEGER")
        with self.assertRaises(sqlite3.OperationalError):
            benchmark.migrate_attempts(db)
        columns = {r[1] for r in db.execute("PRAGMA table_info(measurements)")}
        self.assertIn("filters", columns)
        self.assertNotIn("filters_zcompressed", columns)
        self.assertEqual(db.execute("SELECT repeat,filters FROM measurements WHERE path='file.png'").fetchone(),
                         (1, bytes([0, 1, 4])))
        self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone(), (2,))

    def test_legacy_without_history_does_not_invent_count(self):
        db = self.database()
        db.execute("DROP TABLE attempts")
        benchmark.migrate_attempts(db)
        self.assertEqual(db.execute("SELECT attempts FROM measurements").fetchall(), [(None,), (None,)])

    def series_database(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
            CREATE TABLE run(corpus,os,arch,cpu,workers,repeats,decoder,rustc,repeat_max_mb);
            INSERT INTO run VALUES ('corpus','27.2.1','arch','cpu',4,2,'decoder','rustc',2);
            CREATE TABLE profiles(encoder PRIMARY KEY,version,boundary);
            INSERT INTO profiles VALUES ('lastpng','version','pixels-to-png');
            CREATE TABLE images(path PRIMARY KEY,category,bytes,width,height,color,depth,adam7);
            INSERT INTO images VALUES ('file.png','art',100,2,2,2,8,0);
            INSERT INTO images VALUES ('other.png','art',100,2,2,2,8,0);
            CREATE TABLE measurements(path,encoder,preset,repeat,status,error,encode_ns,decode_ns,
                png_bytes,idat_bytes,color,depth,adam7,filters,workers,
                PRIMARY KEY(path,encoder,preset));
            INSERT INTO measurements VALUES ('file.png','lastpng','1',1,'ok',NULL,10,7,100,40,2,8,0,x'0001',4);
            INSERT INTO measurements SELECT 'other.png',encoder,preset,repeat,status,error,encode_ns,
                decode_ns,png_bytes,idat_bytes,color,depth,adam7,filters,workers FROM measurements;
            CREATE TABLE repeat_overrides(path,encoder,preset,repeats,
                PRIMARY KEY(path,encoder,preset)) WITHOUT ROWID;
        """)
        return db

    def test_series_migration_preserves_results_and_has_no_file_selection(self):
        db = self.series_database()
        benchmark.migrate_series(db)
        rows = db.execute("""SELECT m.path,s.encoder,s.preset,s.workers,s.repeats,s.repeat_max_mb,
            m.attempts,m.encode_ns,m.filters_zcompressed
            FROM measurements m JOIN benchmark_series s ON s.id=m.series_id ORDER BY m.path""").fetchall()
        self.assertEqual([r[:-1] for r in rows], [
            ('file.png','lastpng','1',4,2,2,None,10),
            ('other.png','lastpng','1',4,2,2,None,10)])
        self.assertTrue(all(zlib_ng.decompress(r[-1]) == b'\x00\x01' for r in rows))
        self.assertEqual(db.execute("SELECT corpus,path FROM images ORDER BY path").fetchall(),
                         [('corpus','file.png'),('corpus','other.png')])
        self.assertEqual(set(benchmark.SERIES_COLUMNS) | {'id'},
                         {r[1] for r in db.execute('PRAGMA table_info(benchmark_series)')})
        self.assertNotIn('decoder', {r[1] for r in db.execute('PRAGMA table_info(benchmark_series)')})
        self.assertNotIn('decode_ns', {r[1] for r in db.execute('PRAGMA table_info(measurements)')})
        self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
        before = list(db.iterdump())
        benchmark.migrate_series(db)
        self.assertEqual(before, list(db.iterdump()))

    def test_migration_reports_all_conflicts_without_changing_database(self):
        db = self.series_database()
        db.executescript("""
            UPDATE measurements SET workers=8 WHERE path='file.png';
            INSERT INTO repeat_overrides VALUES ('file.png','lastpng','1',1);
            INSERT INTO measurements SELECT path,encoder,'2',repeat,status,error,encode_ns,
                decode_ns,png_bytes,idat_bytes,color,depth,adam7,filters,workers FROM measurements;
        """)
        before = list(db.iterdump())
        with self.assertRaises(ValueError) as caught:
            benchmark.migrate_series(db)
        message = str(caught.exception)
        for text in ("'lastpng', '1'", "'lastpng', '2'", "workers=", "repeats="):
            self.assertIn(text, message)
        self.assertEqual(before, list(db.iterdump()))

    def test_series_migration_preserves_different_settings_between_presets(self):
        db = self.series_database()
        db.executescript("""
            UPDATE measurements SET preset='2',workers=8 WHERE path='other.png';
            INSERT INTO repeat_overrides VALUES ('other.png','lastpng','2',1);
        """)
        benchmark.migrate_series(db)
        self.assertEqual(db.execute('SELECT preset,workers,repeats FROM benchmark_series ORDER BY preset').fetchall(),
                         [('1',4,2),('2',8,1)])

    def test_resume_checks_all_settings_before_writing_any_selected_series(self):
        db = self.series_database()
        benchmark.migrate_series(db)
        original = next(iter(benchmark.read_series(db).values()))
        before = list(db.iterdump())
        for field in benchmark.SERIES_SETTINGS:
            if field == 'version':
                continue
            with self.subTest(field=field):
                changed = dict(original, **{field: 'changed'})
                with self.assertRaisesRegex(ValueError, field):
                    benchmark.prepare_series(db, [dict(original, preset='2'), changed], False)
                self.assertEqual(before, list(db.iterdump()))

    def test_completed_series_skip_settings_checks_and_preserve_results(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                db = self.series_database()
                db.execute("UPDATE measurements SET status='unsupported' WHERE path='other.png'")
                db.commit()
                if not legacy:
                    benchmark.migrate_series(db)
                saved = benchmark.read_series(db)
                original = next(iter(saved.values()))
                changed = dict(original, workers=8, repeats=1)
                before = list(db.iterdump())
                pending, complete = benchmark.pending_series(db, saved, [changed], {'file.png', 'other.png'})
                self.assertEqual(pending, [])
                self.assertEqual(complete, {('file.png', 'lastpng', '1'), ('other.png', 'lastpng', '1')})
                self.assertEqual(benchmark.check_series(saved, pending), [])
                self.assertEqual(before, list(db.iterdump()))

    def test_pending_series_still_check_settings_and_respect_file_selection(self):
        db = self.series_database()
        benchmark.migrate_series(db)
        original = next(iter(benchmark.read_series(db).values()))
        benchmark.prepare_series(db, [dict(original, preset='2')], False)
        db.execute("UPDATE measurements SET status='error' WHERE path='other.png'")
        db.commit()
        saved = benchmark.read_series(db)
        changed = dict(original, workers=8, repeats=1)
        selected = [changed, dict(changed, preset='2')]
        before = list(db.iterdump())
        for paths in ({'file.png', 'other.png'}, {'file.png', 'missing.png'}):
            with self.subTest(paths=paths):
                pending, _ = benchmark.pending_series(db, saved, selected, paths)
                self.assertEqual(pending, selected)
                with self.assertRaisesRegex(ValueError, 'workers: saved 4, requested 8'):
                    benchmark.prepare_series(db, pending, False)
                self.assertEqual(before, list(db.iterdump()))
        pending, _ = benchmark.pending_series(db, saved, selected, {'file.png'})
        self.assertEqual(pending, [selected[1]])

    def test_version_change_warns_and_resumes_without_replacing_saved_results(self):
        db = self.series_database()
        benchmark.migrate_series(db)
        original = next(iter(benchmark.read_series(db).values()))
        before = db.execute('SELECT * FROM measurements ORDER BY path').fetchall()
        with patch('sys.stderr', new_callable=io.StringIO) as stderr:
            ids = benchmark.prepare_series(db, [dict(original, version='1.0.3 git ec2eabda'),
                                                dict(original, preset='2', version='1.0.3 git ec2eabda')], False)
        self.assertEqual(len(ids), 2)
        self.assertEqual(stderr.getvalue(),
                         "warning: Series: ('corpus', 'darwin', 'arch', 'lastpng', '1'):\n"
                         "    version: saved 'version', loaded '1.0.3 git ec2eabda'\n")
        self.assertEqual(db.execute('SELECT * FROM measurements ORDER BY path').fetchall(), before)
        self.assertEqual(db.execute("SELECT version FROM benchmark_series WHERE preset='1'").fetchone(), ('version',))
        self.assertEqual(db.execute("SELECT version FROM benchmark_series WHERE preset='2'").fetchone(),
                         ('1.0.3 git ec2eabda',))

    def test_overwrite_deletes_whole_selected_series_and_preserves_other_series(self):
        db = self.series_database()
        db.execute("INSERT INTO measurements SELECT path,encoder,'2',repeat,status,error,encode_ns,decode_ns,"
                   "png_bytes,idat_bytes,color,depth,adam7,filters,workers FROM measurements WHERE path='file.png'")
        db.commit()
        benchmark.migrate_series(db)
        original = next(r for r in benchmark.read_series(db).values() if r['preset'] == '1')
        ids = benchmark.prepare_series(db, [dict(original, workers=8, repeats=1)], True)
        self.assertEqual(db.execute('SELECT count(*) FROM measurements WHERE series_id=?',
                                    (ids['lastpng','1'],)).fetchone(), (0,))
        self.assertEqual(db.execute('SELECT count(*) FROM measurements').fetchone(), (1,))
        self.assertEqual(db.execute("SELECT workers,repeats FROM benchmark_series WHERE preset='1'").fetchone(), (8,1))

    def test_resume_reports_each_conflicting_preset_and_recommended_flags(self):
        db = self.series_database()
        benchmark.migrate_series(db)
        original = next(iter(benchmark.read_series(db).values()))
        benchmark.prepare_series(db, [dict(original, preset='2')], False)
        with self.assertRaises(ValueError) as caught:
            benchmark.prepare_series(db, [dict(original, workers=8), dict(original, preset='2', repeats=1)], False)
        for text in ("'lastpng', '1'", "'lastpng', '2'", '--workers 4', '--repeats 2', '--overwrite'):
            self.assertIn(text, str(caught.exception))
        self.assertEqual(str(caught.exception),
                         "incompatible benchmark series:\n"
                         "Series: ('corpus', 'darwin', 'arch', 'lastpng', '1'):\n"
                         "    workers: saved 4, requested 8\n"
                         "    resume with --workers 4 if the other conditions match or use --overwrite\n\n"
                         "Series: ('corpus', 'darwin', 'arch', 'lastpng', '2'):\n"
                         "    repeats: saved 2, requested 1\n"
                         "    resume with --repeats 2 if the other conditions match or use --overwrite")

    def test_series_migration_stores_platform_without_os_version(self):
        for old, expected in [('27.2.1', 'darwin'), ('Linux 7.0.14-linuxkit', 'linux')]:
            with self.subTest(platform=expected):
                db = self.series_database()
                db.execute('UPDATE run SET os=?', (old,))
                db.commit()
                benchmark.migrate_series(db)
                self.assertEqual(db.execute('SELECT os FROM benchmark_series').fetchall(), [(expected,)])

    def test_unused_decoder_column_does_not_block_resume_or_new_series(self):
        db = self.series_database()
        benchmark.migrate_series(db)
        db.execute("ALTER TABLE benchmark_series ADD COLUMN decoder TEXT")
        db.execute("UPDATE benchmark_series SET decoder='previous verifier'")
        db.commit()
        original = next(iter(benchmark.read_series(db).values()))
        self.assertNotIn('decoder', original)
        ids = benchmark.prepare_series(db, [original, dict(original, preset='2')], False)
        self.assertEqual(len(ids), 2)
        self.assertEqual(db.execute("SELECT decoder FROM benchmark_series WHERE preset='1'").fetchone(),
                         ('previous verifier',))
        self.assertEqual(db.execute("SELECT decoder FROM benchmark_series WHERE preset='2'").fetchone(), (None,))


if __name__ == "__main__":
    unittest.main()
