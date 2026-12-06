"""Dedicated, sample-based label processors. Reject unsupported layouts instead of guessing."""
import re
import fitz
from PIL import ImageOps
from snapdeal import (process_snapdeal, SnapdealError, MAX_BYTES, MAX_PAGES,
                      _render, _decode, _fit)

MARKETS = {'amazon':'Amazon','flipkart':'Flipkart','meesho':'Meesho','snapdeal':'Snapdeal'}
BLACK=(0,0,0)

def require(condition,message):
    if not condition: raise SnapdealError(message)

def bounds_of_ink(page, region=None, threshold=75):
    region=region or page.rect
    pix=page.get_pixmap(matrix=fitz.Matrix(2,2),clip=region,colorspace=fitz.csGRAY,alpha=False)
    from PIL import Image
    img=Image.frombytes('L',(pix.width,pix.height),pix.samples)
    box=ImageOps.invert(img).point(lambda n:255 if n>threshold else 0).getbbox()
    require(box is not None,'No printed content detected.')
    return fitz.Rect((pix.x+box[0])/2-1,(pix.y+box[1])/2-1,(pix.x+box[2])/2+1,(pix.y+box[3])/2+1)&region

def norm(page): return ' '.join(page.get_text().split())

def flipkart(source,out):
    for i,p in enumerate(source):
        t=norm(p).lower()
        require(all(x in t for x in ('awb no', 'sku id','not for resale','tax invoice')),f'Page {i+1}: unsupported Flipkart label/invoice layout.')
        tax=p.search_for('Tax Invoice')
        require(len(tax)==1,f'Page {i+1}: invoice separator is ambiguous.')
        lines=[d['rect'] for d in p.get_drawings() if d['rect'].width>p.rect.width*.65 and d['rect'].height<2 and 0<tax[0].y0-d['rect'].y0<25]
        require(len(lines)==1,f'Page {i+1}: Flipkart cut line not found.')
        sep=lines[0].y0
        area=fitz.Rect(0,0,p.rect.width,sep-2)
        # Match approved original-size crop: 2pt margin around the outer label border.
        bars=[d['rect'] for d in p.get_drawings() if d['rect'].width>p.rect.width*.25 and d['rect'].width<p.rect.width*.65 and d['rect'].height<2 and d['rect'].y1<sep-2]
        require(len(bars)>=2,f'Page {i+1}: label border not found.')
        top=min(bars,key=lambda r:r.y0); bottom=max(bars,key=lambda r:r.y1)
        require(abs(top.x0-bottom.x0)<2 and abs(top.x1-bottom.x1)<2 and bottom.y1-top.y0>p.rect.height*.25,f'Page {i+1}: invalid label boundary.')
        clip=fitz.Rect(min(top.x0,bottom.x0)-2,top.y0-2,max(top.x1,bottom.x1)+2,bottom.y1+2)&area
        require(all(fitz.Rect(w[:4]) in clip for w in p.get_text('words') if w[1]<sep-2),f'Page {i+1}: text outside detected crop; review layout.')
        # Remove hidden invoice content as well as visible invoice, preserving the label crop.
        out.insert_pdf(source,from_page=i,to_page=i)
        q=out[-1]
        q.add_redact_annot(fitz.Rect(0,sep-1,q.rect.width,q.rect.height),fill=None)
        q.apply_redactions(images=2,graphics=1,text=0)
        q.set_cropbox(clip)

def _amazon_sku(description):
    # Amazon commonly prints ASIN (seller SKU), with an optional pipe.
    # Some invoice variants explicitly print SKU instead. Preserve the SKU text.
    candidates=re.findall(r'(?<![A-Z0-9])[A-Z0-9]{10}\s*\(\s*([^()]+?)\s*\)',description,re.I)
    explicit=re.findall(r'(?im)^\s*(?:Seller\s+)?SKU(?:\s+(?:ID|Code))?\s*[:#]\s*([^\r\n]+)',description)
    candidates={x.strip() for x in candidates+explicit if x.strip()}
    require(len(candidates)==1,'Could not uniquely identify Amazon seller SKU in an invoice row.')
    sku=next(iter(candidates))
    require(len(sku)<=150 and sku.isascii() and not any(ord(c)<32 for c in sku),'Unsupported or wrapped SKU text; review invoice.')
    return sku


