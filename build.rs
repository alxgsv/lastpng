fn main() {
    println!("cargo:rerun-if-changed=native/row_deflate.c");
    println!("cargo:rerun-if-changed=native/row_predict.h");
    println!("cargo:rerun-if-changed=native/row_model.h");
    println!("cargo:rerun-if-changed=vendor/libdeflate");
    cc::Build::new()
        .file("native/row_deflate.c")
        .file("vendor/libdeflate/lib/adler32.c")
        .file("vendor/libdeflate/lib/arm/cpu_features.c")
        .file("vendor/libdeflate/lib/x86/cpu_features.c")
        .define("libdeflate_adler32", "lastpng_adler32")
        .define("libdeflate_arm_cpu_features", "lastpng_arm_cpu_features")
        .define(
            "libdeflate_init_arm_cpu_features",
            "lastpng_init_arm_cpu_features",
        )
        .define("libdeflate_x86_cpu_features", "lastpng_x86_cpu_features")
        .define(
            "libdeflate_init_x86_cpu_features",
            "lastpng_init_x86_cpu_features",
        )
        .warnings(false)
        .compile("lastpng_row_deflate");
}
