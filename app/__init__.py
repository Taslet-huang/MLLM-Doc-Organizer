# -*- coding: utf-8 -*-
from flask import Flask, render_template, request, jsonify, Response
import os
import uuid
from werkzeug.utils import secure_filename
from .doubao_api import process_image, process_quiz_image, process_batch_images
from .html_converter import markdown_to_html, html_to_pdf
from .image_processor import process_image_pipeline
from .document_store import (
    init_database, save_document, get_document, list_documents,
    delete_document, fts_search, get_search_preview, get_all_tags,
    update_document_tags, update_document_content
)

# Monkey-patch: _ensure_stickers_dir was accidentally missing from image_processor
import app.image_processor as _ip_mod
import cv2 as _cv2
import numpy as _np

# Override DocLayout-YOLO model loading & path
import os as _os
_DOCLAYOUT_SRC_DIR = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), 'DocLayout-YOLO')
_ip_mod.MODELS_DIR = _DOCLAYOUT_SRC_DIR
_ip_mod._DOCLAYOUT_MODEL_FILENAME = 'doclayout_yolo_docstructbench_imgsz1024.pt'
_ip_mod._DOCLAYOUT_MODEL_URLS = [
    f'https://huggingface.co/opendatalab/DocLayout-YOLO-DocStructBench/resolve/main/{_ip_mod._DOCLAYOUT_MODEL_FILENAME}',
    f'https://www.modelscope.cn/models/opendatalab/DocLayout-YOLO-DocStructBench/resolve/master/{_ip_mod._DOCLAYOUT_MODEL_FILENAME}',
]


# Pre-load YOLO model at startup (to avoid 20s delay on first request)
import threading as _threading
def _preload_yolo():
    try:
        from .image_processor import load_doclayout_model as _ldm
        _model = _ldm()
        app.config['YOLO_MODEL_PRELOADED'] = _model is not None
        if _model:
            print(f"[YOLO] Model pre-loaded successfully")
    except Exception as _e:
        app.config['YOLO_MODEL_PRELOADED'] = False
        print(f"[YOLO] Pre-load failed: {_e}")
# Start pre-loading in background
_threading.Thread(target=_preload_yolo, daemon=True).start()
# In-memory sticker storage (sandbox blocks disk writes)
_sticker_cache = {}
_original_imwrite = _cv2.imwrite

# Monkey-patch cv2.imread to handle Unicode paths on Windows
_original_imread = _cv2.imread
def _patched_imread(path, flags=_cv2.IMREAD_COLOR):
    img = _original_imread(path, flags)
    if img is None:
        try:
            img = _cv2.imdecode(_np.fromfile(path, dtype=_np.uint8), flags)
        except Exception:
            pass
    return img
_cv2.imread = _patched_imread

# Replace apply_edge_detection with cleaner version for documents
def _clean_edge_detection(image, method='canny', canny_low=50, canny_high=150):
    import cv2 as _c, numpy as _n
    if len(image.shape) == 3:
        gray = _c.cvtColor(image, _c.COLOR_BGR2GRAY)
    else:
        gray = image.copy()
    # Denoise strongly first
    denoised = _c.bilateralFilter(gray, 9, 75, 75)
    # Use adaptive threshold for clean line art extraction
    binary = _c.adaptiveThreshold(denoised, 255, _c.ADAPTIVE_THRESH_GAUSSIAN_C,
                                  _c.THRESH_BINARY, 31, 12)
    stkr = binary  # White bg, black lines (no inversion)
    # Clean up specks
    stkr = _c.morphologyEx(stkr, _c.MORPH_OPEN, _n.ones((2,2), _n.uint8), iterations=1)
    return stkr
_ip_mod.apply_edge_detection = _clean_edge_detection

def _patched_imwrite(filepath, img):
    _, buf = _cv2.imencode('.png', img)
    _sticker_cache[filepath] = buf.tobytes()
    # Also write to disk for persistence across server restarts
    import os as _os2
    _os2.makedirs(_os2.path.dirname(filepath), exist_ok=True)
    try:
        _original_imwrite(filepath, img)  # Real imwrite via saved original
    except Exception:
        pass
    return True
_cv2.imwrite = _patched_imwrite

def _ensure_stickers_dir():
    import os as _os2
    try:
        _os2.makedirs(_ip_mod.STICKERS_DIR, exist_ok=True)
    except (PermissionError, OSError):
        pass
    return _ip_mod.STICKERS_DIR
