//! Encode packed, deinterlaced PNG samples. Multi-byte samples are big-endian.
pub use png::{BitDepth, ColorType};
use std::error::Error;
pub mod deflate;
mod palette;
mod row_deflate;
mod row_model;
mod tiny;
mod ultrafast;

#[derive(Clone, Copy)]
pub struct Image<'a> {
    pub width: u32,
    pub height: u32,
    pub color: ColorType,
    pub depth: BitDepth,
    pub pixels: &'a [u8],
    /// RGB triples for PLTE, if present.
    pub palette: Option<&'a [u8]>,
    /// PNG tRNS payload, if present.
    pub transparency: Option<&'a [u8]>,
}

#[derive(Clone, Copy)]
pub enum Level {
    Fastest,
    Fast,
    Balanced,
    High,
    Higher,
    MaxEffort,
}

// Compare exact horizontal and vertical matches in bounded windows. Runs of
// equal predictor bytes become zeros, the matches that fdeflate can encode.
fn prefer_sub(data: &[u8], stride: usize, height: usize, bpp: usize) -> bool {
    let mut horizontal = 0;
    let mut vertical = 0;
    let rows = height.min(8);
    for i in 0..rows {
        let y = (2 * i + 1) * height / (2 * rows);
        let row = &data[y * stride..][..stride];
        let start = bpp.min(stride) + (stride.saturating_sub(bpp + 32)) * i / rows;
        for x in start..(start + 32).min(stride) {
            horizontal += usize::from(row[x] == row[x - bpp]);
            let above = if y == 0 {
                0
            } else {
                data[(y - 1) * stride + x]
            };
            vertical += usize::from(row[x] == above);
        }
    }
    horizontal > vertical
}

// Fully transparent pixels may take the RGB predicted by the selected filter.
// Their three residuals then become zero. Refilter visible neighbours against
// the reconstructed row so every visible sample keeps its original value.
fn filter_transparent_rgb(pixels: &[u8], stride: usize, filtered: &mut [u8]) {
    let Some(first) = pixels.chunks_exact(4).position(|p| p[3] == 0) else {
        return;
    };
    let start_row = first * 4 / stride;
    let mut above = vec![0; stride];
    if start_row > 0 {
        above.copy_from_slice(&pixels[(start_row - 1) * stride..start_row * stride]);
    }
    let mut row = vec![0; stride];
    for (raw, out) in pixels[start_row * stride..]
        .chunks_exact(stride)
        .zip(filtered[start_row * (stride + 1)..].chunks_exact_mut(stride + 1))
    {
        row.copy_from_slice(raw);
        let filter = out[0];
        let mut apply = |predict: fn(u8, u8, u8) -> u8| {
            for x in (0..stride).step_by(4) {
                let hidden = raw[x + 3] == 0;
                if !hidden
                    && (x == 0 || raw[x - 1] != 0)
                    && above[x + 3] != 0
                    && (x == 0 || above[x - 1] != 0)
                {
                    continue;
                }
                for i in x..x + 3 {
                    let left = if x == 0 { 0 } else { row[i - 4] };
                    let corner = if x == 0 { 0 } else { above[i - 4] };
                    let prediction = predict(left, above[i], corner);
                    if hidden {
                        row[i] = prediction;
                    }
                    out[i + 1] = row[i].wrapping_sub(prediction);
                }
            }
        };
        match filter {
            0 => apply(|_, _, _| 0),
            1 => apply(|l, _, _| l),
            2 => apply(|_, a, _| a),
            3 => apply(|l, a, _| ((l as u16 + a as u16) / 2) as u8),
            4 => apply(paeth),
            _ => unreachable!(),
        }
        std::mem::swap(&mut row, &mut above);
    }
}

fn paeth(a: u8, b: u8, c: u8) -> u8 {
    let da = (b as i16 - c as i16).abs();
    let db = (a as i16 - c as i16).abs();
    let dc = (a as i16 + b as i16 - 2 * c as i16).abs();
    if da <= db && da <= dc {
        a
    } else if db <= dc {
        b
    } else {
        c
    }
}

