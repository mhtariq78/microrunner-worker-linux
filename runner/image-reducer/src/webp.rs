//! Minimal safe wrapper around the pinned distro libwebp 1.5 public encoder ABI.
//! Structure layout follows <webp/encode.h> (WEBP_ENCODER_ABI_VERSION 0x0210).
use std::{ffi::{c_float,c_int,c_void}, mem::MaybeUninit, ptr};

const ABI:c_int=0x0210;
const DEFAULT_PRESET:c_int=0;
const ERROR_BAD_WRITE:c_int=8;

#[repr(C)]
struct Config {
    lossless:c_int, quality:c_float, method:c_int, image_hint:c_int,
    target_size:c_int, target_psnr:c_float, segments:c_int, sns_strength:c_int,
    filter_strength:c_int, filter_sharpness:c_int, filter_type:c_int, autofilter:c_int,
    alpha_compression:c_int, alpha_filtering:c_int, alpha_quality:c_int, pass:c_int,
    show_compressed:c_int, preprocessing:c_int, partitions:c_int, partition_limit:c_int,
    emulate_jpeg_size:c_int, thread_level:c_int, low_memory:c_int, near_lossless:c_int,
    exact:c_int, use_delta_palette:c_int, use_sharp_yuv:c_int, qmin:c_int, qmax:c_int,
}

type Writer = unsafe extern "C" fn(*const u8, usize, *const Picture) -> c_int;
type Progress = unsafe extern "C" fn(c_int,*const Picture) -> c_int;

#[repr(C)]
struct Picture {
    use_argb:c_int, colorspace:c_int, width:c_int, height:c_int,
    y:*mut u8, u:*mut u8, v:*mut u8, y_stride:c_int, uv_stride:c_int,
    a:*mut u8, a_stride:c_int, pad1:[u32;2],
    argb:*mut u32, argb_stride:c_int, pad2:[u32;3],
    writer:Option<Writer>, custom_ptr:*mut c_void, extra_info_type:c_int,
    extra_info:*mut u8, stats:*mut c_void, error_code:c_int,
    progress_hook:Option<Progress>, user_data:*mut c_void, pad3:[u32;3],
    pad4:*mut u8, pad5:*mut u8, pad6:[u32;8],
    memory:*mut c_void, memory_argb:*mut c_void, pad7:[*mut c_void;2],
}

#[link(name="webp")]
unsafe extern "C" {
    fn WebPGetEncoderVersion()->c_int;
    fn WebPConfigInitInternal(config:*mut Config,preset:c_int,quality:c_float,version:c_int)->c_int;
    fn WebPValidateConfig(config:*const Config)->c_int;
    fn WebPPictureInitInternal(picture:*mut Picture,version:c_int)->c_int;
    fn WebPPictureImportRGB(picture:*mut Picture,pixels:*const u8,stride:c_int)->c_int;
    fn WebPPictureImportRGBA(picture:*mut Picture,pixels:*const u8,stride:c_int)->c_int;
    fn WebPEncode(config:*const Config,picture:*mut Picture)->c_int;
    fn WebPPictureFree(picture:*mut Picture);
}

struct Output { data:*mut u8, cap:usize, len:usize }

// C calls synchronously from WebPEncode, which owns the Picture; custom_ptr
// references the live Output on our stack. No allocation or unwinding here.
unsafe extern "C" fn write(data:*const u8,len:usize,picture:*const Picture)->c_int {
    if len == 0 {return 1}
    if data.is_null() || picture.is_null() {return 0}
    let out=unsafe {(*picture).custom_ptr.cast::<Output>().as_mut()};
    let Some(out)=out else {return 0};
    let Some(next)=out.len.checked_add(len).filter(|n| *n<=out.cap) else {return 0};
    // libwebp owns data, and destination is a distinct, initialized Rust buffer.
    unsafe {ptr::copy_nonoverlapping(data,out.data.add(out.len),len)};
    out.len=next;
    1
}

struct OwnedPicture(Picture);
impl Drop for OwnedPicture {
    fn drop(&mut self) {unsafe {WebPPictureFree(&mut self.0)}}
}

pub fn encode(pixels:&[u8],width:u32,height:u32,channels:u8,limit:usize)->Result<Option<Vec<u8>>,()> {
    let channels=usize::from(channels);
    if !matches!(channels,3|4) || !(1..=192).contains(&width) || !(1..=192).contains(&height) {return Err(())}
    let stride=width as usize*channels;
    if pixels.len()!=stride*height as usize {return Err(())}
    let mut config=MaybeUninit::<Config>::uninit();
    let mut picture=MaybeUninit::<Picture>::uninit();
    // The public C entry points check the ABI before filling the structs.
    unsafe {
        if WebPGetEncoderVersion()!=0x010500 {return Err(())}
        if WebPConfigInitInternal(config.as_mut_ptr(),DEFAULT_PRESET,76.,ABI)==0
            || WebPPictureInitInternal(picture.as_mut_ptr(),ABI)==0 {return Err(())}
        let mut config=config.assume_init();
        let mut picture=OwnedPicture(picture.assume_init());
        config.method=2;
        if WebPValidateConfig(&config)==0 {return Err(())}
        let mut bytes=vec![0;limit];
        let mut out=Output {data:bytes.as_mut_ptr(),cap:limit,len:0};
        picture.0.use_argb=1;
        picture.0.width=width as c_int;
        picture.0.height=height as c_int;
        picture.0.writer=Some(write);
        picture.0.custom_ptr=(&mut out as *mut Output).cast();
        let input=if channels==4 {WebPPictureImportRGBA} else {WebPPictureImportRGB};
        if input(&mut picture.0,pixels.as_ptr(),stride as c_int)==0 {return Err(())}
        if WebPEncode(&config,&mut picture.0)==0 {
            return if picture.0.error_code==ERROR_BAD_WRITE {Ok(None)} else {Err(())}
        }
        if out.len==0 {return Err(())}
        bytes.truncate(out.len);
        Ok(Some(bytes))
    }
}