_ip_mod._ensure_stickers_dir = _ensure_stickers_dir

# Validate DocLayout-YOLO model
_doc_layout_path = _os.path.join(_DOCLAYOUT_SRC_DIR, _ip_mod._DOCLAYOUT_MODEL_FILENAME)
_doc_layout_path2 = _os.path.join(_DOCLAYOUT_SRC_DIR, 'weights', _ip_mod._DOCLAYOUT_MODEL_FILENAME)
if _os.path.exists(_doc_layout_path2):
    _doc_layout_path = _doc_layout_path2
if _os.path.exists(_doc_layout_path):
    print(f"DocLayout-YOLO model found: {_doc_layout_path}")
    _ip_mod._DOCLAYOUT_MODEL_AVAILABLE = True
    # Update download_weight.py to match
    _dl_path = _os.path.join(_DOCLAYOUT_SRC_DIR, 'download_weight.py')
    if _os.path.exists(_dl_path):
        _dl_content = open(_dl_path, 'r', encoding='utf-8').read()
        _dl_content = _dl_content.replace(
            'doclayout_yolo_docstructbench_imgsz640.pt',
            _ip_mod._DOCLAYOUT_MODEL_FILENAME
        )
        try:
            open(_dl_path, 'w', encoding='utf-8').write(_dl_content)
            print(f"Updated download_weight.py filename")
        except Exception:
            pass
else:
    print(f"DocLayout-YOLO weights not found at: {_doc_layout_path}")
    print(f"  Also checked: {_doc_layout_path2}")
    print("Attempting auto-download from HuggingFace...")
    import urllib.request as _ur
    try:
        _ur.urlretrieve(_ip_mod._DOCLAYOUT_MODEL_URLS[0], _doc_layout_path)
        print(f"Download complete: {_doc_layout_path}")
        _ip_mod._DOCLAYOUT_MODEL_AVAILABLE = True
    except Exception as _e:
        print(f"Auto-download failed: {_e}")
        print("")
        print("=" * 60)
        print("Manual download required:")
        print("  1. Download from: https://huggingface.co/opendatalab/DocLayout-YOLO-DocStructBench")
        print(f"  2. Run: python DocLayout-YOLO/download_weight.py")
        print(f"  3. Or save as: {_doc_layout_path} (or {_doc_layout_path2})")
        print("  3. Restart the server")
        print("=" * 60)
        _ip_mod._DOCLAYOUT_MODEL_AVAILABLE = False


app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['JSON_AS_ASCII'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp'}
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

try:
    init_database()
except Exception:
    pass


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@app.route('/favicon.ico')
def favicon():
    return '', 204


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'success': False, 'error': 'no file uploaded'}), 400
    file = request.files['file']
    if file.filename == '' or not allowed_file(file.filename):
        return jsonify({'success': False, 'error': 'invalid file'}), 400
    try:
        ext = secure_filename(file.filename).rsplit('.', 1)[1].lower()
        filename = f"{uuid.uuid4().hex}.{ext}"
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        result = process_image(filepath)
        stickers = []; sticker_err = ''
        detection_result = {}
        if result.get('success'):
            try:
                detection_result = process_image_pipeline(filepath)
                stickers = detection_result.get('stickers', [])
                # Add debug info
                import os as _os3
                import cv2 as _cv3
                result['sticker_debug'] = {
                    'img_exists': _os3.path.exists(filepath),
                    'img_size': _os3.path.getsize(filepath) if _os3.path.exists(filepath) else 0,
                    'img_readable': _cv3.imread(filepath) is not None,
                    'detection_count': len(detection_result.get('detections', [])),
                    'original_size': list(detection_result.get('original_size', (0, 0))),
                    'edge_method': detection_result.get('edge_method', ''),
                }
            except Exception as e:
                sticker_err = str(e)[:200]
            try:
                title = result.get('markdown', '')[:100].split('\n')[0].lstrip('# ').strip()
                if not title:
                    title = file.filename.rsplit('.', 1)[0]
                html_content = markdown_to_html(
                    result['markdown'],
                    original_image_path=filepath,
                    stickers=stickers,
                    title=title,
                    embed_images=True,
                )
                metadata = {
                    'original_filename': file.filename,
                    'original_size': list(detection_result.get('original_size', (0, 0))),
                    'edge_method': detection_result.get('edge_method', ''),
                    'sticker_count': len(stickers),
                }
                doc_id = save_document(
                    title=title,
                    markdown_content=result['markdown'],
                    html_content=html_content,
                    original_image_path=filepath,
                    stickers=stickers,
                    metadata=metadata,
                )
                result['doc_id'] = doc_id
                result['html'] = html_content
                result['stickers'] = stickers
                result['sticker_count'] = len(stickers)
                result['sticker_error'] = sticker_err
                result['title'] = title
            except Exception as e:
                result['doc_id'] = ''
                result['html'] = ''
                result['stickers'] = []
        else:
            result['doc_id'] = ''
        try:
            os.remove(filepath)
        except Exception:
            pass
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'error': f'error: {str(e)}'}), 500


