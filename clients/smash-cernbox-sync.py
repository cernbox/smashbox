#!/usr/bin/python3
"""smashbox oc_sync_cmd for cernbox-sync.

  smash-cernbox-sync LOCAL_DIR https://USER:PASSWORD@HOST/PATH
      Sync LOCAL_DIR with the remote folder one time. Exit 0 if the sync completes.
  smash-cernbox-sync --version
      Print the version of the installed cernbox-sync.
  smash-cernbox-sync --account
      Print the user name and the password of the account that is logged in
      to the cernbox-syncd of this session.

smashbox expects a command that syncs one time and then stops. cernbox-syncd
is a long-running daemon with one account, so every sync starts a private
daemon with its own config DB and socket. The sync state (.sync.db) stays in
LOCAL_DIR, so the next sync of the same folder is incremental.

On Windows, the private daemon gets its own APPDATA and LOCALAPPDATA. A job
object stops the daemon when this script stops, also when smashbox kills it.
Python on Windows has no AF_UNIX sockets, so the socket calls go through ctypes.
"""

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse

WINDOWS = sys.platform == 'win32'

# Linux: built from source by puppet (hg_box::smashbox::desktop). Windows: the CERNBox Sync installer.
SYNCD = os.environ.get('CERNBOX_SYNCD', r'C:\Program Files\CERNBox Sync\cernbox-syncd.exe' if WINDOWS
                       else '/usr/local/bin/cernbox-syncd')
SOURCE = '/opt/cernbox-sync'
REV = '/var/lib/cernbox-sync.rev'
FOLDER = 'smashbox'


class WinUnixSocket:
    """ A client AF_UNIX stream socket on Windows, with winsock through ctypes. """

    def __init__(self, sock_path):
        import ctypes
        ws = ctypes.WinDLL('ws2_32', use_last_error=True)
        ws.socket.restype = ctypes.c_size_t
        ws.socket.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
        for f in (ws.connect, ws.send, ws.recv):
            f.argtypes = [ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int] + ([ctypes.c_int] if f is not ws.connect else [])
        ws.closesocket.argtypes = [ctypes.c_size_t]
        self.ws, self.ctypes = ws, ctypes
        ws.WSAStartup(0x0202, ctypes.create_string_buffer(1024))
        self.s = ws.socket(1, 1, 0)  # AF_UNIX, SOCK_STREAM
        if self.s == ctypes.c_size_t(-1).value:
            raise OSError('socket: winsock error %d' % ctypes.get_last_error())
        path = sock_path.encode('utf-8')
        if len(path) > 107:
            raise OSError('socket path too long: %s' % sock_path)
        addr = b'\x01\x00' + path + b'\x00' * (108 - len(path))  # sockaddr_un: family AF_UNIX, path
        if ws.connect(self.s, addr, len(addr)) != 0:
            err = ctypes.get_last_error()
            ws.closesocket(self.s)
            raise OSError('connect %s: winsock error %d' % (sock_path, err))
        self.buf = b''

    def sendall(self, data):
        while data:
            n = self.ws.send(self.s, data, len(data), 0)
            if n <= 0:
                raise OSError('send: winsock error %d' % self.ctypes.get_last_error())
            data = data[n:]

    def lines(self):
        buf = self.ctypes.create_string_buffer(65536)
        while True:
            while b'\n' in self.buf:
                line, self.buf = self.buf.split(b'\n', 1)
                yield line.decode('utf-8')
            n = self.ws.recv(self.s, buf, len(buf), 0)
            if n <= 0:
                return
            self.buf += buf.raw[:n]

    def close(self):
        self.ws.closesocket(self.s)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class UnixSocket(socket.socket):
    def lines(self):
        for line in self.makefile(encoding='utf-8'):
            yield line


def connect(sock_path):
    if WINDOWS:
        return WinUnixSocket(sock_path)
    conn = UnixSocket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.connect(sock_path)
    return conn