def _amazon_items_grid_fast(p):
    """Read the printed invoice grid directly; uncertain grids use the old parser."""
    words=p.get_text('words')
    qtys=[w for w in words if w[4].lower() in ('qty','quantity')]
    if len(qtys)!=1: return None
    h=qtys[0]
    descs=[w for w in words if w[4].lower()=='description' and abs(w[1]-h[1])<12]
    totals=[w for w in words if w[4].upper()=='TOTAL:' and w[1]>h[1]]
    if len(descs)!=1 or len(totals)!=1: return None
    d=descs[0]; end=totals[0][1]
    rects=[x['rect'] for x in p.get_drawings()]
    vertical=sorted({round((r.x0+r.x1)/2,3) for r in rects if r.width<2 and r.y0<=min(h[1],d[1]) and r.y1>=max(h[3],d[3])})
    def col(w):
        lo=[x for x in vertical if x<w[0]]; hi=[x for x in vertical if x>w[2]]
        return (max(lo),min(hi)) if lo and hi else None
    dc,qc=col(d),col(h)
    if not dc or not qc or qc[0]<dc[1] or not vertical or dc[0]<=vertical[0]: return None
    qmid=sum(qc)/2
    ys=sorted({round((r.y0+r.y1)/2,2) for r in rects if r.height<2 and r.x0<qmid<r.x1 and h[3]<r.y0<end})
    if len(ys)<2 or any(b-a<4 for a,b in zip(ys,ys[1:])): return None
    def text(box): return p.get_text('text',clip=fitz.Rect(box)).strip()
    result=[]
    for a,b in zip(ys,ys[1:]):
        serial=text((vertical[0],a,dc[0],b))
        qty=text((qc[0],a,qc[1],b))
        description=text((dc[0],a,dc[1],b))
        if not re.fullmatch(r'[1-9]\d*',serial) or not re.fullmatch(r'[1-9]\d*',qty): return None
        if result and int(serial)!=previous+1: return None
        try: sku=_amazon_sku(description)
        except SnapdealError: return None
        result.append((sku,int(qty))); previous=int(serial)
    # Confirm all item serials and all SKU-bearing description text are accounted for.
    serial_words=[w for w in words if vertical[0]<(w[0]+w[2])/2<dc[0] and h[3]<w[1]<end and w[4].isdigit()]
    if len(serial_words)!=len(result): return None
    region=text((dc[0],h[3],dc[1],end))
    candidates=re.findall(r'(?<![A-Z0-9])[A-Z0-9]{10}\s*\(\s*([^()]+?)\s*\)',region,re.I)
    if len(candidates)!=len(result) or [x.strip() for x in candidates]!=[x[0] for x in result]: return None
    return result or None


