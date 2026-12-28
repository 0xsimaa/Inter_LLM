#!/usr/bin/env python3
"""User-local launcher for the human approval tool (standard mode). Run it through `./interllm approve|review|keygen|bind`.

A user-local install has no root, so here the approval tool runs ONLY from the read-only runtime directory
(<data>/app/<version>-<digest>/, every file mode 0444/dirs 0555, owned by you) under `python -I` (no current directory, no PYTHONPATH, no user site). Anything the
application's own processes could modify while you sign is therefore limited to what your own account can already change: this is the documented weaker boundary of
standard mode. Keep the approval key on a computer or account you trust."""
import os, stat, sys


def readonly_chain(runtime: str, owner: int) -> str | None:
    real = os.path.realpath(runtime)
    if real != os.path.abspath(runtime): return "the runtime path goes through a symlink"
    for dp, dn, fn in os.walk(real, followlinks=False):
        for n in [dp] + [os.path.join(dp, f) for f in dn + fn]:
            st = os.lstat(n)
            if st.st_uid != owner or st.st_mode & 0o222 or stat.S_ISLNK(st.st_mode): return f"{n} is writable, a link, or not yours; the installed runtime must be read-only"
    cur = os.path.dirname(real)
    while cur != "/":
        st = os.lstat(cur)
        sticky_root = st.st_uid == 0 and st.st_mode & stat.S_ISVTX                    # /tmp-style: others cannot rename or replace entries they do not own
        if st.st_uid not in (0, owner) or (st.st_mode & 0o022 and not sticky_root): return f"{cur} is group/world-writable or owned by someone else"
        cur = os.path.dirname(cur)
    return None


def main(argv):
    if not sys.flags.isolated: sys.exit("refusing to run: start through `python3 -I -B` (./interllm does this)")
    runtime = os.environ.get("INTERLLM_RUNTIME_ROOT") or sys.exit("INTERLLM_RUNTIME_ROOT is not set; run this through ./interllm")
    why = readonly_chain(runtime, os.geteuid())
    if why: sys.exit(f"refusing to run: {why}")
    sys.path[:0] = [os.path.join(runtime, "backend")]
    from publisher import approver
    approver.set_trusted_owners((0, os.geteuid()))
    return approver.main(argv)


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
