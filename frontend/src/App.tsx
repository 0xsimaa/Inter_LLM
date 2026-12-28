import { ChooseFolder, Explorer, HardwareCard, ModelsTable, PasswordForm, SearchCard, Unload, UndoPanel } from "./Local";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, setCsrf, Task, TaskEvent } from "./api";

type Me = { username: string; role: string };
const ago = (t: number) => new Date(t * 1000).toLocaleTimeString();
const useHash = () => { const [h, setH] = useState(location.hash.slice(1) || "/"); useEffect(() => { const f = () => setH(location.hash.slice(1) || "/"); addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []); return h; };
const evLabel = (v?: string) => (!v || v === "NOT_RUN" || v === "NOT RUN" || v === "UNAVAILABLE") ? "not run" : v.replace(/_/g, " ").toLowerCase();

function usePoll<T>(path: string, ms = 3000) {
  const [d, setD] = useState<T | null>(null); const [err, setErr] = useState<string>("");
  useEffect(() => { let on = true; const go = () => api<T>(path).then(x => { if (on) { setD(x); setErr(""); } }).catch(e => on && setErr(e.message)); go(); const i = setInterval(go, ms); return () => { on = false; clearInterval(i); }; }, [path, ms]);
  return { d, err };
}
const State = ({ s }: { s: string }) => <span className={`pill s-${s}`}>{s}</span>;
const Err = ({ m }: { m: string }) => m ? <div className="banner bad" role="alert">{m}</div> : null;

function Login({ onIn, note }: { onIn: (m: Me) => void; note?: string }) {
  const [u, setU] = useState(""); const [p, setP] = useState(""); const [e, setE] = useState(""); const [busy, setBusy] = useState(false);
  return <form className="card login" onSubmit={async ev => { ev.preventDefault(); setBusy(true); try { const r = await api("/auth/login", "POST", { username: u, password: p }); setCsrf(r.csrf); onIn(r); } catch (x: any) { setE(x.message); } setBusy(false); }}>
    <h1>◈ InterLLM</h1><p className="muted">Sign in to your local coding workspace</p>{note && <div className="banner warn" role="status">{note}</div>}<Err m={e} />
    <label htmlFor="u">Username</label><input id="u" value={u} onChange={x => setU(x.target.value)} autoComplete="username" required />
    <label htmlFor="p">Password</label><input id="p" type="password" value={p} onChange={x => setP(x.target.value)} autoComplete="current-password" required />
    <p><button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button></p></form>;
}

function Dashboard() {
  const h = usePoll<any>("/system/health", 2500); const t = usePoll<Task[]>("/tasks?limit=8", 3000);
  if (!h.d) return <><h1>Dashboard</h1>{h.err ? <Err m={h.err} /> : <p className="muted">Loading…</p>}</>;
  const d = h.d, usedPct = Math.round(100 * (1 - d.memory.available_mib / d.memory.total_mib));
  return <><h1>Dashboard</h1>
    {!d.sandbox.verified && <div className="banner"><b>Project execution is disabled in this release.</b> You can analyze files, generate changes and review proposals locally. Tests and builds are never run on your computer; syntax checks are shown separately and are not test results.</div>}
    <div className="grid">
      <div className="card"><h2>Model</h2><div className="kv"><span>Status</span><span className={`pill ${d.model.status === "ready" ? "ok" : "bad"}`}>{d.model.status}</span></div><div className="kv"><span>Requests</span><span>{d.model_usage.requests ?? 0}</span></div><div className="kv"><span>Tokens out</span><span>{d.model_usage.completion_tokens ?? 0}</span></div></div>
      <div className="card"><h2>Services</h2><div className="kv"><span>Project execution</span><span className={`pill ${d.sandbox.verified ? "ok" : "warn"}`}>{d.sandbox.verified ? "enabled" : "disabled"}</span></div><div className="kv"><span>Task worker</span><span className={`pill ${d.worker_alive ? "ok" : "bad"}`}>{d.worker_alive ? "running" : "stopped"}</span></div></div>
      <div className="card"><h2>Resources</h2><div className="kv"><span>RAM used</span><span>{usedPct}% · {d.memory.available_mib} MiB free</span></div><div className="bar"><i style={{ width: usedPct + "%" }} /></div><div className="kv"><span>CPU load (1m)</span><span>{d.cpu.load1.toFixed(2)} / {d.cpu.cores}</span></div><div className="kv"><span>Disk free</span><span>{d.disk.free_gib} GiB</span></div></div>
      <div className="card"><h2>Active tasks</h2>{d.active_tasks.length ? d.active_tasks.map((a: any) => <div className="kv" key={a.id}><a href={`#/tasks/${a.id}`}>{a.id}</a><State s={a.state} /></div>) : <span className="muted">none</span>}</div>
    </div>
    <div className="card"><h2>Recent tasks</h2><TaskTable tasks={t.d} /></div></>;
}

function TaskTable({ tasks }: { tasks: Task[] | null }) {
  if (!tasks) return <p className="muted">Loading…</p>; if (!tasks.length) return <div className="empty">No tasks yet.</div>;
  return <table><thead><tr><th>Task</th><th>Project</th><th>State</th><th>Request</th></tr></thead><tbody>{tasks.map(t => <tr key={t.id} className="click" onClick={() => location.hash = `/tasks/${t.id}`}><td><a href={`#/tasks/${t.id}`}>{t.id.slice(0, 8)}</a></td><td>{t.pname}</td><td><State s={t.state} /></td><td>{t.prompt.slice(0, 80)}</td></tr>)}</tbody></table>;
}

function Projects({ me }: { me: Me }) {
  const [tick, setTick] = useState(0); const p = usePoll<any[]>("/projects?" + tick, 5000);
  const [name, setName] = useState(""); const [path, setPath] = useState(""); const [e, setE] = useState("");
  return <><h1>Projects</h1>{me.role === "admin" && <ChooseFolder refresh={() => setTick(t => t + 1)}/>}
    <div className="card">{!p.d ? <p className="muted">Loading…</p> : !p.d.length ? <div className="empty">No projects registered.</div> :
      <table><thead><tr><th>Name</th><th>Technologies</th><th>Workspace</th><th>Last task</th><th>Snapshot</th></tr></thead><tbody>{p.d.map(x => <tr key={x.id}><td><a href={"#/new/" + x.id}>{x.name}</a></td><td>{x.technologies.join(", ") || "—"}</td><td><a href={"#/files/" + x.id}>Browse files</a></td><td>{x.last_task ? <a href={`#/tasks/${x.last_task.id}`}><State s={x.last_task.state} /></a> : "—"}</td><td className="muted">{x.snapshot}</td></tr>)}</tbody></table>}</div>
    {me.role === "admin" && <ImportRegister onDone={() => setTick(t => t + 1)} />}</>;
}

function ImportRegister({ onDone }: { onDone: () => void }) {
  const [tick, setTick] = useState(0); const im = usePoll<any[]>("/imports?" + tick, 8000); const [name, setName] = useState(""); const [imp, setImp] = useState(""); const [e, setE] = useState("");
  return <form className="card" onSubmit={async ev => { ev.preventDefault(); setE(""); try { await api("/projects", "POST", { name, path: imp }); setName(""); setImp(""); setTick(t => t + 1); onDone(); } catch (x: any) { setE(x.message); } }}>
    <h2>Register a sanitized import</h2><Err m={e} />
    <p className="muted">Advanced: register an import that already exists on disk. Projects added with the folder picker appear automatically.</p>
    <label htmlFor="pn">Project name</label><input id="pn" value={name} onChange={x => setName(x.target.value)} pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,62}" required />
    <label htmlFor="pi">Available imports</label>
    <select id="pi" value={imp} onChange={x => setImp(x.target.value)} required><option value="">{im.d?.length ? "Select…" : "No imports available"}</option>{im.d?.filter(x => !x.registered).map(x => <option key={x.name} value={x.name}>{x.name}</option>)}</select>
    <p><button className="primary">Register</button></p></form>;
}

