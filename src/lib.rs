//! Encode packed, deinterlaced PNG samples. Multi-byte samples are big-endian.
use libdeflater::{CompressionLvl, Compressor};
pub use png::{BitDepth, ColorType};
use std::error::Error;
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

fn probe_fixed(image: &Image<'_>, stride: usize, bpp: usize, adaptive: &[u8]) -> Option<u8> {
    let height = image.height as usize;
    let rows = ((adaptive.len() / 32).min(8192) / (stride + 1)).min(height / 4);
    if rows < 3 {
        return None;
    }
    let filter = if (image.depth as u8) < 8 || image.color == ColorType::Indexed {
        0
    } else if prefer_sub(image.pixels, stride, height, bpp) {
        1
    } else {
        2
    };
    let mut probe = Compressor::new(CompressionLvl::new(2).unwrap());
    let mut scratch = vec![0; probe.zlib_compress_bound(rows * (stride + 1))];
    for y in [height / 3, 2 * height / 3] {
        let at = y * stride;
        let alt = fixed_rows(
            &image.pixels[at..at + rows * stride],
            stride,
            bpp,
            filter,
            Some(&image.pixels[at - stride..at]),
        );
        let base = probe
            .zlib_compress(
                &adaptive[y * (stride + 1)..(y + rows) * (stride + 1)],
                &mut scratch,
            )
            .ok()?;
        let other = probe.zlib_compress(&alt, &mut scratch).ok()?;
        if other + (base * 3 / 100).max(16) >= base {
            return None;
        }
    }
    Some(filter)
}

fn filter_rows(data: &[u8], stride: usize, bpp: usize, exact: bool) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + data.len() / stride);
    let zeros = vec![0; stride];
    let mut prev = zeros.as_slice();
    for (y, row) in data.chunks_exact(stride).enumerate() {
        if row == prev {
            out.push(2);
            out.resize(out.len() + stride, 0);
        } else {
            let mut scores = [0u64; 5];
            // Two windows per row; vary their positions to avoid a fixed column bias.
            for half in 0..2 {
                let lo = half * stride.div_ceil(2);
                let hi = (lo + stride.div_ceil(2)).min(stride);
                let width = if exact { hi - lo } else { (hi - lo).min(16) };
                let start = lo + (y * 17 % (hi - lo - width + 1));
                for x in start..start + width {
                    let left = x.checked_sub(bpp);
                    let a = left.map_or(0, |j| row[j]);
                    let b = prev[x];
                    let c = left.map_or(0, |j| prev[j]);
                    for (score, prediction) in scores.iter_mut().zip([0, a, b, paeth(a, b, c)]) {
                        *score += (row[x].wrapping_sub(prediction) as i8).unsigned_abs() as u64;
                    }
                    if exact {
                        let avg = ((a as u16 + b as u16) / 2) as u8;
                        scores[4] += (row[x].wrapping_sub(avg) as i8).unsigned_abs() as u64;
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
        Level::Balanced | Level::High | Level::Max => {
            let mut writer = enc.write_header()?;
            let mut filtered =
                filter_rows(image.pixels, stride, bpp, !matches!(level, Level::Balanced));
            if matches!(level, Level::Max) {
                if let Some(filter) = probe_fixed(&image, stride, bpp, &filtered) {
                    filtered = fixed_rows(image.pixels, stride, bpp, filter, None);
                }
            }
            let effort = match level {
                Level::Balanced => 2,
                Level::High => 5,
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
