import os
import subprocess
import threading
import uuid

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Geolomapper")

_DEFAULT_MODEL = os.getenv("MODEL_PATH", "/models/poles.pt")

# job_id -> {status, progress, error}
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


class ProcessRequest(BaseModel):
    videoPath: str
    outputJsonPath: str
    outputVideoPath: str | None = None
    framesDir: str
    logPath: str
    modelPath: str = _DEFAULT_MODEL
    tracker: str = "botsort"
    confidence: float = 0.5
    frameSkip: int = 1
    inferenceSize: int = 640
    warmupSeconds: int = 2
    bboxPadding: float = 0.1
    jpegQuality: int = 85
    progressEvery: int = 30
    debugMode: bool = False


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/jobs", status_code=202)
def create_job(req: ProcessRequest):
    job_id = str(uuid.uuid4())
    with _lock:
        _jobs[job_id] = {"status": "pending", "progress": 0, "error": None}
    threading.Thread(target=_run_detection, args=(job_id, req), daemon=True).start()
    return {"jobId": job_id}


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"jobId": job_id, **job}


def _run_detection(job_id: str, req: ProcessRequest) -> None:
    with _lock:
        _jobs[job_id]["status"] = "running"

    args = [
        "python", "-u", "track_poles.py",
        "--video",          req.videoPath,
        "--output-json",    req.outputJsonPath,
        "--frames-dir",     req.framesDir,
        "--log",            req.logPath,
        "--model",          req.modelPath,
        "--tracker",        req.tracker,
        "--confidence",     str(req.confidence),
        "--frame-skip",     str(req.frameSkip),
        "--inference-size", str(req.inferenceSize),
        "--warmup-seconds", str(req.warmupSeconds),
        "--bbox-padding",   str(req.bboxPadding),
        "--jpeg-quality",   str(req.jpegQuality),
        "--progress-every", str(req.progressEvery),
        *(["--output-video", req.outputVideoPath] if req.outputVideoPath else []),
        *(["--debug"] if req.debugMode else []),
    ]

    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    for line in proc.stdout:
        if line.startswith("PROGRESS:"):
            try:
                progress = int(line.split(":")[1].strip())
                with _lock:
                    _jobs[job_id]["progress"] = progress
            except ValueError:
                pass

    stderr_output = proc.stderr.read()
    proc.wait()

    with _lock:
        if proc.returncode == 0:
            _jobs[job_id]["status"] = "done"
            _jobs[job_id]["progress"] = 100
        else:
            _jobs[job_id]["status"] = "failed"
            _jobs[job_id]["error"] = stderr_output[-500:] if stderr_output else f"exit={proc.returncode}"