def amazon_items(p):
    fast=_amazon_items_grid_fast(p)
    if fast is not None: return fast
    # Use actual table cell geometry, not fixed horizontal offsets from Qty/Net.
    # Extract the original PDF text from each cell: find_tables.extract() may
    # separate underscores from their SKU on Amazon invoices.
    def cell_text(cell):
        if cell is None: return ''
        return p.get_text('text',clip=fitz.Rect(cell)).strip()
    # Skip item-table analysis on a confirmed payment-only continuation page.
    if not re.search(r'(?i)\b(?:qty|quantity)\b',p.get_text()):
        return _amazon_items_legacy(p)
    try:
        tables=p.find_tables(strategy='lines').tables
    except Exception:
        tables=[]
    matches=[]
    for table in tables:
        for row_index,row in enumerate(table.rows[:3]):
            names=[' '.join(cell_text(c).lower().split()).rstrip('.') for c in row.cells]
            desc=[i for i,n in enumerate(names) if n in ('description','item description','product description','product')]
            qty=[i for i,n in enumerate(names) if n in ('qty','quantity')]
            if len(desc)==1 and len(qty)==1:
                matches.append((table,row_index,desc[0],qty[0]));break
    if not matches:
        # Keep support for older invoices with no detectable grid.
        return _amazon_items_legacy(p)
    require(len(matches)==1,'Amazon invoice has multiple item tables; review PDF.')
    table,header,desc_col,qty_col=matches[0]
    result=[]
    for row in table.rows[header+1:]:
        texts=[cell_text(c) for c in row.cells]
        first=next((t for t in texts if t),'')
        if re.match(r'(?i)^\s*(?:grand\s+)?total\b',first):break
        if not any(texts):continue
        require(len(texts)>max(desc_col,qty_col),'Amazon invoice row is incomplete.')
        desc,qty=texts[desc_col],texts[qty_col].strip()
        # No guessing quantities from descriptions, prices or pack sizes.
        require(bool(re.fullmatch(r'[1-9]\d*',qty)),'Could not uniquely identify Amazon quantity in an invoice row.')
        result.append((_amazon_sku(desc),int(qty)))
    require(result,'No Amazon invoice item rows found.')
    return result


def _amazon_items_legacy(p):
    words=p.get_text('words'); headers=[w for w in words if w[4].lower()=='qty']
    t=p.get_text()
    if not headers:
        require(not re.search(r'(?i)\b[A-Z0-9]{10}\s*\(|\b(?:seller\s+)?sku(?:\s+(?:id|code))?\s*[:#]|\bquantity\b',t),'Amazon invoice has items but no readable Qty column.')
        return []
    require(len(headers)==1,'Amazon invoice Qty column is ambiguous.')
    h=headers[0]; desc=[w for w in words if w[4]=='Description' and abs(w[1]-h[1])<12]; net=[w for w in words if w[4]=='Net' and w[0]>h[0] and abs(w[1]-h[1])<15]
    require(len(desc)==1 and len(net)==1,'Amazon invoice table format is unsupported.')
    xdesc=desc[0][0]; xqty0=h[0]-2; xqty1=net[0][0]-1
    totals=[w[1] for w in words if w[4].startswith('TOTAL:') and w[1]>h[1]]
    end=min(totals,default=p.rect.height*.92)
    serials=sorted([w for w in words if w[4].isdigit() and xdesc-28<w[0]<xdesc-2 and h[3]-1<w[1]<end],key=lambda w:w[1])
    require(serials,'No invoice item rows found.')
    result=[]
    for j,s in enumerate(serials):
        y0=s[1]-4; y1=serials[j+1][1]-4 if j+1<len(serials) else end
        row=[w for w in words if y0<=(w[1]+w[3])/2<y1]
        description=' '.join(w[4] for w in sorted([w for w in row if w[0]>=xdesc-2 and w[0]<xdesc+p.rect.width*.41],key=lambda w:(round(w[1],1),w[0])))
        sku=_amazon_sku(description)
        qty=[w[4] for w in row if xqty0<=(w[0]+w[2])/2<=xqty1 and re.fullmatch(r'[1-9]\d*',w[4])]
        require(len(qty)==1,'Could not uniquely identify Amazon quantity in an invoice row.')
        result.append((sku,int(qty[0])))
    return result

