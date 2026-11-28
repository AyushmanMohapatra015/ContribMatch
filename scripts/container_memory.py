"""Read only the Compose app's state/cgroup metrics; never dump its environment."""
import json
import argparse
import subprocess


def command(*args):
    result = subprocess.run(args,check=True,capture_output=True,text=True,timeout=20)
    return result.stdout.strip()


def resolve_container(compose_file=None, project=None):
    args = ['docker','compose']
    if compose_file:
        args.extend(['-f',str(compose_file)])
    if project:
        args.extend(['-p',project])
    container = command(*args,'ps','--all','--quiet','app')
    if not container or '\n' in container:
        raise RuntimeError('Expected exactly one Compose app container')
    return container


def snapshot(container):
    selected = ('{"state":{{json .State}},"image_id":{{json .Image}},'
                '"memory_limit":{{json .HostConfig.Memory}},'
                '"memory_swap_limit":{{json .HostConfig.MemorySwap}},'
                '"network_mode":{{json .HostConfig.NetworkMode}}}')
    inspected = json.loads(command('docker','inspect','--format',selected,container))
    state = inspected['state']
    report = {key:state.get(key) for key in ('Status','Running','OOMKilled','ExitCode')}
    report['health'] = state.get('Health',{}).get('Status')
    report.update({key:inspected[key] for key in ('image_id','memory_limit','memory_swap_limit','network_mode')})
    if state.get('Running'):
        code = "from pathlib import Path; import json; root=Path('/sys/fs/cgroup'); names=['memory.current','memory.peak','memory.max','memory.swap.max','memory.events']; print(json.dumps({n:(root/n).read_text().strip() if (root/n).exists() else 'unavailable' for n in names}))"
        try:
            report['cgroup'] = json.loads(command('docker','exec',container,'python','-c',code))
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            report['diagnostics_error'] = type(exc).__name__
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compose-file')
    parser.add_argument('--project')
    args = parser.parse_args()
    print(json.dumps(snapshot(resolve_container(args.compose_file,args.project)),indent=2))
