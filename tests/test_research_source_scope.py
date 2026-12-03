"""Framework boundary fixtures; do not count these as actual Agent runs."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import sys

import pytest

from integrations.career.evidence import Evidence
from integrations.external.service import _execute_recorded
from test_research_scoring import snapshot


@pytest.mark.parametrize('variant',['features_only','online','online_search'])
async def test_reported_source_scope_matches_actual_framework_inputs(tmp_path,snapshot,monkeypatch,variant):
    received={}
    class FakeResearcher:
        def __init__(self,**kwargs):
            received.update(kwargs);self.context=[];self.research_costs=0
            self.scraper_manager=SimpleNamespace(worker_pool=SimpleNamespace(executor=ThreadPoolExecutor(1)))
        async def conduct_research(self):pass
        async def write_report(self):return 'Framework contract fixture'
        def get_research_sources(self):return []
    monkeypatch.setitem(sys.modules,'gpt_researcher',SimpleNamespace(GPTResearcher=FakeResearcher))
    monkeypatch.setenv('OPENAI_MODEL','fixture')
    root=tmp_path/'attempts';root.mkdir()
    evidence=Evidence('00-'+'a'*32+'-'+'b'*16+'-01')
    response=await _execute_recorded('researcher',{'input':{'task':'Query','source_variant':variant}},root,snapshot,evidence)
    runtime=response['runtime']
    assert runtime['research_worker_pool_closed'] is True
    if variant=='features_only':
        assert len(received['documents'])==len(runtime['input_sources'])==1
    else:
        assert received['documents'] is None
        if variant=='online_search':
            assert runtime['input_sources']==[] and received['source_urls'] is None
            assert runtime['mode']=='live_domain_search'
        else:
            assert all(s['source_type']=='configured_online_seed_not_fetch_confirmation' for s in runtime['input_sources'])
