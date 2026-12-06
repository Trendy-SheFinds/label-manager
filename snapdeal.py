"""Snapdeal PDF processor: independent module for a marketplace label app."""
from io import BytesIO
import re
import fitz
from PIL import Image, ImageOps
from reportlab.pdfgen import canvas
from reportlab.graphics.barcode import code128

class SnapdealError(ValueError):
    pass

MAX_BYTES = 30 * 1024 * 1024
MAX_PAGES = 200
SIZES = {'4x6': (288, 432), 'a4': (595.28, 841.89)}


def _decode(image):
    """Prefer zxing-cpp (no system ZBar library needed on Render)."""
    try:
        import zxingcpp
    except ImportError:
        try:
            from pyzbar.pyzbar import decode, ZBarSymbol
        except ImportError as exc:
            raise SnapdealError('Install zxing-cpp to enable barcode decoding.') from exc
        return {x.data.decode('ascii') for x in decode(image, symbols=[ZBarSymbol.CODE128])}
    return {x.text for x in zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.Code128)}


def _render(page, rect, dpi):
    pix = page.get_pixmap(dpi=dpi, clip=rect, colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes('L', (pix.width, pix.height), pix.samples)


def _page_kind(page):
    t = ' '.join(page.get_text().upper().split())
    # Snapdeal uses SUBORDER CODE on some templates and PRODUCT NAME on others.
    # Keep the shared shipping-label anchors; do not classify by courier name.
    label = (all(x in t for x in ('DELIVERY ADDRESS', 'SHIPPED FROM', 'SNAPDEAL REFERENCE NO'))
             and any(x in t for x in ('SUBORDER CODE', 'PRODUCT NAME'))
             and 'GSTIN' in t and 'QUANTITY' in t)
    invoice = 'TAX INVOICE' in t and not label
    return 'label' if label else 'invoice' if invoice else 'unknown'


def _label_bounds(page):
    # Use actual PDF geometry rather than fixed coordinates. Exclude page-number footer.
    bounds = fitz.Rect()
    for x0, y0, x1, y1, txt, *_ in page.get_text('blocks'):
        if re.fullmatch(r'\d+', txt.strip()) and y0 > page.rect.height * .85:
            continue
        bounds |= fitz.Rect(x0, y0, x1, y1)
    for im in page.get_image_info():
        bounds |= fitz.Rect(im['bbox'])
    for d in page.get_drawings():
        r = d['rect']
        if not r.is_empty:
            bounds |= r
    if bounds.is_empty or bounds.is_infinite:
        raise SnapdealError('Unable to find label bounds.')
    bounds = fitz.Rect(bounds.x0-.6, bounds.y0-.6, bounds.x1+.6, bounds.y1+.6) & page.rect
    if bounds.width < 40 or bounds.height < 40:
        raise SnapdealError('Invalid label bounds.')
    return bounds


def _read_awb(page, bounds):
    headings = page.search_for('DELIVERY ADDRESS')
    if len(headings) != 1:
        raise SnapdealError('Courier area could not be identified uniquely.')
    # The courier barcode is ABOVE the delivery address; the Snapdeal reference is below it.
    region = fitz.Rect(bounds.x0, bounds.y0, bounds.x1, headings[0].y0) & page.rect
    if region.is_empty:
        raise SnapdealError('Invalid courier barcode area.')
    # Decode at two resolutions when necessary. Padding preserves quiet zones.
    for dpi in (300, 450):
        values = _decode(ImageOps.expand(_render(page, region, dpi), border=30, fill=255))
        if len(values) > 1:
            raise SnapdealError('Multiple courier barcodes found; manual review required.')
        if len(values) == 1:
            value = next(iter(values))
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{5,63}', value):
                raise SnapdealError('Unexpected courier AWB format; manual review required.')
            return value
    raise SnapdealError('Courier barcode could not be decoded. No guessed AWB will be printed.')


def _page_size(size, page):
    if isinstance(size, str):
        key = size.lower().replace('×', 'x').replace(' ', '')
        if key == 'original':
            w, h = page.rect.width, page.rect.height
        elif key in SIZES:
            w, h = SIZES[key]
        else:
            raise SnapdealError('Unsupported output size; use 4x6, a4, original or a (width, height) tuple in points.')
    else:
        try:
            w, h = map(float, size)
        except (ValueError, TypeError) as exc:
            raise SnapdealError('Invalid custom size.') from exc
    if not (144 <= w <= 1000 and 144 <= h <= 1400):
        raise SnapdealError('Unsupported output dimensions.')
    return w, h


def _fit(source, destination):
    scale = min(destination.width/source.width, destination.height/source.height)
    w, h = source.width*scale, source.height*scale
    x = destination.x0 + (destination.width-w)/2
    return fitz.Rect(x, destination.y0, x+w, destination.y0+h)


def _stamp_awb(page, awb, top):
    w, h = page.rect.width, page.rect.height
    bottom = h-29
    if bottom-top < 25:
        raise SnapdealError('Output size too small for an enlarged barcode.')
    # Code128 encodes the decoded AWB, not the marketplace reference. Vector bars.
    barcode = code128.Code128(awb, barWidth=1, barHeight=bottom-top,
                              quiet=True, lquiet=10, rquiet=10, humanReadable=False)
    # Fit the entire symbol including 10-module quiet zones on both sides.
    module = (w-4)/barcode.width
    if module < .72:
        raise SnapdealError('AWB too long for this output width; choose a wider size.')
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(w,h))
    c.saveState()
    c.translate(2, h-bottom)
    c.scale(module, 1)
    c.setFillColorRGB(0,0,0)
    barcode.drawOn(c, 0, 0)
    c.restoreState()
    font = min(17, (w-12)*17/max(1, c.stringWidth(awb, 'Helvetica-Bold',17)))
    c.setFont('Helvetica-Bold',font)
    c.drawCentredString(w/2, 10, awb)
    c.showPage(); c.save()
    with fitz.open(stream=buf.getvalue(),filetype='pdf') as overlay:
        page.show_pdf_page(page.rect, overlay, 0, overlay=True)
    # Fail safely if the regenerated barcode cannot be decoded at 203 dpi.
    # PDF-level validation only; this is not a physical thermal scanner test.
    check = fitz.Rect(0,top-2,w,bottom+2)
    if _decode(_render(page,check,203)) != {awb}:
        raise SnapdealError('Output AWB barcode verification failed.')


