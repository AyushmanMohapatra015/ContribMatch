"""Rehearse the student workflow against a running local ContribMatch app."""
import argparse

import httpx


def request(client, method, path, **kwargs):
    response = client.request(method, f'/api/v1{path}', **kwargs)
    if response.is_error:
        detail = response.text[:240]
        raise RuntimeError(f'{method} {path} returned HTTP {response.status_code}. {detail}')
    return response


def rehearse(client, query, language):
    discovery = request(client, 'GET', '/search/global', params={'q': query, 'language': language}).json()
    results = discovery['results']
    if not results:
        raise RuntimeError('GitHub returned no issues on the first page. Try another search term.')
    issue = results[0]
    print(f"GitHub returned {len(results)} issues on the first page. Incomplete results: {discovery['incomplete']}")
    print(f"Selected: {issue['title']} | {issue['html_url']}")

    live = request(client, 'GET', '/search/global/start', params={
        'repo': issue['repo'], 'number': issue['number'], 'github_id': issue['github_id'],
    }).json()
    brief = live['brief']
    print(f"Live check: {live['state']}, {brief['availability']}, {live['activity']['timeline_coverage']} timeline")
    print(f"First step: {brief['first_step']['instruction']}")
    for source in brief['first_step']['sources']:
        print(f'  {source}')
    if live['state'] != 'open':
        raise RuntimeError('The issue closed before the live check. Rerun the search for another issue.')

    try:
        saved = request(client, 'POST', '/contributions', json={'url': issue['html_url'], 'status': 'saved'}).json()
        entries = request(client, 'GET', '/contributions').json()
        if not any(entry['id'] == saved['id'] and entry['url'] == issue['html_url'] for entry in entries):
            raise RuntimeError('The saved issue was missing on the next request.')
        status = request(client, 'GET', f"/contributions/{saved['id']}/status").json()
        if status['contribution'] != saved or status['github']['state'] not in ('open', 'closed'):
            raise RuntimeError('Could not verify GitHub status for the saved issue.')
        print(f"Saved progress: {saved['status']} (self-reported). Current GitHub state: {status['github']['state']}.")
        shortlist = request(client, 'POST', '/contributions/export', json={'entry_ids': [saved['id']]}).text
        if 'Progress is self-reported.' not in shortlist or f"- Saved | {issue['html_url']}" not in shortlist:
            raise RuntimeError('The shortlist did not include the selected issue and its self-reported status.')
        print('\n' + shortlist.rstrip())
    finally:
        if client.cookies and request(client, 'POST', '/session/reset').status_code != 204:
            raise RuntimeError('The rehearsal session did not reset.')
    print('Rehearsal passed. The test session was reset.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8012)
    parser.add_argument('--query', default='documentation')
    parser.add_argument('--language', default='Python')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')

    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{args.port}', timeout=30, trust_env=False) as client:
            rehearse(client, args.query, args.language)
    except httpx.ConnectError:
        parser.exit(1, f'Could not connect to ContribMatch on port {args.port}. Start the local app first.\n')
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as exc:
        parser.exit(1, f'Rehearsal failed: {exc}\n')


if __name__ == '__main__':
    main()
