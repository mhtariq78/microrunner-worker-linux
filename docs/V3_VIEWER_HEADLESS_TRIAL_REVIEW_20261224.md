# V3 Viewer headless guarded trial review

## Actual December 24 outcome

The initial temporary SSH transfer is proven: host fingerprint confirmed at the local Debian console; Home key authenticated as mr-admin only. The 71-file V3 package was transferred over pinned SSH and staged under the immutable reviewed manifest. The previous review trial used a lower drop-in priority and the wrong original gateway path. The actual gateway /usr/lib/microrunner/worker-lan-https has the reviewed SHA256 956b80f0be2d93ccfa128c7a05972215d10db4b9003ae8424bcc87c095b746d3; the observed later drop-in is 70-microrunner-worker-https-browser-origin.conf.

A narrowly adapted first real trial at 19:41 PKT failed closed when the new executable was not observed immediately after restart. Actual rollback verified: old HTTPS HTML digest 7b163da426baa5e1bd33ab57561773a0d01209310d42c846fb88c24e74dfe811, HTTP 200, old gateway resumed, trial override absent, batch PID794 and control PID593311 unchanged, public portal 200. The old unit is Type=simple, so an exec startup race is plausible, not proven: the non-root temporary SSH account is not authorized to read the system journal. No V3 live claim. No permanent SSH recovery or renewed Kamaji lease claim.

## Reviewed fix

- Authorize only the legacy or alternate reviewed original executable, require exact alternate binary SHA, verify the complete original command, and use a late 90-priority override without rewriting any original drop-in.
- Verify the **loaded command** and two consecutive observations of the exact executable and stable PID within a bounded startup wait after restart. A later overriding command fails immediately; a stale process or missing executable fails and restores previous state. Never accept mere active state.
- Preserve exact bundle manifest, original baseline and Worker PID protections, independent mTLS result hash and automatic 180-second rollback.
- Root-side viewer_trial_proof.py permits an explicitly approved, one-invocation viewer-only trial with a private non-root spool. Publishes a root-owned nonce/digest/expiry challenge. Only a signed exact independent mTLS observation under a separately pinned Ed25519 observer identity can confirm it. No arbitrary commands or root SSH are accepted. Invalid signature, wrong digest/nonce, expiry, symlink, timeout or Worker PID change cannot authorize completion.
- Home observe-viewer-trial.ps1 reads only current root-owned challenge metadata through separately authorized, pinned SSH; retrieves actual HTML using the existing paired certificate with normal TLS validation, signs the exact tuple, and atomically transfers the signature. It requires an existing valid SSH grant and a separately approved observer signing key. It does not extend or create credentials.
- Operator installation and root invocation must be from a verified protected release, never via raw unsigned downloaded Python. After the one-time authorized root step, the proof/confirmation exchange is headless. Permanent QR recovery and actual Admin roles still need independent live acceptance. The temporary key expiration is not silently extended.

## Validation

15 isolated WSL tests passed, including real SSH Ed25519 signatures, fail-closed startup, stale/wrong command rejection, nonce and HTML binding, expiry, symlink rejection, headless success and rollback on invalid proof. Home PowerShell observer syntax parsed. Actual Debian replacement startup needs a new controlled root-authorized trial, and live Admin/SSH pairing remains pending. The canonical staged V3 bundle has not been changed. No policy, lease, production job delivery or host security settings changed.

## Actual production viewer and durable recovery, 20:34 PKT December 24

The signed root setup installed only the reviewed private recovery modules and
dedicated service. The first grant caught a Type=simple listener-start race
(connection refused; grant rolled back, only dedicated host key retained).
The signed resume waited for an actual SSH protocol banner, validated the
recovery-only baseline delta, enabled the independently rooted recovery
listener on port 18822, and retained root/password/forwarding denial. A
distinct passphrase-protected Home key has a 30-day approved LAN grant;
private key and encrypted passphrase remain in ACL-protected storage on Home,
never on Debian. Physical host fingerprint verified and actual mr-admin
login succeeded on port 18822. Service active and enabled; reboot persistence
still awaits a future authorized reboot check. No remote root access.

The headless viewer trial then delivered actual signed exact HTML proof for
nonce dce1a0838317cefb and activated successfully. Browser gateway PID1347552,
versioned bundle and measured mTLS HTML SHA256 4e00626c153d23fdbd479c9232a9b9830c0f8b71bdc1e14507baa1bfc8cf7cbd;
all three referenced frontend assets returned HTTP200 with the reviewed
manifest hashes. Batch PID794 and control PID593311 remained unchanged;
public portal HTTP200. Native and paired Admin controls are not yet activated.

Actual legacy enrollment broker status: registered, same Worker
0bc2bfc750b3b857d130a51e66597a65; read-only lease request returns
lease_unavailable. Thus check-in remains unconfirmed; the viewer transition
does not manufacture a fresh lease or dispatch claim.

The source recovery readiness fix adds a bounded wait for the exact SSH
banner and retains fail-closed deadline, wrong banner and rollback behavior.
Six recovery tests passed. The live runtime module is the reviewed original
with the boot-time grant startup adapter; the new source fix must be included
in a future verified release.
