__doc__ = """ Catalogue 11.2: the client does not upload the lock files of Microsoft Office and LibreOffice.
"""

from smashbox.utilities import *
from smashbox.utilities import catalogue as cat

LOCKS = ['~$report.docx', '.~lock.report.odt#', '~WRL0001.tmp']


@add_worker
def worker0(step: Step) -> None:
    reset_owncloud_account()
    reset_rundir()
    srv = cat.Server()

    step(1, 'create documents and lock files, sync')
    d = make_workdir()
    cat.write(os.path.join(d, 'report.docx'), 'doc')
    cat.write(os.path.join(d, 'report.odt'), 'odt')
    for n in LOCKS:
        cat.write(os.path.join(d, n), 'lock')
    run_ocsync(d)

    names = srv.listing()
    uploaded = [n for n in LOCKS if n in names]
    docs = [n for n in ['report.docx', 'report.odt'] if n not in names]
    cat.check('11.2', not uploaded and not docs, 'lock files on the server: %s. Documents not on the server: %s' % (
        ', '.join(uploaded), ', '.join(docs)))
