use std::{ffi::c_void, ptr::NonNull};

unsafe extern "C" {
    fn lastpng_model_zlib(
        pixels: *const u8,
        bytes: usize,
        height: usize,
        bpp: std::ffi::c_uint,
        hidden_rgb: bool,
        out: *mut u8,
        capacity: usize,
        weights: *const f32,
        header: *const f32,
        colors: *const f32,
    ) -> usize;
    #[cfg(test)]
    fn lastpng_predict_zlib(
        pixels: *const u8,
        bytes: usize,
        height: usize,
        bpp: std::ffi::c_uint,
        hidden_rgb: bool,
        out: *mut u8,
        capacity: usize,
    ) -> usize;
    fn lastpng_adler32(initial: u32, src: *const u8, len: usize) -> u32;
    fn lastpng_alloc_compressor(effort: std::ffi::c_int) -> *mut c_void;
    fn lastpng_free_compressor(compressor: *mut c_void);
    fn lastpng_probe_size(compressor: *mut c_void, src: *const u8, len: usize) -> usize;
    fn lastpng_row_bound(len: usize) -> usize;
    fn lastpng_compress_rows(
        effort: std::ffi::c_int,
        src: *const u8,
        len: usize,
        stride: usize,
        dst: *mut u8,
        capacity: usize,
    ) -> usize;
}

pub(super) fn adler32(data: &[u8]) -> u32 {
    unsafe { lastpng_adler32(1, data.as_ptr(), data.len()) }
}

#[cfg(test)]
pub(super) fn predict(pixels: &[u8], stride: usize, bpp: usize, rgba8: bool) -> Option<Vec<u8>> {
    let height = pixels.len() / stride;
    let size = pixels.len().checked_add(height)?;
    let hidden = rgba8 && pixels.chunks_exact(4).any(|p| p[3] == 0);
    let mut output = vec![0; unsafe { lastpng_row_bound(size) }];
    let n = unsafe {
        lastpng_predict_zlib(
            pixels.as_ptr(),
            stride,
            height,
            bpp as _,
            hidden,
            output.as_mut_ptr(),
            output.len(),
        )
    };
    if n == 0 {
        return None;
    }
    output.truncate(n);
    Some(output)
}

pub(super) fn model(
    image: &crate::Image<'_>,
    source: &crate::Image<'_>,
    stride: usize,
    bpp: usize,
) -> Option<Vec<u8>> {
    let height = image.height as usize;
    let size = image.pixels.len().checked_add(height)?;
    if size > i32::MAX as usize {
        return None;
    }
    let (header, colors) = crate::row_model::color_features(image, stride)?;
    let mut inputs = [0.0; 20];
    inputs[..18].copy_from_slice(&header);
    if image.depth == crate::BitDepth::Eight
        && matches!(image.color, crate::ColorType::Rgb | crate::ColorType::Rgba)
    {
        inputs[18..].copy_from_slice(&crate::row_model::pair_margins(source, bpp));
    }
    let mut output = vec![0; unsafe { lastpng_row_bound(size) }];
    let n = unsafe {
        lastpng_model_zlib(
            image.pixels.as_ptr(),
            stride,
            height,
            bpp as _,
            image.color == crate::ColorType::Rgba
                && image.depth == crate::BitDepth::Eight
                && image.pixels.chunks_exact(4).any(|p| p[3] == 0),
            output.as_mut_ptr(),
            output.len(),
            crate::row_model::WEIGHTS.as_ptr(),
            inputs.as_ptr(),
            colors.as_ptr().cast(),
        )
    };
    if n == 0 {
        return None;
    }
    output.truncate(n);
    Some(output)
}

pub(super) struct FilterProbe {
    compressor: NonNull<c_void>,
}

impl FilterProbe {
    pub(super) fn new() -> Option<Self> {
        let compressor = NonNull::new(unsafe { lastpng_alloc_compressor(2) })?;
        Some(Self { compressor })
    }

    pub(super) fn compressed_size(&mut self, band: &[u8]) -> usize {
        unsafe { lastpng_probe_size(self.compressor.as_ptr(), band.as_ptr(), band.len()) }
    }
}

impl Drop for FilterProbe {
    fn drop(&mut self) {
        unsafe { lastpng_free_compressor(self.compressor.as_ptr()) }
    }
}

pub(super) fn compress(
    filtered: &[u8],
    row_bytes: usize,
    effort: i32,
) -> Result<Vec<u8>, &'static str> {
    // The bound is computed for this exact input length. Both slices stay
    // alive for the synchronous call, and C owns its per-call compressor.
    let mut output = vec![0; unsafe { lastpng_row_bound(filtered.len()) }];
    let len = unsafe {
        lastpng_compress_rows(
            effort,
            filtered.as_ptr(),
            filtered.len(),
            row_bytes,
            output.as_mut_ptr(),
            output.len(),
        )
    };
    if len == 0 {
        return Err("DEFLATE compression failed");
    }
    output.truncate(len);
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::{FilterProbe, compress};

    #[test]
    fn probe_size_matches_written_stream() {
        let mut probe = FilterProbe::new().unwrap();
        let mut state = 219_u32;
        let noise: Vec<_> = (0..196_608)
            .map(|_| {
                state = state.wrapping_mul(1664525).wrapping_add(1013904223);
                (state >> 24) as u8
            })
            .collect();
        let mut mixed = noise.clone();
        mixed[32_768..65_536].fill(0);
        for len in [0, 1, 47, 48, 256, 16_384, 65_535, 65_536, noise.len()] {
            for data in [&noise[..len], &mixed[..len]] {
                assert_eq!(
                    probe.compressed_size(data),
                    compress(data, 0, 2).unwrap().len()
                );
            }
        }
    }

    #[test]
    fn mixed_rows_round_trip_across_the_deflate_window() {
        for stride in [257, 32767, 32768, 32769] {
            let mut state = 13_u32;
            let mut input = Vec::new();
            for row in 0..24 {
                for x in 0..stride {
                    state = state.wrapping_mul(1664525).wrapping_add(1013904223);
                    let byte = match row % 6 {
                        1 | 2 if x % 509 != 0 => input[input.len() - stride],
                        3 | 4 => (x % 11) as u8,
                        _ => (state >> 24) as u8,
                    };
                    input.push(byte);
                }
            }
            for effort in [5, 8, 10] {
                let stream = compress(&input, stride, effort).unwrap();
                let decoded =
                    miniz_oxide::inflate::decompress_to_vec_zlib_with_limit(&stream, input.len())
                        .unwrap();
                assert_eq!(decoded, input);
            }
        }
    }
}