@app.route('/api/health')
def health():
    return jsonify({'status': 'ok'})


@app.route('/api/export/html/<doc_id>')
def export_html(doc_id):
    doc = get_document(doc_id)
    if doc is None:
        return jsonify({'success': False, 'error': 'document not found'}), 404
    html = doc.get('html_content', '')
    if not html:
        html = markdown_to_html(
            doc.get('markdown_content', ''),
            stickers=doc.get('stickers', []),
            title=doc.get('title', ''),
            embed_images=True,
        )
    return html, 200, {'Content-Type': 'text/html; charset=utf-8'}


@app.route('/api/export/pdf/<doc_id>')
def export_pdf(doc_id):
    doc = get_document(doc_id)
    if doc is None:
        return jsonify({'success': False, 'error': 'document not found'}), 404
    html = doc.get('html_content', '')
    if not html:
        html = markdown_to_html(
            doc.get('markdown_content', ''),
            stickers=doc.get('stickers', []),
            title=doc.get('title', ''),
            embed_images=True,
        )
    success, result_path, pdf_bytes = html_to_pdf(html)
    if not success:
        return jsonify({'success': False, 'error': result_path}), 500
    response = Response(pdf_bytes, mimetype='application/pdf')
    response.headers['Content-Disposition'] = 'attachment; filename="document.pdf"'
    return response


@app.route('/api/documents', methods=['GET'])
def api_list_documents():
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)
    docs = list_documents(limit=limit, offset=offset)
    return jsonify({'success': True, 'documents': docs})


@app.route('/api/documents/<doc_id>', methods=['GET'])
def api_get_document(doc_id):
    doc = get_document(doc_id)
    if doc is None:
        return jsonify({'success': False, 'error': 'document not found'}), 404
    use_preview = request.args.get('preview', 'true').lower() == 'true'
    if use_preview and doc.get('markdown_content'):
        doc['preview'] = get_search_preview(doc_id, context_lines=5)
    return jsonify({'success': True, 'document': doc})


@app.route('/api/documents/<doc_id>', methods=['DELETE'])
def api_delete_document(doc_id):
    if delete_document(doc_id):
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'document not found'}), 404


@app.route('/api/search', methods=['GET'])
def api_search():
    query = request.args.get('q', '').strip()
    limit = request.args.get('limit', 20, type=int)
    if not query:
        return jsonify({'success': False, 'error': 'query required'}), 400
    results = fts_search(query, limit=limit)
    enriched = []
    for r in results:
        preview = get_search_preview(r['id'], keyword=query, context_lines=2)
        r['preview'] = preview
        enriched.append(r)
    return jsonify({'success': True, 'results': enriched, 'query': query, 'count': len(enriched)})


