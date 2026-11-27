"""Read only the Compose app's state/cgroup metrics; never dump its environment."""
import json
import subprocess


def command(*args):
    result = subprocess.run(args,check=True,capture_output=True,text=True,timeout=20)
    return result.stdout.strip()


if __name__ == '__main__':
    container = command('docker','compose','ps','--all','--quiet','app')
    if not container or '\n' in container:
        raise RuntimeError('Expected exactly one Compose app container')
    state = json.loads(command('docker','inspect','--format','{{json .State}}',container))
    report = {key:state.get(key) for key in ('Status','Running','OOMKilled','ExitCode')}
    report['health'] = state.get('Health',{}).get('Status')
    if state.get('Running'):
        code = "from pathlib import Path; import json; root=Path('/sys/fs/cgroup'); names=['memory.current','memory.peak','memory.max','memory.swap.max','memory.events']; print(json.dumps({n:(root/n).read_text().strip() if (root/n).exists() else 'unavailable' for n in names}))"
        report['cgroup'] = json.loads(command('docker','exec',container,'python','-c',code))
    print(json.dumps(report,indent=2))
