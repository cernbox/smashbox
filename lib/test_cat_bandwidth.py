__doc__ = """ Catalogue 13.2: upload and download bandwidth limits. 13.3 (CS only): transfer_streams 1 and 16.

The wrappers read SMASH_UPLIMIT_KBPS, SMASH_DOWNLIMIT_KBPS and SMASH_TRANSFER_STREAMS.
config cat_bandwidth_mb (default 8), cat_bandwidth_kbps (default 256).
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time

MB = int(config.get('cat_bandwidth_mb', 8))
KBPS = int(config.get('cat_bandwidth_kbps', 256))
# a sync at the limit takes at least this long; allow for KB = 1000 or 1024 and some burst
MIN_S = 0.7 * MB * 1000 / KBPS


def timed_sync(d: str) -> tuple[int | None, float]:
    t0 = time.time()
    rc = cat.wait_sync(cat.start_sync(d), timeout_s=max(600, 5 * MIN_S))
    return rc, time.time() - t0


@add_worker
def uploader(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    shared = reflection.getSharedObject()
    srv = cat.Server()

    step(1, 'upload with a limit')
    d = make_workdir()
    run_ocsync(d, n=1)
    cat.make_random_file(os.path.join(d, 'limited.bin'), MB)
    shared['md5'] = md5sum(os.path.join(d, 'limited.bin'))
    os.environ['SMASH_UPLIMIT_KBPS'] = str(KBPS)
    rc, dt = timed_sync(d)
    os.environ.pop('SMASH_UPLIMIT_KBPS')
    props = srv.props('limited.bin', ['d:getcontentlength'])
    shared['up'] = (rc, dt, props is not None and int(props.get('d:getcontentlength', 0)) == MB * 1024 * 1024)

    step(3, 'transfer streams 1 and 16')
    if cat.client() != 'cernbox-sync':
        return
    msgs = []
    for streams in (1, 16):
        for i in range(20):
            cat.write(os.path.join(d, 's%d' % streams, 'f%02d.txt' % i), 'streams %d file %d' % (streams, i))
        os.environ['SMASH_TRANSFER_STREAMS'] = str(streams)
        rc = cat.wait_sync(cat.start_sync(d))
        os.environ.pop('SMASH_TRANSFER_STREAMS')
        missing = [i for i in range(20) if srv.get('s%d/f%02d.txt' % (streams, i)).content != ('streams %d file %d' % (streams, i)).encode()]
        if rc != 0 or missing:
            msgs.append('transfer_streams %d: exit code %s, %d of 20 files not on the server' % (streams, rc, len(missing)))
    cat.check('13.3', not msgs, '. '.join(msgs))


@add_worker
def downloader(step: Step) -> None:
    shared = reflection.getSharedObject()

    step(2, 'download with a limit')
    d = make_workdir()
    os.environ['SMASH_DOWNLIMIT_KBPS'] = str(KBPS)
    rc, dt = timed_sync(d)
    os.environ.pop('SMASH_DOWNLIMIT_KBPS')
    fn = os.path.join(d, 'limited.bin')
    down_ok = os.path.exists(fn) and md5sum(fn) == shared['md5']
    up_rc, up_dt, up_ok = shared['up']
    msgs = []
    if not up_ok or up_rc != 0:
        msgs.append('upload: exit code %s, file on the server: %s' % (up_rc, up_ok))
    elif up_dt < MIN_S:
        msgs.append('upload of %d MB took %.0f s, faster than the limit of %d KB/s allows (%.0f s)' % (MB, up_dt, KBPS, MIN_S))
    if not down_ok or rc != 0:
        msgs.append('download: exit code %s, file intact: %s' % (rc, down_ok))
    elif dt < MIN_S:
        msgs.append('download of %d MB took %.0f s, faster than the limit of %d KB/s allows (%.0f s)' % (MB, dt, KBPS, MIN_S))
    logger.info('upload %.0f s, download %.0f s, minimum %.0f s', up_dt, dt, MIN_S)
    cat.check('13.2', not msgs, '. '.join(msgs))
