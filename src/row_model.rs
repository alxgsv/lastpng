use crate::{ColorType, Image};
use std::collections::HashSet;

// Input-major weights for 64 inputs × 24 ReLU units, followed by 24 biases
// and 24 output weights. Decode at compile time, including on big-endian hosts.
pub(super) static WEIGHTS: [f32; 1584] = {
    let bytes: &[u8; 6336] = include_bytes!("../models/higher.f32le");
    let mut weights = [0.0; 1584];
    let mut i = 0;
    while i < weights.len() {
        let j = i * 4;
        weights[i] = f32::from_le_bytes([bytes[j], bytes[j + 1], bytes[j + 2], bytes[j + 3]]);
        i += 1;
    }
    weights
};

// Sample the original color values, even if the encoder later replaces RGB
// beneath zero alpha with a transparency key. Pairs never cross a row.
pub(super) fn pair_margins(source: &Image<'_>, channels: usize) -> [f32; 2] {
    let width = source.width as usize;
    let height = source.height as usize;
    let input_channels = source.color.samples();
    let patch_w = width.min(48);
    let patch_h = height.min(6).min((32000 / (1 + width * channels)).max(1));
    let pairs = (patch_w * channels - 1) * patch_h;
    let mut margins = [0.0; 12];
    for (j, margin) in margins.iter_mut().enumerate() {
        let x0 = ((2 * ((5 * j) % 12) + 1) as u64 * (width - patch_w) as u64 / 24) as usize;
        let y0 = ((2 * j + 1) as u64 * (height - patch_h) as u64 / 24) as usize;
        let mut seen = [[0u64; 1024]; 5];
        let mut distinct = [0i32; 5];
        for y in y0..y0 + patch_h {
            let mut prev = [0u8; 5];
            for x in x0..x0 + patch_w {
                for ch in 0..channels {
                    let i = (y * width + x) * input_channels + ch;
                    let row = width * input_channels;
                    let (p, a, b, c) = (
                        source.pixels[i],
                        if x > 0 {
                            source.pixels[i - input_channels]
                        } else {
                            0
                        },
                        if y > 0 { source.pixels[i - row] } else { 0 },
                        if x > 0 && y > 0 {
                            source.pixels[i - row - input_channels]
                        } else {
                            0
                        },
                    );
                    for (f, predictor) in [
                        0,
                        a,
                        b,
                        ((u16::from(a) + u16::from(b)) / 2) as u8,
                        crate::paeth(a, b, c),
                    ]
                    .into_iter()
                    .enumerate()
                    {
                        let byte = p.wrapping_sub(predictor);
                        if x != x0 || ch != 0 {
                            let key = usize::from(u16::from_be_bytes([prev[f], byte]));
                            let mask = 1u64 << (key % 64);
                            let word = &mut seen[f][key / 64];
                            distinct[f] += i32::from(*word & mask == 0);
                            *word |= mask;
                        }
                        prev[f] = byte;
                    }
                }
            }
        }
        *margin = f64::from(distinct[1..].iter().min().unwrap() - distinct[0]) / pairs as f64;
    }
    let mean = margins.iter().sum::<f64>() / 12.0;
    margins.sort_unstable_by(f64::total_cmp);
    [
        (10.0 * mean) as f32,
        (10.0 * margins[..3].iter().sum::<f64>() / 3.0) as f32,
    ]
}

#[derive(Default)]
struct Colors {
    nonopaque: usize,
    visible: usize,
    sum: [f64; 3],
    products: [f64; 6],
    distinct: HashSet<u64>,
    small_colors: [u64; 4],
}

impl Colors {
    fn finish(&self, pixels: usize) -> [f32; 5] {
        let n = self.visible.max(1) as f64;
        let var: [f64; 3] =
            std::array::from_fn(|i| (self.products[i] - self.sum[i] * self.sum[i] / n).max(0.0));
        let mut values = [0.0; 5];
        values[0] = self.nonopaque as f32 / pixels as f32;
        let distinct = self.distinct.len()
            + self
                .small_colors
                .iter()
                .map(|v| v.count_ones() as usize)
                .sum::<usize>();
        values[1] = (1.0 + distinct as f64).log2() as f32 / 24.0;
        for (j, (a, b)) in [(0, 1), (0, 2), (1, 2)].into_iter().enumerate() {
            let denom = (var[a] * var[b]).sqrt();
            if denom > 0.0 {
                values[j + 2] = ((self.products[j + 3] - self.sum[a] * self.sum[b] / n) / denom)
                    .clamp(-1.0, 1.0) as f32;
            }
        }
        values
    }
}

