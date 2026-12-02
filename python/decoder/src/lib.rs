use png::{BitDepth, ColorType};
use std::error::Error;
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom};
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

fn image_row<T>(
    result: Result<Option<T>, png::DecodingError>,
    allow_truncated: bool,
) -> Result<Option<T>, Box<dyn Error>> {
    match result {
        Ok(Some(row)) => Ok(Some(row)),
        _ if allow_truncated => Ok(None),
        Ok(None) => Err("missing PNG row".into()),
        Err(error) => Err(error.into()),
    }
}

fn png_reader<R: BufRead + Seek>(
    input: R,
    allow_truncated: bool,
    limits: png::Limits,
) -> Result<png::Reader<R>, Box<dyn Error>> {
    let mut decoder = png::Decoder::new_with_limits(input, limits);
    decoder.set_ignore_text_chunk(true);
    decoder.set_ignore_iccp_chunk(true);
    decoder.ignore_checksums(allow_truncated);
    let header = decoder.read_header_info()?;
    let mut transform = png::Transformations::IDENTITY;
    if header.color_type != ColorType::Grayscale && header.bit_depth == BitDepth::Sixteen {
        transform |= png::Transformations::STRIP_16;
    }
    decoder.set_transformations(transform);
    Ok(decoder.read_info()?)
}

// Each address is an exclusively writable Pillow row of at least stride bytes.
unsafe fn pillow_rows<R: BufRead + Seek>(
    reader: &mut png::Reader<R>,
    rows: &[*mut u8],
    width: u32,
    stride: usize,
    allow_truncated: bool,
) -> Result<(), Box<dyn Error>> {
    let info = reader.info();
    let (frame_width, frame_height) = info
        .frame_control
        .as_ref()
        .map_or((info.width, info.height), |frame| {
            (frame.width, frame.height)
        });
    if frame_width != width || frame_height as usize != rows.len() {
        return Err("PNG dimensions do not match the destination".into());
    }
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
    if reader.info().interlaced && allow_truncated {
        // Only complete pass rows are committed. Other pixels retain their contents.
        let mut scratch = vec![0; stride];
        for (x0, y0, dx, dy) in [
            (0, 0, 8, 8),
            (4, 0, 8, 8),
            (0, 4, 4, 8),
            (2, 0, 4, 4),
            (0, 2, 2, 4),
            (1, 0, 2, 2),
            (0, 1, 1, 2),
        ] {
            if width <= x0 {
                continue;
            }
            let count = (width - x0).div_ceil(dx);
            for y in (y0..rows.len()).step_by(dy) {
                let Some(pass) = image_row(reader.next_interlaced_row(), true)? else {
                    return Ok(());
                };
                let raw = pass.data();
                scratch[..raw.len()].copy_from_slice(raw);
                unpack(&mut scratch[..count * pixel_bytes], count, color, depth);
                let row = unsafe { slice::from_raw_parts_mut(rows[y], stride) };
                for (x, pixel) in (x0..width)
                    .step_by(dx)
                    .zip(scratch.chunks_exact(pixel_bytes))
                {
                    row[x * pixel_bytes..(x + 1) * pixel_bytes].copy_from_slice(pixel);
                }
            }
        }
    } else if reader.info().interlaced {
        let size = reader.output_buffer_size().ok_or("PNG frame too large")?;
        let mut frame = Vec::new();
        frame.try_reserve_exact(size)?;
        frame.resize(size, 0);
        let info = reader.next_frame(&mut frame)?;
        if info.width as usize != width || info.height as usize != rows.len() {
            return Err("unexpected PNG subframe".into());
        }
        // png 0.18.1 expands Adam7 passes with the canvas stride, even for subframes.
        let source_stride = reader
            .output_line_size(reader.info().width)
            .ok_or("PNG row too large")?;
        for (&ptr, raw) in rows.iter().zip(frame.chunks_exact(source_stride)) {
            let row = unsafe { slice::from_raw_parts_mut(ptr, stride) };
            row[..info.line_size].copy_from_slice(&raw[..info.line_size]);
            unpack(row, width, color, depth);
        }
    } else if color == ColorType::Rgb {
        // RGB transparency stays in Pillow metadata. Only expand the pixel layout.
        for &ptr in rows {
            let Some(raw) = image_row(reader.next_row(), allow_truncated)? else {
                return Ok(());
            };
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
    } else {
        for &ptr in rows {
            let row = unsafe { slice::from_raw_parts_mut(ptr, stride) };
            if image_row(reader.read_row(row), allow_truncated)?.is_none() {
                return Ok(());
            }
            unpack(row, width, color, depth);
        }
    }
    if let Err(error) = reader.read_row(&mut [])
        && !allow_truncated
    {
        return Err(error.into());
    }
    Ok(())
}

// Private wheel ABI. The plugin pins input and destination while this call runs.
#[unsafe(no_mangle)]
unsafe extern "C" fn lastpng_decode_pillow_rows(
    stream_io: StreamIo,
    rows: *const *mut u8,
    width: u32,
    height: u32,
    stride: usize,
    allow_truncated: u8,
    error: &mut [u8; 256],
) -> i32 {
    ffi_result(error, || unsafe {
        pillow_rows(
            &mut png_reader(
                BufReader::new(PythonStream {
                    io: stream_io,
                    position: 0,
                }),
                allow_truncated != 0,
                png::Limits::default(),
            )?,
            slice::from_raw_parts(rows, height as usize),
            width,
            stride,
            allow_truncated != 0,
        )
    })
    .map_or(-1, |()| 0)
}

type StreamIo = unsafe extern "C" fn(i64, i32, *mut u8, usize) -> i64;

struct PythonStream {
    io: StreamIo,
    position: u64,
}

impl Read for PythonStream {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let offset = i64::try_from(self.position).map_err(io::Error::other)?;
        let count = unsafe { (self.io)(offset, 0, buffer.as_mut_ptr(), buffer.len()) };
        if count < 0 {
            return Err(io::Error::other("Python PNG stream read failed"));
        }
        let count = count as usize;
        if count > buffer.len() {
            return Err(io::Error::other("invalid Python PNG stream read length"));
        }
        self.position += count as u64;
        Ok(count)
    }
}

