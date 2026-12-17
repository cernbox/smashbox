__doc__ = """ Catalogue 5.2, 5.3, 5.5 and 5.7: delete and change conflicts. One client. The server side uses WebDAV
requests.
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
    for n in ['c52.txt', 'c53.txt', 'c57.txt']:
        cat.write(os.path.join(d, n), 'v1')
    cat.write(os.path.join(d, 'dir55', 'x.txt'), 'x')
    run_ocsync(d)

    step(2, 'make the conflicting changes and sync')
    time.sleep(1.1)
    srv.delete('c52.txt')
    cat.write(os.path.join(d, 'c52.txt'), 'local')
    remove_file(os.path.join(d, 'c53.txt'))
    srv.put('c53.txt', 'remote')
    srv.delete('dir55')
    cat.write(os.path.join(d, 'dir55', 'new.txt'), 'new')
    cat.write(os.path.join(d, 'c57.txt'), 'local')
    srv.put('c57.txt', 'remote')
    run_ocsync(d)

    got = srv.get('c52.txt')
    cat.check('5.2', got.status_code == 200 and got.content == b'local', 'on the server: %s %r' % (got.status_code, got.content[:20]))

    got53 = cat.read(os.path.join(d, 'c53.txt'))
    cat.check('5.3', got53 == b'remote', 'local content: %r' % got53)

    got = srv.get('dir55/new.txt')
    cat.check('5.5', got.status_code == 200 and got.content == b'new', 'dir55/new.txt on the server: %s' % got.status_code)

    local = cat.conflict_files(d, 'c57.txt')
    remote = [n for n in srv.listing() if n != 'c57.txt' and n.startswith('c57') and 'conflict' in n.lower()]
    cat.check('5.7', local and remote, 'conflict files: local %s, on the server %s' % (local, remote))
