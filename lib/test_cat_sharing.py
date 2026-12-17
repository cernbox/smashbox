__doc__ = """ Catalogue 8.1 and 8.2: shares between user A (the smashbox account) and user B
(config oc_account_b_name and oc_account_b_password). Without user B, the test reports nothing.

User B syncs the received share at its EOS path (/remote.php/dav/files/B/eos/...), because B does not see the
parent folders of the share.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time

RW = 15  # read, update, create, delete
RO = 1


@add_worker
def owner(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    shared = reflection.getSharedObject()
    srv = cat.Server()
    b = cat.user_b()
    if not b:
        logger.warning('no user B (oc_account_b_name): the sharing tests do not run')
        shared['skip'] = True
        return
    shared['skip'] = False

    step(1, 'create the folders, sync and share them with B')
    d = make_workdir()
    cat.write(os.path.join(d, 'share81', 'a.txt'), 'a1')
    for n in ['r1.txt', 'r2.txt']:
        cat.write(os.path.join(d, 'share82', n), n)
    run_ocsync(d)
    s81 = srv.share('share81', b.user, RW)
    s82 = srv.share('share82', b.user, RO)
    shared['path81'] = s81['path']
    shared['path82'] = s82['path']

    step(3, 'sync the change of B, then change the file')
    run_ocsync(d, n=1)
    got = cat.read(os.path.join(d, 'share81', 'a.txt'))
    cat.check('8.1', got == b'b1', 'A has %r after one sync, expected the change of B' % got)
    time.sleep(1.1)
    cat.write(os.path.join(d, 'share81', 'a.txt'), 'a2')
    run_ocsync(d, n=1)

    step(5, 'check the read-only share on the server')
    msgs = []
    if srv.get('share82/r1.txt').content != b'r1.txt':
        msgs.append('r1.txt was changed')
    if not srv.exists('share82/r2.txt'):
        msgs.append('r2.txt was deleted')
    if srv.exists('share82/r3.txt'):
        msgs.append('r3.txt was added')
    cat.check('8.2', not msgs, '. '.join(msgs))
    srv.unshare(s81['id'])
    srv.unshare(s82['id'])


@add_worker
def userb(step: Step) -> None:
    shared = reflection.getSharedObject()
    b = cat.user_b()

    step(2, 'sync the shares and change a file')
    if shared['skip']:
        return
    d81 = make_workdir('userb-share81')
    d82 = make_workdir('userb-share82')
    url81 = b.sync_url(shared['path81'])
    url82 = b.sync_url(shared['path82'])
    cat.run_sync_url(d81, url81)
    cat.run_sync_url(d82, url82)
    error_check(cat.read(os.path.join(d81, 'a.txt')) == b'a1', 'B did not get share81/a.txt')
    time.sleep(1.1)
    cat.write(os.path.join(d81, 'a.txt'), 'b1')
    cat.run_sync_url(d81, url81, n=1)

    step(4, 'sync the change of A, change the read-only share')
    cat.run_sync_url(d81, url81, n=1)
    got = cat.read(os.path.join(d81, 'a.txt'))
    cat.check('8.1', got == b'a2', 'B has %r after one sync, expected the change of A' % got)
    time.sleep(1.1)
    # the client can make the files of a read-only share read-only locally: then B cannot change them
    for what, change in [('change r1.txt', lambda: cat.write(os.path.join(d82, 'r1.txt'), 'changed by B')),
                         ('delete r2.txt', lambda: os.remove(os.path.join(d82, 'r2.txt'))),
                         ('add r3.txt', lambda: cat.write(os.path.join(d82, 'r3.txt'), 'added by B'))]:
        try:
            change()
        except OSError as x:
            logger.info('B cannot %s locally: %s', what, x)
    cat.run_sync_url(d82, url82)
