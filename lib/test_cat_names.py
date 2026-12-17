__doc__ = """ Catalogue 4.2 to 4.5: special names, names not valid on Windows, long names, case clashes. One client.

4.2 and 4.4: a name that does not sync is a failure. Check the client for a clear error.
4.3 runs on Windows only.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

import platform

WINDOWS = platform.system() == 'Windows'

NAMES_42 = ['a#b.txt', 'p%c.txt', 'q?.txt', 'and&.txt', 'plus+.txt', 'semi;.txt', "quote'.txt", 'dq".txt',
            'with space.txt', ' leading.txt', 'trailing.txt ', 'trailingdot.']
# Win32 cannot create these names
NOT_ON_WINDOWS = {'q?.txt', 'dq".txt', 'trailing.txt ', 'trailingdot.'}
NAMES_43 = ['colon:.txt', 'back\\slash.txt', 'star*.txt', 'lt<.txt', 'gt>.txt', 'pipe|.txt']
NAME_255 = 'n' * 251 + '.txt'


def long_path_parts() -> list[str]:
    return ['long%02d' % i + 'x' * 40 for i in range(6)]  # 6 * 47 characters, more than 260 with the file


def win_long(p: str) -> str:
    return '\\\\?\\' + os.path.abspath(p) if WINDOWS else p


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()

    step(1, 'create local and remote names, sync')
    d = make_workdir()
    local42 = [n for n in NAMES_42 if not (WINDOWS and n in NOT_ON_WINDOWS)]
    for n in local42:
        cat.write(os.path.join(d, 'n42', n), n)
    cat.write(os.path.join(d, 'n44', NAME_255), 'long')
    srv.mkcol('n43')
    for n in NAMES_43:
        srv.put('n43/' + n, n)
    srv.put('n43/control.txt', 'control')
    srv.mkcol('n44l')
    p = 'n44l'
    for part in long_path_parts():
        p += '/' + part
        srv.mkcol(p)
    srv.put(p + '/file.txt', 'deep')
    srv.mkcol('n45')
    srv.put('n45/a.txt', 'lower')
    srv.put('n45/A.txt', 'upper')
    run_ocsync(d)

    # 4.2
    on_server = srv.listing('n42')
    missing = [n for n in local42 if n not in on_server]
    skipped = sorted(set(NAMES_42) - set(local42))
    cat.check('4.2', not missing, 'not on the server: %s%s' % (', '.join(repr(n) for n in missing),
              ' (not created on Windows: %s)' % ', '.join(repr(n) for n in skipped) if skipped else ''))

    # 4.3
    if WINDOWS:
        ok = cat.read(os.path.join(d, 'n43', 'control.txt')) == b'control'
        cat.write(os.path.join(d, 'n43', 'after.txt'), 'after')
        run_ocsync(d, n=1)
        after = srv.get('n43/after.txt').content == b'after'
        still = sorted(n for n in NAMES_43 if srv.get('n43/' + n).content != n.encode())
        cat.check('4.3', ok and after and not still, 'control file downloaded: %s, next upload works: %s, changed on the server: %s' % (
            ok, after, ', '.join(still)))

    # 4.4
    msgs = []
    if NAME_255 not in srv.listing('n44'):
        msgs.append('the 255-byte name is not on the server')
    local_long = os.path.join(d, 'n44l', *long_path_parts(), 'file.txt')
    if cat.read(win_long(local_long)) != b'deep':
        msgs.append('the %d-character path is not local' % len(os.path.abspath(local_long)))
    cat.check('4.4', not msgs, '. '.join(msgs))

    # 4.5
    srv_ok = srv.get('n45/a.txt').content == b'lower' and srv.get('n45/A.txt').content == b'upper'
    local = sorted(os.listdir(os.path.join(d, 'n45'))) if os.path.isdir(os.path.join(d, 'n45')) else []
    case_sensitive = not os.path.exists(os.path.join(d, 'N45')) and os.path.isdir(os.path.join(d, 'n45'))
    msgs = []
    if not srv_ok:
        msgs.append('the server lost a.txt or A.txt')
    if case_sensitive and local != ['A.txt', 'a.txt']:
        msgs.append('local files: %s' % ', '.join(local))
    if not case_sensitive and not local:
        msgs.append('no local file')
    cat.check('4.5', not msgs, '. '.join(msgs))
