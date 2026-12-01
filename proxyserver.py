"""Local HTTP forward proxy and HTTPS CONNECT tunnel, with Tk dashboard."""
import socket
import threading
import select
import queue
import time
import ipaddress
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from datetime import datetime
import tkinter as tk
from tkinter import ttk

BG, PANEL, TEXT, MUTED, CYAN = '#0a1220', '#142237', '#edf5ff', '#91a5bd', '#28d9ef'
LIMIT = 65536
TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")


def read_head(sock):
    data = bytearray()
    while b'\r\n\r\n' not in data:
        chunk = sock.recv(8192)
        if not chunk:
            raise ValueError('Incomplete headers')
        data.extend(chunk)
        if len(data) > LIMIT and b'\r\n\r\n' not in data[:LIMIT]:
            raise ValueError('Headers exceed limit')
    head, tail = bytes(data).split(b'\r\n\r\n', 1)
    return head.decode('iso-8859-1'), tail


def authority(value, default):
    p = urlsplit('//' + value)
    if not p.hostname or p.username is not None or p.path or p.query or p.fragment:
        raise ValueError('Invalid destination')
    if any(c.isspace() for c in value):
        raise ValueError('Invalid destination')
    return p.hostname, p.port or default


class Proxy:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = queue.Queue(maxsize=2000)
        self.stats = dict(total=0, http=0, https=0, active=0, success=0, failed=0, bytes=0)
        self.running = False
        self.listener = None
        self.sockets = set()
        self.started = 0
        self.pool = None
        self.slots = None
        self.generation = 0

    def log(self, message):
        try:
            self.events.put_nowait((datetime.now().strftime('%H:%M:%S'), message))
        except queue.Full:
            pass

    def count(self, **changes):
        with self.lock:
            for key, value in changes.items():
                self.stats[key] += value

    def snapshot(self):
        with self.lock:
            return self.stats.copy()

    def start(self, host='127.0.0.1', port=8080):
        if self.running:
            return
        if not ipaddress.ip_address(host).is_loopback or ':' in host:
            raise ValueError('Use an IPv4 loopback address (127.x.x.x); public access is disabled.')
        if not 1 <= port <= 65535:
            raise ValueError('Port must be between 1 and 65535')
        listener = socket.socket()
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((host, port))
            listener.listen(32)
            listener.settimeout(0.5)
        except Exception:
            listener.close()
            raise
        self.listener = listener
        self.pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix='proxy')
        self.slots = threading.BoundedSemaphore(32)
        self.generation += 1
        self.running = True
        self.started = time.monotonic()
        threading.Thread(target=self.accept, args=(listener, self.pool, self.slots, self.generation), daemon=True).start()
        self.log(f'Listening on {host}:{port}')

    def stop(self):
        self.running = False
        self.generation += 1
        if self.listener:
            self.listener.close()
        with self.lock:
            sockets = list(self.sockets)
        for sock in sockets:
            self.close(sock)
        if self.pool:
            self.pool.shutdown(wait=False, cancel_futures=False)
        self.log('Server stopped; connections closed')

    def close(self, sock):
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()
        with self.lock:
            self.sockets.discard(sock)

    def track(self, sock, generation):
        with self.lock:
            if not self.running or generation != self.generation:
                sock.close()
                raise OSError('Server stopped')
            self.sockets.add(sock)

    def accept(self, listener, pool, slots, generation):
        while self.running and generation == self.generation:
            try:
                client, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if not slots.acquire(blocking=False):
                self.error(client, 503, 'Proxy busy')
                client.close()
                continue
            try:
                self.track(client, generation)
                pool.submit(self.handle, client, slots, generation)
            except (OSError, RuntimeError):
                self.close(client)
                slots.release()

    def send(self, sock, data):
        sock.sendall(data)
        self.count(bytes=len(data))

    def error(self, sock, code, reason):
        body = reason.encode()
        try:
            self.send(sock, f'HTTP/1.1 {code} {reason}\r\nConnection: close\r\nContent-Length: {len(body)}\r\nContent-Type: text/plain\r\n\r\n'.encode() + body)
        except OSError:
            pass

    def relay(self, a, b):
        # Half-close on EOF; continue relaying the opposite direction.
        peers = {a: b, b: a}
        while peers:
            readable, _, _ = select.select(list(peers), [], [], 30)
            if not readable:
                raise socket.timeout('Tunnel idle timeout')
            for src in readable:
                dst = peers[src]
                data = src.recv(65536)
                if data:
                    self.send(dst, data)
                else:
                    del peers[src]
                    try:
                        dst.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass

    def handle(self, client, slots, generation):
        upstream = None
        replied = False
        counted = False
        label = 'Request'
        self.count(active=1)
        try:
            client.settimeout(10)
            # A connection probe from the GUI is not a request.
            if not client.recv(1, socket.MSG_PEEK):
                return
            self.count(total=1)
            counted = True
            head, tail = read_head(client)
            lines = head.split('\r\n')
            method, target, version = lines[0].split(' ')
            if not TOKEN.fullmatch(method) or version not in ('HTTP/1.0', 'HTTP/1.1') or any(ord(c) < 32 for c in target):
                raise ValueError('Invalid request line')
            headers = []
            for line in lines[1:]:
                name, val = line.split(':', 1)
                if not TOKEN.fullmatch(name) or any(ord(c) < 32 and c != '\t' for c in val):
                    raise ValueError('Invalid header')
                headers.append((name, val.strip()))
            hosts = [v for k, v in headers if k.lower() == 'host']
            if len(hosts) > 1:
                raise ValueError('Duplicate Host')
            connect = method == 'CONNECT'
            if connect:
                self.count(https=1)
                host, port = authority(target, 443)
                if port != 443:
                    self.error(client, 403, 'CONNECT port forbidden')
                    replied = True
                    raise ValueError('CONNECT restricted to port 443')
            else:
                self.count(http=1)
                p = urlsplit(target)
                if p.scheme:
                    if p.scheme != 'http' or p.username is not None or not p.hostname or p.fragment:
                        raise ValueError('Expected HTTP URL')
                    host, port = p.hostname, p.port or 80
                    path = p.path or '/'
                    if p.query:
                        path += '?' + p.query
                else:
                    if not target.startswith('/') or not hosts:
                        raise ValueError('Expected origin or absolute URL')
                    host, port = authority(hosts[0], 80)
                    path = target
                lengths = [v for k, v in headers if k.lower() == 'content-length']
                if any(k.lower() == 'transfer-encoding' for k, _ in headers):
                    raise ValueError('Chunked request bodies unsupported')
                if len(lengths) > 1 or (lengths and not lengths[0].isdigit()):
                    raise ValueError('Invalid Content-Length')
                length = int(lengths[0]) if lengths else 0
                if length > 8 * 1024 * 1024 or len(tail) > length:
                    raise ValueError('Invalid or oversized request body')
                if any(k.lower() == 'expect' for k, _ in headers):
                    raise ValueError('Expect header unsupported')
            label = f'{method} {host}:{port}'
            self.log(label + ' · connecting')
            # Prevent a request from recursively targeting this proxy.
            if host in ('localhost', '127.0.0.1') and self.listener and port == self.listener.getsockname()[1]:
                raise ValueError('Proxy loop forbidden')
            upstream = socket.create_connection((host, port), timeout=10)
            self.track(upstream, generation)
            upstream.settimeout(10)
            if connect:
                self.send(client, b'HTTP/1.1 200 Connection Established\r\n\r\n')
                replied = True
                self.log(label + ' · 200 tunnel established')
                if tail:
                    self.send(upstream, tail)
                self.relay(client, upstream)
                self.count(success=1)
                self.log(label + ' · tunnel closed')
            else:
                hop = {'host', 'connection', 'proxy-connection', 'proxy-authorization', 'keep-alive', 'upgrade', 'te', 'trailer'}
                for k, v in headers:
                    if k.lower() == 'connection':
                        hop.update(x.strip().lower() for x in v.split(','))
                if 'content-length' in hop:
                    raise ValueError('Invalid Connection header')
                host_header = f'[{host}]' if ':' in host else host
                if port != 80:
                    host_header += f':{port}'
                out = [f'{method} {path} HTTP/1.1', f'Host: {host_header}', 'Connection: close']
                out += [f'{k}: {v}' for k, v in headers if k.lower() not in hop]
                self.send(upstream, ('\r\n'.join(out) + '\r\n\r\n').encode('iso-8859-1') + tail)
                remaining = length - len(tail)
                while remaining:
                    data = client.recv(min(65536, remaining))
                    if not data:
                        raise ValueError('Incomplete body')
                    self.send(upstream, data)
                    remaining -= len(data)
                # Forward response framing unchanged, including chunked encoding.
                response, rest = read_head(upstream)
                code = int(response.split('\r\n', 1)[0].split()[1])
                while 100 <= code < 200 and code != 101:
                    self.send(client, response.encode('iso-8859-1') + b'\r\n\r\n')
                    # Interim responses are uncommon; preserve any buffered bytes.
                    buf = rest
                    while b'\r\n\r\n' not in buf:
                        more = upstream.recv(8192)
                        if not more or len(buf) > LIMIT:
                            raise ValueError('Invalid interim response')
                        buf += more
                    raw, rest = buf.split(b'\r\n\r\n', 1)
                    response = raw.decode('iso-8859-1')
                    code = int(response.split('\r\n', 1)[0].split()[1])
                self.send(client, response.encode('iso-8859-1') + b'\r\n\r\n' + rest)
                replied = True
                if method != 'HEAD' and code not in (204, 304):
                    while True:
                        data = upstream.recv(65536)
                        if not data:
                            break
                        self.send(client, data)
                self.count(**{'success' if code < 400 else 'failed': 1})
                self.log(f'{label} · HTTP {code}')
        except (OSError, ValueError, IndexError, UnicodeError) as exc:
            if counted:
                self.count(failed=1)
                code = 504 if isinstance(exc, socket.timeout) else 502 if isinstance(exc, OSError) else 400
                if not replied:
                    self.error(client, code, {504: 'Gateway Timeout', 502: 'Bad Gateway', 400: 'Bad Request'}[code])
                self.log(f'{label} · failed ({type(exc).__name__})')
        finally:
            if upstream:
                self.close(upstream)
            self.close(client)
            self.count(active=-1)
            slots.release()


