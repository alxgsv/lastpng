//! Encode packed, deinterlaced PNG samples. Multi-byte samples are big-endian.
use libdeflater::{CompressionLvl, Compressor};
pub use png::{BitDepth, ColorType};
use std::error::Error;
mod palette;
mod tiny;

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
    Fast,
    Balanced,
    High,
    Max,
    NearOptimal,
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
    let mut probe = Compressor::new(CompressionLvl::new(2).unwrap());
    let mut scratch = vec![0; probe.zlib_compress_bound(rows * (stride + 1))];
    for y in [height / 3, 2 * height / 3] {
        let at = y * stride;
        let band = &image.pixels[at..at + rows * stride];
        let above = &image.pixels[at - stride..at];
        let adaptive = filter_rows(band, stride, bpp, true, above);
        let base = probe.zlib_compress(&adaptive, &mut scratch).ok()?;
        candidates.retain_mut(|(filter, total)| {
            let alt = fixed_rows(band, stride, bpp, *filter, Some(above));
            let other = probe
                .zlib_compress(&alt, &mut scratch)
                .expect("buffer sized with zlib_compress_bound");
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

fn filter_rows<'a>(
    data: &'a [u8],
    stride: usize,
    bpp: usize,
    exact: bool,
    mut prev: &'a [u8],
) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + data.len() / stride);
    for (y, row) in data.chunks_exact(stride).enumerate() {
        if row == prev {
            out.push(2);
            out.resize(out.len() + stride, 0);
        } else {
            let mut scores = [0u64; 5];
            if exact {
                scores = exact_scores(row, prev, bpp);
            } else {
                // Vary the positions of the two sample windows to avoid a fixed column bias.
                for half in 0..2 {
                    let lo = half * stride.div_ceil(2);
                    let hi = (lo + stride.div_ceil(2)).min(stride);
                    let width = (hi - lo).min(16);
                    let start = lo + (y * 17 % (hi - lo - width + 1));
                    for x in start..start + width {
                        let left = x.checked_sub(bpp);
                        let a = left.map_or(0, |j| row[j]);
                        let b = prev[x];
                        let c = left.map_or(0, |j| prev[j]);
                        for (score, prediction) in scores.iter_mut().zip([0, a, b, paeth(a, b, c)])
                        {
                            *score += (row[x].wrapping_sub(prediction) as i8).unsigned_abs() as u64;
                        }
                    }
                }
            }
            let best = (0..if exact { 5 } else { 4 })
                .min_by_key(|&k| scores[k])
                .unwrap();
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
    let probe_filters = matches!(level, Level::Max | Level::NearOptimal);
    let indexed = if probe_filters {
        palette::try_index(&image)
    } else {
        None
    };
    let keyed = if probe_filters && indexed.is_none() {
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
    match level {
        Level::Fast => {
            enc.set_compression(png::Compression::Fastest);
            let sub = prefer_sub(image.pixels, stride, height, bpp);
            if sub {
                enc.set_filter(png::Filter::Sub);
            }
            let mut writer = enc.write_header()?;
            if image.pixels.len().saturating_add(height) <= 512 {
                let filtered = fixed_rows(image.pixels, stride, bpp, if sub { 1 } else { 2 }, None);
                writer.write_chunk(
                    png::chunk::IDAT,
                    &tiny::compress(&filtered, stride + 1, bpp),
                )?;
            } else {
                writer.write_image_data(image.pixels)?;
            }
            writer.finish()?;
        }
        Level::Balanced | Level::High | Level::Max | Level::NearOptimal => {
            let mut writer = enc.write_header()?;
            let fixed = if probe_filters {
                probe_fixed(&image, stride, bpp)
            } else {
                None
            };
            let filtered = match fixed {
                Some(filter) => fixed_rows(image.pixels, stride, bpp, filter, None),
                None => filter_rows(
                    image.pixels,
                    stride,
                    bpp,
                    !matches!(level, Level::Balanced),
                    &vec![0; stride],
                ),
            };
            let effort = match level {
                Level::Balanced => 2,
                Level::High => 5,
                Level::NearOptimal => 10,
                _ => 8,
            };
            let mut compressor = Compressor::new(CompressionLvl::new(effort).unwrap());
            let mut compressed = vec![0; compressor.zlib_compress_bound(filtered.len())];
            let len = compressor.zlib_compress(&filtered, &mut compressed)?;
            for chunk in compressed[..len].chunks(i32::MAX as usize) {
                writer.write_chunk(png::chunk::IDAT, chunk)?;
            }
            writer.finish()?;
        }
    }
    Ok(out)
}
