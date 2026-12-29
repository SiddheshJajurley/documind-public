"""ADR-0076: the API starts, and identifies an upload, without loading the code that reads
documents. Checked in a fresh process, since this one has loaded it already."""

import subprocess
import sys

HEAVY = "('cv2', 'pypdfium2', 'onnxruntime', 'rapidocr', 'documind.extraction.extract',"
HEAVY += " 'documind.pipeline.process', 'documind.jobs.tasks')"


def test_the_api_loads_no_reading_code() -> None:
    code = (
        "import sys\n"
        "from documind.api.app import create_app\n"
        "from documind.config import AppConfig\n"
        "from documind import fingerprint as fp\n"
        "fp.tesseract_identity = lambda: {}\n"
        "config = AppConfig.from_env()\n"
        "create_app(config)\n"
        "config.fingerprint()\n"
        f"print([m for m in {HEAVY} if m in sys.modules])\n"
    )
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "[]"


def test_the_queue_names_the_task_the_worker_runs() -> None:
    """The API queues by name: a renamed task would leave every upload waiting for ever."""
    from documind.jobs import queue, tasks

    assert tasks.process_document.name == queue.PROCESS_DOCUMENT
    assert tasks.process_document.queue == queue.QUEUE
    assert queue.PROCESS_DOCUMENT in queue.job_app.tasks
