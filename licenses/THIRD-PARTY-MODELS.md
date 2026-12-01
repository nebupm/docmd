# Third-party models in the docmd "full" image

The full image ships machine-learning model weights (layout analysis, table structure and
OCR) so that documents can be converted offline. The weights are third-party works and are
redistributed under their own licences, listed here. They are downloaded once, when the
image is built (`docling-tools models download layout tableformer rapidocr`), and are
never fetched at runtime.

The lite image does not contain these files.

| Model | Used for | Licence | Source | Revision |
|---|---|---|---|---|
| `docling-project/docling-layout-heron` | Page layout analysis | Apache-2.0 | <https://huggingface.co/docling-project/docling-layout-heron> | `8f39ad3c0b4c58e9c2d2c84a38465abf757272d8` |
| `docling-project/docling-models` (TableFormer, "accurate") | Table structure | CDLA-Permissive-2.0 | <https://huggingface.co/docling-project/docling-models> | `fc0f2d45e2218ea24bce5045f58a389aed16dc23` |
| RapidOCR PP-OCRv6 detection, recognition and classifier models (ONNX) | OCR | Apache-2.0 | <https://www.modelscope.cn/models/RapidAI/RapidOCR> (v3.10.0) | see checksums below |

## Licence texts

- **Apache License 2.0** (layout model, OCR models): the full text is in
  [`Apache-2.0.txt`](Apache-2.0.txt) and applies to those files.
- **Community Data License Agreement, Permissive, Version 2.0** (TableFormer weights): the
  agreement is published at <https://cdla.dev/permissive-2-0/>. It permits use, modification
  and redistribution, provided the agreement (or a link to it) accompanies the data, which
  this notice does.

## Attribution

- The layout and table models are published by the Docling project (IBM Research and
  contributors).
- The OCR models are derived from the PaddleOCR PP-OCR models. Copyright is held by Baidu
  and/or the PaddleOCR rights holders. The RapidOCR project converts them to ONNX and states
  that the upstream models are distributed under the Apache License 2.0 and that its
  converted artifacts are redistributed under the same terms. It does not claim ownership
  of the upstream weights.
- No endorsement by any of these projects or organisations is implied.

## Files shipped, with SHA-256 checksums

| File | SHA-256 |
|---|---|
| `docling-layout-heron/model.safetensors` | `00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c` |
| `docling-models/model_artifacts/tableformer/accurate/tableformer_accurate.safetensors` | `2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9` |
| `RapidOcr/PP-OCRv6_det_small.onnx` | `090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f` |
| `RapidOcr/PP-OCRv6_rec_small.onnx` | `6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884` |
| `RapidOcr/ch_ppocr_mobile_v2.0_cls_mobile.onnx` | `e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c` |
| `RapidOcr/ppocrv6_dict.txt` | `b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d` |

Files the pipeline does not use (an ONNX copy of the layout model, the "fast" TableFormer
variant, PyTorch copies of the OCR models, and Hugging Face cache metadata) are removed from
the image.

## Software licences

The Python packages are licensed separately: Docling, docling-core, docling-ibm-models and
docling-parse are MIT; RapidOCR and PyTorch are Apache-2.0 (PyTorch also bundles other
permissive licences); torchvision is BSD; ONNX Runtime is MIT. Their licence files are
installed alongside the packages in the image.

## When models change

Upgrading Docling can change which models and revisions it downloads. After an upgrade,
re-check each model card's licence, update the table above, and re-run the full smoke test
and the network-isolated conversion check.
