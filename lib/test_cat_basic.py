__doc__ = """ Catalogue 2.1 to 2.5 and 2.8: upload, download, change, delete, empty files and folders, no transfer
without changes. One client. The server side ("the web UI") uses WebDAV requests.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time

TREE = os.path.join('t1', 't2', 't3', 'f.txt')


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()

    step(1, 'create local and remote content, sync')
    d = make_workdir()
    cat.write(os.path.join(d, 'a.txt'), 'a1')
    mkdir(os.path.join(d, 'dirA'))
    cat.write(os.path.join(d, TREE), 'tree')
    cat.write(os.path.join(d, 'zero.bin'), b'')
    mkdir(os.path.join(d, 'emptydir'))
    cat.write(os.path.join(d, 'del_local.txt'), 'del_local')
    srv.put('s.txt', 's1')
    srv.mkcol('sdir')
    srv.mkcol('stree')
    srv.mkcol('stree/x')
    srv.mkcol('stree/x/y')
    srv.put('stree/x/y/g.txt', 'g')
    srv.put('del_remote.txt', 'del_remote')
    run_ocsync(d)

    up = {'a.txt': b'a1', 't1/t2/t3/f.txt': b'tree'}
    bad = [p for p, c in up.items() if srv.get(p).content != c]
    bad += [p for p in ['dirA', 't1/t2'] if not srv.exists(p)]
    cat.check('2.1', not bad, 'not on the server: %s' % ', '.join(bad))

    bad = [p for p, c in {'s.txt': b's1', os.path.join('stree', 'x', 'y', 'g.txt'): b'g'}.items()
           if cat.read(os.path.join(d, p)) != c]
    bad += [p for p in ['sdir', os.path.join('stree', 'x')] if not os.path.isdir(os.path.join(d, p))]
    cat.check('2.2', not bad, 'not downloaded: %s' % ', '.join(bad))

    z = srv.props('zero.bin', ['d:getcontentlength'])
    e = srv.props('emptydir', ['d:resourcetype'])
    cat.check('2.5', z is not None and z.get('d:getcontentlength', '0') == '0' and e is not None,
              'on the server: zero.bin %s, emptydir %s' % (z, e))
    # 2.4 needs both files on both sides first
    synced24 = srv.exists('del_local.txt') and os.path.exists(os.path.join(d, 'del_remote.txt'))

    step(2, 'change a file locally and a different file on the server')
    time.sleep(1.1)
    cat.write(os.path.join(d, 'a.txt'), 'a2')
    srv.put('s.txt', 's2')
    run_ocsync(d)
    up_ok = srv.get('a.txt').content == b'a2'
    down_ok = cat.read(os.path.join(d, 's.txt')) == b's2'
    cat.check('2.3', up_ok and down_ok, 'local change uploaded: %s, remote change downloaded: %s' % (up_ok, down_ok))

    step(3, 'delete a file locally and a different file on the server')
    remove_file(os.path.join(d, 'del_local.txt'))
    srv.delete('del_remote.txt')
    run_ocsync(d)
    gone_remote = not srv.exists('del_local.txt')
    gone_local = not os.path.exists(os.path.join(d, 'del_remote.txt'))
    cat.check('2.4', synced24 and gone_remote and gone_local, 'first sync of the files: %s, local delete on the server: %s, remote delete locally: %s' % (
        synced24, gone_remote, gone_local))
    if synced24:
        trash = srv.trash_items()
        if trash is None:
            cat.server_bug('2.4', 'the trashbin listing fails, so the trashbin part is not checked')
        else:
            cat.check('2.4', srv.folder('del_local.txt') in trash, 'del_local.txt is not in the trashbin')

    step(4, 'sync again with no changes')
    before = cat.snapshot(d)
    etags = {p: (srv.props(p, ['d:getetag']) or {}).get('d:getetag') for p in ['a.txt', 's.txt', 'zero.bin', 't1/t2/t3/f.txt']}
    run_ocsync(d)
    after = cat.snapshot(d)
    etags2 = {p: (srv.props(p, ['d:getetag']) or {}).get('d:getetag') for p in etags}
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    changed += sorted('server:%s' % p for p in etags if etags[p] != etags2[p])
    missing = sorted(p for p in etags if etags[p] is None)
    cat.check('2.8', not changed and not missing, 'transferred again: %s. Not on the server: %s' % (', '.join(changed), ', '.join(missing)))
