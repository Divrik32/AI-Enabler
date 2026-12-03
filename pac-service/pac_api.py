from pac_report_parser import parse_pac_report

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
from pathlib import Path
from uuid import uuid4
from threading import Lock
import subprocess
import threading
import sys
import logging
import time
import psutil
import pymupdf
import json
import re


import os
import secrets
from fastapi import Request
from fastapi.responses import JSONResponse

app = FastAPI(
    title="Enablr AI - Document Accessibility Service",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)

PAC_API_TOKEN = os.environ.get("PAC_API_TOKEN", "")

if not PAC_API_TOKEN:
    raise RuntimeError("PAC_API_TOKEN is not configured")


@app.middleware("http")
async def verify_api_token(request: Request, call_next):

    provided_token = request.headers.get("X-PAC-Token", "")

    if not secrets.compare_digest(
        provided_token.encode("utf-8"),
        PAC_API_TOKEN.encode("utf-8")
    ):
        return JSONResponse(
            status_code=401,
            content={"detail": "Unauthorized"}
        )

    return await call_next(request)
BASE_DIR = Path(__file__).resolve().parent
UPLOADS_DIR = BASE_DIR / "uploads"
REPORTS_DIR = BASE_DIR / "reports"

UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

MAX_FILE_SIZE = 50 * 1024 * 1024
pac_lock = Lock()
SCAN_BUDGET_SECONDS = 1500
WORKER_TIMEOUT_SECONDS = 900
TEMP_MAX_AGE_SECONDS = 24 * 60 * 60

logger = logging.getLogger("pac-api")

