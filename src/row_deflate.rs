unsafe extern "C" {
    fn lastpng_row_bound(len: usize) -> usize;
    fn lastpng_compress_rows(
        src: *const u8,
        len: usize,
        stride: usize,
        dst: *mut u8,
        capacity: usize,
    ) -> usize;
}

pub(super) fn compress(filtered: &[u8], row_bytes: usize) -> Result<Vec<u8>, &'static str> {
    // The bound is computed for this exact input length. Both slices stay
    // alive for the synchronous call, and C owns its per-call compressor.
    let mut output = vec![0; unsafe { lastpng_row_bound(filtered.len()) }];
    let len = unsafe {
        lastpng_compress_rows(
            filtered.as_ptr(),
            filtered.len(),
            row_bytes,
            output.as_mut_ptr(),
            output.len(),
        )
    };
    if len == 0 {
        return Err("level 5 DEFLATE compression failed");
    }
    output.truncate(len);
    Ok(output)
}