function NewTask({target = ""}: {target?: string}) {
  const [project, query] = target.split("?"); const file = new URLSearchParams(query).get("file");
  const p = usePoll<any[]>("/projects", 10000); const [pid, setPid] = useState(project); const [prompt, setPrompt] = useState(file ? "@" + file + " " : ""); const [it, setIt] = useState(""); const [e, setE] = useState(""); const [busy, setBusy] = useState(false);
  return <><h1>New task</h1><form className="card" onSubmit={async ev => { ev.preventDefault(); setBusy(true); setE(""); try { const t = await api("/tasks", "POST", { project_id: Number(pid), prompt, max_iterations: it ? Number(it) : null }); location.hash = `/tasks/${t.id}`; } catch (x: any) { setE(x.message); } setBusy(false); }}>
    <Err m={e} /><label htmlFor="pj">Project</label>
    <select id="pj" value={pid} onChange={x => setPid(x.target.value)} required><option value="">Select…</option>{p.d?.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
    <label htmlFor="pr">Development request</label><textarea id="pr" value={prompt} onChange={x => setPrompt(x.target.value)} minLength={3} maxLength={4000} required placeholder="e.g. Add input validation to divide() and tests for it" />
    <label htmlFor="it">Max agent iterations (optional, ≤ 30)</label><input id="it" type="number" min={1} max={30} value={it} onChange={x => setIt(x.target.value)} />
    <p className="muted">Changes are made in an isolated workspace copy. Nothing touches your repository until you approve the diff.</p>
    <button className="primary" disabled={busy || !pid}>{busy ? "Submitting…" : "Submit task"}</button></form></>;
}

function Monitor({ id }: { id: string }) {
  const [task, setTask] = useState<Task | null>(null); const [ev, setEv] = useState<TaskEvent[]>([]); const [conn, setConn] = useState("connecting"); const [e, setE] = useState("");
  const box = useRef<HTMLDivElement>(null); const last = useRef(0);
  const refresh = useCallback(() => api<Task>(`/tasks/${id}`).then(setTask).catch(x => setE(x.message)), [id]);
  useEffect(() => { refresh(); const es = new EventSource(`/api/tasks/${id}/stream`);
    es.addEventListener("task", (m: MessageEvent) => { const d: TaskEvent = JSON.parse(m.data); if (d.seq > last.current) { last.current = d.seq; setEv(x => [...x, d]); if (d.kind === "state") refresh(); } setConn("live"); });
    es.addEventListener("end", () => { refresh(); setConn("idle (task waiting or finished)"); });
    es.onerror = () => setConn("disconnected — retrying"); return () => es.close(); }, [id, refresh]);
  useEffect(() => { box.current?.scrollTo(0, box.current.scrollHeight); }, [ev]);
  if (!task) return <><h1>Task</h1><Err m={e} /></>;
  const live = !["COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT", "REJECTED", "AWAITING_APPROVAL"].includes(task.state);
  const tools = ev.filter(x => x.kind === "tool_call"); const files = (k: string) => [...new Set(tools.filter(x => x.data.tool === k).map(x => { try { return JSON.parse(x.data.args).path; } catch { return x.data.args; } }))];
  return <><div className="row"><h1>Task {id.slice(0, 8)}</h1><State s={task.state} /><span className="sp" /><span className="muted">stream: {conn}</span>
    {live && <button className="danger" onClick={() => api(`/tasks/${id}/cancel`, "POST").then(refresh).catch(x => setE(x.message))}>Cancel</button>}</div>
    <Err m={e || (task.error ?? "")} /><p>{task.prompt}</p>
    <div className="grid"><div className="card"><h2>Progress</h2><div className="kv"><span>Iterations</span><span>{task.stats.iterations ?? 0}</span></div><div className="kv"><span>Tool calls</span><span>{task.stats.tool_calls ?? tools.length}</span></div><div className="kv"><span>Model requests</span><span>{task.stats.model_requests ?? "—"}</span></div><div className="kv"><span>Tokens (in/out)</span><span>{task.stats.prompt_tokens ?? 0}/{task.stats.completion_tokens ?? 0}</span></div><div className="kv"><span>Elapsed</span><span>{task.stats.elapsed_s ?? "…"} s</span></div></div>
      <div className="card"><h2>Files</h2><div className="kv"><span>Inspected</span><span>{files("read_file").length}</span></div><div className="kv"><span>Created</span><span>{files("create_file").join(", ") || 0}</span></div><div className="kv"><span>Modified</span><span>{files("modify_file").join(", ") || 0}</span></div><div className="kv"><span>Commands</span><span>{tools.filter(x => ["run_tests", "run_build", "execute_allowed_command"].includes(x.data.tool)).length}</span></div></div></div>
    <div className="card"><h2>Activity (operational summaries, no model reasoning)</h2><div className="timeline" ref={box} role="log" aria-live="polite">{ev.length ? ev.map(x => <div key={x.seq}><span className="t">{ago(x.ts)}</span>[{x.kind}] {x.message}{x.data.preview ? <span className="muted"> → {x.data.preview}</span> : null}</div>) : <span className="muted">Waiting for events…</span>}</div></div>
    <div className="row">{["AWAITING_APPROVAL", "COMPLETED", "APPLYING", "REJECTED", "FAILED"].includes(task.state) && <a className="btn primary" href={`#/review/${id}`}>{task.state === "AWAITING_APPROVAL" ? "Review changes" : "View diff"}</a>}
      {!live && <a className="btn" href={`#/report/${id}`}>Final report</a>}</div></>;
}

function Diff({ patch }: { patch: string }) {
  return <pre className="diff" tabIndex={0}>{patch.split("\n").map((l, i) => <div key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : l.startsWith("@@") ? "hunk" : ""}>{l || " "}</div>)}</pre>;
}

