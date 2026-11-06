"""Endplate-based Cobb geometry in original square-pixel image coordinates."""
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def orientation(line):
    a,b = np.asarray(line,dtype=float)
    v = b-a
    if not np.isfinite(v).all() or np.linalg.norm(v)<1:
        raise ValueError('测量线过短或坐标无效，请重新放置两个端点。')
    angle = math.degrees(math.atan2(v[1],v[0]))
    return (angle+90)%180-90


def cobb_angle(points):
    p = np.asarray(points,dtype=float)
    if p.shape != (4,2):
        raise ValueError('一次测量需要两条线、四个端点。')
    # Both endplate vectors use the same left-to-right endpoint convention.
    # Preserve their direction so rigid rotation does not change the angle,
    # including severe curves exceeding 90 degrees. The UI states this order.
    vectors=[]
    for a,b in (p[:2],p[2:]):
        v=b-a
        if np.linalg.norm(v)<1 or not np.isfinite(v).all():
            raise ValueError('测量线过短或坐标无效。')
        vectors.append(v/np.linalg.norm(v))
    v,w=vectors
    return float(math.degrees(math.atan2(abs(v[0]*w[1]-v[1]*w[0]),float(np.dot(v,w)))))


def landmark_quality(points, image_size):
    p=np.asarray(points,dtype=float)
    if p.shape!=(17,4,2) or not np.isfinite(p).all():
        return {i:['坐标缺失'] for i in range(17)}
    c=p.mean(1); spacing=float(np.median(np.diff(c[:,1])))
    warnings={}
    for i,q in enumerate(p):
        reasons=[]
        upper=q[1]-q[0];lower=q[3]-q[2]
        height=float(q[2:,1].mean()-q[:2,1].mean())
        if min(upper[0],lower[0])<=3:reasons.append('左右端点顺序异常')
        if height<=max(2,spacing*.2):reasons.append('上下终板重叠或交叉')
        if height>spacing*1.5:reasons.append('椎体高度异常')
        if i and c[i,1]-c[i-1,1]<spacing*.35:reasons.append('与上一椎体重叠')
        if (q[:,0]<0).any() or (q[:,0]>=image_size[0]).any() or (q[:,1]<0).any() or (q[:,1]>=image_size[1]).any():
            reasons.append('标记超出图像')
        try:
            if cobb_angle(q)>22:reasons.append('同一椎体上下缘倾角差较大')
        except ValueError:reasons.append('线段无效')
        if reasons:warnings[i]=reasons
    return warnings


def suggest_curves(points,image_size):
    """Propose consecutive tilt runs, using actual superior/inferior endplates.

    These are editable candidates, not anatomical diagnoses. Splitting at local
    tilt extrema prevents pairing arbitrary vertebrae across multiple curves.
    """
    p=np.asarray(points,dtype=float)
    warnings=landmark_quality(p,image_size)
    tilts=np.array([(orientation(q[:2])+orientation(q[2:]))/2 for q in p])
    smooth=np.convolve(np.pad(tilts,(1,1),mode='edge'),[.25,.5,.25],mode='valid')
    pivots=[0]; extreme=0;direction=0;threshold=3.
    for i in range(1,len(smooth)):
        change=smooth[i]-smooth[extreme]
        if direction==0:
            if abs(change)>=threshold:
                direction=1 if change>0 else -1
                extreme=i
        elif direction>0:
            if smooth[i]>=smooth[extreme]:extreme=i
            elif smooth[extreme]-smooth[i]>=threshold:
                pivots.append(extreme);direction=-1;extreme=i
        else:
            if smooth[i]<=smooth[extreme]:extreme=i
            elif smooth[i]-smooth[extreme]>=threshold:
                pivots.append(extreme);direction=1;extreme=i
    if extreme>pivots[-1]:pivots.append(extreme)
    if pivots[-1]!=16:pivots.append(16)
    curves=[]
    for start,end in zip(pivots,pivots[1:]):
        if end-start<2:continue
        pairs=[]
        for a in range(start,min(start+2,end)):
            for b in range(max(a+2,end-1),end+1):
                if a in warnings or b in warnings:continue
                lines=np.concatenate([p[a,:2],p[b,2:]])
                pairs.append((cobb_angle(lines),a,b,lines))
        if not pairs:continue
        angle,a,b,lines=max(pairs,key=lambda x:x[0])
        curves.append({'upper':a,'lower':b,'points':lines.tolist(),'angle':angle,
                       'reviewed':False,'kind':'auto','name':f'候选弯曲 {len(curves)+1}'})
    return curves,warnings


def font(size):
    for path in ['/System/Library/Fonts/PingFang.ttc',
                 '/System/Library/Fonts/STHeiti Medium.ttc',
                 '/System/Library/Fonts/Supplemental/Arial Unicode.ttf',
                 'C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/simhei.ttf']:
        try:return ImageFont.truetype(path,size)
        except OSError:pass
    return ImageFont.load_default()


def export_image(image,curves,path,landmarks=None):
    if not curves:raise ValueError('请先完成至少一组测量。')
    width,height=image.size
    panel=max(420,round(width*.44))
    out=Image.new('RGB',(width+panel,height),(15,23,42));out.paste(image,(0,0))
    d=ImageDraw.Draw(out)
    f=font(max(20,round(width*.026)));small=font(max(16,round(width*.018)))
    d.text((width+28,30),'Cobb 角测量',fill='white',font=f)
    d.text((width+28,85),'本地离线 · 测量辅助原型',fill='#94a3b8',font=small)
    major=max(curves,key=lambda c:cobb_angle(c['points']))
    colors=['#38bdf8','#fbbf24','#a78bfa','#34d399']
    for k,c in enumerate(curves):
        pts=np.array(c['points']);color=colors[k%len(colors)]
        angle=cobb_angle(pts)
        for a,b in [pts[:2],pts[2:]]:
            if b[0]<a[0]:a,b=b,a
            d.line([tuple(a),tuple(b)],fill=color,width=max(3,width//350))
            if abs(b[0]-a[0])>1:
                right=min(width+panel-35,width+panel*.80)
                y=b[1]+(right-b[0])*(b[1]-a[1])/(b[0]-a[0])
                d.line([tuple(b),(right,float(y))],fill=color,width=max(2,width//500))
            for x,y in [a,b]:d.ellipse((x-5,y-5,x+5,y+5),fill=color)
        y=155+k*150
        if y+145>height:break
        title=f"{c.get('name','测量')}  {angle:.1f}°"
        if c is major:title+='  最大候选'
        d.rounded_rectangle((width+20,y-10,width+panel-20,y+120),radius=12,fill='#172338')
        d.text((width+35,y+4),title,fill=color,font=f)
        label=(f"序号 {c['upper']+1:02d} 上缘 → {c['lower']+1:02d} 下缘"
               if c.get('upper') is not None else '四点手动测量')
        d.text((width+35,y+50),label,fill='#cbd5e1',font=small)
        state='使用者已复核测量线' if c.get('reviewed') else '待复核：选椎与终板位置'
        d.text((width+35,y+82),state,fill='#94a3b8',font=small)
    out.save(path)
