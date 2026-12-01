use png::{BitDepth, ColorType};
use std::error::Error;
use std::io::Cursor;
use std::slice;

fn unpack_low<const BITS: usize>(row: &mut [u8], width: usize, scale: u8) {
    let per_byte = 8 / BITS;
    let mask = (1u8 << BITS) - 1;
    for x in (0..width).rev() {
        let shift = (per_byte - 1 - x % per_byte) * BITS;
        row[x] = ((row[x / per_byte] >> shift) & mask) * scale;
    }
}

// Pillow stores one byte per low-depth sample and four bytes per LA/RGB(A) pixel.
fn unpack(row: &mut [u8], width: usize, color: ColorType, depth: BitDepth) {
    if matches!(depth, BitDepth::One | BitDepth::Two | BitDepth::Four) {
        let scale = if color == ColorType::Indexed {
            1
        } else {
            255 / ((1u8 << depth as u8) - 1)
        };
        match depth {
            BitDepth::One => unpack_low::<1>(row, width, scale),
            BitDepth::Two => unpack_low::<2>(row, width, scale),
            BitDepth::Four => unpack_low::<4>(row, width, scale),
            _ => unreachable!(),
        }
    } else if color == ColorType::Rgb {
        for x in (0..width).rev() {
            let rgb = [row[3 * x], row[3 * x + 1], row[3 * x + 2], 255];
            row[4 * x..4 * x + 4].copy_from_slice(&rgb);
        }
    } else if color == ColorType::GrayscaleAlpha {
        for x in (0..width).rev() {
            let l = row[2 * x];
            let a = row[2 * x + 1];
            row[4 * x..4 * x + 4].copy_from_slice(&[l, l, l, a]);
        }
    } else if depth == BitDepth::Sixteen {
        for pair in row.chunks_exact_mut(2) {
            pair.swap(0, 1);
        }
    }
}

// Each address is an exclusively writable Pillow row of at least stride bytes.
unsafe fn pillow_rows(
    input: &[u8],
    rows: &[*mut u8],
    width: u32,
    stride: usize,
) -> Result<(), Box<dyn Error>> {
    let mut decoder = png::Decoder::new(Cursor::new(input));
    decoder.set_ignore_text_chunk(true);
    decoder.set_ignore_iccp_chunk(true);
    let header = decoder.read_header_info()?;
    if header.width != width || header.height as usize != rows.len() {
        return Err("PNG dimensions do not match the destination".into());
    }
    let mut transform = png::Transformations::IDENTITY;
    if header.color_type != ColorType::Grayscale && header.bit_depth == BitDepth::Sixteen {
        transform |= png::Transformations::STRIP_16;
    }
    decoder.set_transformations(transform);
    let mut reader = decoder.read_info()?;
    let (color, depth) = reader.output_color_type();
    let pixel_bytes = match color {
        ColorType::Rgb | ColorType::Rgba | ColorType::GrayscaleAlpha => 4,
        ColorType::Grayscale if depth == BitDepth::Sixteen => 2,
        ColorType::Grayscale | ColorType::Indexed => 1,
    };
    let width = width as usize;
    if width.checked_mul(pixel_bytes) != Some(stride)
        || stride > isize::MAX as usize
        || rows.iter().any(|p| p.is_null())
    {
        return Err("invalid destination rows".into());
    }
    if reader.info().interlaced {
        let size = reader.output_buffer_size().ok_or("PNG frame too large")?;
        let mut frame = Vec::new();
        frame.try_reserve_exact(size)?;
        frame.resize(size, 0);
        let info = reader.next_frame(&mut frame)?;
        if info.width as usize != width || info.height as usize != rows.len() {
            return Err("unexpected PNG subframe".into());
        }
        for (&ptr, raw) in rows.iter().zip(frame.chunks_exact(info.line_size)) {
            let row = unsafe { slice::from_raw_parts_mut(ptr, stride) };
            row[..raw.len()].copy_from_slice(raw);
            unpack(row, width, color, depth);
        }
    } else if color == ColorType::Rgb {
        // RGB transparency stays in Pillow metadata. Only expand the pixel layout.
        for &ptr in rows {
            let raw = reader.next_row()?.ok_or("missing PNG row")?;
            let row = unsafe { slice::from_raw_parts_mut(ptr, stride) };
            for (rgb, pixel) in raw
                .data()
                .as_chunks::<3>()
                .0
                .iter()
                .zip(row.as_chunks_mut::<4>().0)
            {
                *pixel = [rgb[0], rgb[1], rgb[2], 255];
            }
        }
        reader.read_row(&mut [])?;
    } else {
        for &ptr in rows {
            let row = unsafe { slice::from_raw_parts_mut(ptr, stride) };
            reader.read_row(row)?.ok_or("missing PNG row")?;
            unpack(row, width, color, depth);
        }
        reader.read_row(&mut [])?;
    }
    Ok(())
}

// Private wheel ABI. The plugin pins input and destination while this call runs.
#[unsafe(no_mangle)]
unsafe extern "C" fn lastpng_decode_pillow_rows(
    data: *const u8,
    len: usize,
    rows: *const *mut u8,
    width: u32,
    height: u32,
    stride: usize,
    error: &mut [u8; 256],
) -> i32 {
    let result = std::panic::catch_unwind(|| unsafe {
        pillow_rows(
            slice::from_raw_parts(data, len),
            slice::from_raw_parts(rows, height as usize),
            width,
            stride,
        )
    });
    let message = match result {
        Ok(Ok(())) => return 0,
        Ok(Err(e)) => e.to_string(),
        Err(_) => "internal PNG decoder panic".into(),
    };
    let n = message.len().min(error.len() - 1);
    error[..n].copy_from_slice(&message.as_bytes()[..n]);
    error[n] = 0;
    -1
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn low_depth_rows_preserve_indices_and_scale_gray_at_byte_boundaries() {
        for depth in [BitDepth::One, BitDepth::Two, BitDepth::Four] {
            let bits = depth as usize;
            let mask = (1u8 << bits) - 1;
            for color in [ColorType::Indexed, ColorType::Grayscale] {
                let scale = if color == ColorType::Indexed {
                    1
                } else {
                    255 / mask
                };
                for width in 1usize..=33 {
                    for byte in 0..=255u8 {
                        let mut row = vec![byte; width];
                        unpack(&mut row, width, color, depth);
                        for (x, &sample) in row.iter().enumerate() {
                            let shift = 8 - bits - x * bits % 8;
                            assert_eq!(sample, ((byte >> shift) & mask) * scale);
                        }
                    }
                }
            }
        }
    }
}
