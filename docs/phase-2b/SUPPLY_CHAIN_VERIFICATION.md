# Installation-source and integrity review

**23 December 2026 · No new artifact cleared for installation.** The review used local pacman databases, installed manuals, package cache and distribution keyrings. All upstream URLs in this document and the [dependency matrix](DEPENDENCY_MATRIX.md) are targets for independent review. Web lookup returned HTTP 404 from the research service and direct HTTPS checks failed at DNS resolution. Current upstream support, release identity, signatures, maintainership and reproducibility remain externally unverified.

## Evidence and trust decisions

- The visible `core` index dates from 18 December and `extra` and `chaotic-aur` from 19 December 2026. They were read without refresh. No adjacent detached database signatures were found. Cached metadata can be stale.
- Effective global pacman policy reports required trusted package signatures and optional trusted database signatures. `LocalFileSigLevel` is optional. The inspected repository sections contain no active signature override. Require independent verification of every local archive before any later local-file install.
- Local keyring packages are `archlinux-keyring 20261204-1` and `chaotic-keyring 20251028-1`. A packaged keyring is a local trust input. Validate its provenance, signing authority, expiration, current revocations and release freshness independently. A successful `gpgv` check proves a signature under a key in that ring. It cannot establish the full trust path or release approval.
- The 11 baseline packages with cached matches report previous signature validation in the local pacman database. `pacman -Qk` reported zero missing files for each. Its presence check does not detect every local byte or configuration change. The archive audit below operates on cached package bytes.
- The source checker uses read-only pyalpm 0.12.1-1 metadata, Python SHA-256, and GnuPG 2.4.9-4. It verifies the cached signature against the index copy, checks signed bytes against the local distribution ring and rejects the locally listed revoked primary or signing keys. The Arch public ring is ASCII-armored. Direct binary keyring parsing failed on that format. The verifier converts it in memory and passes a file descriptor to `gpgv`. No key import or trust database edit occurs.

## Third-party launcher decision

