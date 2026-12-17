__doc__ = """ Catalogue 2.6: big files. One client uploads, a second client downloads.

The sizes (MB) come from config cat_bigfiles_sizesMB (default 100, 2048, 10240). The sync timeout comes from
cat_bigfiles_timeout_min (default 120).
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import hashlib
import time

sizes = [int(x) for x in config.get('cat_bigfiles_sizesMB', [100, 2048, 10240])]
timeout_min = float(config.get('cat_bigfiles_timeout_min', 120))


def make_big(fn: str, mb: int) -> str:
    """ Write random data and return its md5. """
    md5 = hashlib.md5()
    block = os.urandom(1024 * 1024)
    with open(fn, 'wb') as f:
        for i in range(mb):
            b = block[i % 1024:] + block[:i % 1024]  # every MB differs
            f.write(b)
            md5.update(b)
    return md5.hexdigest()


@add_worker
def uploader(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    shared = reflection.getSharedObject()

    step(1, 'create the files and upload')
    d = make_workdir()
    md5s = {}
    for mb in sizes:
        md5s['big%d.bin' % mb] = make_big(os.path.join(d, 'big%d.bin' % mb), mb)
    shared['md5s'] = md5s
    t0 = time.time()
    run_ocsync(d, timeout_min=timeout_min)
    shared['upload_s'] = time.time() - t0
    bad = [n for n in md5s if md5sum(os.path.join(d, n)) != md5s[n]]
    error_check(not bad, 'local files changed: %s' % bad)


@add_worker
def downloader(step: Step) -> None:
    shared = reflection.getSharedObject()
    step(2, 'download')
    d = make_workdir()
    t0 = time.time()
    run_ocsync(d, timeout_min=timeout_min)
    dt = time.time() - t0
    md5s = shared['md5s']
    bad = [n for n in md5s if not os.path.exists(os.path.join(d, n)) or md5sum(os.path.join(d, n)) != md5s[n]]
    msg = 'missing or corrupt after the download: %s (upload %.0f s, download %.0f s)' % (', '.join(bad), shared['upload_s'], dt)
    errors500 = cat.http_500_in_logs() if bad else []
    if errors500:
        cat.server_bug('2.6', '%s. The server returned HTTP 500: %s' % (msg, errors500[0]))
    else:
        cat.check('2.6', not bad, msg)
    logger.info('upload %.0f s, download %.0f s', shared['upload_s'], dt)