def remove_temp(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove temporary file: %s", path.name)


def cleanup_stale_temp():
    # Called only under the single-worker scan lock. Preserve saved reports.
    cutoff = time.time() - TEMP_MAX_AGE_SECONDS
    for directory, pattern in (
        (UPLOADS_DIR, r"[a-f0-9]{32}\.pdf"),
        (REPORTS_DIR, r"[a-f0-9]{32}_details\.json"),
    ):
        for path in directory.iterdir():
            try:
                if (re.fullmatch(pattern, path.name) and not path.is_symlink()
                        and path.is_file() and path.stat().st_mtime < cutoff):
                    remove_temp(path)
            except OSError:
                logger.warning("Temporary file inspection failed: %s", path.name)


def run_worker_live(command, cwd, timeout):

    process = subprocess.Popen(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1
    )

    lines = []

    def read_output():
        for line in process.stdout:
            lines.append(line)
            print(line.rstrip(), flush=True)

    reader = threading.Thread(
        target=read_output,
        daemon=True
    )

    reader.start()

    try:
        process.wait(timeout=timeout)

    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        reader.join(timeout=5)
        raise

    reader.join(timeout=5)

    return subprocess.CompletedProcess(
        args=command,
        returncode=process.returncode,
        stdout="".join(lines),
        stderr=""
    )


def close_pac():
    print("Checking existing PAC processes...", flush=True)

    processes = []

    for process in psutil.process_iter(["name"]):
        try:
            if (process.info["name"] or "").lower() == "pac.exe":
                processes.append(process)

        except psutil.NoSuchProcess:
            continue

    if not processes:
        print("PAC is already closed.", flush=True)
        return

    for process in processes:
        try:
            print(
                f"Closing PAC process: {process.pid}",
                flush=True
            )

            process.terminate()

        except psutil.NoSuchProcess:
            pass

    gone, alive = psutil.wait_procs(
        processes,
        timeout=10
    )

    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass

    gone, alive = psutil.wait_procs(
        alive,
        timeout=10
    )

    if alive:
        raise RuntimeError(
            "Could not close all PAC processes."
        )

    time.sleep(2)

    print("PAC closed successfully.", flush=True)


@app.get("/health")
def health():
    return {
        "status": "UP",
        "service": "Document Accessibility Service",
        "busy": pac_lock.locked()
    }


@app.post("/api/pac/check")
def check_pdf(file: UploadFile = File(...)):

    original_name = file.filename or "document.pdf"

    if not original_name.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported."
        )

    if not pac_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="Another document is being scanned. Please try again shortly."
        )

    job_id = uuid4().hex
    pdf_path = UPLOADS_DIR / f"{job_id}.pdf"
    details_path = REPORTS_DIR / f"{job_id}_details.json"

    keep_report = None
    deadline = time.monotonic() + SCAN_BUDGET_SECONDS
    try:
        cleanup_stale_temp()
        total_size = 0

        with pdf_path.open("wb") as output:
            while chunk := file.file.read(1024 * 1024):

                total_size += len(chunk)

                if total_size > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="Maximum file size is 50 MB."
                    )

                output.write(chunk)

        try:
            with pymupdf.open(str(pdf_path)) as document:
                if not document.is_pdf:
                    raise ValueError("Invalid PDF")

                if document.needs_pass:
                    raise ValueError("Password protected PDF")

                if document.page_count == 0:
                    raise ValueError("Empty PDF")

        except Exception:
            raise HTTPException(
                status_code=400,
                detail="Invalid or password-protected PDF."
            )
        close_pac()
        worker_code = """
import sys
import json
import traceback
from pathlib import Path

from pac_automation import (
    open_pdf,
    export_pdf_report,
    open_detailed_results
)

pdf_path = Path(sys.argv[1])

details_path = (
    pdf_path.parent.parent
    / "reports"
    / f"{pdf_path.stem}_details.json"
)

pac = open_pdf(pdf_path)

report_path = export_pdf_report(pac, pdf_path)

print("REPORT_PATH=" + str(report_path), flush=True)

try:
    from pac_detailed_extractor import extract_detailed_results

    open_detailed_results(pac)

    details = extract_detailed_results()

    details_path.write_text(
        json.dumps(
            details,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    print("DETAILS_PATH=" + str(details_path), flush=True)

except Exception:
    print("Detailed extraction failed.", flush=True)
    traceback.print_exc()
"""

        MAX_ATTEMPTS = 3

        for attempt in range(1, MAX_ATTEMPTS + 1):

            print(
                f"PAC automation attempt {attempt}/{MAX_ATTEMPTS}",
                flush=True
            )

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise HTTPException(status_code=504, detail="Accessibility scan timed out.")
            remove_temp(details_path)
            result = run_worker_live(
                [
                    sys.executable,
                    "-u",
                    "-c",
                    worker_code,
                    str(pdf_path)
                ],
                cwd=str(BASE_DIR),
                timeout=min(WORKER_TIMEOUT_SECONDS, remaining)
            )

            if result.returncode == 0:
                print("PAC automation successful.", flush=True)
                break

            print(result.stdout, flush=True)
            print(result.stderr, flush=True)

            if attempt < MAX_ATTEMPTS:
                print(
                    "PAC automation failed. Retrying with fresh PAC...",
                    flush=True
                )

                close_pac()
                time.sleep(3)


        if result.returncode != 0:
            logger.error(result.stderr)

            raise HTTPException(
                status_code=500,
                detail="Accessibility scan failed. Please try again."
            )

        report_path = None

        for line in result.stdout.splitlines():
            if line.startswith("REPORT_PATH="):
                report_path = Path(
                    line.split("=", 1)[1].strip()
                ).resolve()

        if (
            report_path is None
            or not report_path.is_file()
            or report_path.parent != REPORTS_DIR.resolve()
        ):
            raise HTTPException(
                status_code=500,
                detail="Accessibility report was not generated."
            )

        accessibility_result = parse_pac_report(report_path)
        accessibility_result["document"]["filename"] = original_name

        accessibility_result["detailedResults"] = []
        accessibility_result["detailsAvailable"] = False
        accessibility_result["detailsComplete"] = False
        accessibility_result["detailedRowCount"] = 0
        accessibility_result["evidenceTraversalComplete"] = False
        accessibility_result["scanStatus"] = "PARTIAL"

        if details_path.is_file():
            try:
                details = json.loads(
                    details_path.read_text(encoding="utf-8")
                )

                accessibility_result["detailedResults"] = (
                    details.get("tree", [])
                )

                accessibility_result["detailsAvailable"] = bool(
                    details.get("tree")
                )

                accessibility_result["detailedRowCount"] = (
                    details.get("totalRows", 0)
                )

                accessibility_result["detailsComplete"] = bool(
                    accessibility_result["detailsAvailable"] and details.get("treeComplete") is True
                )
                for key in ("evidenceCandidateCount", "evidenceAttemptedCount", "evidenceCount", "evidenceUnattemptedIndices", "evidenceTraversalComplete"):
                    accessibility_result[key] = details.get(key)
                if accessibility_result["detailsComplete"] and details.get("evidenceTraversalComplete") is True:
                    accessibility_result["scanStatus"] = "COMPLETE"
            except Exception:
                logger.exception("Could not read detailed results")


        report_size = report_path.stat().st_size
        keep_report = report_path
        return {
            "accessibility": accessibility_result,
            "success": True,
            "jobId": job_id,
            "filename": original_name,
            "reportFilename": report_path.name,
            "reportSize": report_size,
            "downloadUrl": (
                f"/api/pac/report/{report_path.name}"
            ),
            "scanStatus": accessibility_result["scanStatus"],
            "message": ("Accessibility scan completed." if accessibility_result["scanStatus"] == "COMPLETE" else "Summary report available; detailed extraction is incomplete.")
        }

    except HTTPException:
        raise

    except subprocess.TimeoutExpired as exc:
        logger.error("Worker timeout. Output: %s", exc.stdout)
        logger.error("Worker errors: %s", exc.stderr)
        raise HTTPException(
            status_code=504,
            detail="Accessibility scan timed out."
        )

    except Exception:
        logger.exception("PAC processing failed")

        raise HTTPException(
            status_code=500,
            detail="Accessibility scan failed."
        )

    finally:
        try:
            try:
                close_pac()
            except Exception:
                logger.exception("PAC cleanup failed")

            try:
                file.file.close()
            except Exception:
                logger.exception("Upload close failed")
            remove_temp(pdf_path)
            remove_temp(details_path)
            # Only remove generated reports belonging to this exact job.
            for path in REPORTS_DIR.glob(f"{job_id}_PAC_UA_Report_*.pdf"):
                if path != keep_report and not path.is_symlink():
                    remove_temp(path)

        finally:
            pac_lock.release()


@app.get("/api/pac/report/{report_name}")
def download_report(report_name: str):

    report_path = (REPORTS_DIR / report_name).resolve()

    if (
        report_path.parent != REPORTS_DIR.resolve()
        or report_path.suffix.lower() != ".pdf"
        or not report_path.is_file()
    ):
        raise HTTPException(
            status_code=404,
            detail="Report not found."
        )

    return FileResponse(
        path=report_path,
        media_type="application/pdf",
        filename=report_path.name
    )
