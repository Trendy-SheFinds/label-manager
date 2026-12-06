# Snapdeal Label Manager — GitHub / Render ready

This is a **standalone Snapdeal-only web app**, not the original Marketplace Label Manager's full source code. It does not implement Amazon, Flipkart, Meesho, existing user accounts, or any previous database features. Do not overwrite that repository/service with this package. Deploy separately. The `integration/` directory contains the previous optional Flask adapter and guide for integrating into the existing application after obtaining its source.

## Direct deploy (no coding)
1. Extract the ZIP. Make a new private GitHub repository `snapdeal-label-manager`.
2. Upload the extracted files and directories into the repository root (not the ZIP itself). Check `web_app.py`, `requirements.txt`, `render.yaml`, `snapdeal.py`, and `static/` appear at the top level. Commit.
3. Render Dashboard → New → Web Service → select the new GitHub repo. Choose Python, free for testing, branch main, root directory blank. Build command `pip install -r requirements.txt`; start command `uvicorn web_app:app --host 0.0.0.0 --port $PORT --workers 1`. Advanced health check path `/health`.
4. Set environment variables `APP_USERNAME=seller` and `APP_PASSWORD` to your own long unique password. Do not commit passwords. This enables HTTP Basic authentication over Render HTTPS. No `DATABASE_URL` needed. Deploy.
5. Alternatively use New → Blueprint and select the repository; `render.yaml` supplies configuration and generates a password (view it in Render Environment). Choose one deployment method, not both.
6. Open the new service URL, log in, and test both tabs with your original Snapdeal PDF. Never upload customer PDFs to GitHub.

## Local testing
`pip install -r requirements.txt` then `uvicorn web_app:app --host 127.0.0.1 --port 8000`. Visit `http://127.0.0.1:8000`. For a local smoke test without password, `python smoke_test.py /path/to/original.pdf`. This optional test also requires `httpx` (`pip install httpx`).

## Limits and behavior
Both modes remove separate tax invoice pages, preserve the original shipping label via vector PDF placement, and default to 4×6 in. AWB mode reads the top courier Code128 and adds a large barcode and bold number below the label; verifies at 203 DPI. No app-managed saved PDFs or PostgreSQL. Multipart upload may be temporarily spooled by the framework; it is closed after processing. Bulk PDFs up to 30 MB / 200 input pages. Unknown layouts, scanned-only PDFs, rotated pages and non-Code128 AWBs are rejected rather than guessed. One original sample validated; test different orders/couriers and your physical scanner. Check marketplace invoice requirements before shipping. Free Render is for testing and has spin-down and resource limits. Keep the original service/database untouched. To integrate into the original URL, obtain its actual repo and adapt the existing `web_app.py`, frontend and dependencies; resolve the existing database separately.
