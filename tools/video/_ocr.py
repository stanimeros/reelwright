"""Text and face boxes in images via Apple Vision (macOS, through pyobjc), for check_export.py and study_reel.py.

    from _ocr import text_boxes
    boxes = text_boxes(["a.jpg", "b.png"])   # {path: [(text, conf, x, y, w, h), ...]}

x, y, w, h are normalized 0..1 with the origin top-left. Box positions are
reliable for any script; the recognized text itself is only reliable for Latin
(Greek comes out transliterated) — it's a label, the check uses the boxes.
Raises ImportError when pyobjc's Vision/Quartz frameworks aren't installed.
Run directly (python3 tools/video/_ocr.py <img…>) to print one tab-separated line per box: path text conf x y w h.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401  (no-op when imported from a tool already in the venv)
import objc  # noqa: E402
import Quartz  # noqa: E402
import Vision  # noqa: E402
from Foundation import NSURL  # noqa: E402


def _cgimage(path):
    src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
    return Quartz.CGImageSourceCreateImageAtIndex(src, 0, None) if src else None


def face_boxes(paths, min_conf=0.5):
    """{path: [(x, y, w, h), ...]} faces, same coordinates as text_boxes."""
    out = {}
    for path in paths:
        out[str(path)] = []
        with objc.autorelease_pool():
            cg = _cgimage(path)
            if cg is None:
                continue
            req = Vision.VNDetectFaceRectanglesRequest.alloc().init()
            ok, _err = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None).performRequests_error_([req], None)
            for obs in (req.results() or []) if ok else []:
                (x, y), (w, h) = obs.boundingBox()
                if obs.confidence() >= min_conf:
                    out[str(path)].append((x, 1 - (y + h), w, h))
    return out


def text_boxes(paths):
    out = {}
    for path in paths:
        key = str(path)
        out[key] = []
        with objc.autorelease_pool():
            cg = _cgimage(path)
            if cg is None:
                print(f"cannot read {key}", file=sys.stderr)
                continue
            req = Vision.VNRecognizeTextRequest.alloc().init()
            req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
            req.setUsesLanguageCorrection_(False)
            req.setMinimumTextHeight_(0.012)
            handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
            ok, _err = handler.performRequests_error_([req], None)
            if not ok:
                continue
            for obs in req.results() or []:
                cands = obs.topCandidates_(1)
                if not cands:
                    continue
                c = cands[0]
                (bx, by), (bw, bh) = obs.boundingBox()
                text = str(c.string()).replace("\t", " ")
                out[key].append((text, float(c.confidence()), bx, 1 - (by + bh), bw, bh))
    return out


if __name__ == "__main__":
    for p, items in text_boxes(sys.argv[1:]).items():
        for text, conf, x, y, w, h in items:
            print(f"{p}\t{text}\t{conf}\t{x}\t{y}\t{w}\t{h}")
