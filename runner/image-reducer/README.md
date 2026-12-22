# Image Reducer Rust recipe

Isolated CLI port of TaskRunner commit `7f87ef1ff8d6e87c45f6b9f38496c13d6b9a89a3`,
`deploy/vps-live/taskrunner-collections/image_reduce.py`. No worker polling, network,
job launch or release changes occur here. Run from the dedicated rootless Podman lane
once a reviewed image/binary binding and fixtures are approved.

- Reads bounded raw JPEG, PNG or WebP from stdin. Outputs a fresh PNG or
  WebP on stdout, default PNG with a 160 px bounding box. Accepted
  `--edge` values: 48, 64, 96, 128, 160, 192. Never upscales.
- Rejects animation, invalid options, oversized input, invalid dimensions
  and truncated data. Restricts decoder allocations and output; process
  resource limits supplement the rootless Podman job limits.
- Rust uses the locked image crate for decoding, orientation, resizing and
  PNG encoding. Rust bindings call the Debian libwebp encoder directly at quality 76,
  method 2, using the 1.5 public ABI. No first-party C is built. Link only the reviewed distro library.
- Ordinary invalid input exits 2, runtime failure exits 3. No customer data is
  stored or printed on stderr.
- This is not a byte-identical reimplementation of Pillow. A category/format check
  cannot authorize old digest-bound fixture scopes; release stays gated pending
  independent result verification and new signed pins. PNG deflate/filter choices
  and pixel resampling may differ. The fixture test can explicitly enforce the
  old pins, and must fail when any expected output differs.

Build: `cargo build --locked --offline --release`
(on Linux, with checked-in locked dependencies cached and libwebp headers available).

Test: `python3 fixtures/verify.py target/release/microrunner-image-reducer`.
Add `--require-existing-proof` to require all three existing Kamaji fixture digests.
Inputs and expected digests are from the same exact TaskRunner pin,
`staged/image-worker-first/private_fixture_catalog.py`.