def amazon(source,out):
    # Amazon's supplied labels are image-only. Pair each label with its immediately following
    # invoice group; never guess between consecutive labels or unattached invoices.
    groups=[]; current=None
    for i,p in enumerate(source):
        t=norm(p); invoice='tax invoice/bill of supply/cash memo' in t.lower()
        if invoice:
            require(current is not None,f'Page {i+1}: invoice without preceding label.')
            order=re.search(r'Order Number:\s*(\d{3}-\d{7}-\d{7})',t)
            if order:
                require(current['order'] in (None,order[1]),f'Page {i+1}: multiple orders after one label.')
                current['order']=order[1]
            # Check explicitly numbered continuation pages in the same invoice group.
            number=re.search(r'Page\s+(\d+)\s+of\s+(\d+)',t,re.I)
            if number:
                n,total=map(int,number.groups())
                require(n==current['seen']+1 and current['total'] in (None,total),f'Page {i+1}: unexpected invoice page sequence.')
                current['total']=total
            current['seen']+=1
            try:
                current['items'].extend(amazon_items(p))
            except SnapdealError as exc:
                raise SnapdealError(f'Page {i+1}: {exc}') from exc
        else:
            if current: groups.append(current)
            labeltext=t.lower()
            imageonly=not t and any(fitz.Rect(im['bbox']).get_area()>p.rect.get_area()*.65 for im in p.get_image_info())
            require(imageonly or ('awb' in labeltext and 'ship to' in labeltext and 'order id' in labeltext),f'Page {i+1}: unrecognized Amazon shipping label.')
            current={'index':i,'order':None,'seen':0,'total':None,'items':[]}
    if current: groups.append(current)
    require(groups,'No Amazon shipping labels found.')
    for g in groups:
        i=g['index']; p=source[i]
        require(g['order'] and g['items'] and (g['total'] is None or g['seen']==g['total']),f'Page {i+1}: missing or incomplete matching invoice.')
        explicit=re.search(r'Order\s*Id\s*:\s*(\d{3}\s*[-–]\s*\d{7}\s*[-–]\s*\d{7})',norm(p),re.I)
        if explicit: require(re.sub(r'\s','',explicit[1]).replace('–','-')==g['order'],f'Page {i+1}: label and invoice order mismatch.')
        # Find safe whitespace across the original label, independent of page template.
        placements=_amazon_sku_layout(p,g['items'],i+1)
        out.insert_pdf(source,from_page=i,to_page=i); q=out[-1]
        for text,x,y,font in placements:
            q.insert_text((x,y),text,fontsize=font,fontname='hebo',color=BLACK)