def process_snapdeal(pdf_bytes, mode='awb', size='4x6'):
    """Return output PDF bytes. Both modes omit invoice pages. Bulk supported.

    mode: 'awb' (full label + large AWB) or 'crop' (original label only).
    size: '4x6', 'a4', 'original', or (width_pt, height_pt).
    """
    if mode not in ('awb','crop'):
        raise SnapdealError('Invalid Snapdeal processing mode.')
    if not pdf_bytes or len(pdf_bytes)>MAX_BYTES or b'%PDF-' not in pdf_bytes[:1024]:
        raise SnapdealError('Upload a valid PDF up to 30 MB.')
    try:
        source = fitz.open(stream=pdf_bytes,filetype='pdf')
    except Exception as exc:
        raise SnapdealError('Unable to open PDF.') from exc
    with source, fitz.open() as output:
        if source.needs_pass or not 1<=len(source)<=MAX_PAGES:
            raise SnapdealError('PDF is password-protected or exceeds 200 pages.')
        for i, p in enumerate(source):
            try:
                kind = _page_kind(p)
                if kind=='invoice':
                    continue
                if kind!='label' or p.rotation != 0:
                    raise SnapdealError('Unsupported page layout. Please upload original Snapdeal labels/invoices.')
                bounds = _label_bounds(p)
                w,h = _page_size(size,p)
                target = output.new_page(width=w,height=h)
                margin = 5
                if mode=='awb':
                    awb = _read_awb(p,bounds)
                    # Approved 4x6 layout: full width top label, large barcode below.
                    label_area = fitz.Rect(margin,margin,w-margin,h*.70)
                else:
                    label_area = fitz.Rect(margin,margin,w-margin,h-margin)
                dest = _fit(bounds,label_area)
                target.show_pdf_page(dest,source,i,clip=bounds,keep_proportion=True)
                if mode=='awb':
                    top = max(dest.y1+12,h*315/432)
                    _stamp_awb(target,awb,top)
            except SnapdealError as exc:
                raise SnapdealError(f'Page {i+1}: {exc}') from exc
        if not len(output):
            raise SnapdealError('No Snapdeal shipping labels found.')
        return output.tobytes(garbage=4,deflate=True)
