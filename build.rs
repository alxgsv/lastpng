fn main() {
    println!("cargo:rerun-if-changed=native/row_deflate.c");
    println!("cargo:rerun-if-changed=vendor/libdeflate");
    cc::Build::new()
        .file("native/row_deflate.c")
        .warnings(false)
        .compile("lastpng_row_deflate");
}
