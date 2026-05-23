"""
End-to-end test: sample PDFs → ChromaDB index → RAG retrieve → paper pipeline → PDF.
Run: python scripts/e2e_test.py [--model llama3:8b] [--skip-llm]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def check_ollama() -> tuple[bool, list[str]]:
    import requests
    from app.config import OLLAMA_URL

    try:
        resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        if resp.ok:
            models = [m["name"] for m in resp.json().get("models", [])]
            return True, models
    except Exception:
        pass
    return False, []


def run_index_tests() -> dict:
    from scripts.create_sample_pdfs import main as create_samples
    from app.rag.indexer import build_index, get_index_stats, retrieve

    print("\n=== Step 1: Create sample PDFs ===")
    create_samples()

    print("\n=== Step 2: Build ChromaDB index ===")
    result = build_index()
    stats = get_index_stats()
    print(f"Index result: {result}")
    print(f"Index stats: {stats}")

    assert stats["chunk_count"] > 0, "Expected chunks in index"

    print("\n=== Step 3: Test RAG retrieval ===")
    passages = retrieve("transformer attention efficiency GPU", k=3)
    assert len(passages) > 0, "Expected retrieval results"
    print(f"Retrieved {len(passages)} passages")
    for i, p in enumerate(passages, 1):
        src = p["metadata"].get("source", "?")
        print(f"  [{i}] {src}: {p['text'][:80]}...")

    return {"index": result, "stats": stats, "retrieval_ok": True}


def run_pipeline_test(model: str) -> dict:
    from app.pdf.generator import generate_paper_pdf
    from app.pipeline.paper_pipeline import run_paper_pipeline

    topic = "Efficient transformer architectures for edge deployment"
    print(f"\n=== Step 4: Run paper pipeline (model={model}) ===")
    print("This may take 10-20 minutes depending on hardware...")

    result = run_paper_pipeline(topic, model, field="cs", on_progress=lambda e: print(f"  [{e.get('progress','?')}%] {e.get('message','')}"))
    assert result.get("success"), "Pipeline should succeed"
    assert result.get("final_paper"), "Should produce final paper"
    assert len(result.get("steps", [])) >= 4, "Should have 4+ pipeline steps"

    print(f"\nPipeline completed in {result['total_execution_time']}s")
    print(f"Steps: {len(result['steps'])}")
    print(f"Sources: {result.get('sources', [])}")
    print(f"Final paper length: {len(result['final_paper'])} chars")

    print("\n=== Step 5: Generate PDF ===")
    pdf_path = generate_paper_pdf(result["final_paper"], topic, filename="e2e_test_paper.pdf")
    assert pdf_path.exists(), "PDF should exist"
    print(f"PDF created: {pdf_path} ({pdf_path.stat().st_size} bytes)")

    report_path = ROOT / "data" / "output" / "e2e_test_report.json"
    report_path.write_text(json.dumps({
        "topic": topic,
        "model": model,
        "success": result["success"],
        "total_execution_time": result["total_execution_time"],
        "steps": [s.get("name", s.get("agent")) for s in result["steps"]],
        "sources": result.get("sources"),
        "pdf": str(pdf_path),
        "paper_preview": result["final_paper"][:500],
    }, indent=2), encoding="utf-8")
    print(f"Report saved: {report_path}")

    return result


def main():
    parser = argparse.ArgumentParser(description="E2E test for paper writer")
    parser.add_argument("--model", default=None, help="Ollama model (auto-detect if omitted)")
    parser.add_argument("--skip-llm", action="store_true", help="Only test indexing/RAG, skip LLM pipeline")
    args = parser.parse_args()

    print("=" * 60)
    print("OFFLINE PAPER WRITER — E2E TEST")
    print("=" * 60)

    index_result = run_index_tests()
    print("\n[PASS] Indexing and RAG retrieval")

    if args.skip_llm:
        print("\n--skip-llm: Skipping LLM pipeline test")
        print("\n=== E2E TEST PASSED (index + RAG only) ===")
        return 0

    ollama_ok, models = check_ollama()
    if not ollama_ok:
        print("\n[FAIL] Ollama not reachable at localhost:11434")
        print("  Start with: ollama serve")
        print("  Re-run without --skip-llm after Ollama is up")
        return 1

    model = args.model
    if not model:
        preferred = ["llama3:8b", "llama3", "deepseek-r1:14b", "qwen3:14b"]
        for p in preferred:
            match = next((m for m in models if p in m), None)
            if match:
                model = match
                break
        model = model or models[0]
    print(f"\nUsing Ollama model: {model} (available: {models})")

    run_pipeline_test(model)
    print("\n=== E2E TEST PASSED (full pipeline) ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
