__doc__ = """ Catalogue 3.1 to 3.5: renames and moves. One client. The server side uses WebDAV requests.

A rename must keep the fileid (the client sends MOVE, not DELETE and PUT). If MOVE on the files endpoint
returns 409 (known server bug), a failed check reports a server bug.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time

N32 = int(config.get('cat_move_n32', 1000))


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()
    b = cat.user_b()
    move_broken = cat.files_move_broken(srv)

    def result(ids: str, ok: bool, msg: str) -> None:
        if not_synced:
            cat.check(ids, False, 'the first sync failed: %s not on the server' % ', '.join(not_synced))
        elif not ok and move_broken:
            cat.server_bug(ids, 'MOVE on the files endpoint returns 409. %s' % msg)
        else:
            cat.check(ids, ok, msg)

    step(1, 'create content and sync')
    d = make_workdir()
    cat.write(os.path.join(d, 'f31.txt'), 'v1')
    for i in range(N32):
        cat.write(os.path.join(d, 'dir32', 'f%04d.txt' % i), str(i))
    cat.write(os.path.join(d, 'f33.txt'), 'f33')
    cat.write(os.path.join(d, 'dir33', 'x.txt'), 'x')
    mkdir(os.path.join(d, 'target33'))
    cat.write(os.path.join(d, 'Foo.txt'), 'foo')
    cat.write(os.path.join(d, 'f35.txt'), 'f35')
    run_ocsync(d)
    for v in ['v2', 'v3']:
        time.sleep(1.1)
        cat.write(os.path.join(d, 'f31.txt'), v)
        run_ocsync(d, n=1)

    ids = {p: srv.fileid(p) for p in ['f31.txt', 'dir32', 'dir32/f0000.txt', 'f33.txt', 'dir33']}
    not_synced = sorted(p for p, i in ids.items() if not i)
    if not_synced:
        logger.error('not on the server after the first sync: %s', not_synced)
    nversions = len(srv.versions('f31.txt'))
    share = None
    if b:
        share = srv.share('f31.txt', b.user, 1)

    step(2, 'rename and move locally, rename on the server')
    os.rename(os.path.join(d, 'f31.txt'), os.path.join(d, 'f31-renamed.txt'))
    os.rename(os.path.join(d, 'dir32'), os.path.join(d, 'dir32-renamed'))
    os.rename(os.path.join(d, 'f33.txt'), os.path.join(d, 'target33', 'f33.txt'))
    os.rename(os.path.join(d, 'dir33'), os.path.join(d, 'target33', 'dir33'))
    os.rename(os.path.join(d, 'Foo.txt'), os.path.join(d, 'foo.txt'))
    ino35 = os.stat(os.path.join(d, 'f35.txt')).st_ino
    r = srv.move_spaces('f35.txt', 'f35-web.txt')
    error_check(r.status_code in (201, 204), 'MOVE on the spaces endpoint: %s' % r.status_code)
    run_ocsync(d)

    # 3.1
    fid = srv.fileid('f31-renamed.txt')
    msgs = []
    if fid != ids['f31.txt']:
        msgs.append('fileid %s, before %s' % (fid, ids['f31.txt']))
    if srv.exists('f31.txt'):
        msgs.append('f31.txt is still on the server')
    nv = len(srv.versions('f31-renamed.txt'))
    if nv < nversions:
        msgs.append('%d versions, before %d' % (nv, nversions))
    if share:
        shares = srv.ocs('GET', params={'path': '/home/' + srv.folder('f31-renamed.txt')}).get('data') or []
        if not any(str(s.get('id')) == str(share['id']) for s in shares):
            msgs.append('the share is gone')
        srv.unshare(share['id'])
    else:
        msgs.append('no user B configured: the share part is not checked')
    result('3.1', not [m for m in msgs if not m.startswith('no user B')], '. '.join(msgs))

    # 3.2
    msgs = []
    for old, new in [('dir32', 'dir32-renamed'), ('dir32/f0000.txt', 'dir32-renamed/f0000.txt')]:
        if srv.fileid(new) != ids[old]:
            msgs.append('%s: fileid %s, before %s' % (new, srv.fileid(new), ids[old]))
    n = len(srv.listing('dir32-renamed'))
    if n != N32:
        msgs.append('%d of %d files in dir32-renamed' % (n, N32))
    if srv.exists('dir32'):
        msgs.append('dir32 is still on the server')
    result('3.2', not msgs, '. '.join(msgs))

    # 3.3
    msgs = []
    for old, new in [('f33.txt', 'target33/f33.txt'), ('dir33', 'target33/dir33')]:
        if srv.exists(old):
            msgs.append('%s is still on the server' % old)
        if srv.fileid(new) != ids[old]:
            msgs.append('%s: fileid %s, before %s' % (new, srv.fileid(new), ids[old]))
    result('3.3', not msgs, '. '.join(msgs))

    # 3.4
    names = srv.listing()
    result('3.4', 'foo.txt' in names and 'Foo.txt' not in names, 'on the server: %s' % ', '.join(n for n in names if n.lower() == 'foo.txt'))

    # 3.5
    new = os.path.join(d, 'f35-web.txt')
    msgs = []
    if os.path.exists(os.path.join(d, 'f35.txt')):
        msgs.append('f35.txt is still local')
    if not os.path.exists(new):
        msgs.append('f35-web.txt is not local')
    elif os.stat(new).st_ino != ino35:
        msgs.append('f35-web.txt was downloaded again (new inode)')
    cat.check('3.5', not msgs, '. '.join(msgs))