impl Seek for PythonStream {
    fn seek(&mut self, from: SeekFrom) -> io::Result<u64> {
        self.position = match from {
            SeekFrom::Start(position) => position,
            SeekFrom::Current(offset) => self
                .position
                .checked_add_signed(offset)
                .ok_or_else(|| io::Error::other("invalid PNG stream position"))?,
            SeekFrom::End(offset) => {
                let position = unsafe { (self.io)(offset, 2, std::ptr::null_mut(), 0) };
                u64::try_from(position)
                    .map_err(|_| io::Error::other("Python PNG stream seek failed"))?
            }
        };
        Ok(self.position)
    }
}

struct APngDecoder {
    reader: png::Reader<BufReader<PythonStream>>,
    frame: u32,
    allow_truncated: bool,
}

// The plugin keeps the callback and its Python file alive until the Reader is freed.
#[unsafe(no_mangle)]
unsafe extern "C" fn lastpng_apng_new(
    stream_io: StreamIo,
    frame: u32,
    allow_truncated: u8,
    error: &mut [u8; 256],
) -> *mut APngDecoder {
    ffi_result(error, || {
        // png 0.18.1 debits its budget cumulatively for each animation frame.
        // Pillow controls the destination allocation; do not cap animation length.
        let mut reader = png_reader(
            BufReader::with_capacity(
                8192,
                PythonStream {
                    io: stream_io,
                    position: 0,
                },
            ),
            allow_truncated != 0,
            png::Limits { bytes: usize::MAX },
        )?;
        for _ in 0..frame {
            reader.next_frame_info()?;
        }
        Ok(Box::into_raw(Box::new(APngDecoder {
            reader,
            frame,
            allow_truncated: allow_truncated != 0,
        })))
    })
    .unwrap_or(std::ptr::null_mut())
}

#[unsafe(no_mangle)]
unsafe extern "C" fn lastpng_apng_free(decoder: *mut APngDecoder) {
    drop(unsafe { Box::from_raw(decoder) });
}

// The handle and destination remain exclusively borrowed throughout this call.
#[unsafe(no_mangle)]
unsafe extern "C" fn lastpng_apng_pillow_rows(
    decoder: &mut APngDecoder,
    frame: u32,
    rows: *const *mut u8,
    width: u32,
    height: u32,
    stride: usize,
    error: &mut [u8; 256],
) -> i32 {
    ffi_result(error, || unsafe {
        if frame < decoder.frame {
            return Err("APNG reader must be recreated before rewinding".into());
        }
        while decoder.frame < frame {
            decoder.reader.next_frame_info()?;
            decoder.frame += 1;
        }
        pillow_rows(
            &mut decoder.reader,
            slice::from_raw_parts(rows, height as usize),
            width,
            stride,
            decoder.allow_truncated,
        )
    })
    .map_or(-1, |()| 0)
}

fn ffi_result<T>(
    error: &mut [u8; 256],
    operation: impl FnOnce() -> Result<T, Box<dyn Error>>,
) -> Option<T> {
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(operation));
    let message = match result {
        Ok(Ok(value)) => return Some(value),
        Ok(Err(e)) => e.to_string(),
        Err(_) => "internal PNG decoder panic".into(),
    };
    let n = message.len().min(error.len() - 1);
    error[..n].copy_from_slice(&message.as_bytes()[..n]);
    error[n] = 0;
    None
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
