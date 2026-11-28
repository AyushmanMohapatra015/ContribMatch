"""Capture offline V2 workload and cgroup diagnostics, including failed/OOM runs."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.container_memory import resolve_container, snapshot


def verdict(workload, metrics):
    if metrics.get('network_mode') != 'none':
        return {'status':'UNVERIFIED','reason':'Offline benchmark requires network_mode=none'}
    if metrics.get('OOMKilled') or metrics.get('Running') is False or metrics.get('health') == 'unhealthy':
        return {'status':'FAIL','reason':'Container stopped, unhealthy, or OOM-killed'}
    if (workload.get('status') != 'PASS' or not workload.get('agent_tool_loop') or
            not workload.get('agent_memory_continuity') or workload.get('embedding_model_loaded') is not True or
            workload.get('provider_mode') != 'deterministic_offline_fake'):
        return {'status':'FAIL','reason':'Offline full-app workload did not complete'}
    try:
        cgroup = metrics['cgroup']
        limit, peak, swap = (int(cgroup[key]) for key in ('memory.max','memory.peak','memory.swap.max'))
        events = dict(line.split() for line in cgroup['memory.events'].splitlines())
        oom, kills = int(events['oom']), int(events['oom_kill'])
        if limit <= 0 or peak <= 0:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        return {'status':'UNVERIFIED','reason':'Required cgroup v2 memory evidence unavailable'}
    if oom or kills:
        return {'status':'FAIL','reason':'Cgroup recorded OOM events'}
    if swap != 0 or metrics.get('memory_limit') != limit or metrics.get('memory_swap_limit') != limit:
        return {'status':'UNVERIFIED','reason':'Memory/swap cap differs from the no-swap benchmark contract'}
    if metrics.get('health') != 'healthy':
        return {'status':'UNVERIFIED','reason':'Container health is not confirmed'}
    if metrics.get('Running') is not True or metrics.get('OOMKilled') is not False:
        return {'status':'UNVERIFIED','reason':'Container liveness and absence of OOM kill are not confirmed'}
    # Explicit diagnostic policy: at least 12.5% headroom, not a hosting guarantee.
    if peak > limit * .875:
        return {'status':'FAIL','reason':'Peak leaves less than 12.5% memory headroom'}
    return {'status':'PASS','peak_mib':round(peak/2**20,2),
            'headroom_mib':round((limit-peak)/2**20,2),
            'reason':'Offline full-app local gate only; no live-provider or hosted capacity claim'}


def run_gate(output, compose_file='compose.memory.yaml', project='contribmatch-memory-v2'):
    output = Path(output)
    if output.exists():
        raise ValueError('Choose a fresh report path; existing evidence is never overwritten')
    container = resolve_container(compose_file,project)
    result = {'workload':{'status':'FAIL'}}
    try:
        result['initial_container'] = snapshot(container)
        if result['initial_container'].get('network_mode') != 'none':
            raise RuntimeError('Refusing workload outside the network-isolated benchmark')
        completed = subprocess.run(['docker','exec',container,'python','/bench/memory_workload.py',
            '--base-url','http://127.0.0.1:8000','--include-agent'],
            capture_output=True,text=True,check=True,timeout=600)
        result['workload'] = json.loads(completed.stdout)
    except (subprocess.SubprocessError, OSError, ValueError, RuntimeError) as exc:
        result['workload']['error_type'] = type(exc).__name__
    try:
        result['container'] = snapshot(container)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        result['container'] = {'diagnostics_error':type(exc).__name__}
    result['verdict'] = verdict(result['workload'],result['container'])
    result['scope'] = 'V2 offline fake-agent workload; real embeddings and provider SDK imports; no network'
    try:
        result['source_commit'] = subprocess.run(['git','rev-parse','HEAD'],capture_output=True,
            text=True,check=True,timeout=10).stdout.strip()
    except (subprocess.SubprocessError, OSError):
        result['source_commit'] = 'unavailable'
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x',encoding='utf-8') as handle:
        json.dump(result,handle,indent=2)
    print(json.dumps(result,indent=2))
    return 0 if result['verdict']['status']=='PASS' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    parser.add_argument('--compose-file',default='compose.memory.yaml')
    parser.add_argument('--project',default='contribmatch-memory-v2')
    args = parser.parse_args()
    raise SystemExit(run_gate(args.output,args.compose_file,args.project))