fn fixed_rows<'a>(
    data: &'a [u8],
    stride: usize,
    bpp: usize,
    filter: u8,
    mut above: Option<&'a [u8]>,
) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + data.len() / stride);
    for row in data.chunks_exact(stride) {
        out.push(filter);
        match filter {
            0 => out.extend_from_slice(row),
            1 => {
                let first = bpp.min(stride);
                out.extend_from_slice(&row[..first]);
                out.extend(
                    row[first..]
                        .iter()
                        .zip(row)
                        .map(|(v, a)| v.wrapping_sub(*a)),
                );
            }
            2 => match above {
                Some(prev) => out.extend(row.iter().zip(prev).map(|(v, b)| v.wrapping_sub(*b))),
                None => out.extend_from_slice(row),
            },
            _ => unreachable!(),
        }
        above = Some(row);
    }
    out
}

fn bigram_rows<'a>(data: &'a [u8], stride: usize, bpp: usize, mut prev: &'a [u8]) -> Vec<u8> {
    let mut output = Vec::with_capacity(data.len() + data.len() / stride);
    // A new generation counts each adjacent byte pair once per filter and row.
    let mut seen = vec![0u16; 65_536];
    let mut generation = 0u16;
    let mut best = vec![0; stride + 1];
    let mut candidate = vec![0; stride + 1];
    for row in data.chunks_exact(stride) {
        if row == prev {
            output.push(2);
            output.resize(output.len() + stride, 0);
        } else {
            let mut min = usize::MAX;
            for filter in 0..5u8 {
                if generation == u16::MAX {
                    seen.fill(0);
                    generation = 0;
                }
                generation += 1;
                candidate[0] = filter;
                let dst = &mut candidate[1..];
                let prefix = bpp.min(stride);
                match filter {
                    0 => dst.copy_from_slice(row),
                    1 => {
                        dst[..prefix].copy_from_slice(&row[..prefix]);
                        for ((out, &v), &a) in dst[prefix..].iter_mut().zip(&row[prefix..]).zip(row)
                        {
                            *out = v.wrapping_sub(a);
                        }
                    }
                    2 => {
                        for ((out, &v), &b) in dst.iter_mut().zip(row).zip(prev) {
                            *out = v.wrapping_sub(b);
                        }
                    }
                    3 => {
                        for x in 0..prefix {
                            dst[x] = row[x].wrapping_sub(prev[x] / 2);
                        }
                        for x in prefix..stride {
                            dst[x] = row[x]
                                .wrapping_sub(((row[x - bpp] as u16 + prev[x] as u16) / 2) as u8);
                        }
                    }
                    _ => {
                        for x in 0..prefix {
                            dst[x] = row[x].wrapping_sub(prev[x]);
                        }
                        for x in prefix..stride {
                            dst[x] =
                                row[x].wrapping_sub(paeth(row[x - bpp], prev[x], prev[x - bpp]));
                        }
                    }
                }
                let mut count = 0;
                for pair in candidate.windows(2) {
                    let key = usize::from(u16::from_le_bytes([pair[0], pair[1]]));
                    if seen[key] != generation {
                        seen[key] = generation;
                        count += 1;
                        if count >= min {
                            break;
                        }
                    }
                }
                if count < min {
                    min = count;
                    std::mem::swap(&mut candidate, &mut best);
                }
            }
            output.extend_from_slice(&best);
        }
        prev = row;
    }
    output
}

fn probe_fixed(image: &Image<'_>, stride: usize, bpp: usize) -> Option<u8> {
    let height = image.height as usize;
    let budget = (image.pixels.len() / 24).clamp(2048, 16384);
    let rows = (budget / (stride + 1)).min(height / 4);
    if rows < 2 {
        return None;
    }
    let mut candidates = vec![(0, 0)];
    if image.depth as u8 >= 8 && image.color != ColorType::Indexed {
        candidates.push((
            if prefer_sub(image.pixels, stride, height, bpp) {
                1
            } else {
                2
            },
            0,
        ));
    }
    let mut probe = row_deflate::FilterProbe::new()?;
    for y in [height / 3, 2 * height / 3] {
        let at = y * stride;
        let band = &image.pixels[at..at + rows * stride];
        let above = &image.pixels[at - stride..at];
        let adaptive = filter_rows::<false>(band, stride, bpp, above);
        let base = probe.compressed_size(&adaptive);
        candidates.retain_mut(|(filter, total)| {
            let alt = fixed_rows(band, stride, bpp, *filter, Some(above));
            let other = probe.compressed_size(&alt);
            *total += other;
            other + (base * 3 / 100).max(16) < base
        });
        if candidates.is_empty() {
            return None;
        }
    }
    candidates
        .into_iter()
        .min_by_key(|&(_, total)| total)
        .map(|(filter, _)| filter)
}

