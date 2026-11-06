"""Offline RouterNet landmark detection. No runtime network calls."""
from pathlib import Path
import sys
import time
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
VENDOR = ROOT / ('vendor/routernet' if getattr(sys, 'frozen', False) else 'src/vendor/routernet')
sys.path.insert(0, str(VENDOR))


def load_image(path):
    path = Path(path)
    if path.suffix.lower() in ('.dcm', '.dicom'):
        import pydicom
        from pydicom.pixels import apply_modality_lut, apply_voi_lut
        ds = pydicom.dcmread(path)
        data = ds.pixel_array
        if data.ndim > 2:
            raise ValueError('当前版本支持单帧灰度正位影像，请先导出单张影像。')
        data = apply_voi_lut(apply_modality_lut(data, ds), ds).astype(np.float64)
        lo, hi = np.percentile(data, [.2, 99.8])
        data = np.clip((data-lo)/max(hi-lo, 1)*255, 0, 255).astype(np.uint8)
        if ds.get('PhotometricInterpretation') == 'MONOCHROME1':
            data = 255-data
        im = Image.fromarray(data).convert('RGB')
        spacing = ds.get('PixelSpacing', ds.get('ImagerPixelSpacing'))
        if spacing and len(spacing) == 2:
            # Convert rectangular pixels to square display/measurement pixels.
            ratio = float(spacing[1])/float(spacing[0])
            if abs(ratio-1) > .001:
                im = im.resize((max(1, round(im.width*ratio)), im.height), Image.Resampling.BICUBIC)
        return im
    return ImageOps.exif_transpose(Image.open(path)).convert('RGB')


def suggest_region(image):
    """Conservative layout heuristic only; users can replace the ROI."""
    import cv2
    rgb = np.array(image)
    h, w = rgb.shape[:2]
    small = cv2.resize(rgb, (max(1, w//4), max(1, h//4)))
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    neutral = (small.max(2).astype(int)-small.min(2).astype(int) < 24)
    mask = ((gray > 38) & neutral).astype('uint8')
    # Remove phone/viewer headers and thumbnail bars using dark side margins.
    sw=small.shape[1];edge=max(2,sw//25)
    margins=np.concatenate([small[:,:edge],small[:,-edge:]],axis=1)
    dark_rows=np.median(margins.max(2),axis=1)<28
    runs=[];start=None
    for row,value in enumerate(np.r_[dark_rows,False]):
        if value and start is None:start=row
        if not value and start is not None:runs.append((row-start,start,row));start=None
    if runs:
        length,top,bottom=max(runs)
        if length>small.shape[0]*.35:
            mask[:top]=0;mask[bottom:]=0
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(mask)
    candidates = [(s[4], s) for s, c in zip(stats[1:], centroids[1:])
                  if s[3] > h/4*.35 and .25*w/4 < c[0] < .75*w/4]
    if candidates:
        s = max(candidates, key=lambda pair: pair[0])[1]
        x, y, bw, bh = s[:4]*4
    else:
        x,y,bw,bh = .08*w,.05*h,.84*w,.90*h
    # An editable heuristic, not an anatomical detector: detect expansion from
    # neck to shoulders, then estimate thoracolumbar span from body width.
    top = y + .22*bh
    if candidates:
        component_index=int(np.flatnonzero(np.all(stats==s,axis=1))[0])
        body=(labels==component_index)
        widths=[]
        for row in range(int(y/4),min(small.shape[0],int((y+bh*.55)/4))):
            inds=np.flatnonzero(body[row]);widths.append(inds[-1]-inds[0] if len(inds) else 0)
        if len(widths)>10:
            profile=np.convolve(widths,np.ones(7)/7,'same')
            hits=np.flatnonzero(profile>np.percentile(profile,95)*.75)
            if len(hits):top=y+float(hits[0])*4
    bottom = min(y+bh,top+1.05*bw)
    center = x+bw*.5
    halfwidth = min(bw*.22, (bottom-top)*.28)
    return [max(0, center-halfwidth), max(0, top), min(w, center+halfwidth), min(h,bottom)]


class Predictor:
    def __init__(self):
        import torch
        from spineNet import SpineNet
        torch.set_num_threads(min(4, max(1, __import__('os').cpu_count() or 1)))
        weights = ROOT / 'models/routernet_cpu.pt'
        if not weights.is_file() and not getattr(sys,'frozen',False):
            weights=ROOT.parent/'软件/Windows/脊柱角度测量/_internal/models/routernet_cpu.pt'
        checkpoint = torch.load(weights, map_location='cpu', weights_only=True)
        self.mean_centers = checkpoint['mean_centers'].numpy()
        self.mean_corners = checkpoint['mean_corners'].numpy()
        windows = np.array([[96,64],[60,40],[60,40],[40,20],[32,16]])
        self.model = SpineNet({'corner':8,'center':34,'center_pt':2},17,5,windows,False)
        self.model.load_state_dict(checkpoint['state_dict'], strict=True)
        self.model.eval()

    def predict(self, image, region):
        import torch
        import cv2
        start = time.perf_counter()
        x0,y0,x1,y1 = map(float, region)
        if x1-x0 < 20 or y1-y0 < 100:
            raise ValueError('选区过小，请框住从第一胸椎至第五腰椎的完整胸腰椎。')
        # Pad symmetrically to preserve image aspect ratio. The initialization
        # uses the vertical span of the ROI; no image stretching is performed.
        span = y1-y0
        pad = span*.06
        crop_top, crop_bottom = y0-pad, y1+pad
        scale = 704/(crop_bottom-crop_top)
        crop_width = 384/scale
        center_x = (x0+x1)/2
        crop_left = center_x-crop_width/2
        affine = np.array([[scale,0,-crop_left*scale],[0,scale,-crop_top*scale]],dtype=np.float32)
        gray = np.asarray(image.convert('L'))
        resized = cv2.warpAffine(gray,affine,(384,704),flags=cv2.INTER_LINEAR,borderValue=0)
        # Mean shapes were normalized using GenerateBBox in the upstream code:
        # bbox width = center-span / 4, height = center-span / 2.
        sh = span*scale
        cx = 192.
        # GenerateBBox is centered on the mean of the 17 centers, not the
        # midpoint between T1 and L5. Match the author's asymmetric mean shape.
        mean_y_min = float(self.mean_centers[:,1].min())
        mean_y_max = float(self.mean_centers[:,1].max())
        cy = (y0-crop_top)*scale - mean_y_min*sh/(mean_y_max-mean_y_min)
        def absolute(relative):
            result = relative.copy()
            result[:,0] = result[:,0]*(sh/8)+cx
            result[:,1] = result[:,1]*(sh/4)+cy
            return result
        centers = absolute(self.mean_centers)
        corners = absolute(self.mean_corners)
        offsets = (corners.reshape(17,4,2)-corners.reshape(17,4,2).mean(1)[:,None]).reshape(68,2)
        tensor = torch.from_numpy(resized.astype(np.float32)/255)[None,None].repeat(1,3,1,1)
        with torch.inference_mode():
            result = self.model(tensor,1,torch.from_numpy(centers.astype(np.float32))[None],
                                torch.from_numpy(offsets.astype(np.float32))[None],8)
        points = result['corner_pts_pos_2'][0].numpy().reshape(17,4,2)
        points[:,:,0] = points[:,:,0]/scale+crop_left
        points[:,:,1] = points[:,:,1]/scale+crop_top
        return {'points':points.tolist(),'seconds':round(time.perf_counter()-start,3),
                'region':list(region),'model':'RouterNet best_corner / CPU exact integral pooling',
                'reviewed':False}