function Review({ id }: { id: string }) {
  const [r, setR] = useState<any>(null); const [t, setT] = useState<Task | null>(null); const [e, setE] = useState(""); const [done, setDone] = useState(""); const [busy, setBusy] = useState(false); const [ap, setAp] = useState(""); const [sel, setSel] = useState<string[] | null>(null);
  const load = useCallback(() => { api(`/tasks/${id}/review`).then(setR).catch(x => setE(x.message)); api<Task>(`/tasks/${id}`).then(setT).catch(() => {}); }, [id]); useEffect(load, [load]);
  if (!r) return <><h1>Review</h1><Err m={e} /></>; const d = r.diff; const v = r.validation; const all: string[] = d ? d.files.map((f: any) => f.path) : []; const chosen = sel ?? all; const partial = d && chosen.length !== all.length; const qs = partial ? "?paths=" + encodeURIComponent(chosen.join(",")) : "";
  const decide = async (k: "approve" | "reject") => { setBusy(true); setE(""); try { const body: any = { digest: d.digest }; if (k === "approve") { if (partial) { if (!chosen.length) throw new Error("Select at least one file."); const pp = await api(`/tasks/${id}/proposal${qs}`); body.digest = pp.digest; body.paths = chosen; } try { body.approval = JSON.parse(ap); } catch { throw new Error("Paste the approval JSON produced by the local approver tool first."); } } const x = await api(`/tasks/${id}/${k}`, "POST", body); setDone(k === "approve" ? `Applied: ${x.applied.join(", ")}` : "Rejected. Repository unchanged."); load(); } catch (x: any) { setE(x.message); load(); } setBusy(false); };
  const download = async () => { try { const p = await api(`/tasks/${id}/proposal${qs}`); const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(p)], { type: "application/json" })); a.download = `proposal-${id.slice(0, 8)}.json`; a.click(); } catch (x: any) { setE(x.message); } };
  return <><h1>Review · {id.slice(0, 8)} <State s={r.state} /></h1><Err m={e} />{done && <div className="banner">{done}</div>}
    {!d ? <div className="card empty">This task produced no file changes.</div> : <>
      <div className="card"><div className="row"><span className="pill ok">+{d.counts.added} added</span><span className="pill warn">~{d.counts.modified} modified</span><span className="pill bad">−{d.counts.deleted} deleted</span><span className="sp" /><span className="muted">digest {d.digest.slice(0, 12)}</span></div>
        <table><tbody>{d.files.map((f: any) => <tr key={f.path}>{t?.state === "AWAITING_APPROVAL" && <td><input type="checkbox" aria-label={`Include ${f.path}`} checked={chosen.includes(f.path)} onChange={ev => setSel(ev.target.checked ? [...chosen, f.path] : chosen.filter((x: string) => x !== f.path))} /></td>}<td>{f.op}</td><td>{f.path}</td></tr>)}</tbody></table>{partial && <div className="banner warn">Partial approval: only {chosen.length} of {all.length} files will be proposed. This creates a NEW proposal with its own digest that you must sign again. Unselected changes are discarded, so related files may become inconsistent.</div>}
        {d.excluded.length > 0 && <div className="banner warn">Excluded from change set: {d.excluded.map((x: any) => `${x.path} (${x.reason})`).join("; ")}</div>}</div>
      <div className="card"><h2>Validation</h2>{v ? <>{!v.sandbox_verified && <div className="banner warn">Tests and builds were not run: project execution is disabled in this release. Review the diff yourself.</div>}{(v.static_checks ?? []).map((x: any) => <div className="kv" key={x.path}><span>syntax · {x.path}</span><span className={`pill ${x.ok ? "ok" : "bad"}`}>{x.ok ? "parses" : x.detail}</span></div>)}{v.executions.length ? v.executions.map((x: any, i: number) => <div className="kv" key={i}><span>{x.template}</span><span className={`pill ${x.status === "OK" ? "ok" : "bad"}`}>{x.status}</span></div>) : <span className="muted">No commands executed.</span>}</> : <span className="muted">n/a</span>}</div>
      {d.risks.length > 0 && <div className="card"><h2>Potential risks</h2><ul>{d.risks.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></div>}
      <div className="card"><h2>Git diff</h2><Diff patch={d.patch} /></div>
      {t?.state === "AWAITING_APPROVAL" && <div className="card"><h2>Human approval</h2>
        <p className="muted">This server cannot approve changes by itself. Download the proposal, review and sign it with the local approver tool in <b>your own terminal</b> (<code>./interllm approve sign ~/Downloads/proposal-{id.slice(0,8)}.json --original "/path/to/project" --out ~/approval-{id.slice(0,8)}.json</code>), then paste the resulting approval here. The publisher verifies your signature, the exact diff digest, the repository state and the expiry before writing anything.</p>
        <div className="row"><button onClick={download}>Download proposal</button></div>
        <label>Load signed approval file<input type="file" accept=".json" onChange={async ev => {
          const f = ev.target.files?.[0]; if(!f) return; setAp("");
          if(f.size > 16384) {setE("Choose the small approval file."); return;}
          try {const value = JSON.parse(await f.text()); if(!value.signature) throw Error(); setAp(JSON.stringify(value)); setE("");} catch {setE("Select a signed approval JSON file.");}
        }}/></label><textarea aria-label="Signed approval JSON" rows={4} style={{ width: "100%", fontFamily: "monospace" }} placeholder='{"key_id": "...", "issued_at": ..., "expires_at": ..., "signature": "..."}' value={ap} onChange={e => setAp(e.target.value)} />
        <div className="row"><button className="primary" disabled={busy || !ap.trim()} onClick={() => confirm("Apply exactly the signed diff to the repository?") && decide("approve")}>Approve & apply</button><button className="danger" disabled={busy} onClick={() => decide("reject")}>Reject</button></div></div>}</>}
    <p><a href={`#/tasks/${id}`}>← back to task</a></p></>;
}

