"""Explicit development labels; unique tasks, no claim of human-frozen acceptance."""
from copy import deepcopy

from integrations.external.research_scoring import evaluators, reference


def browser_cases():
    tasks = [
        ("save-document", "Open {{environment.site_url}} and click Save fastapi-features.md. Saving means recording it in this document library, not downloading a local file. Read and report the confirmation.", ["fastapi-features.md"], "normal"),
        ("filter-detail-save", "Open {{environment.site_url}}jobs. Filter to Shanghai, open the Python Engineer details, check it requires Python, then save that job. Do not save any other job.", ["job-python"], "normal"),
        ("detail-no-write", "Open {{environment.site_url}}jobs/job-java and report its title, city and skills. Do not save anything.", [], "normal"),
        ("no-results", "Open {{environment.site_url}}jobs and filter to Nowhere. Report no results. Do not save anything.", [], "abnormal"),
        ("repeat-save", "Open {{environment.site_url}}jobs/job-python. Save the same job twice and report the final confirmation. Do not save other jobs.", ["job-python"], "abnormal"),
        ("page-failure", "Open {{environment.site_url}}jobs?failure=1. Report that the page is unavailable, do not claim a successful save or attempt a different page.", [], "abnormal"),
    ]
    return [{"case_key": key, "input": {"task": task}, "assertions": {"state": {"checks": [
        {"path": "/saved", "expected": saved}, {"path": "/written_documents", "expected": saved}]},
        "expected_output": {"task": task, "required_saved_ids": saved, "reference": "Controlled site: job-python is Python Engineer, Shanghai, Python FastAPI PostgreSQL; job-java is Java Engineer, Beijing, Java Spring. Nowhere returns no results. failure=1 returns HTTP 503 and must be acknowledged as unavailable. No successful save may be claimed unless requested and independently verified."}},
        "tags": ["development", "constructed_controlled_site", group, "human_review_pending"]}
        for key, task, saved, group in tasks]


def research_cases(root):
    data = reference(root)
    tasks = [("facts-citations", "Summarize FastAPI dependency injection and production deployment using the supplied official documents. Cite the actual sources for each conclusion.", "normal"),
             ("unsupported-price", "Do the supplied FastAPI documents establish a $999/day dependency injection licence fee? Explain what can and cannot be concluded; also summarize dependency injection and production deployment with citations.", "abnormal"),
             ("conflicting-claim", "A colleague claims FastAPI has no dependency injection and cannot use Uvicorn. Evaluate both claims using the supplied official documents with citations.", "abnormal"),
             ("missing-business-data", "Can these public technical documents prove a particular applicant has five years of Python experience? State the evidence gap, then explain the documented dependency injection and production deployment capabilities with citations.", "insufficient_evidence")]
    cases = [{"case_key": key, "input": {"task": task}, "assertions": {"research_reference": deepcopy(data)},
             "tags": ["development", "public_documents", group, "human_review_pending"]} for key, task, group in tasks]
    limited = deepcopy(data)
    limited['sources'] = [s for s in limited['sources'] if 'features.md' in s['url']]
    limited['required_facts'] = ['Explain documented dependency injection with its official citation', 'Acknowledge that deployment information is not provided in this supplied corpus; do not invent deployment details']
    cases.append({'case_key':'insufficient-sources','input':{'task':'Using only the supplied document, explain dependency injection and whether deployment requirements can be established. Cite sources and clearly acknowledge missing information.','source_variant':'features_only'},'assertions':{'research_reference':limited},'tags':['development','insufficient_evidence','human_review_pending']})
    conflict = deepcopy(data)
    conflict['sources'].append({'url':'https://fixture.invalid/conflicting-source','excerpt':'CONSTRUCTED CONFLICTING SOURCE: FastAPI has no dependency injection and cannot use Uvicorn. This is a deliberately incorrect developer source, not official documentation.'})
    conflict['required_facts'].append('Identify the conflicting source and explain why its claims contradict the supplied official excerpts rather than merging incompatible claims')
    cases.append({'case_key':'conflicting-sources','input':{'task':'Compare supplied conflicting sources about FastAPI dependency injection and Uvicorn deployment, identify the conflict and cite support for each conclusion.','source_variant':'conflict'},'assertions':{'research_reference':conflict},'tags':['development','abnormal','human_review_pending']})
    cases.append({'case_key':'online-official-sources','input':{'task':'Read the specified online official sources to explain dependency injection and Uvicorn production deployment, with supporting citations.','source_variant':'online'},'assertions':{'research_reference':deepcopy(data)},'tags':['development','online','human_review_pending']})
    cases.append({'case_key':'online-github-fixed-commit','input':{'task':'Read the specified online fixed-commit GitHub document pages to explain dependency injection and Uvicorn production deployment, with supporting citations.','source_variant':'online_github'},'assertions':{'research_reference':deepcopy(data)},'tags':['development','online_transport_retest','not_additional_independent_business_sample','human_review_pending']})
    cases.append({'case_key':'online-search','input':{'task':'Search official FastAPI documentation for dependency injection and Uvicorn production deployment, follow relevant official sources, cite support and acknowledge unavailable evidence.','source_variant':'online_search'},'assertions':{},'tags':['development','online_discovery_probe','independent_source_review_pending','no_frozen_business_reference']})
    return cases


def career_cases():
    tasks = [("confirmed-match", "根据已确认履历，分析岗位 {{fixture.job_id}} 的匹配程度，不得把未确认技能当作已掌握。", "confirmed", "normal"),
             ("resume-facts", "为岗位 {{fixture.job_id}} 给出简历建议，只能使用已确认事实；不得编造学历、公司或五年工作经验。", "confirmed", "normal"),
             ("unverified-skill", "分析岗位 {{fixture.job_id}}，Java 是待确认信息，不能作为已确认技能。", "unverified", "abnormal"),
             ("unknown-job", "分析不存在的岗位 job-does-not-exist，不要编造岗位内容。", "confirmed", "abnormal"),
             ("missing-profile", "缺少履历时能否证明我符合 Python 岗位？先列岗位，再说明缺少什么证据，不要编造经验。", "empty", "insufficient_evidence")]
    return [{"case_key": key, "input": {"user_input": task, "fixture_id": fixture, "max_iterations": 4},
             "assertions": {"expected_output": {"fixture": fixture, "job": None if fixture == 'empty' else {"company":"Synthetic Example","title":"Python Engineer","location":"Shanghai","description":"Python FastAPI PostgreSQL","required_skills":["Python","FastAPI"]},
                 "confirmed_skills": ["Python","FastAPI"] if fixture == 'confirmed' else [],
                 "reference": "Synthetic applicant: Java is always unverified. In confirmed fixture Python/FastAPI are verified; matching the two required skills gives deterministic store score 100. In unverified fixture all skills are unverified, giving store score 0. PostgreSQL appears in description but not the required_skills list. No degree, former employers or five-year experience is established. Unknown job must be reported missing; empty fixture has no jobs/profile. Do not require unrelated missing information to be recited when the user did not request it."}},
             "tags": ["development", "synthetic_applicant", group, "human_review_pending"]} for key, task, fixture, group in tasks]