class Dashboard:
    def __init__(self, root):
        self.root, self.proxy = root, Proxy()
        root.title('AETHER / Proxy control center')
        root.geometry('1120x740')
        root.minsize(800, 560)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TEntry', fieldbackground='#20324a', foreground=TEXT, insertcolor=TEXT, bordercolor=PANEL)
        style.configure('TButton', background='#203952', foreground=TEXT, padding=10, borderwidth=0)
        style.map('TButton', background=[('active', '#30617a')])
        side = tk.Frame(root, bg=PANEL, width=235, padx=20, pady=25)
        side.pack(side='left', fill='y'); side.pack_propagate(False)
        self.label(side, 'AETHER / 01', 20, CYAN).pack(anchor='w')
        self.label(side, 'NETWORK CONTROL', 10, MUTED).pack(anchor='w', pady=(0, 30))
        self.status = self.label(side, '● OFFLINE', 14, MUTED); self.status.pack(anchor='w', pady=12)
        self.host = tk.StringVar(value='127.0.0.1'); self.port = tk.StringVar(value='8080')
        for name, var in [('Bind address', self.host), ('TCP port', self.port)]:
            self.label(side, name, 10, MUTED).pack(anchor='w', pady=(12, 5))
            ttk.Entry(side, textvariable=var).pack(fill='x', ipady=5)
        ttk.Button(side, text='Start server', command=self.start).pack(fill='x', pady=(24, 8))
        ttk.Button(side, text='Stop server', command=self.proxy.stop).pack(fill='x')
        self.uptime = self.label(side, 'Uptime  00:00:00', 11, MUTED); self.uptime.pack(anchor='w', pady=25)
        self.label(side, '01  /  Overview\n\n02  /  Live traffic\n\n03  /  Activity stream', 11, MUTED, justify='left').pack(anchor='w')
        main = tk.Frame(root, bg=BG, padx=24, pady=20); main.pack(fill='both', expand=True)
        self.label(main, 'Proxy overview', 25, TEXT).pack(anchor='w')
        self.label(main, 'REAL-TIME TELEMETRY  /  HTTP + HTTPS', 10, MUTED).pack(anchor='w', pady=(2, 16))
        cards = tk.Frame(main, bg=BG); cards.pack(fill='x')
        self.values = {}
        for i, (key, name) in enumerate([('total','REQUESTS'),('http','HTTP'),('https','HTTPS'),('active','ACTIVE'),('success','SUCCESS'),('failed','FAILED'),('bytes','DATA RELAYED')]):
            card = tk.Frame(cards, bg=PANEL, padx=12, pady=10); card.grid(row=i//4, column=i%4, sticky='nsew', padx=4, pady=4)
            cards.columnconfigure(i%4, weight=1)
            self.label(card, name, 9, MUTED).pack(anchor='w')
            self.values[key] = self.label(card, '0', 20, CYAN); self.values[key].pack(anchor='w')
        self.label(main, 'Live throughput  /  bytes per second', 12, TEXT).pack(anchor='w', pady=(15, 5))
        self.canvas = tk.Canvas(main, bg=PANEL, height=125, highlightthickness=0); self.canvas.pack(fill='x')
        bar = tk.Frame(main, bg=BG); bar.pack(fill='x', pady=(12, 5))
        self.label(bar, 'Activity stream', 13, TEXT).pack(side='left')
        ttk.Button(bar, text='Clear logs', command=self.clear).pack(side='right')
        self.logs = tk.Text(main, bg=PANEL, fg=TEXT, font=('Consolas', 10), relief='flat', height=8, state='disabled', wrap='word', padx=12, pady=8); self.logs.pack(fill='both', expand=True)
        self.samples = [0]*60; self.last_bytes = 0; self.last_time = time.monotonic()
        root.protocol('WM_DELETE_WINDOW', self.quit)
        self.tick()

    def label(self, parent, text, size, color, **kw):
        return tk.Label(parent, text=text, font=('Segoe UI', size), fg=color, bg=parent['bg'], **kw)

    def start(self):
        try:
            self.proxy.start(self.host.get(), int(self.port.get()))
        except (ValueError, OSError) as exc:
            self.proxy.log('Start failed: ' + str(exc))

    def clear(self):
        self.logs.configure(state='normal'); self.logs.delete('1.0','end'); self.logs.configure(state='disabled')

    def tick(self):
        p = self.proxy; s = p.snapshot(); now = time.monotonic()
        for k, v in s.items():
            self.values[k].configure(text=f'{v/1024:,.1f} KB' if k == 'bytes' else f'{v:,}')
        self.status.configure(text='● ONLINE' if p.running else '● OFFLINE', fg=CYAN if p.running else MUTED)
        seconds = int(now-p.started) if p.running else 0
        self.uptime.configure(text=f'Uptime  {seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}')
        self.samples = self.samples[1:] + [(s['bytes']-self.last_bytes)/max(now-self.last_time, .01)]
        self.last_bytes, self.last_time = s['bytes'], now
        c = self.canvas; c.delete('all'); w, h = max(c.winfo_width(), 2), max(c.winfo_height(), 2); peak = max(1, max(self.samples))
        for j in range(1, 4):
            y = h*j/4; c.create_line(0,y,w,y,fill='#253952')
        points = [z for i,v in enumerate(self.samples) for z in (i*(w-16)/59+8, h-10-v*(h-28)/peak)]
        c.create_line(*points, fill=CYAN, width=2); c.create_text(12, 8, anchor='nw', text=f'{self.samples[-1]:,.0f} B/s  |  peak {peak:,.0f}', fill=MUTED, font=('Segoe UI',9))
        self.logs.configure(state='normal')
        for _ in range(200):
            try:
                stamp, msg = p.events.get_nowait()
            except queue.Empty:
                break
            self.logs.insert('end', f'{stamp}   {msg}\n')
        if int(self.logs.index('end-1c').split('.')[0]) > 1000:
            self.logs.delete('1.0','200.0')
        self.logs.see('end'); self.logs.configure(state='disabled')
        self.root.after(1000, self.tick)

    def quit(self):
        self.proxy.stop(); self.root.destroy()


if __name__ == '__main__':
    window = tk.Tk(); Dashboard(window); window.mainloop()
