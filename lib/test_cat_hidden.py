__doc__ = """ Catalogue 4.6: hidden files (names that start with a dot), with the client setting off and on.
CS: folder setting sync_hidden_files. The wrappers read SMASH_SYNC_HIDDEN=1.
NC: nextcloudcmd always syncs hidden files (-h does not change that), so only the setting "on" is tested.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()

    step(1, 'sync with hidden files off')
    d = make_workdir()
    cat.write(os.path.join(d, 'visible.txt'), 'visible')
    cat.write(os.path.join(d, '.hidden.txt'), 'hidden')
    srv.put('.rhidden.txt', 'remote hidden')
    os.environ.pop('SMASH_SYNC_HIDDEN', None)
    run_ocsync(d)
    msgs = []
    off_tested = cat.client() != 'nextcloud'
    if not srv.exists('visible.txt'):
        msgs.append('off: visible.txt is not on the server')
    if off_tested and srv.exists('.hidden.txt'):
        msgs.append('off: .hidden.txt was uploaded')
    if off_tested and os.path.exists(os.path.join(d, '.rhidden.txt')):
        msgs.append('off: .rhidden.txt was downloaded')

    step(2, 'sync with hidden files on')
    os.environ['SMASH_SYNC_HIDDEN'] = '1'
    run_ocsync(d)
    os.environ.pop('SMASH_SYNC_HIDDEN', None)
    if srv.get('.hidden.txt').content != b'hidden':
        msgs.append('on: .hidden.txt was not uploaded')
    if cat.read(os.path.join(d, '.rhidden.txt')) != b'remote hidden':
        msgs.append('on: .rhidden.txt was not downloaded')
    if msgs or off_tested:
        cat.check('4.6', not msgs, '. '.join(msgs))
    else:
        cat.record('4.6', cat.PASS, 'only "on" tested: nextcloudcmd cannot ignore hidden files')
