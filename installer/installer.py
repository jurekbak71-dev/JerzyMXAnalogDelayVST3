"""Jerzy MPC Installer 0.4 — Akai SDK based desktop utility."""
import contextlib
import concurrent.futures
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import sys
import tempfile
import threading
import urllib.request
import webbrowser
import zipfile
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from vendor import mpc_remote as sdk

ROOT=Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"JerzyAudio"/"MPCInstaller"
REPO="jurekbak71-dev/JerzyMXAnalogDelayVST3"
API="https://api.github.com/repos/"+REPO
ACTIONS="https://github.com/"+REPO+"/actions/workflows/mpc-build.yml?query=branch%3Ampc-gen2"

def valid_host(value):
    ip=ipaddress.IPv4Address(value.strip())
    if not any(ip in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
        raise ValueError("Wpisz prywatny adres IPv4 MPC.")
    return str(ip)

def inspect_zip(path):
    with zipfile.ZipFile(path) as z:
        entries=z.infolist()
        if not entries or len(entries)>20000 or sum(x.file_size for x in entries)>1024**3:
            raise ValueError("Nieprawidłowy lub zbyt duży ZIP.")
        names=set()
        for e in entries:
            n=e.filename.replace("\\","/")
            if n.startswith("/") or ":" in n or ".." in n.split("/") or ((e.external_attr>>16)&0o170000)==0o120000:
                raise ValueError("Niebezpieczna ścieżka ZIP.")
            key=n.rstrip("/").casefold()
            if key in names: raise ValueError("Powtarzająca się ścieżka ZIP.")
            names.add(key)
        manifests=[e for e in entries if not e.is_dir() and e.filename.rstrip("/").split("/")[-1]=="plugin.json"]
        nested=[e for e in entries if not e.is_dir() and e.filename.lower().endswith(".zip")]
        return bool(manifests),nested,sum(e.file_size for e in entries)

def resolve_packages(path,work,depth=0,budget=None):
    """Unwrap Actions artifacts safely; only direct plugin ZIPs reach the SDK."""
    if budget is None: budget=[1024**3,32]
    if depth>2: raise ValueError("Za głębokie zagnieżdżenie ZIP.")
    direct,nested,size=inspect_zip(path)
    budget[0]-=size; budget[1]-=1
    if budget[0]<0 or budget[1]<0: raise ValueError("Przekroczono limit rozpakowania ZIP.")
    if direct: return [str(path)]
    if not nested: raise ValueError("Brak plugin.json i wewnętrznych pakietów ZIP.")
    result=[]
    with zipfile.ZipFile(path) as z:
        for e in nested:
            # Generated filenames, never extract archive-controlled paths.
            with tempfile.NamedTemporaryFile(dir=work,suffix=".zip",delete=False) as out:
                with z.open(e) as src: shutil.copyfileobj(src,out,65536)
                child=out.name
            result.extend(resolve_packages(child,work,depth+1,budget))
    return result

def check_zip(path):
    with tempfile.TemporaryDirectory() as work:
        resolve_packages(path,work)


def load_settings():
    try: return valid_host(json.loads((ROOT/"settings.json").read_text())["host"])
    except (OSError,ValueError,KeyError,TypeError): return ""

def save_settings(host):
    ROOT.mkdir(parents=True,exist_ok=True)
    tmp=ROOT/"settings.tmp"
    tmp.write_text(json.dumps({"host":valid_host(host)}),encoding="utf-8")
    tmp.replace(ROOT/"settings.json")

# Use system OpenSSH and retain host identity instead of SDK's default bypass.
_original_command=sdk.Remote._command
def secure_command(self, command):
    ROOT.mkdir(parents=True,exist_ok=True)
    args=_original_command(self,command)
    return ["StrictHostKeyChecking=accept-new" if x=="StrictHostKeyChecking=no" else
            'UserKnownHostsFile="'+str(ROOT/"known_hosts")+'"' if x.startswith("UserKnownHostsFile=") else x for x in args]
sdk.Remote._command=secure_command

# Passwords passed to OpenSSH through an askpass process, not argv or disk.
# The same frozen executable handles askpass; avoid the SDK's Windows batch echo.
def askpass_path(self):
    if getattr(sys,"frozen",False): return sys.executable
    return _original_askpass(self)
_original_askpass=sdk.Remote._askpass_script
sdk.Remote._askpass_script=askpass_path

def is_mpc(info):
    model=str(info.get("dt.model") or "")
    return bool(model and any(x in model.lower() for x in ("mpc","akai","inmusic")))

# Preserve the pinned SDK file; adapt only its documented user storage mount.
_sdk_discover_drives=sdk.discover_drives
def discover_drives(remote):
    drives=_sdk_discover_drives(remote)
    rc,out,err=remote.text("cat /proc/mounts")
    if rc!=0: raise RuntimeError("Nie można odczytać listy montowań MPC.")
    for line in out.splitlines():
        p=line.split()
        if len(p)>=4 and sdk.unescape_mount(p[1])=="/storage" and p[2] in ("exfat","vfat","ext4","ntfs","ntfs3","fuseblk"):
            if not any(d.mount=="/storage" for d in drives):
                d=sdk.Drive(p[0],"/storage",p[2],p[3])
                d.name="Pamięć wewnętrzna MPC"
                drives.append(d)
    return sorted(drives,key=lambda d:(not d.writable,d.noexec,not (d.mount=="/storage" or d.recommended),d.mount))

def check_destination(selected):
    if not selected.writable: raise RuntimeError("Dysk tylko do odczytu.")
    if selected.noexec:
        print("OSTRZEŻENIE: noexec — MPC może nie załadować wtyczki. Preferuj pamięć wewnętrzną.")

def execute(host,action,drive="",package="",output="",password=None):
    host=valid_host(host)
    if not shutil.which("ssh"): raise RuntimeError("Włącz OpenSSH Client w opcjonalnych funkcjach Windows.")
    if password is not None and not getattr(sys,"frozen",False) and os.name=="nt":
        raise RuntimeError("Logowanie hasłem w Windows dostępne w wydaniu EXE; dla źródła użyj klucza SSH.")
    os.environ.pop("MPC_SSH_BIN",None)
    os.environ.pop("MPC_SSH_PASSWORD",None)
    sdk.S=sdk.Style(False)
    remote=sdk.Remote(host,"root",22,password)
    try:
        sdk.connect(remote)
        info=sdk.get_info(remote)
        if not is_mpc(info): raise RuntimeError("Nie potwierdzono modelu MPC. Operacja zablokowana.")
        print("Model:",info["dt.model"])
        print("\n".join(sdk.info_rows(host,info)))
        if action in ("add","update") and not sdk.device_arch(info): raise RuntimeError("Nieznana architektura MPC.")
        drives=discover_drives(remote)
        if action=="connect": return [(d.mount,d.name,bool(d.writable),bool(d.noexec)) for d in drives]
        with tempfile.TemporaryDirectory() as work:
            if action=="restart":
                if not sdk.action_restart(sdk.Context(remote,info,None,True,work)): raise RuntimeError("Restart nieudany.")
                return
            selected=next((d for d in drives if d.mount==drive),None)
            if selected is None: raise RuntimeError("Dysk niedostępny. Połącz ponownie.")
            ctx=sdk.Context(remote,info,selected,True,work)
            if action=="list":
                exists,plugins=sdk.list_plugins(remote,selected); sdk.show_plugins(plugins,selected,exists)
            elif action=="doctor":
                if not sdk.action_doctor(ctx,drives): raise RuntimeError("Diagnostyka wykryła problemy.")
            elif action in ("add","update"):
                packages=resolve_packages(package,work)
                check_destination(selected)
                # Validate all packages and the required architecture before any remote write.
                for src in packages:
                    for lp in sdk.load_sources(src,work):
                        if lp.errors or ctx.arch not in lp.builds:
                            raise RuntimeError(f"Nieprawidłowy pakiet {lp.folder}: {', '.join(lp.errors) or 'brak '+str(ctx.arch)}")
                print(f"Rozpoznano {len(packages)} pakiet(y) ZIP wtyczek.")
                if action=="update":
                    backup=ROOT/"backups"
                    if not sdk.action_export(ctx,[],True,str(backup)): raise RuntimeError("Kopia nieudana. Aktualizacja przerwana.")
                if not sdk.action_add(ctx,packages,replace=action=="update"): raise RuntimeError("Instalacja nieudana. Sprawdź log.")
            elif action=="backup":
                if not sdk.action_export(ctx,[],True,output): raise RuntimeError("Eksport nieudany.")
            else: raise ValueError("Nieznana operacja.")
    finally: remote.close()

def discover(seed):
    # Explicit, bounded search of a single user-selected /24. No login attempts.
    network=ipaddress.IPv4Network(valid_host(seed)+"/24",strict=False)
    def probe(ip):
        try:
            with socket.create_connection((str(ip),22),timeout=.35) as s:
                s.settimeout(.5)
                return str(ip) if s.recv(128).startswith(b"SSH-") else None
        except OSError: return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        return [v for v in pool.map(probe,network.hosts()) if v]

def github_json(url,token=""):
    headers={"Accept":"application/vnd.github+json","User-Agent":"Jerzy-MPC-Installer"}
    if token: headers["Authorization"]="Bearer "+token
    with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=30) as r:
        return json.load(r)

