# Home Debian WSL Podman qualification batch

Run all registered service recipes with **one command**. Excel, Image Reducer (PNG), Static Web Hosting, Word-to-PDF, and the media control-plane tier use the same review distro and independent stores and systemd scopes. A missing or mismatched image blocks only its service; a failed test does not suppress independent checks. The batch deliberately runs the services serially inside one invocation so large image unpacking does not compete with a conversion's CPU and memory limits.

## Run the full batch

Use PowerShell 7 on Home from the Linux Worker checkout. The existing `MicroRunner-Debian13-Review` distro must be registered and stopped; the batch will not take over a running distro.

```powershell
$stamp = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss')
./tools/podman-qualification-batch/Invoke-PodmanQualificationBatch.ps1 -ArtifactsRoot 'G:\MicroRunner-Builds' -Report "G:\MicroRunner-Builds\podman-qualification-$stamp.json"
```

- Add `-Service word-to-pdf` to retest one service, or `-Service image-reducer,static-web-hosting` for a subset.
- Add `-VerifyInputs` to check pins and paths without starting WSL; the results are not passes.
- Run `Test-QualificationBatch.ps1` with `-ArtifactsRoot` and an existing `-ScratchRoot` to test missing/tampered input, filter behavior, and the separation between fixture validation and promotion.
- Read the one JSON report for each service's scope, result, reason, time, evidence, and pinned artifacts. Exit 0 means all **selected** checks passed (or all inputs verified in input-only mode); exit 1 means a fixture or cleanup failed; exit 2 means a selected check could not run. Out-of-scope rows do not cause an otherwise green selected batch to fail.

## Extending and promoting

`manifest.json` is the batch's fixture registry, not the full product catalog. Add the exact fixture path, SHA-256, a reviewed shell recipe, execution budget, positive evidence marker and scoped systemd unit for each next service or variant. A Linux recipe is separable from the Windows launcher, but this orchestration has only been tested in Home's Debian WSL review distro.

`pass` means the local pinned service fixture ran and matched its expected evidence. `eligible_for_protected_validation` lists those independent passes; an unrelated failure does not remove them. `customer_enable_service_ids` is deliberately empty. Production Kamaji still has to verify current runtime qualification, the enrolled Worker's saved service agreement, the pinned release, a separate signed end-to-end result and service-specific public routing. Do not treat a local report or a successful process exit as a signed result or as authorization to publish. Failed, missing, unregistered and out-of-scope checks never alter live dispatch or opt-in state.

## Media coverage

The media tier reuses the pinned Python-capable OCI as a **test base**. It mounts pinned Kamaji source read-only and opens only anonymous loopback ports inside a container with networking disabled. The report has independent component entries for one-to-one and group text, attachment exchange, voice/video signaling, presenter/viewer controls, both Meetup coordinators and streaming route-health decisions. Run only this tier with -Service media-control-plane when iterating. It never opens a microphone, camera, public port, Cloudflare tunnel, or TURN connection. Live track flow, browser playback under real routing, and TURN/public tunnel proof remain explicitly blocked. Do not interpret a pass in one test tier as a live media pass.


### Home run evidence, 17 December 2026

- batch-home-20261217-052115.json: all four original recipes passed in one invocation. Excel 4.58 s, PNG 9.49 s, Static Hosting 75.32 s, Word-to-PDF 311.25 s including cold image preload.
- batch-media-20261217-052900.json: the media tier was added and then passed all 12 named checks using the same runner's targeted mode. The default command now includes this tier. These are two observed runs, not one observed run of all five tiers together.
- Copies of the JSON reports are retained with the verified 0.1.5 candidate artifacts on Home. No customer route was promoted.
