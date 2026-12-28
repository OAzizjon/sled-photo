"""In-memory registration of two previews. A difference map is not an edit detector."""
import base64
import io
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageOps

_vision = str(Path(__file__).resolve().parent/'tools'/'vision')
if _vision not in sys.path and Path(_vision).is_dir():
    sys.path.append(_vision)
try:
    import cv2
except (ImportError, OSError):
    cv2 = None


_LIMIT = 960
_MIN_POINTS = 12
_MAX_POINTS = 1600
_BORDER = (30, 36, 43)


def _preview(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 12 * 1024 * 1024:
        return None
    with Image.open(io.BytesIO(raw), formats=['JPEG', 'PNG', 'WEBP']) as image:
        if image.width * image.height > 20_000_000 or getattr(image, 'is_animated', False):
            return None
        image.thumbnail((_LIMIT, _LIMIT), Image.Resampling.LANCZOS)
        if min(image.size) < 64:
            return None
        image = ImageOps.exif_transpose(image)
        if 'A' in image.getbands() or 'transparency' in image.info:
            rgba = image.convert('RGBA')
            image = Image.new('RGB', rgba.size, 'white')
            image.paste(rgba, mask=rgba.getchannel('A'))
        return np.asarray(image.convert('RGB'))


def _data_url(array):
    buf = io.BytesIO()
    Image.fromarray(array).save(buf, 'JPEG', quality=90, subsampling=0)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def _features(sift, pixels):
    points, descriptors = sift.detectAndCompute(cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY), None)
    if descriptors is None or len(points) < _MIN_POINTS:
        return None
    # SIFT can return more than nfeatures for tied responses on repeating patterns.
    return np.float32([point.pt for point in points[:_MAX_POINTS]]), descriptors[:_MAX_POINTS]


def _pairs(matcher, first, second):
    return {m.queryIdx: m.trainIdx for m, n in matcher.knnMatch(first, second, k=2)
            if m.distance < .75 * n.distance}


def _transform(original, candidate):
    """Fit a similarity transform. Perspective or local deformations stay unmodelled."""
    dst, dst_features = original
    src, src_features = candidate
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    forward = _pairs(matcher, src_features, dst_features)
    if len(forward) < _MIN_POINTS:
        return None
    reverse = _pairs(matcher, dst_features, src_features)
    pairs = []
    used_src, used_dst = set(), set()
    for i, j in forward.items():
        if reverse.get(j) != i:
            continue
        # Several SIFT orientations can describe one physical keypoint.
        a, b = tuple(np.rint(src[i])), tuple(np.rint(dst[j]))
        if a not in used_src and b not in used_dst:
            used_src.add(a)
            used_dst.add(b)
            pairs.append((i, j))
    if len(pairs) < _MIN_POINTS:
        return None
    indices = np.asarray(pairs)
    a, b = src[indices[:, 0]], dst[indices[:, 1]]
    matrix, mask = cv2.estimateAffinePartial2D(
        a, b, method=cv2.RANSAC, ransacReprojThreshold=2.8,
        maxIters=1200, confidence=.995, refineIters=10)
    if matrix is None or not np.isfinite(matrix).all():
        return None
    scale = np.linalg.norm(matrix[:, 0])
    if not .15 <= scale <= 6:
        return None
    error = np.linalg.norm(a @ matrix[:, :2].T + matrix[:, 2] - b, axis=1)
    keep = mask.ravel().astype(bool) & (error < 2.8)
    count = int(keep.sum())
    if count < max(_MIN_POINTS, len(pairs) * .55) or np.median(error[keep]) > 1.25:
        return None
    area = cv2.contourArea(cv2.convexHull(b[keep]))
    return matrix, scale, count, area


def _agreement(a, b, valid):
    # Require shared local texture beyond the matched keypoints. Clip strong edges
    # so that a single common watermark or an added caption cannot dominate.
    def details(rgb):
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        return np.clip(gray - cv2.GaussianBlur(gray, (0, 0), 4), -15, 15)[valid]
    x, y = details(a), details(b)
    xx, yy = (x*x).sum(), (y*y).sum()
    return min(xx, yy) > x.size and (x*y).sum() > .52 * np.sqrt(xx*yy)