function Report({ id }: { id: string }) {
  const { d, err } = usePoll<any>(`/tasks/${id}/report`, 8000); if (!d) return <><h1>Report</h1><Err m={err} /></>;
  return <><div className="row"><h1>Report · {id.slice(0, 8)} <State s={d.task.state} /></h1><span className="sp" /><button onClick={() => window.print()}>Print / Save PDF</button><a className="btn" href={`/api/tasks/${id}/export?format=html`} target="_blank" rel="noopener noreferrer">Printable HTML</a><a className="btn" href={`/api/tasks/${id}/export?format=md`}>Export Markdown</a><a className="btn" href={`/api/tasks/${id}/export?format=json`}>Export JSON</a></div>
    <div className="card"><h2>Task</h2><p>{d.task.prompt}</p></div>
    <div className="card"><h2>Work completed</h2><p style={{ whiteSpace: "pre-wrap" }}>{d.report?.summary ?? d.task.error ?? "No report produced."}</p>{d.report && <span className={`pill ${d.report.status === "complete" ? "ok" : "warn"}`}>{d.report.status}</span>}</div>
    <div className="grid"><div className="card"><h2>{d.approvals.some((x:any) => x.decision === "approve") ? "Files applied" : "Files proposed"}</h2>{d.files.length ? d.files.map((f: any) => <div className="kv" key={f.path}><span>{f.op} · {f.path}</span>{f.added != null && <span><b className="add">+{f.added}</b> <b className="del">−{f.removed}</b></span>}</div>) : <span className="muted">none</span>}</div>
      <div className="card"><h2>Validation</h2>{d.validation?.evidence && <><div className="kv"><span>Tests</span><span className={`pill ${d.validation.evidence.tests === "PASSED" ? "ok" : "warn"}`}>{evLabel(d.validation.evidence.tests)}</span></div><div className="kv"><span>Build</span><span className={`pill ${d.validation.evidence.build === "PASSED" ? "ok" : "warn"}`}>{evLabel(d.validation.evidence.build)}</span></div><div className="kv"><span>Correction attempts used</span><span>{d.validation.corrections_used ?? 0}</span></div></>}{d.validation ? <><div className="kv"><span>Project execution</span><span>{d.validation.sandbox_verified ? "enabled" : "disabled in this release"}</span></div>{d.validation.executions.map((x: any, i: number) => <div className="kv" key={i}><span>{x.template}</span><span>{x.status}</span></div>)}</> : "—"}</div>
      <div className="card"><h2>Resources</h2>{Object.entries(d.task.stats).map(([k, v]) => <div className="kv" key={k}><span>{k}</span><span>{String(v)}</span></div>)}</div>
      <div className="card"><h2>Approval</h2>{d.approvals.length ? d.approvals.map((a: any, i: number) => <div className="kv" key={i}><span>{a.username}</span><span>{a.decision} · {ago(a.ts)}</span></div>) : <span className="muted">none yet</span>}</div></div>
    {d.risks.length > 0 && <div className="card"><h2>Risks</h2><ul>{d.risks.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></div>}
    {d.task.state === "COMPLETED" && d.approvals.some((x: any) => x.decision === "approve") && <UndoPanel id={id} />}<div className="card"><h2>Tool calls</h2><table><thead><tr><th>Tool</th><th>Decision</th><th>OK</th><th>ms</th></tr></thead><tbody>{d.tool_calls.map((c: any, i: number) => <tr key={i}><td>{c.tool}</td><td>{c.decision}</td><td>{c.ok ? "✓" : "✗"}</td><td>{c.duration_ms}</td></tr>)}</tbody></table></div></>;
}


const ACTIVE = ["QUEUED", "PLANNING", "RUNNING", "VALIDATING", "APPLYING"];
const dur = (t: Task) => t.stats?.elapsed_s != null ? `${t.stats.elapsed_s} s` : "—";

function ActiveTasks() {
  const t = usePoll<Task[]>("/tasks?limit=200", 2000); const [e, setE] = useState("");
  const act = t.d?.filter(x => ACTIVE.includes(x.state)) ?? [];
  return <><h1>Active tasks</h1><Err m={e || t.err} /><div className="card">{!t.d ? <p className="muted">Loading…</p> : !act.length ? <div className="empty">No task is running. <a href="#/new">Start one</a>.</div> :
    <table><thead><tr><th>Task</th><th>Project</th><th>State</th><th>Iterations</th><th>Request</th><th></th></tr></thead><tbody>{act.map(x => <tr key={x.id}><td><a href={`#/tasks/${x.id}`}>{x.id.slice(0, 8)}</a></td><td>{x.pname}</td><td><State s={x.state} /></td><td>{x.stats?.iterations ?? 0}</td><td>{x.prompt.slice(0, 70)}</td>
      <td><button className="danger" onClick={() => api(`/tasks/${x.id}/cancel`, "POST").catch(y => setE(y.message))}>Cancel</button></td></tr>)}</tbody></table>}</div></>;
}

function History() {
  const t = usePoll<Task[]>("/tasks?limit=200", 5000); const [q, setQ] = useState(""); const [st, setSt] = useState("");
  const rows = (t.d ?? []).filter(x => (!st || x.state === st) && (!q || (x.prompt + x.pname + x.id).toLowerCase().includes(q.toLowerCase())));
  const states = [...new Set((t.d ?? []).map(x => x.state))].sort();
  return <><h1>Task history</h1><Err m={t.err} /><div className="card"><div className="row"><input aria-label="Search tasks" placeholder="Search prompt, project or id" value={q} onChange={x => setQ(x.target.value)} style={{ maxWidth: 320 }} />
    <select aria-label="Filter by state" value={st} onChange={x => setSt(x.target.value)} style={{ maxWidth: 200 }}><option value="">All states</option>{states.map(s => <option key={s}>{s}</option>)}</select><span className="muted">{rows.length} of {t.d?.length ?? 0}</span></div>
    {!t.d ? <p className="muted">Loading…</p> : !rows.length ? <div className="empty">No matching tasks.</div> : <table><thead><tr><th>Task</th><th>Project</th><th>State</th><th>Time</th><th>Request</th><th></th></tr></thead><tbody>{rows.map(x => <tr key={x.id}><td><a href={`#/tasks/${x.id}`}>{x.id.slice(0, 8)}</a></td><td>{x.pname}</td><td><State s={x.state} /></td><td>{dur(x)}</td><td>{x.prompt.slice(0, 70)}</td>
      <td><a href={`#/report/${x.id}`}>report</a></td></tr>)}</tbody></table>}</div></>;
}

function ReviewQueue() {
  const t = usePoll<Task[]>("/tasks?limit=200", 3000); const rows = (t.d ?? []).filter(x => x.state === "AWAITING_APPROVAL");
  return <><h1>Code review</h1><Err m={t.err} /><div className="card">{!t.d ? <p className="muted">Loading…</p> : !rows.length ? <div className="empty">Nothing is waiting for review.</div> :
    <table><thead><tr><th>Task</th><th>Project</th><th>Request</th><th></th></tr></thead><tbody>{rows.map(x => <tr key={x.id}><td>{x.id.slice(0, 8)}</td><td>{x.pname}</td><td>{x.prompt.slice(0, 80)}</td><td><a className="btn primary" href={`#/review/${x.id}`}>Review diff</a></td></tr>)}</tbody></table>}</div>
    <p className="muted">Approving sends a signed, digest-bound bundle to the restricted publisher; the API itself cannot write the repository.</p></>;
}

function ReportsList() {
  const t = usePoll<Task[]>("/tasks?limit=200", 6000); const rows = (t.d ?? []).filter(x => !ACTIVE.includes(x.state));
  return <><h1>Reports</h1><Err m={t.err} /><div className="card">{!t.d ? <p className="muted">Loading…</p> : !rows.length ? <div className="empty">No finished tasks yet.</div> :
    <table><thead><tr><th>Task</th><th>Project</th><th>State</th><th>Summary</th></tr></thead><tbody>{rows.map(x => <tr key={x.id} className="click" onClick={() => location.hash = `/report/${x.id}`}><td><a href={`#/report/${x.id}`}>{x.id.slice(0, 8)}</a></td><td>{x.pname}</td><td><State s={x.state} /></td><td>{(x.summary ?? x.error ?? "—").slice(0, 90)}</td></tr>)}</tbody></table>}</div></>;
}

function download(name: string, text: string, type: string) { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); }
function reportMarkdown(d: any): string {
  const L: string[] = [`# Task report ${d.task.id}`, "", `- State: ${d.task.state}`, `- Project: ${d.task.pname}`, "", "## Request", "", d.task.prompt, "", "## Work completed", "", d.report?.summary ?? d.task.error ?? "No report produced.", ""];
  L.push(d.approvals.some((x:any) => x.decision === "approve") ? "## Files applied" : "## Files proposed", ""); L.push(...(d.files.length ? d.files.map((f: any) => `- ${f.op}: ${f.path}` + (f.added != null ? ` (+${f.added} / -${f.removed})` : "")) : ["- none"]), "");
  L.push("## Validation", "");
  if (d.validation) { L.push(`- Project execution: ${d.validation.sandbox_verified ? "enabled" : "disabled in this release (tests and builds were not run)"}`); (d.validation.static_checks ?? []).forEach((c: any) => L.push(`- Syntax check ${c.path}: ${c.ok ? "parses" : c.detail}  _(syntax only, not a test result)_`)); const ran = d.validation.executions.filter((x: any) => x.status !== "BLOCKED"); d.validation.executions.forEach((x: any) => L.push(x.status === "BLOCKED" ? `- Requested ${x.template}: BLOCKED (not executed)` : `- Executed ${x.template}: ${x.status}`)); if (!ran.length) L.push("- No tests or builds were executed."); } else L.push("- none");
  L.push("", "## Approval", "", ...(d.approvals.length ? d.approvals.map((a: any) => `- ${a.username}: ${a.decision} at ${new Date(a.ts * 1000).toISOString()}`) : ["- none"]), "", "## Tool calls", "", "| tool | decision | ok | ms |", "|---|---|---|---|", ...d.tool_calls.map((c: any) => `| ${c.tool} | ${c.decision} | ${c.ok ? "yes" : "no"} | ${c.duration_ms} |`));
  if (d.risks.length) L.push("", "## Risks", "", ...d.risks.map((r: string) => `- ${r}`));
  return L.join("\n") + "\n";
}

