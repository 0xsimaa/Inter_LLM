# Phase 2C readiness and rollback plan

**NO-GO for provisioning.** These are proposed operator commands for a later review. Phase 2B executed none of the installation, account, service or rollback operations below. Commands are individual review steps. Stop on failure or uncertainty. Never paste the plan as a batch. Examples have no activation authority.

## Preconditions and authorization

Obtain explicit approval of an exact change manifest covering the new account, generated primary IDs, two fresh subordinate blocks, storage and quota mechanism, runtime locations, package transaction, trusted signing identities, service persistence, rollback scope and maintenance window. Resolve the [source holds](SUPPLY_CHAIN_VERIFICATION.md). Verify that the approved launcher supports offline operation, the nominated systemd service can run under current policy and storage quotas are enforceable. Resolve mandatory confinement and runtime registration before running jobs.

Require a signed, immutable operator release directory at `/opt/interllm/reviewed`. It must contain an independently approved manifest, checksums, detached signatures, exact package file, reviewed runtime binaries and fully rendered service assets. This directory does not exist as a release in this project. The templates include explicit startup and dispatch blocks. Release engineering must supply a separately reviewed preflight implementation and rendered unit. Removing a guard by editing a template is unacceptable.

Guard all steps with the recorded host identity, prior inventory and an exclusive maintenance window. Use the operator's authorized host terminal. Keep exact personal paths, network inventories, account assignments, receipts and rollback assets in a private operator record. Evidence for commands requiring administrator privileges must come from the operator.

## 1. Establish baseline and inspect conflicts

The following are read-only checks for the actual host. Avoid contacting a socket-activated daemon unless its service is already active. Use existing administrative access for the system inventory alone.

```sh
python -I -B scripts/phase-2b/inspect_host.py
getent passwd interllm-worker
getent group interllm-worker
getcap -n /usr/bin/newuidmap /usr/bin/newgidmap
findmnt -no FSTYPE,VFS-OPTIONS -T /usr/bin/newuidmap
findmnt -no FSTYPE,VFS-OPTIONS -T /sys/fs/cgroup
systemctl is-active docker.service
systemctl show docker.service -p MainPID -p ActiveEnterTimestamp -p FragmentPath
docker --host unix:///run/docker.sock info --format '{{.ID}} {{.ServerVersion}} {{.DockerRootDir}}'
docker --host unix:///run/docker.sock ps -a --format '{{.ID}} {{.State}} {{.Ports}}'
docker --host unix:///run/docker.sock network ls --format '{{.ID}} {{.Driver}}'
docker --host unix:///run/docker.sock image ls --no-trunc --quiet
ss -H -lntup
ip -brief address
ip -4 route show
ip -6 route show
df -hT /var/lib
df -i /var/lib
```

Record the running system engine's identity, data roots, unit and network inventory, existing workloads, routes, listeners, controls, free bytes and inodes. For each reviewed network ID use `docker --host unix:///run/docker.sock network inspect --format '{{json .IPAM.Config}}' "$network_id"` privately. Expect successful host visibility, unclaimed account and group names, trusted mapping helpers and cgroup v2. A missing account lookup should yield no entry with a working directory service. Distinguish lookup failure from absence. Block on conflicting names, ranges, storage or routes. Reconfirm the operator's source of truth for accounts and ACLs.

## 2. Verify artifacts and transaction scope

The following commands assume a future root-owned, immutable release, an independently pinned **binary** operator verification keyring and an approved exact package filename. Substitute `extras_archive` only from that signed manifest. Check every parent and reject symlinks. The signature root must come from a separately authenticated channel.

```sh
cd /opt/interllm/reviewed
gpgv --keyring /etc/interllm-trust/release.gpg SHA256SUMS.sig SHA256SUMS
sha256sum --check --strict SHA256SUMS
pacman -Qip "$extras_archive"
pacman -Qlp "$extras_archive"
pacman -Up --print-format '%n %v' "$extras_archive"
```

Require the exact authorized signer, successful digest verification, a separate authenticated package signature, verified PKGBUILD and reproducibility evidence, and an inspected hook, script and dependency list. Require a transaction limited to approved new tooling. The preview is insufficient to prove hook safety. A binary replacement, existing service restart, package conflict, unsigned artifact or repository downgrade blocks the transaction. Record a matching recovery asset. A rootless launcher package is conditional on clearing these gates.

