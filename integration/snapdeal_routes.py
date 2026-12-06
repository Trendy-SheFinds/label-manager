"""Optional Flask adapter. Register only if your existing app uses Flask."""
from io import BytesIO
from flask import Blueprint, request, send_file, jsonify
from snapdeal import process_snapdeal, SnapdealError, MAX_BYTES

snapdeal_bp = Blueprint('snapdeal', __name__)

@snapdeal_bp.post('/api/snapdeal/process')
def snapdeal_process():
    upload = request.files.get('file')
    if upload is None:
        return jsonify(error='Please choose a PDF.'), 400
    mode = request.form.get('mode', 'awb')
    size = request.form.get('size', '4x6')
    try:
        output = process_snapdeal(upload.stream.read(MAX_BYTES+1), mode, size)
    except SnapdealError as exc:
        return jsonify(error=str(exc)), 400
    response = send_file(BytesIO(output), mimetype='application/pdf',
                         as_attachment=True, download_name=f'Snapdeal_{mode}_labels.pdf',
                         max_age=0)
    response.headers['Cache-Control'] = 'no-store, private'
    return response