@app.route('/api/search/fuzzy', methods=['POST'])
def api_fuzzy_search():
    data = request.get_json(silent=True) or {}
    query = data.get('query', '').strip()
    if not query:
        return jsonify({'success': False, 'error': 'query required'}), 400
    try:
        from .doubao_api import API_KEY, API_URL, MODEL
        import requests as req
        all_docs = list_documents(limit=100)
        if API_KEY and API_KEY != 'your_api_key_here' and all_docs:
            titles_str = '\n'.join([f'- [{d["id"]}] {d["title"]} (tags: {d.get("tags", "")})' for d in all_docs[:50]])
            headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {API_KEY}'}
            search_prompt = f'User query: {query}\nDocument list:\n{titles_str}\nReturn JSON: {{"ids": ["id1","id2"], "explanation": "..."}}'
            payload = {'model': MODEL, 'messages': [{'role': 'system', 'content': 'You are a document search assistant. Return ONLY valid JSON with ids array and explanation.'}, {'role': 'user', 'content': search_prompt}], 'temperature': 0.1, 'max_tokens': 1024}
            resp = req.post(API_URL, headers=headers, json=payload, timeout=30)
            resp.raise_for_status()
            ai_text = resp.json()['choices'][0]['message']['content'].strip()
            try:
                import json as j
                parsed = j.loads(ai_text.replace('```json', '').replace('```', '').strip())
                matched_ids = parsed.get('ids', [])
            except Exception:
                matched_ids = []
            results = []
            seen = set()
            for did in matched_ids:
                doc = get_document(did)
                if doc and did not in seen:
                    seen.add(did)
                    results.append({'id': did, 'title': doc.get('title', ''), 'tags': doc.get('tags', ''), 'created_at': doc.get('created_at', ''), 'preview': get_search_preview(did, context_lines=2)})
            return jsonify({'success': True, 'results': results, 'query': query, 'count': len(results), 'method': 'llm'})
        else:
            results = fts_search(query, limit=10)
            enriched = [{'id': r['id'], 'title': r['title'], 'tags': r.get('tags', ''), 'created_at': r.get('created_at', ''), 'preview': get_search_preview(r['id'], keyword=query, context_lines=2)} for r in results]
            return jsonify({'success': True, 'results': enriched, 'query': query, 'count': len(enriched), 'method': 'fts'})
    except Exception as e:
        results = fts_search(query, limit=10)
        enriched = [{'id': r['id'], 'title': r['title'], 'tags': r.get('tags', ''), 'created_at': r.get('created_at', ''), 'preview': get_search_preview(r['id'], keyword=query, context_lines=2)} for r in results]
        return jsonify({'success': True, 'results': enriched, 'query': query, 'count': len(enriched), 'method': 'fts', 'fallback': str(e)})


@app.route('/api/tags', methods=['GET'])
def api_get_tags():
    tags = get_all_tags()
    return jsonify({'success': True, 'tags': tags})


@app.route('/api/sticker-image', methods=['GET'])
def api_sticker_image():
    from flask import send_file
    import io
    path = request.args.get('path', '')
    if path in _sticker_cache:
        return send_file(io.BytesIO(_sticker_cache[path]), mimetype='image/png')
    if not path or not os.path.exists(path):
        return jsonify({'success': False, 'error': 'sticker not found'}), 404
    safe_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'stickers')
    real_path = os.path.realpath(path)
    if not real_path.startswith(os.path.realpath(safe_dir)):
        return jsonify({'success': False, 'error': 'access denied'}), 403
    return send_file(real_path, mimetype='image/png')


# ââ Quiz Mode Upload âââââââââââââââââââââââââââââââââââââââââ
@app.route('/api/upload-quiz', methods=['POST'])
def upload_quiz():
    if 'file' not in request.files:
        return jsonify({'success': False, 'error': 'no file uploaded'}), 400
    file = request.files['file']
    if file.filename == '' or not allowed_file(file.filename):
        return jsonify({'success': False, 'error': 'invalid file'}), 400
    try:
        ext = secure_filename(file.filename).rsplit('.', 1)[1].lower()
        filename = f'{uuid.uuid4().hex}.{ext}'
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        result = process_quiz_image(filepath)
        if result.get('success'):
            title = file.filename.rsplit('.', 1)[0]
            html_content = markdown_to_html(result.get('markdown', ''), title=title, embed_images=True)
            doc_id = save_document(
                title=f'[Quiz] {title}',
                markdown_content=result.get('markdown', ''),
                html_content=html_content,
                original_image_path=filepath,
                stickers=[],
                metadata={'mode': 'quiz', 'question_count': result.get('question_count', 0)},
                tags='éé¢,quiz'
            )
            result['doc_id'] = doc_id
            result['html'] = html_content
            result['title'] = title
        try:
            os.remove(filepath)
        except Exception:
            pass
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'error': f'error: {str(e)}'}), 500