def request(sock_path, req):
    with connect(sock_path) as conn:
        conn.sendall((json.dumps(req) + '\n').encode())
        resp = json.loads(next(conn.lines(), '{}'))
    if not resp.get('ok'):
        raise RuntimeError('%s: %s' % (req['cmd'], resp.get('error')))
    return resp


def windows_version():
    import winreg
    for root in (r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
                 r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'):
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(key)[0]):
            try:
                sub = winreg.OpenKey(key, winreg.EnumKey(key, i))
                if winreg.QueryValueEx(sub, 'DisplayName')[0] == 'CERNBox Sync':
                    return winreg.QueryValueEx(sub, 'DisplayVersion')[0]
            except OSError:
                pass
    return '0.0.0'


def version():
    if WINDOWS:
        print('cernbox-sync %s (Windows installer)' % windows_version())
        return
    try:
        with open(SOURCE + '/version/version.go') as f:
            v = re.search(r'Version = "([^"]+)"', f.read()).group(1)
        with open(REV) as f:
            rev = f.read().strip()[:12]
    except (OSError, AttributeError):
        v, rev = '0.0.0', 'unknown'
    print('cernbox-sync %s (%s)' % (v, rev))


def session_socket():
    # same rules as ipc.SocketPath of cernbox-sync
    if WINDOWS:
        return os.path.join(os.environ['LOCALAPPDATA'], 'cernbox-sync', 'sync.sock')
    if os.environ.get('XDG_RUNTIME_DIR'):
        return os.path.join(os.environ['XDG_RUNTIME_DIR'], 'cernbox-sync.sock')
    cache = os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache')
    return os.path.join(cache, 'cernbox-sync', 'sync.sock')


def account():
    try:
        acc = request(session_socket(), {'cmd': 'get-account'})['account']
    except (OSError, RuntimeError) as e:
        sys.exit('cannot read the account from cernbox-syncd (run "systemctl --user start cernbox-syncd" '
                 'and "cernbox-sync login"): %s' % e)
    if not acc.get('username') or not acc.get('password'):
        sys.exit('no account is logged in to cernbox-syncd')
    print(acc['username'])
    print(acc['password'])


def wait_for_socket(sock_path, daemon):
    for _ in range(100):
        if daemon.poll() is not None:
            raise RuntimeError('cernbox-syncd exited with code %d' % daemon.returncode)
        # the daemon creates the socket when it listens
        if os.path.exists(sock_path):
            return
        time.sleep(0.1)
    raise RuntimeError('cernbox-syncd does not listen on %s' % sock_path)


def split_url(url):
    """ (user, password, URL without credentials) """
    u = urllib.parse.urlsplit(url)
    netloc = u.hostname + (':%d' % u.port if u.port else '')
    return (urllib.parse.unquote(u.username or ''), urllib.parse.unquote(u.password or ''),
            urllib.parse.urlunsplit((u.scheme, netloc, u.path, '', '')))


