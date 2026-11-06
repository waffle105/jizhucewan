"""Numerical, offline and native-GUI checks, also callable in the packaged exe."""
import json
import math
from pathlib import Path
import socket
import sys
import time
import numpy as np
from PIL import Image
from geometry import cobb_angle, suggest_curves, export_image
from inference import Predictor


def run(output):
    report={'checks':[],'passed':False}
    def check(name,condition):
        if not condition:raise AssertionError(name)
        report['checks'].append(name)
    try:
        p=np.array([[0.,0.],[100.,0.],[0.,100.],[100.,100+100/math.sqrt(3)]])
        check('known 30 degree angle',abs(cobb_angle(p)-30)<1e-8)
        t=math.radians(103);rot=np.array([[math.cos(t),-math.sin(t)],[math.sin(t),math.cos(t)]])
        check('rotation scale translation invariance',abs(cobb_angle(p@rot.T*2.37+88)-30)<1e-7)
        check('parallel lines',cobb_angle([[0,0],[100,0],[20,20],[120,20]])<1e-8)
        severe=np.array([[0,0],[50,86.60254038],[0,100],[50,13.39745962]])
        check('severe angle is not replaced by supplement',abs(cobb_angle(severe)-120)<1e-5)
        try:cobb_angle([[0,0],[0,0],[1,1],[2,2]]);raise AssertionError('missing zero guard')
        except ValueError:report['checks'].append('zero-length line rejected')
        sys.path.insert(0,str(Path(__file__).parent/'vendor/routernet'))
        import torch
        from precise_pool_cpu import prroi_pool2d
        y,x=np.mgrid[:9,:10]
        feature=torch.from_numpy((2*x+3*y+5).astype(np.float32))[None,None]
        roi=torch.tensor([[0.,1.2,1.4,6.3,5.2]])
        pooled=prroi_pool2d(feature,roi,2,3,1.).numpy()[0,0]
        ex=np.linspace(1.2,6.3,4);ey=np.linspace(1.4,5.2,3)
        expected=2*(ex[:-1]+ex[1:])[None]/2+3*(ey[:-1]+ey[1:])[:,None]/2+5
        check('exact bilinear pool affine function',np.max(abs(pooled-expected))<2e-5)
        # Independent dense midpoint integration, including zero-padding borders.
        from precise_pool_cpu import prroi_pool2d as pool
        rng=np.random.default_rng(77);field=rng.normal(size=(5,6)).astype(np.float32)
        bounds=(-.7,-.4,4.3,3.9);n=700
        xx=bounds[0]+(np.arange(n)+.5)*(bounds[2]-bounds[0])/n
        yy=bounds[1]+(np.arange(n)+.5)*(bounds[3]-bounds[1])/n
        x0=np.floor(xx).astype(int);y0=np.floor(yy).astype(int)
        dense=np.zeros((n,n))
        for dy in (0,1):
            for dx in (0,1):
                ix=x0+dx;iy=y0+dy
                values=field[np.clip(iy,0,4)[:,None],np.clip(ix,0,5)[None,:]]
                values=values*((iy>=0)&(iy<5))[:,None]*((ix>=0)&(ix<6))[None,:]
                dense+=values*(1-abs(yy-iy))[:,None]*(1-abs(xx-ix))[None,:]
        computed=float(pool(torch.from_numpy(field)[None,None],torch.tensor([[0.,*bounds]]),1,1,1.)[0,0,0,0])
        check('CPU pool versus independent numerical integral including boundaries',abs(computed-float(dense.mean()))<2e-5)
        # Any attempted connection fails during model load and forward inference.
        original_connect=socket.socket.connect
        def no_connect(*args,**kwargs):raise AssertionError('unexpected network access')
        socket.socket.connect=no_connect
        try:
            started=time.perf_counter();model=Predictor()
            gradient=np.tile(np.linspace(10,230,420,dtype=np.uint8),(900,1))
            result=model.predict(Image.fromarray(gradient).convert('RGB'),[80,100,340,800])
            check('local model loads and infers with network connections forbidden',np.shape(result['points'])==(17,4,2))
            check('model output finite',np.isfinite(result['points']).all())
            report['model_load_and_inference_seconds']=round(time.perf_counter()-started,3)
        finally:socket.socket.connect=original_connect
        synthetic=[]
        tilts=[0,5,10,15,10,5,0,-5,-10,-15,-10,-5,0,5,10,15,10]
        for i,deg in enumerate(tilts):
            dy=30*math.tan(math.radians(deg));y=40+i*45
            synthetic.append([[180,y],[240,y+dy],[180,y+22],[240,y+22+dy]])
        curves,warnings=suggest_curves(synthetic,(500,900))
        check('multiple tilt runs produce ordered per-curve candidates',len(curves)>=2 and all(c['upper']<c['lower'] for c in curves))
        check('automatic measurements start unreviewed',all(not c['reviewed'] for c in curves))
        image_path=output.with_suffix('.png');export_image(Image.new('RGB',(500,900),'#111111'),curves,image_path)
        check('annotated PNG export',image_path.is_file() and Image.open(image_path).width>500)
        image_path.unlink()
        report['passed']=True
    except Exception as e:
        import traceback
        report['error']=str(e);report['traceback']=traceback.format_exc()
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if not report['passed']:raise RuntimeError(report.get('error','self-test failed'))
    return report


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1])),ensure_ascii=False,indent=2))
