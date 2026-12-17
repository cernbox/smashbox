__doc__ = """ Catalogue 10.1 and 10.2: restore from the trashbin and restore of a version on the server. One
client. If the server cannot list the trashbin, restore an item or create a version, the test reports a server bug.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()

    step(1, 'create content and sync')
    d = make_workdir()
    cat.write(os.path.join(d, 't.txt'), 'trash')
    cat.write(os.path.join(d, 'v.txt'), 'v1')
    run_ocsync(d)
    synced = srv.exists('t.txt') and srv.exists('v.txt')

    step(2, 'delete and overwrite locally, sync')
    remove_file(os.path.join(d, 't.txt'))
    time.sleep(1.1)
    cat.write(os.path.join(d, 'v.txt'), 'v2')
    run_ocsync(d)

    step(3, 'restore on the server, sync')
    blocked = {}
    r = srv.restore_trash('t.txt') if synced else None
    if not synced:
        cat.check(['10.1', '10.2'], False, 'the first sync failed: t.txt or v.txt is not on the server')
        return
    if r is None:
        blocked['10.1'] = 'the trashbin listing fails or t.txt is not in the trashbin'
    elif r.status_code not in (201, 204):
        blocked['10.1'] = 'the trashbin restore returns %s' % r.status_code
    versions = srv.versions('v.txt')
    if not versions:
        blocked['10.2'] = 'the server has no version of v.txt'
    else:
        r = srv.restore_version(versions[0], 'v.txt')
        if r.status_code not in (201, 204):
            blocked['10.2'] = 'the version restore returns %s' % r.status_code
    run_ocsync(d)

    if '10.1' in blocked:
        cat.server_bug('10.1', blocked['10.1'])
    else:
        got = cat.read(os.path.join(d, 't.txt'))
        cat.check('10.1', got == b'trash', 'local t.txt after the restore: %r' % got)

    if '10.2' in blocked:
        cat.server_bug('10.2', blocked['10.2'])
    else:
        got = cat.read(os.path.join(d, 'v.txt'))
        conflicts = cat.conflict_files(d, 'v.txt')
        cat.check('10.2', got == b'v1' and not conflicts, 'local v.txt %r, conflict files %s' % (got, conflicts))
