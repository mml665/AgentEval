"""The prototype must preserve its published real-execution provenance."""
import json
from pathlib import Path


def test_career_prototype_fixture_matches_published_diagnostic_evidence():
    fixture = json.loads(Path('frontend/src/careerJourneyEvidence.json').read_text(encoding='utf-8'))
    original = json.loads(Path('docs/acceptance/2026-12-02/hybrid-summary.json').read_text(encoding='utf-8'))
    raw = next(row for row in original['local_artifacts'] if row['path'].endswith('pilot-hybrid-01/report.json'))
    assert fixture['raw_report_sha256'] == raw['sha256']
    assert fixture['platform_revision'] == original['platform_revision']
    for row in fixture['experiments']:
        source = next(x for x in original['experiments'] if x['run_id'] == row['run_id'])
        assert row['batch_id'] == source['grading_batch_id']
        assert row['execution_id'] == source['trials'][0]['execution_id']
        assert row['case_key'] == source['trials'][0]['case_key']
        assert row['verdict'] == source['trials'][0]['verdict']
        assert row['score'] == source['scores'][0]['score']
        assert row['runtime'] == source['trials'][0]['runtime']
        assert len(row['spans']) == source['trials'][0]['span_count']
        assert json.loads(row['spans'][0]['events'][0]['attributes']['value']) == row['input']
    baseline, candidate = fixture['experiments']
    assert baseline['input'] == candidate['input']
    assert baseline['benchmark_hash'] == candidate['benchmark_hash']
    assert baseline['profile_hash'] == candidate['profile_hash']
    assert baseline['documents'] == []
    assert candidate['documents'] == [{'id': 'fastapi-features.md'}]
