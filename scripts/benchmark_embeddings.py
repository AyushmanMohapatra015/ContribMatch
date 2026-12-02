"""Offline CPU runtime parity benchmark. Never changes application indexes."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import sqlite3
import statistics
import subprocess
import sys
import threading
import time

MODEL = 'sentence-transformers/all-MiniLM-L6-v2'
DIMENSIONS = 384


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)


def prepare_inputs(source, output, *, count=48, seed=20261128):
    source = Path(source).resolve()
    if not source.is_file() or not 1 <= count <= 200:
        raise ValueError('Existing source and 1..200 sampled issues required')
    if Path(output).exists():
        raise ValueError('Choose a new input file; frozen inputs are never overwritten')
    db = sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute('BEGIN')  # One consistent, read-only view across all sampled rows.
        ids = [row[0] for row in db.execute("SELECT id FROM issues WHERE state='open' AND is_pull_request=0 ORDER BY id")]
        chosen = random.Random(seed).sample(ids, min(count, len(ids)))
        if not chosen:
            raise ValueError('Source corpus has no open issues')
        texts = ['Python testing fixtures', 'Rust compiler diagnostics', 'TypeScript React frontend',
                 'Python FastAPI Django testing', 'Go HTTP server', 'Java Spring validation',
                 '', 'Unicode café 测试', 'token ' * 600]
        for key in chosen:
            row = db.execute('''SELECT i.title,r.full_name,r.language,r.topics,i.labels,i.body
              FROM issues i JOIN repositories r ON r.id=i.repo_id WHERE i.id=?''', (key,)).fetchone()
            texts.append('\n'.join(str(value or '') for value in row))
        data = {'seed':seed, 'source':str(source), 'issue_ids':chosen, 'texts':texts,
                'limitation':'Deterministic sampled runtime workload, not labeled quality evaluation'}
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        write_new(output, data)
    finally:
        db.close()


def export_model(output, allow_download=False):
    from sentence_transformers import SentenceTransformer
    path = Path(output)
    if path.exists():
        raise ValueError('Choose a new model folder; exports never overwrite')
    model = SentenceTransformer(MODEL, device='cpu', local_files_only=not allow_download)
    revision = getattr(model[0].auto_model.config, '_commit_hash', None)
    model.max_seq_length = 256
    model.save_pretrained(str(path))
    torch_weights = {str(item.relative_to(path)):digest(item) for item in path.rglob('*')
                     if item.is_file() and item.suffix in ('.safetensors','.bin')}
    if not torch_weights:
        raise ValueError('Torch export has no local weights')
    del model
    model = SentenceTransformer(str(path.resolve()), backend='onnx', device='cpu',
        local_files_only=True, model_kwargs={'provider':'CPUExecutionProvider','export':True})
    model.max_seq_length = 256
    model.save_pretrained(str(path))
    if any(digest(path/name) != value for name,value in torch_weights.items()):
        raise ValueError('ONNX export changed the reference Torch weights')
    files = {str(item.relative_to(path)).replace('\\','/'):digest(item)
             for item in sorted(path.rglob('*')) if item.is_file()}
    if not any(name.endswith('.onnx') for name in files):
        raise ValueError('Export produced no ONNX model; do not benchmark this folder')
    write_new(path/'benchmark-manifest.json', {'model':MODEL,'source_revision':revision,'max_seq_length':256,
              'dimensions':DIMENSIONS,'files':files})


def verify_model(path):
    path = Path(path)
    manifest = json.loads((path/'benchmark-manifest.json').read_text(encoding='utf-8'))
    if manifest['model'] != MODEL or manifest['dimensions'] != DIMENSIONS:
        raise ValueError('Unexpected benchmark model')
    for name, expected in manifest['files'].items():
        if digest(path/name) != expected:
            raise ValueError(f'Model artifact changed: {name}')
    return manifest


def compare_vectors(reference, candidate, threshold=.999):
    if not reference or len(reference) != len(candidate):
        raise ValueError('Vector row counts must match and be nonempty')
    cosines = []
    max_error = 0
    for left, right in zip(reference, candidate):
        if len(left) != DIMENSIONS or len(right) != DIMENSIONS:
            raise ValueError('Expected 384-dimensional vectors')
        if not all(math.isfinite(value) for value in left+right):
            raise ValueError('Non-finite vectors')
        norms = [math.sqrt(sum(value*value for value in row)) for row in (left,right)]
        if any(abs(norm-1) > 1e-4 for norm in norms):
            raise ValueError('Expected normalized vectors')
        cosines.append(sum(a*b for a,b in zip(left,right))/(norms[0]*norms[1]))
        max_error = max(max_error,max(abs(a-b) for a,b in zip(left,right)))
    return {'threshold':threshold,'minimum_cosine':min(cosines),
            'mean_cosine':statistics.mean(cosines),'max_absolute_error':max_error,
            'parity_pass':min(cosines)>=threshold}


def worker(args):
    import psutil
    process = psutil.Process()
    peak = [process.memory_info().rss]
    stopped = threading.Event()
    def sample():
        while not stopped.wait(.01):
            peak[0] = max(peak[0], process.memory_info().rss)
    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    try:
        start = time.perf_counter()
        import torch
        from sentence_transformers import SentenceTransformer
        torch.set_num_threads(args.threads)
        kwargs = {}
        if args.backend == 'onnx':
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.intra_op_num_threads = args.threads
            options.inter_op_num_threads = 1
            kwargs = {'provider':'CPUExecutionProvider','export':False,'session_options':options}
        model = SentenceTransformer(str(Path(args.model_dir).resolve()), backend=args.backend,
                                    device='cpu', local_files_only=True, model_kwargs=kwargs)
        model.max_seq_length = 256
        load_seconds = time.perf_counter()-start
        texts = json.loads(Path(args.inputs).read_text(encoding='utf-8'))['texts']
        def encode():
            return model.encode(texts, batch_size=16, normalize_embeddings=True,
                                show_progress_bar=False).tolist()
        start=time.perf_counter()
        vectors=encode()
        cold=time.perf_counter()-start
        timings=[]
        for _ in range(args.repeats):
            start=time.perf_counter()
            encode()
            timings.append(time.perf_counter()-start)
        info=process.memory_info()
        peak[0]=max(peak[0],info.rss,getattr(info,'peak_wset',0))
        from importlib.metadata import version
        result={'backend':args.backend,'load_seconds':load_seconds,'cold_batch_seconds':cold,
                'warm_batch_median_seconds':statistics.median(timings),
                'warm_batch_p95_seconds':sorted(timings)[math.ceil(.95*len(timings))-1],
                'warm_batch_samples_seconds':timings,'texts':len(texts),'batch_size':16,
                'peak_observed_rss_bytes':peak[0], 'threads':args.threads,
                'versions':{name:version(name) for name in ('torch','sentence-transformers','transformers','onnxruntime')},
                'vectors':vectors}
        write_new(args.output,result)
    finally:
        stopped.set()
        sampler.join()


def run(args):
    manifest=verify_model(args.model_dir)
    inputs=json.loads(Path(args.inputs).read_text(encoding='utf-8'))
    if not inputs.get('texts') or not all(isinstance(text,str) for text in inputs['texts']):
        raise ValueError('Frozen input file requires a nonempty list of texts')
    output=Path(args.output)
    output.mkdir(parents=True,exist_ok=False)
    results={}
    for backend in ('torch','onnx'):
        path=output/f'{backend}.json'
        env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
                 OMP_NUM_THREADS=str(args.threads),MKL_NUM_THREADS=str(args.threads))
        subprocess.run([sys.executable,str(Path(__file__).resolve()),'worker','--backend',backend,
            '--inputs',str(Path(args.inputs).resolve()),'--model-dir',str(Path(args.model_dir).resolve()),
            '--output',str(path.resolve()),'--repeats',str(args.repeats),'--threads',str(args.threads)],
            env=env,check=True,timeout=900)
        results[backend]=json.loads(path.read_text(encoding='utf-8'))
    parity=compare_vectors(results['torch']['vectors'],results['onnx']['vectors'])
    for value in results.values():
        value.pop('vectors')
    report={'model':manifest['model'],'model_manifest_sha256':digest(Path(args.model_dir)/'benchmark-manifest.json'),
            'input_sha256':digest(args.inputs),'platform':platform.platform(),'python':platform.python_version(),
            'parity':parity,'runtimes':results,'production_decision':'KEEP_CURRENT_RUNTIME_PENDING_REVIEW',
            'limitations':['Process RSS is not cgroup/container memory or a 512MiB deployment verdict.',
                          'Sentence Transformers ONNX still imports Torch; this is not a Torch-free runtime.',
                          'Parity does not establish recommendation quality or guarantee identical rankings.',
                          'Separate sequential workers; results may be affected by order and OS file caches.']}
    write_new(output/'report.json',report)
    print(json.dumps(report,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    prepare=sub.add_parser('prepare-inputs')
    prepare.add_argument('--source',default='data/corpus-v2.db')
    prepare.add_argument('--output',required=True)
    prepare.add_argument('--count',type=int,default=48)
    prepare.add_argument('--seed',type=int,default=20261128)
    export=sub.add_parser('export')
    export.add_argument('--output',required=True)
    export.add_argument('--allow-download',action='store_true')
    for name in ('run','worker'):
        command=sub.add_parser(name)
        command.add_argument('--inputs',required=True)
        command.add_argument('--model-dir',required=True)
        command.add_argument('--output',required=True)
        command.add_argument('--repeats',type=int,default=5)
        command.add_argument('--threads',type=int,default=1)
        if name=='worker':
            command.add_argument('--backend',choices=['torch','onnx'],required=True)
    args=parser.parse_args()
    if args.command=='prepare-inputs':
        prepare_inputs(args.source,args.output,count=args.count,seed=args.seed)
    elif args.command=='export':
        export_model(args.output,args.allow_download)
    else:
        if not 1<=args.repeats<=30 or not 1<=args.threads<=16:
            parser.error('Require 1..30 repeats and 1..16 threads')
        worker(args) if args.command=='worker' else run(args)


if __name__=='__main__':
    main()
