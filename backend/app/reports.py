"""Server-side report rendering (Markdown / safe printable HTML). Every value is untrusted and is
escaped; the HTML carries no script and is served with a restrictive Content-Security-Policy."""
from __future__ import annotations

import html
import time


def _ts(x) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime(x)) if isinstance(x, (int, float)) else ""


def sections(d: dict) -> list[tuple[str, list[str]]]:
    t, rep, val = d["task"], d.get("report") or {}, d.get("validation")
    applied = any(a["decision"] == "approve" for a in d["approvals"])
    out = [("Overview", [f"State: {t['state']}", f"Project: {t.get('pname', '')}", f"Created: {_ts(t.get('created_at'))}",
                         *( [f"Duration: {round(t['finished_at'] - t['created_at'], 1)} s"] if t.get("finished_at") and t.get("created_at") else [])]),
           ("Request", [t["prompt"]]),
           ("Work completed", [rep.get("summary") or t.get("error") or "No report produced."]),
           ("Files applied" if applied else "Files proposed",
            [f"{f['op']}: {f['path']}" + (f" (+{f['added']} / -{f['removed']})" if f.get("added") is not None else "") for f in d["files"]] or ["none"])]
    v = []
    if val:
        v.append(f"Sandbox verified: {val.get('sandbox_verified')}")
        v += [f"Syntax check {c['path']}: {'parses' if c['ok'] else c.get('detail', 'fails')} (syntax only, not a test result)" for c in val.get("static_checks", [])]
        ex = val.get("executions", [])
        v += [f"Requested {x['template']}: BLOCKED (not executed)" if x["status"] == "BLOCKED" else f"Executed {x['template']}: {x['status']}" for x in ex]
        if not any(x["status"] != "BLOCKED" for x in ex): v.append("No tests or builds were executed.")
    out.append(("Validation", v or ["none"]))
    out.append(("Approval", [f"{a['username']}: {a['decision']} at {_ts(a['ts'])}" for a in d["approvals"]] or ["none"]))
    out.append(("Tool calls", [f"{c['tool']} — {c['decision']} — {'ok' if c['ok'] else 'failed'} — {c['duration_ms']} ms" for c in d["tool_calls"]] or ["none"]))
    if d.get("risks"): out.append(("Risks", list(d["risks"])))
    return out


def markdown(d: dict) -> str:
    L = [f"# Task report {d['task']['id']}", ""]
    for title, lines in sections(d):
        L += [f"## {title}", ""] + [(l if title == "Request" else f"- {l}") for l in lines] + [""]
    return "\n".join(L)


CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def printable_html(d: dict) -> str:
    e = html.escape
    body = "".join(f"<h2>{e(title)}</h2>" + ("<pre>" + e(lines[0]) + "</pre>" if title == "Request" else "<ul>" + "".join(f"<li>{e(l)}</li>" for l in lines) + "</ul>") for title, lines in sections(d))
    return ("<!doctype html><html lang=en><meta charset=utf-8><title>Task report</title>"
            "<style>body{font:14px/1.5 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;color:#111}"
            "pre{white-space:pre-wrap;background:#f4f4f4;padding:.6rem;border-radius:4px}h2{border-bottom:1px solid #ccc;margin-top:1.6rem}"
            "@media print{body{margin:0}}</style>"
            f"<h1>Task report {e(d['task']['id'][:8])}</h1>{body}</html>")
