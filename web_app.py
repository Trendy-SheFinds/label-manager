"""Standalone Label Manager. No database or persistent uploads."""
import os
import secrets
import logging
from threading import Lock
from pathlib import Path
from fastapi import FastAPI, File, Form, UploadFile, Request
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security.utils import get_authorization_scheme_param
import base64
from starlette.concurrency import run_in_threadpool
from snapdeal import SnapdealError, MAX_BYTES
from marketplace import process_marketplace, MARKETS

ROOT = Path(__file__).resolve().parent
app = FastAPI(title='Label Manager', docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/static', StaticFiles(directory=ROOT/'static'), name='static')
PASSWORD = os.getenv('APP_PASSWORD', '')
USER = os.getenv('APP_USERNAME', 'seller')
PDF_LOCK = Lock()

def process_serial(*args):
    with PDF_LOCK:
        return process_marketplace(*args)

@app.middleware('http')
async def safeguards(request: Request, call_next):
    if request.url.path != '/health' and PASSWORD:
        scheme, token = get_authorization_scheme_param(request.headers.get('Authorization'))
        try:
            username, password = base64.b64decode(token, validate=True).decode('utf-8').split(':', 1) if scheme.lower()=='basic' else ('','')
        except (ValueError, UnicodeError):
            username, password = '', ''
        if not (secrets.compare_digest(username.encode(), USER.encode()) and secrets.compare_digest(password.encode(), PASSWORD.encode())):
            return Response('Authentication required', status_code=401, headers={'WWW-Authenticate':'Basic realm="Label Manager", charset="UTF-8"','Cache-Control':'no-store'})
    if request.method == 'POST':
        try:
            length = int(request.headers.get('content-length','0'))
        except ValueError:
            return JSONResponse({'error':'Invalid request length.'}, status_code=400)
        if length > MAX_BYTES + 1024*1024:
            return JSONResponse({'error':'Maximum PDF size is 30 MB.'}, status_code=413)
        if length <= 0:
            return JSONResponse({'error':'Content-Length is required.'}, status_code=411)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store, private'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return response

@app.get('/')
async def home():
    return FileResponse(ROOT/'static'/'index.html')

@app.get('/health')
async def health():
    return {'status':'ok'}

@app.post('/api/process')
@app.post('/api/snapdeal/process')
async def process(file: UploadFile=File(...), mode: str=Form('awb'), size: str=Form('4x6'), marketplace: str=Form('snapdeal'), pages: str=Form(''), crop_box: str=Form(''), awb_override: str=Form('')):
    try:
        raw = await file.read(MAX_BYTES+1)
        if size not in ('4x6','a4','original'):
            raise SnapdealError('Select a valid output size.')
        result = await run_in_threadpool(process_serial, raw, marketplace, mode, size, pages, crop_box, awb_override)
        return Response(result, media_type='application/pdf', headers={'Content-Disposition':f'attachment; filename="{MARKETS[marketplace]}_{mode}_labels.pdf"'})
    except SnapdealError as exc:
        return JSONResponse({'error':str(exc)},status_code=400)
    except Exception:
        # Do not log uploaded content, AWB, names or addresses.
        logging.error('PDF processing failed unexpectedly')
        return JSONResponse({'error':'PDF processing failed. Try an original marketplace PDF.'},status_code=500)
    finally:
        await file.close()
