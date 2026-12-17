# Linux Image Reducer (review)

This reproduces the bounded decoder used by the Windows Native Image Reducer: JPEG, PNG and WebP still images in; clean PNG out at up to 160 pixels and 96 KiB. It has no filesystem path, network probe, or listener. It is not connected to customer routing.

Build from Home's existing Cargo cache, offline:

    RUSTFLAGS="-C target-feature=+crt-static" cargo test --offline --locked --release --target x86_64-unknown-linux-gnu --bin mr-image-decoder
    RUSTFLAGS="-C target-feature=+crt-static" cargo build --offline --locked --release --target x86_64-unknown-linux-gnu --bin mr-image-decoder

Use the reviewed binary's SHA-256 with `services/tools/build-local-oci.py` to make a non-root scratch OCI layout. The caller supplies only the fixed argument `--decode` and bounded stdin. Do not make OCI reference names or arguments customer-controlled. A host-level test or image digest alone does not qualify a Worker; the Podman lane still must prove exact bytes, resource constraints, no unintended network, cleanup, and Kamaji verification under the real Worker identity.
