use crate::RowImage;
use crate::encoder::{
    filter_span, row_deflate,
    row_model::{Counts, Network, Scorer},
};
use std::{
    fs::File,
    io::{BufWriter, Write},
};

pub struct Capture<'a> {
    pub network: Network<'a>,
    pub header: [f32; 18],
    pub pairs: [f32; 2],
    pub samples: Vec<usize>,
    pub output: &'a mut BufWriter<File>,
}

impl Scorer for Capture<'_> {
    fn row(&mut self, y: usize, colors: &[f32; 5]) -> impl FnMut(usize, &[f32; 62]) -> f32 {
        let capture = self.samples.binary_search(&y).is_ok();
        let Self {
            network,
            header,
            pairs,
            output,
            ..
        } = self;
        let mut score = network.row(y, colors);
        move |f, x| {
            if capture {
                let margins = if f == 0 { *pairs } else { [0.; 2] };
                for value in header.iter().chain(colors).chain(&x[23..]).chain(&margins) {
                    output.write_all(&value.to_le_bytes()).unwrap();
                }
            }
            score(f, x)
        }
    }
}

/// Price five filter sequences independently on each 32-row band.
pub fn label_bands(
    image: &RowImage<'_>,
    bytes: usize,
    bpp: usize,
    filter_paeth: &impl Fn(&[u8], &[u8], &[u8], &[u8], &mut [u8]),
) -> std::io::Result<()> {
    let mut filters = BufWriter::new(File::create("filters.bin")?);
    let mut costs = BufWriter::new(File::create("costs.bin")?);
    let stride = bytes + 1;
    let zeros = vec![0; bytes];
    let mut above = zeros.as_slice();
    let mut counts = Counts::new(bytes);
    let mut planes = vec![0; 5 * stride];
    let mut bands: [Vec<u8>; 5] = Default::default();
    for (y, raw) in image.rows.iter().copied().enumerate() {
        for (f, plane) in planes.chunks_exact_mut(stride).enumerate() {
            plane[0] = f as u8;
            filter_span(raw, above, bpp, f as u8, 0, &mut plane[1..], filter_paeth);
        }
        let [a, b, c] = counts.describe(&planes, stride).vote;
        for (band, f) in bands.iter_mut().zip([0, 1, a, b, c]) {
            filters.write_all(&[f as u8])?;
            band.extend_from_slice(&planes[f * stride..(f + 1) * stride]);
        }
        if (y + 1) % 32 == 0 || y + 1 == image.height as usize {
            for band in &mut bands {
                let size = row_deflate::compress(band, stride, 10)
                    .map_err(std::io::Error::other)?
                    .len();
                costs.write_all(&(size as u32).to_le_bytes())?;
                band.clear();
            }
        }
        above = raw;
    }
    filters.flush()?;
    costs.flush()
}