function Models({me}: {me: Me}) {
  const h = usePoll<any>("/system/health", 3000); const s = usePoll<any>("/settings", 15000);
  if (!h.d || !s.d) return <><h1>Model management</h1><Err m={h.err || s.err} /></>;
  const m = h.d.model, u = h.d.model_usage;
  return <><h1>Model management</h1><div className="grid">
    <div className="card"><h2>Active model</h2>{me.role === "admin" && <Unload/>}<div className="kv"><span>Name</span><span>{s.d.model.name}</span></div><div className="kv"><span>Endpoint</span><span>{s.d.model.endpoint}</span></div><div className="kv"><span>Status</span><span className={`pill ${m.status === "ready" ? "ok" : "bad"}`}>{m.status}</span></div>{m.isolation && typeof m.isolation === "object" && <div className="kv"><span>Isolation</span><span className={`pill ${m.isolation.sandboxed ? "ok" : "bad"}`}>{m.isolation.sandboxed ? "sandboxed" : "NOT sandboxed"}</span></div>}
      {m.isolation?.detail && <p className="muted" style={{ overflowWrap: "anywhere", margin: "6px 0 10px" }}>{String(m.isolation.detail)}</p>}
      {m.http !== undefined && <div className="kv"><span>Health check</span><span>HTTP {String(m.http)}</span></div>}
      {Object.entries(m).filter(([k]) => !["status", "isolation", "http", "endpoint", "mem_available_mib"].includes(k)).map(([k, v]) => <div className="kv" key={k}><span>{k}</span><span style={{ overflowWrap: "anywhere" }}>{typeof v === "object" ? JSON.stringify(v) : String(v)}</span></div>)}</div>
    <div className="card"><h2>Usage since API start</h2><div className="kv"><span>Requests</span><span>{u.requests ?? 0}</span></div><div className="kv"><span>Prompt tokens</span><span>{u.prompt_tokens ?? 0}</span></div><div className="kv"><span>Completion tokens</span><span>{u.completion_tokens ?? 0}</span></div><div className="kv"><span>Model time</span><span>{(u.seconds ?? 0).toFixed(1)} s</span></div>{u.seconds > 0 && <div className="kv"><span>Throughput</span><span>{(u.completion_tokens / u.seconds).toFixed(1)} tok/s</span></div>}</div>
    <div className="card"><h2>Memory</h2><div className="kv"><span>Available</span><span>{h.d.memory.available_mib} MiB</span></div><div className="kv"><span>Total</span><span>{h.d.memory.total_mib} MiB</span></div><p className="muted">Inference runs locally. The server loads the configured model on demand.</p></div><HardwareCard/></div><ModelsTable admin={me.role === "admin"}/></>;
}

