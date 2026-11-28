"""Resume blind human judgments; source rankings and scores are never displayed."""
import argparse
import json
import os
from pathlib import Path


def label(path,split):
    path=Path(path)
    data=json.loads(path.read_text(encoding='utf-8'))
    print('0 irrelevant; 1 tangential; 2 relevant/achievable; 3 strong fit/clear starting point. q saves and exits.')
    for profile in data['profiles']:
        if profile['split'] != split:
            continue
        for item in profile['candidates']:
            if item['label'] is not None:
                continue
            print(f"\nProfile: {profile['skills']}\n{item['title']}\n{item['url']}\n{(item['body'] or '')[:3000]}")
            while True:
                answer=input('Relevance [0-3/q]: ').strip()
                if answer=='q':
                    return
                if answer in ('0','1','2','3'):
                    break
            item['label']=int(answer)
            temporary=path.with_suffix('.tmp')
            temporary.write_text(json.dumps(data,indent=2),encoding='utf-8')
            os.replace(temporary,path)
    print(f'{split} labels complete.')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',default='data/evaluation-v1/judgments.json')
    parser.add_argument('--split',choices=['dev','held_out'],default='dev')
    args=parser.parse_args()
    label(args.data,args.split)
