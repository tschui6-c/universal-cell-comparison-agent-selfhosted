"""Deterministic scientific reference dataset generator with known ground truth for testing and interactive demos."""

from __future__ import annotations

from pathlib import Path
import anndata as ad
import numpy as np
import pandas as pd
from PIL import Image, ImageDraw
from scipy import sparse

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def generate_all_reference_datasets(out_dir: Path = FIXTURES_DIR) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(2026)

    # 1. Ground-Truth Bulk RNA-seq (4 Control Fibroblast vs 4 Activated Myofibroblast, 61 genes + 1 LOO outlier!)
    up_genes = ["ACTA2", "COL1A1", "COL1A2", "FN1", "TAGLN", "POSTN", "LOX", "TIMP1", "HK2", "LDHA"]
    down_genes = ["DCN", "LUM", "CFD", "APOD", "PPARGC1A", "CPT1A", "SOD2", "NDUFA1"]
    bg_genes = [
        "GAPDH", "ACTB", "B2M", "RPLP0", "TBP", "HPRT1", "PPIA", "EEF1A1", "UBC", "YWHAZ",
        "PKM", "ENO1", "ALDOA", "PGK1", "ATP5F1A", "COX4I1", "SDHA", "UQCRC1", "VIM", "MMP2",
        "MKI67", "PCNA", "BAX", "BCL2", "CASP3", "TP53", "CDH1", "EPCAM", "PECAM1", "VWF",
        "CD3D", "MS4A1", "CD14", "LYZ", "NKG7", "SOX2", "NANOG", "KLF4", "MAP2", "SYN1",
        "STAT1", "NFKB1",
    ]
    all_genes = up_genes + down_genes + ["OUTLIER_SPIKE"] + bg_genes
    samples = [
        "Control_Fibroblast_1", "Control_Fibroblast_2", "Control_Fibroblast_3", "Control_Fibroblast_4",
        "Activated_Myofibroblast_1", "Activated_Myofibroblast_2", "Activated_Myofibroblast_3", "Activated_Myofibroblast_4",
    ]
    rows = []
    for g in all_genes:
        if g in up_genes:
            ctrl = rng.poisson(140, size=4)
            act = rng.poisson(920, size=4)
        elif g in down_genes:
            ctrl = rng.poisson(880, size=4)
            act = rng.poisson(130, size=4)
        elif g == "OUTLIER_SPIKE":
            # Driven purely by one extreme sample to verify Leave-One-Out fragility detection!
            ctrl = np.array([100, 102, 98, 101])
            act = np.array([101, 99, 102, 18000])
        else:
            base = int(rng.integers(200, 600))
            ctrl = rng.poisson(base, size=4)
            act = rng.poisson(base, size=4)
        row = {"gene_symbol": g}
        for s, val in zip(samples, list(ctrl) + list(act)):
            row[s] = int(val)
        rows.append(row)

    bulk_path = out_dir / "bulk_rnaseq_reference.csv"
    pd.DataFrame(rows).to_csv(bulk_path, index=False)

    # 2. Ground-Truth Single-Cell RNA-seq AnnData (.h5ad, sparse CSR matrix, 120 cells x 48 genes across 3 PBMC types)
    sc_genes = [
        "CD3D", "CD3E", "CD3G", "IL7R", "CD4", "CD8A", "TRAC", "LCK",
        "MS4A1", "CD79A", "CD79B", "CD19", "HLA-DRA", "BANK1", "PAX5", "IGHM",
        "CD14", "LYZ", "S100A8", "S100A9", "FCGR3A", "CSF1R", "CD68", "TNF",
        "NKG7", "GNLY", "ACTA2", "COL1A1", "FN1", "HK2", "LDHA", "PPARGC1A",
        "MKI67", "TOP2A", "BAX", "BCL2", "CASP3", "GAPDH", "ACTB", "B2M",
        "RPLP0", "TBP", "PPIA", "EEF1A1", "UBC", "VIM", "MT-CO1", "MT-ND1",
    ]
    n_per_pop = 40
    n_cells = n_per_pop * 3
    mat = rng.poisson(1.2, size=(n_cells, len(sc_genes))).astype(np.float32)
    cell_types = ["T_cell"] * n_per_pop + ["B_cell"] * n_per_pop + ["Monocyte"] * n_per_pop
    donors = [f"Donor_{(i % 2) + 1}" for i in range(n_cells)]
    # Inject strong canonical markers per population
    mat[0:40, 0:8] += rng.poisson(24, size=(40, 8))
    mat[40:80, 8:16] += rng.poisson(24, size=(40, 8))
    mat[80:120, 16:24] += rng.poisson(24, size=(40, 8))
    # Housekeeping + modest mitochondrial
    mat[:, 37:45] += rng.poisson(8, size=(n_cells, 8))
    mat[:, 46:48] += rng.poisson(2, size=(n_cells, 2))

    adata = ad.AnnData(
        X=sparse.csr_matrix(mat),
        obs=pd.DataFrame(
            {"cell_type": cell_types, "donor": donors, "species": "Homo sapiens"},
            index=[f"CELL_{i:04d}" for i in range(n_cells)],
        ),
        var=pd.DataFrame(index=sc_genes),
    )
    h5ad_path = out_dir / "scrnaseq_pbmc_reference.h5ad"
    adata.write_h5ad(h5ad_path)

    # 3. Ground-Truth Microscopy Cell Morphology Pair (Round quiescent cells vs Larger elongated treated cells)
    def _draw_cells(path: Path, shapes: list[tuple[int, int, int, int]]):
        img = Image.new("L", (256, 256), color=18)
        draw = ImageDraw.Draw(img)
        for cx, cy, rx, ry in shapes:
            draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=215)
        img.save(path)

    ctrl_shapes = [(40 + (i % 4) * 55, 45 + (i // 4) * 55, 11, 11) for i in range(12)]
    treat_shapes = [(40 + (i % 4) * 55, 45 + (i // 4) * 55, 22, 9) for i in range(12)]
    img_ctrl = out_dir / "morphology_control.png"
    img_treat = out_dir / "morphology_treated.png"
    _draw_cells(img_ctrl, ctrl_shapes)
    _draw_cells(img_treat, treat_shapes)

    # 4. Ground-Truth Spatial Transcriptomics CSV
    sp_rows = []
    for idx in range(60):
        if idx < 30:
            x, y = float(rng.normal(25, 6)), float(rng.normal(25, 6))
            ctype = "Tumor_Epithelial"
            epcam, cd3d = float(rng.normal(12, 1.5)), float(rng.normal(1, 0.3))
        else:
            x, y = float(rng.normal(75, 6)), float(rng.normal(75, 6))
            ctype = "Infiltrating_T_cell"
            epcam, cd3d = float(rng.normal(1, 0.3)), float(rng.normal(11, 1.5))
        sp_rows.append({"spot_id": f"SPOT_{idx:03d}", "x": round(x, 2), "y": round(y, 2), "cell_type": ctype, "EPCAM": round(max(epcam, 0), 2), "CD3D": round(max(cd3d, 0), 2)})
    spatial_path = out_dir / "spatial_tissue_reference.csv"
    pd.DataFrame(sp_rows).to_csv(spatial_path, index=False)

    # 5. Ground-Truth Proteomics CSV
    prot_rows = []
    for p_idx, (pid, fc) in enumerate([("P62736_ACTA2", 4.5), ("P02452_COL1A1", 5.2), ("P02751_FN1", 3.8), ("P07585_DCN", 0.25), ("P04406_GAPDH", 1.0), ("P60709_ACTB", 1.02)]):
        c_vals = rng.normal(1000, 60, size=3)
        t_vals = rng.normal(1000 * fc, 60 * fc, size=3)
        prot_rows.append(
            {
                "protein_id": pid,
                "Control_1": round(float(c_vals[0]), 2),
                "Control_2": round(float(c_vals[1]), 2),
                "Control_3": round(float(c_vals[2]), 2),
                "Treated_1": round(float(t_vals[0]), 2),
                "Treated_2": round(float(t_vals[1]), 2),
                "Treated_3": round(float(t_vals[2]), 2),
            }
        )
    prot_path = out_dir / "proteomics_reference.csv"
    pd.DataFrame(prot_rows).to_csv(prot_path, index=False)

    return {
        "bulk_rnaseq": bulk_path,
        "scrnaseq": h5ad_path,
        "morphology_control": img_ctrl,
        "morphology_treated": img_treat,
        "spatial": spatial_path,
        "proteomics": prot_path,
    }


if __name__ == "__main__":
    generated = generate_all_reference_datasets()
    for k, p in generated.items():
        print(f"Generated {k}: {p} ({p.stat().st_size} bytes)")
