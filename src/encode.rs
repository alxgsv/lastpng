use super::{
    BitDepth, ColorType, Level, PixelFormat, PixelLayout, RowImage, compress, packed_rows, prepare,
    row_bytes, row_model,
};
use std::borrow::Cow;
use std::error::Error;
use std::io::Write;

struct Input<'a> {
    width: u32,
    height: u32,
    format: PixelFormat<'a>,
    rows: Cow<'a, [&'a [u8]]>,
}

impl Input<'_> {
    fn view(&self) -> RowImage<'_> {
        RowImage {
            width: self.width,
            height: self.height,
            color: self.format.color,
            depth: self.format.depth,
            layout: self.format.layout,
            palette: self.format.palette,
            transparency: self.format.transparency,
            rows: &self.rows,
        }
    }
}

/// Final PNG representation selected during analysis.
pub struct OutputInfo {
    pub width: u32,
    pub height: u32,
    pub color: ColorType,
    pub depth: BitDepth,
    /// Final PLTE payload in palette order.
    pub palette: Option<Vec<u8>>,
    /// Final tRNS payload.
    pub transparency: Option<Vec<u8>>,
}

/// A prepared single-image encoder. Each output method consumes the encoder.
pub struct Encoder<'a> {
    source: Input<'a>,
    pixels: Option<Vec<u8>>,
    info: OutputInfo,
    level: Level,
}

impl<'a> Encoder<'a> {
    /// Prepare a contiguous buffer of top-to-bottom scanlines. Compression starts on write.
    pub fn from_buffer(
        width: u32,
        height: u32,
        format: PixelFormat<'a>,
        pixels: &'a [u8],
        level: Level,
    ) -> Result<Self, Box<dyn Error>> {
        let stride = row_bytes(width, height, format.color, format.depth, format.layout)?;
        if stride == 0 || height == 0 || stride.checked_mul(height as usize) != Some(pixels.len()) {
            return Err("pixel buffer does not match image dimensions".into());
        }
        Self::prepare(
            Input {
                width,
                height,
                format,
                rows: Cow::Owned(pixels.chunks_exact(stride).collect()),
            },
            level,
        )
    }

    /// Prepare separately stored scanlines in top-to-bottom order. Compression starts on write.
    pub fn from_rows(
        width: u32,
        height: u32,
        format: PixelFormat<'a>,
        rows: &'a [&'a [u8]],
        level: Level,
    ) -> Result<Self, Box<dyn Error>> {
        Self::prepare(
            Input {
                width,
                height,
                format,
                rows: Cow::Borrowed(rows),
            },
            level,
        )
    }

    fn prepare(source: Input<'a>, level: Level) -> Result<Self, Box<dyn Error>> {
        let (info, pixels) = prepare(&source.view(), level)?;
        Ok(Self {
            source,
            pixels,
            info,
            level,
        })
    }

    /// Inspect the final format before writing the PNG or its image data.
    pub fn output_info(&self) -> &OutputInfo {
        &self.info
    }

    /// Write a complete PNG to a sequential destination.
    pub fn write_png(self, out: impl Write) -> Result<(), Box<dyn Error>> {
        self.write_png_with_model(out, row_model::compress)
    }

    pub(crate) fn write_png_with_model(
        self,
        out: impl Write,
        model: impl FnOnce(&RowImage<'_>, &RowImage<'_>, usize, usize) -> Option<Vec<u8>>,
    ) -> Result<(), Box<dyn Error>> {
        let mut enc = png::Encoder::new(out, self.info.width, self.info.height);
        enc.set_color(self.info.color);
        enc.set_depth(self.info.depth);
        if let Some(p) = &self.info.palette {
            enc.set_palette(p.as_slice());
        }
        if let Some(t) = &self.info.transparency {
            enc.set_trns(t.as_slice());
        }
        let mut writer = enc.write_header()?;
        let compressed = self.compress(model)?;
        for chunk in compressed.chunks(i32::MAX as usize) {
            writer.write_chunk(png::chunk::IDAT, chunk)?;
        }
        writer.finish()?;
        Ok(())
    }

    /// Write consecutive PNG IDAT chunks, each with its length, type, data and CRC.
    pub fn write_idat_chunks(self, mut out: impl Write) -> Result<(), Box<dyn Error>> {
        let compressed = self.compress(row_model::compress)?;
        for data in compressed.chunks(i32::MAX as usize) {
            let mut crc = crc32fast::Hasher::new();
            crc.update(b"IDAT");
            crc.update(data);
            out.write_all(&(data.len() as u32).to_be_bytes())?;
            out.write_all(b"IDAT")?;
            out.write_all(data)?;
            out.write_all(&crc.finalize().to_be_bytes())?;
        }
        Ok(())
    }

    fn compress(
        self,
        model: impl FnOnce(&RowImage<'_>, &RowImage<'_>, usize, usize) -> Option<Vec<u8>>,
    ) -> Result<Vec<u8>, Box<dyn Error>> {
        let source = self.source.view();
        let rows;
        let image = if let Some(pixels) = &self.pixels {
            rows = packed_rows(pixels, self.info.height as usize);
            RowImage {
                rows: &rows,
                layout: PixelLayout::Packed,
                color: self.info.color,
                depth: self.info.depth,
                palette: self.info.palette.as_deref(),
                transparency: self.info.transparency.as_deref(),
                ..source
            }
        } else {
            source
        };
        compress(&image, &source, self.level, model)
    }
}
