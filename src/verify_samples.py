from pathlib import Path
import json
from PIL import ImageDraw
from inference import Predictor, load_image, suggest_region

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [
    ('样例一',str(ROOT/'样例影像/样例一.jpg')),
    ('样例二',str(ROOT/'样例影像/样例二.jpg'))]

if __name__ == '__main__':
    predictor = Predictor()
    for name,path in SAMPLES:
        im = load_image(path)
        roi = suggest_region(im)
        result = predictor.predict(im,roi)
        canvas = im.copy()
        d=ImageDraw.Draw(canvas)
        d.rectangle(roi,outline='cyan',width=3)
        for k,p in enumerate(result['points']):
            for x,y in p:
                d.ellipse((x-4,y-4,x+4,y+4),fill='yellow')
            d.line(p[0]+p[1], fill='red',width=3)
            d.line(p[2]+p[3], fill='lime',width=3)
            d.text((p[0][0]-45,p[0][1]),str(k+1),fill='cyan',stroke_width=1)
        canvas.save(ROOT/'验证结果'/f'{name}_关键点.png')
        (ROOT/'验证结果'/f'{name}_识别.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(name,roi,result['seconds'])
