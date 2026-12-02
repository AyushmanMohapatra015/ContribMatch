"""Exercise real local embeddings without any paid agent or GitHub calls."""
import argparse
import concurrent.futures
import json
import math
import statistics
import time
from urllib.parse import urlsplit

import httpx


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values)*fraction)-1)]


def workload(base_url, *, include_agent=False):
    latencies = []
    if include_agent:
        target = urlsplit(base_url)
        if (target.scheme != 'http' or target.hostname not in ('127.0.0.1','localhost','::1')
                or target.username or target.password or target.path not in ('','/')
                or target.query or target.fragment):
            raise ValueError('Offline agent benchmark requires an HTTP loopback target')
    with httpx.Client(base_url=base_url, timeout=120) as client:
        if include_agent:
            marker = client.get('/api/v1/benchmark/status')
            marker.raise_for_status()
            if marker.json() != {'provider_mode':'deterministic_offline_fake','benchmark_version':1,
                                 'provider_sdks_imported':['gemini','nebius']}:
                raise RuntimeError('Target is not the offline benchmark application')
        health = client.get('/api/v1/health')
        health.raise_for_status()
        data = health.json()
        if not data['indexed_issues_count']:
            raise RuntimeError('Index is empty; copy an ingested and embedded database first')
        if include_agent and data['embedding_model_loaded']:
            raise RuntimeError('Recreate the benchmark container to measure a cold worker')
        # Cold model load is measured separately from warm request latency.
        start = time.perf_counter()
        cold = client.get('/api/v1/search',params={'q':'Python testing fixtures','limit':5})
        cold.raise_for_status()
        cold_seconds = time.perf_counter()-start
        if not cold.json()['results']:
            raise RuntimeError('Cold search returned no results')
        profiles = []
        for skills in ('Python testing','Rust compilers','TypeScript React','Python data tools','JavaScript APIs'):
            response = client.post('/api/v1/profiles',json={'manual_skills':skills})
            response.raise_for_status()
            profiles.append(response.json()['id'])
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
        extended = {}
        if include_agent:
            for mode in ('keyword','semantic','hybrid'):
                filtered = client.get('/api/v1/search', params={'q':'testing','mode':mode,
                    'language':'Python','unassigned_only':True,'good_first_issue_only':True,
                    'max_age_days':3650,'limit':5})
                filtered.raise_for_status()  # Empty filtered subsets are legitimate.
                for item in filtered.json()['results']:
                    if (item.get('language') != 'Python' or item.get('assignee_count') != 0 or
                            'good first issue' not in [label.lower() for label in item['labels']]):
                        raise RuntimeError('Filtered search returned an ineligible snapshot')
            ranked = client.get(f"/api/v1/recommend/{profiles[0]}", params={'limit':5})
            ranked.raise_for_status()
            if not ranked.json()['recommendations']:
                raise RuntimeError('Recommendation workload returned no candidates')
            if len(ranked.json()['recommendations'][0].get('score_weights',{})) != 5:
                raise RuntimeError('Recommendation score breakdown is unavailable')
            filtered_ranked = client.get(f"/api/v1/recommend/{profiles[0]}", params={
                'language':'Python','unassigned_only':True,'limit':5})
            filtered_ranked.raise_for_status()
            if any(item.get('language') != 'Python' or item.get('assignee_count') != 0
                   for item in filtered_ranked.json()['recommendations']):
                raise RuntimeError('Filtered ranking returned an ineligible snapshot')
            issue_id = cold.json()['results'][0]['issue_id']
            first = client.post('/api/v1/agent/chat',json={'profile_id':profiles[0],
                'message':f'BENCHMARK_EXPLAIN {issue_id} {profiles[0]} BENCHMARK_MEMORY_SENTINEL'})
            first.raise_for_status()
            if (first.json()['agent_status'] != 'success' or
                    first.json()['response']['tools_used'] != ['explain_match']):
                raise RuntimeError('Offline agent tool loop did not complete')
            followup = client.post('/api/v1/agent/chat',json={'profile_id':profiles[0],
                'thread_id':first.json()['thread_id'],'message':'BENCHMARK_FOLLOWUP'})
            followup.raise_for_status()
            if (followup.json()['agent_status'] != 'success' or not followup.json()['memory_enabled'] or
                    followup.json()['thread_id'] != first.json()['thread_id'] or
                    'BENCHMARK_MEMORY_SENTINEL' not in followup.json()['response']['summary']):
                raise RuntimeError('Offline agent follow-up memory did not complete')
            extended = {'filtered_search_requests':3,'recommendation_requests':2,
                        'agent_turns':2,'agent_tool_loop':True,'agent_memory_continuity':True,
                        'provider_mode':'deterministic_offline_fake'}
        final=client.get('/api/v1/health')
        final.raise_for_status()
        if include_agent and not final.json()['embedding_model_loaded']:
            raise RuntimeError('Embedding model did not load in the measured worker')
        return {'status':'PASS','cold_search_seconds':round(cold_seconds,3),
                'open_issues':data.get('issues_count'), 'indexed_issues':data['indexed_issues_count'],
                'search_requests':len(latencies),'profiles_created':5,
                'warm_p50_seconds':round(statistics.median(latencies),3),
                'warm_p95_seconds':round(percentile(latencies,.95),3),
                'embedding_model_loaded':final.json()['embedding_model_loaded'],
                **extended,
                'note':'Measure container/cgroup memory separately; workload PASS alone is not a memory-tier verdict.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='http://127.0.0.1:8002')
    parser.add_argument('--include-agent', action='store_true',
                        help='Only for the isolated offline benchmark factory, never a paid-provider server')
    args=parser.parse_args()
    print(json.dumps(workload(args.base_url,include_agent=args.include_agent),indent=2))
