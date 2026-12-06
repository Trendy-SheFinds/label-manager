"""Run python smoke_test.py /path/to/original-snapdeal.pdf (optional sample).
Generic fixtures are synthetic, not actual marketplace formats. pip install httpx first.
"""
from io import BytesIO
from pathlib import Path
import sys
import fitz
from reportlab.pdfgen import canvas
from reportlab.graphics.barcode import code128
from fastapi.testclient import TestClient
from web_app import app
from snapdeal import _decode,_render

def fixture(market,ambiguous=False,combined=False):
    b=BytesIO(); c=canvas.Canvas(b,pagesize=(297.64,419.53))
    c.setFont('Helvetica-Bold',13);c.drawString(15,397,market+' Shipping Label')
    c.setFont('Helvetica',10);c.drawString(15,373,'Delivery Address: Synthetic test recipient')
    c.drawString(15,350,('Courier code: ' if ambiguous else 'AWB: ')+'TEST123456789')
    code128.Code128('TEST123456789',barWidth=.8,barHeight=28).drawOn(c,15,310)
    c.drawString(15,295,'Order reference: ORDER1234567')
    code128.Code128('ORDER1234567',barWidth=.7,barHeight=22).drawOn(c,15,267)
    c.drawString(15,250,'SKU: TEST-SKU | Quantity: 1')
    if combined: c.drawString(15,95,'TAX INVOICE');c.drawString(15,70,'Invoice number: TEST001')
    c.showPage();c.drawString(15,390,'TAX INVOICE');c.drawString(15,370,'Invoice number: TEST001');c.showPage();c.save()
    return b.getvalue()

with TestClient(app) as client:
    assert client.get('/health').json()=={'status':'ok'}
    html=client.get('/').text
    assert '<title>Label Manager</title>' in html
    assert all(f'value="{m}"' in html for m in ('amazon','flipkart','meesho','snapdeal'))
    def post(raw,market,mode='awb',**kwargs):
        return client.post('/api/process',files={'file':('sample.pdf',raw,'application/pdf')},data={'marketplace':market,'mode':mode,'size':'4x6',**kwargs})
    def verify(res,mode,awb,count=1):
        assert res.status_code==200,res.text[:500]
        with fitz.open(stream=res.content,filetype='pdf') as doc:
            assert len(doc)==count
            for p in doc:
                assert (p.rect.width,p.rect.height)==(288,432)
                assert 'TAX INVOICE' not in p.get_text()
                if mode=='awb': assert _decode(_render(p,fitz.Rect(0,310,288,405),203))=={awb}
    for market in ('amazon','flipkart','meesho'):
        raw=fixture(market)
        for mode in ('crop','awb'):
            verify(post(raw,market,mode),mode,'TEST123456789')
        assert post(fixture(market,ambiguous=True),market).status_code==400
        verify(post(fixture(market,ambiguous=True),market,awb_override='TEST123456789'),'awb','TEST123456789')
        assert post(raw,market,awb_override='WRONG1234567').status_code==400
        assert post(fixture(market,combined=True),market).status_code==400
        verify(post(fixture(market,combined=True),market,pages='1',crop_box='0,0,100,55'),'awb','TEST123456789')
        with fitz.open(stream=raw,filetype='pdf') as src,fitz.open() as bulk:
            bulk.insert_pdf(src);bulk.insert_pdf(src)
            verify(post(bulk.tobytes(),market),'awb','TEST123456789',2)
        print(market,'synthetic: crop, AWB, ambiguity, override, combined layout fallback and bulk PASS')
    if len(sys.argv)>1:
        raw=Path(sys.argv[1]).read_bytes()
        for mode in ('crop','awb'):
            res=post(raw,'snapdeal',mode)
            verify(res,mode,'SF4581820451SDM')
            with fitz.open(stream=res.content,filetype='pdf') as doc:
                assert {'SF4581820451SDM','SLP5250031101'} <= _decode(_render(doc[0],fitz.Rect(0,0,288,300),300))
            print('Snapdeal original sample',mode,'PASS')
    assert post(b'bad','amazon').status_code==400
    assert post(b'bad','unknown').status_code==400
    print('Health, UI options, and invalid-input checks PASS')
