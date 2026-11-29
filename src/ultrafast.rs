//! Low-latency DEFLATE for filtered scanlines, with distance-one zero runs.
use std::mem::MaybeUninit;

// The pretrained tree and its serialized header come from fdeflate 0.3.7.
// See vendor/fdeflate-LICENSE-MIT.
const HEADER: [u8; 54] = [
    120, 1, 237, 192, 3, 160, 36, 89, 150, 198, 241, 255, 119, 238, 141, 200, 204, 167, 114, 75,
    99, 174, 109, 219, 182, 109, 219, 182, 109, 219, 182, 109, 105, 140, 158, 150, 74, 175, 158,
    50, 51, 34, 238, 249, 118, 183, 106, 122, 166, 135, 59, 107, 213, 15,
];
const HUFFMAN_LENGTHS: [u8; 286] = [
    2, 3, 4, 5, 5, 6, 6, 7, 7, 7, 8, 8, 8, 8, 8, 9, 9, 9, 9, 9, 9, 9, 10, 10, 10, 10, 10, 10, 10,
    10, 10, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 11, 11, 11, 11, 11, 11, 11,
    11, 11, 11, 10, 11, 10, 10, 10, 10, 10, 10, 10, 10, 10, 9, 9, 9, 9, 9, 8, 9, 8, 8, 8, 8, 8, 7,
    7, 7, 6, 6, 6, 5, 4, 3, 12, 12, 12, 9, 9, 11, 10, 11, 11, 10, 11, 11, 11, 11, 11, 11, 12, 11,
    12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 9,
];

const CODES: [u16; 286] = {
    let mut counts = [0u16; 13];
    let mut i = 0;
    while i < 286 {
        counts[HUFFMAN_LENGTHS[i] as usize] += 1;
        i += 1;
    }
    let mut next = [0u16; 13];
    i = 1;
    while i <= 12 {
        next[i] = (next[i - 1] + counts[i - 1]) << 1;
        i += 1;
    }
    let mut codes = [0; 286];
    i = 0;
    while i < 286 {
        let n = HUFFMAN_LENGTHS[i] as usize;
        codes[i] = next[n].reverse_bits() >> (16 - n);
        next[n] += 1;
        i += 1;
    }
    codes
};

// Each entry packs two little-endian literal codes and their total bit count.
static PAIRS: [u32; 65536] = {
    let mut pairs = [0; 65536];
    let mut i = 0;
    while i < pairs.len() {
        let a = i & 255;
        let b = i >> 8;
        pairs[i] = CODES[a] as u32
            | ((CODES[b] as u32) << HUFFMAN_LENGTHS[a])
            | (((HUFFMAN_LENGTHS[a] + HUFFMAN_LENGTHS[b]) as u32) << 24);
        i += 1;
    }
    pairs
};

struct Bits<'a> {
    dst: &'a mut [MaybeUninit<u8>],
    used: usize,
    pending: u64,
    count: u32,
}

impl Bits<'_> {
    #[inline(always)]
    fn put(&mut self, value: u64, n: u32) {
        let bits = self.pending | (value << self.count);
        self.dst[self.used..self.used + 8]
            .copy_from_slice(&bits.to_le_bytes().map(MaybeUninit::new));
        let total = self.count + n;
        self.used += (total / 8) as usize;
        self.count = total % 8;
        self.pending = bits >> (total & !7);
    }

    fn symbol(&mut self, symbol: usize) {
        self.put(CODES[symbol] as u64, HUFFMAN_LENGTHS[symbol] as u32);
    }

    fn zeros(&mut self, mut n: usize) {
        self.symbol(0);
        n -= 1;
        while n >= 258 {
            self.put(CODES[285] as u64, HUFFMAN_LENGTHS[285] as u32 + 1);
            n -= 258;
        }
        if n <= 4 {
            self.put(0, n as u32 * HUFFMAN_LENGTHS[0] as u32);
            return;
        }
        let x = n - 3;
        let extra = x.ilog2().saturating_sub(2);
        let symbol = if n <= 10 {
            257 + x
        } else {
            257 + ((extra as usize + 1) << 2) + ((x >> extra) & 3)
        };
        let code =
            CODES[symbol] as u64 | (((x as u64) & ((1 << extra) - 1)) << HUFFMAN_LENGTHS[symbol]);
        self.put(code, HUFFMAN_LENGTHS[symbol] as u32 + extra + 1);
    }

    fn literals(&mut self, word: u32) {
        let lo = PAIRS[word as u16 as usize];
        let hi = PAIRS[(word >> 16) as usize];
        let bits = u64::from(lo & 0xffffff) | (u64::from(hi & 0xffffff) << (lo >> 24));
        self.put(bits, (lo >> 24) + (hi >> 24));
    }
}

