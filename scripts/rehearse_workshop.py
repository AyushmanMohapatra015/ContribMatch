"""Rehearse the student workflow against a running local ContribMatch app."""
import argparse

import httpx


def request(client, method, path, **kwargs):
    response = client.request(method, f'/api/v1{path}', **kwargs)
    if response.is_error:
        detail = response.text[:240]
        raise RuntimeError(f'{method} {path} returned HTTP {response.status_code}. {detail}')
    return response


def rehearse(client, query, language, *, submission_url=None):
    try:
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
        instruction = brief['first_step']['instruction']
        print(f"Live check: {live['state']}, {brief['availability']}, {live['activity']['timeline_coverage']} timeline")
        print(f'First step: {instruction}')
        for source in brief['first_step']['sources']:
            print(f'  {source}')
        if live['state'] != 'open':
            raise RuntimeError('The issue closed before the live check. Rerun the search for another issue.')
        saved = request(client, 'POST', '/contributions', json={'url': issue['html_url'], 'status': 'saved'}).json()
        request(client, 'PUT', f"/contributions/{saved['id']}/next-step", json={'next_step': instruction})
        if submission_url:
            linked = request(client, 'PUT', f"/contributions/{saved['id']}/submission",
                             json={'submission_url': submission_url}).json()
            submission_url = linked['submission_url']
        entries = request(client, 'GET', '/contributions').json()
        resumed = next((entry for entry in entries if entry['id'] == saved['id']), None)
        if (resumed is None or resumed['url'] != issue['html_url'] or resumed['next_step'] != instruction
                or resumed['submission_url'] != submission_url):
            raise RuntimeError('The saved contribution plan did not persist on the next request.')
        for target, url in [('saved', issue['html_url'])] + ([('submission', submission_url)] if submission_url else []):
            checked = request(client, 'POST', '/contributions/status',
                              json={'entry_ids': [saved['id']], 'target': target}).json()
            if (len(checked) != 1 or checked[0]['error'] or not checked[0]['github']
                    or checked[0]['github']['url'] != url or checked[0]['github']['state'] == 'unavailable'):
                raise RuntimeError(f'Could not verify the {target} link in the batch status check.')
        shortlist = request(client, 'POST', '/contributions/export', json={
            'entry_ids': [saved['id']], 'include_github_status': True,
            'include_next_steps': True, 'include_submission_status': bool(submission_url),
        }).text
        if 'Progress is self-reported.' not in shortlist or f"- Saved | {issue['html_url']}" not in shortlist:
            raise RuntimeError('The shortlist did not include the selected issue and its self-reported status.')
        if not any(f'\n  GitHub reports {state} (checked at ' in shortlist for state in ('open', 'closed')):
            raise RuntimeError('Could not verify GitHub status in the shortlist.')
        if 'Next step (self-reported)' not in shortlist or instruction not in shortlist:
            raise RuntimeError('The shortlist did not include the planned next step.')
        if submission_url and (f'Linked PR (self-reported) | {submission_url}' not in shortlist
                               or 'Linked PR status | GitHub reports ' not in shortlist):
            raise RuntimeError('The shortlist did not include verified linked-PR evidence.')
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
    parser.add_argument('--submission-url', help='Public PR to use for the rehearsal association')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')

    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{args.port}', timeout=30, trust_env=False) as client:
            rehearse(client, args.query, args.language, submission_url=args.submission_url)
    except httpx.ConnectError:
        parser.exit(1, f'Could not connect to ContribMatch on port {args.port}. Start the local app first.\n')
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as exc:
        parser.exit(1, f'Rehearsal failed: {exc}\n')


if __name__ == '__main__':
    main()
