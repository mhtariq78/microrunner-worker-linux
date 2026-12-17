# Data-to-Excel Home review build evidence

- Exact existing Windows export implementation: Git blob `1f45b45e513febcc316decb3c38fedf0e0579758`; locked compressor explicitly matches the Windows Worker feature graph.
- Four original Rust tests passed. Host CLI re-ran the fixture with deterministic exact bytes, verified five ZIP members / literal cells, rejected unknown answer keys, an aggregate job, oversized input and unexpected arguments, and passed Kamaji’s unchanged `native_collections_adapter.verify_xlsx`.
- Platform `linux/amd64`: GNU static PIE ELF. Executable SHA-256 `a1389b15bd90650214e40e941b65aa48f997852f74eda2e9658e67987de32594`; fixture SHA-256 `4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb`.
- Shared local OCI writer from the Image Reducer review validated the static binary and made a scratch OCI layout with entrypoint `/worker`, no args and UID/GID `65532:65532`. OCI manifest `sha256:e66eb50a7153b1c5f63610d2898bb9f88f24205f1d997149c912e908c03da2a3`; corresponding archive SHA-256 `76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030`.
- Evidence is Linux host and image packaging only, not Podman execution, customer readiness, or approval to load. No shared image store, Worker, deployment, or live route was changed. Container execution and cleanup must pass as a separate run before using this variant.
