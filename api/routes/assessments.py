import os

from fastapi import APIRouter, BackgroundTasks, HTTPException

from api.schemas.assessment import AssessmentSummary, CreateAssessmentRequest
from coordinator.agent import Coordinator
from sandbox.policies import TargetManifest
from storage.database import get_session
from storage.models import Finding, Job

router = APIRouter(prefix="/assessments", tags=["assessments"])

MANIFEST_PATH = os.path.join("targets", "juice-shop", "manifest.yaml")


def _run_assessment(job_id: str) -> None:
    manifest = TargetManifest.load(MANIFEST_PATH)
    base_url = os.environ.get("JUICE_SHOP_BASE_URL", "http://localhost:3000")

    with get_session() as session:
        job = session.get(Job, job_id)
        if job is None:
            return
        coordinator = Coordinator(session, job=job, manifest=manifest, base_url=base_url)
        report = coordinator.run()
        job.state = "DONE"
        session.add(job)
        session.commit()
        # stopped_reason is only known here; stash it on the job row via state text
        job.state = f"DONE:{report.stopped_reason}"
        session.add(job)


@router.post("", response_model=AssessmentSummary)
def create_assessment(req: CreateAssessmentRequest, background_tasks: BackgroundTasks) -> AssessmentSummary:
    with get_session() as session:
        job = Job(target_id=req.target_id, state="INITIALIZE")
        session.add(job)
        session.flush()
        job_id = job.id

    background_tasks.add_task(_run_assessment, job_id)

    with get_session() as session:
        job = session.get(Job, job_id)
        return AssessmentSummary(
            job_id=job.id, state=job.state, tool_calls=0, retries=0, findings=[]
        )


@router.get("/{job_id}", response_model=AssessmentSummary)
def get_assessment(job_id: str) -> AssessmentSummary:
    with get_session() as session:
        job = session.get(Job, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")

        findings = session.query(Finding).filter(Finding.job_id == job_id).all()
        return AssessmentSummary(
            job_id=job.id,
            state=job.state,
            tool_calls=job.tool_calls,
            retries=job.retries,
            findings=[
                {
                    "id": f.id,
                    "category": f.category,
                    "hypothesis": f.hypothesis,
                    "status": f.status,
                    "validation_detail": f.validation_detail,
                }
                for f in findings
            ],
        )
