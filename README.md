# Label Manager — approved layouts

Standalone FastAPI service for Amazon, Flipkart, Meesho and Snapdeal. It replaces the previous standalone Label Manager package, not the older database-backed website or account system. No PostgreSQL or DATABASE_URL is needed.

## Approved modes

| Marketplace | Label Cropper | AWB Paste |
|---|---|---|
| Amazon | Preserve original 595×842 pt label, append only bold 19pt SKU + Qty above routing boxes, omit separate invoice pages | Disabled |
| Flipkart | Precisely crop the upper label to its native size, remove the lower invoice and retain original barcodes | Disabled |
| Meesho | Trim exterior white space, keep label and invoice | 4×6 in, retain label and invoice, medium AWB barcode (85% previous width, 75% previous height) and 15pt bold AWB |
| Snapdeal | Existing label-only processor; invoice removed | Existing large AWB processor; invoice removed |

Amazon supports the supplied invoice table format and label-followed-by-complete-invoice sequence. Image-only labels are associated by page order, not independent order-ID recognition. Verify the order IDs before printing; do not reorder pages. If all SKUs cannot fit in the approved blank strip, it rejects the PDF rather than covering a shipping detail. Unrecognized page layouts, ambiguous AWBs and insufficient barcode space also stop processing instead of returning partially processed orders. Flipkart crops at the actual cut line and preserves native label dimensions. Meesho copies original vector bar patterns and verifies the decoded AWB at 203 DPI. Other formats and physical printer/scanner behavior are not guaranteed.

## Deploy on GitHub and Render

1. Back up the repository currently connected to your standalone Label Manager service. Create a test branch or private test repository; do not replace the old database-backed app without a backup.
2. Extract the ZIP, upload its contents to the repository root (including `static/` and `render.yaml`), and commit. Do not upload original customer PDFs or passwords.
3. On Render, create a Python Web Service connected to this repo/branch, or update the existing **standalone** Label Manager service if it already uses this project. Using the existing service keeps its URL. Set Root Directory blank if files are at repo root.
4. Build command: `pip install -r requirements.txt`
5. Start command: `uvicorn web_app:app --host 0.0.0.0 --port $PORT --workers 1`
6. Health check: `/health`. Set `APP_USERNAME=seller` and `APP_PASSWORD` to a strong private password under Environment. Do not commit credentials. Authentication is optional in code if APP_PASSWORD is blank, so configure it before accepting real customer data. No DATABASE_URL required. Do not delete the old database itself.
7. Save settings, deploy latest commit, inspect logs and test each mode before shipping. If you use Render Blueprints for a new service, `render.yaml` defines the same commands and a generated password.

## Local run / tests

```
python -m pip install -r requirements.txt
python -m uvicorn web_app:app --host 127.0.0.1 --port 8000 --workers 1
```

Open http://127.0.0.1:8000. For regression testing, install `httpx` and keep the four private original PDFs (and optionally approved PDFs) in a separate local directory:

```
python -m pip install httpx
python smoke_test.py /path/to/private/sample_folder
```

Tested locally on all four original PDFs (15 source orders), all six enabled marketplace/mode combinations through the API, with password authentication enabled. Amazon and Flipkart render comparisons matched approved samples pixel-for-pixel. Meesho medium sample matched 10 pages pixel-for-pixel; page 9 differed by 129 pixels in one barcode edge at 144 DPI, with correct barcode decode. All 11 Meesho and the Snapdeal output barcode checks passed at 203 DPI. Amazon quantity extraction also passed an in-memory altered quantity and repeated-group test. The local environment used PyZbar fallback; the production zxing-cpp installation and actual Render deployment have not been tested here. Physically scan a printed sample before dispatch.

Original PDFs and customer details are not included in this repository. Application processes uploads in memory and returns PDF downloads. Review service access settings and deploy privately when processing customer data.