def _amazon_sku_layout(p,items,page_number):
    """Search all of the printed label for whitespace, never a fixed SKU strip.

    One grayscale render; conservative occupied-pixel grid and bitset range
    queries avoid repeat renders. The actual shipping PDF page is not rasterized
    or resized in the output. All text is inserted as bold PDF text.
    """
    from math import ceil, floor
    from PIL import Image
    lines=[f'{sku}   QTY: {qty}' for sku,qty in items]
    require(lines,f'Page {page_number}: no SKU lines.')
    pix=p.get_pixmap(matrix=fitz.Matrix(2,2),colorspace=fitz.csGRAY,alpha=False)
    img=Image.frombytes('L',(pix.width,pix.height),pix.samples)
    # A grid cell is occupied if ANY of its 2x2 render pixels is not near-white.
    ink=img.point([255 if v<250 else 0 for v in range(256)]).reduce(2).point([0]+[255]*255)
    W,H=ink.size
    bbox=ink.getbbox()
    require(bbox is not None,f'Page {page_number}: no original label content detected.')
    packed=ink.convert('1').tobytes(); stride=(W+7)//8; tail=stride*8-W
    original=[int.from_bytes(packed[y*stride:(y+1)*stride],'big')>>tail for y in range(H)]
    mask=(1<<W)-1
    # Keep inside the detected original label envelope, not an approved area.
    left=max(0,bbox[0]); right=min(floor(p.rect.width),bbox[2]); top=max(0,bbox[1]); bottom=min(floor(p.rect.height),bbox[3])
    pad=7  # clear space around new text, including from existing barcodes
    f=fitz.Font('hebo')
    def make_levels(rows):
        levels=[rows]; jump=1
        while jump*2<=len(rows):
            prev=levels[-1]; levels.append([prev[y]|prev[y+jump] for y in range(len(prev)-jump)]); jump*=2
        return levels
    def find(levels,width,height):
        if width>right-left or height>bottom-top: return None
        k=height.bit_length()-1; step=1<<k; level=levels[k]
        allowed=((1<<(right-left))-1)<<(W-right)
        # Prefer lower, readable packing space; every vertical position is eligible.
        target_y=top+(bottom-top)*.78-height/2
        target_x=left+pad
        candidates=sorted(range(top,bottom-height+1),key=lambda y:abs(y-target_y))
        for y in candidates:
            free=allowed & ~(level[y]|level[y+height-step]) & mask
            best=None
            while free:
                start=(free & -free).bit_length()-1
                shifted=free>>start
                run=((shifted+1)&-(shifted+1)).bit_length()-1
                if run>=width:
                    xlo=W-start-run; xhi=W-start-width
                    x=max(xlo,min(xhi,target_x))
                    rank=abs(x-target_x)
                    if best is None or rank<best[0]: best=(rank,x)
                free &= ~(((1<<run)-1)<<start)
            if best is not None: return best[1],y
        return None
    base_levels=make_levels(original)
    for font in range(19,11,-1):
        asc=ceil(f.ascender*font); desc=ceil(-f.descender*font)
        step=asc+desc+2
        widths=[ceil(fitz.get_text_length(t,fontname='hebo',fontsize=font))+1 for t in lines]
        # Prefer a single contiguous group, stacked first, then columns.
        for cols in range(1,min(len(lines),4)+1):
            rows=ceil(len(lines)/cols)
            cw=[max(widths[c::cols]) for c in range(cols)]
            offsets=[0]
            for w in cw[:-1]: offsets.append(offsets[-1]+w+12)
            width=2*pad+offsets[-1]+cw[-1]
            height=2*pad+asc+desc+(rows-1)*step
            pos=find(base_levels,width,height)
            if pos:
                x,y=pos
                return [(t,x+pad+offsets[i%cols],y+pad+asc+(i//cols)*step,font) for i,t in enumerate(lines)]
        # If no single rectangle fits, allow separate whitespace pockets.
        if len(lines)>1:
            occupied=original.copy(); placements={}
            height=2*pad+asc+desc
            for i in sorted(range(len(lines)),key=lambda i:-widths[i]):
                width=widths[i]+2*pad
                pos=find(make_levels(occupied),width,height)
                if not pos: break
                x,y=pos; bits=((1<<width)-1)<<(W-x-width)
                for j in range(y,y+height): occupied[j]|=bits
                placements[i]=(lines[i],x+pad,y+pad+asc,font)
            if len(placements)==len(lines): return [placements[i] for i in range(len(lines))]
    raise SnapdealError(f'Page {page_number}: no safe blank space for all {len(lines)} SKU lines at readable size. Original label was not changed.')

def meesho(source,out,mode):
    for i,p in enumerate(source):
        t=norm(p).lower(); inv=p.search_for('TAX INVOICE')
        require(all(x in t for x in ('customer address','product details','tax invoice')) and len(inv)==1,f'Page {i+1}: unsupported Meesho combined label/invoice layout.')
        # Preserve the complete original content including all invoice rows.
        clip=bounds_of_ink(p)
        require(all(fitz.Rect(w[:4]) in clip for w in p.get_text('words')),f'Page {i+1}: content outside crop; review PDF.')
        if mode=='crop':
            out.insert_pdf(source,from_page=i,to_page=i); out[-1].set_cropbox(clip); continue
        ds=p.get_drawings(); header=inv[0].y0
        choices=[d for d in ds if d['type']=='f' and d['rect'].x0>p.rect.width*.42 and d['rect'].width>p.rect.width*.33 and len(d['items'])>20 and d['rect'].y1<header and d['rect'].height<100]
        require(len(choices)==1,f'Page {i+1}: original Meesho courier barcode not uniquely identified.')
        d=choices[0]; bars=sorted([x[1] for x in d['items'] if x[0]=='re' and x[1].width>.1],key=lambda r:r.x0)
        require(len(bars)>20,f'Page {i+1}: invalid barcode geometry.')
        # Decode original barcode directly and match printed AWB above it.
        r=d['rect']; region=fitz.Rect(r.x0-10,r.y0-2,r.x1+10,r.y1+2)&p.rect
        values=_decode(ImageOps.expand(_render(p,region,300),border=30,fill=255))
        require(len(values)==1,f'Page {i+1}: original barcode could not be uniquely decoded.')
        awb=next(iter(values)); printed=[w[4] for w in p.get_text('words') if w[4]==awb and w[1]<header and w[0]>p.rect.width*.42]
        require(len(printed)==1,f'Page {i+1}: decoded AWB does not match the printed AWB.')
        W,H=288,432; q=out.new_page(width=W,height=H); dest=_fit(clip,fitz.Rect(5,5,W-5,H-72)); end=dest.y1
        q.show_pdf_page(dest,source,i,clip=clip,keep_proportion=True)
        # Approved medium barcode: 85% of previous width, 75% of available bar height, 15pt AWB.
        x0=bars[0].x0; x1=bars[-1].x1
        runs=[b.width for b in bars]+[b.x0-a.x1 for a,b in zip(bars,bars[1:])]; module=min(runs)
        require(module>0,f'Page {i+1}: invalid bar spacing.')
        fac=(W-16)/(x1-x0+22*module)*.85; width=(x1-x0)*fac; left=(W-width)/2
        y=end+10; height=(396-y)*.75
        require(height>=25 and module*fac>=.55,f'Page {i+1}: insufficient space for a safe barcode with invoice.')
        sh=q.new_shape()
        for b in bars: sh.draw_rect(fitz.Rect(left+(b.x0-x0)*fac,y,left+(b.x1-x0)*fac,y+height))
        sh.finish(color=None,fill=BLACK); sh.commit()
        tw=fitz.get_text_length(awb,fontname='hebo',fontsize=15); require(tw<W-16 and y+height+20<H-5,'AWB text does not fit.')
        q.insert_text(((W-tw)/2,y+height+20),awb,fontname='hebo',fontsize=15,color=BLACK)
        check=fitz.Rect(0,y-2,W,y+height+2)
        require(_decode(_render(q,check,203))=={awb},f'Page {i+1}: output barcode verification failed.')

def process_marketplace(raw,marketplace='snapdeal',mode='awb',size='4x6',pages='',crop_box='',awb_override=''):
    require(marketplace in MARKETS,'Select a supported marketplace.')
    require(mode in ('crop','awb'),'Select a valid processing mode.')
    require(not any(x.strip() for x in (pages,crop_box,awb_override)),'Manual overrides are not supported in this approved version.')
    if marketplace=='snapdeal': return process_snapdeal(raw,mode,size)
    require(mode!='awb' or marketplace=='meesho','AWB Paste is enabled only for Meesho and Snapdeal.')
    require(raw and len(raw)<=MAX_BYTES and b'%PDF-' in raw[:1024],'Upload a valid PDF up to 30 MB.')
    try: source=fitz.open(stream=raw,filetype='pdf')
    except Exception as e: raise SnapdealError('Unable to open PDF.') from e
    with source,fitz.open() as out:
        require(not source.needs_pass and 1<=len(source)<=MAX_PAGES,'PDF is encrypted or exceeds 200 pages.')
        require(all(p.rotation==0 and 100<p.rect.width<1200 and 100<p.rect.height<1500 for p in source),'Unsupported page rotation or size.')
        if marketplace=='amazon': amazon(source,out)
        elif marketplace=='flipkart': flipkart(source,out)
        else: meesho(source,out,mode)
        require(len(out)>0,'No labels found.')
        return out.tobytes(garbage=4,deflate=True)
