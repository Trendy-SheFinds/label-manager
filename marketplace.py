"""Conservative multi-market label processing. Snapdeal retains its tested layout."""
import re
import fitz
from PIL import ImageOps
from snapdeal import (process_snapdeal, SnapdealError, MAX_BYTES, MAX_PAGES,
                      _render, _decode, _page_size, _fit, _stamp_awb)

MARKETS = {'amazon':'Amazon', 'flipkart':'Flipkart', 'meesho':'Meesho', 'snapdeal':'Snapdeal'}
CUE = re.compile(r'\b(?:AWB(?:\s*(?:NO\.?|NUMBER|ID))?|AIR\s*WAYBILL|WAYBILL|TRACKING\s*(?:NO\.?|NUMBER|ID|CODE|#)|CONSIGNMENT\s*(?:NO\.?|NUMBER))\b', re.I)
SHIPPING = re.compile(r'\b(?:SHIPPING\s+LABEL|DELIVERY\s+ADDRESS|SHIP\s+TO|SHIPPED\s+FROM|SHIP\s+FROM|DELIVER\s+TO|SHIPPING\s+ADDRESS|RETURN\s+ADDRESS)\b', re.I)
INVOICE = re.compile(r'\b(?:TAX\s+INVOICE|INVOICE\s+NUMBER|INVOICE\s+NO\.?|COMMERCIAL\s+INVOICE|BILL\s+OF\s+SUPPLY)\b', re.I)
AWB_FORMAT = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{5,63}\Z')

def selected_pages(spec, total):
    if not spec.strip(): return None
    pages=set()
    for token in spec.split(','):
        if not re.fullmatch(r'\s*\d{1,3}(?:\s*-\s*\d{1,3})?\s*',token):
            raise SnapdealError('Enter label page numbers like 1,3,5-7.')
        ends=list(map(int,token.split('-'))); a,b=ends[0],ends[-1]
        if not 1<=a<=b<=total: raise SnapdealError('Label page selection is out of range.')
        pages.update(range(a,b+1))
    return pages

def manual_awbs(spec, total):
    if not spec.strip(): return {}, None
    if AWB_FORMAT.fullmatch(spec.strip()): return {}, spec.strip()
    values={}
    for token in spec.split(','):
        match=re.fullmatch(r'\s*(\d{1,3})\s*:\s*([A-Za-z0-9-]{6,64})\s*',token)
        if not match or not AWB_FORMAT.fullmatch(match[2]): raise SnapdealError('Enter one AWB or page:AWB pairs, e.g. 1:ABC123456,3:DEF123456.')
        i=int(match[1]);
        if not 1<=i<=total or i in values: raise SnapdealError('Invalid or duplicate manual AWB page.')
        values[i]=match[2]
    return values,None

def crop_region(page,spec):
    if not spec.strip(): return page.rect
    try:
        x,y,w,h=map(float,spec.split(','))
    except (ValueError,TypeError): raise SnapdealError('Crop box needs four percentages: left,top,width,height.')
    if not (0<=x<100 and 0<=y<100 and 0<w<=100-x and 0<h<=100-y):
        raise SnapdealError('Crop percentages must fit inside the page.')
    r=page.rect
    return fitz.Rect(r.x0+r.width*x/100,r.y0+r.height*y/100,r.x0+r.width*(x+w)/100,r.y0+r.height*(y+h)/100)

def ink_bounds(page,region):
    # Trim only exterior whitespace; include all printed content in selected region.
    pix=page.get_pixmap(dpi=144,clip=region,colorspace=fitz.csGRAY,alpha=False)
    from PIL import Image
    img=Image.frombytes('L',(pix.width,pix.height),pix.samples)
    box=ImageOps.invert(img).point(lambda n:255 if n>=15 else 0).getbbox()
    if not box: raise SnapdealError('Selected label area is blank.')
    x0,y0,x1,y1=box
    r=fitz.Rect((pix.x+x0)/2-1,(pix.y+y0)/2-1,(pix.x+x1)/2+1,(pix.y+y1)/2+1)&region
    if r.width<40 or r.height<40: raise SnapdealError('Label area is too small.')
    return r

