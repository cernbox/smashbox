""" Results per test ID of the test catalogue (testplan/catalogue.toml), and server-side helpers for the
catalogue tests.

A test reports the result of a catalogue ID with check() or server_bug(). Each worker appends its results to
<rundir>/catalogue/<worker>.jsonl. bin/smash-report reads these files and writes the results document.

Status of an ID:
 - "pass": the client did the expected thing
 - "fail": the client did not do the expected thing
 - "server_bug": the expected result failed because of a known server bug (the client did the correct thing)
"""

import datetime
import glob
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from typing import Any

import requests

import smashbox.utilities as su
from smashbox.script import config
from smashbox.utilities import reflection

PASS = 'pass'
FAIL = 'fail'
SERVER_BUG = 'server_bug'

_client_version: str | None = None


def _ids(ids: str | Iterable[str]) -> list[str]:
    return [ids] if isinstance(ids, str) else list(ids)


def client_version() -> str:
    """ The version string that the sync command prints, cached for this worker. """
    global _client_version
    if _client_version is None:
        try:
            out = subprocess.run(config.oc_sync_cmd + ['--version'], capture_output=True, text=True, timeout=120)
            lines = [line for line in (out.stdout + out.stderr).splitlines() if line.strip()]
            _client_version = lines[0].strip() if lines else ''
        except Exception as x:
            _client_version = 'unknown (%s)' % x
    return _client_version


def record(ids: str | Iterable[str], status: str, message: str = '') -> None:
    """ Append the result of one or more catalogue IDs to the results file of this worker. """
    assert status in (PASS, FAIL, SERVER_BUG)
    d = os.path.join(config.rundir, 'catalogue')
    os.makedirs(d, exist_ok=True)
    worker = reflection.getProcessName()
    test = os.path.splitext(os.path.basename(reflection.getTestcaseFilename()))[0]
    with open(os.path.join(d, '%s.jsonl' % worker), 'a', encoding='utf-8') as f:
        for tid in _ids(ids):
            f.write(json.dumps({
                'id': tid,
                'status': status,
                'message': message,
                'test': test,
                'worker': worker,
                'runid': config.runid,
                'client': os.environ.get('SMASHBOX_CLIENT', ''),
                'client_version': client_version(),
                'platform': platform.system(),
                'server': config.oc_server,
                'time': datetime.datetime.now().isoformat(timespec='seconds'),
            }) + '\n')
    log = su.logger.info if status == PASS else su.logger.error
    log('catalogue %s: %s %s', ','.join(_ids(ids)), status, message)


def check(ids: str | Iterable[str], ok: object, message: str = '') -> bool:
    """ Record "pass" if ok is true, else "fail". A failure also fails the smashbox test. """
    if ok:
        record(ids, PASS, '')
        return True
    record(ids, FAIL, message)
    su.reported_errors.append('%s: %s' % (','.join(_ids(ids)), message))
    return False


def server_bug(ids: str | Iterable[str], message: str) -> None:
    """ Record that a known server bug blocks the expected result. The smashbox test does not fail. """
    record(ids, SERVER_BUG, message)


# ###### SYNC AS ANOTHER USER ######

def run_sync_url(local_folder: str, url: str, n: int | None = None, timeout_min: float = 5) -> None:
    """ Like run_ocsync(), but for any remote URL (for example a received share of user B). """
    if n is None:
        n = config.oc_sync_repeat
    step = reflection.getCurrentStep()
    if platform.system() != 'Windows':
        local_folder += os.sep
    for i in range(n):
        cmd = config.oc_sync_cmd + [local_folder, url]
        logname = '%s-sync-url.step%02d.%d.%s.log' % (reflection.getProcessName(), step, i, time.strftime('%H%M%S'))
        with open(os.path.join(config.rundir, logname), 'wb') as logf:
            su.logger.info('sync cmd is: %s', repr(cmd[:-1] + [hide_password(url)]))
            p = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT)
            try:
                p.wait(timeout=timeout_min * 60)
            except subprocess.TimeoutExpired:
                su.logger.error('sync timed out after %s minutes', timeout_min)
                p.terminate()
                p.wait()
        if p.returncode != 0:
            su.logger.warning('non-zero exit code %s from the sync', p.returncode)
        time.sleep(2 + i)