`chaotic-aur/docker-rootless-extras 29.10.2-1` is offered by the community Chaotic-AUR distribution channel. The package identifies Garuda Builder as packager. Distinguish the repository operator, package recipe maintainer, builder and upstream Docker project. Independent confirmation of repository ownership and current key custodianship is pending. Review the [Chaotic-AUR organization](https://github.com/chaotic-aur), [repository site](https://aur.chaotic.cx/), [AUR recipe](https://aur.archlinux.org/packages/docker-rootless-extras) and [Moby sources](https://github.com/moby/moby).

The sync record has a SHA-256 value and no embedded PGP signature. Neither the matching archive nor a detached signature was available locally. A server-side detached signature might exist. The current evidence cannot authenticate it. The index lists a build on 11 December 2026. The source commit, PKGBUILD, upstream tag, patches, build log, builder attestation, independent reproduction and installed file manifest remain unresolved. Version equality with Docker is insufficient.

**Hold this candidate.** Require an independently trusted signer or review an authenticated upstream source release that supplies the launcher without replacing installed Docker binaries. Compare the tagged scripts with the proposed installed files and review the package transaction, install hooks and dependencies. Reject changes affecting the existing daemon, unit files, system socket, user contexts or host network settings. If independent verification fails, leave the worker inactive.

## Offline archive ledger

Reproduce with `python -I -B scripts/phase-2b/verify_sources.py`. The index SHA-256 values below are observations. They still need independent trusted pins. A fingerprint denotes a full cached SHA-256 match plus a valid matching detached signature under the local distribution public key. The primary signer fingerprint may differ from a signing subkey. Missing archives remain unverified.

| Repository and package | Index SHA-256 | Primary key fingerprint or missing evidence |
| --- | --- | --- |
| core/python | `1e40927a3a91c0684e2dfe390eea5368d02cbc43371d6ac220e18dafbf6ec2a6` | `E499C79F53C96A54E572FEE1C06086337C50773E` |
| core/systemd | `38a9c2d5e4f5db9bbb2c58d274de973d6637c87eba81c19c7a1b4fb1aca0b513` | `02FD1C7A934E614545849F19A6234074498E9CEE` |
| core/shadow | `336e5d46881b10c06e02837e30c68ccd38848e36ee1701f4edf34a5617c4c21d` | `991F6E3F0765CF6295888586139B09DA5BF0D338` |
| core/libseccomp | `c9d02d05cdb05cf10096dda3ebaabcf0c7a63bef360886a50427e7fea9ecb3e8` | `991F6E3F0765CF6295888586139B09DA5BF0D338` |
| extra/docker | `aa0220620cee55a83dadab2777067a51376edd5048cbd625642c9df03b0170ee` | `2E36D8620221482FC45CB7F2A91764759326B440` |
| extra/rootlesskit | `50bbbdd79e8f7c3a3c55c711052f7891ee9c83697df1dbcf9e449934e0b68bac` | `034D823DA2055BEE6A6BF0BB25EA6900D9EA5EBC` |
| extra/slirp4netns | `bcda18a30aeff412781ab105fa51b89c57eb2e87359c588dbd52ae1aee4643a3` | Missing archive |
| extra/fuse-overlayfs | `a4f780fb561905c20119dfc9deaa476c2705292a838cbfba1a08883330343de5` | Missing archive |
| extra/llama-cpp | `1cabca12e7e2e45dce9d801f47e4922f95de441dce90925ad7b87508fde0651e` | Missing archive |
| extra/go | `f05858fa5c272992ac1a86f46de60c0a1e6d936892d4b1d5295f05badf1dcacb` | `2E36D8620221482FC45CB7F2A91764759326B440` |
| extra/nodejs | `71902cd6f9edc9e0bbbb40f17da052e3a9b3342dad5469e4c9b776e03d2e672a` | `B5971F2C5C10A9A08C60030F786C63F330D7CB92` |
| extra/caddy | `7f34f5c41752abc0555148094b5242ad6ac8a66751da22fb489552e8b9be6331` | Missing archive |
| extra/containerd | `3d19146f4a794b5245e2fd7ab9f303eb1cfec51aa747b4dd0607d8e0fff7c4bd` | `262A58EC6C51F7EA395B2E2DFDC3040B92ACA748` |
| extra/runc | `b37a67d382e24fef769080b90d93f193fce48a9cddd7f5c64e53f6bfffd7d035` | `262A58EC6C51F7EA395B2E2DFDC3040B92ACA748` |
| extra/docker-compose | `24134902f3d8fe4381fee6b002f6cf91d15326dbf31672d46f1e0e7cb904b5a4` | `2E36D8620221482FC45CB7F2A91764759326B440` |
| extra/firecracker | `db8f9e475b042ab18c2e709aef59c55a8001249efa20c3c7f3ccc047a7ae477a` | Missing archive |
| chaotic-aur/docker-rootless-extras | `ff66dbe39b74ba72812af9159e89bf002077d3202b3bece4474059c21b462dd3` | Missing archive and embedded signature |

**Result** · 11 matched, 0 failed, 6 incomplete among 17 indexed candidates. The five missing Arch archives have embedded signature metadata. The missing third-party extras record is hash-only. gVisor has no matching package record in the inspected indexes and is outside the count. No cached result endorses a future release.

## Required verification before acquisition or installation

| Candidate | Signature and checksum procedure | Release evidence still needed |
| --- | --- | --- |
| Each Arch row | Verify the signed distribution archive against the current trusted Arch signer set. Recompute SHA-256 and compare against an independently authenticated release manifest and the indexed digest. Compare signer and package identity with the approved tuple. | Confirm trusted keyring, release date, architecture, build environment, upstream tag, packaging changes and transaction effects. Review [Arch package signing](https://wiki.archlinux.org/title/Pacman/Package_signing) and [packaging sources](https://gitlab.archlinux.org/archlinux/packaging/packages). |
| Community extras | Independently verify the repository trust bootstrap, expected signer, detached package signature and SHA-256 against the approved source and binary manifests. An unsigned hash is insufficient. | Obtain builder identity, packaging history, source checksums, build logs and a reproducibility record or independent rebuild. |
| gVisor | Require a versioned Linux amd64 artifact, authenticated release manifest, publisher signature or independently verified build attestation and SHA-256 for runsc and any required shim. Verify the exact supported verification scheme from upstream. | Pin a release and compatible adapter. If a signed statement cannot be established, require an independently reviewed reproducible build from authenticated source or keep blocked. [gVisor installation](https://gvisor.dev/docs/user_guide/install/) |
| Alternative upstream artifacts | Verify upstream-signed tags or attestations against independently enrolled identities, authenticated SHA-256 manifests and actual bytes. Rebuild and compare if the distributor cannot establish provenance. | Any alternate source needs its own review and written approval. |
| Future images, model files and transitive artifacts | Require digest pinning, verified publisher or build provenance, license, dependency lock and independent hash comparison for each delivered object. | No inference weights or images selected for installation here. Check the model-specific license separately. |

For each approval record the tuple of name, origin, package epoch/version/release, target architecture, exact digest, verified signing identity, timestamp, recipe commit, build evidence, license, dependencies, reviewer and rollback asset. Review unexpected differences before opening any promotion path. No independent reproducible build was established for any row in this offline review.
