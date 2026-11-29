"""Benchmark PNG encoders on the corpus manifest."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import fcntl
import json
import os
from pathlib import Path
import platform
import random
import signal
import sqlite3
import struct
import subprocess
import tempfile
import threading
from time import monotonic
import zlib
from cffi import FFI
from tqdm import tqdm

HERE = Path(__file__).resolve().parent
CORPUS = HERE.parent / "corpus"
BIN = Path(os.environ.get("LASTPNG_BENCH_BIN", HERE / ".build/bin"))
LINUX = platform.system() == "Linux"
LIB_EXT = "so" if LINUX else "dylib"
PRESETS = {
    "png-zlib": ("1", "6", "9"),
    "png-ng": ("1", "6", "9"),
    "rust-png": ("fastest", "fast", "balanced", "high"),
    "oxipng": tuple(map(str, range(7))),
    "optipng": ("2", "7"),
    "zopflipng": ("default", "5"),
    "lastpng": ("1", "2", "3", "4", "5", "6"),
}


def pixel_bytes(row):
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[row["color_type"]]
    row_bytes = (row["width"] * channels * row["depth"] + 7) // 8
    return row_bytes * row["height"]


def save_observation(db, result, workers):
    # Keep completion bookkeeping separate from the winning observation.
    db.execute("INSERT OR REPLACE INTO attempts VALUES (?,?,?,?,?)", (*result[:4], result[5]))
    previous = db.execute("SELECT status,encode_ns,repeat FROM measurements WHERE path=? AND encoder=? AND preset=?",
                          result[:3]).fetchone()
    if (previous is None or previous[0] != "ok" or
            (result[4] == "ok" and (result[6], result[3]) < (previous[1], previous[2]))):
        db.execute("INSERT OR REPLACE INTO measurements VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (*result, workers))


def structure(data, inflate=None):
    width, height, depth, color, _, _, adam7 = struct.unpack(">IIBBBBB", data[16:29])
    offset = 8
    chunks = []
    view = memoryview(data)
    while offset < len(data):
        size, tag = struct.unpack_from(">I4s", data, offset)
        if tag == b"IDAT":
            chunks.append(view[offset+8:offset+8+size])
        offset += 12 + size
    idat = chunks[0] if len(chunks) == 1 else b"".join(chunks)
    passes = [(0,0,8,8),(4,0,8,8),(0,4,4,8),(2,0,4,4),(0,2,2,4),(1,0,2,2),(0,1,1,2)] if adam7 else [(0,0,1,1)]
    offset = 0
    spans = []
    for x, y, dx, dy in passes:
        w, h = len(range(x, width, dx)), len(range(y, height, dy))
        if w and h:
            stride = 1 + (w * {0:1, 2:3, 3:1, 4:2, 6:4}[color] * depth + 7) // 8
            end = offset + stride * h
            spans.append(slice(offset, end, stride))
            offset = end
    raw = inflate(idat, offset) if inflate else zlib.decompress(idat, bufsize=max(1, offset))
    filters = b"".join(bytes(raw[span]) for span in spans)
    if offset != len(raw) or max(filters) > 4:
        raise ValueError("invalid scanline structure")
    return len(data), len(idat), color, depth, adam7, filters


def run_one(job, verify_png, encode_png, inflate):
    path, encoder, preset, repeat = job
    source = os.fsencode(CORPUS / path)
    try:
        encode_ns, data = encode_png(encoder, preset, source)
        decode_ns = verify_png(source, data)
        if decode_ns < 0:
            raise ValueError("PNG decode or pixel verification failed")
        return (*job, "ok", None, encode_ns, decode_ns, *structure(data, inflate))
    except (ValueError, OSError, zlib.error, struct.error) as exc:
        return (*job, "error", str(exc), *([None] * 8))


def record_linkage(db, ffi, encoders):
    build = BIN.parent
    db.execute("""CREATE TABLE IF NOT EXISTS linkage(
        encoder TEXT PRIMARY KEY, libpng TEXT, backend TEXT, load_commands TEXT, dyld_trace TEXT)""")
    if LINUX:
        loaded = {line.split()[-1] for line in Path("/proc/self/maps").read_text().splitlines()}
        for name in ("png-zlib", "png-ng"):
            if name not in encoders:
                continue
            png = build / name / "lib/libpng16.a"
            backend = build / name.removeprefix("png-") / "lib/libz.a"
            adapter = BIN / f"{name}.so"
            link_map = (BIN / f"{name}.map").read_text().splitlines()
            if str(adapter) not in loaded or not all(
                    any(line.startswith(f"{archive}(") for line in link_map) for archive in (png, backend)):
                raise RuntimeError(f"Missing loaded adapter or archive members for {adapter}")
            members = [line for line in link_map if line.startswith((f"{png}(", f"{backend}("))]
            db.execute("INSERT OR REPLACE INTO linkage VALUES (?,?,?,?,?)",
                       (name, str(png), str(backend), "\n".join(members), str(adapter)))
        db.commit()
        return
    ffi.cdef("uint32_t _dyld_image_count(void); const char *_dyld_get_image_name(uint32_t);")
    dyld = ffi.dlopen(None)
    loaded = {Path(ffi.string(dyld._dyld_get_image_name(i)).decode()).resolve()
              for i in range(dyld._dyld_image_count())}
    for name in ("png-zlib", "png-ng"):
        if name not in encoders:
            continue
        prefix = (Path(subprocess.check_output(["brew", "--prefix", "zlib"], text=True).strip())
                  if name == "png-zlib" else build / "ng")
        adapter = build / "bin" / f"{name}.dylib"
        png = (build / name / "lib/libpng16.dylib").resolve()
        backend = (prefix / "lib/libz.dylib").resolve()
        commands = []
        for library, dependency in ((adapter, png), (png, backend)):
            listing = subprocess.check_output(["otool", "-L", library], text=True)
            deps = {Path(line.strip().split(" (compatibility version")[0]).resolve()
                    for line in listing.splitlines()[2:]}
            if dependency not in deps or dependency not in loaded or library not in loaded:
                raise RuntimeError(f"Missing loaded dependency: {library} -> {dependency}")
            commands.append(listing)
        db.execute("INSERT OR REPLACE INTO linkage VALUES (?,?,?,?,?)",
                   (name, str(png), str(backend), "".join(commands), "\n".join(map(str, sorted(loaded)))))
    db.commit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    parser.add_argument("--linkage-only", action="store_true", help="record libpng adapter dependencies without measuring images")
    parser.add_argument("--workers", type=int, choices=range(1, 11), default=4)
    parser.add_argument("--repeats", type=int, help="attempts per input within the pixel-data limit (default: 2, or the saved count on resume)")
    parser.add_argument("--repeat-max-mb", type=int, help="repeat inputs up to this many decimal MB of packed pixels (default: 2)")
    parser.add_argument("--min-pixels", type=int, default=0, help="minimum width times height (inclusive)")
    parser.add_argument("--raw-bytes-below", type=int, help="only measure inputs with fewer packed pixel bytes")
    parser.add_argument("--encoder", choices=PRESETS, nargs="+", action="extend", help="select one or more encoders (repeatable)")
    parser.add_argument("--preset", nargs="+", metavar="NAME", help="select matching presets of the chosen encoders")
    parser.add_argument("--overwrite", action="store_true", help="clear and remeasure results for the selected files and encoders")
    parser.add_argument("--resume", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    ffi = FFI()
    if args.linkage_only:
        adapters = {name: ffi.dlopen(str(BIN / f"{name}.{LIB_EXT}")) for name in ("png-zlib", "png-ng")}
        with sqlite3.connect(args.database) as db:
            record_linkage(db, ffi, adapters)
        return
    ffi.cdef("""long long verify_png_bytes(const char *source, const unsigned char *output, size_t size);
                void *prepare_reference(const char *);
                void free_reference(void *);
                long long verify_reference(const void *, const unsigned char *, size_t);""")
    decoder = ffi.dlopen(str(BIN / f"libbenchverify.{LIB_EXT}"))
    def verify_png(source, data):
        if worker.shared:
            if worker.reference == ffi.NULL:
                worker.reference = decoder.prepare_reference(source)
                if worker.reference == ffi.NULL:
                    raise ValueError("cannot decode reference PNG")
            return decoder.verify_reference(worker.reference, ffi.from_buffer(data), len(data))
        return decoder.verify_png_bytes(source, ffi.from_buffer(data), len(data))
    if args.repeats is not None and args.repeats < 1:
        parser.error("use a positive repeat count")
    default_repeats = args.repeats or 2
    if args.min_pixels < 0 or (args.raw_bytes_below is not None and args.raw_bytes_below <= 0):
        parser.error("image limits require a nonnegative pixel minimum and a positive byte limit")
    if args.repeat_max_mb is not None and args.repeat_max_mb < 0:
        parser.error("--repeat-max-mb must be nonnegative")
    repeat_max_mb = 2 if args.repeat_max_mb is None else args.repeat_max_mb
    rows = [json.loads(line) for line in (CORPUS / "manifest.jsonl").read_text().splitlines()]
    encoders = {e: PRESETS[e] for e in (args.encoder or PRESETS)}
    if args.preset:
        requested = set(args.preset)
        unknown = requested.difference(*encoders.values())
        if unknown:
            parser.error(f"unknown preset for selected encoders: {', '.join(sorted(unknown))}")
        encoders = {e: tuple(p for p in presets if p in requested)
                    for e, presets in encoders.items() if requested.intersection(presets)}
    if "optipng" in encoders and args.workers > 4:
        parser.error("OptiPNG has four isolated native instances; use at most four workers when selecting optipng")
    ffi.cdef("long long encode_native(const char *, const char *, const char *);")
    native = {e: ffi.dlopen(str(BIN / f"{e}.{LIB_EXT}")).encode_native
              for e in encoders if e in ("png-zlib", "png-ng", "zopflipng")}
    worker = threading.local()
    if "optipng" in encoders:
        # Each linked image owns a separate copy of OptiPNG's mutable C globals.
        opt_instances = iter([ffi.dlopen(str(BIN / f"optipng-{i+1}.{LIB_EXT}")).encode_native
                              for i in range(args.workers)])
    def init_worker():
        worker.scratch = bytearray()
        worker.dest = Path(tmp) / f"{threading.get_ident()}.png"
        if "optipng" in encoders:
            worker.optipng = next(opt_instances)
    rust_encoders = ("rust-png", "oxipng", "lastpng")
    ffi.cdef("""long long encode_png_bytes(const char *, const char *, const char *,
                unsigned char **, size_t *, char *, size_t);
                long long prepare_png(const char *, void **, char *, size_t);
                void free_source(void *);
                long long encode_prepared_png(const char *, const char *, void *, unsigned char **, size_t *, char *, size_t);
                void free_png(unsigned char *, size_t);
                _Bool inflate_idat(const unsigned char *, size_t, unsigned char *, size_t);""")
    rust_path = Path(os.environ.get("CARGO_TARGET_DIR", HERE / "target")) / f"release/liblastpng_bench.{LIB_EXT}"
    rust = ffi.dlopen(str(rust_path)) if rust_path.exists() or any(e in encoders for e in rust_encoders) else None
    def inflate(idat, length):
        if len(worker.scratch) < length:
            worker.scratch = bytearray(length)
        raw = memoryview(worker.scratch)[:length]
        if not rust.inflate_idat(ffi.from_buffer(idat), len(idat), ffi.from_buffer(raw), length):
            raise ValueError("invalid IDAT stream or inflated length")
        return raw
    def encode_png(encoder, preset, source):
        if encoder in rust_encoders:
            error = ffi.new("char[1501]")
            output = ffi.new("unsigned char **")
            size = ffi.new("size_t *")
            if worker.shared:
                if worker.source == ffi.NULL:
                    handle = ffi.new("void **")
                    if rust.prepare_png(source, handle, error, ffi.sizeof(error)) < 0:
                        raise ValueError(ffi.string(error).decode(errors="replace"))
                    worker.source = handle[0]
                ns = rust.encode_prepared_png(encoder.encode(), preset.encode(), worker.source, output, size, error, ffi.sizeof(error))
            else:
                ns = rust.encode_png_bytes(encoder.encode(), preset.encode(), source, output, size, error, ffi.sizeof(error))
            if ns < 0:
                raise ValueError(ffi.string(error).decode(errors="replace"))
            length = size[0]
            owned = ffi.gc(output[0], lambda data: rust.free_png(data, length))
            return ns, ffi.buffer(owned, length)
        fn = worker.optipng if encoder == "optipng" else native[encoder]
        dest = worker.dest
        try:
            ns = fn(preset.encode(), source, os.fsencode(dest))
            if ns < 0:
                raise ValueError(f"{encoder} encoding failed")
            return ns, dest.read_bytes()
        finally:
            dest.unlink(missing_ok=True)
    if LINUX:
        os_version = platform.system() + " " + platform.release()
        cpu = next((line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                    if line.startswith("model name")), platform.machine())
    else:
        os_version = platform.mac_ver()[0]
        cpu = subprocess.check_output(["sysctl","-n","machdep.cpu.brand_string"], text=True).strip()
    run_info = (
        "corpus-v1", os_version, platform.machine(), cpu,
        args.workers, default_repeats, "libpng 1.6.59 + zlib 1.4 / RGBA16",
        subprocess.check_output(["rustc","-V"], text=True).strip())
    versions = ("1.6.59 + 1.4", "1.6.59 + 2.3.3", "0.18.1", "10.2.1", "7.9.1", "1.0.3", "0.1.0 (six-level presets v3)")
    profiles = [(e, v, {"optipng":"file-to-file", "zopflipng":"png-memory-to-png"}.get(e,"pixels-to-png"))
                for e,v in zip(PRESETS,versions) if e in encoders]
    images = [(r["path"],r["group"],r["size"],r["width"],r["height"],r["color_type"],r["depth"],r["adam7"]) for r in rows]
    try:
        lockfile = Path(str(args.database) + ".lock").open("a+b")
        fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (FileNotFoundError, BlockingIOError) as exc:
        parser.error(f"cannot lock {args.database}: {exc}")
    db = sqlite3.connect(args.database)
    legacy = False
    if db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] and not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='run'").fetchone():
        parser.error("existing database does not contain a benchmark run")
    if db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]:
        legacy = "repeat_max_mb" not in {column[1] for column in db.execute("PRAGMA table_info(run)")}
        if legacy and args.repeat_max_mb is not None:
            parser.error("legacy databases resume with their original repeat policy")
        original_workers, default_repeats = db.execute("SELECT workers,repeats FROM run").fetchone()
        expected = (*run_info[:4], original_workers, default_repeats, *run_info[6:])
        if (db.execute("SELECT * FROM run").fetchall() != [expected if legacy else (*expected, repeat_max_mb)]
                or set(db.execute("SELECT * FROM images")) != set(images)):
            parser.error("run conditions or image selection differ from the saved run")
        if "workers" not in {column[1] for column in db.execute("PRAGMA table_info(measurements)")}:
            db.execute(f"ALTER TABLE measurements ADD COLUMN workers INTEGER NOT NULL DEFAULT {int(original_workers)}")
    else:
        db.executescript("""
        BEGIN;
        CREATE TABLE run(corpus TEXT, os TEXT, arch TEXT, cpu TEXT, workers INTEGER, repeats INTEGER, decoder TEXT, rustc TEXT, repeat_max_mb INTEGER);
        CREATE TABLE images(path TEXT PRIMARY KEY, category TEXT, bytes INTEGER, width INTEGER, height INTEGER, color INTEGER, depth INTEGER, adam7 INTEGER);
        CREATE TABLE profiles(encoder TEXT PRIMARY KEY, version TEXT, boundary TEXT);
        CREATE TABLE measurements(path TEXT, encoder TEXT, preset TEXT, repeat INTEGER, status TEXT, error TEXT,
            encode_ns INTEGER, decode_ns INTEGER, png_bytes INTEGER, idat_bytes INTEGER, color INTEGER, depth INTEGER,
            adam7 INTEGER, filters BLOB, workers INTEGER NOT NULL, PRIMARY KEY(path, encoder, preset));
        CREATE TABLE attempts(path TEXT, encoder TEXT, preset TEXT, repeat INTEGER, error TEXT,
            PRIMARY KEY(path, encoder, preset, repeat)) WITHOUT ROWID;
    """)
        db.execute("INSERT INTO run VALUES (?,?,?,?,?,?,?,?,?)", (*run_info, repeat_max_mb))
        db.executemany("INSERT INTO images VALUES (?,?,?,?,?,?,?,?)", images)
    old_profile = db.execute("SELECT version FROM profiles WHERE encoder='lastpng'").fetchone()
    if "lastpng" in encoders and old_profile in (("0.1.0",), ("0.1.0 (five-level presets v2)",)):
        with db:
            for table in (("measurements",) if legacy else ("measurements", "attempts")):
                if old_profile == ("0.1.0",):
                    db.execute(f"UPDATE {table} SET preset='retired-' || preset WHERE encoder='lastpng' AND preset IN ('1','2')")
                    db.execute(f"UPDATE {table} SET preset='1' WHERE encoder='lastpng' AND preset='0'")
                db.execute(f"UPDATE {table} SET preset='retired-5' WHERE encoder='lastpng' AND preset='5'")
            db.execute("UPDATE profiles SET version=? WHERE encoder='lastpng'", (versions[-1],))
    saved = {row[0]: row for row in db.execute("SELECT * FROM profiles")}
    for profile in profiles:
        if profile[0] in saved and saved[profile[0]] != profile:
            parser.error(f"{profile[0]} profile differs from the saved run")
    new_profiles = [p for p in profiles if p[0] not in saved]
    if new_profiles:
        with db:
            db.executemany("INSERT INTO profiles VALUES (?,?,?)", new_profiles)
            record_linkage(db, ffi, [p[0] for p in new_profiles])
    rows = [r for r in rows if r["width"] * r["height"] >= args.min_pixels
            and (args.raw_bytes_below is None or pixel_bytes(r) < args.raw_bytes_below)]
    db.execute("""CREATE TABLE IF NOT EXISTS repeat_overrides(
        path TEXT, encoder TEXT, preset TEXT, repeats INTEGER NOT NULL,
        PRIMARY KEY(path,encoder,preset)) WITHOUT ROWID""")
    if args.overwrite:
        keys = [(r["path"], e, p) for r in rows for e, presets in encoders.items() for p in presets]
        with db:
            db.executemany("DELETE FROM measurements WHERE path=? AND encoder=? AND preset=?", keys)
            if not legacy:
                db.executemany("DELETE FROM attempts WHERE path=? AND encoder=? AND preset=?", keys)
            repeats = args.repeats or 2
            if repeats == default_repeats:
                db.executemany("DELETE FROM repeat_overrides WHERE path=? AND encoder=? AND preset=?", keys)
            else:
                db.executemany("INSERT OR REPLACE INTO repeat_overrides VALUES (?,?,?,?)",
                               ((*key, repeats) for key in keys))
    overrides = {(path, encoder, preset): count for path, encoder, preset, count
                 in db.execute("SELECT path,encoder,preset,repeats FROM repeat_overrides")}
    observations = (db.execute("SELECT path,encoder,preset,repeat,status='ok' FROM measurements") if legacy else
                    db.execute("SELECT path,encoder,preset,repeat,error IS NULL FROM attempts"))
    started = set()
    complete = set()
    for path, encoder, preset, repeat, ok in observations:
        started.add((path, encoder, preset))
        if ok:
            complete.add((path, encoder, preset, repeat))
    selected_paths = {r["path"] for r in rows}
    complete = {job for job in complete if job[0] in selected_paths and job[2] in encoders.get(job[1], ())}
    jobs = []
    new_overrides = []
    for row in rows:
        allow_repeats = legacy or pixel_bytes(row) <= repeat_max_mb * 1_000_000
        for encoder, presets in encoders.items():
            for preset in presets:
                key = (row["path"], encoder, preset)
                repeats = overrides.get(key, default_repeats)
                if allow_repeats and args.repeats is not None and args.repeats != repeats:
                    if key in started or key in overrides:
                        parser.error("repeat count differs for selected measurements; omit --repeats to resume or use --overwrite")
                    repeats = args.repeats
                    new_overrides.append((*key, repeats))
                for repeat in range(1, (repeats if allow_repeats else 1) + 1):
                    job = (row["path"], encoder, preset, repeat)
                    if job not in complete:
                        jobs.append(job)
    with db:
        db.executemany("INSERT INTO repeat_overrides VALUES (?,?,?,?)", new_overrides)
    rng = random.Random(71)
    rng.shuffle(jobs)
    print(f"{len(jobs)} pending measurements", flush=True)
    stopped = 0
    def request_stop(signum, frame):
        nonlocal stopped
        stopped = signum
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    errors = 0
    written = 0
    # Only short, read-only encodes share input buffers. Other adapters keep
    # their original single-attempt lifetime and interruption granularity.
    by_path = {}
    batches = []
    for job in jobs:
        if ((job[1] == "lastpng" and job[2] in ("1", "2")) or
                (job[1] == "rust-png" and job[2] in ("fastest", "fast"))):
            by_path.setdefault(job[0], []).append(job)
        else:
            batches.append([job])
    for group in by_path.values():
        batches.extend(group[i:i+4] for i in range(0, len(group), 4))
    rng.shuffle(batches)
    pending = iter(batches)
    def run_batch(batch):
        worker.shared = len(batch) > 1
        worker.source = worker.reference = ffi.NULL
        results = []
        try:
            for job in batch:
                if stopped:
                    break
                results.append(run_one(job, verify_png, encode_png, inflate if rust else None))
            return results
        finally:
            if worker.source != ffi.NULL:
                rust.free_source(worker.source)
            if worker.reference != ffi.NULL:
                decoder.free_reference(worker.reference)
            if len(worker.scratch) > 2_000_000:
                worker.scratch = bytearray()
    with (tempfile.TemporaryDirectory() as tmp,
          ThreadPoolExecutor(args.workers, initializer=init_worker) as pool,
          tqdm(total=len(complete) + len(jobs), initial=len(complete), unit="obs",
               desc="Measurements", smoothing=0.03) as progress):
        futures = set()
        buffered = []
        deadline = 0
        while True:
            while not stopped and len(futures) < args.workers:
                job = next(pending, None)
                if job is None:
                    break
                futures.add(pool.submit(run_batch, job))
            timeout = max(0, deadline - monotonic()) if buffered else None
            done, futures = wait(futures, timeout=timeout, return_when=FIRST_COMPLETED)
            for future in done:
                for result in future.result():
                    if not buffered:
                        deadline = monotonic() + 0.25
                    buffered.append(result)
                    if result[4] != "ok":
                        errors += 1
                        progress.write(str(result[:6]))
            if buffered and (len(buffered) >= 32 or monotonic() >= deadline or not futures):
                with db:
                    for result in buffered:
                        if legacy:
                            db.execute("INSERT OR REPLACE INTO measurements VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (*result, args.workers))
                        else:
                            save_observation(db, result, args.workers)
                written += len(buffered)
                progress.update(len(buffered))
                buffered.clear()
            if not done and not futures:
                break
    db.close()
    lockfile.close()
    print(f"{len(rows)} images, {written} measurements written, {errors} errors")
    return 128 + stopped if stopped else bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())
