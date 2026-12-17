//! Offline, customer-shaped icon reduction. Intentionally not wired to Pilot.
use base64::{engine::general_purpose::STANDARD, Engine};
use image::codecs::{
    jpeg::JpegDecoder,
    png::{CompressionType, FilterType, PngDecoder, PngEncoder},
    webp::WebPDecoder,
};
use image::{imageops::FilterType as ScaleFilter, DynamicImage, ExtendedColorType, ImageDecoder, ImageEncoder, Limits};
use serde_json::{json, Value};
use std::io::{self, Cursor, Write};

pub const OP: &str = "image_reduce_icon_v1";
const MAX_INPUT: usize = 2 * 1024 * 1024;
const MAX_IMAGE_B64: usize = MAX_INPUT.div_ceil(3) * 4;
pub const MAX_ENVELOPE: usize = MAX_IMAGE_B64 + 512;
const MAX_PIXELS: u64 = 4_000_000;
const MAX_SIDE: u32 = 4096;
const MAX_OUTPUT: usize = 96 * 1024;
const EDGES: &[u64] = &[48, 64, 96, 128, 160, 192];
const PNG: &[u8] = b"\x89PNG\r\n\x1a\n";
type Result<T> = std::result::Result<T, &'static str>;

pub fn execute_bytes(envelope: &[u8]) -> Result<Value> {
    if envelope.len() > MAX_ENVELOPE { return Err("Image job envelope exceeds its limit."); }
    let job: Value = serde_json::from_slice(envelope).map_err(|_| "Invalid image job JSON.")?;
    if !crate::jobs::exact(&job, &["schema", "job_id", "operation", "input"]) || job["schema"] != 1 ||
        !job["job_id"].as_str().is_some_and(crate::jobs::valid_id) || job["operation"] != OP {
        return Err("Unsupported image job envelope.");
    }
    let input = &job["input"];
    if !crate::jobs::exact(input, &["image_b64", "max_edge", "output_format"]) || input["output_format"] != "png" {
        return Err("Expected image bytes, a supported edge, and PNG output.");
    }
    let edge = input["max_edge"].as_u64().filter(|e| EDGES.contains(e)).ok_or("Unsupported output edge.")? as u32;
    let b64 = input["image_b64"].as_str().filter(|s| !s.is_empty() && s.len() <= MAX_IMAGE_B64).ok_or("Image input must fit the 2 MiB limit.")?;
    let bytes = STANDARD.decode(b64).map_err(|_| "Invalid image base64.")?;
    if !(1..=MAX_INPUT).contains(&bytes.len()) { return Err("Image input must fit the 2 MiB limit."); }
    let out = reduce(&bytes, edge)?;
    Ok(json!({"schema":1, "job_id":job["job_id"], "operation": OP, "result":{
        "image_b64":STANDARD.encode(out.bytes), "width":out.width,"height":out.height,"media_type":"image/png",
    }}))
}

fn limits() -> Limits {
    let mut limits = Limits::default();
    limits.max_image_width = Some(MAX_SIDE);
    limits.max_image_height = Some(MAX_SIDE);
    limits.max_alloc = Some(64 * 1024 * 1024);
    limits
}

fn check_dimensions(w: u32, h: u32) -> Result<()> {
    if w == 0 || h == 0 || w > MAX_SIDE || h > MAX_SIDE || u64::from(w) * u64::from(h) > MAX_PIXELS {
        return Err("Image dimensions exceed the reducer limit.");
    }
    Ok(())
}

// Limit structural scanning to the supplied, bounded slice. Reject animations even
// when a decoder would return the first frame, and reject incomplete containers.
fn inspect_png(data: &[u8]) -> Result<()> {
    let width = data.get(16..20).ok_or("Incomplete PNG header.")?;
    let height = data.get(20..24).ok_or("Incomplete PNG header.")?;
    check_dimensions(u32::from_be_bytes(width.try_into().unwrap()), u32::from_be_bytes(height.try_into().unwrap()))?;
    if data.get(8..16) != Some(b"\0\0\0\x0dIHDR") { return Err("Invalid PNG header."); }
    let mut bytes = &data[8..];
    let mut saw_idat = false;
    while let Some(head) = bytes.get(..8) {
        let n = u32::from_be_bytes(head[..4].try_into().unwrap()) as usize;
        let kind = &head[4..];
        let end = n.checked_add(12).filter(|&len| len <= bytes.len()).ok_or("Incomplete PNG chunk.")?;
        if matches!(kind, b"acTL"|b"fcTL"|b"fdAT") { return Err("Animated PNG is not supported."); }
        if kind == b"IDAT" { saw_idat = true; }
        if kind == b"IEND" {
            return if n == 0 && saw_idat && end == bytes.len() && bytes[..12] == *b"\0\0\0\0IEND\xae\x42\x60\x82" {
                Ok(())
            } else { Err("Invalid PNG ending.") };
        }
        bytes = &bytes[end..];
    }
    Err("Missing PNG ending.")
}

