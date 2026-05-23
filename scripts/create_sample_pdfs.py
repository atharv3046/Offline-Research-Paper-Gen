"""
Generate sample research PDFs for end-to-end testing.
Run: python scripts/create_sample_pdfs.py
"""

from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT / "data" / "docs"

SAMPLE_PAPERS = {
    "smith2023_transformers.pdf": """
    Smith et al. (2023) proposed EfficientFormer, a sparse attention mechanism
    reducing transformer inference cost by 40% on GPU hardware. Experiments on
    GLUE and SQuAD benchmarks show competitive accuracy with 2x throughput.
    The method uses local window attention combined with global token pooling.
    Limitations include degraded performance on long-document tasks beyond 4K tokens.
    """,
    "jones2024_federated_learning.pdf": """
    Jones and Patel (2024) introduced FedHealth, a federated learning framework
    for privacy-preserving medical diagnosis across hospital networks. Using
    differential privacy with epsilon=1.0, the system achieved 89% accuracy on
    chest X-ray classification while keeping patient data on-premises. The paper
    compares FedAvg, FedProx, and a novel adaptive aggregation strategy.
    Key gap: lack of evaluation on heterogeneous non-IID data distributions.
    """,
    "chen2022_protein_folding.pdf": """
    Chen et al. (2022) developed DeepFold-Lite, a lightweight graph neural network
    for protein secondary structure prediction. On the CB513 dataset, the model
    reached Q3 accuracy of 78.2% with 10x fewer parameters than AlphaFold-lite
    baselines. Ablation studies show edge features from contact maps are critical.
    The authors note poor generalization to membrane proteins remains unresolved.
    """,
}


def create_pdf(filename: str, content: str) -> Path:
    path = SAMPLES_DIR / filename
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"<b>{filename.replace('.pdf', '').replace('_', ' ').title()}</b>", styles["Title"]),
        Spacer(1, 12),
    ]
    for para in content.strip().split("\n"):
        para = para.strip()
        if para:
            story.append(Paragraph(para, styles["Normal"]))
            story.append(Spacer(1, 8))

    SimpleDocTemplate(str(path), pagesize=letter).build(story)
    return path


def main():
    created = []
    for name, text in SAMPLE_PAPERS.items():
        p = create_pdf(name, text)
        created.append(p)
        print(f"Created: {p} ({p.stat().st_size} bytes)")
    print(f"\n{len(created)} sample PDFs ready in {SAMPLES_DIR}")


if __name__ == "__main__":
    main()
