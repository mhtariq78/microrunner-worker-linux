# Data-to-Excel pinned qualification fixture

Fixed synthetic JSON in and the exact reviewed workbook out. Nothing accepts caller content, image IDs or a shell command. The Alpine/WSL and native Linux qualification runner use the same approved OCI config digest and file-backed subprocess path. Exact golden result SHA-256: 4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb.

The operator stages the approved OCI archive only after verifying archive SHA-256 76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030 and manifest sha256:e66eb50a7153b1c5f63610d2898bb9f88f24205f1d997149c912e908c03da2a3. The adapter checks local config image identity and amd64 without pulling. It requires a dedicated scope named mr-data-excel-check-<16-lowercase-hex> (one CPU, 256 MiB, zero swap, 96 PIDs), with the runner in its manager subgroup and Podman delegated to its containers subgroup (one CPU, 128 MiB, zero swap, 32 PIDs) and a private UID-owned VFS store named /tmp/mr-data-excel-store-<same-hex> with store/run/tmp subdirectories, all mode 0700. The executable store is separate from the noexec private runtime directory, which holds only synthetic input and captured output.

A passing run verifies the workbook and exact named-container removal, not Kamaji enrollment, consent or evidence authenticity. No live routing is enabled. The enclosing host supervisor must remove its cgroup and private storage even on interruption.

Home dedicated WSL: six shared runner unit tests passed. The unbounded command was rejected, then the scoped portable amd64 build matched the exact workbook and removed the private cgroup and VFS store. The existing Windows Worker process did not change.
