from __future__ import annotations
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import queue, os, sys, csv, json, threading, subprocess, time, hashlib, math
from PIL import Image, ImageTk, ImageDraw
import engine as E
import immich_ui, tray, updater
from collections import OrderedDict
from PIL import ImageFilter
from concurrent.futures import CancelledError

from theme import BG, PANEL, FIELD, FG, MUTED, ACC, BLUE
VERSION='3.5.1'
ASSETS=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))

def star_points(x,y,r):
    return [(x+math.cos(-math.pi/2+i*math.pi/5)*r*(1 if i%2==0 else .44),y+math.sin(-math.pi/2+i*math.pi/5)*r*(1 if i%2==0 else .44)) for i in range(10)]

class Studio(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('PhotoSync Studio'); self.geometry('1460x870'); self.minsize(820,600); self.configure(bg=BG)
        self.store=E.Store(); self.edited_marks=set(); self.rows=[]; self.byid={}; self.visible=[]; self.checked=set(); self.page=0; self.page_size=100; self.current=None; self.busy=False; self.generation=0; self.preview_token=0; self.preview_pending=None; self.spinner_phase=0; self.thumbs={}; self.thumb_base={}; self.messages=queue.Queue(); self.pool=ThreadPoolExecutor(max_workers=3); self.preview_pool=ThreadPoolExecutor(max_workers=1); self.cancel_event=threading.Event(); self.sort='Filename'; self.reverse=False; self.loaded=None; self.scan_info=None; self.scan_valid=False; self.search_job=None; self.tonal=None; self.hist_mode=tk.StringVar(value='RGB'); self.grid_on=tk.BooleanVar(value=False); self.clip_on=tk.BooleanVar(value=False); self.page_size_var=tk.StringVar(value='100')
        self.settings=self.store.base/'settings.json'; settings={}
        try: settings=json.loads(self.settings.read_text())
        except Exception: pass
        self.j=tk.StringVar(value=settings.get('source1',settings.get('jpeg',''))); self.r=tk.StringVar(value=settings.get('source2',settings.get('raw',''))); self.rec=tk.BooleanVar(value=settings.get('recursive',True)); self.filter=tk.StringVar(value='All photos'); self.search=tk.StringVar(); self.threshold=tk.IntVar(value=8); self.status=tk.StringVar(value='Choose one or two source folders to begin. Both formats are detected automatically.'); self.count=tk.StringVar(); self.details=tk.StringVar(); self.page_text=tk.StringVar(); self.select_text=tk.StringVar(value='☐'); self.current_text=tk.StringVar(value='No photo selected'); self.rating_text=tk.StringVar(); self.sortvar=tk.StringVar(value='Filename')
        self.auto_scan=tk.BooleanVar(value=settings.get('auto_scan',True)); self.smart_match=tk.BooleanVar(value=settings.get('smart_match',True)); self.view_mode=tk.StringVar(value=settings.get('view_mode','List')); self.rating_filters={i:tk.BooleanVar(value=True) for i in range(6)}; self.cache=OrderedDict(); self.cache_lock=threading.Lock(); self.pending_thumbs=[]; self.auto_job=None; self.watch_inflight=False; self.duplicate_groups=[]; self.duplicate_paths=set(); self.conflict_ids=set(); self.preview_cache=OrderedDict(); self.active_scan=None; self.last_watch_error=None; self.auto_pending=False; self.last_auto_failure=None; self.duplicate_errors=[]
        self.group_mode=tk.StringVar(value=settings.get('group_mode','None')); self.date_start=""; self.date_end=""; self.preview_format="JPEG"; self.pin_hist=tk.BooleanVar(value=False); self.hist_log=tk.BooleanVar(value=False); self.multi=set(); self.anchor=None; self.visible_index={}; self.drawn=set(); self.list_drawn=set(); self.thumbnail_jobs={}; self.thumb_disk=self.store.base/"thumbnails-v1"; self.thumb_disk.mkdir(exist_ok=True); self.prefetched=set(); self.failed_thumbs=set(); self.prefetch_cursor=0; self.viewport_job=None; self.group_headers={}; self.style(); self.build(); self.build_menu(); self.refresh(); self.after(50,self.poll); self.after(90,self.viewport_tick); self.protocol('WM_DELETE_WINDOW',self.request_close)
        self.bind('<Left>',lambda e:self.key_nav(e,-1)); self.bind('<Right>',lambda e:self.key_nav(e,1)); self.bind('<space>',lambda e:self.key_toggle(e)); self.bind('<Return>',lambda e:self.key_full(e)); self.bind('<Delete>',lambda e:self.key_delete(e)); self.bind('<Control-z>',lambda e:self.undo()); self.bind('<Control-a>',lambda e:self.key_all(e)); self.bind('<F5>',lambda e:self.scan());
        for n in range(6): self.bind(str(n),lambda e,n=n:self.key_rating(e,n))
        self.search.trace_add('write',lambda *_:self.queue_search()); self.filter.trace_add('write',lambda *_:self.refresh(reset=True)); self.sortvar.trace_add('write',lambda *_:self.refresh(reset=True))
        self.bind('<Control-f>',lambda e:self.focus_search()); self.bind('<Control-k>',lambda e:self.command_palette()); self.bind('<F1>',lambda e:self.help()); self.bind('<Control-Shift-d>',lambda e:self.scan_report()); self.bind('<Control-Shift-h>',lambda e:self.histogram_window()); self.bind('<Home>',lambda e:self.key_jump(e,False)); self.bind('<End>',lambda e:self.key_jump(e,True)); self.bind('<Prior>',lambda e:self.key_page(e,-1)); self.bind('<Next>',lambda e:self.key_page(e,1)); self.bind('<Control-Shift-a>',lambda e:self.clear_checks())
        for key,fn in [('p',lambda:self.flag('Pick')),('x',lambda:self.flag('Reject')),('f',self.favorite),('g',self.toggle_grid),('h',self.histogram_window),('j',self.toggle_clip)]: self.bind(key,lambda e,fn=fn:self.key_action(e,fn))
        self.rec.trace_add('write',lambda *_:self.folder_changed()); self.j.trace_add('write',lambda *_:self.folder_changed()); self.r.trace_add('write',lambda *_:self.folder_changed()); self.after(500,self.auto_initial); self.after(20000,self.watch_tick); threading.Thread(target=self.trim_disk_cache,daemon=True).start()
    def style(self):
        s=ttk.Style(self); s.theme_use('clam'); self.option_add('*Font',('Segoe UI',10)); s.configure('.',background=BG,foreground=FG,fieldbackground=FIELD,bordercolor=PANEL,lightcolor=PANEL,darkcolor=PANEL,focuscolor=ACC); s.configure('TFrame',background=BG); s.configure('Panel.TFrame',background=PANEL); s.configure('TLabel',background=BG,foreground=FG); s.configure('Muted.TLabel',foreground=MUTED); s.configure('Panel.TLabel',background=PANEL,foreground=FG); s.configure('Title.TLabel',font=('Segoe UI',22,'bold'),foreground=FG); s.configure('Heading.TLabel',font=('Segoe UI',12,'bold'),foreground=ACC); s.configure('TButton',background=FIELD,foreground=FG,padding=(10,7),borderwidth=0); s.map('TButton',background=[('active',BLUE),('disabled',PANEL)],foreground=[('disabled',MUTED)]); s.configure('Accent.TButton',background='#287c75',foreground='white',font=('Segoe UI',10,'bold')); s.configure('Danger.TButton',background='#703d4b'); s.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=FG,rowheight=65,borderwidth=0,font=('Segoe UI',10)); s.configure('Treeview.Heading',background=FIELD,foreground=FG,font=('Segoe UI',9,'bold'),padding=8); s.map('Treeview',background=[('selected',BLUE)],foreground=[('selected','white')]); s.map('Treeview.Heading',background=[('active',BLUE)]); s.configure('TEntry',padding=5,insertcolor=FG); s.configure('TCombobox',padding=5); s.map('TCombobox',fieldbackground=[('readonly',FIELD)],foreground=[('readonly',FG)]); s.configure('Horizontal.TProgressbar',background=ACC,troughcolor=PANEL); s.configure('TCheckbutton',background=BG,foreground=FG,indicatorbackground=FIELD,indicatorforeground=FG,focuscolor=BG); s.map('TCheckbutton',background=[('active',BG)],foreground=[('active',ACC)],indicatorbackground=[('active',BLUE),('pressed',BLUE)])
        self.rounded_assets=[]
        s.configure('Vertical.TScrollbar',width=9,arrowsize=0,background='#536174',troughcolor=BG,borderwidth=0,relief='flat'); s.configure('Horizontal.TScrollbar',width=9,arrowsize=0,background='#536174',troughcolor=BG,borderwidth=0,relief='flat')
        for orient in ('Vertical','Horizontal'):
            style=orient+'.TScrollbar'; images=[]
            for color in ('#526071','#75869a'):
                im=Image.new('RGBA',(12,12)); ImageDraw.Draw(im).rounded_rectangle((2,1,9,10) if orient=='Vertical' else (1,2,10,9),radius=4,fill=color); images.append(ImageTk.PhotoImage(im))
            self.rounded_assets.extend(images); elem='PhotoSync.'+orient+'.thumb'; s.element_create(elem,'image',images[0],('active',images[1]),border=5,sticky='nsew'); s.layout(style,[(orient+'.Scrollbar.trough',{'sticky':'ns' if orient=='Vertical' else 'ew','children':[(elem,{'expand':1,'sticky':'ns' if orient=='Vertical' else 'ew'})]})])
        for surface,background in (('',BG),('Panel.',PANEL)):
            for name,base,active in [('TButton',FIELD,BLUE),('Accent.TButton','#287c75','#33988c'),('Danger.TButton','#733e4c','#974759'),('Permanent.TButton','#b42336','#d53b4d')]:
                style=surface+name; imgs=[]
                for color in (base,active,'#303946'):
                    # Opaque corners match the actual parent surface. Tk/Windows
                    # can otherwise composite transparent edges onto the theme BG.
                    im=Image.new('RGB',(28,28),background); d=ImageDraw.Draw(im); d.rounded_rectangle((0,0,27,27),radius=8,fill=color); imgs.append(ImageTk.PhotoImage(im))
                self.rounded_assets.extend(imgs); elem='PhotoSync.'+style
                s.element_create(elem,'image',imgs[0],('disabled',imgs[2]),('active',imgs[1]),border=10,sticky='nsew')
                s.layout(style,[(elem,{'sticky':'nsew','children':[('Button.padding',{'sticky':'nsew','children':[('Button.label',{'sticky':'nsew'})]})]})]); s.configure(style,padding=(8,5),foreground=FG,background=background,width=0); s.map(style,background=[('active',background),('disabled',background)],foreground=[('disabled',MUTED)])
    def button(self,p,t,fn,style=None,**pack):
        name=style or 'TButton'; name=('Panel.'+name) if isinstance(p,ttk.Frame) and p.cget('style')=='Panel.TFrame' else name; b=ttk.Button(p,text=t,command=fn,style=name,width=0); b.pack(**({'side':'left','padx':3} | pack)); return b
    def build(self):
        top=ttk.Frame(self,padding=(18,8)); top.pack(fill='x')
        try:
            logo=Image.open(ASSETS/'photosync.png'); self.app_icon=ImageTk.PhotoImage(logo.resize((64,64))); self.iconphoto(True,self.app_icon); self.logo=ImageTk.PhotoImage(logo.resize((44,44))); ttk.Label(top,image=self.logo).pack(side='left',padx=(0,9))
        except OSError: pass
        ttk.Label(top,text='PhotoSync Studio',style='Title.TLabel').pack(side='left'); ttk.Label(top,text='   ',style='Muted.TLabel').pack(side='left',pady=(9,0)); nav=top
        setup=ttk.Frame(self,padding=(18,0,18,8)); setup.pack(fill='x'); setup.columnconfigure(1,weight=1); setup.columnconfigure(4,weight=1)
        for i,(label,var) in enumerate([('Source 1',self.j),('Source 2 (optional)',self.r)]):
            c=i*3; ttk.Label(setup,text=label).grid(row=0,column=c,sticky='w',padx=(0,8)); ttk.Entry(setup,textvariable=var).grid(row=0,column=c+1,sticky='ew',padx=3); ttk.Button(setup,text='Browse…',command=lambda v=var:self.browse(v)).grid(row=0,column=c+2,padx=(3,12))
        ttk.Checkbutton(setup,text='Include subfolders',variable=self.rec).grid(row=1,column=0,columnspan=2,sticky='w',pady=6); ttk.Label(setup,text='Auto-detect JPEG + RAW in all sources',style='Muted.TLabel').grid(row=1,column=2,columnspan=2,sticky='w',padx=6); ttk.Button(setup,text='Compare folders',style='Accent.TButton',command=self.scan).grid(row=1,column=4,columnspan=2,sticky='e',pady=5)
        before=set(self.pack_slaves())-{setup}
        self.count_label=ttk.Label(self,textvariable=self.count,style='Heading.TLabel',padding=(18,4)); self.count_label.pack(fill='x')
        toolbar=ttk.Frame(self,padding=(15,4)); toolbar.pack(fill='x')
        self.filter_box=ttk.Combobox(toolbar,textvariable=self.filter,state='readonly',width=17,values=['All photos','Paired','JPEG only','RAW only','Outliers','Ambiguous','Similar groups','Recommended','Favorites','Rating','Rejected','Checked','Duplicate JPEG','Duplicate RAW','Unmatched JPEG','Unmatched RAW']); self.filter_box.pack(side='left',padx=3); self.filter_box.bind('<<ComboboxSelected>>',lambda e:self.rating_dialog() if self.filter.get()=='Rating' else None)
        ttk.Label(toolbar,text='Search',style='Muted.TLabel').pack(side='left',padx=(8,2)); self.search_entry=ttk.Entry(toolbar,textvariable=self.search,width=24); self.search_entry.pack(side='left',fill='x',expand=True,padx=3); self.button(toolbar,'Clear',lambda:self.search.set(''))
        ttk.Combobox(toolbar,textvariable=self.sortvar,state='readonly',width=12,values=['Filename','Status','Rating','Quality','Group','Capture time','Size']).pack(side='left',padx=3); self.button(toolbar,'Sort ↕',self.flip)
        # File actions above the expanding pane so they cannot be pushed off-screen.
        actionbar=ttk.Frame(self,padding=(15,4,15,6)); actionbar.pack(fill='x'); self.actionbar=actionbar; self.delete_button=self.button(actionbar,'Delete selected…',self.delete_dialog,'Danger.TButton'); self.button(actionbar,'🗑 Quarantine',self.quarantine_window); self.button(actionbar,'Rename',lambda:self.file_action('rename')); self.button(actionbar,'Move',lambda:self.file_action('move')); self.button(actionbar,'Copy / Lightroom',self.export_dialog); self.button(actionbar,'Upload to Immich',lambda:self.immich.upload_selected(),'Accent.TButton'); self.button(actionbar,'Undo',self.undo); self.button(actionbar,'Select outliers',self.select_outliers); self.button(actionbar,'Clear checks',self.clear_checks); self.action_widgets=actionbar.winfo_children(); self.action_cols=None; self.bind('<Configure>',self.responsive,add='+')
        footer=ttk.Frame(self,padding=(18,4,18,8)); footer.pack(side='bottom',fill='x'); ttk.Label(footer,textvariable=self.status,style='Muted.TLabel').pack(side='left',fill='x',expand=True); self.progress=ttk.Progressbar(footer,length=150,mode='determinate'); self.progress.pack(side='right'); self.cancel_button=ttk.Button(footer,text='Cancel analysis',command=self.cancel_analysis); self.progress.pack_forget()
        pane=ttk.Panedwindow(self,orient='horizontal'); pane.pack(fill='both',expand=True,padx=18,pady=(3,8)); left=ttk.Frame(pane); right=ttk.Frame(pane,style='Panel.TFrame',padding=12); pane.add(left,weight=3); pane.add(right,weight=2); self.pane=pane; self.right=right
        hdr=ttk.Frame(left); hdr.pack(fill='x'); self.master_check=tk.Canvas(hdr,width=29,height=29,bg=BG,highlightthickness=0,cursor='hand2'); self.master_check.pack(side='left',padx=2); self.master_check.bind('<Button-1>',lambda e:self.toggle_all()); self.button(hdr,'‹',lambda:self.nav(-1)); self.button(hdr,'›',lambda:self.nav(1)); ttk.Label(hdr,textvariable=self.page_text,style='Muted.TLabel').pack(side='left',padx=3); self.busy_wheel=tk.Canvas(hdr,width=22,height=22,bg=BG,highlightthickness=0); self.busy_wheel.pack(side='left',padx=(2,4)); self.view_switch=ttk.Combobox(hdr,textvariable=self.view_mode,state='readonly',width=6,values=['List','Tiles']); self.view_switch.pack(side='right',padx=3); self.view_switch.bind('<<ComboboxSelected>>',lambda e:self.switch_view())
        organize=ttk.Frame(left); organize.pack(fill='x',pady=(3,4)); ttk.Label(organize,text='Group by',style='Muted.TLabel').pack(side='left',padx=3); grouping=ttk.Combobox(organize,textvariable=self.group_mode,state='readonly',width=10,values=['None','Date','Month','Rating','Size','Status','Similarity']); grouping.pack(side='left'); grouping.bind('<<ComboboxSelected>>',lambda e:self.refresh(reset=True)); self.date_button=self.button(organize,'Date range…',self.date_dialog); self.button(organize,'Clear dates',self.clear_dates)
        self.table=table=ttk.Frame(left); table.pack(fill='both',expand=True); cols=('name','status','rating','score','group','date','size'); self.tree=ttk.Treeview(table,columns=cols,show='tree headings',selectmode='extended'); self.tree.heading('#0',text='Preview'); self.tree.column('#0',width=155,minwidth=150,stretch=False)
        for c,t,w in [('name','File name',205),('status','Match',93),('rating','Stars',77),('score','Quality',60),('group','Group',62),('date','Capture date',120),('size','Size',85)]: self.tree.heading(c,text=t,command=lambda c=c:self.head_sort(c)); self.tree.column(c,width=w,minwidth=50,stretch=c=='name')
        sb=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview); self.tree.configure(yscrollcommand=sb.set); sx=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview); self.tree.configure(xscrollcommand=sx.set); sx.pack(side='bottom',fill='x'); self.tree.pack(side='left',fill='both',expand=True); sb.pack(side='right',fill='y'); self.tree.bind('<Button-1>',self.click_tree); self.tree.bind('<<TreeviewSelect>>',self.on_select); self.tree.bind('<Double-1>',self.tree_double); self.tree.bind('<Button-3>',self.tree_context); self.empty_list=ttk.Label(table,text='No results found',style='Muted.TLabel',anchor='center'); self.tree.tag_configure('section',background='#344354',foreground=ACC,font=('Segoe UI',11,'bold')); self.tree.tag_configure('Paired',foreground='#a8e9d7'); self.tree.tag_configure('JPEG only',foreground='#ffd38b'); self.tree.tag_configure('RAW only',foreground='#ffd38b'); self.tree.tag_configure('Ambiguous',foreground='#ff9da9')
        self.tile_frame=ttk.Frame(left); self.tile_canvas=tk.Canvas(self.tile_frame,bg=BG,highlightthickness=0); tile_scroll=ttk.Scrollbar(self.tile_frame,orient='vertical',command=self.tile_canvas.yview); self.tile_canvas.configure(yscrollcommand=tile_scroll.set); tile_scroll.pack(side='right',fill='y'); self.tile_canvas.pack(fill='both',expand=True); self.tile_canvas.bind('<Configure>',lambda e:self.schedule_tiles()); self.tile_canvas.bind('<Button-1>',self.gallery_click); self.tile_canvas.bind('<Double-1>',self.gallery_double); self.tile_canvas.bind('<Button-3>',self.gallery_context); self.tile_canvas.bind('<MouseWheel>',lambda e:self.tile_canvas.yview_scroll(-int(e.delta/120),'units')); self.tile_canvas.bind('<Button-4>',lambda e:self.tile_canvas.yview_scroll(-3,'units')); self.tile_canvas.bind('<Button-5>',lambda e:self.tile_canvas.yview_scroll(3,'units')); self.tile_images={}; self.tile_positions={}; self.tile_job=None
        if self.view_mode.get()=='Tiles': self.table.pack_forget(); self.tile_frame.pack(fill='both',expand=True)
        ttk.Label(right,textvariable=self.current_text,style='Panel.TLabel',font=('Segoe UI',14,'bold'),wraplength=440).pack(fill='x'); self.preview=tk.Canvas(right,bg='#10141c',highlightthickness=0,height=90); self.preview.pack(fill='both',expand=True,pady=5); self.preview.bind('<Button-1>',self.preview_click); self.preview.bind('<Button-3>',lambda e:self.photo_context(e,self.current.id,self.preview_format) if self.current else None); self.preview.bind('<Configure>',lambda e:self.redraw_preview()); self.preview_img=None; self.preview_pil=None
        actions=ttk.Frame(right,style='Panel.TFrame'); actions.pack(fill='x'); self.button(actions,'‹',lambda:self.nav(-1)); self.button(actions,'›',lambda:self.nav(1)); self.button(actions,'Full size',self.full); self.button(actions,'Histogram',self.histogram_window); self.format_button=self.button(actions,'RAW',self.switch_format); self.preview_actions=actions; self.preview_action_cols=None; right.bind('<Configure>',self.resize_preview_panel,add='+')
        detailbox=ttk.Frame(right,style='Panel.TFrame'); detailbox.pack(fill='both',pady=(6,0)); self.detail_canvas=tk.Canvas(detailbox,bg=PANEL,height=144,highlightthickness=0); detail_scroll=ttk.Scrollbar(detailbox,orient='vertical',command=self.detail_canvas.yview); self.detail_canvas.configure(yscrollcommand=detail_scroll.set); detail_scroll.pack(side='right',fill='y'); self.detail_canvas.pack(side='left',fill='both',expand=True); body=ttk.Frame(self.detail_canvas,style='Panel.TFrame'); body_id=self.detail_canvas.create_window(0,0,anchor='nw',window=body); body.bind('<Configure>',lambda e:self.detail_canvas.configure(scrollregion=self.detail_canvas.bbox('all'))); self.detail_canvas.bind('<Configure>',lambda e:(self.detail_canvas.itemconfigure(body_id,width=e.width),self.detail_label.configure(wraplength=max(100,e.width-16)))); self.detail_canvas.bind('<MouseWheel>',lambda e:self.detail_canvas.yview_scroll(-int(e.delta/120)*3,'units'))
        ttk.Label(body,text='RATING',style='Panel.TLabel',font=('Segoe UI',10,'bold'),anchor='center').pack(fill='x',pady=(5,2)); marks=ttk.Frame(body,style='Panel.TFrame'); marks.pack(anchor='center'); self.rating_buttons=[]
        for i in range(6): self.rating_buttons.append(self.button(marks,str(i)+('★' if i else ''),lambda i=i:self.rate(i),padx=2)); self.rating_buttons[-1].configure(width=3)
        ttk.Label(body,text='FLAGS',style='Panel.TLabel',font=('Segoe UI',10,'bold'),anchor='center').pack(fill='x',pady=(5,2)); flags=ttk.Frame(body,style='Panel.TFrame'); flags.pack(anchor='center'); self.button(flags,'Pick',lambda:self.flag('Pick'),padx=1); self.button(flags,'Reject',lambda:self.flag('Reject'),padx=1)
        ttk.Label(body,text='FILE & CAPTURE DETAILS',style='Panel.TLabel',font=('Segoe UI',10,'bold')).pack(fill='x',pady=(10,3)); self.detail_label=ttk.Label(body,textvariable=self.details,style='Panel.TLabel',justify='left',wraplength=360,font=('Segoe UI',9)); self.detail_label.pack(fill='x',pady=(5,0)); self.detail_label.bind('<MouseWheel>',lambda e:self.detail_canvas.yview_scroll(-int(e.delta/120)*3,'units')); self.detail_label.bind('<Button-4>',lambda e:self.detail_canvas.yview_scroll(-3,'units')); self.detail_label.bind('<Button-5>',lambda e:self.detail_canvas.yview_scroll(3,'units'))
        def bind_detail(w):
            w.bind('<MouseWheel>',lambda e:(self.detail_canvas.yview_scroll(-int(e.delta/120)*3,'units'),'break')[1]); w.bind('<Button-4>',lambda e:(self.detail_canvas.yview_scroll(-3,'units'),'break')[1]); w.bind('<Button-5>',lambda e:(self.detail_canvas.yview_scroll(3,'units'),'break')[1]); [bind_detail(c) for c in w.winfo_children()]
        bind_detail(body)
        self.local_widgets=[w for w in self.pack_slaves() if w not in before and w is not footer]; self.immich=immich_ui.Immich(self,nav); self.updater=updater.Updater(self,self.immich.config,VERSION); self.tray=tray.Tray(self,self.immich,ASSETS/'photosync.png'); self.immich.tray=self.tray
    def bind(self,sequence=None,func=None,add=None):
        # Photo shortcuts act on the local browser, so they pause on the Immich pages.
        if func is None or sequence in ('<Configure>','<F1>','<Control-k>'): return super().bind(sequence,func,add)
        return super().bind(sequence,lambda e:func(e) if self.immich.view=='local' else None,add)
    def resize_preview_panel(self,e):
        if e.widget is not self.right: return
        self.detail_canvas.configure(height=max(92,min(230,int(e.height*.38))))
        self.detail_label.configure(wraplength=max(100,e.width-38))
        cols=5 if e.width>=460 else 3
        if cols==self.preview_action_cols:return
        self.preview_action_cols=cols
        for w in self.preview_actions.winfo_children(): w.pack_forget(); w.grid_forget()
        for i,w in enumerate(self.preview_actions.winfo_children()): w.grid(row=i//cols,column=i%cols,padx=2,pady=2,sticky='ew')
        for i in range(5): self.preview_actions.columnconfigure(i,weight=1 if i<cols else 0)
    def responsive(self,event):
        if event.widget is not self: return
        self.count_label.configure(wraplength=max(200,event.width-36))
        cols=4 if event.width<1000 else len(self.action_widgets)
        if cols!=self.action_cols:
            self.action_cols=cols
            for w in self.action_widgets: w.pack_forget(); w.grid_forget()
            for i,w in enumerate(self.action_widgets): w.grid(row=i//cols,column=i%cols,padx=3,pady=2,sticky='ew')
            for i in range(len(self.action_widgets)): self.actionbar.columnconfigure(i,weight=1 if i<cols else 0)
    def browse(self,var):
        p=filedialog.askdirectory(initialdir=var.get() if Path(var.get()).is_dir() else str(Path.home()));
        if p: var.set(p)
    def start(self,label,fn,callback):
        if self.busy: messagebox.showinfo('Busy','Finish the current operation first.'); return
        self.busy=True; self.update_busy_wheel(); self.active_label=label; self.status.set(label); self.progress.pack(side='right');
        if label.startswith(('Analyzing','Finding exact','Verifying')): self.cancel_button.pack(side='right')
        self.progress.configure(value=0,maximum=100); self.cancel_event.clear()
        def worker():
            try: self.messages.put(('done',callback,fn()))
            except Exception as e: self.messages.put(('error',E.friendly_error(e)))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            for _ in range(60):
                msg=self.messages.get_nowait(); typ=msg[0]
                if typ=='done':
                    self.busy=False; self.progress['value']=0; self.progress.pack_forget(); self.cancel_button.pack_forget()
                    try: msg[1](msg[2])
                    except Exception as e:
                        self.scan_valid=False; self.status.set('Operation could not be displayed. Compare folders to retry.'); messagebox.showerror('Operation error',str(e))
                elif typ=='error':
                    self.busy=False; self.scan_valid=False; self.progress['value']=0; self.progress.pack_forget(); self.cancel_button.pack_forget(); self.status.set('Operation stopped. Rescan before changing files.');
                    if self.active_label.startswith('Comparing') and getattr(self,'scan_is_auto',False): self.status.set('Automatic comparison failed: '+msg[1].split('\n')[0]); self.last_watch_error=msg[1]; self.last_auto_failure=(self.active_scan,time.monotonic())
                    else: messagebox.showerror('Operation stopped',msg[1]);
                    if not self.active_label.startswith('Comparing') and self.auto_scan.get(): self.schedule_auto()
                elif typ=='watch':
                    self.watch_inflight=False
                    if msg[1]==self.loaded and msg[2] and not self.busy and self.auto_scan.get(): self.scan(auto=True)
                elif typ=='progress' and self.busy: self.progress.configure(maximum=max(1,msg[2]),value=msg[1]); self.status.set(msg[3])
                elif typ=='thumb':
                    _,gen,i,im=msg
                    self.thumbnail_jobs.pop((gen,i),None)
                    if gen==self.generation:
                        self.prefetched.add(i)
                        if im is None:
                            self.failed_thumbs.add(i); self.paint_tile(i)
                    if gen==self.generation and self.tree.exists(i) and im and (i in self.drawn or i in self.list_drawn):
                        self.thumb_base[i]=im; self.render_thumb(i) if i in self.list_drawn else None; self.paint_tile(i)
                elif typ=='preview':
                    _,token,im,meta,err,tonal=msg
                    if token==self.preview_token:
                        self.preview_pending=None; self.preview_pil=im; self.tonal=tonal; self.redraw_preview(err); self.show_details(meta); self.update_hist_window()
        except queue.Empty: pass
        self.update_busy_wheel(); self.after(50,self.poll)
    def args(self): return (self.j.get().strip(),self.r.get().strip(),self.rec.get())
    def save_settings(self):
        a=self.args(); self.settings.write_text(json.dumps(dict(source1=a[0],source2=a[1],recursive=a[2],auto_scan=self.auto_scan.get(),smart_match=self.smart_match.get(),view_mode=self.view_mode.get(),group_mode=self.group_mode.get())),encoding='utf-8')
    def scan_work(self,args,smart,force_metadata=False):
        if force_metadata: E.capture_metadata.cache_clear()
        def load(paths):
            self.messages.put(('progress',0,max(1,len(paths)),f'Inventory complete • {len(paths):,} files • reading metadata…'))
            return E.load_external_metadata(paths,lambda i,n:self.messages.put(('progress',i,max(1,n),f'Reading camera metadata • {i:,}/{n:,} files')),force_metadata)
        result=E.scan(*args,diagnostics=True,smart=smart,metadata_loader=load); st=E.Store(self.store.base)
        try:
            total=len(result[0])
            for i,r in enumerate(result[0]):
                E.camera_info(r); st.apply(r)
                if i%25==0 or i+1==total: self.messages.put(('progress',i+1,total,f'Building photo records • {i+1:,}/{total:,}'))
        finally: st.db.close()
        return result
    def scan(self,auto=False):
        args=self.args()
        if not any(args[:2]):
            if not auto: messagebox.showwarning('Folders','Select at least one source directory.')
            return
        if self.busy:
            if auto: self.schedule_auto()
            return
        if auto and any(not Path(x).is_dir() for x in args[:2] if x):
            self.status.set('Waiting for accessible source folders. Reconnect the card or choose another folder.'); self.scan_valid=False; return
        self.scan_valid=False; smart=self.smart_match.get(); self.active_scan=args; self.scan_is_auto=auto; self.auto_pending=False
        self.last_auto_failure=None; self.start('Comparing folders…',lambda:self.scan_work(args,smart,not auto),lambda result:self.finish_scan(result,args,not auto and self.loaded!=args))
    def finish_scan(self,result,args,reset_filters=False):
        if args!=self.args():
            self.scan_valid=False; self.status.set('Sources changed during comparison. '+('Automatic comparison pending.' if self.auto_scan.get() else 'Click Compare folders.'))
            if self.auto_scan.get(): self.schedule_auto()
            return
        rows,self.scan_info=result; same=self.loaded==args; old=self.byid; old_id=self.current.id if self.current else None; self.loaded=args; self.scan_valid=args==self.args(); self.rows=rows; self.byid={r.id:r for r in rows}
        stable=set()
        if same:
            for r in rows:
                prior=old.get(r.id)
                if prior and prior.stamps==r.stamps and prior.status==r.status:
                    stable.add(r.id); r.score=prior.score; r.group=prior.group; r.group_kind=prior.group_kind; r.recommended=prior.recommended; r.meta.update(prior.meta)
        for r in rows:
            if r.id in self.edited_marks: self.store.apply(r)
        self.checked.intersection_update(stable); self.current=self.byid.get(old_id) if same else None
        self.duplicate_groups=[]; self.duplicate_paths=set(); self.conflict_ids.intersection_update(stable); self.duplicate_errors=[]
        if reset_filters:
            if self.filter.get()!='All photos': self.filter.set('All photos')
            if self.search.get(): self.search.set('')
            if self.search_job: self.after_cancel(self.search_job); self.search_job=None
        self.save_settings(); self.refresh(reset=not same); self.status.set(f'Comparison complete • {len(rows):,} records.')
        if not self.scan_valid and self.auto_scan.get(): self.schedule_auto()
    def auto_initial(self):
        if self.auto_scan.get() and any(self.args()[:2]): self.schedule_auto()
        elif any(self.args()[:2]): self.status.set('Automatic comparison is off. Click Compare folders.')
    def schedule_auto(self):
        if self.auto_job: self.after_cancel(self.auto_job)
        self.auto_pending=True; self.auto_job=self.after(900,self.auto_run)
    def auto_run(self):
        self.auto_job=None
        if not self.auto_scan.get(): self.auto_pending=False; return
        if self.busy or self.grab_current(): self.schedule_auto(); return
        self.auto_pending=False
        if self.scan_valid and self.loaded==self.args(): return
        self.scan(auto=True)
    def watch_tick(self):
        if self.auto_scan.get() and not self.busy and not self.grab_current() and not self.auto_job and any(self.args()[:2]) and (self.loaded!=self.args() or not self.scan_valid):
            if all(Path(x).is_dir() for x in self.args()[:2] if x) and not (self.last_auto_failure and self.last_auto_failure[0]==self.args() and time.monotonic()-self.last_auto_failure[1]<60): self.scan(auto=True)
        elif self.auto_scan.get() and not self.busy and not self.grab_current() and not self.watch_inflight and self.loaded and self.loaded==self.args() and self.scan_info:
            if not self.scan_valid:
                # Avoid endless retries on disconnected or inaccessible cards.
                if all(Path(x).is_dir() for x in self.args()[:2] if x) and not (self.last_auto_failure and self.last_auto_failure[0]==self.args() and time.monotonic()-self.last_auto_failure[1]<60): self.scan(auto=True)
            else:
                snapshot=self.scan_info.get('directory_stamps',{}).copy(); args=self.loaded; self.watch_inflight=True
                threading.Thread(target=lambda:self.messages.put(('watch',args,E.folders_changed(snapshot))),daemon=True).start()
        self.after(20000,self.watch_tick)
    def preferences(self):
        original_smart=self.smart_match.get(); win=tk.Toplevel(self); win.title('Preferences'); win.transient(self); win.configure(bg=BG); b=ttk.Frame(win,padding=20); b.pack(fill='both',expand=True)
        ttk.Checkbutton(b,text='Automatically compare saved folders and folder changes',variable=self.auto_scan).pack(anchor='w',pady=6)
        ttk.Label(b,text='Checks known directory timestamps every 20 seconds; rescans only on changes.',wraplength=420).pack(anchor='w')
        ttk.Checkbutton(b,text='Use EXIF-assisted matching for reused filenames',variable=self.smart_match).pack(anchor='w',pady=10)
        def done():
            self.save_settings(); win.destroy()
            if self.smart_match.get()!=original_smart: self.scan_valid=False
            if self.auto_scan.get() and not self.scan_valid: self.schedule_auto()
        ttk.Label(b,text='Extended camera metadata: '+('ExifTool detected' if E.exiftool_path() else 'Built-in reader; optional ExifTool recommended'),wraplength=420).pack(anchor='w',pady=(8,0)); self.button(b,'Camera metadata setup…',self.metadata_help,side='top',anchor='w',pady=5); self.button(b,'Save',done,'Accent.TButton',side='right')
    def rating_dialog(self):
        win=tk.Toplevel(self); win.title('Rating filter'); win.transient(self); win.configure(bg=BG); b=ttk.Frame(win,padding=18); b.pack(fill='both',expand=True)
        ttk.Label(b,text='Show photos with any selected rating',style='Heading.TLabel').pack(anchor='w')
        for i,v in self.rating_filters.items(): ttk.Checkbutton(b,text='0 · Unrated' if i==0 else '★'*i,variable=v).pack(anchor='w',pady=3)
        bar=ttk.Frame(b); bar.pack(fill='x'); self.button(bar,'Select all',lambda:[v.set(True) for v in self.rating_filters.values()]); self.button(bar,'Clear',lambda:[v.set(False) for v in self.rating_filters.values()]); self.button(bar,'Apply',lambda:(win.destroy(),self.filter.set('Rating'),self.refresh(reset=True)),'Accent.TButton')
    def switch_view(self):
        if self.view_mode.get()=='Tiles':
            for rid in self.list_drawn:
                if self.tree.exists(rid): self.tree.item(rid,image='')
            self.list_drawn.clear(); self.thumbs.clear(); self.thumb_base.clear(); self.table.pack_forget(); self.tile_frame.pack(fill='both',expand=True); self.draw_tiles()
        else: self.tile_frame.pack_forget(); self.tile_canvas.delete('all'); self.drawn.clear(); self.tile_images.clear(); self.thumb_base.clear(); self.table.pack(fill='both',expand=True)
        self.after_idle(lambda:self.reveal(self.current.id) if self.current else None); self.save_settings()
    def schedule_tiles(self):
        if self.tile_job: self.after_cancel(self.tile_job)
        self.tile_job=self.after(100,self.draw_tiles)
    def draw_tiles(self):
        self.tile_job=None
        if self.view_mode.get()!='Tiles': return
        c=self.tile_canvas; c.delete('all'); self.tile_images.clear(); self.drawn.clear(); self.tile_positions.clear(); self.tile_bands=[]; w=max(180,c.winfo_width()); cols=max(1,w//185); tw=w//cols; th=162; y=0; col=0; previous=None
        for r in self.visible:
            group=E.group_label(r,self.group_mode.get())
            if group!=previous and group:
                if col: y+=th; col=0
                if y: y+=8
                self.tile_bands.append((y,y+37,group,[])); y+=37
            previous=group
            if col==0: self.tile_bands.append((y,y+th,None,[]))
            self.tile_positions[r.id]=(col*tw+5,y+5,tw-10,th-10); self.tile_bands[-1][3].append(r.id); col+=1
            if col==cols: y+=th; col=0
        if col:y+=th
        self.tile_canvas.configure(scrollregion=(0,0,w,max(1,y))); self.tile_header_drawn=set();
        if not self.visible: c.create_text(w/2,max(35,c.winfo_height()/2),text='No results found',fill=MUTED,font=('Segoe UI',13),tags='empty')
        self.update_viewport()
    def paint_tile(self,rid):
        if self.view_mode.get()!='Tiles' or rid not in self.drawn or rid not in self.tile_positions: return
        c=self.tile_canvas; r=self.byid[rid]; x,y,w,h=self.tile_positions[rid]; tag='tile:'+rid; c.delete(tag)
        color=BLUE if rid in self.multi else PANEL; c.create_rectangle(x,y,x+w,y+h,fill=color,outline=ACC if rid in self.checked else FIELD,tags=tag)
        if rid in self.thumb_base:
            im=self.thumb_base[rid].copy(); im.thumbnail((max(20,w-12),104)); t=ImageTk.PhotoImage(im); self.tile_images[rid]=t; c.create_image(x+w/2,y+57,image=t,tags=tag)
        else: c.create_text(x+w/2,y+55,text='Unavailable' if rid in self.failed_thumbs else 'Loading…',fill=MUTED,tags=tag)
        c.create_text(x+8,y+120,text=r.name,anchor='w',fill=FG,font=('Segoe UI',9),tags=tag); c.create_text(x+8,y+139,text=r.status,anchor='w',fill=ACC if r.status=='Paired' else MUTED,font=('Segoe UI',8),tags=tag)
        if r.jpg and r.raw:
            c.create_rectangle(x+w-27,y+7,x+w-10,y+20,fill=BG,outline=ACC,tags=tag); c.create_rectangle(x+w-31,y+11,x+w-14,y+24,fill=PANEL,outline=ACC,tags=tag)
        c.create_rectangle(x+7,y+7,x+25,y+25,fill='#287c75' if rid in self.checked else PANEL,outline=ACC if rid in self.checked else MUTED,tags=tag); c.create_text(x+16,y+16,text='✓' if rid in self.checked else '',fill=FG,tags=tag)
        self.draw_stars(c,x+w-76,y+99,r.rating,12,'rating:'+rid,tag)
        if r.favorite: self.draw_heart(c,x+w-20,y+39,True,tag)
    def tile_select(self,i,state=0):
        self.select_photo(i,state)
    def tile_hit(self,e):
        # Widget-level events work even when asynchronous repaint deletes canvas items.
        cx,cy=self.tile_canvas.canvasx(e.x),self.tile_canvas.canvasy(e.y)
        for y,z,label,ids in getattr(self,'tile_bands',[]):
            if not label and y<=cy<z:
                for rid in ids:
                    x,y,w,h=self.tile_positions[rid]
                    if x<=cx<=x+w and y<=cy<=y+h:
                        if x+4<=cx<=x+29 and y+4<=cy<=y+29: return rid,'check'
                        if self.byid[rid].favorite and x+w-34<=cx<=x+w-6 and y+27<=cy<=y+51: return rid,'heart'
                        return rid,'photo'
                break
        return None,None
    def gallery_click(self,e):
        rid,part=self.tile_hit(e)
        if rid:
            self.tile_canvas.focus_set()
            if part=='check': self.toggle(rid)
            elif part=='heart': self.set_favorite(rid)
            else: self.select_photo(rid,e.state)
        return 'break'
    def gallery_double(self,e):
        rid,part=self.tile_hit(e)
        if rid and part=='photo': self.select_photo(rid,e.state); self.full()
        return 'break'
    def gallery_context(self,e):
        rid,_=self.tile_hit(e)
        if rid: return self.photo_context(e,rid)
    def tree_part(self,e):
        rid=self.tree.identify_row(e.y)
        if rid not in self.byid: return None,None
        if self.tree.identify_column(e.x)=='#0':
            x,y,w,h=self.tree.bbox(rid,'#0'); dx=e.x-x; dy=e.y-y
            if dx<36 and dy<32: return rid,'check'
            if self.byid[rid].favorite and 113<=dx<=155 and 25<=dy<=53: return rid,'heart'
        return rid,'photo'
    def tree_double(self,e):
        rid,part=self.tree_part(e)
        if rid and part=='photo': self.select_photo(rid,e.state); self.full()
        return 'break'
    def tree_context(self,e):
        rid,_=self.tree_part(e)
        if rid: return self.photo_context(e,rid)
    def photo_context(self,e,rid,fmt=None):
        if rid not in self.byid: return 'break'
        r=self.byid[rid]; self.select_photo(rid) if rid not in self.multi else self.load_preview(rid)
        path=r.raw if fmt=='RAW' and r.raw else r.jpg or r.raw
        if getattr(self,'photo_menu',None): self.photo_menu.destroy()
        menu=tk.Menu(self,tearoff=False)
        menu.add_command(label='Open full-size preview',command=lambda:Viewer(self,r,fmt))
        menu.add_command(label='Reveal in File Explorer',command=lambda:self.reveal_file(path))
        if r.jpg and r.raw:
            other=r.raw if path==r.jpg else r.jpg
            menu.add_command(label='Reveal '+('RAW' if other==r.raw else 'JPEG')+' in File Explorer',command=lambda:self.reveal_file(other))
        menu.add_command(label='Upload to Immich',command=lambda:self.immich.upload_selected([r]))
        menu.add_command(label='Copy file path',command=lambda:self.copy_path(path))
        menu.add_separator()
        menu.add_command(label='Uncheck photo' if rid in self.checked else 'Check photo',command=lambda:self.toggle(rid))
        menu.add_command(label='Remove favorite' if r.favorite else 'Add to favorites',command=lambda:self.set_favorite(rid))
        ratings=tk.Menu(menu,tearoff=False)
        for n in range(6): ratings.add_command(label='0 — Unrated' if not n else '★'*n,command=lambda n=n:self.set_rating(rid,n))
        menu.add_cascade(label='Rating',menu=ratings)
        menu.add_separator(); menu.add_command(label='Delete this photo…',command=lambda:self.delete_dialog([r]))
        self.photo_menu=menu
        try: menu.tk_popup(e.x_root,e.y_root)
        finally: menu.grab_release()
        return 'break'
    def copy_path(self,path):
        self.clipboard_clear(); self.clipboard_append(str(path))
    def reveal_file(self,path):
        try:
            if not path or not path.is_file(): raise FileNotFoundError('The photo is no longer available. Rescan the source.')
            if os.name=='nt': subprocess.Popen(f'explorer.exe /select,"{path}"')
            else: subprocess.Popen(['xdg-open',str(path.parent)])
        except OSError as e: messagebox.showerror('Reveal in File Explorer',str(e),parent=self)
    @staticmethod
    def draw_heart(canvas,x,y,filled,tag='favorite-heart',size=24):
        canvas.create_oval(x-size/2,y-size/2,x+size/2,y+size/2,fill='#18212c',outline='#536174',tags=tag)
        canvas.create_text(x,y,text='♥' if filled else '♡',fill='#ff8598' if filled else FG,font=('Segoe UI Symbol',max(10,size//2),'bold'),tags=tag)
    @staticmethod
    def draw_stars(canvas,x,y,rating,spacing=12,tag='rating',parent_tag=None):
        tags=(parent_tag,tag) if parent_tag else (tag,)
        canvas.create_rectangle(x-5,y-9,x+spacing*4+13,y+9,fill=BG,outline='',tags=(parent_tag,) if parent_tag else ('rating-background',))
        for n in range(5):
            points=[v for point in star_points(x+4+n*spacing,y,5.5) for v in point]
            canvas.create_polygon(*points,fill='#efc66b' if n<rating else BG,outline='#efc66b' if n<rating else MUTED,width=1,tags=tags)
    def preview_click(self,e):
        if not self.current: return 'break'
        if 4<=e.x<=40 and 4<=e.y<=40: self.favorite()
        elif not (39<=e.x<=112 and 12<=e.y<=32): self.full()
        return 'break'
    def select_photo(self,i,state=0):
        if i not in self.visible_index: return
        old=self.multi.copy(); ctrl=bool(state&4); shift=bool(state&1)
        if shift and self.anchor in self.visible_index:
            a,b=sorted((self.visible_index[self.anchor],self.visible_index[i])); span={r.id for r in self.visible[a:b+1]}; self.multi=(self.multi|span) if ctrl else span
        elif ctrl:
            self.multi.symmetric_difference_update({i}); self.anchor=i
        else: self.multi={i}; self.anchor=i
        self.tree.selection_set(tuple(self.multi)); self.tree.focus(i)
        for rid in (old|self.multi)&self.drawn: self.paint_tile(rid)
        self.load_preview(i)
    def reveal(self,i):
        if self.tree.exists(i): self.tree.see(i)
        if i in self.tile_positions:
            _,y,_,h=self.tile_positions[i]; c=self.tile_canvas; total=max(1,float(c.cget('scrollregion').split()[-1])); top=c.canvasy(0); bottom=c.canvasy(c.winfo_height())
            if y<top or y+h>bottom: c.yview_moveto(max(0,y-5)/total)
        self.update_viewport()
    def date_dialog(self):
        from datetime import date
        win=tk.Toplevel(self); win.title('Capture date range'); win.transient(self); body=ttk.Frame(win,padding=18); body.pack(fill='both',expand=True); a=tk.StringVar(value=self.date_start); b=tk.StringVar(value=self.date_end)
        for title,var in [('From (YYYY-MM-DD)',a),('Through (YYYY-MM-DD)',b)]: ttk.Label(body,text=title).pack(anchor='w'); ttk.Entry(body,textvariable=var).pack(fill='x',pady=5)
        ttk.Label(body,text='Leave either field blank for an open-ended range. Unknown capture dates are excluded while filtering.',wraplength=330).pack(pady=8)
        def apply():
            try:
                start=date.fromisoformat(a.get().strip()).isoformat() if a.get().strip() else ''; end=date.fromisoformat(b.get().strip()).isoformat() if b.get().strip() else ''
                if start and end and start>end: raise ValueError()
            except ValueError: messagebox.showerror('Date range','Enter valid dates in YYYY-MM-DD order.',parent=win); return
            self.date_start,self.date_end=start,end; self.date_button.configure(text='Date filter active' if start or end else 'Date range…'); win.destroy(); self.refresh(reset=True)
        self.button(body,'Apply',apply,'Accent.TButton',side='right')
    def clear_dates(self):
        self.date_start=self.date_end=''; self.date_button.configure(text='Date range…'); self.refresh(reset=True)
    def refresh(self,reset=False):
        if not hasattr(self,'tree'): return
        if reset: self.page=0
        f=self.filter.get(); q=self.search.get().strip().casefold()
        def accept(r):
            cond={'All photos':True,'Paired':r.status=='Paired','JPEG only':r.status=='JPEG only','RAW only':r.status=='RAW only','Outliers':r.status in ('JPEG only','RAW only'),'Ambiguous':r.status=='Ambiguous','Similar groups':bool(r.group),'Recommended':r.recommended,'Favorites':r.favorite,'Rating':self.rating_filters[r.rating].get(),'Duplicate JPEG':r.duplicate and r.jpg is not None and str(r.jpg) in self.duplicate_paths,'Duplicate RAW':r.duplicate and r.raw is not None and str(r.raw) in self.duplicate_paths,'Unmatched JPEG':r.jpg is not None and r.raw is None,'Unmatched RAW':r.raw is not None and r.jpg is None,'Rejected':r.flag=='Reject','Unrated':r.rating==0,'Checked':r.id in self.checked}.get(f,True)
            return cond and E.date_in_range(r,self.date_start,self.date_end) and E.fuzzy_match(q,[r.name,r.status,r.flag,'favorite' if r.favorite else '',f'{r.rating} stars',*r.paths(),*r.meta.values()])
        key={'Filename':lambda r:r.name.casefold(),'Status':lambda r:r.status,'Rating':lambda r:-r.rating,'Quality':lambda r:-(r.score if r.score is not None else -1),'Group':lambda r:(not r.group,r.group,-(r.score or 0)),'Capture time':lambda r:r.captured or '9999','Size':E.photo_size}.get(self.sortvar.get()); self.visible=sorted(filter(accept,self.rows),key=key,reverse=self.reverse)
        mode=self.group_mode.get()
        if mode!='None': self.visible.sort(key=lambda r:E.group_sort_key(r,mode))
        self.visible_index={r.id:i for i,r in enumerate(self.visible)}; self.generation+=1; self.prefetch_cursor=0; self.failed_thumbs.clear(); self.prefetched.clear(); self.last_first=None
        for future in self.thumbnail_jobs.values(): future.cancel()
        self.thumbnail_jobs.clear(); self.tree.delete(*self.tree.get_children()); self.thumbs.clear(); self.thumb_base.clear(); self.list_drawn.clear(); self.drawn.clear(); self.on_page=self.visible; self.multi.intersection_update(self.visible_index); self.group_headers={}; previous=None
        for r in self.visible:
            label=E.group_label(r,mode)
            if label and label!=previous:
                header='section:'+str(len(self.group_headers)); self.group_headers[header]=label; self.tree.insert('', 'end',iid=header,text=label,tags=('section',))
            previous=label; self.tree.insert('', 'end',iid=r.id,values=self.values(r),tags=(r.status,))
        if self.visible: self.empty_list.place_forget()
        else: self.empty_list.place(relx=.5,rely=.5,anchor='center'); self.empty_list.lift()
        self.update_counts(); self.draw_tiles()
        if self.current and self.current.id in self.visible_index: i=self.current.id
        elif self.visible: i=self.visible[0].id
        else: i=None
        if i:
            if i not in self.multi: self.multi.add(i)
            self.tree.selection_set(tuple(self.multi)); self.tree.focus(i); self.load_preview(i); self.reveal(i) if reset else None
        else: self.current=None; self.format_button.configure(state='disabled'); self.preview_pil=None; self.tonal=None; self.preview_token+=1; self.preview_pending=None; self.current_text.set('No photo selected'); self.rating_text.set(''); self.details.set(''); self.redraw_preview(); self.update_hist_window()
        if reset and not i: self.tree.yview_moveto(0); self.tile_canvas.yview_moveto(0)
        self.update_viewport()
    def update_busy_wheel(self):
        active=self.busy or self.watch_inflight or bool(self.thumbnail_jobs) or self.preview_pending==self.preview_token
        c=self.busy_wheel
        if not active and not getattr(self,'spinner_active',False): return
        self.spinner_active=active; c.delete('all')
        if active:
            self.spinner_phase=(self.spinner_phase+28)%360
            c.create_oval(4,4,18,18,outline=FIELD,width=2)
            c.create_arc(4,4,18,18,start=self.spinner_phase,extent=105,style='arc',outline=ACC,width=2)
    def viewport_tick(self):
        self.update_viewport(); self.after(90,self.viewport_tick)
    def update_viewport(self):
        if not hasattr(self,'tree'): return
        if self.view_mode.get()=='Tiles':
            c=self.tile_canvas; top=c.canvasy(0); bottom=c.canvasy(c.winfo_height()); wanted=[]; headers=set()
            for y,z,label,ids in getattr(self,'tile_bands',[]):
                if z>top and y<bottom:
                    if label:
                        headers.add(y)
                        if y not in self.tile_header_drawn:
                            tag='header:'+str(y); c.create_line(8,y+2,max(10,c.winfo_width()-8),y+2,fill='#526071',tags=tag); c.create_text(12,y+20,anchor='w',text=label,fill=ACC,font=('Segoe UI',11,'bold'),tags=tag)
                    else: wanted.extend(ids)
            for y in self.tile_header_drawn-headers: c.delete('header:'+str(y))
            self.tile_header_drawn=headers; ids=set(wanted)
            for rid in self.drawn-ids: c.delete('tile:'+rid); self.tile_images.pop(rid,None); self.thumb_base.pop(rid,None)
            old=self.drawn; self.drawn=ids
            for rid in ids-old: self.restore_thumb(rid); self.paint_tile(rid)
        else:
            height=self.tree.winfo_height(); wanted=[]
            for y in range(0,max(1,height),8):
                rid=self.tree.identify_row(y)
                if rid in self.byid and rid not in wanted: wanted.append(rid)
            if height>0:
                rid=self.tree.identify_row(height-1)
                if rid in self.byid and rid not in wanted: wanted.append(rid)
            ids=set(wanted)
            for rid in self.list_drawn-ids:
                if self.tree.exists(rid): self.tree.item(rid,image='')
                self.thumbs.pop(rid,None); self.thumb_base.pop(rid,None)
            old=self.list_drawn; self.list_drawn=ids
            for rid in ids-old: self.restore_thumb(rid); self.render_thumb(rid)
        if wanted:
            first=self.visible_index[wanted[0]]; last=self.visible_index[wanted[-1]]; self.page_text.set(f'{first+1:,}–{last+1:,} / {len(self.visible):,}')
            if getattr(self,'last_first',None)!=wanted[0]: self.prefetch_cursor=first; self.last_first=wanted[0]
        else: self.page_text.set(f'{len(self.visible):,} photos')
        # Only two outstanding decodes: a scroll jump replaces future work immediately.
        if self.busy: return
        def schedule(rid):
            if rid in self.failed_thumbs or (self.generation,rid) in self.thumbnail_jobs: return
            r=self.byid[rid]; key=(str(r.path),tuple(r.stamps[str(r.path)]))
            with self.cache_lock:
                cached=key in self.cache
            if cached:
                self.prefetched.add(rid); return
            gen=self.generation; self.thumbnail_jobs[(gen,rid)]=self.pool.submit(self.thumb_worker,gen,rid,r.path,key[1])
        for rid in wanted:
            if len(self.thumbnail_jobs)>=2: break
            if rid not in self.thumb_base: schedule(rid)
        # Advance only when a record is already cached or actually scheduled.
        # Bound even the cheap work per tick when a collection is very large.
        for _ in range(100):
            if len(self.thumbnail_jobs)>=2 or self.prefetch_cursor>=len(self.visible): break
            rid=self.visible[self.prefetch_cursor].id; self.prefetch_cursor+=1
            if rid not in self.prefetched: schedule(rid)
    def restore_thumb(self,rid):
        r=self.byid[rid]; key=(str(r.path),tuple(r.stamps[str(r.path)]))
        with self.cache_lock:
            im=self.cache.get(key)
            if im is not None: self.cache.move_to_end(key)
        if im is not None: self.thumb_base[rid]=im
    def values(self,r): return (r.name,r.status,('★'*r.rating or '—')+(' ♥' if r.favorite else '')+(' P' if r.flag=='Pick' else ' R' if r.flag=='Reject' else ''),f'{r.score:.0f}' if r.score is not None else '—',f'{r.group} ★' if r.recommended else r.group or '—',r.captured[:10] or '—',f'{E.photo_size(r)/1024**2:.1f} MB')
    def update_counts(self):
        from collections import Counter
        c=Counter(r.status for r in self.rows); self.count.set(f'{len(self.rows):,} records  |  {sum(len(r.paths()) for r in self.rows):,} files  |  {sum(r.jpg is not None for r in self.rows):,} JPEG  +  {sum(r.raw is not None for r in self.rows):,} RAW  |  {c["Paired"]:,} paired  •  {c["JPEG only"]+c["RAW only"]:,} outliers  •  {c["Ambiguous"]:,} ambiguous  |  {len(self.checked):,} checked'); self.delete_button.configure(text=f'Delete selected ({len(self.checked):,})…' if self.checked else 'Delete current…'); ids={r.id for r in self.visible}; n=len(ids & self.checked); self.master_check.delete('all'); self.master_check.create_rectangle(7,7,22,22,outline=ACC if n else MUTED,width=2,fill='#287c75' if n else BG); self.master_check.create_text(14.5,14.5,text='✓' if ids and n==len(ids) else '−' if n else '',fill=FG)
    def thumb_worker(self,gen,i,p,version):
        if gen!=self.generation: return
        try:
            key=(str(p),tuple(version)); im=self.cached_image(key,(240,140),self.cache,1200)
            if gen==self.generation: self.messages.put(('thumb',gen,i,im))
        except Exception: self.messages.put(('thumb',gen,i,None))
    def cached_image(self,key,size,cache,limit):
        with self.cache_lock:
            im=cache.get(key)
            if im is not None: cache.move_to_end(key); return im
        disk=None; im=None
        if cache is self.cache:
            disk=self.thumb_disk/(hashlib.sha256(repr((key,size)).encode('utf-8')).hexdigest()+'.jpg')
            try:
                with Image.open(disk) as source: im=source.convert('RGB')
            except OSError: pass
        if im is None:
            im=E.image_open(Path(key[0]),size)
            if disk is not None:
                try:
                    temp=disk.with_suffix('.'+str(threading.get_ident())+'.tmp'); im.save(temp,format='JPEG',quality=88); os.replace(temp,disk)
                except OSError: pass
        with self.cache_lock:
            cache[key]=im
            while len(cache)>limit: cache.popitem(last=False)
        return im
    def render_thumb(self,i):
        tile=Image.new('RGB',(136,58),PANEL); d=ImageDraw.Draw(tile); r=self.byid[i]
        d.rounded_rectangle((12,7,28,23),radius=3,outline=ACC if i in self.checked else MUTED,width=2,fill='#287c75' if i in self.checked else PANEL)
        if i in self.checked: d.line([(15,15),(19,19),(25,11)],fill='white',width=2)
        if i in self.thumb_base:
            im=self.thumb_base[i].copy(); im.thumbnail((92,58),Image.Resampling.BILINEAR); tile.paste(im,(43+(92-im.width)//2,(58-im.height)//2))
        else: d.rounded_rectangle((43,0,135,57),radius=3,fill='#151a23'); d.text((75,22),'…',fill=MUTED)
        if self.byid[i].jpg and self.byid[i].raw:
            d.rectangle((119,3,132,14),fill=BG,outline=ACC); d.rectangle((115,7,128,18),fill=PANEL,outline=ACC)
        if self.byid[i].favorite:
            d.ellipse((114,24,134,44),fill=BG,outline='#536174'); d.polygon([(124,39),(117,32),(118,28),(121,27),(124,30),(127,27),(130,28),(131,32)],fill='#ff8598')
        d.rounded_rectangle((86,46,135,57),radius=3,fill=BG)
        for n in range(5): d.polygon(star_points(91+n*9.6,51.5,4.2),fill='#efc66b' if n<r.rating else BG,outline='#efc66b' if n<r.rating else MUTED)
        t=ImageTk.PhotoImage(tile); self.thumbs[i]=t; self.tree.item(i,image=t)
    def click_tree(self,e):
        rid,part=self.tree_part(e)
        if not rid: return None if self.tree.identify_region(e.x,e.y) in ('heading','separator') else 'break'
        if part=='check': self.toggle(rid)
        elif part=='heart': self.set_favorite(rid)
        else: self.tree.focus_set(); self.select_photo(rid,e.state)
        return 'break'
    def toggle(self,i):
        if i not in self.byid: return
        ids=self.multi if i in self.multi else {i}
        if i in self.checked: self.checked.difference_update(ids)
        else: self.checked.update(ids)
        if self.filter.get()=='Checked': self.refresh(); return
        for rid in ids&self.list_drawn: self.render_thumb(rid)
        for rid in ids&self.drawn: self.paint_tile(rid)
        self.update_counts()
    def toggle_all(self):
        ids={r.id for r in self.visible}
        if ids and ids<=self.checked: self.checked-=ids
        else: self.checked|=ids
        self.redraw_checks()
    def clear_checks(self): self.checked.clear(); self.redraw_checks()
    def select_outliers(self): self.checked={r.id for r in self.rows if r.status in ('JPEG only','RAW only')}; self.filter.set('Outliers'); self.redraw_checks()
    def redraw_checks(self):
        if self.filter.get()=='Checked': self.refresh(); return
        for i in self.list_drawn: self.render_thumb(i)
        for i in self.drawn: self.paint_tile(i)
        self.update_counts()
    def flip(self): self.reverse=not self.reverse; self.refresh(reset=True)
    def head_sort(self,c):
        s={'name':'Filename','status':'Status','rating':'Rating','score':'Quality','group':'Group','date':'Capture time','size':'Size'}[c]
        if self.sortvar.get()==s: self.flip()
        else: self.reverse=False; self.sortvar.set(s)
    def change_page(self,d): self.nav(d*max(1,len(self.drawn or self.list_drawn)))
    def on_select(self,e=None):
        # Explicit click handling keeps checkbox state independent of highlighted selection.
        selected={i for i in self.tree.selection() if i in self.byid}
        if selected!=self.multi:
            self.multi=selected; i=self.tree.focus()
            if i in selected: self.load_preview(i)
    def load_preview(self,i,keep_format=False):
        r=self.byid[i]; same=self.current is not None and self.current.id==i
        if same and not keep_format and getattr(self,'loaded_preview_id',None)==i and getattr(self,'loaded_preview_stamp',None)==r.stamps:
            self.current=r; self.show_details(); self.redraw_preview('Loading preview…' if self.preview_pending==self.preview_token else 'Preview unavailable'); return
        self.current=r; self.loaded_preview_id=i; self.loaded_preview_stamp=r.stamps
        if not keep_format: self.preview_format='JPEG' if r.jpg else 'RAW'
        self.format_button.configure(text='View RAW' if self.preview_format=='JPEG' else 'View JPEG',state='normal' if r.jpg and r.raw else 'disabled')
        path=r.raw if self.preview_format=='RAW' else r.jpg
        self.current_text.set(r.name+'  •  '+r.status+'  /  '+self.preview_format); self.preview_token+=1; t=self.preview_token; self.preview_pending=t; self.preview_pil=None; self.tonal=None; self.redraw_preview('Loading preview…'); self.show_details(); self.update_hist_window(); self.preview_future.cancel() if getattr(self,'preview_future',None) else None; self.preview_future=self.preview_pool.submit(self.preview_worker,t,path)
    def switch_format(self):
        if self.current and self.current.jpg and self.current.raw:
            self.preview_format='RAW' if self.preview_format=='JPEG' else 'JPEG'; self.load_preview(self.current.id,True)
    def preview_worker(self,t,p):
        if t!=self.preview_token: return
        try: im=self.cached_image((str(p),E.stamp(p)),(1600,1200),self.preview_cache,8); err=''
        except Exception as e: im=None; err=str(e)
        try: tonal=E.tonal_stats(im) if im is not None else None
        except Exception: tonal=None
        self.messages.put(('preview',t,im,E.metadata(p),err,tonal))
    def redraw_preview(self,err='Click a photo to preview'):
        self.preview.delete('all'); w=max(1,self.preview.winfo_width()); h=max(1,self.preview.winfo_height());
        if self.preview_pil:
            im=self.preview_pil.copy(); im.thumbnail((w,h))
            if self.clip_on.get():
                import numpy as np
                a=np.array(im); hi=(a>=252).all(axis=2); lo=(a<=3).all(axis=2); a[hi]=(255,50,65); a[lo]=(44,130,255); im=Image.fromarray(a)
            self.preview_img=ImageTk.PhotoImage(im); self.preview.create_image(w//2,h//2,image=self.preview_img)
            if self.grid_on.get():
                x=(w-im.width)/2; y=(h-im.height)/2
                for f in (1/3,2/3):
                    self.preview.create_line(x+im.width*f,y,x+im.width*f,y+im.height,fill='#f0f0f0',dash=(4,4)); self.preview.create_line(x,y+im.height*f,x+im.width,y+im.height*f,fill='#f0f0f0',dash=(4,4))
        else: self.preview.create_text(w//2,h//2,text=err,fill=MUTED,width=max(100,w-25),justify='center')
        if self.pin_hist.get() and self.tonal: self.draw_hist_overlay()
        if self.current: self.draw_heart(self.preview,22,22,self.current.favorite,size=30); self.draw_stars(self.preview,44,22,self.current.rating,11,'preview-rating')
    def show_details(self,meta=None):
        r=self.current
        if not r: return
        if meta: r.meta.update(meta)
        for j,b in enumerate(self.rating_buttons): b.configure(style='Panel.Accent.TButton' if j==r.rating else 'Panel.TButton')
        self.rating_text.set('')
        parts=[]
        for label,p in [('JPEG',r.jpg),('RAW',r.raw)]:
            if p:
                size=f'{r.stamps.get(str(p),(0,0))[0]/1024**2:.1f} MB'
                parts.append(f'{label}: {p.name}  ({size}) — {p.parent}')
            else: parts.append(f'{label}: —')
        parts.append('Capture date: '+(r.captured or 'Unknown')); parts.append('Rating source: '+(r.rating_source or 'No embedded rating found')); parts.append('Camera rating: '+(str(r.camera_rating) if r.camera_rating is not None else 'Not found'));  parts.extend(f'{Path(p).suffix.upper()} embedded rating: '+(f'{v}/5 ({src})' if v is not None else 'Not found') for p,(v,src) in r.file_ratings.items()); parts.append('Match: '+r.match if r.match else ''); parts.append('   •   '.join(f'{k}: {v}' for k,v in r.meta.items())); self.details.set('\n'.join(parts))
    def nav(self,d):
        if not self.visible: return
        i=self.visible_index.get(self.current.id,0) if self.current else 0; i=max(0,min(len(self.visible)-1,i+d)); r=self.visible[i]; self.select_photo(r.id); self.reveal(r.id)
    def key_ok(self,e): return not isinstance(e.widget,(tk.Entry,ttk.Entry,ttk.Combobox,tk.Text))
    def key_nav(self,e,d):
        if self.key_ok(e): self.nav(d); return 'break'
    def key_toggle(self,e):
        if self.key_ok(e) and self.current: self.toggle(self.current.id); return 'break'
    def key_full(self,e):
        if self.key_ok(e): self.full(); return 'break'
    def key_delete(self,e):
        if self.key_ok(e): self.delete_dialog(); return 'break'
    def key_all(self,e):
        if self.key_ok(e): self.toggle_all(); return 'break'
    def key_rating(self,e,n):
        if self.key_ok(e): self.rate(n); return 'break'
    def update_mark(self,r=None):
        r=r or self.current
        if not r: return
        self.store.mark(r,r.rating_source=='Local override'); self.edited_marks.add(r.id)
        if self.tree.exists(r.id): self.tree.item(r.id,values=self.values(r))
        if r.id in self.list_drawn: self.render_thumb(r.id)
        self.paint_tile(r.id)
        if self.current and self.current.id==r.id: self.show_details(); self.redraw_preview('Loading preview…' if self.preview_pending==self.preview_token else 'Preview unavailable')
        for win in self.winfo_children():
            if isinstance(win,Viewer) and win.row.id==r.id: win.row=r; win.sync_heart()
        if self.filter.get() in ('Rating','Favorites','Rejected') or self.group_mode.get()=='Rating' or self.sortvar.get()=='Rating' or self.search.get(): self.refresh()
    def set_rating(self,rid,n):
        r=self.byid.get(rid)
        if r: r.rating=n; r.rating_source='Local override'; self.update_mark(r)
    def rate(self,n):
        if self.current: self.set_rating(self.current.id,n)
    def set_favorite(self,rid):
        r=self.byid.get(rid)
        if r: r.favorite=not r.favorite; self.update_mark(r)
    def favorite(self):
        if self.current: self.set_favorite(self.current.id)
    def flag(self,f):
        if self.current: self.current.flag='' if self.current.flag==f else f; self.update_mark()
    def full(self):
        if self.current: Viewer(self,self.current,self.preview_format)
    def explorer(self):
        if self.current: self.reveal_file(self.current.raw if self.preview_format=='RAW' and self.current.raw else self.current.path)
    def open_current(self):
        if self.current:
            try:
                if os.name=='nt': os.startfile(str(self.current.path))
                else: subprocess.Popen(['xdg-open',str(self.current.path)])
            except OSError as e: messagebox.showerror('Open',str(e))
    def analysis(self):
        if not self.rows: return
        threshold=simpledialog.askinteger('Burst & similarity analysis','Sensitivity (0 = strict, 8 = balanced, 14 = broader). Uses capture timing, camera orientation/settings and visual similarity.',initialvalue=self.threshold.get(),minvalue=0,maxvalue=16,parent=self)
        if threshold is None: return
        self.threshold.set(threshold); rows=self.rows[:]
        def work():
            return E.analyze_collection(rows,threshold,lambda i,n:self.messages.put(('progress',i,n,f'Analyzing image features • {i:,}/{n:,}')),self.cancel_event.is_set)
        def done(value):
            if value is None: self.status.set('Analysis canceled; previous results retained.'); return
            res,groups,err=value
            for r,v in zip(rows,res):
                r.score=None; r.group=0; r.group_kind=''; r.recommended=False
                if v: r.score=v['score']; r.meta.update(v['meta']); r.meta.update({'Sharpness':str(v['sharpness']),'Clipped pixels':str(v['clipped'])+'%','Brightness':str(v['brightness'])+'%'})
            for g,(kind,indices) in enumerate(groups,1):
                for i in indices: rows[i].group=g; rows[i].group_kind=kind
                rows[max(indices,key=lambda i:rows[i].score or 0)].recommended=True
            self.refresh(); self.status.set(f'{sum(kind=="Burst" for kind,_ in groups):,} burst groups • {sum(kind=="Similar" for kind,_ in groups):,} similar groups • {len(rows)-err:,} analyzed • {err:,} unavailable.')
        self.start('Analyzing bursts and similar photos…',work,done)
    def cancel_analysis(self): self.cancel_event.set()
    def compare(self):
        if not self.current: return
        if self.current.group: rows=[r for r in self.rows if r.group==self.current.group]
        else: rows=[r for r in self.rows if r.id in self.checked]
        if len(rows)<2: messagebox.showinfo('Compare','Run similarity analysis and select a group, or check at least two photos.'); return
        Compare(self,sorted(rows,key=lambda r:-(r.score or 0)))
    def targets(self): return [r for r in self.rows if r.id in self.checked] if self.checked else [self.current] if self.current else []
    def batch_progress(self,label):
        start=time.monotonic(); last=[0.0]
        def emit(i,n):
            now=time.monotonic()
            if i==1 or i==n or now-last[0]>=.15:
                last[0]=now; rate=i/max(.001,now-start); remaining=max(0,(n-i)/rate)
                self.messages.put(('progress',i,n,f'{label} • {i:,}/{n:,} • {rate:.0f} files/s • ~{remaining:.0f}s remaining'))
        return emit
    def file_action(self,mode,scope=None,destination=None,explicit_rows=None):
        if self.busy: return
        if not self.scan_valid: messagebox.showwarning('Rescan required','Compare the current folders before changing files.'); return
        rows=list(explicit_rows) if explicit_rows is not None else self.targets()
        if any(self.byid.get(r.id) is not r for r in rows): messagebox.showwarning('Rescan required','Photo selection changed. Reopen the action.'); return
        if not rows: messagebox.showinfo('Select photos','Check photos or highlight one photo.'); return
        if not scope:
            scope=simpledialog.askstring('File scope','Type Both, JPEG or RAW',initialvalue='Both',parent=self)
            if scope is None: return
            scope={'both':'Both','jpeg':'JPEG','raw':'RAW'}.get(scope.strip().lower())
            if not scope: messagebox.showwarning('Scope','Choose Both, JPEG or RAW.'); return
        if scope=='Both' and mode!='copy' and any(r.id in self.conflict_ids for r in rows): messagebox.showwarning('Conflicting metadata','A verified pair has conflicting capture metadata. Select JPEG or RAW separately.'); return
        pre=suf=''
        if mode=='rename':
            pre=simpledialog.askstring('Batch rename','Prefix (leave blank for none)',parent=self); 
            if pre is None: return
            suf=simpledialog.askstring('Batch rename','Suffix (before extension)',parent=self);
            if suf is None: return
        if mode in ('move','copy') and not destination:
            destination=filedialog.askdirectory(title='Choose destination folder');
            if not destination: return
        if destination and self.loaded:
            d=Path(destination).resolve()
            if any(d==Path(x).resolve() or Path(x).resolve() in d.parents for x in self.loaded[:2] if x.strip()): messagebox.showerror('Destination','Choose a destination outside the scanned folder trees.'); return
        args=self.loaded; hidden=0 if explicit_rows is not None else len(self.checked-{r.id for r in self.visible})
        label={'trash':'Quarantine (recoverable delete)','rename':'Rename','move':'Move','copy':'Copy','permanent':'Permanent deletion'}[mode]
        backups=[]
        def confirm(ops):
            if not self.scan_valid or self.loaded!=args: messagebox.showwarning('Rescan required','Sources changed. No files moved.'); return
            if not ops: messagebox.showinfo('No changes','No applicable files.'); return
            summary='\n'.join(f'{Path(o["src"]).name} → {Path(o["dst"]).name}' for o in ops[:8]); total=sum(o['stamp'][0] for o in ops)
            warning='\nFast same-drive quarantine: no image copying. Undo restores files. Space is freed only by Empty quarantine.' if mode=='trash' else ''
            warning+=f'\nIncludes {hidden:,} checked records outside the current filter.' if hidden else ''
            if backups: warning+=f'\n{len(backups):,} existing destination files will first be moved to recoverable quarantine. Undo the transfer, then Undo again to restore the previous destination files.'
            incoming=sum(bool(o.get('fast')) for o in ops) if mode=='move' else 0
            if incoming: warning+=f'\n{incoming:,} incoming files will be quarantined instead of moved; other formats of those records stay in place.'
            if mode=='permanent':
                typed=simpledialog.askstring('PERMANENT deletion',f'Permanently delete {len(ops):,} files ({total/1024**3:.2f} GiB)? Includes {hidden} hidden selections. No Undo.\n\n'+'\n'.join(Path(o['src']).name for o in ops[:8])+'\n\nType DELETE to confirm.',parent=self)
                if typed!='DELETE': return
            elif not messagebox.askyesno(label,f'{label}: {len(ops):,} files ({total/1024**3:.2f} GiB, including sidecars) from {len(rows):,} records.\n\n{summary}\n'+('…\n' if len(ops)>8 else '')+warning+'\nContinue?',parent=self): return
            if self.busy or not self.scan_valid or self.loaded!=args: messagebox.showwarning('Sources changed','Operation canceled; review the current selection.'); return
            def work():
                st=E.Store(self.store.base)
                try:
                    if backups:
                        # Revalidate sources before touching existing destination files.
                        for o in ops:
                            a=Path(o['src'])
                            if a.is_symlink() or E.stamp(a)!=tuple(o['stamp']): raise ValueError(f'Source changed: {a}')
                        st.execute(backups,'Collision backups (recoverable)',self.batch_progress('Quarantining destination collisions'))
                    if mode=='permanent': return E.permanent_delete(ops,self.batch_progress(label))
                    st.execute(ops,label,self.batch_progress(label)); return len(ops)
                finally: st.db.close()
            self.generation+=1; self.preview_token+=1; self.preview_pending=None; self.loaded_preview_id=None
            self.start(label+'…',work,lambda n:self.permanent_done(n,len(ops)) if mode=='permanent' else self.after_action(f'{label}: {n} files completed.'))
        def inspect_done(value):
            original,conflicts=value
            if not conflicts: confirm(original); return
            if not self.scan_valid or self.loaded!=args: return
            def chosen(policy):
                def resolved(value):
                    nonlocal backups
                    backups,planned=value; confirm(planned)
                self.start('Resolving destination names…',lambda:E.resolve_transfer(original,conflicts,policy),resolved)
            self.collision_dialog(conflicts,mode,chosen)
        if mode in ('move','copy'): self.start('Checking names and file signatures…',lambda:E.inspect_transfer(rows,mode,scope,destination),inspect_done)
        else: self.start('Checking selected files and sidecars…',lambda:E.plan_files(rows,mode,scope,destination,pre,suf),confirm)
    def after_action(self,msg):
        self.status.set(msg)
        if self.loaded:
            args=self.loaded; smart=self.smart_match.get(); self.scan_valid=False; self.start(msg+' Rescanning…',lambda:self.scan_work(args,smart),lambda r:self.finish_scan(r,args))
    def undo(self):
        if self.busy: return
        try: h=self.store.history()
        except Exception as e: messagebox.showerror('Undo',str(e)); return
        if not h: messagebox.showinfo('Undo','Nothing to undo.'); return
        if not messagebox.askyesno('Undo',f'Undo last batch: {h[-1]["label"]}?'): return
        def work():
            st=E.Store()
            try: st.undo(self.batch_progress('Undo'))
            finally: st.db.close()
        self.generation+=1; self.preview_token+=1; self.preview_pending=None; self.loaded_preview_id=None
        self.start('Undoing last batch…',work,lambda _:self.after_action('Undo complete.'))
    def purge(self):
        if self.busy: return
        if not self.scan_valid: messagebox.showinfo('Quarantine','Scan the current source folders first.'); return
        roots=[Path(x).resolve() for x in self.loaded[:2] if x.strip()]
        args=self.loaded
        def prepare():
            st=E.Store()
            try: return st.purge_targets(roots)
            finally: st.db.close()
        def confirm(targets):
            if not self.scan_valid or self.loaded!=args: messagebox.showwarning('Rescan required','Sources changed. No files deleted.'); return
            if not targets: messagebox.showinfo('Quarantine','No journaled quarantine files for these sources or collision backups.'); return
            total=sum(o['after'][0] for o in targets)
            typed=simpledialog.askstring('Permanent deletion',f'Permanently delete {len(targets):,} quarantined files ({total/1024**3:.2f} GiB) from the displayed journaled quarantine locations (including collision backups)? This cannot be undone. Type PURGE to confirm.',parent=self)
            if typed!='PURGE': return
            def work():
                st=E.Store()
                try: st.purge(targets,self.batch_progress('Permanently deleting')); return len(targets)
                finally: st.db.close()
            self.start('Emptying quarantine…',work,lambda n:self.status.set(f'Permanently deleted {n:,} quarantined files.'))
        self.start('Checking quarantine inventory…',prepare,confirm)
    def collision_dialog(self,conflicts,mode,callback):
        win=tk.Toplevel(self); win.title('Resolve destination filename conflicts'); win.transient(self); win.configure(bg=BG); win.geometry('750x500'); win.minsize(420,330)
        frame=ttk.Frame(win,padding=14); frame.pack(fill='both',expand=True)
        same=sum(c['identical'] for c in conflicts); ttk.Label(frame,text=f'{len(conflicts):,} filename collisions • {same:,} identical • {len(conflicts)-same:,} different / sidecar conflicts',style='Heading.TLabel').pack(fill='x')
        note=ttk.Label(frame,text='Different signatures mean different file contents, not necessarily different captures. Review paths before deciding. Your choice applies to all listed conflicts; nothing is overwritten silently.',wraplength=680); note.pack(fill='x',pady=8)
        box=ttk.Frame(frame); box.pack(fill='both',expand=True); text=tk.Text(box,wrap='word',bg=PANEL,fg=FG,relief='flat',padx=10,pady=8,height=8); scroll=ttk.Scrollbar(box,command=text.yview); text.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); text.pack(fill='both',expand=True)
        for c in conflicts:
            text.insert('end',('IDENTICAL' if c['identical'] else 'DIFFERENT / SIDECAR')+(' • queued selection' if c['queued'] else '')+'\nIncoming: '+c['src']+'\nConflicts with: '+c['other']+'\n\n')
        text.configure(state='disabled'); choice=tk.StringVar(value='rename'); opts=ttk.Frame(frame); opts.pack(fill='x',pady=6)
        for value,label in [('skip','Skip entire conflicting record'),('rename','Rename incoming record (keep both, shared suffix)'),('keep_existing','Keep destination; quarantine conflicting incoming files'),('replace','Quarantine existing destination; move/copy incoming')]:
            if value=='keep_existing' and mode!='move': continue
            rb=ttk.Radiobutton(opts,text=label,value=value,variable=choice); rb.pack(anchor='w',pady=2)
            if value in ('replace','keep_existing') and any(c['queued'] for c in conflicts): rb.configure(state='disabled')
            if value=='keep_existing' and any(not c['existing'] for c in conflicts): rb.configure(state='disabled')
        buttons=ttk.Frame(frame); buttons.pack(fill='x'); self.button(buttons,'Cancel',win.destroy,side='right'); self.button(buttons,'Review planned changes',lambda:(win.destroy(),callback(choice.get())),'Accent.TButton',side='right'); frame.bind('<Configure>',lambda e:note.configure(wraplength=max(200,e.width-8))); win.grab_set()
    def export_dialog(self):
        if not self.targets(): return
        win=tk.Toplevel(self); win.title('Export / Lightroom'); win.configure(bg=BG); win.transient(self); win.geometry('550x320'); win.minsize(340,250)
        frame=ttk.Frame(win,padding=16); frame.pack(fill='both',expand=True); ttk.Label(frame,text='Prepare photos for Lightroom Classic',style='Heading.TLabel').pack(fill='x',pady=(0,8)); label=ttk.Label(frame,text='Copies selected files and existing RAW XMP sidecars into JPEG / RAW subfolders. Original files remain untouched. Import the export folder in Lightroom Classic. Filename conflicts are reviewed before copying.',wraplength=470,justify='left'); label.pack(fill='x',pady=(0,14)); frame.bind('<Configure>',lambda e:label.configure(wraplength=max(200,e.width-12)))
        for title,fn in [('Copy selected files',lambda:self.file_action('copy','Both')),('Copy RAW only',lambda:self.file_action('copy','RAW')),('Export RAW ratings to XMP…',self.xmp)]: self.button(frame,title,lambda fn=fn:(win.destroy(),fn()),side='top',fill='x',pady=4)
    def xmp(self):
        if self.busy or not self.scan_valid: messagebox.showwarning('Rescan required','Compare folders and finish other operations first.'); return
        from xml.etree import ElementTree as ET
        rows=self.targets(); items=[r for r in rows if r.raw and r.rating>0]; todo=[r for r in items if not E.sidecar(r.raw)]
        if not todo: messagebox.showinfo('XMP','No rated RAW files without an existing XMP sidecar. Existing XMP files are never overwritten.'); return
        if not messagebox.askyesno('Create XMP',f'Create {len(todo)} new XMP rating sidecars next to original RAW files? Existing sidecars are skipped; this action is not in Undo.'): return
        n=0
        try:
            for r in todo:
                x=r.raw.with_suffix('.xmp'); content=f'<?xml version="1.0" encoding="UTF-8"?>\n<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="{r.rating}"/></rdf:RDF></x:xmpmeta>\n'; ET.fromstring(content)
                with x.open('x',encoding='utf-8') as f: f.write(content)
                n+=1
        except Exception as e: messagebox.showerror('XMP',f'{n} created before error: {e}'); return
        messagebox.showinfo('XMP',f'{n} rating sidecars created; {len(items)-len(todo)} existing sidecars skipped. In Lightroom Classic, import or use Metadata > Read Metadata from File if already cataloged.')
    def report(self):
        p=filedialog.asksaveasfilename(defaultextension='.csv',filetypes=[('CSV','*.csv')],initialfile='PhotoSync-report.csv');
        if not p: return
        with open(p,'w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f); w.writerow(['Filename','Status','JPEG path','RAW path','Rating','Favorite','Flag','Quality','Group','Recommended','Capture time','Checked']);
            for r in self.visible: w.writerow([r.name,r.status,r.jpg or '',r.raw or '',r.rating,r.favorite,r.flag,r.score,r.group or '',r.recommended,r.meta.get('Captured',''),r.id in self.checked])
        self.status.set(f'Exported {len(self.visible)} rows.')
    def queue_search(self):
        if self.search_job: self.after_cancel(self.search_job)
        self.search_job=self.after(180,self.run_search)
    def run_search(self): self.search_job=None; self.refresh(reset=True)
    def focus_search(self): self.search_entry.focus_set(); self.search_entry.select_range(0,'end'); return 'break'
    def folder_changed(self):
        self.scan_valid=False; self.status.set('Sources changed. Automatic comparison pending.' if self.auto_scan.get() else 'Sources changed. Click Compare folders.')
        if self.auto_scan.get(): self.schedule_auto()
    def key_action(self,e,fn):
        if self.key_ok(e): fn(); return 'break'
    def key_page(self,e,d):
        if self.key_ok(e): self.change_page(d); return 'break'
    def key_jump(self,e,last):
        if self.key_ok(e) and self.visible:
            i=len(self.visible)-1 if last else 0; self.select_photo(self.visible[i].id); self.reveal(self.visible[i].id); return 'break'
    def toggle_grid(self): self.grid_on.set(not self.grid_on.get()); self.redraw_preview()
    def toggle_clip(self): self.clip_on.set(not self.clip_on.get()); self.redraw_preview()
    def permanent_done(self,result,total):
        deleted,errors=result; msg=f'Permanently deleted {len(deleted):,} of {total:,} files.'
        if errors: self.text_window('Permanent deletion results',msg+'\n\n'+'\n\n'.join(errors))
        self.after_action(msg)
    def delete_dialog(self,explicit_rows=None):
        if self.busy: return
        if not self.scan_valid: messagebox.showwarning('Rescan required','Compare the current folders before deleting files.'); return
        rows=list(explicit_rows) if explicit_rows is not None else self.targets()
        if not rows: messagebox.showinfo('Delete','Check at least one photo or highlight a photo.'); return
        win=tk.Toplevel(self); win.title('Delete selected photos'); win.transient(self); win.configure(bg=BG); win.resizable(False,False); win.grab_set()
        body=ttk.Frame(win,padding=20); body.pack(fill='both',expand=True); ttk.Label(body,text=f'Delete {len(rows):,} photo records',style='Heading.TLabel').pack(anchor='w')
        hidden=0 if explicit_rows is not None else len(self.checked-{r.id for r in self.visible}); nj=sum(r.jpg is not None for r in rows); nr=sum(r.raw is not None for r in rows)
        ttk.Label(body,text=f'{nj:,} JPEG files • {nr:,} RAW files. {hidden:,} checked records outside current filter.\nQuarantine is recoverable; permanent deletion cannot be undone.',wraplength=480,justify='left').pack(anchor='w',pady=10)
        scope=tk.StringVar(value='Both' if nj and nr else 'JPEG' if nj else 'RAW')
        if nj and nr:
            if any(r.status=='Ambiguous' or r.id in self.conflict_ids for r in rows): scope.set('JPEG'); options=[('JPEG','JPEG only'),('RAW','RAW only')]; ttk.Label(body,text='Unresolved matches: select one format at a time.',style='Muted.TLabel').pack(anchor='w')
            else: options=[('Both','JPEG and RAW'),('JPEG','JPEG only'),('RAW','RAW only')]
            for value,label in options: ttk.Radiobutton(body,text=label,variable=scope,value=value).pack(anchor='w',pady=3)
        else: ttk.Label(body,text=f'{scope.get()} only • no format choice required').pack(anchor='w')
        row=ttk.Frame(body); row.pack(fill='x',pady=(12,0)); self.button(row,'Cancel',win.destroy,side='right'); self.button(row,'Delete permanently…',lambda:(win.destroy(),self.file_action('permanent',scope.get(),explicit_rows=explicit_rows)),'Permanent.TButton',side='right'); self.button(row,'Quarantine…',lambda:(win.destroy(),self.file_action('trash',scope.get(),explicit_rows=explicit_rows)),'Accent.TButton',side='right'); win.bind('<Escape>',lambda e:win.destroy())
    def quarantine_window(self):
        if self.busy: return
        if not self.scan_valid: messagebox.showinfo('Quarantine','Scan the current sources first.'); return
        roots=[Path(x).resolve() for x in self.loaded[:2] if x.strip()]
        def work():
            st=E.Store(self.store.base)
            try: return st.purge_targets(roots)
            finally: st.db.close()
        def done(targets):
            total=sum(o['after'][0] for o in targets); content=f'{len(targets):,} recoverable files • {total/1024**3:.2f} GiB\n\n'+'\n'.join(o['src'] for o in targets); win=self.text_window('Quarantine',content); bar=ttk.Frame(win,padding=8); bar.pack(fill='x'); self.button(bar,'Undo last batch',lambda:(win.destroy(),self.undo())); self.button(bar,'Empty quarantine…',lambda:(win.destroy(),self.purge()),'Permanent.TButton')
        self.start('Reading quarantine…',work,done)
    def duplicates(self):
        if not self.rows or not self.scan_valid or self.busy: return
        rows=self.rows[:]
        def work(): return E.exact_duplicates(rows,self.batch_progress('Checking duplicates'),self.cancel_event.is_set)
        def done(value):
            if value is None: self.status.set('Duplicate analysis canceled.'); return
            self.duplicate_groups,self.duplicate_errors=value; self.duplicate_paths={p for g in self.duplicate_groups for _,p in g}; ids={i for g in self.duplicate_groups for i,_ in g}
            for r in self.rows: r.duplicate=r.id in ids
            self.refresh(); self.status.set(f'{len(self.duplicate_groups)} exact duplicate groups; {len(self.duplicate_errors)} files could not be verified.'); lines=['EXACT DUPLICATES (SHA-256; review before deletion)']
            for n,g in enumerate(self.duplicate_groups,1): lines.extend([f'Group {n}',*(p for _,p in g),''])
            self.text_window('Exact duplicate report','\n'.join(lines+['Errors:',*self.duplicate_errors]))
        self.start('Finding exact duplicates…',work,done)
    def verify_matches(self):
        if self.busy or not self.scan_valid: return
        rows=[r for r in (self.targets() if self.checked else self.visible) if r.jpg and r.raw]
        if not rows: messagebox.showinfo('Verify pairs','No JPEG/RAW pairs in this selection.'); return
        if not messagebox.askyesno('Verify matches',f'Inspect EXIF and image fingerprints of {len(rows):,} pairs? RAW previews require rawpy. No files are changed. This can take time on SD cards.',parent=self): return
        def work():
            res=[]; progress=self.batch_progress('Verifying pairs')
            for i,r in enumerate(rows):
                if self.cancel_event.is_set(): return None
                try: value,conflict=E.verify_pair(r); res.append((r.id,value,conflict))
                except Exception as exc: res.append((r.id,str(exc),False))
                progress(i+1,len(rows))
            return res
        def done(res):
            if res is None: self.status.set('Verification canceled.'); return
            lines=['PAIR VERIFICATION • visual similarity is advisory, not proof of capture identity.']
            for rid,value,conflict in res:
                r=self.byid.get(rid)
                if not r: continue
                r.meta['Pair verification']=value
                if conflict: self.conflict_ids.add(rid)
                lines.append(f'{r.jpg} ↔ {r.raw}\n{value}\n')
            self.refresh(); self.status.set(f'{len(res)} pairs reviewed; {sum(x[2] for x in res)} EXIF conflicts.'); self.text_window('Pair verification','\n'.join(lines))
        self.start('Verifying image pairs…',work,done)
    def reconcile_view(self):
        if not self.current: return
        stem=self.current.path.stem.casefold(); rows=[r for r in self.rows if r.path.stem.casefold()==stem]
        if len(rows)<2: messagebox.showinfo('Reconcile','Select an unresolved repeated filename to compare its candidates.'); return
        Compare(self,rows, title='Reconcile repeated filenames')
    def text_window(self,title,content):
        win=tk.Toplevel(self); win.title(title); win.geometry('760x610'); win.configure(bg=BG); frame=ttk.Frame(win,padding=12); frame.pack(fill='both',expand=True); t=tk.Text(frame,wrap='word',bg=PANEL,fg=FG,insertbackground=FG,relief='flat',padx=12,pady=10,font=('Segoe UI',11)); sb=ttk.Scrollbar(frame,command=t.yview); t.configure(yscrollcommand=sb.set); sb.pack(side='right',fill='y'); t.pack(fill='both',expand=True); t.insert('1.0',content); t.configure(state='disabled'); win.bind('<Escape>',lambda e:win.destroy()); return win
    def scan_report(self):
        if not self.scan_info: messagebox.showinfo('Scan report','Compare folders first.'); return
        info=self.scan_info; lines=['SCAN INVENTORY','Recursive scan: '+('Yes' if info['recursive'] else 'No'),'Status: '+('Current' if self.scan_valid else 'Previous scan; rescan required'),'']
        for i,v in enumerate(info['sources'],1):
            lines.extend([f'SOURCE {i}',v['root'],f"Directories visited: {v['folders']:,}",f"Files discovered: {v['total']:,}",f"Recognized JPEG files: {v['jpeg']:,}",f"Recognized RAW files: {v['raw']:,}",f"Other file types: {v['total']-v['eligible']:,}",f"Skipped directories/links: {v['skipped_count']:,}",'Extension inventory:'])
            lines.extend(f'  {ext:16} {n:>8,}  '+('included (JPEG)' if ext in E.JPEG else 'included (RAW)' if ext in E.RAW else 'not included') for ext,n in v['extensions'].items()); lines.extend(['','Skipped paths (first 30):',*(v['skipped'] or ['None']),''])
        from collections import Counter
        counts=Counter(r.status for r in self.rows)
        lines.extend(['TOTAL ACROSS SOURCES',f"Recognized photo files: {info['eligible']:,} ({info['jpeg']:,} JPEG + {info['raw']:,} RAW)",f"Paired: {counts['Paired']:,} | JPEG only: {counts['JPEG only']:,} | RAW only: {counts['RAW only']:,} | Ambiguous: {counts['Ambiguous']:,}",f'{len(self.rows):,} review records (each pair is counted once).',f'{len(self.visible):,} match the current filter/search.', 'Both formats are included in every source. Select the card root or DCIM directory to include every camera folder. Quarantine, symlinks, junctions and system folders are deliberately skipped. Inaccessible directories cause the scan to stop rather than silently omit files.'])
        lines.extend(['','METADATA BACKEND',str(info.get('metadata_backend') or 'Built-in reader'),'','MATCH EVIDENCE (paired records only)',*(f'{k}: {n:,}' for k,n in Counter(r.match for r in self.rows if r.status=='Paired').items()),f'EXIF verification conflicts: {len(self.conflict_ids):,}',f'Exact duplicate groups (last analysis): {len(self.duplicate_groups):,}', 'Filename-only matches are proposed, not verified. Tools > Verify JPEG / RAW pairs can compare EXIF and visual fingerprints.']); lines.extend(['','CAMERA RATINGS & CAPTURE DATES',f'Embedded ratings found: {sum(r.camera_rating is not None for r in self.rows):,}',f'Embedded ratings 1–5: {sum(bool(r.camera_rating) for r in self.rows):,}',f'Local rating overrides: {sum(r.rating_source=="Local override" for r in self.rows):,}',f'Embedded rating masked by local override: {sum(r.camera_rating is not None and r.rating_source=="Local override" and r.rating!=r.camera_rating for r in self.rows):,}',f'Pairs with different embedded ratings: {sum(len({v for v,src in r.file_ratings.values() if v is not None})>1 for r in self.rows):,}',*(f'{fmt} files with rating detected: {sum(v is not None for r in self.rows for p,(v,src) in r.file_ratings.items() if Path(p).suffix.casefold() in formats):,}; rated 1–5: {sum(v is not None and v>0 for r in self.rows for p,(v,src) in r.file_ratings.items() if Path(p).suffix.casefold() in formats):,}' for fmt,formats in [('JPEG',E.JPEG),('RAW',E.RAW)]),f'Known capture dates: {sum(bool(r.captured) for r in self.rows):,}',*(f'{k} stars: {v:,}' for k,v in sorted(Counter(r.rating for r in self.rows).items()))]); content='\n'.join(lines); win=self.text_window('Scan report',content); bar=ttk.Frame(win,padding=8); bar.pack(fill='x'); self.button(bar,'Copy report',lambda:(self.clipboard_clear(),self.clipboard_append(content),self.status.set('Scan report copied to clipboard.'))); self.button(bar,'Save report…',lambda:self.save_scan_report(content))
    def save_scan_report(self,content):
        path=filedialog.asksaveasfilename(defaultextension='.txt',initialfile='PhotoSync-scan-report.txt',filetypes=[('Text report','*.txt')],parent=self)
        if path: Path(path).write_text(content,encoding='utf-8')
    def reimport_ratings(self):
        if self.busy or not self.scan_valid or not self.rows:
            messagebox.showinfo('Reimport camera ratings','Wait for a current folder scan first.',parent=self); return
        rows=[r for r in self.rows if r.id in self.checked] if self.checked else list(self.rows)
        count=sum(r.rating_source=='Local override' for r in rows)
        scope='checked records (including hidden checks)' if self.checked else 'all records in the loaded folders'
        if not messagebox.askyesno('Reimport camera ratings',f'Read embedded ratings again for {len(rows):,} {scope}? This discards {count:,} local rating overrides in that scope, including intentional 0-star ratings. Favorites, flags and original files are unchanged. This cannot be undone.',parent=self): return
        self.store.clear_rating_overrides(rows); self.scan()
    def commands(self):
        return [('Compare folders','F5',self.scan),('Scan inventory report','Ctrl+Shift+D',self.scan_report),('Search photos','Ctrl+F',self.focus_search),('Select all filtered','Ctrl+A',self.toggle_all),('Clear checked selection','Ctrl+Shift+A',self.clear_checks),('Select outliers','',self.select_outliers),('Delete selected photos','Delete',self.delete_dialog),('Batch rename prefix suffix','',lambda:self.file_action('rename')),('Move selected photos','',lambda:self.file_action('move')),('Copy / Lightroom export / XMP','',self.export_dialog),('Undo file operation','Ctrl+Z',self.undo),('Quarantine inventory','',self.quarantine_window),('Full-size image viewer','Enter',self.full),('Open in Explorer','',self.explorer),('Open in default photo editor','',self.open_current),('Analyze similar photos / bursts','',self.analysis),('Compare group','',self.compare),('Histogram and color breakdown','H / Ctrl+Shift+H',self.histogram_window),('Rule of thirds grid','G',self.toggle_grid),('Highlight and shadow clipping overlay','J',self.toggle_clip),('Export CSV report','',self.report),('Keyboard shortcuts','',self.shortcuts),('User guide','F1',self.help),('About PhotoSync Studio','',self.about),('Preferences','',self.preferences),('Find exact duplicates','',self.duplicates),('Reconcile matching filenames','',self.reconcile_view),('Rating filter','',self.rating_dialog),('Verify JPEG / RAW pairs','',self.verify_matches),('Capture date range','',self.date_dialog),('Switch JPEG / RAW preview','',self.switch_format),('Reimport camera ratings…','',self.reimport_ratings),('Camera metadata setup…','',self.metadata_help),('Import and upload','',lambda:self.immich.show('import')),('Immich library','',lambda:self.immich.show('library')),('Upload selected photos to Immich','',lambda:self.immich.upload_selected()),('Immich settings','',lambda:self.immich.settings()),('Check for updates…','',lambda:self.updater.check())]
    def build_menu(self):
        menu=tk.Menu(self); self.configure(menu=menu)
        commands=self.commands(); extras={'File':[('Preferences…','',self.preferences)],'View':[('Switch list / tiles','',lambda:(self.view_mode.set('Tiles' if self.view_mode.get()=='List' else 'List'),self.switch_view())),('Rating filter…','',self.rating_dialog),('Capture date range…','',self.date_dialog),('Switch JPEG / RAW preview','',self.switch_format)],'Tools':[('Find exact duplicates','',self.duplicates),('Reconcile matching filenames','',self.reconcile_view),('Verify JPEG / RAW pairs','',self.verify_matches),('Reimport camera ratings…','',self.reimport_ratings)],'Help':[('Search all commands…','Ctrl+K',self.command_palette),('Camera metadata setup…','',self.metadata_help)]}
        for name,items in [('File',[0,6,7,8,9,10,11,20]),('View',[2,3,4,5,12,13,14,17,18,19]),('Tools',[15,16]),('Immich',[-5,-4,-3,-2]),('Help',[1,21,22,23,-1])]:
            sub=tk.Menu(menu,tearoff=False); menu.add_cascade(label=name,menu=sub)
            for label,key,fn in [commands[i] for i in items]+extras.get(name,[]): sub.add_command(label=label,accelerator=key,command=fn)
    def command_palette(self):
        win=tk.Toplevel(self); win.title('Find a command'); win.geometry('650x480'); win.transient(self); win.configure(bg=BG); frame=ttk.Frame(win,padding=15); frame.pack(fill='both',expand=True); ttk.Label(frame,text='Search commands and help',style='Heading.TLabel').pack(anchor='w'); var=tk.StringVar(); entry=ttk.Entry(frame,textvariable=var); entry.pack(fill='x',pady=10); lb=tk.Listbox(frame,bg=PANEL,fg=FG,selectbackground=BLUE,relief='flat',font=('Segoe UI',11),activestyle='none'); lb.pack(fill='both',expand=True); matches=[]
        def update(*_):
            matches[:]=[c for c in self.commands() if E.fuzzy_match(var.get(),c[:2])]; lb.delete(0,'end')
            for label,key,_ in matches: lb.insert('end',label+('    •    '+key if key else ''))
            if matches: lb.selection_set(0)
        def run(e=None):
            selected=lb.curselection(); i=selected[0] if selected else 0
            if matches: fn=matches[i][2]; win.destroy(); self.after_idle(fn)
        def down(e): lb.focus_set(); return 'break'
        var.trace_add('write',update); update(); entry.focus_set(); entry.bind('<Down>',down); entry.bind('<Return>',run); lb.bind('<Double-1>',run); lb.bind('<Return>',run); win.bind('<Escape>',lambda e:win.destroy())
    def shortcuts(self):
        self.text_window('Keyboard shortcuts','NAVIGATION\nLeft / Right    Previous / next photo\nHome / End    First / last photo\nPage Up / Down    Previous / next viewport\nEnter    Full-size viewer\nF11    Fullscreen (viewer)\nEscape    Close viewer/dialog\n\nSELECTION & CULLING\nSpace    Toggle selected checks\nCtrl+click    Add/remove highlighted photo\nShift+click    Highlight a range\nClick checkbox on a highlighted photo    Toggle all highlighted checks\nCtrl+A    Toggle all filtered photos\nCtrl+Shift+A    Clear all checks\n0–5    Star rating\nP    Pick\nX    Reject\nF    Favorite\nDelete    Review delete (choose scope)\nCtrl+Z    Undo file batch\n\nTOOLS\nCtrl+F    Search photos\nCtrl+K    Search commands\nF1    Help\nF5    Compare folders\nCtrl+Shift+D    Scan report\nH / Ctrl+Shift+H    Histogram\nG    Rule-of-thirds grid\nJ    Clipping overlay')
    def help(self):
        try: import re; content=re.sub(r'<[^>]+>','',(ASSETS/'README.md').read_text(encoding='utf-8')).strip()+'\n\n'+(ASSETS/'docs/USER_GUIDE.md').read_text(encoding='utf-8')
        except OSError: content='Choose one or two source folders, compare, check photos, and choose a file operation. Use Ctrl+K to search commands, and Help > Keyboard shortcuts.'
        self.text_window('PhotoSync Studio • User guide',content)
    def metadata_help(self):
        win=self.text_window('Extended camera metadata', 'Detected backend: '+str(E.exiftool_path() or 'Built-in EXIF/XMP/Sony reader')+'\n\nFor Canon, Fujifilm, Nikon, Sony and other manufacturer MakerNotes, install ExifTool using Install Camera Metadata.bat or download the official Windows package. Restart PhotoSync and press F5. The official portable package can be placed in a tools folder next to app.py or PhotoSyncStudio.exe; rename exiftool(-k).exe to exiftool.exe and retain its companion exiftool_files directory. The optional backend only reads metadata; it does not edit originals.')
        import webbrowser
        bar=ttk.Frame(win,padding=8); bar.pack(fill='x'); self.button(bar,'Official ExifTool downloads',lambda:webbrowser.open('https://exiftool.org/install.html'))
    def about(self):
        messagebox.showinfo('About PhotoSync Studio',f'PhotoSync Studio {VERSION}\nMixed-source photo management and culling\n\nImport, cull, and sync to your own Immich server\nPython / Tk / Pillow / NumPy / optional LibRaw\n\nQuality recommendations and histograms are preview-based, not calibrated RAW measurements.\nStart with backed-up files.',parent=self)
    def histogram_window(self):
        if getattr(self,'hist_win',None) and self.hist_win.winfo_exists(): self.hist_win.lift(); return
        self.hist_win=tk.Toplevel(self); self.hist_win.title('Histogram & color analysis'); self.hist_win.geometry('660x470'); self.hist_win.configure(bg=BG); frame=ttk.Frame(self.hist_win,padding=12); frame.pack(fill='both',expand=True); self.hist_title=tk.StringVar(); ttk.Label(frame,textvariable=self.hist_title,style='Heading.TLabel').pack(fill='x'); bar=ttk.Frame(frame); bar.pack(fill='x',pady=6)
        for mode in ('RGB','Luminance','Red','Green','Blue'): ttk.Radiobutton(bar,text=mode,value=mode,variable=self.hist_mode,command=self.update_hist_window).pack(side='left',padx=5)
        ttk.Checkbutton(bar,text='Log scale',variable=self.hist_log,command=self.update_hist_window).pack(side='right'); self.hist_canvas=tk.Canvas(frame,bg='#10141c',height=180,highlightthickness=0); self.hist_canvas.pack(fill='both',expand=True); self.hist_canvas.bind('<Configure>',lambda e:self.update_hist_window()); self.palette_canvas=tk.Canvas(frame,height=55,bg=PANEL,highlightthickness=0); self.palette_canvas.pack(fill='x',pady=8); self.palette_canvas.bind('<Configure>',lambda e:self.update_hist_window()); self.hist_label=tk.StringVar(); ttk.Label(frame,textvariable=self.hist_label,wraplength=530,justify='left').pack(fill='x'); controls=ttk.Frame(frame); controls.pack(fill='x',pady=6); ttk.Checkbutton(controls,text='Clipping overlay on preview',variable=self.clip_on,command=self.redraw_preview).pack(side='left'); ttk.Checkbutton(controls,text='Rule-of-thirds grid',variable=self.grid_on,command=self.redraw_preview).pack(side='left',padx=10); ttk.Checkbutton(frame,text='Pin histogram over image preview',variable=self.pin_hist,command=self.redraw_preview).pack(anchor='w'); self.hist_win.bind('<Escape>',lambda e:self.hist_win.destroy()); self.update_hist_window()
    def update_hist_window(self):
        if self.pin_hist.get(): self.redraw_preview()
        if not getattr(self,'hist_win',None) or not self.hist_win.winfo_exists(): return
        c=self.hist_canvas; p=self.palette_canvas; c.delete('all'); p.delete('all'); self.hist_title.set(self.current.name if self.current else 'No photo selected')
        if not self.tonal: self.hist_label.set('Select an image to see its tonal distribution.'); return
        t=self.tonal; w=max(50,c.winfo_width()); h=max(50,c.winfo_height()); left=14; bottom=h-20; width=w-28; height=max(1,bottom-10)
        modes={'RGB':[0,1,2],'Red':[0],'Green':[1],'Blue':[2],'Luminance':[3]}; inds=modes[self.hist_mode.get()]; colors=['#ff747b','#69dd91','#72a8ff','#e4e9ee']; maximum=max(1,max(max(t['hist'][i]) for i in inds))
        for f in (0,.25,.5,.75,1):
            x=left+width*f; c.create_line(x,10,x,bottom,fill='#303b48'); c.create_text(x,bottom+10,text=str(round(255*f)),fill=MUTED,font=('Segoe UI',8))
        import math
        transform=(lambda n:math.log1p(n)) if self.hist_log.get() else (lambda n:n)
        maximum=max(1,transform(maximum)); chart=Image.new('RGB',(w,h),'#10141c')
        d=ImageDraw.Draw(chart)
        for f in (0,.25,.5,.75,1):
            x=int(left+width*f); d.line((x,10,x,bottom),fill='#28323f'); d.line((left,int(10+height*f),w-left,int(10+height*f)),fill='#232c38')
        for i in inds:
            points=[(int(left+width*k/255),int(bottom-height*transform(n)/maximum)) for k,n in enumerate(t['hist'][i])]; layer=Image.new('RGBA',(w,h)); d=ImageDraw.Draw(layer); d.polygon([(left,bottom),*points,(w-left,bottom)],fill=colors[i]+'55'); d.line(points,fill=colors[i]+'e0',width=2); chart=Image.alpha_composite(chart.convert('RGBA'),layer).convert('RGB')
        self.hist_img=ImageTk.PhotoImage(chart); c.create_image(0,0,anchor='nw',image=self.hist_img)
        for f in (0,.25,.5,.75,1): c.create_text(left+width*f,bottom+10,text=str(round(255*f)),fill=MUTED,font=('Segoe UI',8))
        pw=max(50,p.winfo_width()); x=0
        for rgb,share in t['palette']:
            span=pw*share/100; color='#%02x%02x%02x'%rgb; p.create_rectangle(x,0,x+span,32,fill=color,outline='');
            if span>40: p.create_text(x+span/2,43,text=f'{share:.0f}%',fill=FG,font=('Segoe UI',9))
            x+=span
        self.hist_label.set(f"Near-black luma: {t['shadow']:.2f}%   •   Near-white luma: {t['highlight']:.2f}%   •   Any RGB high: {t['channel_clip']:.2f}%\nMean luminance: {t['mean']:.1f}/255   |   Preview sample, not sensor RAW values. Red = highlights; blue = shadows in overlay.")
    def trim_disk_cache(self):
        try:
            items=[]
            for p in self.thumb_disk.glob('*.jpg'):
                try: st=p.stat(); items.append((st.st_mtime_ns,st.st_size,p))
                except OSError: pass
            total=sum(x[1] for x in items)
            for _,size,p in sorted(items):
                if total<=512*1024**2: break
                try: p.unlink(); total-=size
                except OSError: pass
        except OSError: pass
    def draw_hist_overlay(self):
        c=self.preview; w=min(210,max(80,c.winfo_width()//2)); h=min(112,max(45,c.winfo_height()//3)); x=c.winfo_width()-w-8; y=8
        if x<0: return
        c.create_rectangle(x,y,x+w,y+h,fill='#10141c',outline='#536174'); hist=self.tonal['hist']; inds={'RGB':[0,1,2],'Red':[0],'Green':[1],'Blue':[2],'Luminance':[3]}[self.hist_mode.get()]; colors=['#ff747b','#69dd91','#72a8ff','#e4e9ee']; import math
        transform=math.log1p if self.hist_log.get() else lambda n:n; maximum=max(1,max(transform(max(hist[i])) for i in inds)); c.create_text(x+7,y+5,anchor='nw',text='HISTOGRAM',fill=MUTED,font=('Segoe UI',8))
        for i in inds:
            coords=[]
            for k,n in enumerate(hist[i]): coords.extend((x+5+(w-10)*k/255,y+h-5-(h-23)*transform(n)/maximum))
            c.create_line(*coords,fill=colors[i],width=1)
    def request_close(self):
        tray=getattr(self,'tray',None)
        if tray: tray.request_close()
        else: self.close()
    def close(self):
        if self.busy: messagebox.showwarning('Busy','Wait for the current operation to finish (or cancel analysis).'); return
        if not self.immich.close(): return
        self.save_settings()
        for job in self.tk.splitlist(self.tk.call('after','info')):
            try: self.after_cancel(job)
            except tk.TclError: pass
        self.pool.shutdown(wait=False,cancel_futures=True); self.preview_pool.shutdown(wait=False,cancel_futures=True); self.store.db.close(); self.destroy()

class Viewer(tk.Toplevel):
    def __init__(self,app,row,fmt=None):
        super().__init__(app); self.app=app; self.row=row; self.title(row.name+' • full view'); self.configure(bg=BG); self.geometry('1150x790'); self.scale=None; self.im=None; self.token=0; self.fullscreen=False; self.format=fmt if (fmt=='RAW' and row.raw) or (fmt=='JPEG' and row.jpg) else 'JPEG' if row.jpg else 'RAW'
        bar=ttk.Frame(self,padding=6); bar.pack(fill='x'); app.button(bar,'Fit',lambda:self.zoom(None)); app.button(bar,'100%',lambda:self.zoom(1)); app.button(bar,'−',lambda:self.zoom((self.scale or self.fit_scale())/1.3)); app.button(bar,'+',lambda:self.zoom((self.scale or self.fit_scale())*1.3)); app.button(bar,'Fullscreen',self.toggle_full); app.button(bar,'Close',self.destroy,side='right'); self.switch=app.button(bar,'View RAW' if self.format=='JPEG' else 'View JPEG',self.switch_format); self.switch.configure(state='normal' if row.jpg and row.raw else 'disabled'); self.label=ttk.Label(bar,text='Loading…'); self.label.pack(side='left',padx=10)
        box=ttk.Frame(self); box.pack(fill='both',expand=True); self.canvas=tk.Canvas(box,bg='#10141c',highlightthickness=0); sy=ttk.Scrollbar(box,orient='vertical',command=lambda *a:self.scroll('y',*a)); sx=ttk.Scrollbar(box,orient='horizontal',command=lambda *a:self.scroll('x',*a)); self.canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set); box.rowconfigure(0,weight=1); box.columnconfigure(0,weight=1); self.canvas.grid(row=0,column=0,sticky='nsew'); self.heart_button=tk.Canvas(box,width=119,height=34,bg='#10141c',highlightthickness=0,cursor='hand2'); self.heart_button.place(x=7,y=7); self.heart_button.bind('<Button-1>',lambda e:self.app.set_favorite(self.row.id) if e.x<34 else None); self.sync_heart(); sy.grid(row=0,column=1,sticky='ns'); sx.grid(row=1,column=0,sticky='ew'); self.canvas.bind('<Configure>',lambda e:self.draw() if self.scale is None else None); self.canvas.bind('<ButtonPress-1>',lambda e:self.canvas.scan_mark(e.x,e.y)); self.canvas.bind('<B1-Motion>',lambda e:self.canvas.scan_dragto(e.x,e.y,gain=1)); self.canvas.bind('<MouseWheel>',lambda e:self.zoom((self.scale or self.fit_scale())*(1.2 if e.delta>0 else 1/1.2))); self.bind('<Escape>',lambda e:self.destroy()); self.bind('<F11>',lambda e:self.toggle_full()); self.q=queue.Queue(); self.start_load(); self.check_job=self.after(70,self.check)
    def sync_heart(self):
        self.heart_button.delete('all'); self.app.draw_heart(self.heart_button,17,17,self.row.favorite,size=30); self.app.draw_stars(self.heart_button,39,17,self.row.rating,12,'viewer-rating')
    def scroll(self,axis,*args):
        getattr(self.canvas,axis+'view')(*args)
        if self.im and (self.scale or self.fit_scale())**2*self.im.width*self.im.height>30_000_000: self.draw()
    def switch_format(self):
        self.format='RAW' if self.format=='JPEG' else 'JPEG'; self.switch.configure(text='View RAW' if self.format=='JPEG' else 'View JPEG'); self.start_load()
    def start_load(self):
        self.token+=1; token=self.token; path=self.row.raw if self.format=='RAW' else self.row.jpg; self.label.configure(text='Loading '+self.format+'…'); self.im=None; self.canvas.delete('all'); threading.Thread(target=self.load,args=(token,path),daemon=True).start()
    def load(self,token,path):
        try: self.q.put((token,E.image_open(path),None))
        except Exception as e:self.q.put((token,None,str(e)))
    def check(self):
        try:
            while True:
                token,im,err=self.q.get_nowait()
                if token!=self.token: continue
                self.im=im
                if err: self.label.configure(text=err)
                else: self.draw()
        except queue.Empty: pass
        self.check_job=self.after(70,self.check)
    def destroy(self):
        if getattr(self,'check_job',None):
            try: self.after_cancel(self.check_job)
            except tk.TclError: pass
        super().destroy()
    def fit_scale(self): return min(self.canvas.winfo_width()/self.im.width,self.canvas.winfo_height()/self.im.height,1) if self.im else 1
    def zoom(self,s): self.scale=None if s is None else min(2,max(.04,s)); self.draw()
    def toggle_full(self): self.fullscreen=not self.fullscreen; self.attributes('-fullscreen',self.fullscreen)
    def draw(self):
        if self.im is None: return
        s=self.scale or self.fit_scale(); w,h=max(1,int(self.im.width*s)),max(1,int(self.im.height*s)); self.canvas.delete('all'); self.canvas.bind('<B1-Motion>',lambda e:self.canvas.scan_dragto(e.x,e.y,gain=1))
        # For very large frames, render a viewport-sized crop rather than a huge Tk bitmap.
        if w*h>30_000_000:
            self.draw_tiled(s,w,h); return
        im=self.im.resize((w,h),Image.Resampling.LANCZOS) if s!=1 else self.im; self.tkimg=ImageTk.PhotoImage(im); self.canvas.create_image(max(0,(self.canvas.winfo_width()-w)//2),max(0,(self.canvas.winfo_height()-h)//2),image=self.tkimg,anchor='nw'); self.canvas.configure(scrollregion=(0,0,max(w,self.canvas.winfo_width()),max(h,self.canvas.winfo_height()))); self.label.configure(text=f'{self.im.width} × {self.im.height}  •  {s*100:.0f}%  •  {self.format}'+(' embedded / rendered preview' if self.format=='RAW' else ''))
    def draw_tiled(self,s,w,h):
        # A 100% pixel inspection is available by dragging; use a tiled virtual canvas.
        self.canvas.configure(scrollregion=(0,0,w,h)); cw,ch=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height()); x=max(0,int(self.canvas.canvasx(0))); y=max(0,int(self.canvas.canvasy(0))); x=min(x,max(0,w-cw)); y=min(y,max(0,h-ch)); crop=self.im.crop((int(x/s),int(y/s),min(self.im.width,int((x+cw)/s)+1),min(self.im.height,int((y+ch)/s)+1))); crop=crop.resize((max(1,int(crop.width*s)),max(1,int(crop.height*s))),Image.Resampling.LANCZOS); self.tkimg=ImageTk.PhotoImage(crop); self.canvas.create_image(x,y,image=self.tkimg,anchor='nw'); self.label.configure(text=f'{self.im.width} × {self.im.height}  •  {s*100:.0f}%  •  {self.format}'+(' embedded / rendered preview' if self.format=='RAW' else '')); self.canvas.bind('<B1-Motion>',lambda e:(self.canvas.scan_dragto(e.x,e.y,gain=1),self.draw()));

class Compare(tk.Toplevel):
    def __init__(self,app,rows,title='Compare similar photos'):
        super().__init__(app); self.app=app; self.rows=rows; self.title(title); self.geometry('1200x720'); self.configure(bg=BG); self.page=0; self.images=[]; self.bar=ttk.Frame(self,padding=10); self.bar.pack(fill='x'); app.button(self.bar,'‹ Previous pair',lambda:self.change(-1)); app.button(self.bar,'Next pair ›',lambda:self.change(1)); self.label=ttk.Label(self.bar); self.label.pack(side='left',padx=10); self.body=ttk.Frame(self,padding=10); self.body.pack(fill='both',expand=True); self.draw()
    def change(self,d): self.page=max(0,min((len(self.rows)-1)//2,self.page+d)); self.draw()
    def draw(self):
        for w in self.body.winfo_children(): w.destroy()
        self.images=[]; self.label.configure(text=f'{len(self.rows)} photos • page {self.page+1}/{(len(self.rows)+1)//2} • ordered by technical quality');
        for r in self.rows[self.page*2:self.page*2+2]:
            p=ttk.Frame(self.body,style='Panel.TFrame',padding=12); p.pack(side='left',fill='both',expand=True,padx=4); ttk.Label(p,text=r.name+('  ★ RECOMMENDED' if r.recommended else ''),style='Panel.TLabel').pack(fill='x'); ttk.Label(p,text=str(r.path.parent)+'  •  '+r.status,style='Panel.TLabel',wraplength=430).pack(fill='x');
            try:
                im=E.image_open(r.path,(525,460)); t=ImageTk.PhotoImage(im); self.images.append(t); l=ttk.Label(p,image=t,style='Panel.TLabel'); l.pack(expand=True); l.bind('<Button-1>',lambda e,r=r:Viewer(self.app,r))
            except Exception as e: ttk.Label(p,text=str(e),wraplength=400).pack(expand=True)
            ttk.Label(p,text=f'Quality: {r.score if r.score is not None else "—"}   Rating: {r.rating}/5   {"♥ Favorite" if r.favorite else ""}  {r.flag}',style='Panel.TLabel').pack(); b=ttk.Frame(p,style='Panel.TFrame'); b.pack(pady=8); self.app.button(b,'Favorite',lambda r=r:self.mark(r,'favorite')); self.app.button(b,'Pick',lambda r=r:self.mark(r,'pick')); self.app.button(b,'Reject',lambda r=r:self.mark(r,'reject')); self.app.button(b,'Check / uncheck',lambda r=r:self.app.toggle(r.id));
            for i in range(6): self.app.button(b,str(i),lambda r=r,i=i:self.mark(r,i),padx=1)
    def mark(self,r,kind):
        if self.app.byid.get(r.id) is not r: messagebox.showwarning('Source changed','Close this comparison and reopen it after rescanning.'); return
        if kind=='favorite':
            for other in self.rows:
                if other.id!=r.id and other.favorite and r.group and other.group==r.group: other.favorite=False; self.app.store.mark(other,other.rating_source=='Local override')
            r.favorite=not r.favorite
        elif kind=='pick':r.flag='Pick'
        elif kind=='reject':r.flag='Reject'
        else:r.rating=kind; r.rating_source='Local override'
        self.app.store.mark(r,r.rating_source=='Local override'); self.app.refresh(); self.draw()

if __name__=='__main__':
    import multiprocessing; multiprocessing.freeze_support()  # The duplicate check runs in a child process.
    Studio().mainloop()