def _coarse_shift(base, crop):
    """Seek one unambiguous translation in at least three large windows."""
    step = max(1, round(max(base.shape)/256))
    big, small = (cv2.resize(image, None, fx=1/step, fy=1/step,
                             interpolation=cv2.INTER_AREA) for image in (base, crop))
    h, w = small.shape[0] // 2, small.shape[1] // 2
    shifts = []
    for x, y in ((0, 0), (w, 0), (0, h), (w, h), (w//2, h//2)):
        template = small[y:y+h, x:x+w]
        if template.std() < 5:
            continue
        scores = cv2.matchTemplate(big, template, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (u, v) = cv2.minMaxLoc(scores)
        if peak < .90:
            continue
        # Reject periodic motifs with another equally plausible location.
        radius = max(4, min(w, h)//6)
        scores[max(0, v-radius):v+radius+1, max(0, u-radius):u+radius+1] = 0
        if peak - scores.max() >= .02:
            shifts.append((u-x, v-y))
    if len(shifts) < 3:
        return None
    offset = np.median(shifts, axis=0)
    if np.count_nonzero(np.max(np.abs(shifts - offset), axis=1) <= 1) < 3:
        return None
    dx, dy = np.rint(offset * step).astype(int)
    return dx, dy, step + 2


def _translated(base, other, core, *, resampled=False):
    """Inliers count disjoint textured patches supporting the proposed transform."""
    height, width = base.shape[:2]
    h, w = other.shape[:2]
    if h > height or w > width or h*w < .30 * height*width or min(h, w) < 96:
        return None
    gray = cv2.cvtColor(base, cv2.COLOR_RGB2GRAY)
    target = cv2.cvtColor(other, cv2.COLOR_RGB2GRAY)
    y0, y1, x0, x1 = core
    if resampled:
        # After a scale search require a unique peak across the entire content,
        # then check each patch at that predicted position.
        content = target[y0:y1, x0:x1]
        scores = cv2.matchTemplate(gray, content, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (dx, dy) = cv2.minMaxLoc(scores)
        radius = max(4, min(content.shape)//8)
        scores[max(0,dy-radius):dy+radius+1, max(0,dx-radius):dx+radius+1] = 0
        if peak < .98 or peak - scores.max() < .02:
            return None
        radius = 0
    else:
        proposal = _coarse_shift(gray, target[y0:y1, x0:x1])
        if proposal is None:
            return None
        dx, dy, radius = proposal
    dx -= x0
    dy -= y0
    if not (-radius <= dx <= width-w+radius and -radius <= dy <= height-h+radius):
        return None
    side = max(12, round(min(h, w)/9), round(max(h, w)/18))
    points = []
    for y in range(y0, y1-side+1, side):
        for x in range(x0, x1-side+1, side):
            tile = target[y:y+side, x:x+side]
            if tile.std() < 4:
                continue
            left, top = max(0, x+dx-radius), max(0, y+dy-radius)
            window = gray[top:y+dy+side+radius, left:x+dx+side+radius]
            if min(window.shape) < side:
                continue
            score = cv2.matchTemplate(window, tile, cv2.TM_CCOEFF_NORMED)
            _, peak, _, (u, v) = cv2.minMaxLoc(score)
            if peak >= (.97 if resampled else .95):
                points.append((left+u-x, top+v-y, x, y))
    if len(points) < 20:
        return None
    points = np.asarray(points)
    inliers = points
    if not resampled:
        dx, dy = np.rint(np.median(points[:, :2], axis=0)).astype(int)
        if not (0 <= dx <= width-w and 0 <= dy <= height-h):
            return None
        inliers = points[np.max(np.abs(points[:, :2] - (dx, dy)), axis=1) <= 1]
        if len(inliers) < max(20, len(points)*.75):
            return None
    hull = cv2.convexHull(np.float32(inliers[:, 2:]))
    if cv2.contourArea(hull) < .22 * w*h:
        return None
    # Check RGB across all unmasked cells, even those without correspondences.
    sigma = 1.6 if resampled else 1.
    a = cv2.GaussianBlur(base[dy:dy+h, dx:dx+w], (0, 0), sigma)
    b = cv2.GaussianBlur(other, (0, 0), sigma)
    delta = cv2.absdiff(a, b).max(axis=2)
    check = delta[y0:y1, x0:x1]
    if np.count_nonzero(check <= 12) < (.92 if resampled else .85) * check.size:
        return None
    aligned = np.empty_like(base)
    valid = np.zeros((height, width), dtype=bool)
    difference = np.zeros((height, width), dtype=np.uint8)
    region = np.s_[dy:dy+h, dx:dx+w]
    aligned[region], valid[region], difference[region] = other, True, delta
    return _output(base, aligned, valid, difference, len(inliers))


def _content(image):
    """Exclude at most one flat full-width or full-height band from fitting only."""
    h, w = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    best, region = 0., (0,h,0,w)
    for side, view in enumerate((gray, gray[::-1], gray.T, gray.T[::-1])):
        edge = np.median(view[0])
        lines = np.mean(np.abs(view[:len(view)//3].astype(np.float32) - edge) < 10, axis=1)
        if lines[0] < .9:
            continue
        jumps = lines[:-3] - lines[3:]
        n = int(np.argmax(jumps)) + 3
        if (.05 * len(view) < n < .30 * len(view) and jumps[n-3] > max(.5,best)
                and np.mean(lines[:n-2]) > .70):
            best = jumps[n-3]
            region = ((n,h,0,w), (0,h-n,0,w), (0,h,n,w), (0,h,0,w-n))[side]
    return region


def _estimate_scale(base, crop, core):
    """Coarse-to-fine template search. A scale alone is never a match."""
    h, w = base.shape[:2]
    y0, y1, x0, x1 = core
    ph, pw = crop.shape[:2]
    lo = max(.5, np.sqrt(.30 * h*w/(ph*pw)))
    hi = min(w/pw, h/ph, 4.)
    if hi <= lo:
        return None
    source = cv2.cvtColor(base, cv2.COLOR_RGB2GRAY)
    target = cv2.cvtColor(crop[y0:y1,x0:x1], cv2.COLOR_RGB2GRAY)
    if target.std() < 7:
        return None
    left, right = lo, hi
    for size, steps in ((144, 17), (360, 9), (720, 7)):
        reduction = min(1., size/max(h,w))
        image = cv2.resize(source, None, fx=reduction, fy=reduction, interpolation=cv2.INTER_AREA)
        best, scale = 0., None
        for factor in np.linspace(left, right, steps):
            side = factor * reduction
            patch = cv2.resize(target, None, fx=side, fy=side, interpolation=cv2.INTER_AREA)
            _, peak, _, _ = cv2.minMaxLoc(cv2.matchTemplate(image, patch, cv2.TM_CCOEFF_NORMED))
            if peak > best:
                best, scale = peak, factor
        if best < .93:
            return None
        delta = (right-left)/(steps-1)
        left, right = max(lo,scale-delta), min(hi,scale+delta)
    return scale if best >= .97 else None


def _crop_alignment(base, other):
    h, w = other.shape[:2]
    if min(h, w) < 96:
        return None
    result = _translated(base, other, (0,h,0,w))
    if result:
        return result
    core = _content(other)
    scale = _estimate_scale(base, other, core)
    if scale is None:
        return None
    resized = cv2.resize(other, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    return _translated(base, resized, tuple(round(x*scale) for x in core), resampled=True)


def _render(base, other, fit):
    matrix, scale, count, area = fit
    h, w = base.shape[:2]
    mask = cv2.warpAffine(np.full(other.shape[:2], 255, np.uint8), matrix, (w, h))
    valid = mask >= 128
    overlap = int(valid.sum())
    if (overlap < .18 * w*h or overlap < .18 * other.shape[0]*other.shape[1]*scale**2
            or area < .08 * overlap):
        return None
    aligned = cv2.warpAffine(other, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)
    # Compare blurred colours, using approximately one pixel at the coarser scale.
    sigma = max(1., .85 * scale)
    a = cv2.GaussianBlur(base, (0, 0), sigma)
    b = cv2.GaussianBlur(aligned, (0, 0), sigma)
    inner = cv2.erode(mask, np.ones((11, 11), np.uint8)) == 255
    if not _agreement(a, b, inner):
        return None
    return _output(base, aligned, valid, cv2.absdiff(a, b).max(axis=2), count)


def _output(base, aligned, valid, difference, count):
    overlap = int(valid.sum())
    changed = (difference >= 32) & valid
    # Neutral background shows location. Red to yellow shows increasing difference.
    gray = cv2.cvtColor(base, cv2.COLOR_RGB2GRAY)
    heatmap = cv2.cvtColor(gray // 2 + 24, cv2.COLOR_GRAY2RGB)
    intensity = difference[changed].astype(np.int16)
    heatmap[changed] = np.column_stack((
        np.full_like(intensity, 255), np.minimum(215, 40 + (intensity - 32)*2),
        np.full_like(intensity, 30)))
    aligned[~valid] = _BORDER
    heatmap[~valid] = _BORDER
    return dict(aligned=_data_url(aligned), heatmap=_data_url(heatmap),
                coverage=round(100*overlap/valid.size, 1),
                changed=round(100*int(changed.sum())/overlap, 1), inliers=count)


def register(original: bytes, candidate: bytes) -> dict | None:
    """Return two same-frame JPEG previews and percentages, or None if uncertain.

    coverage uses the original preview as denominator. changed uses only the
    overlap and counts pixels with a smoothed RGB channel difference >= 32/255.
    """
    if cv2 is None or not hasattr(cv2, 'SIFT_create'):
        return None
    try:
        base = _preview(original)
        other = _preview(candidate)
        if base is None or other is None:
            return None
        sift = cv2.SIFT_create(nfeatures=_MAX_POINTS, contrastThreshold=.025)
        ref = _features(sift, base)
        if ref is None:
            return _crop_alignment(base, other)
        for view in (other, np.fliplr(other)):
            features = _features(sift, view)
            if features is None:
                continue
            fit = _transform(ref, features)
            if fit is not None:
                result = _render(base, view, fit)
                if result is not None:
                    if result['inliers'] < 20:
                        return _crop_alignment(base, view) or result
                    return result
        return _crop_alignment(base, other)
    except (cv2.error, Image.DecompressionBombError, Image.DecompressionBombWarning,
            OSError, ValueError, OverflowError, SyntaxError):
        return None
