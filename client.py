"""AETHER graphical HTTP/HTTPS client. Every web request uses the proxy socket."""
import socket
import ssl
import http.client
import threading
import queue
import time
from urllib.parse import urlsplit
import tkinter as tk
from tkinter import ttk

BG, PANEL, TEXT, MUTED, CYAN = '#0a1220', '#142237', '#edf5ff', '#91a5bd', '#28d9ef'
DISPLAY_LIMIT = 1024 * 1024


def parse_url(url):
    if any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError('URL must not contain spaces or control characters')
    p = urlsplit(url)
    if p.scheme not in ('http', 'https') or not p.hostname or p.username is not None:
        raise ValueError('Enter a valid http:// or https:// URL without credentials')
    port = p.port or (443 if p.scheme == 'https' else 80)
    if p.scheme == 'https' and port != 443:
        raise ValueError('HTTPS tunnel is restricted to port 443')
    host = p.hostname.encode('idna').decode('ascii')
    path = (p.path or '/') + ('?' + p.query if p.query else '')
    path.encode('ascii')  # Require percent-encoded non-ASCII paths.
    return p.scheme, host, port, path


def request(proxy_host, proxy_port, url, method='GET', on_socket=lambda s: None):
    scheme, host, port, path = parse_url(url)
    if method not in ('GET', 'HEAD', 'OPTIONS'):
        raise ValueError('Unsupported method')
    authority = f'[{host}]' if ':' in host else host
    host_header = authority + (f':{port}' if port != (443 if scheme == 'https' else 80) else '')
    start = time.monotonic()
    sock = socket.create_connection((proxy_host, proxy_port), timeout=10)
    response = None
    try:
        on_socket(sock)
        sock.settimeout(15)
        if scheme == 'https':
            target = f'{authority}:{port}'
            sock.sendall(f'CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n'.encode('ascii'))
            # Read exactly the CONNECT header, without buffering future TLS bytes.
            raw = bytearray()
            while not raw.endswith(b'\r\n\r\n'):
                byte = sock.recv(1)
                if not byte or len(raw) >= 65536:
                    raise OSError('Invalid CONNECT response')
                raw.extend(byte)
            status = raw.split(b'\r\n', 1)[0].split()
            if len(status) < 2 or status[1] != b'200':
                raise OSError('Proxy tunnel rejected: ' + raw.split(b'\r\n', 1)[0].decode('ascii', 'replace'))
            # Certificate chain and hostname verification remain enabled.
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
            on_socket(sock)
            sock.do_handshake()
            target = path
        else:
            target = f'http://{host_header}{path}'
        wire = f'{method} {target} HTTP/1.1\r\nHost: {host_header}\r\nUser-Agent: AetherProxyLab/1.0\r\nAccept: */*\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n'
        sock.sendall(wire.encode('ascii'))
        # http.client parses HTTP framing only; it does not open any connection.
        response = http.client.HTTPResponse(sock, method=method)
        response.begin()
        headers = '\n'.join(f'{k}: {v}' for k, v in response.getheaders())
        chunks = bytearray(); total = 0
        while True:
            if time.monotonic() - start > 60:
                raise TimeoutError('Request exceeded 60-second budget')
            chunk = response.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if len(chunks) < DISPLAY_LIMIT:
                chunks.extend(chunk[:DISPLAY_LIMIT-len(chunks)])
        charset = response.headers.get_content_charset() or 'utf-8'
        try:
            body = chunks.decode(charset, errors='replace')
        except LookupError:
            body = chunks.decode('utf-8', errors='replace')
        if total > DISPLAY_LIMIT:
            body += '\n\n[Display limited to first 1 MiB; full response received.]'
        return dict(code=response.status, reason=response.reason, headers=headers, body=body,
                    size=total, ms=(time.monotonic()-start)*1000)
    finally:
        if response:
            response.close()
        sock.close()
        on_socket(None)