def find_awb(page,region,manual=None):
    # Never guess between a courier AWB and an order/reference barcode.
    decoded=set()
    for dpi in (203,300,450):
        decoded |= _decode(ImageOps.expand(_render(page,region,dpi),border=25,fill=255))
        if manual and manual in decoded: return manual
    if manual: raise SnapdealError('Manual AWB does not match a decoded Code128 barcode on this page.')
    lines=page.get_text(clip=region).splitlines()
    matches=set()
    for i,line in enumerate(lines):
        cue=CUE.search(line)
        if not cue: continue
        nearby=line[cue.end():]
        for value in decoded:
            if not AWB_FORMAT.fullmatch(value): continue
            if re.search(r'(?<![A-Za-z0-9-])'+re.escape(value)+r'(?![A-Za-z0-9-])',nearby,re.I):
                matches.add(value)
            elif not nearby.strip(' :#.-') and i+1<len(lines) and lines[i+1].strip()==value:
                matches.add(value)
    if len(matches)==1: return next(iter(matches))
    raise SnapdealError('Courier AWB not uniquely identified. Enter the printed courier AWB in Advanced options (it must match an original Code128 barcode).')

def process_marketplace(raw, marketplace='snapdeal', mode='awb', size='4x6', pages='', crop_box='', awb_override=''):
    if marketplace not in MARKETS: raise SnapdealError('Select a supported marketplace.')
    if mode not in ('crop','awb'): raise SnapdealError('Select a valid processing mode.')
    if marketplace=='snapdeal':
        if any(s.strip() for s in (pages,crop_box,awb_override)): raise SnapdealError('Snapdeal uses the automatic verified layout; clear advanced options.')
        return process_snapdeal(raw,mode,size)
    if not raw or len(raw)>MAX_BYTES or b'%PDF-' not in raw[:1024]: raise SnapdealError('Upload a valid PDF up to 30 MB.')
    try: source=fitz.open(stream=raw,filetype='pdf')
    except Exception as exc: raise SnapdealError('Unable to open PDF.') from exc
    with source,fitz.open() as output:
        if source.needs_pass or not 1<=len(source)<=MAX_PAGES: raise SnapdealError('PDF is password-protected or exceeds 200 pages.')
        chosen=selected_pages(pages,len(source)); overrides,single=manual_awbs(awb_override,len(source)) if mode=='awb' else ({},None)
        used=set()
        for i,p in enumerate(source,1):
            if chosen is not None and i not in chosen: continue
            try:
                if p.rotation or not (100<=p.rect.width<=1500 and 100<=p.rect.height<=2000): raise SnapdealError('Unsupported page rotation or size.')
                region=crop_region(p,crop_box)
                text=' '.join(p.get_text(clip=region).split())
                invoice=bool(INVOICE.search(text)); shipping=bool(SHIPPING.search(text) or CUE.search(text))
                if invoice and not shipping:
                    if chosen is not None: raise SnapdealError('Selected area appears to be an invoice, not a label.')
                    continue
                if invoice and shipping: raise SnapdealError('Possible combined label/invoice. Use Advanced options to select only the shipping label region.')
                if not shipping and chosen is None: raise SnapdealError('Unrecognized label layout. Select the shipping label page numbers in Advanced options.')
                bounds=ink_bounds(p,region)
                awb=None
                if mode=='awb':
                    if single and len(output): raise SnapdealError('For multiple labels use page:AWB pairs rather than one AWB.')
                    awb=find_awb(p,region,overrides.get(i,single))
                    if i in overrides: used.add(i)
                w,h=_page_size(size,p); target=output.new_page(width=w,height=h)
                area=fitz.Rect(5,5,w-5,h*.70 if mode=='awb' else h-5)
                dest=_fit(bounds,area)
                target.show_pdf_page(dest,source,i-1,clip=bounds,keep_proportion=True)
                if awb: _stamp_awb(target,awb,max(dest.y1+12,h*315/432))
            except SnapdealError as exc: raise SnapdealError(f'Page {i}: {exc}') from exc
        if not len(output): raise SnapdealError('No shipping labels found.')
        if set(overrides)!=used: raise SnapdealError('A manual AWB refers to a skipped/non-label page.')
        return output.tobytes(garbage=4,deflate=True)
