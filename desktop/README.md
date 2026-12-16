# Graphical MicroRunner-Linux

This ports the actual V3 Windows Worker shell (Vue/Tauri, Rust backend), not the older Slint prototype. The Linux runtime pane shows observations, not service eligibility. The Rust adapter exposes read-only diagnostics. Pairing, agreement or settings changes, dispatch, and service qualification are not wired. Browser preview labels its record as captured diagnostics and never contacts Kamaji.

Use tools/Build-V3Preview.ps1 with the existing V3 node_modules cache; it needs no dependency download for the preview. The Browser smoke verifies all 11 sections through an ephemeral loopback listener with a headless browser. The versioned build folder beside the Debian image contains the Rust binary, graphical assets, screenshot, and checksums.

Native Tauri requires a Debian build environment with GTK 3 and WebKitGTK 4.1 development libraries: https://v2.tauri.app/start/prerequisites/. Compile against Debian 13 (not a newer Ubuntu libc baseline). The appliance needs the corresponding runtime libraries and a minimal graphics session, not a full desktop. Keep tty2 recovery and the Worker daemon independent of the fullscreen UI.
