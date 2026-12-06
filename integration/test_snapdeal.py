"""Run: python test_snapdeal.py /path/to/original.pdf"""
import sys
from pathlib import Path
import fitz
from snapdeal import process_snapdeal, _decode, _render, SnapdealError

raw=Path(sys.argv[1]).read_bytes()
for mode in ('crop','awb'):
    result=process_snapdeal(raw,mode)
    with fitz.open(stream=result,filetype='pdf') as out:
        assert len(out)==1
        p=out[0]
        assert (p.rect.width,p.rect.height)==(288,432)
        assert 'TAX INVOICE' not in p.get_text()
        for word in ('DELIVERY ADDRESS','SUBORDER CODE','SHIPPED FROM','GSTIN','QUANTITY','Snapdeal Reference No'):
            assert word in p.get_text(),word
        assert {'SF4581820451SDM','SLP5250031101'} <= _decode(_render(p,fitz.Rect(0,0,288,300),300))
        if mode=='awb':
            assert _decode(_render(p,fitz.Rect(0,310,288,405),203))=={'SF4581820451SDM'}
        p.get_pixmap(dpi=150).save(f'snapdeal_test_{mode}.png')
        Path(f'snapdeal_test_{mode}.pdf').write_bytes(result)
    print(mode,'PASS: single 4x6 label, original barcodes readable, invoice omitted')
with fitz.open(stream=raw,filetype='pdf') as src, fitz.open() as bulk:
    bulk.insert_pdf(src);bulk.insert_pdf(src)
    with fitz.open(stream=process_snapdeal(bulk.tobytes()),filetype='pdf') as out:
        assert len(out)==2
    with fitz.open() as invoice:
        invoice.insert_pdf(src,from_page=1,to_page=1)
        try: process_snapdeal(invoice.tobytes())
        except SnapdealError: pass
        else: raise AssertionError('Invoice-only accepted')
print('Bulk repeated sample and invoice-only rejection: PASS')
