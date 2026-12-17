__doc__ = """ Catalogue 8.3 and 8.4: user A changes a share to read-only (8.3) or revokes it (8.4) while user B syncs.

B makes the sync slow with an upload limit (SMASH_UPLIMIT_KBPS), so that the change comes during the transfer.
Needs user B (config oc_account_b_name and oc_account_b_password). Without user B, the test reports nothing.
config cat_sharing2_mb (default 8), cat_sharing2_kbps (default 256).
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time

RW = 15
RO = 1
MB = int(config.get('cat_sharing2_mb', 8))
KBPS = int(config.get('cat_sharing2_kbps', 256))


@add_worker
def owner(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    shared = reflection.getSharedObject()
    srv = cat.Server()
    b = cat.user_b()
    shared['skip'] = not b
    if not b:
        logger.warning('no user B (oc_account_b_name): the tests do not run')
        return

    step(1, 'create two folders, share them read-write with B')
    d = make_workdir()
    cat.write(os.path.join(d, 's83', 'a.txt'), 'a83')
    cat.write(os.path.join(d, 's84', 'a.txt'), 'a84')
    run_ocsync(d)
    s83 = srv.share('s83', b.user, RW)
    s84 = srv.share('s84', b.user, RW)
    shared['path83'] = s83['path']
    shared['path84'] = s84['path']

    step(3, 'during the sync of B: s83 to read-only, revoke s84')
    time.sleep(8)
    r = srv.set_share_permissions(s83['id'], RO)
    error_check(r.get('meta', {}).get('statuscode') == 100, 'change to read-only: %s' % r.get('meta'))
    srv.unshare(s84['id'])

    step(5, 'check the data of A')
    a83 = srv.get('s83/a.txt').content == b'a83'
    a84 = srv.get('s84/a.txt').content == b'a84'
    after83 = srv.exists('s83/after.txt')
    running, b83, rc84 = shared['b_result']
    msgs = []
    if not running:
        msgs.append('the syncs of B ended before the share change')
    if not a83:
        msgs.append('A lost s83/a.txt')
    if after83:
        msgs.append('B uploaded s83/after.txt after the change to read-only')
    if not b83:
        msgs.append('B lost local files in s83')
    cat.check('8.3', not msgs, '. '.join(msgs))
    msgs = []
    if not running:
        msgs.append('the syncs of B ended before the revoke')
    if not a84:
        msgs.append('A lost s84/a.txt')
    if rc84 == 0:
        msgs.append('the sync of B after the revoke ends with no error')
    cat.check('8.4', not msgs, '. '.join(msgs))
    srv.unshare(s83['id'])


@add_worker
def userb(step: Step) -> None:
    shared = reflection.getSharedObject()
    b = cat.user_b()

    step(2, 'sync the shares, start slow uploads')
    if shared['skip']:
        return
    d83 = make_workdir('userb-s83')
    d84 = make_workdir('userb-s84')
    url83 = b.sync_url(shared['path83'])
    url84 = b.sync_url(shared['path84'])
    cat.run_sync_url(d83, url83, n=1)
    cat.run_sync_url(d84, url84, n=1)
    cat.make_random_file(os.path.join(d83, 'slow.bin'), MB)
    cat.make_random_file(os.path.join(d84, 'slow.bin'), MB)
    os.environ['SMASH_UPLIMIT_KBPS'] = str(KBPS)
    p83 = cat.start_sync(d83, url83)
    p84 = cat.start_sync(d84, url84)
    os.environ.pop('SMASH_UPLIMIT_KBPS')

    step(4, 'wait for the syncs, sync again')
    running = p83.poll() is None and p84.poll() is None
    cat.wait_sync(p83)
    cat.wait_sync(p84)
    try:
        cat.write(os.path.join(d83, 'after.txt'), 'after the change to read-only')
    except OSError as x:
        logger.info('B cannot add a file to the read-only share: %s', x)
    cat.wait_sync(cat.start_sync(d83, url83))
    rc84 = cat.wait_sync(cat.start_sync(d84, url84))
    b83 = cat.read(os.path.join(d83, 'a.txt')) == b'a83' and os.path.exists(os.path.join(d83, 'slow.bin'))
    shared['b_result'] = (running, b83, rc84)
