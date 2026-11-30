import pytest
from app.domain.policy import authorize
from app.domain.errors import DomainError
from app.main import Complete
from uuid import uuid4

def test_finish_requires_attempt_ownership_for_operator():
    authorize('finish','operator',is_attempt_performer=True)
    with pytest.raises(DomainError): authorize('finish','operator',is_attempt_performer=False)

def test_completion_contract_preserves_operator_values():
    token=uuid4()
    p=Complete(selection_id=token,cycles=8,captured_minutes=4)
    assert p.selection_id==token and p.cycles==8 and p.captured_minutes==4
