# User guide

## Sign in and choose a project

Open <http://127.0.0.1:8100/> (after `./interllm start`) and sign in with the account you created during `./interllm init`.

**Add a project.** In **Projects**, choose **Choose folder**. A native dialog (`zenity` or `kdialog`) opens on your computer; select a directory you own and confirm the import. Without a graphical session, or if you prefer the terminal:

```sh
./interllm add-project "$HOME/code/my-app"       # or: ./interllm pick-project
```

Git repositories and plain directories both work. Your whole home directory, system directories and InterLLM's own data directories are refused. InterLLM imports a **sanitized copy**: symlinks, binaries, very large files and credential-like files are left out.

**Keep the copy current.** InterLLM works on its sanitized copy, which it refreshes itself after every change you approve. If you edit the project in your own editor, run `./interllm refresh-project NAME` before the next task; otherwise the assistant works on older content and its proposal will be refused at approval. Refresh is refused while a task for that project is running, and proposals still waiting for approval become stale (reject and re-run them).

**Browse.** **Projects → Files** shows the filtered tree, previews text files and has a search over file names, symbols and content.

## Ask for a change

Open **New Task**, choose the project and describe one concrete change. Name the file, say what to keep, and say what must be true afterwards. You can also start a task from a selected file in the browser.

Good prompts, with the right size for a small local model:

| Goal | Example |
|---|---|
| README | `In README.md add a "Usage" section that shows the existing command-line options. Keep all existing text.` |
| Bug fix | `In shop/cart.py the total() method ignores quantities. Fix it so price is multiplied by quantity. Do not change add().` |
| Explain code | `Explain what backend/store.py does and how each function is used. Do not modify any files.` |
| Refactor | `In utils.py move the date parsing in load() into a new helper parse_date(text). Keep behaviour identical.` |
| Feature | `In shop/cart.py add a method remove(self, name) to Cart that deletes an item by name. Do not change add or total.` |
| Documentation | `Add docstrings to every public function in textkit/clean.py. Do not change the code.` |
| Tests | `In tests/test_cart.py add a test for Cart.remove, following the style of the existing tests.` |
| Several files | `Add a count() method to Cart in shop/cart.py and mention it in README.md.` |

Watch the task timeline while it runs. Tasks that need the model to run a command (for example "run the tests") are not possible in this release; the report will say so.

## Review and approve

Nothing reaches your project until you approve it.

1. Open **Code Review** for the task and read the diff. You can **Reject** it; your original files stay byte-for-byte unchanged.
2. To approve, **download the proposal** and sign it in **your own terminal**:

   ```sh
   ./interllm approve sign "$HOME/Downloads/proposal-1a2b3c4d.json" \
       --original "$HOME/code/my-app" --out "$HOME/approval-1a2b3c4d.json"
   ```

   Replace the file names with the ones your browser used and the directory you registered. The tool shows the diff again in the terminal; compare it with the browser. Type the digest prefix it asks for and your approval-key passphrase.
3. Back in the browser choose **Load signed approval file**, select the small approval JSON and press **Approve & apply**.

**Partial approval.** Untick files in the review page to approve only some of them. That creates a different proposal with a different digest, which you must download and sign again.

**Refusals you may see.** `original repository changed since the snapshot`: you edited the project after the task began, nothing was written, start a new task. `approval has expired`: signatures last at most 30 minutes. A signature can be used once.

## Undo

After a task has been applied, its report offers **Undo published changes**. Undo is a new proposal: download it, sign it with `./interllm approve sign`, and load the signed file. It is refused if any affected file was changed after publication, so it can never overwrite later edits. The last 20 publications are kept for undo.

## Reports

Each task has a report: request, model and files used, tool calls, changes, syntax checks and what did not run. Use **Export Markdown / JSON / HTML**, or **Print / Save PDF** in the browser. Reports can contain your prompts and diffs; check them before sharing.

## Models, settings and housekeeping

- **Model Management** lists installed and available models, memory requirements, isolation status and lets you select, install or remove a model (restart afterwards). See the [model guide](MODEL_GUIDE.md).
- **System Health** shows the services and resources. **Settings** shows limits, the version and recent audit events, and lets you change your password.
- Command-line management: `./interllm status`, `health`, `logs`, `stop`, `restart`, `backup`, `restore` ([all commands](docs/OPERATIONS.md)).
- Forgot your login password: `./interllm list-users`, then `./interllm reset-password NAME`. This does **not** recover an approval key; keep a private backup of `~/.config/interllm/approver/`.
