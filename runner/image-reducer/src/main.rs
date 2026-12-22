mod webp;
use image::{codecs::png::{CompressionType, FilterType, PngEncoder}, imageops::FilterType::Lanczos3,
    DynamicImage, GenericImageView, ImageDecoder, ImageEncoder, ImageFormat, ImageReader, Limits};
use std::io::{self, Cursor, Read, Write};

const INPUT: usize = 2 * 1024 * 1024;
const OUTPUT: usize = 96 * 1024;
const MAX_SIDE: u32 = 4096;
const MAX_PIXELS: u64 = 4_000_000;
const EDGES: [u32; 6] = [48, 64, 96, 128, 160, 192];
const CORRUPT: &str = "Image is corrupt or could not be decoded.";
const DIMENSIONS: &str = "Image dimensions exceed the icon input limit.";
const ANIMATION: &str = "Animated images are not supported.";
const TEMPORARY: &str = "Image processing is temporarily unavailable.";

#[derive(Clone, Copy)]
enum Output { Png, Webp }

fn format(data: &[u8]) -> Result<ImageFormat, &'static str> {
    if data.starts_with(b"\x89PNG\r\n\x1a\n") { Ok(ImageFormat::Png) }
    else if data.starts_with(b"\xff\xd8\xff") { Ok(ImageFormat::Jpeg) }
    else if data.starts_with(b"RIFF") && data.get(8..12) == Some(b"WEBP") { Ok(ImageFormat::WebP) }
    else { Err("Upload a JPEG, PNG, or WebP still image.") }
}

fn reject_animation(data: &[u8], kind: ImageFormat) -> Result<(), &'static str> {
    let (mut at, end) = match kind {
        ImageFormat::Png => (8usize, data.len()),
        ImageFormat::WebP => {
            let n = u32::from_le_bytes(data[4..8].try_into().unwrap()) as usize;
            let end = n.checked_add(8).filter(|n| *n <= data.len()).ok_or(CORRUPT)?;
            if end < 12 { return Err(CORRUPT); }
            (12, end)
        }
        _ => return Ok(()),
    };
    let mut png_text = 0usize;
    let mut png_image_ended = false;
    while at < end {
        let header = data.get(at..at+8).ok_or(CORRUPT)?;
        let (name, size, overhead, pad) = if kind == ImageFormat::Png {
            (&header[4..8], u32::from_be_bytes(header[..4].try_into().unwrap()) as usize, 12, 0)
        } else {
            let n = u32::from_le_bytes(header[4..8].try_into().unwrap()) as usize;
            (&header[..4], n, 8, n & 1)
        };
        let next = at.checked_add(overhead).and_then(|n| n.checked_add(size))
            .and_then(|n| n.checked_add(pad)).filter(|n| *n <= end).ok_or(CORRUPT)?;
        if matches!(name, b"acTL" | b"fcTL" | b"fdAT" | b"ANIM" | b"ANMF")
            || (name == b"VP8X" && size > 0 && data[at+8] & 0x02 != 0) {
            return Err(ANIMATION);
        }
        if kind == ImageFormat::Png && matches!(name, b"iTXt" | b"zTXt" | b"tEXt") {
            png_text = png_text.checked_add(size).ok_or(CORRUPT)?;
            if size > 128 * 1024 || png_text > 256 * 1024 { return Err(CORRUPT); }
        }
        if kind == ImageFormat::Png && name == b"IEND" {
            png_image_ended = true;
            break;
        }
        at = next;
    }
    if kind == ImageFormat::Png && !png_image_ended { return Err(CORRUPT); }
    Ok(())
}

fn encode(img: &DynamicImage, output: Output) -> Result<Option<Vec<u8>>, &'static str> {
    let (width,height) = img.dimensions();
    let data = img.as_bytes();
    let channels = img.color().channel_count();
    match output {
        Output::Png => {
            struct Bounded(Vec<u8>);
            impl Write for Bounded {
                fn write(&mut self, b: &[u8]) -> io::Result<usize> {
                    if b.len() > OUTPUT - self.0.len() { return Err(io::Error::other("output cap")); }
                    self.0.extend_from_slice(b);
                    Ok(b.len())
                }
                fn flush(&mut self) -> io::Result<()> { Ok(()) }
            }
            let mut dest = Bounded(Vec::new());
            let ret = PngEncoder::new_with_quality(&mut dest, CompressionType::Default, FilterType::Adaptive)
                .write_image(data, width, height, img.color().into());
            match ret {
                Ok(()) => Ok(Some(dest.0)),
                Err(image::ImageError::IoError(e)) if e.to_string() == "output cap" => Ok(None),
                Err(_) => Err(TEMPORARY),
            }
        }
        Output::Webp => webp::encode(data,width,height,channels,OUTPUT).map_err(|_| TEMPORARY),
    }
}