fn refine_filters(
    image: &Image<'_>,
    stride: usize,
    bpp: usize,
    filtered: &mut Vec<u8>,
    level: Level,
) {
    let budget = if matches!(level, Level::High) {
        16_384
    } else {
        65_536
    };
    let row_len = stride + 1;
    let height = image.height as usize;
    let (bands, rows) = if filtered.len() <= budget {
        (1, height)
    } else {
        (3, budget / 3 / row_len)
    };
    if rows == 0 {
        return;
    }
    let Some(mut probe) = row_deflate::FilterProbe::new() else {
        return;
    };
    let mut current = 0;
    let mut none = 0;
    let starts = (0..bands).map(|band| {
        if bands == 1 {
            return 0;
        }
        ((2 * band + 1) as u64 * u64::from(image.height) / 6) as usize - rows / 2
    });
    for y in starts.clone() {
        let pixels = &image.pixels[y * stride..(y + rows) * stride];
        none += probe.compressed_size(&fixed_rows(pixels, stride, bpp, 0, None));
        current += probe.compressed_size(&filtered[y * row_len..(y + rows) * row_len]);
    }
    if none + (current / 50).max(16) < current {
        *filtered = fixed_rows(image.pixels, stride, bpp, 0, None);
        return;
    }
    if matches!(level, Level::High)
        || image.depth != BitDepth::Eight
        || !matches!(image.color, ColorType::Rgb | ColorType::Rgba)
    {
        return;
    }
    // Try Bigrams on mixed Up/Paeth images with few Average rows.
    let mut counts = [0; 5];
    for i in 0..32 {
        let y = (u64::from(image.height) * i / 32) as usize;
        counts[filtered[y * row_len] as usize] += 1;
    }
    if counts[2] < 8 || counts[4] < 8 || counts[3] > 2 {
        return;
    }
    let first_row = vec![0; stride];
    let mut bigrams = 0;
    for y in starts {
        let above = if y == 0 {
            &first_row
        } else {
            &image.pixels[(y - 1) * stride..y * stride]
        };
        let pixels = &image.pixels[y * stride..(y + rows) * stride];
        let candidate = bigram_rows(pixels, stride, bpp, above);
        bigrams += probe.compressed_size(&candidate);
        if bands == 1 && bigrams < current {
            *filtered = candidate;
            return;
        }
    }
    if bigrams < current {
        *filtered = bigram_rows(image.pixels, stride, bpp, &first_row);
    }
}

fn exact_scores(row: &[u8], prev: &[u8], bpp: usize) -> [u64; 5] {
    let mut total = [0; 5];
    let first = row.len().min(bpp);
    let zeros = [0; 8];
    for (data, above, left, upper_left) in [
        (
            &row[..first],
            &prev[..first],
            &zeros[..first],
            &zeros[..first],
        ),
        (
            &row[first..],
            &prev[first..],
            &row[..row.len() - first],
            &prev[..row.len() - first],
        ),
    ] {
        // Bounded u32 sums allow vectorization even when a full row needs u64.
        for (((data, above), left), upper_left) in data
            .chunks(32768)
            .zip(above.chunks(32768))
            .zip(left.chunks(32768))
            .zip(upper_left.chunks(32768))
        {
            let mut scores = [0u32; 5];
            for (((&v, &b), &a), &c) in data.iter().zip(above).zip(left).zip(upper_left) {
                let avg = ((a as u16 + b as u16) / 2) as u8;
                for (score, prediction) in scores.iter_mut().zip([0, a, b, paeth(a, b, c), avg]) {
                    *score += (v.wrapping_sub(prediction) as i8).unsigned_abs() as u32;
                }
            }
            for (acc, score) in total.iter_mut().zip(scores) {
                *acc += u64::from(score);
            }
        }
    }
    total
}

