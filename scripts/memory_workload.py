"""Exercise real local embeddings without any paid agent or GitHub calls."""
import argparse
import concurrent.futures
import json
import math
import statistics
import time

import httpx


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values)*fraction)-1)]


def workload(base_url):
    latencies = []
    with httpx.Client(base_url=base_url, timeout=120) as client:
        health = client.get('/api/v1/health')
        health.raise_for_status()
        data = health.json()
        if not data['indexed_issues_count']:
            raise RuntimeError('Index is empty; copy an ingested and embedded database first')
        # Cold model load is measured separately from warm request latency.
        start = time.perf_counter()
        cold = client.get('/api/v1/search',params={'q':'Python testing fixtures','limit':5})
        cold.raise_for_status()
        cold_seconds = time.perf_counter()-start
        if not cold.json()['results']:
            raise RuntimeError('Cold search returned no results')
        for skills in ('Python testing','Rust compilers','TypeScript React','Python data tools','JavaScript APIs'):
            response = client.post('/api/v1/profiles',json={'manual_skills':skills})
            response.raise_for_status()
        queries = ['Python testing fixtures','Rust lint rule','TypeScript editor bug','API validation errors','CLI formatting']

        def search(index):
            start = time.perf_counter()
            response = client.get('/api/v1/search',params={'q':queries[index % len(queries)]+f' case {index}','limit':5})
            response.raise_for_status()
            if not response.json()['results']:
                raise RuntimeError('Workload search returned no results')
            return time.perf_counter()-start

        latencies.extend(search(i) for i in range(20))
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            latencies.extend(pool.map(search,range(20,25)))
        final=client.get('/api/v1/health')
        final.raise_for_status()
        return {'status':'PASS','cold_search_seconds':round(cold_seconds,3),
                'search_requests':len(latencies),'profiles_created':5,
                'warm_p50_seconds':round(statistics.median(latencies),3),
                'warm_p95_seconds':round(percentile(latencies,.95),3),
                'embedding_model_loaded':final.json()['embedding_model_loaded'],
                'note':'Measure container/cgroup memory separately; workload PASS alone is not a memory-tier verdict.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='http://127.0.0.1:8002')
    args=parser.parse_args()
    print(json.dumps(workload(args.base_url),indent=2))