def latest_artifact(token=""):
    data=github_json(API+"/actions/workflows/mpc-build.yml/runs?branch=mpc-gen2&status=success&per_page=10",token)
    for run in data["workflow_runs"]:
        for a in github_json(API+"/actions/runs/"+str(run["id"])+"/artifacts",token)["artifacts"]:
            if a["name"]=="MX-Delay-MPC" and not a["expired"]: return a,run
    raise RuntimeError("Brak aktualnego artefaktu MX Delay.")

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        new=super().redirect_request(req,fp,code,msg,headers,newurl)
        if new and not newurl.startswith("https://"): raise RuntimeError("Przekierowanie bez HTTPS.")
        if new and not newurl.startswith("https://api.github.com/"):
            new.remove_header("Authorization")
        return new

def download_latest(token=""):
    a,run=latest_artifact(token)
    digest=a.get("digest","")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}",digest or ""): raise RuntimeError("Brak sumy SHA-256 artefaktu.")
    url=API+"/actions/artifacts/"+str(a["id"])+"/zip"
    headers={"User-Agent":"Jerzy-MPC-Installer","Accept":"application/vnd.github+json"}
    if token: headers["Authorization"]="Bearer "+token
    ROOT.mkdir(parents=True,exist_ok=True)
    dest=ROOT/("MX-Delay-MPC-"+str(a["id"])+".zip")
    with tempfile.NamedTemporaryFile(dir=ROOT,delete=False) as f:
        temp=Path(f.name)
    try:
        h=hashlib.sha256(); size=0
        with urllib.request.build_opener(SafeRedirect()).open(urllib.request.Request(url,headers=headers),timeout=60) as r,temp.open("wb") as f:
            while True:
                data=r.read(65536)
                if not data: break
                size+=len(data)
                if size>1024**3: raise RuntimeError("Pakiet za duży.")
                h.update(data); f.write(data)
        if "sha256:"+h.hexdigest()!=digest: raise RuntimeError("Niezgodna suma SHA-256.")
        check_zip(temp); temp.replace(dest)
        print("Pobrano i sprawdzono SHA-256:",run["head_sha"])
        return str(dest)
    finally: temp.unlink(missing_ok=True)

