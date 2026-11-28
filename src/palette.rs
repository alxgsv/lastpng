use super::{BitDepth, ColorType, Image};

pub(super) struct Indexed {
    pub pixels: Vec<u8>,
    pub depth: BitDepth,
    pub colors: Vec<u8>,
    pub alpha: Vec<u8>,
}

pub(super) fn try_index(image: &Image<'_>) -> Option<Indexed> {
    if image.depth != BitDepth::Eight || image.transparency.is_some() {
        return None;
    }
    let channels = image.color.samples();
    let limit = match image.color {
        ColorType::Grayscale => 16,
        ColorType::Rgb | ColorType::Rgba => 256,
        _ => return None,
    };
    let count = image.pixels.len() / channels;
    if count < 256 {
        return None;
    }
    let mut colors = Vec::new();
    let mut alpha = Vec::new();
    let mut keys = [0u32; 256];
    let mut slots = [u16::MAX; 512];
    let mut indices = Vec::with_capacity(count.min(16384));
    for p in image.pixels.chunks_exact(channels) {
        let rgba = match channels {
            1 => [p[0], p[0], p[0], 255],
            3 => [p[0], p[1], p[2], 255],
            _ if p[3] == 0 => [0; 4],
            _ => [p[0], p[1], p[2], p[3]],
        };
        let key = u32::from_le_bytes(rgba);
        let mut slot = ((key ^ (key >> 16)).wrapping_mul(0x9e3779b1) >> 23) as usize;
        loop {
            let index = slots[slot] as usize;
            if index == u16::MAX as usize {
                let next = alpha.len();
                if next == limit {
                    return None;
                }
                slots[slot] = next as u16;
                keys[next] = key;
                colors.extend_from_slice(&rgba[..3]);
                alpha.push(rgba[3]);
                indices.push(next as u8);
                break;
            }
            if keys[index] == key {
                indices.push(index as u8);
                break;
            }
            slot = (slot + 1) & 511;
        }
    }
    let depth = match alpha.len() {
        1..=2 => BitDepth::One,
        3..=4 => BitDepth::Two,
        5..=16 => BitDepth::Four,
        _ => BitDepth::Eight,
    };
    while alpha.last() == Some(&255) {
        alpha.pop();
    }
    if depth != BitDepth::Eight {
        let bits = depth as usize;
        let mut out = 0;
        for y in 0..image.height as usize {
            let row = y * image.width as usize;
            for x in (0..image.width as usize).step_by(8 / bits) {
                let mut byte = 0;
                for j in 0..(8 / bits).min(image.width as usize - x) {
                    byte |= indices[row + x + j] << (8 - bits * (j + 1));
                }
                indices[out] = byte;
                out += 1;
            }
        }
        indices.truncate(out);
    }
    Some(Indexed {
        pixels: indices,
        depth,
        colors,
        alpha,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn packs_each_odd_width_row_and_preserves_partial_alpha() {
        let pixels: Vec<_> = (0..52)
            .flat_map(|_| {
                [
                    [1, 2, 3, 0],
                    [9, 8, 7, 0],
                    [4, 5, 6, 1],
                    [4, 5, 6, 255],
                    [1, 2, 3, 0],
                ]
            })
            .flatten()
            .collect();
        let indexed = try_index(&Image {
            width: 5,
            height: 52,
            color: ColorType::Rgba,
            depth: BitDepth::Eight,
            pixels: &pixels,
            palette: None,
            transparency: None,
        })
        .unwrap();
        assert_eq!(indexed.depth, BitDepth::Two);
        assert_eq!(indexed.colors, [0, 0, 0, 4, 5, 6, 4, 5, 6]);
        assert_eq!(indexed.alpha, [0, 1]);
        assert_eq!(indexed.pixels, [0b00000110, 0].repeat(52));
    }

    #[test]
    fn accepts_256_colors_and_rejects_the_257th() {
        let mut pixels: Vec<_> = (0..=255).flat_map(|v| [0, 1, v]).collect();
        pixels.extend([1, 1, 1]);
        for width in [256, 257] {
            let indexed = try_index(&Image {
                width,
                height: 1,
                color: ColorType::Rgb,
                depth: BitDepth::Eight,
                pixels: &pixels[..width as usize * 3],
                palette: None,
                transparency: None,
            });
            if width == 256 {
                let indexed = indexed.unwrap();
                assert_eq!(indexed.depth, BitDepth::Eight);
                assert_eq!(indexed.pixels, (0..=255).collect::<Vec<u8>>());
                assert!(indexed.alpha.is_empty());
            } else {
                assert!(indexed.is_none());
            }
        }
    }
}
