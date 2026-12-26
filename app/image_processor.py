"""
Image processing module: YOLO detection + edge analysis + sticker generation
"""
import os
import uuid
import cv2
import numpy as np
import torch

STICKERS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'stickers')
os.makedirs(STICKERS_DIR, exist_ok=True)
_DOCLAYOUT_MODEL_CACHE = None

# Document layout classes for DocLayout-YOLO
_STICKER_TARGETS = {0, 1, 3, 4, 5, 6, 7, 8, 9}  # all content regions except abandon(2)


def load_doclayout_model():
    """Load the DocLayout-YOLO model directly from .pt file, bypassing ultralytics wrapper."""
    global _DOCLAYOUT_MODEL_CACHE
    if _DOCLAYOUT_MODEL_CACHE is not None:
        return _DOCLAYOUT_MODEL_CACHE
    try:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        mp = os.path.join(base, 'DocLayout-YOLO', 'doclayout_yolo_docstructbench_imgsz1024.pt')
        if not os.path.exists(mp):
            return None
        ckpt = torch.load(mp, map_location='cpu', weights_only=False)
        model = ckpt['model'].float()
        model.eval()
        # Verify the model has the expected head
        last = model.model[-1]
        _DOCLAYOUT_MODEL_CACHE = {
            'model': model,
            'nc': getattr(last, 'nc', 10),
            'stride': model.stride.tolist() if hasattr(model, 'stride') else [8, 16, 32],
        }
        return _DOCLAYOUT_MODEL_CACHE
    except Exception:
        pass
    return None


def detect_with_doclayout(image_path, model_data, conf_threshold=0.25):
    """Run YOLO inference directly and extract detection boxes."""
    try:
        from torchvision.ops import nms as torch_nms
        from ultralytics.data.augment import LetterBox
    except ImportError:
        return []

    try:
        model = model_data['model']

        # Read image
        img = cv2.imread(image_path)
        if img is None:
            img = cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return []

        h0, w0 = img.shape[:2]

        # Preprocess (matching YOLO training pipeline)
        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        lb = LetterBox(new_shape=1024, auto=False, stride=32)
        im = lb(image=img_rgb)
        im = im.transpose(2, 0, 1)[::-1]  # HWC to CHW, RGB to BGR
        im = np.ascontiguousarray(im)
        im = torch.from_numpy(im).float() / 255.0
        im = im.unsqueeze(0)

        with torch.no_grad():
            out = model(im)

        # Extract predictions from dict output format
        if isinstance(out, dict):
            raw = out.get('one2one', out.get('one2many', None))
            if isinstance(raw, (list, tuple)):
                raw = raw[0] if len(raw) > 0 else None
        elif isinstance(out, (list, tuple)):
            raw = out[0] if len(out) > 0 else None
        else:
            raw = out

        if raw is None or not torch.is_tensor(raw):
            return []

        # raw shape: [1, 4+nc, num_preds] -> slice to [4+nc, num_preds]
        preds = raw[0]  # [14, 21504]
        bbox = preds[:4]   # [4, N] in xywh (cx, cy, w, h)
        cls = preds[4:]    # [nc, N]

        # Max confidence and class index
        conf, cls_ids = cls.max(dim=0)  # [N]

        # Filter by confidence threshold
        mask = conf > conf_threshold
        bbox = bbox[:, mask]
        conf = conf[mask]
        cls_ids = cls_ids[mask]

        if len(conf) == 0:
            return []

        # Convert xywh (cx, cy, w, h) to xyxy (x1, y1, x2, y2)
        x1 = bbox[0] - bbox[2] / 2
        y1 = bbox[1] - bbox[3] / 2
        x2 = bbox[0] + bbox[2] / 2
        y2 = bbox[1] + bbox[3] / 2
        boxes = torch.stack([x1, y1, x2, y2], dim=1)  # [N, 4]

        # Apply class-agnostic NMS
        keep = torch_nms(boxes, conf, 0.45)

        # Scale boxes back to original image coordinates
        gain = min(1024 / h0, 1024 / w0)
        pad_w = (1024 - w0 * gain) / 2
        pad_h = (1024 - h0 * gain) / 2

        detections = []
        for i in keep:
            bx = boxes[i]
            # Remove letterbox padding and undo scaling
            bx1 = max(0.0, float((bx[0] - pad_w) / gain))
            by1 = max(0.0, float((bx[1] - pad_h) / gain))
            bx2 = min(float(w0), float((bx[2] - pad_w) / gain))
            by2 = min(float(h0), float((bx[3] - pad_h) / gain))
            detections.append({
                "bbox": [int(bx1), int(by1), int(bx2), int(by2)],
                "class_id": int(cls_ids[i].item()),
                "class_name": str(int(cls_ids[i].item())),
                "confidence": float(conf[i].item()),
                "is_sticker_target": int(cls_ids[i].item()) in _STICKER_TARGETS,
                "source": "yolo",
            })
        return detections
    except Exception:
        return []


