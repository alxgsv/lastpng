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

/// Options applied before the encoder selects its output representation.
#[derive(Clone, Copy)]
pub struct EncoderOptions {
    pub level: Level,
    /// Keep grayscale inputs grayscale and RGB-family inputs RGB or indexed.
    /// Use this when embedding an ICC profile for the input color space.
    pub preserve_color_space: bool,
}

impl From<Level> for EncoderOptions {
    fn from(level: Level) -> Self {
        Self {
            level,
            preserve_color_space: false,
        }
    }
}

impl<'a> Encoder<'a> {
    /// Prepare a contiguous buffer of top-to-bottom scanlines. Compression starts on write.
    pub fn from_buffer(
        width: u32,
        height: u32,
        format: PixelFormat<'a>,
        pixels: &'a [u8],
        options: impl Into<EncoderOptions>,
    ) -> Result<Self, Box<dyn Error>> {
        let stride = row_bytes(width, height, format.color, format.depth, format.layout)?;
        if stride == 0 || height == 0 || stride.checked_mul(height as usize) != Some(pixels.len()) {
            return Err("pixel buffer does not match image dimensions".into());
        }
        Self::from_owned_rows(
            width,
            height,
            format,
            pixels.chunks_exact(stride).collect(),
            options.into(),
        )
    }

    /// Prepare separately stored scanlines in top-to-bottom order. Compression starts on write.
    pub fn from_rows(
        width: u32,
        height: u32,
        format: PixelFormat<'a>,
        rows: &'a [&'a [u8]],
        options: impl Into<EncoderOptions>,
    ) -> Result<Self, Box<dyn Error>> {
        Self::prepare(
            Input {
                width,
                height,
                format,
                rows: Cow::Borrowed(rows),
            },
            options.into(),
        )
    }

    pub(super) fn from_owned_rows(
        width: u32,
        height: u32,
        format: PixelFormat<'a>,
        rows: Vec<&'a [u8]>,
        options: EncoderOptions,
    ) -> Result<Self, Box<dyn Error>> {
        Self::prepare(
            Input {
                width,
                height,
                format,
                rows: Cow::Owned(rows),
            },
            options,
        )
    }

    fn prepare(source: Input<'a>, options: EncoderOptions) -> Result<Self, Box<dyn Error>> {
        let (info, pixels) = prepare(&source.view(), options)?;
        Ok(Self {
            source,
            pixels,
            info,
            level: options.level,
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

    /// Write optional PLTE and tRNS followed by consecutive IDAT chunks, with framing and CRCs.
    /// The caller writes the signature, IHDR, ancillary metadata and IEND.
    pub fn write_image_chunks(self, mut out: impl Write) -> Result<(), Box<dyn Error>> {
        let mut write_chunk = |kind: &[u8; 4], data: &[u8]| -> std::io::Result<()> {
            let mut crc = crc32fast::Hasher::new();
            crc.update(kind);
            crc.update(data);
            out.write_all(&(data.len() as u32).to_be_bytes())?;
            out.write_all(kind)?;
            out.write_all(data)?;
            out.write_all(&crc.finalize().to_be_bytes())
        };
        if let Some(palette) = &self.info.palette {
            write_chunk(b"PLTE", palette)?;
        }
        if let Some(transparency) = &self.info.transparency {
            write_chunk(b"tRNS", transparency)?;
        }
        let compressed = self.compress(row_model::compress)?;
        for data in compressed.chunks(i32::MAX as usize) {
            write_chunk(b"IDAT", data)?;
        }
        Ok(())
    }

    fn compress(
        self,
        model: impl FnOnce(&RowImage<'_>, &RowImage<'_>, usize, usize) -> Option<Vec<u8>>,
    ) -> Result<Vec<u8>, Box<dyn Error>> {
        let source = self.source.view();
        let rows;
        let mut image = if let Some(pixels) = &self.pixels {
            rows = packed_rows(pixels, self.info.height as usize);
            RowImage {
                rows: &rows,
                layout: PixelLayout::Packed,
                color: self.info.color,
                depth: self.info.depth,
                palette: self.info.palette.as_deref(),
                ..source
            }
        } else {
            source
        };
        image.transparency = self.info.transparency.as_deref();
        compress(&image, &source, self.level, model)
    }
}
