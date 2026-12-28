# Third-party notices

InterLLM's own source code is released under the MIT License (see [LICENSE](LICENSE)). **That licence covers only InterLLM's original code.** It does not change the licence of anything below, and every component keeps its own terms.

This repository does **not** contain third-party source code or model weights. Third-party software is downloaded by the installer from its original source and installed on your computer; the lists below are the components that are installed or built, with their licences as declared by their authors. Licence texts come with each package (in the virtual environment's `*.dist-info/` directories and in `frontend/node_modules`) and in the llama.cpp source tree that the installer fetches. If you redistribute a built installation, you must preserve those notices.

## Inference engine

| Component | Licence | How it is obtained |
|---|---|---|
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (commit pinned in `scripts/model/build_llama.sh`) | MIT | Cloned and built on your computer |

## Model weights (downloaded separately; not part of this repository)

| Model | Licence | Notes |
|---|---|---|
| [Qwen2.5-Coder-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct) (GGUF Q4_K_M) | Apache-2.0 | Default model |
| [Qwen2.5-Coder-3B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct) (GGUF Q4_K_M) | **Qwen Research License** | Optional; not Apache-2.0. Installation requires `--accept-license` after you read the terms. Check that your use is permitted |

Outputs produced by a model may be subject to the model's licence and terms.

## Python packages (runtime, hash-locked in `backend/requirements.runtime.lock`)

| Package | Version | Licence |
|---|---|---|
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| certifi | 2026.11.20 | MPL-2.0 (used unmodified, installed from PyPI) |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| fastapi | 0.168.5 | MIT |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpx | 0.29.0 | BSD-3-Clause |
| idna | 3.22 | BSD-3-Clause |
| opentelemetry-api | 1.46.2 | Apache-2.0 |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| starlette | 1.11.2 | BSD-3-Clause |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| uvicorn | 0.58.0 | BSD-3-Clause |

Development and test only (`backend/requirements.lock`): iniconfig (MIT), packaging (Apache-2.0 OR BSD-2-Clause), pluggy (MIT), Pygments (BSD-2-Clause), pytest (MIT).

## Web interface packages

Shipped inside the built interface: React 19.3.1 (MIT), React DOM 19.3.1 (MIT), scheduler 0.28.0 (MIT).

Build-time only, not redistributed in the built interface: Vite, TypeScript, `@vitejs/plugin-react` and their dependencies (116 packages in `frontend/package-lock.json`: MIT 107, ISC 5, Apache-2.0 2, BSD-3-Clause 1 and one CC-BY-4.0 browser-data package used by the build). Exact versions, integrity hashes and licences are in `frontend/package-lock.json` and the generated SBOM (`docs/security/sbom.cdx.json`).

## Fonts, icons and images

The interface uses the system font stack and the Unicode character "◈" as its mark. No font, icon set or stock image is redistributed. Screenshots in `docs/assets/screenshots/` were taken from this software with synthetic sample projects.

## Optional tools

Python, Node.js, Git, CMake, bubblewrap, zenity and KDialog are used if installed on your computer and are not distributed with InterLLM.