class ClientApp:
    def __init__(self, root):
        self.root = root; self.events = queue.Queue(); self.connected = False; self.busy = False
        self.lock = threading.Lock(); self.current_socket = None; self.generation = 0
        root.title('AETHER / Request studio'); root.geometry('1150x760'); root.minsize(820, 560); root.configure(bg=BG)
        style = ttk.Style(root); style.theme_use('clam')
        style.configure('TEntry', fieldbackground='#20324a', foreground=TEXT, insertcolor=TEXT)
        style.configure('TButton', background='#203952', foreground=TEXT, padding=9, borderwidth=0)
        style.map('TButton', background=[('active','#30617a')])
        style.configure('TCombobox', fieldbackground='#20324a', foreground=TEXT, background=PANEL, arrowcolor=CYAN)
        style.map('TCombobox', fieldbackground=[('readonly','#20324a')], foreground=[('readonly',TEXT)])
        style.configure('TNotebook', background=BG, borderwidth=0); style.configure('TNotebook.Tab', background=PANEL, foreground=MUTED, padding=[16,9]); style.map('TNotebook.Tab', background=[('selected','#203952')], foreground=[('selected',CYAN)])
        side = tk.Frame(root, bg=PANEL, width=260, padx=18, pady=24); side.pack(side='left',fill='y'); side.pack_propagate(False)
        self.label(side,'AETHER / 02',20,CYAN).pack(anchor='w'); self.label(side,'REQUEST STUDIO',10,MUTED).pack(anchor='w',pady=(0,25))
        self.status = self.label(side,'● DISCONNECTED',12,MUTED); self.status.pack(anchor='w',pady=8)
        self.host = tk.StringVar(value='127.0.0.1'); self.port = tk.StringVar(value='8080')
        self.settings = []
        for name,var in [('Proxy address',self.host),('Proxy port',self.port)]:
            self.label(side,name,10,MUTED).pack(anchor='w',pady=(10,5)); entry=ttk.Entry(side,textvariable=var); entry.pack(fill='x',ipady=5); self.settings.append(entry)
        ttk.Button(side,text='Connect to proxy',command=self.connect).pack(fill='x',pady=(18,6)); ttk.Button(side,text='Disconnect',command=self.disconnect).pack(fill='x')
        self.label(side,'REQUEST HISTORY',10,MUTED).pack(anchor='w',pady=(25,8))
        self.history = tk.Listbox(side,bg=BG,fg=TEXT,selectbackground='#30617a',relief='flat',highlightthickness=0,font=('Segoe UI',10)); self.history.pack(fill='both',expand=True); self.history.bind('<Double-1>',self.reuse); self.records=[]
        main=tk.Frame(root,bg=BG,padx=24,pady=22); main.pack(fill='both',expand=True)
        self.label(main,'Request workspace',25,TEXT).pack(anchor='w'); self.label(main,'HTTP FORWARDING  /  VERIFIED HTTPS TUNNEL',10,MUTED).pack(anchor='w',pady=(0,20))
        bar=tk.Frame(main,bg=BG); bar.pack(fill='x'); self.method=tk.StringVar(value='GET'); ttk.Combobox(bar,textvariable=self.method,values=['GET','HEAD','OPTIONS'],state='readonly',width=9).pack(side='left',ipady=5)
        self.url=tk.StringVar(value='https://example.com/'); ttk.Entry(bar,textvariable=self.url,font=('Segoe UI',12)).pack(side='left',fill='x',expand=True,padx=8,ipady=7); self.send_btn=ttk.Button(bar,text='Send request',command=self.send); self.send_btn.pack(side='right')
        self.protocol=self.label(main,'HTTPS / TLS verified',10,CYAN); self.protocol.pack(anchor='w',pady=8); self.url.trace_add('write',lambda *_: self.protocol.configure(text='HTTPS / TLS verified' if self.url.get().startswith('https://') else 'HTTP / plain TCP' if self.url.get().startswith('http://') else 'Enter HTTP or HTTPS URL'))
        metrics=tk.Frame(main,bg=PANEL,padx=12,pady=12); metrics.pack(fill='x',pady=(6,14)); self.metrics=[]
        for name in ['STATUS','RESPONSE TIME','BODY SIZE']:
            col=tk.Frame(metrics,bg=PANEL); col.pack(side='left',fill='x',expand=True); self.label(col,name,9,MUTED).pack(anchor='w'); val=self.label(col,'—',17,CYAN); val.pack(anchor='w'); self.metrics.append(val)
        toolbar=tk.Frame(main,bg=BG); toolbar.pack(fill='x'); self.message=self.label(toolbar,'Connect to the proxy to begin.',10,MUTED); self.message.pack(side='left'); ttk.Button(toolbar,text='Copy',command=self.copy).pack(side='right'); ttk.Button(toolbar,text='Clear',command=self.clear).pack(side='right',padx=6)
        self.tabs=ttk.Notebook(main); self.tabs.pack(fill='both',expand=True,pady=(8,0)); self.outputs=[]
        for name in ['Response body','Response headers']:
            pane=tk.Frame(self.tabs,bg=PANEL); self.tabs.add(pane,text=name); scroll=ttk.Scrollbar(pane); scroll.pack(side='right',fill='y'); text=tk.Text(pane,bg=PANEL,fg=TEXT,font=('Consolas',10),relief='flat',wrap='word',padx=12,pady=12,yscrollcommand=scroll.set,state='disabled'); text.pack(fill='both',expand=True); scroll.configure(command=text.yview); self.outputs.append(text)
        self.root.protocol('WM_DELETE_WINDOW',self.quit); self.root.after(100,self.poll)

    def label(self,parent,text,size,color):
        return tk.Label(parent,text=text,font=('Segoe UI',size),fg=color,bg=parent['bg'])

    def set_busy(self,flag):
        self.busy=flag; self.send_btn.configure(state='disabled' if flag else 'normal')

    def connect(self):
        if self.busy or self.connected:
            return
        try:
            host,port=self.host.get().strip(),int(self.port.get());
            if not host or not 1<=port<=65535: raise ValueError('Invalid proxy address or port')
        except ValueError as exc:
            self.message.configure(text=str(exc)); return
        self.set_busy(True); self.message.configure(text='Connecting…'); gen=self.generation
        def work():
            try:
                with socket.create_connection((host,port),timeout=5): pass
                self.events.put((gen,'connected',(host,port)))
            except OSError as exc: self.events.put((gen,'error',str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def disconnect(self):
        with self.lock:
            self.generation+=1; sock=self.current_socket; self.current_socket=None
        if sock:
            try: sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            sock.close()
        self.connected=False; self.set_busy(False); self.status.configure(text='● DISCONNECTED',fg=MUTED); self.message.configure(text='Proxy disconnected')
        for entry in self.settings: entry.configure(state='normal')

    def send(self):
        if self.busy: return
        if not self.connected: self.message.configure(text='Connect to the proxy first.'); return
        url,method=self.url.get().strip(),self.method.get()
        try: parse_url(url)
        except (ValueError,UnicodeError) as exc: self.message.configure(text=str(exc)); return
        self.clear(); self.set_busy(True); self.message.configure(text='Request in progress…'); gen=self.generation; host,port=self.endpoint
        def track(sock):
            with self.lock:
                if gen!=self.generation:
                    if sock: sock.close(); raise OSError('Request cancelled')
                    return
                self.current_socket=sock
        def work():
            try: self.events.put((gen,'response',(url,method,request(host,port,url,method,track))))
            except (OSError,ValueError,http.client.HTTPException,UnicodeError) as exc: self.events.put((gen,'error',str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def write(self,widget,text):
        widget.configure(state='normal'); widget.delete('1.0','end'); widget.insert('1.0',text); widget.configure(state='disabled')

    def clear(self):
        for w in self.outputs: self.write(w,'')
        for w in self.metrics: w.configure(text='—')

    def copy(self):
        index=self.tabs.index(self.tabs.select()); self.root.clipboard_clear(); self.root.clipboard_append(self.outputs[index].get('1.0','end-1c')); self.message.configure(text='Copied selected response tab')

    def reuse(self,_event):
        index=self.history.curselection()
        if index: url,method=self.records[index[0]]; self.url.set(url); self.method.set(method)

    def poll(self):
        while True:
            try: gen,kind,data=self.events.get_nowait()
            except queue.Empty: break
            if gen!=self.generation: continue
            self.set_busy(False)
            if kind=='connected':
                self.endpoint=data; self.connected=True; self.status.configure(text='● PROXY READY',fg=CYAN); self.message.configure(text='Proxy reachable; requests use fresh TCP connections.')
                for entry in self.settings: entry.configure(state='disabled')
            elif kind=='error':
                self.message.configure(text='Request failed — see response body'); self.metrics[0].configure(text='ERROR'); self.write(self.outputs[0],data); self.tabs.select(0)
            else:
                url,method,r=data; self.metrics[0].configure(text=f"{r['code']} {r['reason']}",fg=CYAN if r['code']<400 else '#ff8b88'); self.metrics[1].configure(text=f"{r['ms']:.0f} ms"); self.metrics[2].configure(text=f"{r['size']/1024:.2f} KB"); self.write(self.outputs[0],r['body']); self.write(self.outputs[1],r['headers']); self.message.configure(text='Response received via proxy'); self.records.insert(0,(url,method)); self.history.insert(0,f"{r['code']}  {method}  {url}");
                if len(self.records)>100: self.records.pop(); self.history.delete('end')
        self.root.after(100,self.poll)

    def quit(self):
        self.disconnect(); self.root.destroy()


if __name__=='__main__':
    window=tk.Tk(); ClientApp(window); window.mainloop()
