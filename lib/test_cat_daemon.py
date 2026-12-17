__doc__ = """ Catalogue 13.1 and 13.4 (CS only): settings of a running cernbox-syncd.

13.1: change sync_interval while the daemon runs. 13.4: auto_sync_on_change starts a sync after a local change.
The test starts its own private daemon (clients/smash-cernbox-sync.py, class Daemon).
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import time


def wait_for(cond, timeout_s: float) -> float | None:
    """ Seconds until cond() is true, or None. """
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if cond():
            return time.time() - t0
        time.sleep(1)
    return None


@add_worker
def worker0(step: Step) -> None:
    if cat.client() != 'cernbox-sync':
        logger.info('CS only')
        return
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()
    cs = cat.cs_daemon_module()

    step(1, '13.1: change sync_interval of a running daemon')
    d = make_workdir()
    dm = cs.Daemon(interval='1h')
    try:
        dm.add(d, cat.sync_url_of())
        dm.request({'cmd': 'sync', 'name': cs.FOLDER})
        dm.next_event()
        srv.put('i131.txt', 'interval')
        dm.set_settings(sync_interval='10s')
        dt = wait_for(lambda: cat.read(os.path.join(d, 'i131.txt')) == b'interval', 90)
        cat.check('13.1', dt is not None, 'no sync within 90 s after sync_interval changed from 1h to 10s')
    finally:
        dm.stop()

    step(2, '13.4: auto_sync_on_change')
    d2 = make_workdir('worker0-auto')
    dm = cs.Daemon(interval='1h')
    try:
        dm.add(d2, cat.sync_url_of(), {'auto_sync_on_change': True})
        dm.request({'cmd': 'sync', 'name': cs.FOLDER})
        dm.next_event()
        cat.write(os.path.join(d2, 'a134.txt'), 'auto')
        dt = wait_for(lambda: srv.get('a134.txt').content == b'auto', 60)
        cat.check('13.4', dt is not None, 'a134.txt is not on the server 60 s after the local change')
        if dt is not None:
            logger.info('auto sync after %.0f s', dt)
    finally:
        dm.stop()
