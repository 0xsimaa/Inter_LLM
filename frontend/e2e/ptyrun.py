"""Run a command in a pty and answer prompts: ptyrun.py TIMEOUT 'prompt-regex=answer' ... -- cmd args"""
import os, pty, re, select, sys, time
t=float(sys.argv[1]); i=sys.argv.index('--'); rules=[a.split('=',1) for a in sys.argv[2:i]]; cmd=sys.argv[i+1:]
pid,fd=pty.fork()
if pid==0: os.execvp(cmd[0],cmd)
buf=b''; used=set(); end=time.time()+t; out=b''
while time.time()<end:
    r,_,_=select.select([fd],[],[],0.3)
    if r:
        try: d=os.read(fd,4096)
        except OSError: break
        if not d: break
        out+=d; buf+=d
        for n,(pat,ans) in enumerate(rules):
            if n in used: continue
            if re.search(pat.encode(),buf,re.I) :
                os.write(fd,(ans+"\n").encode()); buf=b""; used.discard(-1); break
    else:
        try:
            p,st=os.waitpid(pid,os.WNOHANG)
            if p: break
        except ChildProcessError: break
try: _,st=os.waitpid(pid,0)
except ChildProcessError: st=0
sys.stdout.write(re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]','',out.decode(errors='replace')).replace('\r',''))
sys.exit(os.waitstatus_to_exitcode(st) if isinstance(st,int) else 0)
