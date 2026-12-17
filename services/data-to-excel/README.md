# Data-to-Excel Podman review artifact

This is a single typed snapshot -> XLSX process. It has no listener, credentials, scheduler, agreement logic, customer authorization, or read/write path arguments. It accepts one validated closed plain snapshot through bounded stdin and returns one workbook through stdout (or a fixed error with no workbook). The existing Collections service still authenticates the owner and prepares the closed non-secret snapshot before any customer dispatch is considered.

The exporter is the byte-identical Windows Worker `worker-core/src/data_excel.rs` from source commit `592346d` (Git blob `1f45b45e513febcc316decb3c38fedf0e0579758`); the exact key-set helper is copied from its jobs module. Deliberately pin `serde_json` 1.0.157, `zip` 9.9.0, and the `flate2` 1.1.11 default Rust backend selected transitively by PNG in that Worker. The Python VPS exporter is not the binary reference: its ZIP metadata is different. Any future exporter change must match the Windows source or receive a new variant.

## Offline build and host proof

Build elsewhere, using the existing Rust and Cargo cache, never at app startup:

```sh
export CARGO_TARGET_DIR=/path/on/build-volume/mr-excel-target
cargo test --offline --locked
RUSTFLAGS='-C target-feature=+crt-static' cargo build --release --offline --locked --target x86_64-unknown-linux-gnu
exe="$CARGO_TARGET_DIR/x86_64-unknown-linux-gnu/release/microrunner-data-to-excel"
python3 -B verify.py "$exe" /optional/taskrunner-access/source
```

Expected fixture digest: `4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb`, the pre-existing Kamaji Native reference. The optional source argument directly tests the existing production XLSX verification function, but never imports enrollment state or uses external services.

After host proof, place only the verified static executable and Containerfile in an empty review build context. Build from scratch with `podman build --pull=never --network=none`; record exact architecture and immutable image ID. The intended sandbox is rootless with dedicated resource delegation, readonly root filesystem, no network, all capabilities dropped, no new privileges, bounded stdin/output/deadline, and verified cleanup. Do not test in shared production Podman storage. No Podman image/runtime is marked qualified by these host tests, and neither this artifact nor the fixture enables a customer ticket, agreement or routing.
