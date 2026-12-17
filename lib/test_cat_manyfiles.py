__doc__ = """ Catalogue 2.7: many small files in one folder, and a deep tree. One client uploads, a second client
downloads.

config cat_manyfiles_n (default 10000), cat_manyfiles_depth (default 50), cat_manyfiles_timeout_min (default 60).
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

nfiles = int(config.get('cat_manyfiles_n', 10000))
depth = int(config.get('cat_manyfiles_depth', 50))
timeout_min = float(config.get('cat_manyfiles_timeout_min', 60))


def deep_dir(d: str) -> str:
    return os.path.join(d, *['d%02d' % i for i in range(depth)])


@add_worker
def uploader(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()

    step(1, 'create the files and upload')
    d = make_workdir()
    many = os.path.join(d, 'many')
    mkdir(many)
    for i in range(nfiles):
        cat.write(os.path.join(many, 'f%05d.txt' % i), 'f%05d' % i)
    cat.write(os.path.join(deep_dir(d), 'deep.txt'), 'deep')
    run_ocsync(d, timeout_min=timeout_min)


@add_worker
def downloader(step: Step) -> None:
    step(2, 'download')
    d = make_workdir()
    run_ocsync(d, timeout_min=timeout_min)
    many = os.path.join(d, 'many')
    names = set(os.listdir(many)) if os.path.isdir(many) else set()
    missing = [i for i in range(nfiles) if 'f%05d.txt' % i not in names]
    deep_ok = cat.read(os.path.join(deep_dir(d), 'deep.txt')) == b'deep'
    cat.check('2.7', not missing and deep_ok, '%d of %d files missing, deep file (%d levels) present: %s' % (
        len(missing), nfiles, depth, deep_ok))