pub(super) const BLOCK_BYTES: usize = 32768;

pub(super) struct Compressor {
    out: Vec<u8>,
    pending: u64,
    count: u32,
    adler: u32,
}

impl Compressor {
    pub(super) fn new(len: usize) -> Self {
        let mut out = Vec::with_capacity((len / 2).max(64));
        out.extend_from_slice(&HEADER[..53]);
        Self {
            out,
            pending: HEADER[53] as u64,
            count: 5,
            adler: 1,
        }
    }

    // All calls except the last end on a BLOCK_BYTES boundary so zero runs
    // and literal groups are identical to compressing the whole image.
    pub(super) fn write(&mut self, data: &[u8]) {
        self.adler = crate::row_deflate::adler32(self.adler, data);
        let out = &mut self.out;
        for chunk in data.chunks(BLOCK_BYTES) {
            let start = out.len();
            // Twelve bits per literal, plus enough space for the last wide store.
            out.reserve((chunk.len() * 3).div_ceil(2) + 16);
            let mut bits = Bits {
                dst: out.spare_capacity_mut(),
                used: 0,
                pending: self.pending,
                count: self.count,
            };
            let mut input = chunk;
            while input.len() >= 4 {
                let word = u32::from_le_bytes(input[..4].try_into().unwrap());
                if word == 0 {
                    let mut n = 4;
                    while n + 8 <= input.len() && input[n..n + 8] == [0; 8] {
                        n += 8;
                    }
                    while n < input.len() && input[n] == 0 {
                        n += 1;
                    }
                    bits.zeros(n);
                    input = &input[n..];
                } else {
                    bits.literals(word);
                    input = &input[4..];
                }
            }
            for &b in input {
                bits.symbol(b as usize);
            }
            self.pending = bits.pending;
            self.count = bits.count;
            let used = bits.used;
            // Each put initializes eight bytes at the cursor and advances by at most
            // six. Thus the entire committed prefix is initialized, with no gaps.
            unsafe { out.set_len(start + used) };
        }
    }

    pub(super) fn finish(mut self) -> Vec<u8> {
        let end = self.pending | ((CODES[256] as u64) << self.count);
        let bytes = (self.count + HUFFMAN_LENGTHS[256] as u32).div_ceil(8) as usize;
        self.out.extend_from_slice(&end.to_le_bytes()[..bytes]);
        self.out.extend_from_slice(&self.adler.to_be_bytes());
        self.out
    }
}

#[cfg(test)]
pub(super) fn compress(data: &[u8]) -> Vec<u8> {
    let mut compressor = Compressor::new(data.len());
    compressor.write(data);
    compressor.finish()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn literals_zero_runs_and_chunk_boundaries_round_trip() {
        let mut data = Vec::new();
        for pair in 0..=u16::MAX {
            data.extend_from_slice(&pair.to_le_bytes());
        }
        for n in 0..=521 {
            data.push(255);
            data.resize(data.len() + n, 0);
        }
        for n in [1, 2, 3, 4, 32767, 32768, 32769, data.len()] {
            let decoded =
                miniz_oxide::inflate::decompress_to_vec_zlib_with_limit(&compress(&data[..n]), n)
                    .unwrap();
            assert_eq!(decoded, data[..n]);
        }
    }
}
