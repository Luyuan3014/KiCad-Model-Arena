import sys
from pathlib import Path
from kipy.kicad import KiCad
folder=Path(sys.argv[1]).resolve()
project=sys.argv[2] if len(sys.argv)>2 else 'Chase'
app=KiCad(socket_path='ipc://'+str(folder/'api.sock'),timeout_ms=6000)
doc=app.get_board().document
if Path(doc.project.path).resolve()!=folder or doc.board_filename!=f'{project}.kicad_pcb' or not str(app.get_version()).startswith('11.0'):
    raise RuntimeError('Unexpected KiCad version or project')
