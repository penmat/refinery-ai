import pytest


def test_progress_observers_are_scoped_and_restored_after_failure():
    from refinery_ai.progress import capture_progress, report_progress

    outer, inner = [], []
    report_progress("No observer")
    with capture_progress(outer.append):
        report_progress("Outer")
        with pytest.raises(RuntimeError), capture_progress(inner.append):
            report_progress("Inner")
            raise RuntimeError("failed")
        report_progress("Restored")
    report_progress("No observer again")
    assert outer == ["Outer", "Restored"]
    assert inner == ["Inner"]
