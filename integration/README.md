# Marketplace Label Manager – Snapdeal add-on

Integration module, not a full replacement for your current website. The public page was inspected, but the GitHub repository, framework, existing endpoints, field IDs and hosting configuration were not supplied. The core processor works independently of Flask; the Flask adapter is an optional example. Keep the original app and all existing marketplace logic.

## What is included
- `snapdeal.py`: label/invoice recognition, dynamic bounds, original courier Code128 decoding, full-width vector-preserving label placement, enlarged Code128 + bold AWB, 203 DPI output barcode verification, bulk handling, input limits and safe error handling.
- `snapdeal_routes.py`: optional Flask endpoint, direct PDF download, no server-side output file.
- `snapdeal_frontend.js`: optional frontend helper for that endpoint.
- `requirements-snapdeal.txt`: merge these packages into the existing requirements.txt; do not replace existing dependencies. The preferred decoder is zxing-cpp; pyzbar is an optional fallback if already installed with libzbar.
- `test_snapdeal.py`: regression test against the supplied original two-page sample. It checks the particular sample's barcode values and expects one label and one invoice. The original customer PDF is not included in this ZIP.

## Add to existing website
1. Copy `snapdeal.py` next to the existing backend module. Merge dependency lines into the current requirements.txt. Install locally first.
2. In the existing Label Cropper and AWB Paste marketplace dropdowns add `<option value="snapdeal">Snapdeal</option>`. Enable Snapdeal for AWB Paste, and update the header and help text. Keep current choices intact. For Snapdeal, disable the invoice-inclusion option (both modes remove invoices). Default AWB Paste size is 4x6.
3. Prefer integrating directly into the existing handlers, passing the uploaded PDF bytes:

```python
from snapdeal import process_snapdeal, SnapdealError

# Within existing Label Cropper handler, before existing marketplace branches:
if marketplace.lower() == 'snapdeal':
    output_pdf = process_snapdeal(pdf_bytes, mode='crop', size='4x6')
    # Return output_pdf using your existing download mechanism.

# Within existing AWB Paste handler:
if marketplace.lower() == 'snapdeal':
    output_pdf = process_snapdeal(pdf_bytes, mode='awb', size='4x6')
    # Return output_pdf using your existing download mechanism.
```

Use your real variable names, return logic and selected size mapping. Supported sizes: `4x6`, `a4`, `original`, or a `(width_pt, height_pt)` tuple. Handle SnapdealError as an input error, not a server error. The cropper has no extra barcode, AWB Paste adds one. If your current frontend sends different values, map those before calling the module.

### Alternative: separate Flask route
If the original app is Flask, copy `snapdeal_routes.py` and register its blueprint once after creating the app:

```python
from snapdeal_routes import snapdeal_bp
app.register_blueprint(snapdeal_bp)
```

Use your existing authentication/CSRF/rate-limit middleware for the added route. Configure a global multipart request limit (e.g. 32 MB), worker timeouts and concurrency appropriately without weakening the original site's restrictions. Load `snapdeal_frontend.js` as a script in your template and, inside your existing async submit handlers, intercept Snapdeal only:

```js
if (marketplace === 'snapdeal') {
  await processSnapdeal(file, 'crop', selectedSize);
  return;
}
// In the AWB Paste handler instead:
if (marketplace === 'snapdeal') {
  await processSnapdeal(file, 'awb', '4x6');
  return;
}
```

Catch errors in the existing UI. Existing Amazon/Flipkart/Meesho behavior stays untouched. With this separate route, downloads are returned immediately without temporary storage, rather than using the current 20-minute result mechanism. If you want identical result behavior, integrate with the existing handlers instead.

## Test and deploy on Render
- Run `pip install -r requirements-snapdeal.txt` in a suitable environment.
- Run `python test_snapdeal.py /path/to/original-sample.pdf` with the sample shared for this task.
- Test a multi-order PDF with different AWBs, other couriers and long addresses before production. Unknown layouts, encrypted PDFs, unrecognized pages, ambiguous/undecodable AWBs or too-small outputs are rejected rather than guessing. Scanned-only PDFs and non-Code128 courier barcodes are not supported by this version. Geometry is based on the visible text/images/vector drawings and may need adaptation for different Snapdeal templates.
- Commit changes to your existing GitHub repo and redeploy the current Render service. Keep the existing start command, and confirm the dependency build succeeds. No change has been made to your live site.

## Validation performed
Original supplied two-page PDF: label crop and AWB Paste both returned one 288 x 432 pt (4 x 6 inch) page. Original courier and Snapdeal reference barcodes were digitally read from both outputs, and the added AWB decoded at 203 DPI. A repeated sample PDF returned two labels; an invoice-only PDF was rejected. The local environment used pyzbar/libzbar; the preferred zxing-cpp and the Flask route were not run in this environment. Actual printer and physical scanner testing not performed. Verify invoice handling against your marketplace's shipment requirements; output omits invoice pages, not the original source PDF.