fn resize(img: DynamicImage, edge: u32) -> DynamicImage {
    if let DynamicImage::ImageRgba8(mut rgba) = img {
        // Match Pillow's RGBa resize convention: filter premultiplied samples,
        // so invisible source colors cannot bleed across transparent edges.
        for p in rgba.pixels_mut() {
            let a = u16::from(p.0[3]);
            for c in &mut p.0[..3] { *c = ((u16::from(*c)*a+127)/255) as u8; }
        }
        let mut rgba=DynamicImage::ImageRgba8(rgba).resize(edge,edge,Lanczos3).into_rgba8();
        for p in rgba.pixels_mut() {
            let a = u16::from(p.0[3]);
            if a != 0 && a != 255 {
                for c in &mut p.0[..3] { *c = ((u16::from(*c)*255/a).min(255)) as u8; }
            }
        }
        DynamicImage::ImageRgba8(rgba)
    } else {
        img.resize(edge,edge,Lanczos3)
    }
}

fn decode_error(err: image::ImageError) -> &'static str {
    if matches!(err,image::ImageError::Limits(_)) { DIMENSIONS } else { CORRUPT }
}

fn reduce(data: &[u8], edge: u32, output: Output) -> Result<Vec<u8>, &'static str> {
    if data.is_empty() || data.len() > INPUT { return Err("Image must be nonempty and no larger than 2 MiB."); }
    if !EDGES.contains(&edge) { return Err("Unknown icon size or output format."); }
    let kind = format(data)?;
    reject_animation(data,kind)?;
    let mut reader = ImageReader::with_format(Cursor::new(data),kind);
    let mut limits = Limits::default();
    limits.max_image_width = Some(MAX_SIDE);
    limits.max_image_height = Some(MAX_SIDE);
    limits.max_alloc = Some(48 * 1024 * 1024);
    reader.limits(limits.clone());
    let mut decoder = reader.into_decoder().map_err(decode_error)?;
    let (w,h) = decoder.dimensions();
    if w == 0 || h == 0 || w > MAX_SIDE || h > MAX_SIDE || u64::from(w)*u64::from(h) > MAX_PIXELS {
        return Err(DIMENSIONS);
    }
    decoder.set_limits(limits).map_err(decode_error)?;
    let orientation = decoder.orientation().map_err(decode_error)?;
    let mut img = DynamicImage::from_decoder(decoder).map_err(decode_error)?;
    img.apply_orientation(orientation);
    let mut img = if img.color().has_alpha() {
        DynamicImage::ImageRgba8(img.into_rgba8())
    } else {
        DynamicImage::ImageRgb8(img.into_rgb8())
    };
    if img.width().max(img.height()) > edge { img = resize(img,edge); }
    for _ in 0..6 {
        if let Some(bytes) = encode(&img, output)? { return Ok(bytes); }
        let next = img.width().max(img.height()) * 3 / 4;
        if next < 32 { break; }
        img = resize(img,next);
    }
    Err("Image could not meet the 96 KiB output cap.")
}

fn arguments() -> Result<(u32, Output), &'static str> {
    let mut edge = 160;
    let mut output = Output::Png;
    let mut args = std::env::args_os().skip(1);
    while let Some(key) = args.next() {
        let val = args.next().ok_or("Unknown icon size or output format.")?;
        match (key.to_str(),val.to_str()) {
            (Some("--edge"),Some(s)) => edge = s.parse().ok().filter(|n| EDGES.contains(n)).ok_or("Unknown icon size or output format.")?,
            (Some("--format"),Some("png")) => output = Output::Png,
            (Some("--format"),Some("webp")) => output = Output::Webp,
            _ => return Err("Unknown icon size or output format."),
        }
    }
    Ok((edge,output))
}

fn process_limits() -> io::Result<()> {
    for (resource,max) in [(libc::RLIMIT_AS,256*1024*1024),(libc::RLIMIT_CPU,5),(libc::RLIMIT_CORE,0)] {
        let mut current = libc::rlimit {rlim_cur:0,rlim_max:0};
        if unsafe { libc::getrlimit(resource,&mut current) } != 0 { return Err(io::Error::last_os_error()); }
        current.rlim_max = current.rlim_max.min(max);
        current.rlim_cur = current.rlim_cur.min(current.rlim_max);
        if unsafe { libc::setrlimit(resource,&current) } != 0 { return Err(io::Error::last_os_error()); }
    }
    Ok(())
}

fn main() {
    let result = (|| -> Result<(),(&'static str,i32)> {
        let (edge,output)=arguments().map_err(|e|(e,2))?;
        process_limits().map_err(|_|(TEMPORARY,3))?;
        let mut data=Vec::new();
        io::stdin().lock().take((INPUT+1) as u64).read_to_end(&mut data).map_err(|_|(TEMPORARY,3))?;
        let bytes=reduce(&data,edge,output).map_err(|e|(e,if e == TEMPORARY {3}else{2}))?;
        io::stdout().lock().write_all(&bytes).map_err(|_|(TEMPORARY,3))?;
        Ok(())
    })();
    if let Err((message,code))=result { eprintln!("{message}"); std::process::exit(code); }
}
