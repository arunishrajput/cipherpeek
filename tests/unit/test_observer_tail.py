"""Task 2.7: `observer tail` formatting."""

from cipherpeek.observer.tail import format_message


def test_hello_and_segments() -> None:
    assert format_message(
        {"type": "hello", "source": "live", "segmenter_version": "1-ab"}, False
    ) == ["connected: source=live segmenter=1-ab"]
    (start,) = format_message({"type": "segment_start", "seg_id": 3, "t": 0.0}, False)
    assert start.endswith(">> segment 3 start")
    (end,) = format_message(
        {
            "type": "segment_end",
            "seg_id": 3,
            "kept": True,
            "start_t": 0.0,
            "n_packets": 107,
            "bytes_out": 807,
            "bytes_in": 130213,
            "duration_s": 1.8164,
            "cap_hit": False,
            "end_reason": "gap",
        },
        False,
    )
    assert end.endswith("<< segment 3 end: kept, 107 pkts, out 807 B, in 130213 B, 1.82 s, gap")


def test_packets_summary_and_detail() -> None:
    msg = {"type": "packets", "events": [[1.0, 1, 45], [1.1, -1, 1448], [1.2, -1, 33]]}
    (summary,) = format_message(msg, packets=False)
    assert summary.endswith("3 pkts (out 1, in 2, 1526 B)")
    detail = format_message(msg, packets=True)
    assert len(detail) == 3
    assert detail[0].endswith("out     45 B") and detail[1].endswith(" in   1448 B")


def test_predictions_and_control_messages() -> None:
    msg = {
        "type": "prediction",
        "source": "live",
        "seg_id": 7,
        "stage": "early",
        "n_packets": 50,
        "top3": [{"label": "wikipedia", "p": 0.91}, {"label": "go", "p": 0.04}],
        "unknown": False,
        "threshold": 0.48,
        "latency_ms": 9.87,
        "algo": "rf",
    }
    (line,) = format_message(msg, False)
    assert line.startswith("[live] seg 7 EARLY -> wikipedia")
    assert "wikipedia 0.91 | go 0.04" in line and "9.9 ms" in line
    (unk,) = format_message({**msg, "unknown": True, "stage": "final", "cutoff_lag_ms": 310}, False)
    assert "FINAL UNKNOWN" in unk and "cutoff +310 ms" in unk
    (rep,) = format_message(
        {"type": "segment_start", "seg_id": 1, "t": 4.5, "source": "replay"}, False
    )
    assert rep.strip().startswith("4.500")  # virtual replay time, not a clock time
    assert format_message({"type": "source", "kind": "replay", "source": "replay"}, False) == [
        "source -> replay"
    ]