function Health() {
  const h = usePoll<any>("/system/health", 2000); if (!h.d) return <><h1>System health</h1><Err m={h.err} /></>; const d = h.d;
  const Row = ({ k, ok, v }: { k: string; ok: boolean; v?: string }) => <div className="kv"><span>{k}</span><span className={`pill ${ok ? "ok" : "bad"}`}>{v ?? (ok ? "ok" : "failed")}</span></div>;
  return <><h1>System health</h1>
    <div className="grid"><div className="card"><h2>Services</h2><Row k="API" ok={d.api === "ok"} /><Row k="Database" ok={d.db === "ok"} /><Row k="Orchestrator" ok={d.worker_alive} v={d.worker_alive ? "alive" : "down"} /><Row k="Model server" ok={d.model.status === "ready"} v={d.model.status} /><Row k="Publisher" ok={d.publisher.configured} v={d.publisher.configured ? "configured" : "not configured"} /></div>
      <div className="card"><h2>Resources</h2><div className="kv"><span>RAM available</span><span>{d.memory.available_mib} / {d.memory.total_mib} MiB</span></div><div className="bar"><i style={{ width: Math.round(100 * (1 - d.memory.available_mib / d.memory.total_mib)) + "%" }} /></div><div className="kv"><span>CPU load (1 m)</span><span>{d.cpu.load1.toFixed(2)} on {d.cpu.cores} cores</span></div><div className="kv"><span>Data disk free</span><span>{d.disk.free_gib} of {d.disk.total_gib} GiB</span></div></div>
      <HardwareCard/><div className="card"><h2>Tasks by state</h2>{Object.entries(d.counts).length ? Object.entries(d.counts).map(([k, v]) => <div className="kv" key={k}><span>{k}</span><span>{String(v)}</span></div>) : <span className="muted">none</span>}</div></div>
    <div className="card"><h2>Project execution</h2><div className="banner">Status: <b>{d.sandbox.verified ? "enabled" : "disabled in this release"}</b></div><div className="kv"><span>Awaiting your approval</span><span>{d.pending_approvals}</span></div><p className="muted">InterLLM never runs project code on your computer in this release. It reads files, proposes changes and checks syntax only; syntax checks are never presented as test results.</p></div></>;
}

