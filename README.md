# Local LLM development agent

**Phase 1 · Architecture review**  
This workspace contains the proposed design, host assessment and implementation plan. Installation, service configuration and deployment are pending review.

The proposed agent gives an authenticated user a project picker, a live task timeline and a report backed by file changes and command results. A local coding model proposes typed operations. FastAPI authorizes each operation and a dedicated runner executes it in an isolated Docker job.

## Decisions to review

- **Repository writes** — Give the job a filtered snapshot of one selected project. Run builds and tests on disposable copies. Review the exact Git diff before a separately authorized publisher updates an exclusively managed checkout.
- **Isolation** — Qualify a dedicated rootless Docker daemon with gVisor. Keep Docker administration out of the web application, model and jobs. Review a dedicated VM worker if the proposed controls cannot be enforced together.
- **Capacity** — The i7-8665U has four physical cores and integrated graphics. Available RAM ranged from 4.62 to 5.37 GiB with zero swap. Begin with a CPU-only 1.5B inference trial when memory permits. The 3B model plus one job has a proposed cold-start budget of 7.25 GiB including host reserve.
- **Access** — Start with loopback HTTPS. Public access depends on verified isolation, service bindings, authentication, recovery and explicit deployment approval.

## Review documents

| Document | Contents |
| --- | --- |
| [Hardware assessment](docs/HARDWARE.md) | Host observations, port and runtime uncertainties, model trial and memory budget |
| [Architecture](ARCHITECTURE.md) | System and data-flow diagrams, service responsibilities, networks, Docker isolation and repository lifecycle |
| [Threat model](THREAT_MODEL.md) | Assets, trust boundaries, attack surface, mitigations and residual risks |
| [Security contract](SECURITY.md) | Authentication, tool authorization, human approval, resource limits and cancellation |
| [Implementation plan](docs/IMPLEMENTATION_PLAN.md) | Phases 2–8, acceptance evidence, reporting and release criteria |

The first implementation decision is whether to proceed with the snapshot and approval model. Before commissioning, confirm actual host listeners, running Docker configuration, model terms and runtime compatibility. AppArmor was inactive during inspection.
