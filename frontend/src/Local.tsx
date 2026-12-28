import { useEffect, useState } from "react";
import { api } from "./api";

export function ChooseFolder({refresh}: {refresh: () => void}) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  async function choose() {
    setBusy(true);
    setNote("Choose a folder and confirm the import on this computer.");
    try {
      const {ticket} = await api("/desktop/choose", "POST", {});
      for (let i = 0; i < 150; i++) {
        await new Promise(resolve => setTimeout(resolve, 1200));
        const {state} = await api("/desktop/choice?ticket=" + encodeURIComponent(ticket));
        if (state === "waiting") continue;
        if (state === "added") refresh();
        setNote(state === "added" ? "Project added." : state === "cancelled" ? "Selection cancelled." :
          "Import refused. Check for an existing name or a protected folder. Use the terminal command below for details.");
        return;
      }
      setNote("No response yet. Check for a dialog on your desktop.");
    } catch (error: any) { setNote(error.message); }
    finally { setBusy(false); }
  }
  return <section className="card choose"><div className="row"><h2>Add a local project</h2><span className="sp"/>
    <button className="primary" disabled={busy} onClick={choose}>{busy ? "Waiting for selection…" : "Choose folder"}</button></div>
    <p>Select a folder you own. InterLLM works on a filtered copy and asks for a signed review before applying edits.</p>
    <div role="status">{note}</div>
    <small className="muted">Terminal option &nbsp; <code>./interllm add-project "/path/to/project"</code></small>
  </section>;
}

type Preview = {path: string; text: string; truncated: boolean};
export function Explorer({id}: {id: string}) {
  const [files, setFiles] = useState<{path: string; size: number}[]>([]);
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const base = "/projects/" + encodeURIComponent(id) + "/files";
  useEffect(() => {
    let active = true;
    api(base).then(r => {if (active) {setFiles(r.files); setSelected(r.files.find((x:any) => x.path === "README.md")?.path || r.files[0]?.path || "");}})
      .catch(e => active && setError(e.message)).finally(() => active && setLoading(false));
    return () => {active = false;};
  }, [base]);
  useEffect(() => {
    if (!selected) return;
    let active = true; setError(""); setPreview(null);
    api(base + "?path=" + encodeURIComponent(selected)).then(r => active && setPreview(r)).catch(e => active && setError(e.message));
    return () => {active = false;};
  }, [base, selected]);
  const matches = files.filter(x => x.path.toLowerCase().includes(filter.toLowerCase()));
  return <><div className="row"><h1>Project files</h1><span className="sp"/><a href="#/projects">All projects</a>
    <a className="btn primary" href={"#/new/" + id + "?file=" + encodeURIComponent(selected)}>New task</a></div>
    <p className="muted">Read-only imported copy · {files.length} files. A new task will reference the selected file.</p>
    {error && <p role="alert" className="banner bad">{error}</p>}
    <SearchCard id={id} onOpen={setSelected}/>
    <div className="explore"><aside className="card"><input aria-label="Filter files" value={filter} placeholder="Filter by path" onChange={e => setFilter(e.target.value)}/>
      <div className="paths">{matches.slice(0,300).map(x => <button key={x.path} aria-pressed={selected === x.path} onClick={() => setSelected(x.path)}>{x.path}</button>)}
        {!matches.length && <p>{loading ? "Loading…" : "No matching files"}</p>}
        {matches.length > 300 && <p>Showing 300 matches. Narrow the filter to see more.</p>}</div></aside>
      <section className="card"><h2><code>{selected}</code></h2>
        {preview && preview.path === selected && <><pre className="source">{preview.text.split("\n").map((line, i) => <div key={i}><span>{i+1}</span>{line}</div>)}</pre>
          {preview.truncated && <small>Preview limited to 50,000 characters.</small>}</>}</section></div></>;
}