fn decode_still(raw: &[u8]) -> Result<DynamicImage> {
    let cursor = Cursor::new(raw);
    if raw.starts_with(PNG) {
        inspect_png(raw)?;
        let dec = PngDecoder::with_limits(cursor, limits()).map_err(|_| "Image is corrupt or cannot be decoded.")?;
        if dec.is_apng().map_err(|_| "Invalid PNG animation state.")? { return Err("Animated PNG is not supported."); }
        decode(dec)
    } else if raw.starts_with(b"\xff\xd8\xff") {
        if !raw.ends_with(b"\xff\xd9") { return Err("Incomplete JPEG image."); }
        let dec = JpegDecoder::new(cursor).map_err(|_| "Image is corrupt or cannot be decoded.")?;
        decode(dec)
    } else if raw.starts_with(b"RIFF") && raw.get(8..12) == Some(b"WEBP") {
        let declared = u32::from_le_bytes(raw[4..8].try_into().unwrap()) as usize;
        if declared.checked_add(8) != Some(raw.len()) { return Err("Invalid WebP container length."); }
        let dec = WebPDecoder::new(cursor).map_err(|_| "Image is corrupt or cannot be decoded.")?;
        if dec.has_animation() { return Err("Animated WebP is not supported."); }
        decode(dec)
    } else { Err("Upload a still JPEG, PNG, or WebP image.") }
}

fn decode(mut decoder: impl ImageDecoder) -> Result<DynamicImage> {
    let (w, h) = decoder.dimensions();
    check_dimensions(w, h)?;
    if decoder.total_bytes() > 32_000_000 { return Err("Decoded image exceeds its limit."); }
    decoder.set_limits(limits()).map_err(|_| "Decoder rejected resource limits.")?;
    let orientation = decoder.orientation().map_err(|_| "Could not interpret image orientation.")?;
    let mut pixels = DynamicImage::from_decoder(decoder).map_err(|_| "Image is corrupt or cannot be decoded.")?;
    pixels.apply_orientation(orientation);
    Ok(pixels)
}

fn dims(width: u32, height: u32, edge: u32) -> (u32, u32) {
    let large = width.max(height);
    if large <= edge { return (width, height); }
    let fit = |side: u32| ((side * edge + large / 2) / large).max(1);
    (fit(width), fit(height))
}

fn resized(pixels: &DynamicImage, width: u32, height: u32) -> DynamicImage {
    if width == pixels.width() && height == pixels.height() {
        return if pixels.color().has_alpha() { DynamicImage::ImageRgba8(pixels.to_rgba8()) }
        else { DynamicImage::ImageRgb8(pixels.to_rgb8()) };
    }
    if !pixels.color().has_alpha() {
        let clean = pixels.to_rgb8();
        return DynamicImage::ImageRgb8(image::imageops::resize(&clean, width, height, ScaleFilter::Lanczos3));
    }
    // Resize premultiplied colors so transparent RGB values cannot bleed into edges.
    // Use rounded premultiplication and truncated unpremultiplication to keep
    // the flat transparent-pixel behavior of the original reducer.
    let mut premul = pixels.to_rgba8();
    for pixel in premul.pixels_mut() {
        let alpha = u16::from(pixel[3]);
        for c in &mut pixel.0[..3] { *c = ((u16::from(*c) * alpha + 127) / 255) as u8; }
    }
    let mut reduced = image::imageops::resize(&premul, width, height, ScaleFilter::Lanczos3);
    for pixel in reduced.pixels_mut() {
        let alpha = u16::from(pixel[3]);
        for c in &mut pixel.0[..3] {
            *c = if alpha == 0 { 0 } else { (u16::from(*c) * 255 / alpha).min(255) as u8 };
        }
    }
    DynamicImage::ImageRgba8(reduced)
}

