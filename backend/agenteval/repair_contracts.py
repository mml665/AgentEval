from typing import Any, Literal
from pydantic import Field
from agenteval.contracts import Contract


class ReviewSave(Contract):
    grading_batch_id: str
    expected_revision: int = Field(default=0, ge=0)
    request_key: str = Field(min_length=16,max_length=100)
    status: Literal['draft','submitted'] = 'draft'
    verdict: Literal['','passed','failed','unknown'] = ''
    reason: str = Field(default='',max_length=4000)
    category: str = Field(default='待确认',max_length=100)
    origin: Literal['user_ui','development_automation'] = 'user_ui'
    review_type: Literal['opinion','arbitration'] = 'opinion'
    parent_review_ids: list[str] = Field(default_factory=list,max_length=10)


class ConfirmIssue(Contract):
    grading_batch_id: str
    review_id: str
    title: str = Field(min_length=1,max_length=180)


class SaveRegressionDraft(Contract):
    grading_batch_id: str
    expected_revision: int = Field(default=0,ge=0)
    title: str = Field(min_length=1,max_length=180)
    expected_behavior: str = Field(default='',max_length=8000)
    expected_confirmed: bool = False
    reuse_source_assertions: bool = False
    expected_output: Any = None
    issue_id: str | None = None


class DraftRevision(Contract):
    expected_revision: int = Field(ge=0)


class DraftRetest(Contract):
    agent_version_id: str
    request_key: str = Field(min_length=16,max_length=100)
    preview_hash: str
    acknowledged: bool = False


class DraftCompare(Contract):
    expected_revision: int = Field(ge=0)
    name: str = Field(default='修复前后对比',min_length=1,max_length=160)
    change_note: str = Field(min_length=8,max_length=4000)


class VerifyRepair(DraftRevision):
    note: str = Field(min_length=8,max_length=4000)