export function PasswordForm() {
  const [note, setNote] = useState("");
  return <form className="card" onSubmit={async event => {
    event.preventDefault(); const form = event.currentTarget; const fields = new FormData(form);
    if (fields.get("new") !== fields.get("again")) {setNote("Passwords differ."); return;}
    try { await api("/auth/change-password", "POST", {current: fields.get("current"), new: fields.get("new")}); form.reset(); setNote("Password updated. Other sessions signed out."); }
    catch(e:any){setNote(e.message);}
  }}><h2>Change password</h2><div className="grid">{["current","new","again"].map((key,i) =>
    <label key={key}>{["Current password","New password","Confirm new password"][i]}<input name={key} type="password" required minLength={i ? 12 : 1} maxLength={256} autoComplete={i ? "new-password":"current-password"}/></label>)}</div>
    <p><button>Save password</button> <span role="status">{note}</span></p></form>;
}

export function Unload() {
  const [result, setResult] = useState("");
  return <><button onClick={async () => {
    try {await api("/model/unload","POST",{}); setResult("Unloaded. Your next task will reload the model.");}
    catch(e:any){setResult(e.message);}
  }}>Unload model from RAM</button><p role="status">{result}</p></>;
}

export function SearchCard({id, onOpen}: {id: string; onOpen: (path: string) => void}) {
  const [q, setQ] = useState(""); const [kind, setKind] = useState("content");
  const [res, setRes] = useState<any[] | null>(null); const [note, setNote] = useState(""); const [busy, setBusy] = useState(false);
  async function go(e: React.FormEvent) {
    e.preventDefault(); if (!q.trim()) return; setBusy(true); setNote("");
    try {
      await api("/projects/" + encodeURIComponent(id) + "/index", "POST", {});
      const r = await api("/projects/" + encodeURIComponent(id) + "/search?kind=" + kind + "&q=" + encodeURIComponent(q));
      setRes(r.results); if (!r.results.length) setNote("No matches.");
    } catch (x: any) { setNote(x.message); setRes(null); }
    setBusy(false);
  }
  return <form className="card" onSubmit={go} aria-label="Search project"><h2>Search</h2>
    <div className="row"><input aria-label="Search query" value={q} maxLength={200} placeholder="text, symbol or file name" onChange={e => setQ(e.target.value)}/>
      <select aria-label="Search type" value={kind} onChange={e => setKind(e.target.value)}><option value="content">Content</option><option value="symbol">Symbol</option><option value="file">File name</option></select>
      <button className="primary" disabled={busy}>{busy ? "Searching…" : "Search"}</button></div>
    {note && <p className="muted">{note}</p>}
    {res && res.length > 0 && <div className="paths">{res.map((r, i) => { const path = typeof r === "string" ? r : r.path; return <button type="button" key={i} onClick={() => onOpen(path)}>{path}{r.line ? ":" + r.line : ""}{r.symbol ? " · " + r.symbol : ""}{r.snippet ? " — " + r.snippet : ""}</button>; })}</div>}
  </form>;
}