class LogWriter:
    encoding="utf-8"
    def __init__(self,q): self.q=q
    def write(self,t):
        if t: self.q.put(("log",t))
        return len(t)
    def flush(self): pass
    def isatty(self): return False

def main(smoke=False):
    root=tk.Tk(); root.title("Jerzy Audio | MPC Installer 0.2"); root.geometry("1000x720"); root.minsize(820,620)
    style=ttk.Style(root); style.theme_use("clam")
    style.configure(".",background="#142524",foreground="#e5f1ef",fieldbackground="#e8f4f2",font=("Segoe UI",10))
    style.configure("TButton",background="#24504d",foreground="white",padding=7)
    style.configure("TEntry",foreground="#142524"); style.configure("TCombobox",foreground="#142524")
    style.configure("Header.TLabel",font=("Segoe UI",23,"bold"),foreground="#69d7ca")
    f=ttk.Frame(root,padding=18); f.pack(fill="both",expand=True); f.columnconfigure(1,weight=1); f.rowconfigure(9,weight=1)
    ttk.Label(f,text="JERZY MPC INSTALLER",style="Header.TLabel").grid(row=0,column=0,columnspan=4,sticky="w")
    host=tk.StringVar(value=load_settings()); drive=tk.StringVar(); package=tk.StringVar(); pw=tk.StringVar(); token=tk.StringVar(); use_pw=tk.BooleanVar()
    status=tk.StringVar(value="Wprowadź IP MPC z ustawień Wi-Fi."); events=queue.Queue(); state={"busy":False,"connected":None,"drives":{}}
    buttons=[]
    def label(t,r): ttk.Label(f,text=t).grid(row=r,column=0,sticky="w",pady=4)
    def entry(v,r,**kw):
        e=ttk.Entry(f,textvariable=v,**kw); e.grid(row=r,column=1,sticky="ew",padx=8); return e
    label("IP MPC / podsieć",1); entry(host,1)
    label("Hasło SSH",2); entry(pw,2,show="*"); ttk.Checkbutton(f,text="Użyj hasła (EXE)",variable=use_pw).grid(row=2,column=2,columnspan=2,sticky="w")
    label("Dysk docelowy",3); combo=ttk.Combobox(f,textvariable=drive,state="readonly"); combo.grid(row=3,column=1,columnspan=3,sticky="ew",padx=8)
    label("Pakiet ZIP",4); entry(package,4)
    def pick():
        p=filedialog.askopenfilename(filetypes=[("Pakiet MPC","*.zip")])
        if p: package.set(p)
    ttk.Button(f,text="Wybierz...",command=pick).grid(row=4,column=2,sticky="ew")
    label("GitHub token (opcjonalny)",5); entry(token,5,show="*")
    def append(s): log.configure(state="normal"); log.insert("end",s); log.see("end"); log.configure(state="disabled")
    def refresh():
        connected=state["connected"]==host.get().strip() and bool(state["drives"])
        for b,needs in buttons: b.configure(state="disabled" if state["busy"] or (needs and not connected) else "normal")
    def start(action):
        if state["busy"]: return
        try:
            ip=valid_host(host.get()) if action!="download" else ""
            target=state["drives"].get(drive.get(),""); path=package.get().strip(); out=""
            password=pw.get() if use_pw.get() else None; key=token.get().strip()
            if action not in ("connect","restart","discover","download") and not target: raise ValueError("Wybierz dysk.")
            if action=="discover" and not messagebox.askyesno("Wykrywanie","Sprawdzić port SSH w tej podsieci /24? Wyniki to kandydaci, nie potwierdzone MPC."): return
            if action in ("add","update"):
                if not Path(path).is_file(): raise ValueError("Wybierz ZIP.")
                if not messagebox.askyesno("Potwierdzenie",f"{action}: {Path(path).name}\n{ip} / {target}\nAktualizacja tworzy kopię wszystkich wtyczek na dysku."+("\nUWAGA: noexec — wtyczka może się nie uruchomić." if "[noexec]" in drive.get() else "")): return
            if action=="backup":
                out=filedialog.askdirectory(title="Folder kopii")
                if not out: return
            if action=="restart" and not messagebox.askyesno("Restart MPC","Czy projekt zapisano? Restart przerwie audio i usunie niezapisane zmiany."): return
        except Exception as e: messagebox.showerror("Błąd",str(e)); return
        state["busy"]=True; status.set("Operacja: "+action); refresh(); append("\n--- "+action+" ---\n")
        if action=="connect": state["connected"]=None; state["drives"]={}; combo.configure(values=[]); drive.set("")
        def work():
            try:
                with contextlib.redirect_stdout(LogWriter(events)),contextlib.redirect_stderr(LogWriter(events)):
                    result=discover(ip) if action=="discover" else download_latest(key) if action=="download" else execute(ip,action,target,path,out,password)
                events.put(("done",(action,ip,result)))
            except BaseException as e: events.put(("error",str(e) or repr(e)))
        threading.Thread(target=work,daemon=True).start()
    def button(parent,t,a,needs=True):
        b=ttk.Button(parent,text=t,command=lambda:start(a)); buttons.append((b,needs)); return b
    button(f,"Połącz","connect",False).grid(row=1,column=2,sticky="ew")
    button(f,"Szukaj SSH","discover",False).grid(row=1,column=3,sticky="ew",padx=4)
    button(f,"Pobierz MX Delay","download",False).grid(row=5,column=2,columnspan=2,sticky="ew")
    bar=ttk.Frame(f); bar.grid(row=6,column=0,columnspan=4,sticky="ew",pady=10)
    for t,a in [("Instaluj","add"),("Aktualizuj","update"),("Lista","list"),("Diagnostyka","doctor"),("Kopia ZIP","backup"),("Restart MPC","restart")]:
        button(bar,t,a).pack(side="left",padx=2)
    ttk.Button(f,text="Kompilacje GitHub / pobieranie ręczne",command=lambda:webbrowser.open(ACTIONS)).grid(row=7,column=0,columnspan=4,sticky="w")
    ttk.Label(f,textvariable=status).grid(row=8,column=0,columnspan=4,sticky="w",pady=5)
    log=tk.Text(f,bg="#0c1918",fg="#d6e8e4",wrap="word",font=("Consolas",10),state="disabled"); log.grid(row=9,column=0,columnspan=4,sticky="nsew")
    scroll=ttk.Scrollbar(f,command=log.yview); scroll.grid(row=9,column=4,sticky="ns"); log.configure(yscrollcommand=scroll.set)
    def poll():
        try:
            while True:
                kind,v=events.get_nowait()
                if kind=="log": append(v); continue
                state["busy"]=False
                if kind=="error": append("\nBŁĄD: "+v+"\n"); status.set("Operacja nieudana."); messagebox.showerror("Błąd",v)
                else:
                    action,ip,result=v
                    if action=="connect":
                        state["connected"]=ip; state["drives"]={f"{n} | {m}"+(" [RO]" if not w else "")+(" [noexec]" if x else ""):m for m,n,w,x in result}
                        combo.configure(values=list(state["drives"]))
                        if state["drives"]: combo.current(0)
                        try: save_settings(ip)
                        except OSError as e: append("Nie zapisano IP: "+str(e))
                    elif action=="download": package.set(result)
                    elif action=="discover":
                        append("Kandydaci SSH: "+(", ".join(result) or "brak")+"\n")
                        if result:
                            dialog=tk.Toplevel(root); dialog.title("Wybierz adres"); lb=tk.Listbox(dialog,width=35,height=min(12,len(result))); lb.pack(padx=10,pady=10)
                            for address in result: lb.insert("end",address)
                            def select():
                                if lb.curselection(): host.set(lb.get(lb.curselection()[0])); dialog.destroy()
                            ttk.Button(dialog,text="Wybierz",command=select).pack(pady=5)
                    status.set("Operacja zakończona."); append("\nOK\n")
                refresh()
        except queue.Empty: pass
        root.after(100,poll)
    def close():
        if state["busy"]: messagebox.showwarning("Operacja trwa","Nie zamykaj podczas operacji."); return
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close); host.trace_add("write",lambda *_:refresh()); refresh(); poll()
    if smoke: root.update_idletasks(); root.after(400,root.destroy)
    root.mainloop()

if __name__=="__main__":
    if getattr(sys,"frozen",False) and os.environ.get("SSH_ASKPASS_REQUIRE")=="force" and "MPC_ASKPASS_PW" in os.environ:
        # Console executable required: OpenSSH reads stdout.
        print(os.environ["MPC_ASKPASS_PW"]); sys.exit(0)
    main("--smoke" in sys.argv)
