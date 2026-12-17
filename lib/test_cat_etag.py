__doc__ = """ Catalogue 9.1 and 9.4: etag propagation. One client. The server side uses WebDAV requests.

9.4: X-OC-Mtime is ignored on the server, so the test uploads the same content again on the server. This gives a
new mtime and a new etag with the same content.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time

DEEP = '/'.join('l%02d' % i for i in range(10))


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()

    step(1, 'create content and sync')
    d = make_workdir()
    cat.write(os.path.join(d, *DEEP.split('/'), 'deep.txt'), 'v1')
    cat.write(os.path.join(d, 'same.txt'), 'same')
    run_ocsync(d)

    step(2, 'change the files on the server, sync one time')
    time.sleep(1.1)
    srv.put(DEEP + '/deep.txt', 'v2')
    srv.put('same.txt', 'same')
    run_ocsync(d, n=1)

    got = cat.read(os.path.join(d, *DEEP.split('/'), 'deep.txt'))
    cat.check('9.1', got == b'v2', 'local content after one sync: %r' % got)

    conflicts = cat.conflict_files(d, 'same.txt')
    got = cat.read(os.path.join(d, 'same.txt'))
    cat.check('9.4', not conflicts and got == b'same', 'conflict files: %s, local content %r' % (conflicts, got))