def detect_figures_via_contours(image_path):
    try:
        img = cv2.imread(image_path)
        if img is None:
            return []
        h, w = img.shape[:2]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        detections = []
        for cnt in contours:
            x, y, cw, ch = cv2.boundingRect(cnt)
            area = cw * ch
            total_area = w * h
            if total_area == 0:
                continue
            area_frac = area / total_area
            # Keep regions that are 2%-50% of image area
            if 0.02 < area_frac < 0.5:
                detections.append({
                    "bbox": [x, y, x + cw, y + ch],
                    "class_id": -1,
                    "class_name": 'contour_figure',
                    "confidence": area_frac,
                    'area_fraction': area_frac,
                    "is_sticker_target": True,
                    "source": 'contour',
                })
        return detections
    except Exception:
        return []


def detect_all_regions(image_path, use_yolo=True, conf_threshold=0.25):
    all_detections = []
    if use_yolo:
        try:
            model = load_doclayout_model()
            if model is not None:
                all_detections.extend(detect_with_doclayout(image_path, model, conf_threshold))
        except Exception:
            pass
    try:
        all_detections.extend(detect_figures_via_contours(image_path))
    except Exception:
        pass
    # Deduplicate overlapping detections
    merged = []
    for d in sorted(all_detections, key=lambda x: x["confidence"], reverse=True):
        overlap = False
        b1 = d["bbox"]
        for m in merged:
            b2 = m["bbox"]
            ix1, iy1 = max(b1[0], b2[0]), max(b1[1], b2[1])
            ix2, iy2 = min(b1[2], b2[2]), min(b1[3], b2[3])
            if ix2 > ix1 and iy2 > iy1:
                inter = (ix2 - ix1) * (iy2 - iy1)
                area1 = (b1[2] - b1[0]) * (b1[3] - b1[1])
                if inter / max(area1, 1) > 0.5:
                    overlap = True
                    break
        if not overlap:
            merged.append(d)
    return merged


def generate_stickers(image_path, detections, edge_method='canny'):
    stickers = []
    os.makedirs(STICKERS_DIR, exist_ok=True)
    for det in detections:
        if not det.get("is_sticker_target", False):
            continue
        bbox = det["bbox"]
        try:
            img = cv2.imread(image_path)
            if img is None:
                continue
            x1, y1, x2, y2 = bbox
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(img.shape[1], x2), min(img.shape[0], y2)
            if x2 <= x1 or y2 <= y1:
                continue
            crop = img[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            # Apply edge detection from __init__.py monkey-patch
            try:
                if len(crop.shape) == 3:
                    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                else:
                    gray = crop.copy()
                denoised = cv2.bilateralFilter(gray, 9, 75, 75)
                binary = cv2.adaptiveThreshold(denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 12)
                edge = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8), iterations=1)
            except Exception:
                edge = cv2.Canny(crop, 50, 150)
            sticker_filename = f'{uuid.uuid4().hex}.png'
            sticker_path = os.path.join(STICKERS_DIR, sticker_filename)
            cv2.imwrite(sticker_path, edge)
            # Build label from detection info
            class_name = det.get("class_name", '').replace('_', ' ').title()
            label = f'{class_name} ({x2 - x1}x{y2 - y1})'
            stickers.append({'path': sticker_path, 'label': label, "bbox": bbox})
        except Exception:
            continue
    return stickers


def process_image_pipeline(image_path, model=None, conf_threshold=0.25, edge_method='canny'):
    img = cv2.imread(image_path)
    h, w = img.shape[:2] if img is not None else (0, 0)
    detections = detect_all_regions(image_path, use_yolo=True, conf_threshold=conf_threshold)
    stickers = generate_stickers(image_path, detections, edge_method=edge_method)
    if not stickers and img is not None and h > 100 and w > 100:
        margin_x, margin_y = int(w * 0.05), int(h * 0.05)
        fallback = {
            "bbox": [margin_x, margin_y, w - margin_x, h - margin_y],
            "class_id": -1,
            "class_name": 'full_image',
            "confidence": 1.0,
            "is_sticker_target": True,
            "source": 'fallback',
        }
        stickers = generate_stickers(image_path, [fallback], edge_method=edge_method)
    return {
        'detections': detections,
        'stickers': stickers,
        'original_size': (w, h),
        'edge_method': edge_method,
        'sticker_count': len(stickers),
    }