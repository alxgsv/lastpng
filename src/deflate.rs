//! Branchable raw DEFLATE at libdeflate effort 1, for PNG filter trials.
use std::{ffi::c_void, ptr::NonNull};

unsafe extern "C" {
    fn lastpng_fork_alloc() -> *mut c_void;
    fn lastpng_fork_free(state: *mut c_void);
    fn lastpng_row_bound(len: usize) -> usize;
    fn lastpng_fork_prepare(
        state: *mut c_void,
        input: *const u8,
        len: usize,
        common: usize,
        output: *mut u8,
        capacity: usize,
    );
    fn lastpng_fork_finish(
        state: *mut c_void,
        input: *const u8,
        len: usize,
        output: *mut u8,
        capacity: usize,
        size_only: bool,
    ) -> usize;
}

/// Reusable workspace for sequential trials in one worker.
pub struct DeflateTrials {
    state: NonNull<c_void>,
    input: Vec<u8>,
    output: Vec<u8>,
}

impl DeflateTrials {
    pub fn new() -> Option<Self> {
        Some(Self {
            state: NonNull::new(unsafe { lastpng_fork_alloc() })?,
            input: Vec::new(),
            output: Vec::new(),
        })
    }

    /// Save the parse shared by all inputs consisting of `prefix` and exactly
    /// `suffix_len` bytes. Block splitting depends on that total length.
    /// Returns None if the required buffers cannot be allocated.
    pub fn checkpoint(
        &mut self,
        prefix: &[u8],
        suffix_len: usize,
    ) -> Option<DeflateCheckpoint<'_>> {
        let len = prefix.len().checked_add(suffix_len)?;
        self.input
            .try_reserve(len.saturating_sub(self.input.len()))
            .ok()?;
        let bound = unsafe { lastpng_row_bound(len) };
        self.output
            .try_reserve(bound.saturating_sub(self.output.len()))
            .ok()?;
        self.input.resize(len, 0);
        self.output.resize(bound, 0);
        self.input[..prefix.len()].copy_from_slice(prefix);
        unsafe {
            lastpng_fork_prepare(
                self.state.as_ptr(),
                self.input.as_ptr(),
                len,
                prefix.len(),
                self.output.as_mut_ptr(),
                bound,
            );
        }
        Some(DeflateCheckpoint {
            trials: self,
            common: prefix.len(),
        })
    }
}

impl Drop for DeflateTrials {
    fn drop(&mut self) {
        unsafe { lastpng_fork_free(self.state.as_ptr()) }
    }
}

/// Every continuation starts from the same saved state.
pub struct DeflateCheckpoint<'a> {
    trials: &'a mut DeflateTrials,
    common: usize,
}

impl DeflateCheckpoint<'_> {
    fn finish(&mut self, suffix: &[u8], size_only: bool) -> Option<usize> {
        let t = &mut self.trials;
        if suffix.len() != t.input.len() - self.common {
            return None;
        }
        t.input[self.common..].copy_from_slice(suffix);
        let n = unsafe {
            lastpng_fork_finish(
                t.state.as_ptr(),
                t.input.as_ptr(),
                t.input.len(),
                t.output.as_mut_ptr(),
                t.output.len(),
                size_only,
            )
        };
        (n != 0).then_some(n)
    }

    /// Exact raw DEFLATE length. Returns None for a suffix of the wrong length.
    pub fn compressed_size(&mut self, suffix: &[u8]) -> Option<usize> {
        self.finish(suffix, true)
    }

    /// Compress prefix and suffix into one raw DEFLATE stream.
    /// Returns None for a suffix of the wrong length.
    pub fn compress(&mut self, suffix: &[u8]) -> Option<&[u8]> {
        let n = self.finish(suffix, false)?;
        Some(&self.trials.output[..n])
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::row_deflate;

    #[test]
    fn branches_match_one_shot_across_match_window_and_block_boundaries() {
        let mut trials = DeflateTrials::new().unwrap();
        let mut state = 19_u32;
        let noise: Vec<u8> = (0..220_000)
            .map(|_| {
                state = state.wrapping_mul(1664525).wrapping_add(1013904223);
                (state >> 24) as u8
            })
            .collect();
        for (common, len) in [
            (0, 0),
            (0, 51),
            (25, 52),
            (262, 300),
            (263, 400),
            (264, 264),
            (1031, 1547),
            (4912, 6973),
            (32700, 32768),
            (32700, 32769),
            (65534, 65535),
            (65536, 70534),
            (65536, 70535),
            (147001, 210021),
        ] {
            for patterned in [false, true] {
                let prefix: Vec<_> = (0..common)
                    .map(|i| {
                        if patterned {
                            noise[(i % 8192) / 4]
                        } else {
                            noise[i]
                        }
                    })
                    .collect();
                let mut checkpoint = trials.checkpoint(&prefix, len - common).unwrap();
                assert!(checkpoint.compress(&vec![0; len - common + 1]).is_none());
                for variant in [0, 1, 2, 0] {
                    let suffix: Vec<_> = (common..len)
                        .map(|i| match variant {
                            0 => noise[i],
                            1 => 0,
                            _ => noise[(i % 8192) / 4],
                        })
                        .collect();
                    let input = [prefix.as_slice(), &suffix].concat();
                    let zlib = row_deflate::compress(&input, 0, 1).unwrap();
                    let raw = &zlib[2..zlib.len() - 4];
                    assert_eq!(checkpoint.compressed_size(&suffix), Some(raw.len()));
                    assert_eq!(checkpoint.compress(&suffix).unwrap(), raw);
                    assert_eq!(miniz_oxide::inflate::decompress_to_vec(raw).unwrap(), input);
                }
            }
        }
    }
}
