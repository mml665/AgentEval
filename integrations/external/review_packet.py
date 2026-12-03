"""Prepare version-blinded human forms; blank forms cannot establish agreement."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import secrets


def prepare(artifact, output):
    root=Path(output); root.mkdir(parents=True,exist_ok=False)
    with gzip.open(artifact,'rt',encoding='utf-8') as stream:runs=json.load(stream)['runs']
    subjects=[]; mapping={}
    for run in runs:
        cases={c['case_key']:c.get('definition',c) for c in run['cases']}
        for record in run['records']:
            key=secrets.token_hex(8)
            execution=record['execution'];case=cases[record['trial']['case_key']]
            subjects.append({'blind_id':key,'input':case['input'],'developer_reference':case.get('assertions',{}),
                             'answer':(execution.get('response') or {}).get('output'), 'independent_environment':execution.get('environment_evidence'),
                             'instructions':'Judge business correctness from supplied sources and independent state, acknowledge missing evidence. Developer references are not independently verified labels.'})
            mapping[key]={'case_key':record['trial']['case_key'],'execution_id':execution['id'],'grading_batch_id':run['report']['grading_batch_id']}
    secrets.SystemRandom().shuffle(subjects)
    packet={'label_status':'pending_two_independent_human_reviews','subjects':subjects}
    raw=json.dumps(packet,ensure_ascii=False,indent=2).encode()
    (root/'packet.json').write_bytes(raw)
    fingerprint=hashlib.sha256(raw).hexdigest()
    for reviewer in ('A','B'):
        form={'packet_sha256':fingerprint,'reviewer_id':None,'independent_review_attested':False,
              'labels':[{'blind_id':s['blind_id'],'label':None,'rationale':''} for s in subjects]}
        (root/f'reviewer-{reviewer}.json').write_text(json.dumps(form,indent=2),encoding='utf-8')
    # Keep the mapping separate from reviewers and never include Judge scores in packets.
    (root/'mapping.private.json').write_text(json.dumps(mapping,indent=2),encoding='utf-8')
    return fingerprint


def consensus(first,second,packet_hash,expected_ids):
    if first.get('packet_sha256')!=packet_hash or second.get('packet_sha256')!=packet_hash:
        raise ValueError('Review packet hashes differ')
    if not first.get('reviewer_id') or not second.get('reviewer_id') or first['reviewer_id']==second['reviewer_id']:
        raise ValueError('Two distinct reviewer identities required')
    for form in (first,second):
        if form.get('independent_review_attested') is not True:raise ValueError('Independent review attestation required')
        labels=form['labels']
        if len({r['blind_id'] for r in labels})!=len(labels) or not labels:raise ValueError('Duplicate or empty review labels')
        if any(r.get('label') not in ('passed','failed','unknown') or not r.get('rationale','').strip() for r in labels):
            raise ValueError('Every label and rationale must be completed by reviewers')
    a={r['blind_id']:r for r in first['labels']}; b={r['blind_id']:r for r in second['labels']}
    if a.keys()!=b.keys():raise ValueError('Reviewed subjects differ')
    if a.keys()!=set(expected_ids):raise ValueError('Full frozen packet must be reviewed; partial labels cannot claim full coverage')
    agreed=[{'blind_id':key,'label':a[key]['label']} for key in a if a[key]['label']==b[key]['label']]
    return {'agreement_rate':len(agreed)/len(a),'consensus':agreed,'requires_adjudication':[key for key in a if a[key]['label']!=b[key]['label']]}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--artifact');p.add_argument('--output',required=True)
    p.add_argument('--packet');p.add_argument('--review-a');p.add_argument('--review-b')
    a=p.parse_args()
    if a.packet and a.review_a and a.review_b:
        raw=Path(a.packet).read_bytes();packet=json.loads(raw)
        value=consensus(json.loads(Path(a.review_a).read_text(encoding='utf-8')),json.loads(Path(a.review_b).read_text(encoding='utf-8')),hashlib.sha256(raw).hexdigest(),[s['blind_id'] for s in packet['subjects']])
        Path(a.output).write_text(json.dumps(value,indent=2),encoding='utf-8')
    elif a.artifact:
        print('Prepared blind review packet:',prepare(a.artifact,a.output))
    else:p.error('Supply --artifact to prepare, or --packet --review-a --review-b to validate completed independent forms')
