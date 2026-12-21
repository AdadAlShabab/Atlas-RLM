from atlas.evidence.ledger import CoverageLedger


def test_ledger_reconciles_and_reports_gaps():
    ledger = CoverageLedger({"sources": ["contracts"]})
    ledger.record("A", "1", 0, 100, "read_slice")
    ledger.record("A", "1", 50, 100, "grep")
    ledger.record("B", "2", 0, 40, "outline")
    report = ledger.report([
        {"doc_id": "A", "chars": 100},
        {"doc_id": "B", "chars": 100},
        {"doc_id": "C", "chars": 100},
    ])
    assert report["examined_docs"] == 2
    assert report["missing_docs"] == ["C"]
    assert report["complete"] is False
    assert report["per_doc"][0]["covered_chars"] == 100
    assert report["per_doc"][1]["coverage"] == 0.4
    assert "not examined" in report["skipped"]["C"]