#[derive(Default)]
struct BoundedPng { data: Vec<u8>, full: bool }
impl Write for BoundedPng {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        if self.data.len().saturating_add(data.len()) > MAX_OUTPUT {
            self.full = true;
            return Err(io::Error::other("PNG output limit"));
        }
        self.data.extend_from_slice(data);
        Ok(data.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

struct ResultImage { bytes: Vec<u8>, width: u32, height: u32 }
fn reduce(raw: &[u8], edge: u32) -> Result<ResultImage> {
    let source = decode_still(raw)?;
    let mut size = edge;
    for _ in 0..6 {
        let (width, height) = dims(source.width(), source.height(), size);
        let reduced = resized(&source, width, height);
        let color = if reduced.color().has_alpha() { ExtendedColorType::Rgba8 } else { ExtendedColorType::Rgb8 };
        let mut output = BoundedPng::default();
        let encode = PngEncoder::new_with_quality(&mut output, CompressionType::Default, FilterType::Adaptive)
            .write_image(reduced.as_bytes(), width, height, color);
        if encode.is_ok() { return Ok(ResultImage{bytes: output.data, width, height}); }
        if !output.full { return Err("Could not encode reduced PNG."); }
        size = width.max(height) * 3 / 4;
        if size < 32 { break; }
    }
    Err("Reduced PNG could not meet the 96 KiB cap.")
}

fn fixture(bytes: &[u8], edge: u32) -> Value {
    json!({"schema":1,"job_id":"23456789-0000-0000-0000-123456789abc","operation":OP,
        "input":{"image_b64":STANDARD.encode(bytes),"max_edge":edge,"output_format":"png"}})
}
pub fn self_test() -> Result<()> {
    let rgba: Vec<u8> = [190, 50, 10, 120].repeat(80 * 40);
    let mut input = Vec::new();
    PngEncoder::new(&mut input).write_image(&rgba, 80, 40, ExtendedColorType::Rgba8)
        .map_err(|_| "Could not encode the synthetic fixture.")?;
    let job = fixture(&input, 48);
    let out = execute_bytes(job.to_string().as_bytes())?;
    let result = &out["result"];
    if result["width"] != 48 || result["height"] != 24 || result["media_type"] != "image/png" {
        return Err("Incorrect synthetic reduction dimensions.");
    }
    let bytes = STANDARD.decode(result["image_b64"].as_str().ok_or("Missing image result.")?)
        .map_err(|_| "Invalid synthetic result.")?;
    let clean = decode_still(&bytes)?.into_rgba8();
    if clean.get_pixel(10, 10).0[3] != 120 || bytes.len() > MAX_OUTPUT {
        return Err("Synthetic alpha or output cap check failed.");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::codecs::{jpeg::JpegEncoder, webp::WebPEncoder};
    #[test]
    fn checks_envelope_and_local_demo() {
        assert!(self_test().is_ok());
        let mut bad = fixture(b"not an image", 48);
        assert!(execute_bytes(bad.to_string().as_bytes()).is_err());
        bad["input"]["filename"]=json!("ignored.png");
        assert!(execute_bytes(bad.to_string().as_bytes()).is_err());
        assert!(execute_bytes(&vec![b' '; MAX_ENVELOPE + 1]).is_err());
    }
    #[test]
    fn jpeg_and_webp_inputs_and_no_upscale() {
        let mut jpg = Vec::new();
        let mut webp = Vec::new();
        let pixels = [20, 40, 90].repeat(12 * 6);
        JpegEncoder::new(&mut jpg).write_image(&pixels, 12, 6, ExtendedColorType::Rgb8).unwrap();
        WebPEncoder::new_lossless(&mut webp).write_image(&pixels, 12, 6, ExtendedColorType::Rgb8).unwrap();
        for v in [&jpg, &webp] {
            let result = reduce(v, 160).unwrap();
            assert_eq!((result.width, result.height), (12, 6));
            assert!(result.bytes.starts_with(PNG));
            assert!(reduce(&v[..v.len() - 2], 160).is_err());
        }
    }
    #[test]
    fn oversized_png_preflight_and_animation() {
        let mut png = Vec::new();
        PngEncoder::new(&mut png).write_image(&[0, 0, 255], 1, 1, ExtendedColorType::Rgb8).unwrap();
        let mut huge = png.clone();
        huge[16..20].copy_from_slice(&4096_u32.to_be_bytes());
        huge[20..24].copy_from_slice(&4096_u32.to_be_bytes());
        assert!(matches!(decode_still(&huge),Err("Image dimensions exceed the reducer limit.")));
        let mut actl=Vec::new();
        crate::jobs::chunk(&mut actl,b"acTL",&[0,0,0,1,0,0,0,0]);
        png.splice(33..33,actl);
        assert!(matches!(decode_still(&png),Err("Animated PNG is not supported.")));
    }
    #[test]
    fn output_cap_downsizes_entropy() {
        let mut seed=19_u32;
        let mut rgb=vec![0u8;192*192*3];
        for x in &mut rgb {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            *x = seed as u8;
        }
        let mut png=Vec::new();
        PngEncoder::new(&mut png).write_image(&rgb,192,192,ExtendedColorType::Rgb8).unwrap();
        let out=reduce(&png,192).unwrap();
        assert!(out.width<192 && out.height==out.width && out.bytes.len()<=MAX_OUTPUT);
    }
}