fn filter_rows<'a, const SAMPLED: bool>(
    data: &'a [u8],
    stride: usize,
    bpp: usize,
    mut prev: &'a [u8],
) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + data.len() / stride);
    for (y, row) in data.chunks_exact(stride).enumerate() {
        if row == prev {
            out.push(2);
            out.resize(out.len() + stride, 0);
        } else {
            let scores = if SAMPLED && stride > 128 {
                let mut total = [0; 5];
                // Move two pixel-aligned windows across the row over eight scanlines.
                for i in 0..2 {
                    let start = ((stride - 64) / bpp * (8 * i + y % 8) / 15) * bpp;
                    let scores =
                        exact_scores(&row[start..start + 64], &prev[start..start + 64], bpp);
                    for (sum, score) in total.iter_mut().zip(scores) {
                        *sum += score;
                    }
                }
                total
            } else {
                exact_scores(row, prev, bpp)
            };
            let best = (0..scores.len()).min_by_key(|&k| scores[k]).unwrap();
            out.push([0, 1, 2, 4, 3][best]);
            match best {
                0 => out.extend_from_slice(row),
                1 => {
                    let first = bpp.min(stride);
                    out.extend_from_slice(&row[..first]);
                    out.extend(
                        row[first..]
                            .iter()
                            .zip(row)
                            .map(|(v, a)| v.wrapping_sub(*a)),
                    );
                }
                2 => out.extend(row.iter().zip(prev).map(|(v, b)| v.wrapping_sub(*b))),
                3 => {
                    let first = bpp.min(stride);
                    out.extend((0..first).map(|x| row[x].wrapping_sub(prev[x])));
                    out.extend(
                        (first..stride).map(|x| {
                            row[x].wrapping_sub(paeth(row[x - bpp], prev[x], prev[x - bpp]))
                        }),
                    );
                }
                _ => out.extend((0..stride).map(|x| {
                    let a = x.checked_sub(bpp).map_or(0, |j| row[j]);
                    row[x].wrapping_sub(((a as u16 + prev[x] as u16) / 2) as u8)
                })),
            }
        }
        prev = row;
    }
    out
}

fn reduce(image: &Image<'_>) -> Option<(ColorType, BitDepth, Vec<u8>)> {
    if image.depth != BitDepth::Eight || image.transparency.is_some() {
        return None;
    }
    let data = image.pixels;
    match image.color {
        ColorType::Grayscale => {
            if !data.iter().all(|&v| v == 0 || v == 255) {
                return None;
            }
            let width = image.width as usize;
            let mut packed = Vec::with_capacity(width.div_ceil(8) * image.height as usize);
            for row in data.chunks_exact(width) {
                for group in row.chunks(8) {
                    let mut byte = 0;
                    for (i, v) in group.iter().enumerate() {
                        byte |= (v & 1) << (7 - i);
                    }
                    packed.push(byte);
                }
            }
            Some((ColorType::Grayscale, BitDepth::One, packed))
        }
        ColorType::Rgba | ColorType::Rgb => {
            let channels = image.color.samples();
            let pixels = data.chunks_exact(channels);
            if channels == 4 && !pixels.clone().all(|p| p[3] == 255) {
                return None;
            }
            if pixels.clone().all(|p| p[0] == p[1] && p[1] == p[2]) {
                return Some((
                    ColorType::Grayscale,
                    BitDepth::Eight,
                    pixels.map(|p| p[0]).collect(),
                ));
            }
            if channels == 4 {
                let mut rgb = Vec::with_capacity(pixels.len() * 3);
                for p in pixels {
                    rgb.extend_from_slice(&p[..3]);
                }
                return Some((ColorType::Rgb, BitDepth::Eight, rgb));
            }
            None
        }
        _ => None,
    }
}

