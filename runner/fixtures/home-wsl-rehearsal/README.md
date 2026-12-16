# Home WSL cold-start rehearsal

These are local test-only entry points, not a production launcher or startup hook. The Home distro and UID are explicit. The privileged bootstrap accepts no arguments or service payloads. Only its root-owned, checksum-verified fixture is run; the test workload runs as the existing unprivileged Worker account. The temporary manager and container branches have bounded resources; original/global controller settings are not changed. Keep the production Worker and existing agreements separate.

Checks on Home:
- The Windows x64 review transport compiled and executed natively using the existing build toolchain. Three parser tests passed. Real read-only WSL inventory rejected a missing distro; injected launcher fixture checked exact no-shell arguments, WSL1 denial, and unqualified-result transport.
- A cold start was performed only after the dedicated MicroRunner-Core WSL distro was idle. The bootstrap rebuilt the private /run user directory and temporary cgroup. A real rootless container passed the original UID/network/read-only/resource assertions.
- The cold-path namespace keeper is initialized outside the transient test subtree. Cleanup waits for asynchronous process exit, then verifies the test cgroup is gone. No rehearsal cgroups remained and the running Windows Worker process was unchanged.

This is still a local laboratory result. The customer path must not use this test helper as a dispatcher. The Windows Worker must consume a separately reviewed root-owned bootstrap with verified installation and fixed arguments. Exercise repeatability and the service and agreement gates before enabling WSL Runtime.
