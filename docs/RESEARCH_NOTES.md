# Research notes: verified facts and sources

Every fact in this file was checked on **2026-10-21** against a primary source: an official
repository and its LICENSE file, a PyPI project page or its JSON API, a Hugging Face model or
dataset card (or its API and `config.json`), official documentation, or the paper on arXiv. The
proposal cites these facts by ID, for example `[V: OCR-6]`.

**How to use this file:** versions and licenses change. Before adopting a component, re-check its
row and update the date. A row is evidence for a decision, not a permanent truth.

**Process notes:**

- **Prompt-injection text found and ignored.** Two documentation pages (Pydantic's JSON Schema page
  and Unstructured's docs) contained embedded text addressed to AI tools. On the Pydantic page it
  asked tools to add tracking parameters to URLs. It was ignored and influenced nothing here.
- **Certificate failure on one site.** The RRC (ICDAR) site failed certificate checks in the
  fetching tool, so its pages were read with certificate checking disabled. Treat facts from it as
  slightly weaker.
- **No downloads.** No dataset or model was downloaded.

## Contents

- [PDF libraries](#pdf-libraries)
- [OCR engines](#ocr-engines)
- [Imaging and file types](#imaging-and-file-types)
- [Layout, tables and conversion frameworks](#layout-tables-and-conversion-frameworks)
- [Models](#models)
- [Local inference runtimes](#local-inference-runtimes)
- [Datasets and evaluation tooling](#datasets-and-evaluation-tooling)
- [Infrastructure](#infrastructure)
- [Papers](#papers)
- [Could not verify](#could-not-verify)

---

## PDF libraries

| ID | Item | Verified facts | Source |
|---|---|---|---|
| PDF-1 | **PyMuPDF** | Version 2.0, released 2026-10-19 (built on MuPDF 1.28.5).<br>**Dual-licensed: GNU AGPL-3.0, or the Artifex commercial license.**<br>What Artifex says: "You cannot deploy our open-source as part of a server-based application or service" unless the whole application's source is released under the AGPL. Otherwise a commercial license is required.<br>AGPL §13 requires offering the source to users who interact with the software remotely.<br>Capabilities: `get_text("words")` returns word boxes; `rawdict` gives character boxes; `get_pixmap(dpi=…)` renders pages. | https://pypi.org/project/PyMuPDF/ · https://pymupdf.readthedocs.io/en/latest/about.html · https://artifex.com/licensing · https://spdx.org/licenses/AGPL-3.0-only.html · https://pymupdf.readthedocs.io/en/latest/textpage.html |
| PDF-2 | **pypdfium2** | Version 5.14.0, released 2026-10-04. Wheels for Windows, manylinux and macOS.<br>The wrapper is **Apache-2.0 or BSD-3-Clause**. PDFium is BSD-style; its LICENSE has a BSD-3-style notice plus Apache-2.0 text.<br>Capabilities: `get_charbox(i)` (character boxes); `get_text_bounded(...)`; `page.render(scale, rotation)` → `.to_pil()` / `.to_numpy()`. | https://github.com/pypdfium2-team/pypdfium2 · https://pypdfium2.readthedocs.io/en/stable/python_api.html · https://pdfium.googlesource.com/pdfium/+/refs/heads/main/LICENSE |
| PDF-3 | **pdfplumber**, **pdfminer.six** | pdfplumber 0.11.10 (2026-06-15) is MIT. It depends on `pdfminer.six==20260107`, `Pillow>=12.2.0` and `pypdfium2>=5.9.0`.<br>It gives words with boxes and table strategies (`lines`, `text`, `explicit`). It has no OCR and "works best on machine-generated, rather than scanned, PDFs".<br>pdfminer.six 20260107 is MIT and gives character boxes in a layout tree. | https://github.com/jsvine/pdfplumber · https://pypi.org/project/pdfminer.six/ |
| PDF-4 | **pikepdf**, **qpdf** | pikepdf 10.17.0 (2026-10-11) is MPL-2.0 and bundles qpdf. It can "repair damaged PDFs in many cases" and does not render pages.<br>qpdf 12.4.2 (2026-09-27) is Apache-2.0. It rebuilds damaged xref tables with "heuristics that don't work on all files"; `--suppress-recovery` makes it fail on the first error instead. | https://pikepdf.readthedocs.io/en/latest/ · https://github.com/qpdf/qpdf · https://qpdf.readthedocs.io/en/stable/cli.html |
| PDF-5 | **pypdf** security advisories | pypdf 6.21.1 is BSD-3-Clause. Advisories from Sep–Oct 2026 include: an infinite loop at EOF in the xref table; large memory use when parsing content streams and arrays; long runtimes with many embedded files. | https://github.com/py-pdf/pypdf/security/advisories |

## OCR engines

| ID | Item | Verified facts | Source |
|---|---|---|---|
| OCR-1 | **PaddleOCR** | Version 3.7.0 (2026-06-11). Code is **Apache-2.0**.<br>The OCR pipeline has these switchable modules: page orientation (`PP-LCNet_x1_0_doc_ori`), unwarping (`UVDoc`), text-line orientation, then detection and recognition.<br>Output per text line: `rec_polys`, `rec_boxes`, `rec_scores`.<br>The docs now name `PP-OCRv6_medium` as the default model. | https://pypi.org/project/paddleocr/ · https://github.com/PaddlePaddle/PaddleOCR · https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html |
| OCR-2 | PP-OCRv5 weights | The model card for `PP-OCRv5_server_det` says **apache-2.0** | https://huggingface.co/PaddlePaddle/PP-OCRv5_server_det |
| OCR-3 | PaddlePaddle install | **Linux GPU:** paddlepaddle-gpu 3.3.0 for CUDA 11.8, 12.6, 12.9 and 13.0; Python 3.9–3.13; compute capability above 7.5 (the RTX 4060 is 8.9).<br>**Windows GPU:** paddlepaddle-gpu 3.2.2 for CUDA 11.8, 12.6 and 12.9.<br>Wheels come from Paddle's own index. The docs warn of "dependency conflicts; installing in a clean environment is recommended". | https://www.paddlepaddle.org.cn/documentation/docs/en/install/pip/linux-pip_en.html · https://www.paddlepaddle.org.cn/documentation/docs/en/install/pip/windows-pip_en.html · https://www.paddleocr.ai/latest/en/version3.x/installation.html · https://developer.nvidia.com/cuda-gpus |
| OCR-4 | **PP-StructureV3** | Layout detection (PP-DocLayout_plus-L, 20 classes), table recognition (SLANeXt plus RT-DETR cell detectors), reading order. Exports JSON, Markdown and Word. Runs on CPU. No VRAM figure is published. | https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html |
| OCR-5 | **PaddleOCR-VL** | v1 (2025-10-16) has 0.9B parameters: a NaViT encoder plus ERNIE-4.5-0.3B. Versions 1.5 (2026-01) and 1.6 (2026-05) followed. Weights are **Apache-2.0**. No VRAM figure is stated. vLLM, SGLang and FastDeploy cannot run natively on Windows. | https://huggingface.co/PaddlePaddle/PaddleOCR-VL · https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6 · https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PaddleOCR-VL.html · arXiv 2510.14528 |
| OCR-6 | **Tesseract** | 5.5.3 (2026-07-24), **Apache-2.0**; Leptonica is BSD-2. `tessdata_best` models are Apache-2.0.<br>TSV output gives `left/top/width/height/conf` for each word.<br>Install: UB Mannheim installers on Windows; `apt install tesseract-ocr` on Ubuntu. | https://github.com/tesseract-ocr/tesseract · https://github.com/tesseract-ocr/tessdata_best · https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html · https://tesseract-ocr.github.io/tessdoc/Installation.html |
| OCR-7 | pytesseract, tesserocr | pytesseract 0.3.13 (2024-08-16, Apache-2.0); `image_to_data` gives boxes and confidences.<br>tesserocr 2.11.0 (2026-08-04, MIT) has manylinux wheels but **no Windows wheels on PyPI**. | https://pypi.org/project/pytesseract/ · https://pypi.org/project/tesserocr/ |
| OCR-8 | **docTR** (`python-doctr`) | 1.1.0 (2026-08-21), **Apache-2.0**, PyTorch, Python >= 3.11.<br>Depends on `opencv-python`, not the headless build.<br>Detection models: `db_resnet50`, `db_mobilenet_v3_large`, `linknet_*`, `fast_*`.<br>Recognition models: `crnn_*`, `sar_resnet31`, `master`, `vitstr_*`, `parseq`, `viptr_tiny`.<br>Orientation tools: `detect_orientation`, `straighten_pages`. Every word has a `confidence`.<br>Most recognition models were trained on a French vocabulary. | https://pypi.org/project/python-doctr/ · https://github.com/mindee/doctr · https://mindee.github.io/doctr/latest/using_doctr/using_models.html |
| OCR-9 | **RapidOCR** | 3.10.0 (2026-10-08), **Apache-2.0**. Depends on `opencv-python-headless`.<br>onnxruntime is no longer a dependency (install it yourself); OpenVINO, Paddle and PyTorch engines are also supported.<br>Default models are PP-OCRv6 ONNX conversions, redistributed under the upstream Apache-2.0 terms. | https://pypi.org/project/rapidocr/ · https://github.com/RapidAI/RapidOCR · https://rapidai.github.io/RapidOCRDocs/main/install_usage/rapidocr/install/ |
| OCR-10 | **EasyOCR** | 1.7.2 (2024-09-24), Apache-2.0. **No release since then**; the latest commit is a README edit on 2025-12-05. | https://pypi.org/project/easyocr/ · https://github.com/JaidedAI/EasyOCR |
| OCR-11 | **Surya** | surya-ocr 0.22.1. The code is Apache-2.0.<br>The **weights** are under a modified "AI PUBS OPEN RAIL-M" license. It bars use above $5M revenue or $5M funding (except personal or research use), and use by any entity offering a product that "competes with" Datalab.<br>OCR, layout and tables now need an inference server (vLLM or llama.cpp). | https://github.com/datalab-to/surya · https://github.com/datalab-to/surya/blob/master/MODEL_LICENSE |

## Imaging and file types

| ID | Item | Verified facts | Source |
|---|---|---|---|
| IMG-1 | **OpenCV** | Apache-2.0 since 4.5.0. `opencv-python-headless` is 5.0.0.93.<br>"All wheels ship with FFmpeg licensed under the LGPLv2.1"; the non-headless Linux wheels also bundle Qt (LGPLv3).<br>Install only one cv2 variant per environment. | https://github.com/opencv/opencv/wiki/OpenCV-Change-Logs · https://github.com/opencv/opencv-python |
| IMG-2 | **Pillow** | 13.0.0 (2026-10-16), MIT-CMU.<br>Images over `MAX_IMAGE_PIXELS` trigger `DecompressionBombWarning`; over twice that, `DecompressionBombError`.<br>The default is `1024*1024*1024//4//3` = 89,478,485 pixels. | https://pillow.readthedocs.io/en/stable/reference/Image.html · https://github.com/python-pillow/Pillow/blob/main/src/PIL/Image.py |
| IMG-3 | **File-type detection** | `filetype` 1.2.0 (2022, MIT, no dependencies). `puremagic` 2.2.0 (2026-04-08, MIT, pure Python, Python >= 3.12).<br>`python-magic` 0.4.27 (2022, MIT) needs libmagic; on Windows it points to `python-magic-bin`, last released in 2017. | https://pypi.org/project/filetype/ · https://pypi.org/project/puremagic/ · https://pypi.org/project/python-magic/ |

## Layout, tables and conversion frameworks

| ID | Item | Verified facts | Source |
|---|---|---|---|
| LAY-1 | **Docling** | 2.141.0 (2026-10-20). Code is **MIT**; the README says individual models carry their own licenses.<br>The `standard` extra pulls in docling-parse (MIT), pypdfium2, torch, docling-ibm-models and RapidOCR.<br>**No PyMuPDF dependency.**<br>The `docling-models` repo is tagged both cdla-permissive-2.0 and apache-2.0 without saying which applies to which model. | https://pypi.org/project/docling/ · https://github.com/docling-project/docling · https://huggingface.co/docling-project/docling-models |
| LAY-2 | Docling OCR engines | EasyOCR, Tesseract (tesserocr and CLI), OcrMac, RapidOCR, Nemotron OCR (Linux, CUDA 13), OnnxTR (plugin), KServe v2 (remote) | https://docling-project.github.io/docling/concepts/OCR/ |
| LAY-3 | DoclingDocument | Texts, tables, pictures and key-value items carry provenance: `page_no`, `bbox`, `charspan`. `TableCell` has a `bbox`, row and column spans, and header flags. | https://docling-project.github.io/docling/reference/docling_document/ |
| LAY-4 | docling-layout-heron | RT-DETR v2, **42.9M parameters**, **Apache-2.0**, 17 layout classes (including Table, Key-Value Region, Form) | https://huggingface.co/ds4sd/docling-layout-heron · arXiv 2509.11720 |
| LAY-5 | Docling hardware | GPU optional. The docs report the standard pipeline without OCR at 1.2 pages/s on a 16-thread CPU (RTX 5070 machine, Windows 11) and 1.5 pages/s CPU-only on another machine. **Measured on different hardware; not transferable to the i5-1335U.** No VRAM requirement is stated. | https://docling-project.github.io/docling/usage/gpu/ |
| LAY-6 | granite-docling-258M | Apache-2.0, released 2025-09-17. Idefics3 architecture (siglip2-base plus a 165M Granite language model). Outputs DocTags. | https://huggingface.co/ibm-granite/granite-docling-258M |
| LAY-7 | TableFormer | In docling-ibm-models (MIT). Predicts table structure and cell boxes. Modes `ACCURATE` (default) and `FAST`. Parameter count not found. | https://github.com/docling-project/docling-ibm-models · https://docling-project.github.io/docling/usage/advanced_options/ |
| LAY-8 | **MinerU** | 4.0.12 (2026-10-11).<br>**Relicensed in 3.1.0 from AGPL-3.0 to the custom "MinerU Open Source License"**: Apache-2.0 plus conditions. These are commercial thresholds of 100M monthly active users or USD 20M monthly revenue, mandatory disclosure for online services, and automatic termination on breach.<br>Removed its PyMuPDF dependency in 2.0.0. | https://opendatalab.github.io/MinerU/reference/changelog/ · https://raw.githubusercontent.com/opendatalab/MinerU/master/LICENSE.md |
| LAY-9 | **Marker** | 2.0.0 (2026-07-20). The code is now Apache-2.0 (1.x was **GPL-3.0**).<br>The weights are under a modified OpenRAIL-M license: free for research, personal use and startups under $5M; otherwise a paid license. | https://github.com/datalab-to/marker · https://raw.githubusercontent.com/datalab-to/marker/v1.10.2/LICENSE |
| LAY-10 | **Table Transformer (TATR)** | The repo is MIT and was **archived on 2026-09-21**.<br>Hugging Face checkpoints are MIT, 28.8M parameters each: detection (trained on PubTables-1M) and structure recognition v1.1 (PubTables-1M and FinTabNet.c). | https://github.com/microsoft/table-transformer · https://huggingface.co/microsoft/table-transformer-structure-recognition-v1.1-all |
| LAY-11 | unstructured | Apache-2.0, 0.27.32 (2026-10-20). **Telemetry is on by default** (opt out with `DO_NOT_TRACK`). Tables only in `hi_res` mode. | https://github.com/Unstructured-IO/unstructured · https://docs.unstructured.io/open-source/core-functionality/partitioning |
| LAY-12 | **olmOCR-2-7B** | Apache-2.0. A fine-tune of Qwen2.5-VL-7B. Requires "**at least 12 GB of GPU RAM**". | https://github.com/allenai/olmocr · https://huggingface.co/allenai/olmOCR-2-7B-1025 |
| LAY-13 | Other document VLMs | **dots.ocr (dots.mocr):** custom weights license with use restrictions.<br>**DeepSeek-OCR** (3B, MIT) and **DeepSeek-OCR-2** (~3B, Apache-2.0).<br>**Nanonets-OCR2-3B:** no license on the card; its base model uses the Qwen research license.<br>**MonkeyOCR v1:** weights for "academic research and non-commercial evaluation only". MonkeyOCRv2 parsing models are Apache-2.0. | https://github.com/rednote-hilab/dots.ocr · https://huggingface.co/deepseek-ai/DeepSeek-OCR · https://huggingface.co/deepseek-ai/DeepSeek-OCR-2 · https://huggingface.co/nanonets/Nanonets-OCR2-3B · https://github.com/Yuliang-Liu/MonkeyOCR · https://github.com/Yuliang-Liu/MonkeyOCRv2 |

## Models

Parameter counts marked "ST" are the exact safetensors totals from the Hugging Face API.

| ID | Model | Params | Weights license | Notes | Source |
|---|---|---|---|---|---|
| MOD-1 | microsoft/layoutlm-base-uncased | 113M (card) | **MIT** | Pretrained on IIT-CDIP | https://huggingface.co/microsoft/layoutlm-base-uncased |
| MOD-2 | LayoutLMv2 / LayoutXLM | ~200M / ~345M (paper) | **CC BY-NC-SA 4.0** | LayoutLMv2 in transformers depends on detectron2 and Tesseract | https://huggingface.co/microsoft/layoutlmv2-base-uncased · https://huggingface.co/microsoft/layoutxlm-base |
| MOD-3 | microsoft/layoutlmv3-base | ST 125,327,490 | **CC BY-NC-SA 4.0** | Text, image patches and layout | https://huggingface.co/microsoft/layoutlmv3-base |
| MOD-4 | SCUT-DLVCLab/lilt-roberta-en-base | ST 130,755,522 | **MIT** (card and code) | **Text plus 2-D boxes only**; language-independent layout stream | https://huggingface.co/SCUT-DLVCLab/lilt-roberta-en-base · https://github.com/jpWang/LiLT |
| MOD-5 | microsoft/udop-large | ST 741,653,504 | MIT | Image plus OCR words and boxes | https://huggingface.co/microsoft/udop-large |
| MOD-6 | naver-clova-ix/donut-base, donut-base-finetuned-cord-v2 | Not stated on the card. The paper gives 143M excluding the vocabulary. Ships only a 809,168,699-byte `.bin` (fp32). | **MIT** | Image → text. Its `config.json` has 4 decoder layers and image size 2560×1920. | https://huggingface.co/naver-clova-ix/donut-base · https://github.com/clovaai/donut |
| MOD-7 | microsoft/Florence-2-base / -large | ST 231,567,705 / 776,721,497 | **MIT** | `<OCR>` and `<OCR_WITH_REGION>` tasks; the microsoft repos need `trust_remote_code` | https://huggingface.co/microsoft/Florence-2-large |
| MOD-8 | google/pix2struct-docvqa-base | ST 282,285,696 | Apache-2.0 | Fine-tuned on DocVQA | https://huggingface.co/google/pix2struct-docvqa-base |
| MOD-9 | Qwen2.5-VL-3B-Instruct / 7B-Instruct | ST 3,754,622,976 / 8,292,166,656 | **3B: Qwen Research License (non-commercial)**; 7B: Apache-2.0 | The licenses differ by size | https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct · https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct |
| MOD-10 | Qwen3-VL-2B / 4B / 8B-Instruct | ST 2,127,532,032 / 4,437,815,808 / 8,767,123,696 | **Apache-2.0** | 4B `text_config`: 36 layers, hidden size 2560, 32 heads, **8 KV heads, head dim 128**. Vision encoder: depth 24, hidden size 1024, **patch 16**. | https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct (and `raw/main/config.json`) |
| MOD-11 | Qwen3.5-0.8B / 2B / 4B / 9B | ST 873,438,784 / 2,274,069,824 / 4,659,865,088 / 9,653,104,368 | **Apache-2.0** | Natively image-text-to-text; thinking mode on by default (`enable_thinking: False` turns it off); released Feb 2026 | https://huggingface.co/Qwen/Qwen3.5-4B |
| MOD-12 | Qwen3-1.7B / Qwen3-4B / Qwen3-4B-Instruct-2507 / Qwen3-8B | ST 2,031,739,904 / 4,022,468,096 / 4,022,468,096 / 8,190,735,360 | **Apache-2.0** | `config.json`: **1.7B:** 28 layers, 8 KV heads, head dim 128. **4B:** 36 layers, 8 KV heads, head dim 128. 2507 instruct: 262,144 native context. | https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507 · https://huggingface.co/Qwen/Qwen3-1.7B |
| MOD-13 | SmolVLM-256M / 500M, SmolVLM2-2.2B | ST 256,484,928 / 507,482,304 / 2,246,784,880 | Apache-2.0 | English only | https://huggingface.co/HuggingFaceTB/SmolVLM2-2.2B-Instruct |
| MOD-14 | ibm-granite/granite-vision-4.1-4b | ST 3,997,203,904 | **Apache-2.0** | Card: trained for **key-value-pair extraction**, tables (JSON/HTML/OTSL) and charts. Supported in transformers >= 5.8.0 and vLLM >= 0.21.0. | https://huggingface.co/ibm-granite/granite-vision-4.1-4b |
| MOD-15 | microsoft/Phi-4-mini-instruct; Phi-4-multimodal-instruct | ST 3,836,021,760; ST 5,574,460,384 | **MIT** | The multimodal model needs `trust_remote_code` | https://huggingface.co/microsoft/Phi-4-mini-instruct |
| MOD-16 | meta-llama/Llama-3.2-3B-Instruct | ST 3,212,749,824 | **Llama 3.2 Community License** (custom, gated) | Attribution required; derivative model names must start with "Llama" | https://huggingface.co/meta-llama/Llama-3.2-3B-Instruct |
| MOD-17 | Gemma 3 (1B, 4B); Gemma 4 E2B/E4B | ST 999,885,952 (1B); 4,300,079,472 (4B) | Gemma 3: **Gemma Terms of Use** (gated). Gemma 4: card says apache-2.0, but the Gemma terms page refers to a separate "Gemma 4 license" (**unresolved**) | — | https://huggingface.co/google/gemma-3-4b-it · https://ai.google.dev/gemma/terms |
| MOD-18 | OpenGVLab InternVL3.5-1B / 2B | 1.1B / 2.3B | Apache-2.0 | InternVL3-1B's metadata and README disagree (Apache vs MIT) | https://huggingface.co/OpenGVLab/InternVL3_5-2B |

## Local inference runtimes

| ID | Item | Verified facts | Source |
|---|---|---|---|
| RUN-1 | **Ollama** | v0.40.7 (2026-10-18), **MIT**.<br>The `format` field accepts a **JSON Schema**, also for vision models. Plain `format: "json"` does not enforce a schema.<br>NVIDIA GPUs need compute capability 5.0+ and driver 550+; the native Windows app needs driver 551.61+.<br>On WSL2 the docs cover only the Docker container with the NVIDIA Container Toolkit. | https://docs.ollama.com/capabilities/structured-outputs · https://docs.ollama.com/gpu · https://docs.ollama.com/windows |
| RUN-2 | **llama.cpp** | **MIT**. GBNF grammars; JSON Schema through the server's `json_schema` or `response_format`.<br>Documented limits: nested `$ref` and `prefixItems` broken; no `uri` or `email` formats; unsupported features are skipped silently. | https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md |
| RUN-3 | Outlines | 1.3.3, **Apache-2.0**. Constrained generation for JSON Schema and Pydantic, regex and CFG. Backends: transformers, llama.cpp, vLLM, Ollama. | https://github.com/dottxt-ai/outlines |
| RUN-4 | XGrammar | v0.2.8, **Apache-2.0**. The default structured-output backend in vLLM and SGLang. | https://github.com/mlc-ai/xgrammar |
| RUN-5 | **vLLM** | v0.32.0, Apache-2.0. **"Does not support Windows natively"**; WSL is the documented workaround. Needs compute capability 7.5+. Structured outputs through `response_format`. | https://docs.vllm.ai |
| RUN-6 | transformers, bitsandbytes | transformers v5.20.2 (2026-10-19). NF4 through `BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4")`.<br>bitsandbytes 0.50.2 has PyPI CUDA wheels for Linux x86-64 and Windows x86-64, and needs compute capability 6.0+. | https://huggingface.co/docs/transformers/quantization/bitsandbytes · https://huggingface.co/docs/bitsandbytes/main/en/installation |

## Datasets and evaluation tooling

| ID | Dataset | Contents and labels | Size | License / terms | Source |
|---|---|---|---|---|---|
| DS-1 | **CORD v2** | Indonesian receipts. Word quads with category labels; row and group IDs. | 1,000 (800 / 100 / 100) | **CC BY 4.0** | https://github.com/clovaai/cord · https://huggingface.co/datasets/naver-clova-ix/cord-v2 |
| DS-2 | SROIE | Scanned receipts. Word boxes; 4 KIE fields (company, date, address, total). | 1,000 (600 / 400 planned) | **Not stated on the official page**. Only MMOCR's metafile says CC BY 4.0, which is a secondary source. Registration needed. | https://rrc.cvc.uab.es/?ch=13 |
| DS-3 | FUNSD | Noisy scanned forms (about 100 DPI) from RVL-CDIP. Entities and links. | 199 | **"Solely for non-commercial, research and educational purposes"**; 18+; terms can change | https://guillaumejaume.github.io/FUNSD/work/ |
| DS-4 | WildReceipt | Receipt photos; 25 classes; disjoint templates between train and test | 1,740 (paper; one table says 1,768) | **None stated** (MMOCR: "N/A") | arXiv 2103.14470 |
| DS-5 | **DocILE** | Invoice-like business documents. 55 KILE field classes with boxes; line items. | 6,680 annotated (5,180 / 500 / 1,000; test labels hidden) | **No license text found.** Access "for research purposes" by request form. 46.3% of documents come from UCSF IDL. | https://docile.rossum.ai · https://github.com/rossumai/docile |
| DS-6 | XFUND | Forms in 7 languages | 1,393 | **CC BY-NC-SA 4.0** | https://github.com/doc-analysis/XFUND |
| DS-7 | DocLayNet | Layout; 11 classes | 80,863 pages | **CDLA-Permissive-1.0** | https://github.com/DS4SD/DocLayNet |
| DS-8 | PubTabNet | Table images with HTML structure and cell boxes | 568k+ | Annotations **CDLA-Permissive-1.0**; images under PMC Open Access terms; the HF mirror's tag conflicts | https://github.com/ibm-aur-nlp/PubTabNet |
| DS-9 | FinTabNet / FinTabNet.c | Tables from S&P 500 annual reports | 112k+ tables | Original: CDLA-Permissive per an old IBM page (deprecated; NVIDIA says it is no longer publicly available). FinTabNet.c: **CDLA-Permissive-2.0** (HF tag). | https://huggingface.co/datasets/bsmock/FinTabNet.c |
| DS-10 | PubTables-1M | Table detection and structure, canonicalized | 947,642 tables | **CDLA-Permissive-2.0** (HF tag only) | https://huggingface.co/datasets/bsmock/pubtables-1m |
| DS-11 | RVL-CDIP | 16-class document classification, including "invoice" | 400,000 | **No license of its own.** It derives from the UCSF Legacy Tobacco documents. Larson et al. (EACL 2023) report label noise, train/test overlap and Social Security numbers in the data. A June 2026 follow-up (arXiv 2606.31446, as reported by the research pass) estimates ~12% label error. | https://adamharley.com/rvl-cdip · https://huggingface.co/datasets/aharley/rvl_cdip |
| DS-12 | Kleister-NDA / Charity | Document-level key-value pairs; no boxes | 540 / 2,778 | **No LICENSE file** | https://github.com/applicaai/kleister-nda · https://github.com/applicaai/kleister-charity |
| DS-13 | VRDU | FCC ad-buy forms (invoice-like, with line items) and FARA registration forms | 641 / 1,915 | Blog: Creative Commons (CC BY 4.0). The repo has no license and was archived on 2026-04-19. | https://research.google/blog/advances-in-document-understanding/ |
| DS-14 | DocVQA | Question answering over UCSF IDL pages | 50k questions | **Unverified** (terms behind a login) | https://www.docvqa.org/datasets |
| DS-15 | **FATURA** | **Synthetic** invoices from 50 templates; region boxes; 24 classes | 10,000 images | **CC BY 4.0** | https://zenodo.org/records/10371464 · arXiv 2311.11856 |
| DS-16 | katanaml invoices-donut-data-v1 | Synthetic invoices in Donut JSON format; no boxes | 501 | HF: MIT; upstream Mendeley: CC BY 4.0 | https://huggingface.co/datasets/katanaml-org/invoices-donut-data-v1 |
| DS-17 | mychen76/invoices-and-receipts_ocr_v1 | OCR words and parsed JSON; real or synthetic is unknown | ~2.24k | **No license tag** | https://huggingface.co/datasets/mychen76/invoices-and-receipts_ocr_v1 |
| DS-18 | Inv3D | Synthetic warped invoices for unwarping | 25,000 + 360 real | **CC BY-NC-SA 4.0** (some files academic-only) | https://felixhertlein.github.io/inv3d |
| DS-19 | **jiwer** | v4.0.0 (2025-06-19), **Apache-2.0**. WER, MER, WIL, WIP and CER.<br>The default CER transform only strips whitespace and splits into characters.<br>**No standard CER normalization exists**; dinglehopper (OCR-D) does not document its normalization either. | https://github.com/jitsi/jiwer |
| DS-20 | Unicode UAX #15 | Defines NFC, NFD, NFKC and NFKD. Warns that NFK* forms remove formatting distinctions and should not be applied blindly. | https://unicode.org/reports/tr15/ |

## Infrastructure

| ID | Item | Verified facts | Source |
|---|---|---|---|
| INF-1 | **FastAPI** | 0.157.0 (2026-10-21), MIT. `UploadFile` is a spooled file: held in memory up to a limit, then written to disk. Needs `python-multipart`. | https://fastapi.tiangolo.com/tutorial/request-files/ |
| INF-2 | **Starlette** | 1.9.0, BSD-3.<br>`spool_max_size` is 1 MB; it controls when an upload moves from memory to disk, and is not a limit.<br>**No default request-body limit.** 1.6.0 added `max_body_size` (default `None`) and a `RequestBodyLimitMiddleware`; FastAPI does not expose them. | https://starlette.dev/release-notes/ · https://raw.githubusercontent.com/encode/starlette/master/starlette/formparsers.py |
| INF-3 | **Pydantic** | 2.14.1 (2026-10-11), MIT. JSON Schema Draft 2020-12 and OpenAPI 3.1. Discriminated unions. Strict mode per call, per field or per model. | https://pydantic.dev/docs/validation/latest/concepts/json_schema/ |
| INF-4 | SQLAlchemy, Alembic | SQLAlchemy 2.1.5 (2026-10-16), MIT. Alembic 1.20.0 (2026-09-11), MIT. | https://pypi.org/project/SQLAlchemy/ · https://pypi.org/project/alembic/ |
| INF-5 | **PostgreSQL** | 18 is the latest major (18.6 current; supported until 2030-11-14). 19 is at RC1, not GA. | https://www.postgresql.org/support/versioning/ |
| INF-6 | psycopg | 3.3.6, **LGPL-3.0-only**. Fine to use as an unmodified library; listed for license awareness. | https://github.com/psycopg/psycopg/blob/master/LICENSE.txt |
| INF-7 | **Procrastinate** | 3.10.0 (2026-09-23), **MIT**. PostgreSQL 13+, Python 3.10+.<br>Retries, task locks, queueing locks (only one job in `todo` per lock), periodic tasks. Async is recommended. | https://procrastinate.readthedocs.io/en/stable/ · https://procrastinate.readthedocs.io/en/stable/howto/advanced/queueing_locks.html |
| INF-8 | PgQueuer | 1.6.0, MIT. LISTEN/NOTIFY plus `FOR UPDATE SKIP LOCKED`; cron jobs; async-first | https://github.com/janbjorge/pgqueuer |
| INF-9 | PostgreSQL `SKIP LOCKED` | "can be used to avoid lock contention with multiple consumers accessing a queue-like table" | https://www.postgresql.org/docs/current/sql-select.html |
| INF-10 | Redis- and broker-based queues | **Celery** 5.6.3: brokers are RabbitMQ, Redis or SQS. **Dramatiq** 2.2.1 (LGPL): RabbitMQ or Redis. **RQ** 2.12.0: Redis or Valkey. **arq** 0.28.0: Redis. **SAQ** 0.26.4: Redis or Postgres. | https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/index.html · https://python-rq.org/ · https://github.com/tobymao/saq |
| INF-11 | Huey | 3.4.0, MIT. `SqliteHuey` needs only the standard library. `PostgresHuey` also exists. | https://huey.readthedocs.io/en/latest/api.html |
| INF-12 | structlog | 26.1.0, MIT or Apache-2.0 | https://pypi.org/project/structlog/ |
| INF-13 | OpenTelemetry Python | 1.45.1. Traces **Stable**, Metrics **Stable**, Logs **Development**. | https://opentelemetry.io/docs/languages/python/ |
| INF-14 | prometheus-client | 0.26.0. Apache-2.0 (the PyPI expression adds BSD-2-Clause). | https://github.com/prometheus/client_python |
| INF-15 | **Docker Desktop GPU** | Needs the WSL2 backend and current NVIDIA drivers. NVIDIA GPUs and Linux containers only. | https://docs.docker.com/desktop/features/gpu/ |
| INF-16 | NVIDIA Container Toolkit | 1.20.1. Its install and supported-platform pages **do not mention WSL**. | https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html |
| INF-17 | **CUDA on WSL** | "Do not install any Linux display driver in WSL"; install only `cuda-toolkit-12-x`.<br>Docker support is listed.<br>Limitations: pinned memory is limited; unified memory is not fully supported; NVML / `nvidia-smi` does not support all queries. | https://docs.nvidia.com/cuda/wsl-user-guide/index.html |
| INF-18 | **WSL configuration** | `memory` defaults to **50% of Windows RAM**. `swap` defaults to 25% of memory, rounded up to the nearest GB. | https://learn.microsoft.com/en-us/windows/wsl/wsl-config |
| INF-19 | uv | 0.13.4 (2026-10-20), MIT or Apache-2.0. Dependency groups (PEP 735). The PyTorch guide uses explicit indexes, `[tool.uv.sources]` and extras with `conflicts`. | https://docs.astral.sh/uv/guides/integration/pytorch/ |
| INF-20 | **Label Studio** | 1.23.2, **Apache-2.0**. OCR template: Rectangle or Polygon plus a per-region `TextArea`. Exports include JSON, CSV, COCO, VOC and YOLO. Community-edition exports are synchronous. | https://labelstud.io/templates/optical_character_recognition · https://labelstud.io/guide/export |
| INF-21 | CVAT | v2.79.0, MIT. `/serverless` assets may carry other licenses. | https://github.com/cvat-ai/cvat |
| INF-22 | DVC, MLflow, HF datasets | DVC 3.67.1, MLflow 3.17.2 and `datasets` 5.1.0 are all Apache-2.0 | https://github.com/iterative/dvc · https://github.com/mlflow/mlflow · https://github.com/huggingface/datasets |
| INF-23 | **OWASP File Upload Cheat Sheet** | Allowlist extensions; don't trust Content-Type; magic bytes alone are bypassable; generate filenames; size limits including after decompression; store outside the webroot; sandbox or antivirus; CDR for PDFs; keep libraries updated | https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html |
| INF-24 | PDF.js CVE-2024-4367 | Arbitrary JavaScript execution on opening a malicious PDF (PDF.js 4.1.392 and earlier) | https://github.com/mozilla/pdf.js/security/advisories/GHSA-wgrm-67xf-hhpq |
| INF-25 | **MinIO** | The community repository was **archived on 2026-04-25** ("THIS REPOSITORY IS NO LONGER MAINTAINED").<br>Pre-compiled community binaries stopped in Oct 2025.<br>The source remains AGPL-3.0. | https://github.com/minio/minio |

## Papers

All arXiv IDs were resolved on 2026-10-21. Titles and first authors match.

| ID | Paper | Reference |
|---|---|---|
| PAP-1 | LayoutLM (Xu et al.) | arXiv 1912.13318 |
| PAP-2 | LayoutLMv2 (Xu et al.) | arXiv 2012.14740 |
| PAP-3 | LayoutLMv3 (Huang et al.) | arXiv 2204.08387 |
| PAP-4 | LiLT (Wang et al.) | arXiv 2202.13669 |
| PAP-5 | Donut: OCR-free Document Understanding Transformer (Kim et al.) | arXiv 2111.15664 |
| PAP-6 | Pix2Struct (Lee et al.) | arXiv 2210.03347 |
| PAP-7 | DocLayNet (Pfitzmann et al.) | arXiv 2206.01062 |
| PAP-8 | Docling Technical Report (Auer et al.) | arXiv 2408.09869 |
| PAP-9 | TableFormer (Nassar et al.) | arXiv 2203.01017 |
| PAP-10 | PubTables-1M (Smock et al.) | arXiv 2110.00061 |
| PAP-11 | Image-based table recognition: PubTabNet and TEDS (Zhong et al.) | arXiv 1911.10683 |
| PAP-12 | GriTS (Smock et al.) | arXiv 2203.12555 |
| PAP-13 | DBNet: differentiable binarization (Liao et al.) | arXiv 1911.08947 |
| PAP-14 | CRNN (Shi et al.) | arXiv 1507.05717 |
| PAP-15 | EAST (Zhou et al.) | arXiv 1704.03155 |
| PAP-16 | CRAFT (Baek et al.) | arXiv 1904.01941 |
| PAP-17 | PP-OCR (Du et al.) | arXiv 2009.09941 |
| PAP-18 | PaddleOCR 3.0 Technical Report (Cui et al.) | arXiv 2507.05595 |
| PAP-19 | TrOCR (Li et al.) | arXiv 2109.10282 |
| PAP-20 | PARSeq (Bautista & Atienza) | arXiv 2207.06966 |
| PAP-21 | On Calibration of Modern Neural Networks (Guo et al.) | arXiv 1706.04599 |
| PAP-22 | Selective Classification for Deep Neural Networks (Geifman & El-Yaniv) | arXiv 1705.08500 |
| PAP-23 | A Gentle Introduction to Conformal Prediction (Angelopoulos & Bates) | arXiv 2107.07511 |
| PAP-24 | LoRA (Hu et al.) | arXiv 2106.09685 |
| PAP-25 | QLoRA (Dettmers et al.) | arXiv 2305.14314 |
| PAP-26 | Efficient Guided Generation for LLMs (Willard & Louf; Outlines) | arXiv 2307.09702 |
| PAP-27 | DocILE Benchmark (Šimsa et al.) | arXiv 2302.05658 |
| PAP-28 | FUNSD (Jaume et al.) | arXiv 1905.13538 |
| PAP-29 | ICDAR 2019 SROIE competition report (Huang et al.) | arXiv 2103.10213 |
| PAP-30 | RT-DETR: DETRs Beat YOLOs on Real-time Object Detection (Zhao et al.) | arXiv 2304.08069 |
| PAP-31 | Leakage and the Reproducibility Crisis in ML-based Science (Kapoor & Narayanan) | arXiv 2207.07048 |
| PAP-32 | DocVQA (Mathew et al.) | arXiv 2007.00398 |
| PAP-33 | Scene Text Visual Question Answering (Biten et al.). The abstract mentions "a new evaluation metric"; the name ANLS appears in the paper body (not re-read in this session). | arXiv 1905.13648 |
| PAP-34 | DETR: End-to-End Object Detection with Transformers (Carion et al.) | arXiv 2005.12872 |
| PAP-35 | BROS (Hong et al.) | arXiv 2108.04539 |
| PAP-36 | Chargrid (Katti et al.) | arXiv 1809.08799 |
| PAP-37 | R. Smith, "An Overview of the Tesseract OCR Engine", ICDAR 2007, pp. 629–633 | DOI 10.1109/ICDAR.2007.4376991 |
| PAP-38 | J. Sauvola & M. Pietikäinen, "Adaptive document image binarization", Pattern Recognition 33(2), 2000 | DOI 10.1016/S0031-3203(99)00055-2 |
| PAP-39 | PubLayNet (Zhong et al.) | arXiv 1908.07836 |
| PAP-40 | LayoutParser (Shen et al.) | arXiv 2103.15348 |
| PAP-41 | CORD: A Consolidated Receipt Dataset for Post-OCR Parsing (Park et al., NeurIPS 2019 Document Intelligence workshop). Not on arXiv. | https://openreview.net/forum?id=SJl3z659UH |
| PAP-42 | PaddleOCR-VL (Cui et al.) | arXiv 2510.14528 |

Cited but **not** re-checked in this session: Korthikanti et al. 2022, "Reducing Activation
Recomputation in Large Transformer Models" (arXiv 2205.05198, used only for the activation-memory
formula); Otsu 1979; Zuiderveld 1994 (CLAHE); Kuhn 1955 (Hungarian method); Koehn 2004 (paired
bootstrap); Efron & Tibshirani 1993.

## Could not verify

These gaps are deliberate open items, not oversights. Each is either listed as an assumption in
the proposal (section M.1) or measured by an experiment.

**VRAM and RAM requirements**

- No primary source states VRAM for PaddleOCR, PP-StructureV3, PaddleOCR-VL, Docling, Marker,
  Surya, dots.ocr, DeepSeek-OCR or Granite Vision.
- The memory figures in the proposal are therefore estimates (G.3) or future measurements.

**Weight licenses not stated separately**

- docTR, EasyOCR and the PP-OCRv6 weights. Only PP-OCRv5 was checked.

**Capabilities**

- Whether RapidOCR or PaddleOCR can return word-level boxes, not only line boxes.
- Whether Qwen3-VL merges 2×2 patches into one visual token (assumption A-6).

**Install and runtime support**

- Whether PaddlePaddle and PyTorch can share one CUDA environment cleanly.
- WSL2 support for PaddlePaddle: its docs mention Docker, not WSL.
- Whether Docker Engine (not Desktop) with the NVIDIA Container Toolkit inside WSL2 is officially
  supported. The toolkit's own pages do not mention WSL.
- A native (non-Docker) Ollama GPU install inside WSL2: Ollama's docs cover Docker on WSL2 and
  native Windows only.
- Whether FastAPI officially supports Starlette's `RequestBodyLimitMiddleware`.

**Datasets**

- The licenses of SROIE, DocILE, DocVQA and WildReceipt; the original FinTabNet license.
- Microsoft's own data license for PubTables-1M (only the Hugging Face tag was found).

**Models**

- Parameter counts for TableFormer, GeoLayoutLM and donut-base-finetuned-cord-v2.
- Whether the Gemma 4 license adds prohibited-use terms on top of Apache-2.0.
