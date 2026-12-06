"""Run against private original/approved sample PDFs; none are shipped in ZIP.
python smoke_test.py /path/to/sample_folder
"""
from pathlib import Path
import sys, fitz
from PIL import Image,ImageChops
import asyncio, httpx
from marketplace import process_marketplace, amazon_items, SnapdealError
from web_app import app, USER, PASSWORD

root=Path(sys.argv[1])
samples={'amazon':'159699739906020792.pdf','flipkart':'invoice_labels_1796443611138.pdf','meesho':'Meesho Order.pdf','snapdeal':'S0d413_INVOICE_Dropship_1796099508242(1).pdf'}
class Client:
    def request(self, method, path, **kwargs):
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',auth=(USER,PASSWORD) if PASSWORD else None) as c:
                return await c.request(method,path,**kwargs)
        return asyncio.run(run())
    def get(self,path,**kwargs): return self.request('GET',path,**kwargs)
    def post(self,path,**kwargs): return self.request('POST',path,**kwargs)
client=Client()
assert client.get('/health').status_code==200
assert 'Label Manager' in client.get('/').text
assert client.get('/static/app.js').status_code==200
results={}
for m,name in samples.items():
    raw=(root/name).read_bytes()
    for mode in (('crop','awb') if m in ('meesho','snapdeal') else ('crop',)):
        r=client.post('/api/process',data={'marketplace':m,'mode':mode,'size':'4x6'},files={'file':('sample.pdf',raw,'application/pdf')})
        assert r.status_code==200,(m,mode,r.text[:500]); results[m,mode]=r.content
        with fitz.open(stream=r.content,filetype='pdf') as d:
            assert len(d)=={'amazon':1,'flipkart':2,'meesho':11,'snapdeal':1}[m]
            if mode=='awb': assert all(p.rect.width==288 and p.rect.height==432 for p in d)
            print(m,mode,len(d),'pages PASS')
    if m in ('amazon','flipkart'):
        r=client.post('/api/process',data={'marketplace':m,'mode':'awb'},files={'file':('sample.pdf',raw,'application/pdf')});assert r.status_code==400
# Compare rendered results to the user's approved layouts, if they are in the private sample directory.
refs={('amazon','crop'):'Amazon_Label_Bold_SKU_Qty.pdf',('flipkart','crop'):'Flipkart_Labels_Only.pdf',('meesho','awb'):'Meesho_11_Labels_With_Invoice_Medium_AWB_4x6.pdf'}
for key,name in refs.items():
    if not (root/name).exists():continue
    with fitz.open(root/name) as a,fitz.open(stream=results[key],filetype='pdf') as b:
        assert len(a)==len(b)
        for p,q in zip(a,b):
            x,y=[z.get_pixmap(matrix=fitz.Matrix(2,2),colorspace=fitz.csGRAY,alpha=False) for z in (p,q)]
            assert (x.width,x.height)==(y.width,y.height)
            diff=ImageChops.difference(Image.frombytes('L',(x.width,x.height),x.samples),Image.frombytes('L',(y.width,y.height),y.samples))
            count=sum(diff.histogram()[1:]);assert count<200 if key[0]=='meesho' else count==0,(key,p.number,count)
        print(key,'approved layout comparison PASS')
# Verify SKU row association with differing quantities in an in-memory test copy.
with fitz.open(root/samples['amazon']) as d:
    p=d[1]; p.add_redact_annot(fitz.Rect(387,526,393,540),fill=(1,1,1));p.apply_redactions(images=0,graphics=0);p.insert_text((388.2,536),'3',fontsize=8,fontname='helv');assert [qty for _,qty in amazon_items(p)]==[1,3]
    with fitz.open() as combined:
        combined.insert_pdf(d);combined.insert_pdf(d)
        with fitz.open(stream=process_marketplace(combined.tobytes(),'amazon','crop'),filetype='pdf') as out:assert len(out)==2
    print('Amazon different Qty and repeated-group bulk PASS')
assert client.post('/api/process',files={'file':('bad.pdf',b'not a PDF','application/pdf')}).status_code==400
print('Invalid PDF and disabled AWB modes PASS')
