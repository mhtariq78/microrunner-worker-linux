# Combined release review — 2026-12-22

The currently enrolled Debian AMD64 Worker remains on the verified V2 PNG release. Do not install this candidate over an active scoped release until the exact new build has been qualified, fresh policy has been independently signed, local agreements have been reviewed, current jobs drained, and rollback prepared.

## New batch build

- Rust source commit `385e5ed1716f2dd100f2b11ac5fe8362742d1da5`; exact source archive SHA256 `290bd1cfc6c7cdf49602fce543bb2b1ee3d25755fd4849858a04f71a362db887`.
- Native Debian 13 Rust offline tests: **65 passed, 0 failed, 3 fixture-dependent ignored**. Native optimized build passed. Binary SHA256 `144d4204a996df840ed1c554682dd98bb9db8876714c3504b788269ff175ad01`.
- Default-off review package `microrunner-debian-batch_0.1.2~combinedreview1_amd64.deb`, SHA256 `ba1f7fa72ba3197a3be7645176698864b93b6e7ce33adc46c52c397835f9c7df`; dpkg inspection confirmed ELF AMD64, required glibc >=2.39, no maintainer start scripts, no credentials or policy. Package includes checked review-only Python helpers under `/usr/share/microrunner/debian-release/tools/`.
- Batch candidate includes deterministic Image Reducer PNG, Synthetic fixture and privacy-minimized closed Analytics summary; each exact image/manifest needs target-specific qualification and consent before enabling. Excel remains parked.
- New bounded Word sample container: `sha256:215b0ad56141727b1e9535d174d9a63a29b3bf94f8d40c2f627d60b78b26ef91`, archive SHA256 `4e6be9dbde1f9373436eedd4d6f60ef0f56eb45590a939ebb76dbfbb981ea9a2`. Fresh native rootless conversion produced one-page 21627-byte PDF with exact normalized equality to prior fixture (only generated timestamps, IDs and checksum removed). Cold image preload requires additional disk and RAM headroom; do not preload blindly onto the current small guest. Full arbitrary DOCX remains a separate streamed-artifact scope, not claimed qualified by the sample.
- Synthetic fixture exact rootless OCI output `d456cbd5a432821223c1b7ff01e3bcdf49884adbeb614d72e250fb5a8abf3895`. Actual target acceptance and authorization remain outstanding.

## Session lane

The Kamaji staged overlay contains all eleven media backends, signed per-session admission and pinned-route capacity checks. New loopback backend factory passed independent actual HTTP lease admission/replay checks for all eleven, including real certificate-verified Meetup child session requests, and rejects wrong host and missing child TLS. This is not a signed production route or cloud tunnel qualification. The production protected health/route factory, exact image, launcher, static publication and public tunnel/relay proofs must still be completed. Direct Whiteboard and virtualization remain separate scopes.

Existing live PNG release and public fallback/control services are unchanged. A reachable service page is not a verified Worker-executed job. The final rollout must prove via ordinary Portal requests and signed Kamaji receipt/route logs, and preserve rollback on failure.

Review2 package with same exact tested Rust binary and reviewed session-host/route supervisor helpers: SHA256 3fe0161fa0c45081b365b012655257b9fc726fc0da1f652e94307377cd8952b7. Host tests four passed (real TLS origin, Podman control rejection, independent signed release and consent, generated health invalidation). All eleven actual OCI local session tests passed, not public relay qualification. Source hashes and release manifest recorded in Kamaji review. New target deterministic qualifier manifest SHA 1e417d786b1cfb8097eae5625254cb19c3d939ad1c74e842935a23697913a63b. Actual enrolled proof pending. Hybrid earlier FF to 748b865, latest review sync when reachable.
