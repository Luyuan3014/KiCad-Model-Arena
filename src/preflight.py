"""Check the configured stdio server on a disposable board before the clock starts."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import uuid

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from arena_tools import MODE_TOOLS, mcp_environment
from verify import verify_board


def server_settings(folder, mode):
    home = Path(os.environ['CODEX_HOME']) if os.environ.get('CODEX_HOME') else Path.home()/'.codex'
    conf = tomllib.loads((home/'config.toml').read_text('utf-8-sig'))
    server = conf['mcp_servers']['kicad-mcp-pro']
    env = {**server['env'], **mcp_environment(folder, mode)}
    return StdioServerParameters(command=server['command'], args=server.get('args', []), cwd=str(folder), env=env)


async def probe(server, board, track, report):
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        offered = {t.name for t in (await session.list_tools()).tools}
        allowed = set(MODE_TOOLS[report['mode']])
        tools = allowed & offered
        report['available'] = len(tools)
        required = {'kicad_get_version', 'kicad_get_project_info', 'pcb_get_tracks', 'pcb_save',
                    'pcb_add_track', 'run_drc', 'run_erc', 'pcb_sync_from_schematic'}
        if report['mode'] != 'legacy':
            required.update(['pcb_begin_commit', 'pcb_drop_commit', 'pcb_push_commit', 'pcb_delete_items',
                             'pcb_apply_edit_group', 'pcb_revert', 'sch_rollback_plan'])
        if report['mode'] in ('full','engineer'):
            required.update(['sim_validate_spice_setup', 'export_spice_netlist', 'pcb_get_pads'])
            report['optional'] = {t: t in tools for t in ('route_autoroute_freerouting','sim_run_operating_point')}
        report['stage'] = 'tools'
        report['missing'] = sorted(required - tools)
        report['unavailable_optional'] = sorted(allowed - tools - required)
        if report['missing']:
            raise RuntimeError('Required tools unavailable')

        async def call(name, **args):
            report['stage'] = name
            result = await session.call_tool(name, args)
            text = '\n'.join(getattr(c, 'text', '') for c in result.content)
            if getattr(result, 'is_error', getattr(result, 'isError', False)) or text.lower().startswith(('failed', 'error')):
                raise RuntimeError(name + ' failed: ' + text[:200])
            return text

        await call('kicad_get_version')
        await call('kicad_get_project_info')
        async def check_track():
            if track not in await call('pcb_get_tracks'):
                raise RuntimeError('Probe track not found')

        await check_track()
        if report['mode'] != 'legacy':
            await call('pcb_begin_commit')
            staged = await call('pcb_delete_items', item_ids=[track])
            if 'staged' not in staged.lower():
                raise RuntimeError('Probe deletion was not staged')
            dropped = await call('pcb_drop_commit')
            if 'discarded successfully' not in dropped.lower():
                raise RuntimeError('Probe rollback failed')
            await check_track()
            await call('pcb_delete_items', item_ids=[track])
            await call('pcb_save')
            if track in board.read_text(encoding='utf-8') or track in await call('pcb_get_tracks'):
                raise RuntimeError('Probe deletion was not persisted')
        report['stage'] = 'complete'


async def check(folder, project, report):
    with tempfile.TemporaryDirectory(prefix='arena-') as tmp:
        root = Path(tmp).resolve()
        for ext in ('pro', 'sch', 'pcb'):
            shutil.copyfile(folder/f'{project}.kicad_{ext}', root/f'{project}.kicad_{ext}')
        board = root/f'{project}.kicad_pcb'
        track = str(uuid.uuid4())
        src = board.read_text(encoding='utf-8').rstrip()
        board.write_text(src[:-1] + f'(segment (start 118 94) (end 120 94) (width 0.3) (layer "F.Cu") (uuid "{track}"))\n)', encoding='utf-8')
        server = server_settings(root, report['mode'])
        cli = server.env['KICAD_MCP_KICAD_CLI']
        with subprocess.Popen([cli, 'api-server', '--socket', root/'api.sock', board], cwd=root,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as api:
            try:
                while str(root/'api.sock') not in os.listdir(r'\\.\pipe'):
                    if api.poll() is not None:
                        raise RuntimeError('Probe API startup failed')
                    await asyncio.sleep(.15)
                verify_board(root, project)
                await probe(server, board, track, report)
            finally:
                api.kill()


if __name__ == '__main__':
    folder = Path(sys.argv[1]).resolve()
    report = dict(mode=sys.argv[3], stage='startup', ok=False)
    try:
        asyncio.run(asyncio.wait_for(check(folder, sys.argv[2], report), 32))
        report['ok'] = True
    finally:
        (folder.parent/(folder.name+'-review')/'preflight.json').write_text(json.dumps(report), encoding='utf-8')
