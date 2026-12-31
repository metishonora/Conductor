"""Local offline acceptance. Print fixed case IDs only, never workspace data or tracebacks."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from phase24 import exercise
from test_console import DeskTests
from test_progress import Events
from test_recovery import Recovery
from test_windows import WindowsChecks

CASES = {
    "W1": [
        WindowsChecks("test_arguments_and_stdin"),
        WindowsChecks("test_helper_denied_before_prompt"),
        Events("test_both_pipes_drained_with_large_input_and_no_early_report"),
    ],
    "W2": [
        WindowsChecks("test_job_denial_does_not_start_cli"),
        WindowsChecks("test_stop_one_wrapper_after_leader_exit"),
        Events("test_timeout_after_wrapper_exited_with_a_child_holding_the_pipes"),
        Events("test_stream_timeout_while_child_does_not_read_stdin"),
    ],
    "W3": [
        WindowsChecks("test_retry_only_file_move"),
        WindowsChecks("test_transient_lock"),
        WindowsChecks("test_persistent_lock"),
        WindowsChecks("test_intervening_edit_during_retry"),
    ],
    "W4": [
        Recovery("test_crash_between_rename_and_place_restores_original"),
        Recovery("test_crash_after_first_file_reports_partial_and_no_auto_retry"),
        Recovery("test_crash_after_publication_recovers_only_verified_record"),
    ],
    "W5": [
        DeskTests("test_restart_holds_queue_and_interrupts_chat"),
        Events("test_parallel_visible_before_exit_stop_reopen_resume"),
        Events("test_fresh_handoff_and_non_streaming_adapter_do_not_invent_progress"),
    ],
    "W6": [WindowsChecks("test_native_windows_handles")],
}


def main():
    ok = True
    for code, tests in CASES.items():
        result = unittest.TestResult()
        unittest.TestSuite(tests).run(result)
        ok &= result.wasSuccessful()
        label = "X" if not result.wasSuccessful() else "SKIP (Windows)" if result.skipped else "O"
        print(code, label, flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix="conductor-24-") as tmp:
            for item in exercise(Path(tmp).resolve() / "한글 시험 폴더", None):
                print(item, "O", flush=True)
    except Exception:  # noqa: BLE001 - only the case ID may leave the test boundary
        print("2.4 X")
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
