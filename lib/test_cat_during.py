__doc__ = """ Catalogue 9.3: a change on the server while the client syncs. 12.3: the transfer stops in the middle.

The test makes the transfer slow with an upload limit (SMASH_UPLIMIT_KBPS). For 12.3 it stops the sync process
during the transfer and syncs again: it does not cut the network.
config cat_during_mb (default 8), cat_during_kbps (default 256).
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time

MB = int(config.get('cat_during_mb', 8))
KBPS = int(config.get('cat_during_kbps', 256))


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()

    step(1, 'first sync')
    d = make_workdir()
    cat.write(os.path.join(d, 'c93.txt'), 'v1')
    run_ocsync(d)

    step(2, '9.3: change a file on the server during a slow upload')
    cat.make_random_file(os.path.join(d, 'slow93.bin'), MB)
    os.environ['SMASH_UPLIMIT_KBPS'] = str(KBPS)
    p = cat.start_sync(d)
    time.sleep(8)
    running = p.poll() is None
    srv.put('c93.txt', 'v2')
    rc = cat.wait_sync(p)
    os.environ.pop('SMASH_UPLIMIT_KBPS')
    same_cycle = cat.read(os.path.join(d, 'c93.txt')) == b'v2'
    run_ocsync(d, n=1)
    next_cycle = cat.read(os.path.join(d, 'c93.txt')) == b'v2'
    cat.check('9.3', running and next_cycle, 'sync still running at the change: %s, exit code %s, change local after the same cycle: %s, after the next cycle: %s' % (
        running, rc, same_cycle, next_cycle))

    step(3, '12.3: stop the sync during a slow upload, then sync again')
    fn = os.path.join(d, 'slow123.bin')
    cat.make_random_file(fn, MB)
    md5 = md5sum(fn)
    os.environ['SMASH_UPLIMIT_KBPS'] = str(KBPS)
    p = cat.start_sync(d)
    time.sleep(10)
    running = p.poll() is None
    cat.stop_sync(p)
    os.environ.pop('SMASH_UPLIMIT_KBPS')
    run_ocsync(d)
    got = srv.get('slow123.bin')
    import hashlib
    remote_ok = got.status_code == 200 and hashlib.md5(got.content).hexdigest() == md5
    local_ok = md5sum(fn) == md5
    cat.check('12.3', running and remote_ok and local_ok, 'sync still running at the stop: %s, file intact on the server: %s, local file intact: %s' % (
        running, remote_ok, local_ok))
