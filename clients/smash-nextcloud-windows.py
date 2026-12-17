""" smashbox oc_sync_cmd for the Nextcloud client on Windows (nextcloudcmd.exe).

  smash-nextcloud-windows.py LOCAL_DIR https://USER:PASSWORD@HOST/PREFIX/remote.php/dav/files/USER/PATH
  smash-nextcloud-windows.py --version

Test options come from the environment: SMASH_SYNC_HIDDEN=1 (-h), SMASH_UPLIMIT_KBPS, SMASH_DOWNLIMIT_KBPS.

nextcloudcmd wants the server base URL and the folder below remote.php/dav/files/USER as separate arguments, so
the URL that smashbox gives is split here. The credentials go through the environment (NC_USER, NC_PASSWORD), so
they do not show in the process list.
"""

import os
import subprocess
import sys
import urllib.parse

import winjob

NEXTCLOUDCMD = os.environ.get('NEXTCLOUDCMD', r'C:\Program Files\Nextcloud\nextcloudcmd.exe')


def run(cmd: list[str], env: dict[str, str] | None = None) -> int:
    proc = subprocess.Popen(cmd, env=env)
    job = winjob.kill_with_this_process(proc)  # noqa: F841 (the handle must stay open)
    return proc.wait()


def test_options() -> list[str]:
    """ Options of the smashbox tests, from the environment: SMASH_SYNC_HIDDEN=1, SMASH_UPLIMIT_KBPS,
    SMASH_DOWNLIMIT_KBPS. """
    opts = ['-h'] if os.environ.get('SMASH_SYNC_HIDDEN') == '1' else []
    if os.environ.get('SMASH_UPLIMIT_KBPS'):
        opts += ['--uplimit', os.environ['SMASH_UPLIMIT_KBPS']]
    if os.environ.get('SMASH_DOWNLIMIT_KBPS'):
        opts += ['--downlimit', os.environ['SMASH_DOWNLIMIT_KBPS']]
    return opts


def main() -> int:
    args = sys.argv[1:]
    if args == ['--version']:
        return run([NEXTCLOUDCMD, '--version'])
    if len(args) != 2:
        sys.exit(__doc__)
    local_dir, url = args
    u = urllib.parse.urlsplit(url)
    base, sep, path = u.path.partition('/remote.php/dav/files/')
    if not sep:
        sys.exit('the URL must contain /remote.php/dav/files/USER/')
    path = path.partition('/')[2]
    netloc = u.hostname + (':%d' % u.port if u.port else '')
    server = urllib.parse.urlunsplit((u.scheme, netloc, base, '', ''))
    env = dict(os.environ, NC_USER=urllib.parse.unquote(u.username or ''), NC_PASSWORD=urllib.parse.unquote(u.password or ''))
    return run([NEXTCLOUDCMD, '--non-interactive'] + test_options() + ['--path', '/' + urllib.parse.unquote(path), local_dir, server], env)


if __name__ == '__main__':
    sys.exit(main())