# ââ Batch Upload ââââââââââââââââââââââââââââââââââââââââââââ
@app.route('/api/batch-upload', methods=['POST'])
def upload_batch():
    files = request.files.getlist('files[]')
    if not files:
        return jsonify({'success': False, 'error': 'no files uploaded'}), 400
    filepaths = []
    try:
        for file in files:
            if file.filename == '' or not allowed_file(file.filename):
                continue
            ext = secure_filename(file.filename).rsplit('.', 1)[1].lower()
            filename = f'{uuid.uuid4().hex}.{ext}'
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)
            filepaths.append((file.filename, filepath))
        if not filepaths:
            return jsonify({'success': False, 'error': 'no valid files'}), 400
        # Process batch
        image_paths = [fp for _, fp in filepaths]
        result = process_batch_images(image_paths)
        if result.get('success'):
            title = f'Batch Scan ({len(filepaths)} pages)'
            html_content = markdown_to_html(result.get('markdown', ''), title=title, embed_images=True)
            doc_id = save_document(
                title=title,
                markdown_content=result.get('markdown', ''),
                html_content=html_content,
                metadata={'mode': 'batch', 'page_count': result.get('page_count', 0), 'files': [fn for fn, _ in filepaths]},
                stickers=[],
                tags='batch'
            )
            result['doc_id'] = doc_id
            result['html'] = html_content
            result['title'] = title
        for _, fp in filepaths:
            try:
                os.remove(fp)
            except Exception:
                pass
        return jsonify(result)
    except Exception as e:
        for _, fp in filepaths:
            try:
                os.remove(fp)
            except Exception:
                pass
        return jsonify({'success': False, 'error': f'error: {str(e)}'}), 500


# ââ Update Document Tags ââââââââââââââââââââââââââââââââââââ
@app.route('/api/documents/<doc_id>/tags', methods=['PATCH'])
def api_update_tags(doc_id):
    data = request.get_json(silent=True) or {}
    tags_str = data.get('tags', '')
    if isinstance(tags_str, list):
        tags_str = ','.join(tags_str)
    if update_document_tags(doc_id, tags_str):
        updated_tags = [t.strip() for t in tags_str.split(',') if t.strip()]
        return jsonify({'success': True, 'tags': updated_tags})
    return jsonify({'success': False, 'error': 'document not found'}), 404


# ââ Update Document Content âââââââââââââââââââââââââââââââââ
@app.route('/api/documents/<doc_id>/content', methods=['PUT'])
def api_update_content(doc_id):
    data = request.get_json(silent=True) or {}
    markdown_content = data.get('markdown', '')
    if update_document_content(doc_id, markdown_content):
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'document not found'}), 404


# ââ TTS: Text-to-Speech ââââââââââââââââââââââââââââââââââââââ
@app.route('/api/tts', methods=['POST'])
def api_tts():
    data = request.get_json(silent=True) or {}
    text = data.get('text', '')
    voice = data.get('voice', 'å°ç³')
    clone_id = data.get('clone_id', '')
    if not text:
        return jsonify({'success': False, 'error': 'no text provided'}), 400
    try:
        if voice == 'clone' and clone_id:
            from .tts_engine import synthesize_with_clone
            success, audio_bytes, fmt = synthesize_with_clone(text, clone_id=clone_id)
        else:
            from .tts_engine import synthesize
            success, audio_bytes, fmt = synthesize(text, voice=voice)
        if success:
            import base64 as _b64
            return jsonify({'success': True, 'audio': _b64.b64encode(audio_bytes).decode('utf-8'), 'format': fmt})
        else:
            return jsonify({'success': False, 'error': audio_bytes}), 500
    except Exception as e:
        return jsonify({'success': False, 'error': f'TTS error: {str(e)}'}), 500


# ââ Voice Clone Upload âââââââââââââââââââââââââââââââââââââââ
@app.route('/api/voice-clone-upload', methods=['POST'])
def api_voice_clone_upload():
    if 'audio' not in request.files:
        return jsonify({'success': False, 'error': 'no audio file'}), 400
    file = request.files['audio']
    if file.filename == '':
        return jsonify({'success': False, 'error': 'empty filename'}), 400
    try:
        audio_data = file.read()
        if len(audio_data) > 10 * 1024 * 1024:
            return jsonify({'success': False, 'error': 'file too large (max 10MB)'}), 400
        import uuid as _uid
        clone_id = _uid.uuid4().hex[:16]
        from .tts_engine import store_clone_audio
        mime = file.content_type or 'audio/wav'
        store_clone_audio(clone_id, audio_data, mime)
        return jsonify({'success': True, 'clone_id': clone_id, 'filename': file.filename})
    except Exception as e:
        return jsonify({'success': False, 'error': f'upload error: {str(e)}'}), 500