fn transparent_rgb(image: &Image<'_>) -> Option<(Vec<u8>, [u8; 6])> {
    if image.color != ColorType::Rgba || image.depth != BitDepth::Eight {
        return None;
    }
    let mut gray_used = [false; 256];
    let mut transparent = false;
    for p in image.pixels.chunks_exact(4) {
        match p[3] {
            0 => transparent = true,
            255 if p[0] == p[1] && p[1] == p[2] => gray_used[p[0] as usize] = true,
            255 => (),
            _ => return None,
        }
    }
    if !transparent {
        return None;
    }
    let key = gray_used.iter().position(|&used| !used)? as u8;
    let replacement = [key; 3];
    let mut rgb = Vec::with_capacity(image.pixels.len() / 4 * 3);
    for p in image.pixels.chunks_exact(4) {
        rgb.extend_from_slice(if p[3] == 0 { &replacement } else { &p[..3] });
    }
    Some((rgb, [0, key, 0, key, 0, key]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn max_effort_uses_the_embedded_filters_on_mixed_rows() {
        let pixels: Vec<u8> = (0..32)
            .flat_map(|y| {
                (0..96).map(move |x| match y {
                    0..8 => (x * x + 7 * x * y + 31 * y) as u8,
                    8..16 => (x / 9 * 47) as u8,
                    16..24 => ((x % 5) * y) as u8,
                    _ => ((x / 3) * (y / 2)) as u8,
                })
            })
            .collect();
        let image = Image {
            width: 96,
            height: 32,
            color: ColorType::Grayscale,
            depth: BitDepth::Eight,
            pixels: &pixels,
            palette: None,
            transparency: None,
        };
        let png = encode(&image, Level::MaxEffort).unwrap();
        let mut idat = Vec::new();
        let mut chunks = &png[8..];
        while !chunks.is_empty() {
            let size = u32::from_be_bytes(chunks[..4].try_into().unwrap()) as usize;
            if &chunks[4..8] == b"IDAT" {
                idat.extend_from_slice(&chunks[8..8 + size]);
            }
            chunks = &chunks[12 + size..];
        }
        let rows = miniz_oxide::inflate::decompress_to_vec_zlib(&idat).unwrap();
        assert_eq!(idat, row_deflate::compress(&rows, 97, 11).unwrap());
        let filters: Vec<_> = rows.chunks_exact(97).map(|row| row[0]).collect();
        assert_eq!(
            filters,
            [
                0, 4, 0, 4, 0, 4, 0, 4, 1, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 1, 2,
                1, 2, 1, 2
            ]
        );
    }

    #[test]
    fn max_effort_preserves_alpha_and_visible_colors_on_mixed_rgba_rows() {
        let mut pixels = Vec::new();
        for y in 0..32 {
            for x in 0..96 {
                pixels.extend_from_slice(&[
                    x as u8,
                    y as u8,
                    (x * y) as u8,
                    [0, 127, 255][(x + y) % 3],
                ]);
            }
        }
        let png = encode(
            &Image {
                width: 96,
                height: 32,
                color: ColorType::Rgba,
                depth: BitDepth::Eight,
                pixels: &pixels,
                palette: None,
                transparency: None,
            },
            Level::MaxEffort,
        )
        .unwrap();
        let mut reader = png::Decoder::new(std::io::Cursor::new(&png))
            .read_info()
            .unwrap();
        let mut decoded = vec![0; reader.output_buffer_size().unwrap()];
        let info = reader.next_frame(&mut decoded).unwrap();
        assert_eq!(info.color_type, ColorType::Rgba);
        for (src, dst) in pixels.chunks_exact(4).zip(decoded.chunks_exact(4)) {
            assert_eq!(src[3], dst[3]);
            if src[3] != 0 {
                assert_eq!(src, dst);
            }
        }
    }

    #[test]
    fn experimental_search_uses_the_quarter_margin_row_filter_sequence() {
        let pixels: Vec<u8> = (0..24)
            .flat_map(|y| {
                (0..96).map(move |x| {
                    let value = if y % 3 == 2 {
                        x * y / 47
                    } else {
                        x / (1 + y % 4) * 47
                    };
                    (value + (x / 9) * (y / 5)) as u8
                })
            })
            .collect();
        let stream = row_deflate::predict(&pixels, 96, 2, false).unwrap();
        let mut png = Vec::new();
        let mut encoder = png::Encoder::new(&mut png, 48, 24);
        encoder.set_color(ColorType::Grayscale);
        encoder.set_depth(BitDepth::Sixteen);
        let mut writer = encoder.write_header().unwrap();
        writer.write_chunk(png::chunk::IDAT, &stream).unwrap();
        writer.finish().unwrap();

        let mut reader = png::Decoder::new(std::io::Cursor::new(&png))
            .read_info()
            .unwrap();
        let mut decoded = vec![0; reader.output_buffer_size().unwrap()];
        reader.next_frame(&mut decoded).unwrap();
        assert_eq!(decoded, pixels);
        let mut chunks = &png[8..];
        let mut idat = Vec::new();
        while !chunks.is_empty() {
            let size = u32::from_be_bytes(chunks[..4].try_into().unwrap()) as usize;
            if &chunks[4..8] == b"IDAT" {
                idat.extend_from_slice(&chunks[8..8 + size]);
            }
            chunks = &chunks[12 + size..];
        }
        let rows = miniz_oxide::inflate::decompress_to_vec_zlib(&idat).unwrap();
        let filters: Vec<_> = rows.chunks_exact(97).map(|row| row[0]).collect();
        // The full margin chooses None on the third row of this fixture.
        assert_eq!(filters, [1; 24]);
    }

    #[test]
    fn transparent_residuals_preserve_visible_neighbors_across_filters() {
        const WIDTH: usize = 6;
        const STRIDE: usize = WIDTH * 4;
        let mut raw = Vec::new();
        let mut filtered = Vec::new();
        for y in 0..6 {
            let filter = (y + 4) % 5;
            filtered.push(filter as u8);
            for x in 0..WIDTH {
                let n = (37 * x + 51 * y) as u8;
                let alpha = if y > 0 && (x + y) % 3 == 0 {
                    0
                } else if x % 2 == 0 {
                    128
                } else {
                    255
                };
                for byte in [n, n.wrapping_add(101), !n, alpha] {
                    let i = raw.len();
                    let left = if x > 0 { raw[i - 4] } else { 0 };
                    let above = if y > 0 { raw[i - STRIDE] } else { 0 };
                    let corner = if x > 0 && y > 0 {
                        raw[i - STRIDE - 4]
                    } else {
                        0
                    };
                    let pred = match filter {
                        0 => 0,
                        1 => left,
                        2 => above,
                        3 => ((left as u16 + above as u16) / 2) as u8,
                        _ => paeth(left, above, corner),
                    };
                    filtered.push(byte.wrapping_sub(pred));
                    raw.push(byte);
                }
            }
        }
        filter_transparent_rgb(&raw, STRIDE, &mut filtered);
        for (y, row) in raw.chunks_exact(STRIDE).enumerate() {
            for (x, p) in row.chunks_exact(4).enumerate() {
                if p[3] == 0 {
                    let i = y * (STRIDE + 1) + 1 + x * 4;
                    assert_eq!(&filtered[i..i + 3], &[0; 3]);
                }
            }
        }
        let mut png = Vec::new();
        let mut enc = png::Encoder::new(&mut png, WIDTH as u32, 6);
        enc.set_color(ColorType::Rgba);
        enc.set_depth(BitDepth::Eight);
        let mut writer = enc.write_header().unwrap();
        let compressed = row_deflate::compress(&filtered, STRIDE + 1, 5).unwrap();
        writer.write_chunk(png::chunk::IDAT, &compressed).unwrap();
        writer.finish().unwrap();
        let mut reader = png::Decoder::new(std::io::Cursor::new(png))
            .read_info()
            .unwrap();
        let mut decoded = vec![0; raw.len()];
        reader.next_frame(&mut decoded).unwrap();
        for (actual, original) in decoded.chunks_exact(4).zip(raw.chunks_exact(4)) {
            assert_eq!(actual[3], original[3]);
            if original[3] != 0 {
                assert_eq!(actual, original);
            }
        }
    }

    #[test]
    fn exact_filter_costs_match_scalar_at_pixel_and_chunk_boundaries() {
        let mut state = 1u32;
        let mut byte = || {
            state = state.wrapping_mul(1664525).wrapping_add(1013904223);
            (state >> 24) as u8
        };
        for bpp in [1usize, 2, 3, 4, 6, 8] {
            for len in [bpp, bpp * 3, bpp + 32768, bpp + 32769] {
                let row: Vec<_> = (0..len).map(|_| byte()).collect();
                let prev: Vec<_> = (0..len).map(|_| byte()).collect();
                let mut expected = [0u64; 5];
                for x in 0..len {
                    let a = x.checked_sub(bpp).map_or(0, |i| row[i]);
                    let b = prev[x];
                    let c = x.checked_sub(bpp).map_or(0, |i| prev[i]);
                    let avg = ((a as u16 + b as u16) / 2) as u8;
                    for (score, p) in expected.iter_mut().zip([0, a, b, paeth(a, b, c), avg]) {
                        *score += (row[x].wrapping_sub(p) as i8).unsigned_abs() as u64;
                    }
                }
                assert_eq!(exact_scores(&row, &prev, bpp), expected);
            }
        }
    }

    #[test]
    fn transparent_key_avoids_opaque_colors_and_preserves_partial_alpha() {
        let image = Image {
            width: 3,
            height: 1,
            color: ColorType::Rgba,
            depth: BitDepth::Eight,
            pixels: &[0, 0, 0, 255, 1, 1, 1, 0, 2, 2, 2, 255],
            palette: None,
            transparency: None,
        };
        let (pixels, key) = transparent_rgb(&image).unwrap();
        assert_eq!(pixels, [0, 0, 0, 1, 1, 1, 2, 2, 2]);
        assert_eq!(key, [0, 1, 0, 1, 0, 1]);
        assert!(
            transparent_rgb(&Image {
                width: 1,
                pixels: &[0, 0, 0, 254],
                ..image
            })
            .is_none()
        );
        let mut occupied: Vec<_> = (0..=255).flat_map(|v| [v, v, v, 255]).collect();
        occupied.extend([42, 42, 42, 0]);
        assert!(
            transparent_rgb(&Image {
                width: 257,
                pixels: &occupied,
                ..image
            })
            .is_none()
        );
    }
}

pub fn encode(image: &Image<'_>, level: Level) -> Result<Vec<u8>, Box<dyn Error>> {
    if image.width > i32::MAX as u32 || image.height > i32::MAX as u32 {
        return Err("PNG dimensions exceed the format limit".into());
    }
    let entries = image.palette.map_or(0, |p| p.len() / 3);
    if let Some(p) = image.palette {
        if entries == 0
            || entries > 256
            || entries * 3 != p.len()
            || matches!(
                image.color,
                ColorType::Grayscale | ColorType::GrayscaleAlpha
            )
        {
            return Err("invalid PLTE for the pixel format".into());
        }
    }
    if image.color == ColorType::Indexed && (entries == 0 || entries > (1 << image.depth as u8)) {
        return Err("indexed PNG requires a palette that fits its depth".into());
    }
    if let Some(t) = image.transparency {
        let valid = match image.color {
            ColorType::Indexed => !t.is_empty() && t.len() <= entries,
            ColorType::Grayscale => t.len() == 2,
            ColorType::Rgb => t.len() == 6,
            _ => false,
        };
        if !valid {
            return Err("invalid tRNS for the pixel format".into());
        }
    }
    let bits = image.color.samples() * image.depth as usize;
    let stride = usize::try_from((u64::from(image.width) * bits as u64).div_ceil(8))?;
    let height = image.height as usize;
    if stride == 0 || height == 0 || stride.checked_mul(height) != Some(image.pixels.len()) {
        return Err("pixel buffer does not match image dimensions".into());
    }
    let source = image;
    let reduced = reduce(image);
    let image = match &reduced {
        Some((color, depth, pixels)) => Image {
            color: *color,
            depth: *depth,
            pixels,
            palette: None,
            transparency: None,
            ..*image
        },
        None => *image,
    };
    let reduce_colors = !matches!(level, Level::Fastest);
    let indexed = if reduce_colors
        && !(matches!(level, Level::Fast) && image.color == ColorType::Grayscale)
    {
        palette::try_index(&image).or_else(|| {
            if matches!(level, Level::Higher | Level::MaxEffort) {
                palette::try_gray_background(&image)
            } else {
                None
            }
        })
    } else {
        None
    };
    let sorted = if (matches!(level, Level::Higher | Level::MaxEffort)
        && image.color != ColorType::Grayscale)
        || (matches!(level, Level::High) && image.color == ColorType::Indexed)
    {
        match &indexed {
            Some(p) if p.depth == BitDepth::Eight => {
                palette::sort_by_luma(&p.pixels, &p.colors, &p.alpha)
            }
            None if image.color == ColorType::Indexed && image.depth == BitDepth::Eight => {
                palette::sort_by_luma(
                    image.pixels,
                    image.palette.unwrap(),
                    image.transparency.unwrap_or_default(),
                )
            }
            _ => None,
        }
    } else {
        None
    };
    let indexed = sorted.or(indexed);
    let keyed = if reduce_colors && indexed.is_none() {
        transparent_rgb(&image)
    } else {
        None
    };
    let image = match &indexed {
        Some(p) => Image {
            pixels: &p.pixels,
            color: ColorType::Indexed,
            depth: p.depth,
            palette: Some(&p.colors),
            transparency: if p.alpha.is_empty() {
                None
            } else {
                Some(&p.alpha)
            },
            ..image
        },
        None => match &keyed {
            Some((pixels, key)) => Image {
                color: ColorType::Rgb,
                pixels,
                transparency: Some(key),
                ..image
            },
            None => image,
        },
    };
    let stride = image.pixels.len() / height;
    let bpp = (image.color.samples() * image.depth as usize).div_ceil(8);
    let mut out = Vec::new();
    let mut enc = png::Encoder::new(&mut out, image.width, image.height);
    enc.set_color(image.color);
    enc.set_depth(image.depth);
    if let Some(p) = image.palette {
        enc.set_palette(p);
    }
    if let Some(t) = image.transparency {
        enc.set_trns(t);
    }
    let use_none =
        image.color == ColorType::Indexed && matches!(image.depth, BitDepth::Two | BitDepth::Four);
    let predicted = if matches!(level, Level::MaxEffort) && !use_none {
        row_deflate::model(&image, source, stride, bpp)
    } else {
        None
    };
    let compressed = if let Some(stream) = predicted {
        stream
    } else {
        match level {
            Level::Fastest => {
                let filter = if prefer_sub(image.pixels, stride, height, bpp) {
                    1
                } else {
                    2
                };
                let filtered = fixed_rows(image.pixels, stride, bpp, filter, None);
                ultrafast::compress(&filtered)
            }
            Level::Fast => {
                let filtered = filter_rows::<true>(image.pixels, stride, bpp, &vec![0; stride]);
                if filtered.len() <= 512 {
                    tiny::compress(&filtered, stride + 1, bpp)
                } else {
                    ultrafast::compress(&filtered)
                }
            }
            Level::Balanced | Level::High | Level::Higher | Level::MaxEffort => {
                let fixed = if use_none {
                    Some(0)
                } else {
                    probe_fixed(&image, stride, bpp)
                };
                let mut filtered = match fixed {
                    Some(filter) => fixed_rows(image.pixels, stride, bpp, filter, None),
                    None => filter_rows::<false>(image.pixels, stride, bpp, &vec![0; stride]),
                };
                if !matches!(level, Level::Balanced) && fixed != Some(0) {
                    refine_filters(&image, stride, bpp, &mut filtered, level);
                }
                if !matches!(level, Level::Balanced)
                    && image.color == ColorType::Rgba
                    && image.depth == BitDepth::Eight
                {
                    filter_transparent_rgb(image.pixels, stride, &mut filtered);
                }
                let effort = match level {
                    Level::Balanced => 5,
                    Level::High => 8,
                    Level::MaxEffort => 11,
                    _ => 10,
                };
                row_deflate::compress(&filtered, stride + 1, effort)?
            }
        }
    };
    let mut writer = enc.write_header()?;
    for chunk in compressed.chunks(i32::MAX as usize) {
        writer.write_chunk(png::chunk::IDAT, chunk)?;
    }
    writer.finish()?;
    Ok(out)
}
