# Dependency matrix

**Snapshot date 23 December 2026.** Versions include Arch epoch and package release. Sources are local pacman databases and cached package records visible in this session. `core` and `extra` refer to Arch distribution repositories. Chaotic-AUR is third-party. URLs identify upstream verification targets. Live site checks failed. Every installation, replacement, update or acquisition needs separate authorization and source approval.

## Components and installation status

| Component and upstream | Package source | Installed | Available in local index | Packager field | License in metadata | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| [Docker Engine / Moby](https://github.com/moby/moby) | extra/docker | 1:29.10.2-1 | 1:29.10.2-1 | Lukas Fleischer | Apache-2.0 | Required binary, cached match. Preserve system engine. |
| [Rootless launcher](https://github.com/moby/moby/tree/master/contrib) | chaotic-aur/docker-rootless-extras | Absent | 29.10.2-1 | Garuda Builder | Apache-2.0 | Required launcher, source blocked. Package is one candidate. |
| [RootlessKit](https://github.com/rootless-containers/rootlesskit) | extra/rootlesskit | 3.4.0-1 | 3.4.0-1 | George Rawlinson | Apache-2.0 | Required, cached match. |
| [slirp4netns](https://github.com/rootless-containers/slirp4netns) | extra/slirp4netns | Absent | 1.3.8-1 | Frederik Schwan | GPL-2.0-or-later | Optional network component. Offline target excludes it. |
| [fuse-overlayfs](https://github.com/containers/fuse-overlayfs) | extra/fuse-overlayfs | Absent | 1.18-1 | Robin Candau | GPL-2.0-only | Optional driver. Defer pending storage review. |
| [gVisor](https://github.com/google/gvisor) | Official release candidate, no matching runsc or gvisor entry found | Unseen | Unknown | Google gVisor project, signer unverified | Apache-2.0 expected, verify release | Required execution gate, blocked. |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | extra/llama-cpp | Absent | 1.1.1-1 | Sven-Hendrik Haase | MIT | Required later. Archive unverified. |
| [Python](https://github.com/python/cpython) | core/python | 3.14.10-1 | 3.14.10-1 | Jelle van der Waa | PSF-2.0 | Available for offline checks. Application stack deferred. |
| [Go](https://github.com/golang/go) | extra/go | 2:1.27.5-1 | 2:1.27.5-1 | Lukas Fleischer | BSD-3-Clause | Runner build later, cached match. |
| [Node.js](https://github.com/nodejs/node) | extra/nodejs | 26.15.1-1 | 26.15.1-1 | Felix Yan | MIT | Static UI build later, cached match. |
| [Caddy](https://github.com/caddyserver/caddy) | extra/caddy | Absent | 2.11.7-1 | Carl Smedstad | Apache-2.0 | Deferred local ingress. Archive unverified. |
| [systemd](https://github.com/systemd/systemd) | core/systemd | 262.2-1 | 262.2-1 | Christian Hesse | LGPL-2.1-or-later, CC0-1.0, GPL-2.0-or-later, MIT-0 | Required host service manager, cached match. |
| [Shadow](https://github.com/shadow-maint/shadow) | core/shadow | 4.20.5.arch1-1 | 4.20.5.arch1-1 | David Runge | 0BSD, BSD-3-Clause | Required mapping helpers, cached match. |
| [containerd](https://github.com/containerd/containerd) | extra/containerd | 2.4.3-1 | 2.4.3-1 | Robin Candau | Apache-2.0 | Engine dependency, cached match. |
| [runc](https://github.com/opencontainers/runc) | extra/runc | 1.6.1-1 | 1.6.1-1 | Robin Candau | Apache-2.0 | Existing distribution dependency. Prohibited as an agent runtime. |
| [libseccomp](https://github.com/seccomp/libseccomp) | core/libseccomp | 2.6.2-1 | 2.6.2-1 | David Runge | LGPL-2.1-only | Required filter support, cached match. |
| [Docker Compose](https://github.com/docker/compose) | extra/docker-compose | 5.8.1-1 | 5.8.1-1 | Lukas Fleischer | Apache-2.0 | Control services later. Cached match. |
| [Firecracker](https://github.com/firecracker-microvm/firecracker) | extra/firecracker | Absent from prior inventory | 1.19.0-1 | George Rawlinson | Apache-2.0, BSD-3-Clause | Future architecture review only. Archive unverified. |

## Compatibility and risk review

All indexed artifacts in the [archive ledger](SUPPLY_CHAIN_VERIFICATION.md#offline-archive-ledger) target x86-64 except the `any` launcher scripts. Native architecture matches the laptop. Packaging metadata describes declared dependencies. Actual invocation, transitive dependencies, kernel support and runtime behavior require separate evidence.

| Component | Dependencies and compatibility | Risk and disposition |
| --- | --- | --- |
| Engine | glibc, iproute2, device-mapper, SQLite, systemd-libs, libseccomp, libtool, nftables, runc, containerd | High authority. Use distinct worker data, client and endpoint. Qualify the selected snapshotter. |
| Extras | Docker ≥ 1:29.5.0, RootlessKit ≥ 3.0.0, sh | Installed versions meet declared bounds. Review shell behavior, helper paths, networking and integration before trust. |
| RootlessKit | glibc, shadow, namespace and mount support | Verify subordinate delegation in the actual worker context. Offline driver behavior needs proof. |
| slirp4netns | glibc, glib2, libcap, libseccomp, libslirp | Provides connectivity. Reject automatic selection during offline startup. |
| fuse-overlayfs | fuse3, glibc, libgcc and host FUSE support | Increased mount authority. Only consider for engine storage with a separate review. |
| gVisor | Candidate Linux amd64 release, namespace and syscall support, compatible OCI adapter and possibly a matching shim | Verify release manifest, runtime, platform, accounting and tool compatibility. No substitute runtime. |
| llama.cpp | ggml, glibc, libgcc, libstdc++, OpenSSL | Confirm CPU ISA, executable packaging and structured output support. Pin weights and license separately. |
| Python | bzip2, expat, gdbm, libffi, libnsl, libxcrypt, OpenSSL 3, zlib, tzdata, mpdecimal, zstd | Test locked FastAPI and validation dependencies against the chosen interpreter in the later service build. |
| Go | No direct runtime dependency declared by the package. Review target linking and module graph. | Bind runner builds to reviewed tools, source, module sums and isolated build cache. |
| Node.js | abseil-cpp, ada, brotli, c-ares, ICU, libffi, libnghttp2/3, libngtcp2, libuv, OpenSSL, simdjson, zlib, zstd | Treat install scripts as untrusted. Pin lockfiles and build in isolation. Serve static output. |
| Caddy | glibc and mailcap | Automatic listener or certificate actions need explicit configuration and approval. Keep private until ingress review. |
| systemd and shadow | systemd-libs, D-Bus, PAM, ACL, audit, libc, libseccomp and existing mapping helpers | Inspect effective account, unit, drop-ins and delegated cgroups. Avoid broad privilege grants. |
| containerd, runc and libseccomp | containerd depends on runc, runc on libpathrs and libseccomp, libseccomp on glibc | Confirm worker-private state, effective runtime selection and independent syscall policy. |
| Compose | No direct package dependency declared. Requires the intended client and engine. | Keep outside runner dispatch. Scope control deployment to its authorized operator. |
| Firecracker | glibc, libgcc, libseccomp, KVM, monitor and guest artifacts | Extra device and memory requirements. No qualification decision in this phase. |

The packager column captures public distribution attribution from the reviewed package index. The installed column refers to the review baseline and makes no assertion about live services.

The [supply-chain review](SUPPLY_CHAIN_VERIFICATION.md) defines signature and hash verification for every row, including the unsigned-index case. A cached match concerns the exact archive and local keyring under review.
