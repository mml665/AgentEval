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
    mapping_raw=json.dumps(mapping,indent=2).encode()
    packet={'label_status':'pending_two_independent_human_reviews','artifact_sha256':hashlib.sha256(Path(artifact).read_bytes()).hexdigest(),'mapping_sha256':hashlib.sha256(mapping_raw).hexdigest(),'subjects':subjects}
    raw=json.dumps(packet,ensure_ascii=False,indent=2).encode()
    (root/'packet.json').write_bytes(raw)
    fingerprint=hashlib.sha256(raw).hexdigest()
    for reviewer in ('A','B'):
        form={'packet_sha256':fingerprint,'reviewer_id':None,'independent_review_attested':False,
              'labels':[{'blind_id':s['blind_id'],'label':None,'rationale':''} for s in subjects]}
        (root/f'reviewer-{reviewer}.json').write_text(json.dumps(form,indent=2),encoding='utf-8')
    # Keep the mapping separate from reviewers and never include Judge scores in packets.
    (root/'mapping.private.json').write_bytes(mapping_raw)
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


def compare_judge(consensus_result,mapping,artifact):
    with gzip.open(artifact,'rt',encoding='utf-8') as stream:runs=json.load(stream)['runs']
    ratings={}
    for run in runs:
        for score in run['results']['items']:
            ratings.setdefault((score['execution_id'],score['batch_id']),[]).append(score)
    groups={}
    for label in consensus_result['consensus']:
        if label['label']=='unknown':continue
        identity=mapping[label['blind_id']]
        for score in ratings.get((identity['execution_id'],identity['grading_batch_id']),[]):
            if score['result']['evaluator_id']!='llm_judge':continue
            count=groups.setdefault(score['instance_id'],{'human_decided':0,'model_decided':0,'agreements':0,'false_positives':0,'misses':0,'unknown_model':0})
            count['human_decided']+=1
            value=score['result']
            if value['grading_status']!='scored' or type(value.get('passed')) is not bool:
                count['unknown_model']+=1;continue
            count['model_decided']+=1
            prediction='passed' if value['passed'] else 'failed'
            if prediction==label['label']:count['agreements']+=1
            elif prediction=='passed':count['false_positives']+=1
            else:count['misses']+=1
    for count in groups.values():
        count['agreement_including_unknown_model']=count['agreements']/count['human_decided'] if count['human_decided'] else None
        count['rating_coverage']=count['model_decided']/count['human_decided'] if count['human_decided'] else None
    return {'human_human':consensus_result,'judge_instances':groups,
            'independence_basis':'Distinct identities and attestations; actual independence requires review-process controls',
            'scope':'Frozen development packet, no model calls or score mutation; disputed/unknown human labels do not become ground truth'}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--artifact');p.add_argument('--output',required=True)
    p.add_argument('--packet');p.add_argument('--review-a');p.add_argument('--review-b')
    p.add_argument('--mapping-private')
    a=p.parse_args()
    if a.packet and a.review_a and a.review_b:
        raw=Path(a.packet).read_bytes();packet=json.loads(raw)
        value=consensus(json.loads(Path(a.review_a).read_text(encoding='utf-8')),json.loads(Path(a.review_b).read_text(encoding='utf-8')),hashlib.sha256(raw).hexdigest(),[s['blind_id'] for s in packet['subjects']])
        if a.mapping_private:
            mapping_raw=Path(a.mapping_private).read_bytes()
            if hashlib.sha256(mapping_raw).hexdigest()!=packet.get('mapping_sha256'):raise ValueError('Private mapping does not match frozen packet')
            if not a.artifact:p.error('--artifact is required for Judge comparison')
            if hashlib.sha256(Path(a.artifact).read_bytes()).hexdigest()!=packet.get('artifact_sha256'):raise ValueError('Judge artifact does not match frozen review packet')
            value=compare_judge(value,json.loads(mapping_raw),a.artifact)
        Path(a.output).write_text(json.dumps(value,indent=2),encoding='utf-8')
    elif a.artifact:
        print('Prepared blind review packet:',prepare(a.artifact,a.output))
    else:p.error('Supply --artifact to prepare, or --packet --review-a --review-b to validate completed independent forms')
