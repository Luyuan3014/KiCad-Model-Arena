import sys, time
from pathlib import Path
from kipy.kicad import KiCad

def verify_board(folder, project):
    app=KiCad(socket_path='ipc://'+str(folder/'api.sock'),timeout_ms=6000)
    # The API pipe can be visible before KiCad has registered the board.
    deadline=time.monotonic()+6
    while True:
        try:
            doc=app.get_board().document
            break
        except Exception as exc:
            if time.monotonic()>=deadline or not any(msg in str(exc) for msg in (
                    'KiCad is not ready to reply', 'Expected to be able to retrieve at least one board')):
                raise
            time.sleep(.15)
    if Path(doc.project.path).resolve()!=folder or doc.board_filename!=f'{project}.kicad_pcb' or not str(app.get_version()).startswith('11.0'):
        raise RuntimeError('Unexpected KiCad version or project')


if __name__=='__main__':
    verify_board(Path(sys.argv[1]).resolve(), sys.argv[2] if len(sys.argv)>2 else 'Chase')
