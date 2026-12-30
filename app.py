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
from urllib.parse import urlsplit
import engine
import actions
import storage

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
        self.previous = ''
        self.root = Path.home().resolve()
        if isinstance(saved.get('folder'),str) and Path(saved['folder']).is_absolute() and Path(saved['folder']).is_dir():
            self.root = Path(saved['folder']).resolve()
        self.places = {}
        for name in actions.PLACES:
            key = 'DIRECTORY_'+('DOWNLOAD' if name=='Downloads' else name.upper())
            folder = GLib.get_user_special_dir(getattr(GLib.UserDirectory,key))
            place = Path(folder or Path.home()/name).resolve()
            self.places[name] = place if place != self.root else self.root/name
        self.win = Adw.ApplicationWindow(application=self,title='Agent',
                                         default_width=760,default_height=740)
        self.win.connect('close-request', self.closing)
        view = Adw.ToolbarView()
        self.win.set_content(view)
        bar = Adw.HeaderBar()
        self.new = Gtk.Button(icon_name='document-new-symbolic',tooltip_text='New conversation')
        self.new.connect('clicked',self.clear)
        bar.pack_start(self.new)
        self.saved = Gtk.Button(icon_name='document-open-symbolic',tooltip_text='Saved chats and profiles')
        self.saved.connect('clicked',self.library)
        bar.pack_start(self.saved)
        self.controls = Gtk.Button(icon_name='view-more-symbolic',tooltip_text='Tools and approvals')
        self.controls.connect('clicked',self.preferences)
        bar.pack_end(self.controls)
        self.settings = Gtk.ToggleButton(icon_name='preferences-system-symbolic',
                                         tooltip_text='Model settings', active=not saved.get('model'))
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
        self.mode = Gtk.DropDown.new_from_strings(['Auto','Web','News'])
        self.mode.set_tooltip_text('Auto, direct web search or news by topic')
        line.append(self.mode)
        self.entry = Gtk.Entry(placeholder_text='Ask a question or describe a task…',hexpand=True)
        self.entry.connect('activate',self.send)
        line.append(self.entry)
        self.button = Gtk.Button(icon_name='go-up-symbolic',tooltip_text='Send',css_classes=['suggested-action'])
        self.button.connect('clicked',self.send)
        line.append(self.button)
        body.append(line)
        self.win.present()
        self.entry.grab_focus()

    def save_item(self,kind):
        try:
            if kind == 'profiles':
                data = storage.profile(self.base.get_text().strip(),self.model.get_text().strip())
            else:
                if not self.transcript:
                    self.status.set_label('Start a chat before saving.')
                    return
                data = dict(log=self.transcript,history=self.history,provider=self.previous)
            storage.save(kind,data)
            self.status.set_label('Profile saved without API key.' if kind=='profiles' else 'Chat saved locally.')
        except (OSError,ValueError) as exc:
            self.status.set_label(str(exc))

    def library(self,*_):
        dialog = Adw.Dialog(title='Saved chats and profiles',content_width=520,content_height=510)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        dialog.set_child(view)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
        view.set_content(Gtk.ScrolledWindow(child=padded(box),vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER))
        box.append(label('Chat snapshots include visible file and command results. They are stored locally as plain text. Profiles exclude keys.','dim-label'))

        def restore(_,kind,data):
            dialog.close()
            self.clear()
            if kind=='profiles':
                self.base.set_text(data['url'])
                self.model.set_text(data['model'])
                self.settings.set_active(True)
                self.status.set_label('Profile loaded. Enter a key if needed.')
            else:
                for title,text in data['log']:
                    self.add(title,text)
                self.previous = data['provider']
                self.history = data['history']
                self.status.set_label('Chat opened. Check your current workspace before continuing.')

        def remove(button,path,row):
            if button.get_label()!='Delete?':
                button.set_label('Delete?')
                return
            try:
                path.unlink(missing_ok=True)
                box.remove(row)
            except OSError:
                button.set_label('Failed')

        for kind,title in [('chats','Save current chat'),('profiles','Save model profile')]:
            save = Gtk.Button(label=title)
            save.connect('clicked',lambda _,k=kind:(dialog.close(),self.save_item(k)))
            box.append(save)
            for path,summary,data in storage.items(kind):
                row = Gtk.Box(spacing=6)
                caption = path.stem[6:8]+'/'+path.stem[4:6]+'  '+path.stem[9:11]+':'+path.stem[11:13]+'   '+summary
                open_item = Gtk.Button(hexpand=True,child=Gtk.Label(label=caption,xalign=0,
                                       ellipsize=Pango.EllipsizeMode.END))
                open_item.connect('clicked',restore,kind,data)
                row.append(open_item)
                delete = Gtk.Button(label='Delete')
                delete.connect('clicked',remove,path,row)
                row.append(delete)
                box.append(row)
        dialog.present(self.win)

    def preferences(self,*_):
        dialog = Adw.Dialog(title='Tools and approvals',content_width=480,content_height=540)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        dialog.set_child(view)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        view.set_content(Gtk.ScrolledWindow(child=padded(box),vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER))
        group = Adw.PreferencesGroup(title='This conversation only')
        for key,title,detail in [
            ('local','Allow local listings','Skip review for direct folder listings only. Names stay on this computer.'),
            ('web','Allow direct searches','Skip review for your direct News and Web requests. Queries go to external services.'),
            ('shell','Enable terminal requests','Always review each proposed command. Commands can work outside your folder.')]:
            toggle = Adw.SwitchRow(title=title,subtitle=detail,active=self.policy[key])
            toggle.connect('notify::active',lambda w,_,k=key:self.policy.update({k:w.get_active()}))
            group.add(toggle)
        box.append(group)
        box.append(label('Direct tools','heading'))
        box.append(label('Auto recognises common requests. You can also enter these commands. Direct results stay out of model history.'))
        box.append(label('/list Downloads\n/list .\n/find report.pdf\n/info notes.txt\n/read notes.txt\n/mkdir Projects\n/news\n/news space exploration\n/web Debian documentation','monospace'))
        dialog.present(self.win)

    def clear(self,*_):
        self.transcript = []
        self.policy = dict(local=False,web=False,shell=True)
        self.history.clear()
        if hasattr(self,'mode'):
            self.mode.set_selected(0)
            self.status.set_label('Ready')
        self.log = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14)
        self.welcome = Adw.StatusPage(icon_name='io.github.aliasaf_web.Agent',
                    title='What can I help with?',vexpand=True,
                    description='Try “What’s in my Downloads folder?” or “Latest news”.\nOpen Tools and approvals for more commands.')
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
                try:
                    existing = json.loads(CONFIG.read_text()) if CONFIG.is_file() else {}
                    existing['folder'] = str(self.root)
                    CONFIG.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                    CONFIG.write_text(json.dumps(existing))
                except (OSError,ValueError,TypeError):
                    self.status.set_label('Could not remember the selected workspace.')
        Gtk.FileDialog(title='Choose a local workspace').select_folder(self.win,None,selected)

    def add(self,title,text):
        self.transcript.append([title,text])
        self.welcome.set_visible(False)
        block = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5)
        block.append(label(title,'accent' if title=='You' else 'heading'))
        if title in ('News','Search'):
            for item in text.split('\n\n'):
                detail,_,url = item.rpartition('\n')
                if url.startswith(('https://','http://')):
                    block.append(label(detail))
                    link = Gtk.LinkButton(uri=url,label='Open '+str(urlsplit(url).hostname),halign=Gtk.Align.START)
                    link.set_tooltip_text(url)
                    block.append(link)
                else:
                    block.append(label(item))
        else:
            block.append(label(text))
        copy = Gtk.Button(icon_name='edit-copy-symbolic',tooltip_text='Copy message',
                          halign=Gtk.Align.START,css_classes=['flat'])
        copy.connect('clicked',lambda *_:self.win.get_clipboard().set(text))
        block.append(copy)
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
        for widget in (self.mode,self.controls,self.saved,self.folder,self.new,self.settings,self.base,self.model,self.key,self.entry):
            widget.set_sensitive(not state)
        self.button.set_icon_name('media-playback-stop-symbolic' if state else 'go-up-symbolic')
        self.button.set_tooltip_text('Stop' if state else 'Send')
        self.status.set_label('Working…' if state else 'Ready')
        if not state:
            self.entry.grab_focus()

    def review(self,task,decision,job,base,root,direct):
        if self.job is not job:
            return
        action = task['action']
        if actions.auto_allowed(task,direct,self.policy):
            decision.append(True)
            return
        if action=='shell' and not self.policy['shell']:
            self.add('Terminal disabled','Enable terminal requests in Tools and approvals to use commands.')
            decision.append(False)
            return
        notice = 'No data goes to the model.' if direct else 'Results go to '+str(urlsplit(base).hostname)+'.'
        if action == 'shell':
            notice = 'Runs with your full permissions, including outside this folder. '+notice
        elif action == 'search':
            notice = 'DuckDuckGo receives the query. Bing is the fallback. '+notice
        elif action == 'news':
            notice = ('Google News receives this topic. ' if task['query'] else 'Fetch headlines from BBC News with Google News as fallback. ')+notice
        names = dict(list='List folder',read='Read file',find='Find files',info='Show details',
                     mkdir='Create folder',create='Create file',shell='Run command',
                     news='Get headlines',search='Search the web')
        dialog = Adw.AlertDialog.new(names[action]+'?',notice)
        if action in actions.WEB:
            preview = task['query'] or 'Top headlines'
        elif action=='shell':
            preview = str(root)+'\n\n'+json.dumps(task['command'],ensure_ascii=True)
        else:
            preview = str((root/task['path']).resolve())
            if action=='find':
                preview += '\n\n'+task['query']
            if action=='create':
                preview += '\n\n'+task['content']
        box = Gtk.ScrolledWindow(min_content_height=60,max_content_height=290,
                                 propagate_natural_height=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        box.set_child(label(preview,'monospace'))
        dialog.set_extra_child(box)
        dialog.add_response('cancel','Cancel')
        dialog.add_response('allow','Allow once')
        dialog.set_close_response('cancel')
        dialog.set_default_response('cancel')
        if action in ('shell','create','mkdir'):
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
        mode = self.mode.get_selected_item().get_string()
        if not prompt and mode != 'News':
            return
        base,model,key = [row.get_text().strip() for row in (self.base,self.model,self.key)]
        try:
            task = actions.direct(prompt,mode)
            if task:
                task,root = actions.target(task,self.root,self.places)
                if 'path' in task:
                    task['path'] = str(actions.local_folder(task,root))
            else:
                root = self.root
                profile = storage.profile(base,model)
                if self.history and base != self.previous:
                    self.clear()
                self.previous = base
                CONFIG.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                CONFIG.write_text(json.dumps(dict(profile,folder=str(root))))
        except ValueError as exc:
            self.status.set_label(str(exc))
            return
        except OSError:
            self.add('Settings','Unable to save model settings.')
        prompt = prompt or 'Top headlines'
        self.mode.set_selected(0)
        self.entry.set_text('')
        self.add('You',prompt)
        self.job = job = threading.Event()
        self.busy(True)
        history = self.history+[dict(role='user',content=prompt)]

        direct = task is not None
        def approve(task):
            decision = []
            GLib.idle_add(self.review,task,decision,job,base,root,direct)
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
                if direct:
                    if not approve(task) or job.is_set():
                        show('Agent','Action cancelled.')
                        return
                    if task['action']=='list':
                        path = actions.local_folder(task,root)
                        show('Local · '+str(path),actions.listing(path))
                    else:
                        show(task['action'].title(),engine.perform(task,root,job)[:engine.LIMIT])
                    return
                answer = engine.run(lambda m:engine.chat(base,model,key,m),history,root,approve,show,job)
            except HTTPError as e:
                if direct:
                    show('Source unavailable',f'HTTP {e.code}. Try another source or search term.')
                else:
                    show('Provider error',engine.provider_error(e.code))
            except URLError:
                show('Connection failed','The search service could not be reached.' if direct else 'Check model settings. For local use, start Ollama and install the selected model.')
            except Exception as e:
                show('Request failed',str(e))
            finally:
                GLib.idle_add(finish,answer)
        threading.Thread(target=worker,daemon=True).start()


if __name__ == '__main__':
    Agent(application_id='io.github.aliasaf_web.Agent').run()