export function ModelsTable({admin}: {admin: boolean}) {
  const [inv, setInv] = useState<any>(null); const [note, setNote] = useState(""); const [err, setErr] = useState("");
  const load = () => api("/models").then(setInv).catch(e => setErr(e.message));
  useEffect(() => { load(); }, []);
  async function act(path: string, id: string, ask?: string) {
    if (ask && !window.confirm(ask)) return; setNote(""); setErr("");
    try { const r = await api(path, "POST", {id}); setNote(r.note || "Done."); load(); } catch (e: any) { setErr(e.message); }
  }
  if (!inv) return <p className="muted">{err || "Loading models…"}</p>;
  const rec = inv.recommendation;
  return <div className="card"><h2>Installed and available models</h2>
    <p className="muted">Recommended for this computer now: tier <b>{rec.tier}</b>, {rec.threads} thread(s), context {rec.context || "—"}, {rec.max_concurrent_tasks} concurrent task(s). {rec.note}.</p>
    {err && <p role="alert" className="banner bad">{err}</p>}{note && <p className="banner">{note}</p>}
    <table><thead><tr><th>Model</th><th>Size</th><th>Status</th><th>Licence</th><th>Fits now</th>{admin && <th>Actions</th>}</tr></thead><tbody>
      {inv.models.map((m: any) => <tr key={m.id}><td>{m.selected && "★ "}{m.id}<br/><small className="muted">{m.source}{m.quant ? " · " + m.quant : ""}</small></td><td>{(m.size_bytes / 2 ** 30).toFixed(2)} GiB</td>
        <td>{m.installed ? (m.verified ? "installed · verified size" : "installed · unverified") : "not installed"}</td><td>{m.license}</td><td>{m.fits_now ? "yes" : "no"}</td>
        {admin && <td>{m.installed && !m.selected && <button onClick={() => act("/models/select", m.id)}>Use</button>} {m.installed && !m.selected && <button onClick={() => act("/models/remove", m.id, `Delete ${m.file} from this computer?`)}>Remove</button>}
          {!m.installed && <code>./interllm models install {m.id}{m.license_ack_required ? " --accept-license" : ""}</code>}</td>}</tr>)}</tbody></table>
    <p className="muted">{inv.install_hint}. Downloads are verified against a pinned SHA-256 and never run in the web server. Restart InterLLM after changing the active model.</p></div>;
}

export function HardwareCard() {
  const [h, setH] = useState<any>(null);
  useEffect(() => { api("/system/hardware").then(setH).catch(() => {}); }, []);
  if (!h) return null; const x = h.hardware, a = h.admission;
  return <div className="card"><h2>Hardware (measured)</h2>
    <div className="kv"><span>CPU</span><span>{x.cpu.model || x.arch} · {x.cpu.physical} cores / {x.cpu.logical} threads</span></div>
    <div className="kv"><span>RAM available</span><span>{x.ram_available_mib} / {x.ram_total_mib} MiB</span></div>
    <div className="kv"><span>Storage free</span><span>{x.disk.free_gib} GiB</span></div>
    <div className="kv"><span>Job admission</span><span className={`pill ${a.admit ? "ok" : "bad"}`}>{a.admit ? "admitting" : "delaying"}</span></div>
    {!a.admit && <p className="muted">{a.reason}</p>}</div>;
}

export function UndoPanel({id}: {id: string}) {
  const [ap, setAp] = useState(""); const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(false);
  async function fetchProposal() {
    setMsg("");
    try {
      const p = await api("/tasks/" + id + "/undo-proposal"); const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(p)], {type: "application/json"})); a.download = "undo-proposal-" + id.slice(0, 8) + ".json"; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    } catch (e: any) { setMsg(e.message); }
  }
  async function apply() {
    if (!window.confirm("Reverse the published changes using your signed approval?")) return;
    setBusy(true); setMsg("");
    try { const r = await api("/tasks/" + id + "/undo", "POST", {approval: JSON.parse(ap)}); setMsg("Reverted: " + r.reverted.join(", ")); setAp(""); }
    catch (e: any) { setMsg(e.message); }
    setBusy(false);
  }
  return <div className="card"><h2>Undo published changes</h2>
    <p className="muted">Undo is a new proposal: download it, review and sign it with <code>./interllm approve sign</code> in your own terminal, then load the signed file. It is refused if any of those files was edited after publication, so your later edits are never overwritten.</p>
    <div className="row"><button onClick={fetchProposal}>Download undo proposal</button></div>
    <label>Load signed undo approval<input type="file" accept=".json" onChange={async ev => {
      const f = ev.target.files?.[0]; if (!f) return; if (f.size > 16384) { setMsg("Choose the small approval file."); return; }
      try { const v = JSON.parse(await f.text()); if (!v.signature) throw Error(); setAp(JSON.stringify(v)); setMsg(""); } catch { setMsg("Select a signed approval JSON file."); }
    }}/></label>
    <div className="row"><button className="danger" disabled={busy || !ap} onClick={apply}>Apply undo</button></div>
    {msg && <p role="status" className="banner">{msg}</p>}</div>;
}