function Settings({ me }: { me: Me }) {
  const s = usePoll<any>("/settings", 15000); const h = usePoll<any>("/system/health", 5000); const [ep, setEp] = useState(""); const [nm, setNm] = useState(""); const [m, setM] = useState("");
  const aud = usePoll<any[]>(me.role === "admin" ? "/audit?limit=25" : "/settings", 10000);
  if (!s.d) return <><h1>Settings</h1><PasswordForm/><Err m={s.err} /></>;
  return <><h1>Settings</h1><PasswordForm/><div className="banner">Limits and runtime policy are fixed by the operator at start-up. They cannot be changed through this UI or by the model.</div>
    <div className="grid"><div className="card"><h2>Execution limits</h2>{Object.entries(s.d.limits).map(([k, v]) => <div className="kv" key={k}><span>{k}</span><span>{String(v)}</span></div>)}</div>
      <div className="card"><h2>Runtime</h2>{Object.entries(s.d.runtime).map(([k, v]) => <div className="kv" key={k}><span>{({ version: "Version", project_execution: "Project execution", docker_access: "Docker access" } as Record<string, string>)[k] ?? k}</span><span>{String(v)}</span></div>)}</div>
      <div className="card"><h2>Tool registry</h2>{s.d.tools.map((t: any) => <div className="kv" key={t.name}><span>{t.name}</span><span>{t.kind} · {t.timeout_s}s</span></div>)}</div></div>
    {me.role === "admin" && <>{s.d.model.endpoint !== "Private local socket" && <form className="card" onSubmit={async ev => { ev.preventDefault(); try { await api("/settings/model", "POST", { name: nm, endpoint: ep }); setM("Saved"); } catch (x: any) { setM(x.message); } }}><h2>Local model</h2><p className="muted">Current: {s.d.model.name} @ {s.d.model.endpoint}. Only loopback endpoints are accepted.</p>
      <label htmlFor="mn">Model name</label><input id="mn" value={nm} onChange={x => setNm(x.target.value)} required /><label htmlFor="me">Endpoint</label><input id="me" value={ep} onChange={x => setEp(x.target.value)} placeholder="http://127.0.0.1:8089" required /><p><button className="primary">Save</button> <span className="muted">{m}</span></p></form>}
      <div className="card"><h2>Recent audit events</h2><table><tbody>{(aud.d as any[] | null)?.map?.((a: any) => <tr key={a.id}><td>{ago(a.ts)}</td><td>{a.action}</td><td>{a.target}</td><td>{a.outcome}</td></tr>)}</tbody></table></div></>}</>;
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null); const [ready, setReady] = useState(false); const h = useHash();
  const [theme, setTheme] = useState(localStorage.getItem("theme") || "dark");
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem("theme", theme); }, [theme]);
  const [note, setNote] = useState("");
  useEffect(() => { const f = () => { setMe(null); setNote("Your session expired. Please sign in again."); }; addEventListener("auth-expired", f); return () => removeEventListener("auth-expired", f); }, []);
  useEffect(() => { api("/auth/me").then(r => { setCsrf(r.csrf); setMe(r); }).catch(() => {}).finally(() => setReady(true)); }, []);
  if (!ready) return <p className="muted" style={{ padding: 20 }}>Loading…</p>; if (!me) return <Login onIn={m => { setNote(""); setMe(m); }} note={note} />;
  const [, a, id] = h.split("/"); const on = (p: string) => (a === p || (!a && p === "")) ? "on" : "";
  return <div className="shell"><nav aria-label="Main"><div className="brand">◈ InterLLM</div>
    <a className={on("")} href="#/">Dashboard</a><a className={on("projects")} href="#/projects">Projects</a><a className={on("new")} href="#/new">New Task</a><a className={on("active")} href="#/active">Active Tasks</a><a className={on("history")} href="#/history">Task History</a><a className={on("review")} href="#/review">Code Review</a><a className={on("report")} href="#/report">Reports</a><a className={on("models")} href="#/models">Model Management</a><a className={on("settings")} href="#/settings">Settings</a><a className={on("health")} href="#/health">System Health</a>
    <span className="sp" /><button onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? "Light" : "Dark"} theme</button>
    <button onClick={async () => { await api("/auth/logout", "POST").catch(() => {}); setMe(null); }}>Sign out ({me.username})</button></nav>
    <main>{a === "projects" ? <Projects me={me} /> : a === "files" && id ? <Explorer key={id} id={id}/> : a === "new" ? <NewTask key={id} target={id} /> : a === "tasks" && id ? <Monitor key={id} id={id} /> : a === "review" && id ? <Review id={id} /> : a === "review" ? <ReviewQueue /> : a === "report" && id ? <Report id={id} /> : a === "report" ? <ReportsList /> : a === "active" ? <ActiveTasks /> : a === "history" ? <History /> : a === "models" ? <Models me={me} /> : a === "health" ? <Health /> : a === "settings" ? <Settings me={me} /> : <Dashboard />}</main></div>;
}