class Daemon:
    """ A private cernbox-syncd with its own config DB and socket. The smashbox tests use it directly for the
    tests that need a running daemon (catalogue 13.1, 13.4). """

    def __init__(self, interval='87600h'):
        self.tmp = tempfile.mkdtemp(prefix='smash-cernbox-sync-')
        self.sock_path = os.path.join(self.tmp, 'sync.sock')
        if WINDOWS:
            env = dict(os.environ, APPDATA=os.path.join(self.tmp, 'appdata'),
                       LOCALAPPDATA=os.path.join(self.tmp, 'localappdata'))
            os.makedirs(env['APPDATA'])
            os.makedirs(env['LOCALAPPDATA'])
        else:
            env = dict(os.environ, XDG_CONFIG_HOME=os.path.join(self.tmp, 'config'))
        log_level = os.environ.get('CERNBOX_SYNCD_LOG_LEVEL', 'info')
        self.proc = subprocess.Popen([SYNCD, '-socket', self.sock_path, '-interval', interval, '-log-level', log_level],
                                     env=env, stderr=subprocess.STDOUT)
        self.job = None
        if WINDOWS:
            import winjob
            self.job = winjob.kill_with_this_process(self.proc)  # the handle must stay open
        try:
            wait_for_socket(self.sock_path, self.proc)
            # subscribe first, so that no event is lost
            self.events = connect(self.sock_path)
            self.events.sendall(b'{"cmd": "subscribe"}\n')
            self.stream = self.events.lines()
            if not json.loads(next(self.stream, '{}')).get('ok'):
                raise RuntimeError('subscribe failed')
        except Exception:
            self.stop()
            raise

    def request(self, req):
        return request(self.sock_path, req)

    def set_settings(self, sync_interval='87600h', upload_bandwidth=0, download_bandwidth=0, transfer_streams=0,
                     metadata_streams=0):
        """ set-settings resets every field that the request leaves out, so always send all of them.
        Bandwidth in bytes/s, 0: no limit. Streams 0: the default. """
        self.request({'cmd': 'set-settings', 'settings': {
            'sync_interval': sync_interval, 'upload_bandwidth': upload_bandwidth,
            'download_bandwidth': download_bandwidth, 'transfer_streams': transfer_streams,
            'metadata_streams': metadata_streams}})

    def add(self, local_dir, url, settings=None):
        user, password, remote = split_url(url)
        self.request({'cmd': 'set-account', 'account': {'username': user, 'password': password}})
        folder = {'Name': FOLDER, 'LocalRoot': os.path.abspath(local_dir), 'RemoteBase': remote}
        if settings:
            folder['Settings'] = settings
        self.request({'cmd': 'add', 'folder': folder})

    def next_event(self):
        """ The next sync_completed or sync_failed event of the folder, or None if the stream ends. """
        for line in self.stream:
            event = json.loads(line)
            if event.get('folder') == FOLDER and event.get('type') in ('sync_completed', 'sync_failed'):
                return event
        return None

    def stop(self):
        try:
            self.request({'cmd': 'stop'})
            self.proc.wait(timeout=30)
        except Exception:
            self.proc.kill()
            self.proc.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)


def env_settings():
    """ Options of the smashbox tests, from the environment:
    SMASH_SYNC_HIDDEN=1, SMASH_UPLIMIT_KBPS, SMASH_DOWNLIMIT_KBPS, SMASH_TRANSFER_STREAMS. """
    folder = {'sync_hidden_files': True} if os.environ.get('SMASH_SYNC_HIDDEN') == '1' else None
    daemon = {'upload_bandwidth': int(os.environ.get('SMASH_UPLIMIT_KBPS') or 0) * 1000,
              'download_bandwidth': int(os.environ.get('SMASH_DOWNLIMIT_KBPS') or 0) * 1000,
              'transfer_streams': int(os.environ.get('SMASH_TRANSFER_STREAMS') or 0)}
    return folder, daemon


def sync(local_dir, url):
    folder_settings, daemon_settings = env_settings()
    d = Daemon()
    try:
        if any(daemon_settings.values()):
            d.set_settings(**daemon_settings)
        d.add(local_dir, url, folder_settings)
        d.request({'cmd': 'sync', 'name': FOLDER})
        event = d.next_event()
        if event is None:
            raise RuntimeError('cernbox-syncd closed the event stream')
        if event['type'] == 'sync_completed':
            print('sync completed: %s' % json.dumps(event.get('counts')), flush=True)
            return 0
        print('sync failed: %s' % event.get('error'), flush=True)
        return 1
    finally:
        d.stop()


def main():
    # smashbox sends SIGTERM on timeout: stop the daemon before exiting
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    args = sys.argv[1:]
    if args == ['--version']:
        version()
    elif args == ['--account']:
        account()
    elif len(args) == 2:
        try:
            sys.exit(sync(*args))
        except RuntimeError as e:
            sys.exit('smash-cernbox-sync: %s' % e)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