| Later administrator command | Purpose and expected evidence | Risk and stop condition |
| --- | --- | --- |
| `sudo pacman -U "$extras_archive"` | Only for the signed, reviewed package transaction above. Expect the approved launcher at the reviewed path. | Installation hooks execute with host authority. Stop before confirmation if the proposal differs. The current third-party candidate is blocked. |
| `sudo install -D -o root -g root -m 0755 /opt/interllm/reviewed/runsc /opt/interllm/bin/runsc` | Stage authenticated runsc only if separately included in the authorized runtime release. Verify installed digest and protected parents. | New executable on host. Reject an existing destination, unverified signer or wrong adapter. Defer to Phase 2D if outside approval. |

If runtime artifacts are deferred, stop before activating any dependent daemon. Keep a separately controlled user service release path. No edits to the system Docker service, client context, registry, package trust policy or system daemon configuration are part of this plan.

## 3. Identity and storage transaction

Reconfirm all ordinary and subordinate assignments. Check both proposed starts under the operator's approval using `python -I -B scripts/phase-2b/inspect_host.py --uid-start "$proposed_uid_start" --gid-start "$proposed_gid_start"`. Require independent checks against NSS and account authorities. This local screen never chooses or reserves either range.

The host's shadow package documents `--add-subids-for-system`. The proposed allocator chooses IDs according to current host policy. Approve its selection policy and allowed results first. If exact preassignment is mandatory, pause and prepare an independently reviewed allocator transaction. Never reuse the operator's block.

```sh
sudo useradd --system --user-group --add-subids-for-system --no-create-home --home-dir /var/lib/interllm-worker/home --shell /usr/bin/nologin interllm-worker
id interllm-worker
getsubids interllm-worker
getsubids -g interllm-worker
sudo passwd -S interllm-worker
sudo -l -U interllm-worker
```

Account creation mutates identity databases and may invoke host hooks. Require exactly one new private primary group, disabled interactive authentication, a locked password, no sudo or unrelated grants and two unique sufficient ranges. The sudo listing should report no authorized commands. Confirm the expected exit status and reason. Reconcile records even if account creation returns an error. Suspend further work on mismatch.

The next commands assume new, exclusively owned destinations. A separate approved storage proposal must establish bounded backing stores. Verify that controls survive restart and span all engine-managed data before activation. The selected ext4 deployment does not yet have an approved quota change. No mount or quota command is justified until its target and side effects are established.

```sh
sudo install -d -m 0750 -o root -g interllm-worker /etc/interllm-worker /var/lib/interllm-worker
sudo install -d -m 0700 -o interllm-worker -g interllm-worker /var/lib/interllm-worker/home /var/lib/interllm-worker/docker /var/lib/interllm-worker/tasks /var/lib/interllm-worker/quarantine
sudo install -d -m 0700 -o interllm-worker -g interllm-worker /var/lib/interllm-worker/home/.config /var/lib/interllm-worker/home/.config/docker
stat -c '%U %G %a %n' /etc/interllm-worker /var/lib/interllm-worker /var/lib/interllm-worker/home /var/lib/interllm-worker/docker
```

Directories bind worker state to the new identity. Validate owner, mode, ancestors, default ACLs, mount identities and hard quotas at each step. A pre-existing destination risks changing another service's permissions. Abort before creating anything in that case. Keep all operator homes inaccessible.

## 4. Service and socket commissioning

Resolve the actual numeric identity with `worker_uid=$(id -u interllm-worker)` in the reviewed host shell. Require a distinct UID, a signed rendered configuration whose only socket is `unix:///run/user/$worker_uid/interllm/docker.sock`, a validated launcher and an effective systemd preflight gate. Require the private engine group mapping and independent storage roots. Reject unresolved template labels, unsupported flags or a direct copy of an example.

The following administrator actions install approved **release** files, establish the worker user manager and start a single private unit. They grant persistence and create runtime state. Verify all targets are new, record prior lingering state and verify that the release has no enabled-by-default jobs. Propose a root-owned user-unit definition under the administrator's user-unit search path. The definition will be visible to other user managers and has no install target. Require a worker-only identity condition and obtain explicit approval for that scope. If rejected, return for a different delivery design. Reject worker-writable shadow units or drop-ins. Require independent integrity checks before every start.

