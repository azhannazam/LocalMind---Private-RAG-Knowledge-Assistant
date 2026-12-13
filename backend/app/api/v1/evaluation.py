from fastapi import APIRouter

from app.api.deps import Admin, Services
from app.schemas.admin import EvalRunDetail, EvalRunList, EvalRunOut, EvaluationIn
from app.schemas.common import RecordId

router = APIRouter(prefix="/evaluation/runs", tags=["evaluation"])


@router.post("", status_code=202, response_model=EvalRunOut)
def start_run(body: EvaluationIn, user: Admin, services: Services) -> EvalRunOut:
    return services.evaluation.start(user, body)


@router.get("")
def list_runs(_: Admin, services: Services) -> EvalRunList:
    return services.evaluation.list_all()


@router.get("/{run_id}")
def get_run(run_id: RecordId, _: Admin, services: Services) -> EvalRunDetail:
    return services.evaluation.get(run_id)
