use std::{env, fs, path::Path};

fn main() {
    println!("cargo:rerun-if-changed=Cargo.lock");
    let manifest = env::var("CARGO_MANIFEST_DIR").unwrap();
    let lock = fs::read_to_string(Path::new(&manifest).join("Cargo.lock")).unwrap();
    for (package, variable) in [
        ("png", "BENCH_PNG_VERSION"),
        ("oxipng", "BENCH_OXIPNG_VERSION"),
        ("lastpng", "BENCH_LASTPNG_VERSION"),
        ("jixel", "BENCH_JIXEL_VERSION"),
    ] {
        let name = format!("name = \"{package}\"");
        let entries: Vec<_> = lock
            .split("[[package]]")
            .filter(|entry| entry.lines().any(|line| line == name))
            .collect();
        assert_eq!(entries.len(), 1, "expected one locked version of {package}");
        let version = entries[0]
            .lines()
            .find_map(|line| line.strip_prefix("version = \"")?.strip_suffix('"'))
            .unwrap();
        println!("cargo:rustc-env={variable}={version}");
    }
}