```sh
sudo install -o root -g interllm-worker -m 0640 /opt/interllm/reviewed/daemon.json /etc/interllm-worker/daemon.json
sudo install -o root -g interllm-worker -m 0640 /opt/interllm/reviewed/worker.env /etc/interllm-worker/worker.env
sudo install -D -o root -g root -m 0644 /opt/interllm/reviewed/interllm-engine.service /etc/systemd/user/interllm-engine.service
sudo dockerd --validate --config-file=/etc/interllm-worker/daemon.json
loginctl show-user interllm-worker -p Linger
sudo loginctl enable-linger interllm-worker
systemctl show "user@$worker_uid.service" -p Delegate -p ControlGroup
sudo systemctl --user --machine=interllm-worker@.host daemon-reload
sudo systemctl --user --machine=interllm-worker@.host show interllm-engine.service -p FragmentPath -p DropInPaths -p ExecStart
sudo systemctl --user --machine=interllm-worker@.host start interllm-engine.service
sudo systemctl --user --machine=interllm-worker@.host show interllm-engine.service -p ActiveState -p MainPID -p ControlGroup -p MemoryMax -p TasksMax
```

Expect a successful config parse, a dedicated user manager and active private unit with a nonzero PID. Systemd user-bus availability and handling of a non-login identity require confirmation. Inspect the effective executable, configuration, environment, controller delegation and process tree before any API use. A skipped condition or start failure is a blocker. Do not enable autostart of the engine in the first trial.

```sh
sudo stat -c '%U %G %a %n' "/run/user/$worker_uid/interllm" "/run/user/$worker_uid/interllm/docker.sock"
sudo -u interllm-worker test ! -w /run/docker.sock
sudo -u interllm-worker env -i HOME=/var/lib/interllm-worker/home PATH=/usr/bin docker --host "unix:///run/user/$worker_uid/interllm/docker.sock" info --format '{{.ID}} {{.DockerRootDir}} {{.SecurityOptions}} {{.CgroupVersion}} {{.CgroupDriver}} {{.DefaultRuntime}}'
```

These later acceptance reads use the new identity and a fixed socket after ownership verification. Require an independent ID and storage root, rootless security option, cgroup v2/systemd, runsc default, no worker TCP listener and denied access to system endpoints. Check ACLs, integration grants, effective controllers, inherited limits and sibling scopes. Permission tests alone cannot establish isolation. Compare the original service and network inventory. Do not submit any task in this commissioning step.

## 5. Acceptance and handoff

Require an operator-signed change ledger and independent evidence for all identity, containment, quota, endpoint and service controls. Run only separately approved, bounded, trusted resource fixtures when the runtime is qualified. Verify memory, CPU, task count, swap and disk counters, runtime termination and cleanup. Keep `dispatch_enabled=false` until the [isolation review](ISOLATION_READINESS.md) passes, the [resource policy](RESOURCE_GOVERNANCE.md) permits admission and subsequent application work is approved. Inference and public access remain outside Phase 2C.

## 6. Rollback and recovery

On the first failed condition, withhold new work. Record the last confirmed action, reconcile processes and retain evidence. Repeat the original inventory. The commands below apply only to a confirmed pilot-owned installation and need rollback authorization.

| Command or decision | Expected result and risk |
| --- | --- |
| `sudo systemctl --user --machine=interllm-worker@.host stop interllm-engine.service` | Stop only the reviewed unit. Verify its PID and every related runtime cgroup have exited and the private socket is gone. Quarantine ambiguous descendants. |
| `sudo loginctl disable-linger interllm-worker` | Revert lingering only if newly granted for this worker, after checking remaining user services. Removing it can end user sessions. |
| `sudo pacman -R docker-rootless-extras` | Conditional removal of the exact approved newly installed package only. Inspect transaction and reverse dependencies before confirmation. Abort on other removals or service impact. |
| `sudo userdel interllm-worker` | Only after separate deletion approval, exclusive ownership confirmation, removal of reviewed files and checks for mapped processes. Verify account, subordinate IDs and private group transitions. Reconcile partial cleanup before reuse. |

Keep any remaining configuration, data, group, mapped files and runtime binaries quarantined until a path-specific removal manifest is reviewed. Restore prior state only from the recorded baseline. Do not destroy evidence or use global Docker cleanup. If effective authority, quota or service state is uncertain, leave dispatch blocked and defer recovery to the operator. Return to the decision checkpoint before resuming.
