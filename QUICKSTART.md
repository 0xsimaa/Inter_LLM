# Quickstart

You need a Linux computer with Python 3.12+, Node 20.19+, Git, CMake, a C++ compiler and bubblewrap ([details](INSTALLATION.md)).

```sh
./install.sh && ./interllm init && ./interllm start
```

1. When asked, choose a login password and a **different** passphrase for your approval key.
2. Open <http://127.0.0.1:8100/> and sign in.
3. **Projects → Choose folder** (or `./interllm add-project /path/to/project`).
4. **New Task:** pick the project and describe a small change, for example *"In README.md, add a short Usage section. Keep all existing text."*
5. Open the review page, read the diff, then **Reject** it or sign it with `./interllm approve sign` ([how](USER_GUIDE.md#review-and-approve)).
6. Open the report. Export it as Markdown, JSON or HTML if you want.
7. `./interllm stop` when you are done; `./interllm start` next time.

Start with a disposable copy of a project or a clean Git branch: small models make mistakes, and project tests are **not** run for you in this release.
