# Home Debian WSL Podman qualification batch

Run all registered service recipes with **one command**. Excel, Image Reducer (PNG), Static Web Hosting, and Word-to-PDF use the same review distro and independent stores and systemd scopes. A missing or mismatched image blocks only its service; a failed test does not suppress independent checks. The batch deliberately runs the services serially inside one invocation so large image unpacking does not compete with a conversion's CPU and memory limits.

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