pub(super) fn color_features(
    image: &Image<'_>,
    stride: usize,
) -> Option<([f32; 18], Vec<[f32; 5]>)> {
    let width = image.width as usize;
    let depth = image.depth as usize;
    let channels = image.color.samples();
    let maximum = (1u32 << depth) - 1;
    let key = image.transparency.unwrap_or_default();
    let mut color_ids: [u8; 256] = std::array::from_fn(|i| i as u8);
    if image.color == ColorType::Indexed {
        let palette = image.palette?;
        for (i, rgb) in palette.chunks_exact(3).enumerate() {
            if let Some(first) = palette[..3 * i].chunks_exact(3).position(|p| p == rgb) {
                color_ids[i] = first as u8;
            }
        }
    }
    let small = image.color == ColorType::Indexed
        || (depth <= 8
            && matches!(
                image.color,
                ColorType::Grayscale | ColorType::GrayscaleAlpha
            ));
    let mut global = Colors::default();
    let mut rows = Vec::new();
    rows.try_reserve_exact(image.height as usize).ok()?;
    for raw in image.pixels.chunks_exact(stride) {
        let mut row = Colors::default();
        for x in 0..width {
            let sample = |c: usize| -> u32 {
                let i = x * channels + c;
                match depth {
                    16 => u16::from_be_bytes([raw[i * 2], raw[i * 2 + 1]]) as u32,
                    8 => raw[i] as u32,
                    _ => (u32::from(raw[i * depth / 8]) >> (8 - depth - i * depth % 8)) & maximum,
                }
            };
            let v = sample(0);
            let (rgb, alpha, opaque) = match image.color {
                ColorType::Indexed => {
                    let i = v as usize;
                    let p = image.palette?.get(3 * i..3 * i + 3)?;
                    (
                        [p[0] as u32, p[1] as u32, p[2] as u32],
                        key.get(i).copied().unwrap_or(255) as u32,
                        255,
                    )
                }
                ColorType::Rgb | ColorType::Rgba => {
                    let rgb = [v, sample(1), sample(2)];
                    let alpha = if channels == 4 {
                        sample(3)
                    } else if key.len() == 6
                        && rgb
                            .iter()
                            .zip(key.chunks_exact(2))
                            .all(|(&a, b)| a == u16::from_be_bytes([b[0], b[1]]) as u32)
                    {
                        0
                    } else {
                        maximum
                    };
                    (rgb, alpha, maximum)
                }
                ColorType::Grayscale | ColorType::GrayscaleAlpha => {
                    let alpha = if channels == 2 {
                        sample(1)
                    } else if key.len() == 2 && v == u16::from_be_bytes([key[0], key[1]]) as u32 {
                        0
                    } else {
                        maximum
                    };
                    ([v; 3], alpha, maximum)
                }
            };
            row.nonopaque += usize::from(alpha < opaque);
            if alpha == 0 {
                continue;
            }
            let [r, g, b] = rgb.map(f64::from);
            row.visible += 1;
            for (s, v) in row.sum.iter_mut().zip([r, g, b]) {
                *s += v;
            }
            for (s, v) in row
                .products
                .iter_mut()
                .zip([r * r, g * g, b * b, r * g, r * b, g * b])
            {
                *s += v;
            }
            if small {
                let id = color_ids[v as usize] as usize;
                row.small_colors[id / 64] |= 1 << (id % 64);
            } else {
                row.distinct.insert(
                    (u64::from(rgb[0]) << 32) | (u64::from(rgb[1]) << 16) | u64::from(rgb[2]),
                );
            }
        }
        rows.push(row.finish(width));
        global.nonopaque += row.nonopaque;
        global.visible += row.visible;
        for (s, v) in global.sum.iter_mut().zip(row.sum) {
            *s += v;
        }
        for (s, v) in global.products.iter_mut().zip(row.products) {
            *s += v;
        }
        if small {
            for (all, used) in global.small_colors.iter_mut().zip(row.small_colors) {
                *all |= used;
            }
        } else {
            global.distinct.extend(row.distinct);
        }
    }
    let mut head = [0.0; 18];
    for (i, c) in [0, 2, 3, 4, 6].into_iter().enumerate() {
        head[i] = u8::from(image.color as u8 == c) as f32;
    }
    head[5 + depth.trailing_zeros() as usize] = 1.0;
    head[10] = u8::from(matches!(
        image.color,
        ColorType::Rgba | ColorType::GrayscaleAlpha
    )) as f32;
    head[11] = u8::from(image.transparency.is_some()) as f32;
    head[12] = image.palette.map_or(0, |p| p.len() / 3) as f32 / 256.0;
    head[13..].copy_from_slice(&global.finish(width.checked_mul(rows.len())?));
    Some((head, rows))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pair_margins_match_training_for_both_color_layouts() {
        let mut pixels = Vec::new();
        for y in 0..11 {
            for x in 0..59 {
                pixels.extend_from_slice(&[
                    (x % 7 * 31) as u8,
                    (y / 2 * 33) as u8,
                    (x * y) as u8,
                    ((x + y) % 3 * 127) as u8,
                ]);
            }
        }
        let source = Image {
            width: 59,
            height: 11,
            pixels: &pixels,
            color: ColorType::Rgba,
            depth: crate::BitDepth::Eight,
            palette: None,
            transparency: None,
        };
        assert_eq!(pair_margins(&source, 3), [-5.9391997, -6.2742815]);
        assert_eq!(pair_margins(&source, 4), [-4.247382, -4.441536]);
    }

    #[test]
    fn palette_features_count_visible_rgb_across_duplicate_entries() {
        let image = Image {
            width: 3,
            height: 2,
            color: ColorType::Indexed,
            depth: crate::BitDepth::Eight,
            pixels: &[0, 1, 2, 1, 3, 2],
            palette: Some(&[10, 20, 30, 10, 20, 30, 1, 2, 3, 4, 5, 6]),
            transparency: Some(&[255, 127, 0]),
        };
        let (header, rows) = color_features(&image, 3).unwrap();
        assert_eq!(rows[0][1], 1.0 / 24.0);
        assert_eq!(rows[1][1], 3f64.log2() as f32 / 24.0);
        assert_eq!(header[14], rows[1][1]);
    }
}
