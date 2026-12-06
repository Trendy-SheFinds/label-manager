"""Local API smoke test; needs httpx and the original user sample, not included."""
import sys
from pathlib import Path
from fastapi.testclient import TestClient
import fitz
from web_app import app
from snapdeal import _decode,_render
raw=Path(sys.argv[1]).read_bytes()
with TestClient(app) as client:
    assert client.get('/health').json()=={'status':'ok'}
    assert client.get('/').status_code==200
    assert client.get('/static/app.js').status_code==200
    for mode in ('crop','awb'):
        res=client.post('/api/snapdeal/process',files={'file':('sample.pdf',raw,'application/pdf')},data={'mode':mode,'size':'4x6'})
        assert res.status_code==200,res.text[:300] if res.status_code!=200 else ''
        with fitz.open(stream=res.content,filetype='pdf') as doc:
            assert len(doc)==1
            p=doc[0]; assert (p.rect.width,p.rect.height)==(288,432)
            assert 'TAX INVOICE' not in p.get_text()
            assert {'SF4581820451SDM','SLP5250031101'} <= _decode(_render(p,fitz.Rect(0,0,288,300),300))
            if mode=='awb': assert _decode(_render(p,fitz.Rect(0,310,288,405),203))=={'SF4581820451SDM'}
        print(mode,'PASS')
    bad=client.post('/api/snapdeal/process',files={'file':('bad.pdf',b'bad','application/pdf')}); assert bad.status_code==400
    with fitz.open(stream=raw,filetype='pdf') as original,fitz.open() as repeated:
        repeated.insert_pdf(original);repeated.insert_pdf(original)
        res=client.post('/api/snapdeal/process',files={'file':('bulk.pdf',repeated.tobytes(),'application/pdf')})
        assert res.status_code==200
        with fitz.open(stream=res.content,filetype='pdf') as doc: assert len(doc)==2
    print('Health, home, both API modes, invalid input and bulk repeated sample PASS')