def hide_password(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    if u.password is None:
        return url
    return url.replace(':' + urllib.parse.quote(u.password, safe='') + '@', ':***@')


# ###### SERVER SIDE ######

DAV_NS = {'d': 'DAV:', 'oc': 'http://owncloud.org/ns'}


class Server:
    """ WebDAV, OCS and Graph requests as one user, for the server side of a test ("the web UI").

    Paths are relative to the smashbox folder of the account (config.oc_server_folder), like for run_ocsync().
    """

    def __init__(self, user: str | None = None, password: str | None = None) -> None:
        self.user = user or config.oc_account_name
        self.password = password or config.oc_account_password
        scheme = 'https' if config.oc_ssl_enabled else 'http'
        self.base = '%s://%s' % (scheme, config.oc_server.strip('/'))
        self.session = requests.Session()
        self.session.auth = (self.user, self.password)
        self.session.headers['User-Agent'] = config.get('pycurl_USERAGENT', 'smashbox')
        self._space_id: str | None = None

    # --- URLs

    def folder(self, path: str = '') -> str:
        """ Path below the home of the user, including the smashbox folder. """
        return '/'.join(p.strip('/') for p in [config.oc_server_folder, path] if p.strip('/'))

    def files_url(self, path: str = '', in_folder: bool = True) -> str:
        p = self.folder(path) if in_folder else path.strip('/')
        return '%s/remote.php/dav/files/%s/home/%s' % (self.base, urllib.parse.quote(self.user), urllib.parse.quote(p))

    def sync_url(self, path: str) -> str:
        """ A URL for the sync client, with the credentials of this user, for a path below
        /remote.php/dav/files/<user>/ (for example the EOS path of a received share). """
        return '%s://%s:%s@%s/remote.php/dav/files/%s/%s' % (
            self.base.split('://')[0], urllib.parse.quote(self.user, safe=''), urllib.parse.quote(self.password, safe=''),
            config.oc_server.strip('/'), urllib.parse.quote(self.user), urllib.parse.quote(path.strip('/')))

    def space_id(self) -> str:
        """ The id of the personal space of the user (Graph /me/drives). """
        if self._space_id is None:
            r = self.request('GET', self.base + '/graph/v1beta1/me/drives')
            if r.status_code != 200:
                raise RuntimeError('GET /graph/v1beta1/me/drives as %s: %s' % (self.user, r.status_code))
            for d in r.json().get('value', []):
                if d.get('driveType') == 'personal':
                    self._space_id = d['id']
                    break
            if self._space_id is None:
                raise RuntimeError('no personal space for %s' % self.user)
        return self._space_id

    def spaces_url(self, path: str = '') -> str:
        return '%s/remote.php/dav/spaces/%s/%s' % (self.base, urllib.parse.quote(self.space_id(), safe='='),
                                                   urllib.parse.quote(self.folder(path)))

    # --- requests

    def request(self, method: str, url: str, **kw: Any) -> requests.Response:
        r = self.session.request(method, url, timeout=kw.pop('timeout', 600), **kw)
        su.logger.info('%s %s -> %s (X-Request-Id %s)', method, url, r.status_code, r.headers.get('X-Request-Id', ''))
        return r

    def put(self, path: str, data: bytes | str) -> requests.Response:
        return self.request('PUT', self.files_url(path), data=data.encode() if isinstance(data, str) else data)

    def get(self, path: str) -> requests.Response:
        return self.request('GET', self.files_url(path))

    def mkcol(self, path: str) -> requests.Response:
        return self.request('MKCOL', self.files_url(path))

    def delete(self, path: str) -> requests.Response:
        return self.request('DELETE', self.files_url(path))

    def move_files(self, src: str, dst: str) -> requests.Response:
        """ MOVE on the files endpoint (the endpoint that the Nextcloud client uses). """
        return self.request('MOVE', self.files_url(src), headers={'Destination': self.files_url(dst), 'Overwrite': 'F'})

    def move_spaces(self, src: str, dst: str) -> requests.Response:
        """ MOVE on the spaces endpoint (the endpoint that the web UI uses). """
        return self.request('MOVE', self.spaces_url(src), headers={'Destination': self.spaces_url(dst), 'Overwrite': 'F'})

    def propfind(self, url: str, props: list[str], depth: str = '0') -> dict[str, dict[str, str]]:
        """ {href: {prop: value}} for the props with a 200 status. props are like 'd:getetag' or 'oc:fileid'. """
        body = '<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop>%s</d:prop></d:propfind>' % (
            ''.join('<%s/>' % p for p in props))
        r = self.request('PROPFIND', url, data=body, headers={'Depth': depth, 'Content-Type': 'application/xml'})
        out: dict[str, dict[str, str]] = {}
        if r.status_code != 207:
            return out
        for resp in ET.fromstring(r.content).findall('d:response', DAV_NS):
            href = urllib.parse.unquote(resp.findtext('d:href', '', DAV_NS))
            vals: dict[str, str] = {}
            for ps in resp.findall('d:propstat', DAV_NS):
                if ' 200 ' not in (ps.findtext('d:status', '', DAV_NS) + ' '):
                    continue
                for p in ps.find('d:prop', DAV_NS) or []:
                    prefix = 'oc' if p.tag.startswith('{http://owncloud.org/ns}') else 'd'
                    vals['%s:%s' % (prefix, p.tag.split('}')[1])] = (p.text or '').strip()
            out[href] = vals
        return out

    def props(self, path: str, props: list[str]) -> dict[str, str] | None:
        """ The props of one path, or None if it does not exist. """
        res = self.propfind(self.files_url(path), props)
        return next(iter(res.values()), None)

    def exists(self, path: str) -> bool:
        return self.props(path, ['d:getetag']) is not None

    def fileid(self, path: str) -> str | None:
        p = self.props(path, ['oc:fileid'])
        return p.get('oc:fileid') if p else None

    def listing(self, path: str = '') -> list[str]:
        """ Names in a folder (depth 1), without the folder itself. """
        res = self.propfind(self.files_url(path), ['d:resourcetype'], depth='1')
        me = urllib.parse.unquote(urllib.parse.urlsplit(self.files_url(path)).path).rstrip('/')
        return sorted(h.rstrip('/').rsplit('/', 1)[1] for h in res if h.rstrip('/') != me)

    # --- versions and trash bin

    def versions(self, path: str) -> list[str]:
        """ The URLs of the versions of a file, oldest first. """
        fid = self.fileid(path)
        if not fid:
            return []
        url = '%s/remote.php/dav/meta/%s/v' % (self.base, urllib.parse.quote(fid, safe='!='))
        hrefs = [h for h in self.propfind(url, ['d:getlastmodified'], depth='1') if '/v/' in h]
        return [self.base + urllib.parse.quote(h, safe='/!=$') for h in sorted(hrefs)]

    def restore_version(self, version_url: str, path: str) -> requests.Response:
        return self.request('COPY', version_url, headers={'Destination': self.files_url(path)})

    def trash_items(self) -> dict[str, str] | None:
        """ {original location: item URL} of the trash bin of the personal space, or None if the listing fails. """
        url = '%s/remote.php/dav/spaces/trash-bin/%s/' % (self.base, urllib.parse.quote(self.space_id(), safe='='))
        body = '<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop><oc:trashbin-original-location/></d:prop></d:propfind>'
        r = self.request('PROPFIND', url, data=body, headers={'Depth': '1', 'Content-Type': 'application/xml'})
        if r.status_code != 207:
            return None
        out = {}
        for resp in ET.fromstring(r.content).findall('d:response', DAV_NS):
            loc = resp.findtext('.//oc:trashbin-original-location', '', DAV_NS)
            if loc:
                out[loc.strip('/')] = self.base + resp.findtext('d:href', '', DAV_NS)
        return out

    def restore_trash(self, path: str) -> requests.Response | None:
        """ Restore a file of the smashbox folder from the trash bin, on the spaces endpoint. None if not found. """
        items = self.trash_items()
        key = self.folder(path)
        if not items or key not in items:
            return None
        return self.request('MOVE', items[key], headers={'Destination': self.spaces_url(path), 'Overwrite': 'F'})

    # --- shares (OCS)

    def ocs(self, method: str, path: str = '', **kw: Any) -> dict[str, Any]:
        url = '%s/ocs/v1.php/apps/files_sharing/api/v1/shares%s' % (self.base, path)
        params = dict(kw.pop('params', {}), format='json')
        r = self.request(method, url, params=params, headers={'OCS-APIRequest': 'true'}, **kw)
        return r.json().get('ocs', {})

    def share(self, path: str, with_user: str, permissions: int) -> dict[str, Any]:
        """ Share a path of the smashbox folder with a user. Returns the share data (id, path, ...). """
        res = self.ocs('POST', data={'path': '/home/' + self.folder(path), 'shareType': 0, 'shareWith': with_user,
                                     'permissions': permissions})
        data = res.get('data')
        if isinstance(data, list):
            data = data[0] if data else {}
        if res.get('meta', {}).get('statuscode') != 100 or not data:
            raise RuntimeError('share of %s failed: %s' % (path, res.get('meta')))
        return data

    def set_share_permissions(self, share_id: str, permissions: int) -> dict[str, Any]:
        return self.ocs('PUT', '/%s' % share_id, data={'permissions': permissions})

    def unshare(self, share_id: str) -> dict[str, Any]:
        return self.ocs('DELETE', '/%s' % share_id)


def user_b() -> Server | None:
    """ The second account (user B), from config.oc_account_b_name and config.oc_account_b_password. """
    name = config.get('oc_account_b_name', None)
    password = config.get('oc_account_b_password', None)
    if not name or not password:
        return None
    return Server(name, password)


# ###### LOCAL HELPERS ######

def write(path: str, content: str | bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(content.encode() if isinstance(content, str) else content)


def read(path: str) -> bytes | None:
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return None


def conflict_files(d: str, name: str) -> list[str]:
    """ Conflict copies of a file in folder d, for both clients:
    NC: "f (conflicted copy 2026-12-15 165543).txt", CS: "f.conflict-20261216-093954.txt". """
    stem = os.path.splitext(name)[0]
    try:
        names = os.listdir(d)
    except OSError:
        return []
    return sorted(n for n in names if n != name and n.startswith(stem) and 'conflict' in n.lower())


def snapshot(d: str) -> dict[str, tuple[int, float]]:
    """ {relative path: (inode, mtime)} of all files below d, without the sync state files. """
    out = {}
    for root, dirs, files in os.walk(d):
        for n in files:
            if n.startswith(('.sync', '._sync', '.csync', '.owncloudsync', '.nextcloudsync')):
                continue
            st = os.stat(os.path.join(root, n))
            out[os.path.relpath(os.path.join(root, n), d)] = (st.st_ino, st.st_mtime)
    return out


def files_move_broken(srv: Server) -> bool:
    """ Probe the known server bug: MOVE on the files endpoint returns 409. """
    srv.put('.move-probe', 'probe')
    r = srv.move_files('.move-probe', '.move-probe-moved')
    srv.delete('.move-probe')
    srv.delete('.move-probe-moved')
    broken = r.status_code == 409
    if broken:
        su.logger.warning('known server bug: MOVE on the files endpoint returns 409')
    return broken


HTTP_500 = re.compile(r'\b500 Internal Server Error\b|\bHTTP[/0-9.]*\s+500\b|\bstatus(?: code)?[ :=]+500\b|"500"', re.I)


def http_500_in_logs(workers: Iterable[str] | None = None) -> list[str]:
    """ The lines of the sync logs of this run (of the given workers, default all) that show an HTTP 500. """
    hits = []
    for fn in sorted(glob.glob(os.path.join(config.rundir, '*.log'))):
        name = os.path.basename(fn)
        if workers is not None and not any(name.startswith(w + '-') for w in workers):
            continue
        with open(fn, encoding='utf-8', errors='replace') as f:
            hits += ['%s: %s' % (name, line.strip()[:200]) for line in f if HTTP_500.search(line)]
    return hits


# ###### SYNC IN THE BACKGROUND, DAEMON MODE ######

def sync_url_of(remote_folder: str = '') -> str:
    return su.oc_webdav_url('http', remote_folder)


def start_sync(local_folder: str, url: str | None = None) -> subprocess.Popen:
    """ Start one sync and return at once (for changes during a sync). Default: the smashbox folder of the
    account. Stop it with stop_sync() or wait with wait_sync(). """
    url = url or sync_url_of()
    if platform.system() != 'Windows':
        local_folder += os.sep
    logname = '%s-sync-bg.step%02d.%s.log' % (reflection.getProcessName(), reflection.getCurrentStep(), time.strftime('%H%M%S'))
    logf = open(os.path.join(config.rundir, logname), 'wb')
    su.logger.info('background sync: %s', hide_password(url))
    p = subprocess.Popen(config.oc_sync_cmd + [local_folder, url], stdout=logf, stderr=subprocess.STDOUT)
    logf.close()
    return p


def wait_sync(p: subprocess.Popen, timeout_s: float = 600) -> int | None:
    """ The exit code of the sync, or None if it did not end in time (then it is stopped). """
    try:
        return p.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        stop_sync(p)
        return None


def stop_sync(p: subprocess.Popen) -> None:
    """ Stop a sync in the middle. On Windows, the job object of the wrapper stops the client too. """
    p.terminate()
    try:
        p.wait(timeout=60)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


def client() -> str:
    return os.environ.get('SMASHBOX_CLIENT', '')


def cs_daemon_module():
    """ The module of clients/smash-cernbox-sync.py, for its Daemon class. """
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    path = os.path.join(root, 'clients', 'smash-cernbox-sync.py')
    sys.path.insert(0, os.path.dirname(path))  # for winjob
    spec = importlib.util.spec_from_file_location('smash_cernbox_sync', path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_random_file(fn: str, mb: int) -> None:
    os.makedirs(os.path.dirname(fn), exist_ok=True)
    with open(fn, 'wb') as f:
        for _ in range(mb):
            f.write(os.urandom(1024 * 1024))
