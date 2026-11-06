"""Native offline desktop application; all coordinates remain image-space."""
import copy
import hashlib
import json
import math
import queue
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk, ImageEnhance
from inference import load_image, suggest_region
from geometry import cobb_angle, suggest_curves, export_image

BG='#0b1220';PANEL='#111d30';FG='#e5edf8';MUTED='#96a8bf';BLUE='#38bdf8'
COLORS=['#38bdf8','#fbbf24','#a78bfa','#34d399']
FONT_UI='PingFang SC' if sys.platform=='darwin' else 'Microsoft YaHei UI'
FONT_NUMBER='Helvetica Neue' if sys.platform=='darwin' else 'Segoe UI'


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('朱智杰教练专属脊柱侧弯测量工具')
        self.geometry('1360x900');self.minsize(1100,720);self.configure(bg=BG)
        self.image=None;self.source=None;self.region=None;self.landmarks=[]
        self.curves=[];self.selected=-1;self.mode='edit';self.manual=[]
        self.scale=1;self.offset=[0.,0.];self.drag=None;self.history=[]
        self.result_meta={};self.messages=queue.Queue();self.predictor=None;self.busy=False
        self.show_marks=tk.BooleanVar(value=True);self.reviewed=tk.BooleanVar(value=False)
        self.status=tk.StringVar(value='导入一张全脊柱正位影像，开始本地测量。')
        self.detail=tk.StringVar(value='识别终板 · 画延长线 · 测量角度')
        self.angle_text=tk.StringVar(value='—°');self.contrast=tk.DoubleVar(value=1)
        self._ui();self.after(80,self.poll)
        self.bind('<Control-o>',lambda e:self.open_file())
        self.bind('<Control-z>',lambda e:self.undo())
        if sys.platform=='darwin':
            self.bind('<Command-o>',lambda e:self.open_file())
            self.bind('<Command-z>',lambda e:self.undo())
        self.bind('<Escape>',lambda e:self.set_mode('edit'))

    def _ui(self):
        style=ttk.Style();style.theme_use('clam')
        style.configure('TCombobox',fieldbackground='#223149',background='#223149',foreground=FG,
                        selectbackground='#223149',selectforeground=FG,padding=6)
        style.map('TCombobox',fieldbackground=[('readonly','#223149')],foreground=[('readonly',FG)])
        style.configure('Cobb.TButton',background='#213149',foreground='white',padding=8,font=(FONT_UI,11))
        style.configure('CobbPrimary.TButton',background='#0c88b4',foreground='white',padding=8,font=(FONT_UI,11))
        for name in ('Cobb.TButton','CobbPrimary.TButton'):
            style.map(name,background=[('active','#295271'),('disabled','#344253')],foreground=[('disabled','#a9b5c5')])
        header=tk.Frame(self,bg=BG,height=82);header.pack(fill='x',padx=24,pady=(18,10))
        tk.Label(header,text='朱智杰教练专属脊柱侧弯测量工具',font=(FONT_UI,22,'bold'),bg=BG,fg=FG).pack(side='left')
        body=tk.Frame(self,bg=BG);body.pack(fill='both',expand=True,padx=20,pady=(0,12))
        side_wrap=tk.Frame(body,bg=PANEL,width=306);side_wrap.pack(side='left',fill='y',padx=(0,14));side_wrap.pack_propagate(False)
        side_canvas=tk.Canvas(side_wrap,bg=PANEL,highlightthickness=0)
        side_scroll=ttk.Scrollbar(side_wrap,orient='vertical',command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scroll.set)
        side_scroll.pack(side='right',fill='y');side_canvas.pack(side='left',fill='both',expand=True)
        side=tk.Frame(side_canvas,bg=PANEL)
        side_window=side_canvas.create_window(0,0,window=side,anchor='nw')
        side.bind('<Configure>',lambda e:side_canvas.configure(scrollregion=side_canvas.bbox('all')))
        side_canvas.bind('<Configure>',lambda e:side_canvas.itemconfigure(side_window,width=e.width))
        self.bind_all('<MouseWheel>',lambda e:side_canvas.yview_scroll(-1 if e.delta>0 else 1,'units')
                      if str(e.widget).startswith(str(side_wrap)) else None,add='+')
        # Tk 9 sends high-resolution trackpad/Magic Mouse scrolling as a
        # separate event whose delta packs signed horizontal and vertical values.
        if self.tk.call('package','vcompare',self.tk.call('package','present','Tk'),'9.0') >= 0:
            side_scroll_command=self.register(lambda widget,delta: self.scroll_sidebar(side_canvas,side_wrap,widget,delta))
            self.tk.call('bind','all','<TouchpadScroll>',f'+{side_scroll_command} %W %D')
        def label(text,small=False):
            tk.Label(side,text=text,anchor='w',font=(FONT_UI,10 if small else 12,'normal' if small else 'bold'),bg=PANEL,fg=MUTED if small else FG).pack(fill='x',padx=18,pady=(14,6))
        def button(text,fn,primary=False):
            b=ttk.Button(side,text=text,command=fn,style='CobbPrimary.TButton' if primary else 'Cobb.TButton',cursor='hand2')
            b.pack(fill='x',padx=18,pady=4);return b
        label('01  导入影像')
        self.open_btn=button('打开图片 / DICOM / 标注',self.open_file,True)
        label('02  识别胸腰椎')
        button('框选胸腰椎范围',lambda:self.set_mode('roi'))
        self.auto_btn=button('本地自动识别与测角',self.run_auto,True)
        tk.Label(side,text='选区上端对准第一胸椎中心，\n下端对准第五腰椎中心；避开颈椎和骶骨。',justify='left',wraplength=270,
                 bg=PANEL,fg=MUTED,font=(FONT_UI,9)).pack(fill='x',padx=18,pady=(4,6))
        label('03  检查测量线')
        self.curve_list=tk.Listbox(side,height=4,bg='#0c1525',fg=FG,selectbackground='#19536b',
                                   selectforeground='white',borderwidth=0,highlightthickness=0,
                                   font=(FONT_UI,10),activestyle='none',exportselection=False)
        self.curve_list.pack(fill='x',padx=18,pady=4);self.curve_list.bind('<<ListboxSelect>>',self.select_curve)
        row=tk.Frame(side,bg=PANEL);row.pack(fill='x',padx=18,pady=5)
        self.upper=ttk.Combobox(row,state='readonly',width=10,values=[])
        self.lower=ttk.Combobox(row,state='readonly',width=10,values=[])
        self.upper.pack(side='left');tk.Label(row,text=' → ',bg=PANEL,fg=MUTED).pack(side='left');self.lower.pack(side='left')
        self.upper.bind('<<ComboboxSelected>>',self.change_pair);self.lower.bind('<<ComboboxSelected>>',self.change_pair)
        tk.Label(side,textvariable=self.angle_text,bg=PANEL,fg=BLUE,font=(FONT_NUMBER,38,'bold')).pack(anchor='w',padx=16,pady=(2,0))
        tk.Label(side,textvariable=self.detail,bg=PANEL,fg=MUTED,font=(FONT_UI,9),wraplength=266,justify='left').pack(fill='x',padx=18)
        tk.Checkbutton(side,text='已核对所选测量线',variable=self.reviewed,command=self.mark_reviewed,
                       bg=PANEL,fg=FG,selectcolor='#223149',activebackground=PANEL,activeforeground=FG,
                       font=(FONT_UI,10)).pack(anchor='w',padx=15,pady=5)
        row=tk.Frame(side,bg=PANEL);row.pack(fill='x',padx=18,pady=4)
        for text,fn in [('四点手动测量',lambda:self.set_mode('manual')),('删除所选',self.delete_curve)]:
            ttk.Button(row,text=text,command=fn,style='Cobb.TButton').pack(side='left',expand=True,fill='x',padx=(0,4))
        label('04  保存结果')
        button('导出标注图与数据',self.save_result,True)
        button('撤销上一步',self.undo)
        tk.Label(side,text='自动结果待复核。序号表示识别顺序，\n不等同于已确认的解剖编号。',justify='left',bg=PANEL,fg=MUTED,font=(FONT_UI,9)).pack(side='bottom',fill='x',padx=18,pady=14)
        right=tk.Frame(body,bg=BG);right.pack(side='left',fill='both',expand=True)
        bar=tk.Frame(right,bg=PANEL,height=42);bar.pack(fill='x')
        ttk.Button(bar,text='适应窗口',command=self.fit,style='Cobb.TButton').pack(side='left',padx=10,pady=7)
        ttk.Button(bar,text='＋',width=3,command=lambda:self.zoom_center(1.2),style='Cobb.TButton').pack(side='left',padx=2)
        ttk.Button(bar,text='－',width=3,command=lambda:self.zoom_center(1/1.2),style='Cobb.TButton').pack(side='left',padx=2)
        tk.Checkbutton(bar,text='显示全部关键点',variable=self.show_marks,command=self.redraw,bg=PANEL,fg=FG,selectcolor='#223149',activebackground=PANEL,activeforeground=FG,font=(FONT_UI,10)).pack(side='left',padx=8)
        tk.Label(bar,text='对比度',bg=PANEL,fg=MUTED,font=(FONT_UI,10)).pack(side='left',padx=(15,0))
        tk.Scale(bar,from_=.6,to=2.4,resolution=.1,orient='horizontal',variable=self.contrast,command=lambda v:self.redraw(),
                 showvalue=False,length=100,bg=PANEL,fg=FG,troughcolor='#23364d',highlightthickness=0).pack(side='left')
        self.canvas=tk.Canvas(right,bg='#030912',highlightthickness=0,cursor='crosshair');self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.redraw())
        self.canvas.bind('<ButtonPress-1>',self.press);self.canvas.bind('<B1-Motion>',self.motion);self.canvas.bind('<ButtonRelease-1>',self.release)
        self.canvas.bind('<ButtonPress-3>',self.pan_start);self.canvas.bind('<B3-Motion>',self.pan_move)
        self.canvas.bind('<MouseWheel>',self.zoom)
        if self.tk.call('package','vcompare',self.tk.call('package','present','Tk'),'9.0') >= 0:
            precise_command=self.register(self.zoom_touchpad)
            self.tk.call('bind',self.canvas._w,'<TouchpadScroll>',f'{precise_command} %D %x %y; break')
        tk.Label(right,text='鼠标滚轮或触控板双指上下滑动缩放 · 右键拖动画面 · 左键拖动端点',bg=BG,fg=MUTED,font=(FONT_UI,10)).pack(fill='x',pady=(8,0))
        tk.Label(self,textvariable=self.status,bg='#102235',fg=FG,font=(FONT_UI,10),anchor='w',padx=24,pady=10).pack(fill='x')

    def snapshot(self):
        self.history.append(copy.deepcopy((self.region,self.landmarks,self.curves,self.selected,self.result_meta)))
        self.history=self.history[-30:]

    def undo(self):
        if self.busy or not self.history:return
        self.region,self.landmarks,self.curves,self.selected,self.result_meta=self.history.pop()
        self.set_mode('edit');self.refresh();self.status.set('已撤销。')

    def open_file(self,path=None):
        if self.busy:return
        if not path:path=filedialog.askopenfilename(title='打开影像或标注',filetypes=[('影像与标注','*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.dcm *.dicom *.json'),('所有文件','*.*')])
        if not path:return
        try:
            project=None
            if Path(path).suffix.lower()=='.json':
                project=json.loads(Path(path).read_text(encoding='utf-8'))
                if project.get('format')!='offline-cobb-v1':raise ValueError('这不是本软件导出的标注数据。')
                source=Path(project['source'])
                if not source.is_file():
                    source=filedialog.askopenfilename(title='原影像已移动，请重新选择同一张影像')
                    if not source:return
                    source=Path(source)
                if hashlib.sha256(source.read_bytes()).hexdigest()!=project['source_sha256']:
                    raise ValueError('所选影像与标注数据不匹配。')
                path=str(source)
            im=load_image(path)
            self.source=str(Path(path).resolve());self.image=im;self.region=suggest_region(im)
            self.landmarks=[];self.curves=[];self.selected=-1;self.history=[];self.result_meta={}
            self.manual=[];self.mode='edit';self.contrast.set(1)
            if project:
                self.region=project['region'];self.landmarks=project['landmarks'];self.curves=project['curves']
                self.result_meta=project.get('meta',{});self.selected=0 if self.curves else -1
            self.refresh();self.after(50,self.fit);self.after(800,self.fit)
            self.title('朱智杰教练专属脊柱侧弯测量工具')
            self.status.set('已导入。青色框为建议范围，请检查后点击“本地自动识别与测角”。')
        except Exception as e:messagebox.showerror('无法打开',str(e))

    def set_mode(self,mode):
        if self.busy:return
        self.mode=mode;self.manual=[];self.drag=None
        self.status.set({'roi':'拖出一个矩形：从第一胸椎中心至第五腰椎中心，横向包含椎体。',
                         'manual':'依次点击：上端椎上终板左、右端点，再点下端椎下终板左、右端点。',
                         'edit':'拖动所选测量线的四个端点，角度会实时更新。'}[mode])
        self.redraw()

    def run_auto(self):
        if self.image is None or self.busy:return
        self.snapshot();self.busy=True;self.auto_btn.configure(state='disabled');self.open_btn.configure(state='disabled')
        self.mode='edit';self.status.set('正在本地识别；首次加载模型需要数秒……')
        image=self.image.copy();region=list(self.region)
        def work():
            try:
                if self.predictor is None:
                    from inference import Predictor
                    self.predictor=Predictor()
                result=self.predictor.predict(image,region)
                curves,warnings=suggest_curves(result['points'],image.size)
                self.messages.put(('result',(result,curves,warnings)))
            except Exception as e:
                import traceback
                self.messages.put(('error',str(e)+'\n'+traceback.format_exc()[-1600:]))
        threading.Thread(target=work,daemon=True).start()

    def poll(self):
        try:
            kind,data=self.messages.get_nowait();self.busy=False
            self.auto_btn.configure(state='normal');self.open_btn.configure(state='normal')
            if kind=='error':
                self.status.set('本地识别未完成，可调整选区重试或使用四点测量。');messagebox.showerror('识别未完成',data)
            else:
                result,curves,warnings=data;self.landmarks=result['points'];self.curves=curves
                self.result_meta=result;self.result_meta['quality_warnings']=warnings
                self.selected=max(range(len(curves)),key=lambda i:curves[i]['angle']) if curves else -1
                self.refresh()
                self.status.set(f"识别完成，用时 {result['seconds']:.2f} 秒。{len(curves)} 组候选；{len(warnings)} 个椎体标记需重点检查。所有候选均待复核。")
        except queue.Empty:pass
        self.after(80,self.poll)

    def refresh(self):
        self.curve_list.delete(0,'end')
        major=max(range(len(self.curves)),key=lambda i:cobb_angle(self.curves[i]['points'])) if self.curves else -1
        for i,c in enumerate(self.curves):
            c['angle']=cobb_angle(c['points'])
            self.curve_list.insert('end',f"{i+1}. {c['angle']:.1f}° {'最大 · ' if i==major else ''}{'已复核' if c.get('reviewed') else '待复核'}")
        if 0<=self.selected<len(self.curves):
            self.curve_list.selection_set(self.selected);self.update_detail()
        else:self.angle_text.set('—°');self.detail.set('自动识别或四点手动测量后显示结果');self.reviewed.set(False)
        values=[f'序号 {i+1:02d}' for i in range(len(self.landmarks))]
        self.upper.configure(values=values);self.lower.configure(values=values)
        if 0<=self.selected<len(self.curves):
            c=self.curves[self.selected]
            self.upper.set(values[c['upper']] if c.get('upper') is not None and values else '')
            self.lower.set(values[c['lower']] if c.get('lower') is not None and values else '')
        else:self.upper.set('');self.lower.set('')
        self.redraw()

    def update_detail(self):
        if not (0<=self.selected<len(self.curves)):return
        c=self.curves[self.selected];angle=cobb_angle(c['points']);c['angle']=angle
        self.angle_text.set(f'{angle:.1f}°');self.reviewed.set(c.get('reviewed',False))
        label=(f"序号 {c['upper']+1:02d} 上缘 → {c['lower']+1:02d} 下缘" if c.get('upper') is not None else '手动四点测量')
        flags=self.result_meta.get('quality_warnings',{})
        flagged=[]
        for index in [c.get('upper'),c.get('lower')]:
            reasons=flags.get(index,flags.get(str(index),[]))
            if reasons:flagged+=reasons
        self.detail.set(label+'\n'+('；'.join(dict.fromkeys(flagged)) if flagged else ('使用者已复核' if c.get('reviewed') else '请检查选椎与终板位置')))

    def select_curve(self,event=None):
        selected=self.curve_list.curselection()
        if selected:self.selected=selected[0];self.refresh()

    def mark_reviewed(self):
        if 0<=self.selected<len(self.curves):
            self.snapshot();self.curves[self.selected]['reviewed']=self.reviewed.get();self.refresh()

    def change_pair(self,event=None):
        if self.busy or not self.landmarks or not (0<=self.selected<len(self.curves)):return
        a,b=self.upper.current(),self.lower.current()
        if a<0 or b<0:return
        if a>=b:self.status.set('上端椎序号应小于下端椎序号。');self.refresh();return
        self.snapshot();c=self.curves[self.selected];c.update(upper=a,lower=b,points=copy.deepcopy(self.landmarks[a][:2]+self.landmarks[b][2:]),reviewed=False)
        self.refresh()

    def delete_curve(self):
        if self.busy or self.selected<0:return
        self.snapshot();del self.curves[self.selected];self.selected=min(self.selected,len(self.curves)-1);self.refresh()

    def to_screen(self,p):return (p[0]*self.scale+self.offset[0],p[1]*self.scale+self.offset[1])
    def to_image(self,p):return [(p[0]-self.offset[0])/self.scale,(p[1]-self.offset[1])/self.scale]

    def fit(self):
        if self.image is None:return
        w,h=self.canvas.winfo_width(),self.canvas.winfo_height()
        self.scale=min((w-180)/self.image.width,(h-35)/self.image.height)
        self.scale=max(.03,self.scale);self.offset=[max(12,(w-self.image.width*self.scale)/2-40),max(12,(h-self.image.height*self.scale)/2)]
        self.redraw()

    def redraw(self):
        self.canvas.delete('all')
        if self.image is None:
            w,h=self.canvas.winfo_width(),self.canvas.winfo_height()
            self.canvas.create_text(w/2,h/2-35,text='导入影像，查看脊柱弯曲角度',fill=FG,font=(FONT_UI,22,'bold'))
            self.canvas.create_text(w/2,h/2+14,text='JPG / PNG / DICOM    ·    全程本地处理',fill=MUTED,font=(FONT_UI,12));return
        cw,ch=self.canvas.winfo_width(),self.canvas.winfo_height()
        # Render only the visible source rectangle, keeping zoom memory bounded.
        x0=max(0,-self.offset[0]/self.scale);y0=max(0,-self.offset[1]/self.scale)
        x1=min(self.image.width,(cw-self.offset[0])/self.scale);y1=min(self.image.height,(ch-self.offset[1])/self.scale)
        if x1>x0 and y1>y0:
            crop=self.image.crop((int(x0),int(y0),math.ceil(x1),math.ceil(y1)))
            crop=ImageEnhance.Contrast(crop).enhance(self.contrast.get())
            size=(max(1,round(crop.width*self.scale)),max(1,round(crop.height*self.scale)))
            self.tkimage=ImageTk.PhotoImage(crop.resize(size,Image.Resampling.BILINEAR))
            self.canvas.create_image(*self.to_screen((int(x0),int(y0))),image=self.tkimage,anchor='nw')
        if self.region:
            self.canvas.create_rectangle(*self.to_screen(self.region[:2]),*self.to_screen(self.region[2:]),outline='#1ba6b4',dash=(6,4),width=1)
        if self.show_marks.get():
            flags=self.result_meta.get('quality_warnings',{})
            for k,q in enumerate(self.landmarks):
                col='#fb923c' if k in flags or str(k) in flags else '#647f91'
                for a,b in [q[:2],q[2:]]:
                    self.canvas.create_line(*self.to_screen(a),*self.to_screen(b),fill=col,width=1)
                x,y=self.to_screen(q[0]);self.canvas.create_text(x-12,y,text=f'{k+1:02d}',fill=col,anchor='e',font=(FONT_NUMBER,8))
        for k,c in enumerate(self.curves):
            col=COLORS[k%len(COLORS)];active=k==self.selected;p=c['points']
            for a,b in [p[:2],p[2:]]:
                sa,sb=self.to_screen(a),self.to_screen(b)
                self.canvas.create_line(*sa,*sb,fill=col,width=3 if active else 1)
                if b[0]<a[0]:a,b=b,a;sa,sb=sb,sa
                if abs(b[0]-a[0])>1:
                    right=min(cw-20,max(sb[0]+100,self.to_screen((self.image.width,0))[0]+110))
                    y=sb[1]+(right-sb[0])*(sb[1]-sa[1])/(sb[0]-sa[0])
                    self.canvas.create_line(*sb,right,y,fill=col,width=2 if active else 1,dash=() if active else (4,4))
            if active:
                for point in p:
                    x,y=self.to_screen(point);self.canvas.create_oval(x-5,y-5,x+5,y+5,fill=col,outline='white',width=1)
                x=self.to_screen((self.image.width,0))[0]+15;y=(self.to_screen(p[1])[1]+self.to_screen(p[3])[1])/2
                x=min(cw-75,x);y=min(ch-30,max(25,y))
                self.canvas.create_rectangle(x-7,y-22,x+85,y+33,fill=PANEL,outline=col)
                self.canvas.create_text(x,y-4,text=f"{cobb_angle(p):.1f}°",fill=col,anchor='w',font=(FONT_NUMBER,20,'bold'))
                self.canvas.create_text(x,y+19,text='已复核' if c.get('reviewed') else '待复核',fill=MUTED,anchor='w',font=(FONT_UI,9))
        for k,p in enumerate(self.manual):
            x,y=self.to_screen(p);self.canvas.create_oval(x-5,y-5,x+5,y+5,fill=BLUE)
            self.canvas.create_text(x+12,y,text=str(k+1),fill='white')
        if self.drag and self.drag[0]=='roi':
            self.canvas.create_rectangle(*self.to_screen(self.drag[1]),*self.to_screen(self.drag[2]),outline=BLUE,width=2)

    def press(self,event):
        if self.image is None or self.busy:return
        p=self.to_image((event.x,event.y))
        if not (0<=p[0]<self.image.width and 0<=p[1]<self.image.height):return
        if self.mode=='roi':self.drag=['roi',p,p]
        elif self.mode=='manual':
            self.manual.append(p)
            if len(self.manual)==4:
                try:cobb_angle(self.manual)
                except ValueError as e:self.manual=[];self.status.set(str(e));self.redraw();return
                self.snapshot();self.curves.append({'upper':None,'lower':None,'points':copy.deepcopy(self.manual),
                    'name':f'手动测量 {len(self.curves)+1}','kind':'manual','reviewed':False})
                self.selected=len(self.curves)-1;self.manual=[];self.mode='edit';self.refresh()
                self.status.set('已添加测量。可拖动四个端点微调。')
            else:self.status.set(f'已放置 {len(self.manual)}/4 个端点。')
        elif 0<=self.selected<len(self.curves):
            for k,q in enumerate(self.curves[self.selected]['points']):
                x,y=self.to_screen(q)
                if (x-event.x)**2+(y-event.y)**2<144:
                    self.snapshot();self.drag=['point',k];break
        self.redraw()

    def motion(self,event):
        if not self.drag or self.busy:return
        p=self.to_image((event.x,event.y));p=[min(self.image.width-1,max(0,p[0])),min(self.image.height-1,max(0,p[1]))]
        if self.drag[0]=='roi':self.drag[2]=p
        elif self.drag[0]=='point':
            c=self.curves[self.selected];trial=copy.deepcopy(c['points']);trial[self.drag[1]]=p
            try:cobb_angle(trial)
            except ValueError:return
            c['points']=trial;c['reviewed']=False;self.update_detail()
        self.redraw()

    def release(self,event):
        if not self.drag:return
        if self.drag[0]=='roi':
            a,b=self.drag[1:];r=[min(a[0],b[0]),min(a[1],b[1]),max(a[0],b[0]),max(a[1],b[1])]
            if r[2]-r[0]>20 and r[3]-r[1]>100:
                self.snapshot();self.region=r;self.landmarks=[];self.curves=[];self.selected=-1;self.result_meta={}
                self.status.set('选区已更新，点击“本地自动识别与测角”。')
            else:self.status.set('选区过小，请重新框选完整胸腰椎。')
            self.mode='edit'
        self.drag=None;self.refresh()

    def pan_start(self,event):self.pan=(event.x,event.y,*self.offset)
    def pan_move(self,event):
        if hasattr(self,'pan'):
            x,y,ox,oy=self.pan;self.offset=[ox+event.x-x,oy+event.y-y];self.redraw()
    @staticmethod
    def precise_vertical(delta):
        value=int(delta)&0xffff
        return value-0x10000 if value>=0x8000 else value

    def scroll_sidebar(self,canvas,wrap,widget,delta):
        dy=self.precise_vertical(delta)
        if str(widget).startswith(str(wrap)) and dy:
            canvas.yview_scroll(-1 if dy>0 else 1,'units')

    def zoom_at(self,x,y,factor):
        if self.image is None:return
        point=self.to_image((x,y));self.scale=min(8,max(.03,self.scale*factor))
        self.offset=[x-point[0]*self.scale,y-point[1]*self.scale];self.redraw()

    def zoom_center(self,factor):
        self.zoom_at(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2,factor)

    def zoom(self,event):
        if event.delta:self.zoom_at(event.x,event.y,1.15 if event.delta>0 else 1/1.15)
        return 'break'

    def zoom_touchpad(self,delta,x,y):
        dy=self.precise_vertical(delta)
        if dy:self.zoom_at(int(x),int(y),math.exp(max(-.18,min(.18,dy*.012))))

    def project(self):
        return {'format':'offline-cobb-v1','source':self.source,
                'source_sha256':hashlib.sha256(Path(self.source).read_bytes()).hexdigest(),
                'image_size':list(self.image.size),'region':self.region,'landmarks':self.landmarks,
                'curves':self.curves,'meta':self.result_meta,
                'measurement':'上端椎上终板与下端椎下终板夹角；序号不是解剖编号',
                'review_note':'自动结果为待复核候选；复核标记由使用者设置。'}

    def save_result(self):
        if self.image is None or not self.curves:return
        path=filedialog.asksaveasfilename(title='保存标注图（同时保存同名 JSON 数据）',defaultextension='.png',
                initialfile=Path(self.source).stem+'_测量.png',filetypes=[('PNG 图片','*.png')])
        if not path:return
        try:
            export_image(self.image,self.curves,path)
            Path(path).with_suffix('.json').write_text(json.dumps(self.project(),ensure_ascii=False,indent=2),encoding='utf-8')
            self.status.set(f'已保存标注图与 JSON：{path}')
        except Exception as e:messagebox.showerror('保存失败',str(e))


if __name__=='__main__':
    if '--self-test' in sys.argv:
        # Packaged executable verification with the same local inference path.
        from self_test import run
        target=sys.argv[sys.argv.index('--self-test')+1]
        run(Path(target));sys.exit(0)
    app=App()
    if len(sys.argv)>1 and Path(sys.argv[1]).is_file():app.after(120,lambda:app.open_file(sys.argv[1]))
    app.mainloop()
