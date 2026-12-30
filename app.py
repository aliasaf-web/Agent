#!/usr/bin/python3
import json
import os
from pathlib import Path
import threading
from urllib.error import URLError, HTTPError

import gi
gi.require_version('Gtk','4.0')
gi.require_version('Adw','1')
from gi.repository import Adw, Gtk, GLib, Pango
import engine

CONFIG = Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')/'aliasaf-agent'/'settings.json'


def padded(widget, n=16):
    for side in ('top','bottom','start','end'):
        getattr(widget,'set_margin_'+side)(n)
    return widget


def label(text, style=None):
    w = Gtk.Label(label=text.replace('\x00','�'), xalign=0, wrap=True,
                  wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True)
    if style:
        w.add_css_class(style)
    return w


class Agent(Adw.Application):
    def do_activate(self):
        if self.get_active_window():
            self.get_active_window().present()
            return
        self.history = []
        self.job = None
        try:
            saved = json.loads(CONFIG.read_text())
            if not isinstance(saved,dict):
                saved = {}
        except (OSError, ValueError):
            saved = {}
        self.root = Path.home()
        self.win = Adw.ApplicationWindow(application=self,title='Agent',
                                         default_width=760,default_height=740)
        self.win.connect('close-request', self.closing)
        view = Adw.ToolbarView()
        self.win.set_content(view)
        bar = Adw.HeaderBar()
        self.new = Gtk.Button(icon_name='document-new-symbolic',tooltip_text='New conversation')
        self.new.connect('clicked',self.clear)
        bar.pack_start(self.new)
        self.settings = Gtk.ToggleButton(icon_name='preferences-system-symbolic',
                                         tooltip_text='Model settings', active=not saved)
        bar.pack_end(self.settings)
        view.add_top_bar(bar)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        view.set_content(Adw.Clamp(maximum_size=760,child=padded(body,14)))
        group = Adw.PreferencesGroup()
        self.base = Adw.EntryRow(title='API base URL',text=saved.get('url','http://localhost:11434/v1'))
        self.model = Adw.EntryRow(title='Model',text=saved.get('model','llama3.2'))
        self.key = Adw.PasswordEntryRow(title='API key · optional, this session only')
        self.base.connect('changed',lambda *_: self.key.set_text(''))
        for row in (self.base,self.model,self.key):
            group.add(row)
        self.settings.bind_property('active',group,'visible',2)
        body.append(group)
        self.folder = Gtk.Button(tooltip_text='Choose workspace')
        self.folder.set_child(Adw.ButtonContent(icon_name='folder-open-symbolic',label=str(self.root)))
        self.folder.get_child().set_can_shrink(True)
        self.folder.connect('clicked',self.choose)
        body.append(self.folder)
        self.scroll = Gtk.ScrolledWindow(vexpand=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        body.append(self.scroll)
        self.clear()
        self.status = Gtk.Label(label='Ready',css_classes=['dim-label'],ellipsize=Pango.EllipsizeMode.END)
        body.append(self.status)
        line = Gtk.Box(spacing=8)
        self.entry = Gtk.Entry(placeholder_text='Ask a question or describe a task…',hexpand=True)
        self.entry.connect('activate',self.send)
        line.append(self.entry)
        self.button = Gtk.Button(icon_name='go-up-symbolic',tooltip_text='Send',css_classes=['suggested-action'])
        self.button.connect('clicked',self.send)
        line.append(self.button)
        body.append(line)
        self.win.present()
        self.entry.grab_focus()

    def clear(self,*_):
        self.history.clear()
        self.log = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14)
        self.welcome = Adw.StatusPage(icon_name='io.github.aliasaf_web.Agent',
                    title='What can I help with?',vexpand=True,
                    description='Try “List the files in this folder.”\nYou review each action before it runs.')
        self.log.append(self.welcome)
        self.scroll.set_child(self.log)

    def choose(self,*_):
        def selected(dialog,res):
            try:
                path = dialog.select_folder_finish(res).get_path()
            except GLib.Error:
                return
            if path and not self.job:
                self.root = Path(path).resolve()
                self.folder.get_child().set_label(str(self.root))
                self.clear()
        Gtk.FileDialog(title='Choose a local workspace').select_folder(self.win,None,selected)

    def add(self,title,text):
        self.welcome.set_visible(False)
        block = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5)
        block.append(label(title,'accent' if title=='You' else 'heading'))
        block.append(label(text))
        self.log.append(padded(block,8))
        def bottom():
            adj = self.scroll.get_vadjustment()
            adj.set_value(adj.get_upper()-adj.get_page_size())
            return False
        GLib.timeout_add(60,bottom)

    def closing(self,*_):
        if self.job:
            self.job.set()
        self.job = None
        return False

    def busy(self,state):
        for widget in (self.folder,self.new,self.settings,self.base,self.model,self.key,self.entry):
            widget.set_sensitive(not state)
        self.button.set_icon_name('media-playback-stop-symbolic' if state else 'go-up-symbolic')
        self.button.set_tooltip_text('Stop' if state else 'Send')
        self.status.set_label('Working…' if state else 'Ready')
        if not state:
            self.entry.grab_focus()

    def review(self,task,decision,job,base):
        if self.job is not job:
            return
        action = task['action']
        notice = 'The result will be sent to '+base+'.'
        if action == 'shell':
            notice = 'This command runs with your full user permissions, including outside the folder. '+notice
        elif action == 'search':
            notice = 'DuckDuckGo will receive this query. '+notice
        dialog = Adw.AlertDialog.new('Allow '+action+'?',notice)
        preview = json.dumps(task,indent=2,ensure_ascii=True)
        box = Gtk.ScrolledWindow(min_content_height=140,max_content_height=320,
                                 propagate_natural_height=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        box.set_child(label(str(self.root)+'\n'+preview,'monospace'))
        dialog.set_extra_child(box)
        dialog.add_response('cancel','Cancel')
        dialog.add_response('allow','Allow once')
        dialog.set_close_response('cancel')
        dialog.set_default_response('cancel')
        if action in ('shell','create'):
            dialog.set_response_appearance('allow',Adw.ResponseAppearance.DESTRUCTIVE)
        def answered(widget,response):
            decision.append(response=='allow')
        dialog.connect('response',answered)
        dialog.present(self.win)

    def send(self,*_):
        if self.job:
            self.closing()
            self.busy(False)
            self.add('Stopped','No further steps will run. Completed changes remain.')
            return
        prompt = self.entry.get_text().strip()
        if not prompt:
            return
        base,model,key = [row.get_text().strip() for row in (self.base,self.model,self.key)]
        if not model or not base:
            self.settings.set_active(True)
            self.status.set_label('Enter the base URL and model.')
            return
        if self.history and base != self.previous:
            self.clear()
        self.previous = base
        if '?' not in base and '@' not in base:
            try:
                CONFIG.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                CONFIG.write_text(json.dumps(dict(url=base,model=model)))
            except OSError:
                self.add('Settings','Unable to save model settings.')
        self.entry.set_text('')
        self.add('You',prompt)
        self.job = job = threading.Event()
        self.busy(True)
        root = self.root
        history = self.history+[dict(role='user',content=prompt)]

        def approve(task):
            decision = []
            GLib.idle_add(self.review,task,decision,job,base)
            while not decision:
                if job.wait(.1):
                    return False
            return decision[0]

        def show(title,text):
            def update():
                if self.job is job:
                    self.add(title,text)
            GLib.idle_add(update)

        def finish(answer):
            if self.job is job:
                if answer:
                    self.history = (history+[dict(role='assistant',content=answer)])[-10:]
                self.job = None
                self.busy(False)

        def worker():
            answer = None
            try:
                answer = engine.run(lambda m:engine.chat(base,model,key,m),history,root,approve,show,job)
            except HTTPError as e:
                show('Provider error',f'HTTP {e.code}. Check the URL, model name and API key.')
            except URLError:
                show('Connection failed','Check model settings. For local use, start Ollama and install the selected model.')
            except Exception as e:
                show('Request failed',str(e))
            finally:
                GLib.idle_add(finish,answer)
        threading.Thread(target=worker,daemon=True).start()


if __name__ == '__main__':
    Agent(application_id='io.github.aliasaf_web.Agent').run()
