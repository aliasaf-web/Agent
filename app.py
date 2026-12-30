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
import presentation as fmt
import interface as ui
from interface import label, padded

CONFIG = Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')/'aliasaf-agent'/'settings.json'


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
        ui.install_style()
        self.win = Adw.ApplicationWindow(application=self,title='Agent',
                    default_width=1040,default_height=700,width_request=380,height_request=450)
        self.win.connect('close-request',self.closing)
        self.split = Adw.OverlaySplitView(show_sidebar=True,min_sidebar_width=222,
                                         max_sidebar_width=272,sidebar_width_fraction=.24)
        self.win.set_content(self.split)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 760sp'))
        narrow.add_setter(self.split,'collapsed',True)
        self.win.add_breakpoint(narrow)

        view = Adw.ToolbarView()
        self.split.set_content(view)
        bar = Adw.HeaderBar()
        toggle = Gtk.Button(icon_name='sidebar-show-symbolic',tooltip_text='Toggle sidebar')
        toggle.connect('clicked',lambda *_:self.split.set_show_sidebar(not self.split.get_show_sidebar()))
        bar.pack_start(toggle)
        self.new_button = Gtk.Button(icon_name='document-new-symbolic',tooltip_text='New chat')
        self.new_button.connect('clicked',self.clear)
        bar.pack_start(self.new_button)
        self.folder = Gtk.Button(css_classes=['flat'])
        self.folder.set_child(Adw.ButtonContent(icon_name='folder-open-symbolic',can_shrink=True))
        self.folder.connect('clicked',self.choose)
        self.folder_title()
        bar.set_title_widget(self.folder)
        self.controls = Gtk.Button(icon_name='view-more-symbolic',tooltip_text='Tools and approvals')
        self.controls.connect('clicked',self.preferences)
        bar.pack_end(self.controls)
        self.settings = Gtk.ToggleButton(icon_name='preferences-system-symbolic',
                                         tooltip_text='Model settings', active=not saved.get('model'))
        bar.pack_end(self.settings)
        view.add_top_bar(bar)
        body = Gtk.Box(orientation=ui.VERTICAL,spacing=10)
        view.set_content(Adw.Clamp(maximum_size=800,child=padded(body,16)))
        group = Adw.PreferencesGroup()
        self.base = Adw.EntryRow(title='API base URL',text=saved.get('url','http://localhost:11434/v1'))
        self.model = Adw.EntryRow(title='Model',text=saved.get('model','llama3.2'))
        self.key = Adw.PasswordEntryRow(title='API key · optional, this session only')
        self.base.connect('changed',lambda *_:self.key.set_text(''))
        for row in (self.base,self.model,self.key):
            group.add(row)
        self.settings.bind_property('active',group,'visible',2)
        body.append(group)
        self.scroll = Gtk.ScrolledWindow(vexpand=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        body.append(self.scroll)
        self.status = Gtk.Label(xalign=0,css_classes=['dim-label','caption'],
                                ellipsize=Pango.EllipsizeMode.END)
        self.status.connect('notify::label',lambda w,_:w.set_visible(bool(w.get_label())))
        self.status.set_visible(False)
        body.append(self.status)
        self.models = Gtk.Popover()
        self.model_menu(self.models)
        self.entry = ui.Composer(self.send,self.models)
        body.append(self.entry)
        self.model.connect('changed',self.model_title)
        self.model_title()
        self.sidebar()
        self.clear()
        self.win.present()
        self.entry.editor.grab_focus()

    def folder_title(self):
        self.folder.get_child().set_label(self.root.name or '/')
        self.folder.set_tooltip_text('Choose workspace · '+str(self.root))

    def sidebar(self):
        panel = Adw.ToolbarView()
        self.split.set_sidebar(panel)
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title='Agent'))
        panel.add_top_bar(header)
        side = Gtk.Box(orientation=ui.VERTICAL,spacing=9,css_classes=['agent-sidebar'])
        panel.set_content(padded(side,12))
        side.append(ui.flat('document-new-symbolic','New chat',self.clear))
        self.search = Gtk.SearchEntry(placeholder_text='Search saved chats')
        self.search.connect('search-changed',self.filter_recents)
        side.append(self.search)
        side.append(Gtk.Label(label='Recent saved chats',xalign=0,margin_start=8,margin_top=10,
                              css_classes=['caption-heading','dim-label']))
        self.recent_scroll = Gtk.ScrolledWindow(vexpand=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        side.append(self.recent_scroll)
        side.append(Gtk.Separator())
        self.saved = ui.flat('document-open-symbolic','Chats and profiles',self.library)
        side.append(self.saved)
        side.append(ui.flat('preferences-system-symbolic','Model settings',self.open_settings))
        self.side = side
        self.refresh_recent()

    def refresh_recent(self):
        recent = Gtk.Box(orientation=ui.VERTICAL,spacing=2)
        self.recent_rows = []
        for path,summary,data in storage.items('chats'):
            caption = ' '.join(summary.split())
            title = Gtk.Label(label=caption,ellipsize=Pango.EllipsizeMode.END,xalign=0)
            button = Gtk.Button(child=title,tooltip_text=caption[:240],css_classes=['flat','recent'])
            button.connect('clicked',lambda _,item=data:self.restore_chat(item))
            recent.append(button)
            self.recent_rows.append((button,data['log']))
        self.empty = padded(label('','dim-label'),8)
        recent.append(self.empty)
        self.recent_scroll.set_child(recent)
        self.filter_recents()

    def filter_recents(self,*_):
        query = self.search.get_text()
        any_visible = False
        for button,log in self.recent_rows:
            visible = fmt.matches(log,query)
            button.set_visible(visible)
            any_visible |= visible
        self.empty.set_label('No matches' if query else 'Save a chat in Chats and profiles to see it here.')
        self.empty.set_visible(not any_visible)

    def restore_chat(self,data):
        self.clear()
        for title,text in data['log']:
            self.add(title,text)
        self.previous = data['provider']
        self.history = list(data['history'])
        self.status.set_label('Chat opened. Check the workspace before continuing.')

    def open_settings(self,*_):
        self.models.popdown()
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self.settings.set_active(True)
        self.model.grab_focus()

    def model_title(self,*_):
        name = self.model.get_text().strip()
        self.entry.model_name.set_label(name or 'Choose model')
        self.entry.picker.set_tooltip_text('Switch model · '+name)

    def select_profile(self,data):
        self.models.popdown()
        if self.base.get_text().strip() != data['url']:
            self.base.set_text(data['url'])
            self.settings.set_active(True)
            self.status.set_label('Provider changed. Enter a key if needed. Your next model request starts a new chat.')
        self.model.set_text(data['model'])
        self.entry.editor.grab_focus()

    def model_menu(self,popover):
        box = Gtk.Box(orientation=ui.VERTICAL,spacing=4)
        box.append(padded(label('Saved models','heading'),6))
        for _,_,data in storage.items('profiles'):
            caption = data['model']+' · '+str(urlsplit(data['url']).hostname)
            b = Gtk.Button(child=Gtk.Label(label=caption,xalign=0,max_width_chars=32,
                                ellipsize=Pango.EllipsizeMode.END),css_classes=['flat'])
            b.set_tooltip_text(data['url'])
            b.connect('clicked',lambda _,item=data:self.select_profile(item))
            box.append(b)
        box.append(ui.flat('document-save-symbolic','Save current profile',
                           lambda *_:(popover.popdown(),self.save_item('profiles'))))
        box.append(ui.flat('preferences-system-symbolic','Model settings',self.open_settings))
        popover.set_child(Gtk.ScrolledWindow(child=box,propagate_natural_height=True,
                          propagate_natural_width=True,max_content_height=310,
                          hscrollbar_policy=Gtk.PolicyType.NEVER))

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
            if kind=='chats':
                self.refresh_recent()
            else:
                self.model_menu(self.models)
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
            if kind=='profiles':
                self.select_profile(data)
            else:
                self.restore_chat(data)

        def remove(button,path,row):
            if button.get_label()!='Delete?':
                button.set_label('Delete?')
                return
            try:
                path.unlink(missing_ok=True)
                box.remove(row)
                self.refresh_recent()
                self.model_menu(self.models)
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
            ('web','Allow direct searches','Skip review for direct news and web searches. Queries go to external services.'),
            ('shell','Enable terminal requests','Always review each proposed command. Commands can work outside your folder.')]:
            toggle = Adw.SwitchRow(title=title,subtitle=detail,active=self.policy[key])
            toggle.connect('notify::active',lambda w,_,k=key:self.policy.update({k:w.get_active()}))
            group.add(toggle)
        box.append(group)
        box.append(label('Direct tools','heading'))
        box.append(label('Ask in your own words or use these shortcuts. Direct results stay out of model history.'))
        box.append(label('/list Downloads\n/list .\n/find report.pdf\n/info notes.txt\n/read notes.txt\n/mkdir Projects\n/news\n/news space exploration\n/web Debian documentation','monospace'))
        dialog.present(self.win)

    def clear(self,*_):
        self.transcript = []
        self.policy = dict(local=False,web=False,shell=True)
        self.history = []
        self.status.set_label('')
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self.entry.editor.grab_focus()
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
                self.folder_title()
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
        block = ui.message(title,text)
        self.log.append(padded(block,6))
        # Show the beginning of a long response, keeping short replies in view.
        def reveal():
            if block is self.log.get_last_child():
                adj = self.scroll.get_vadjustment()
                adj.set_value(min(block.get_allocation().y,adj.get_upper()-adj.get_page_size()))
            return False
        GLib.timeout_add(60,reveal)

    def closing(self,*_):
        if self.job:
            self.job.set()
        self.job = None
        return False

    def busy(self,state):
        for widget in (self.controls,self.side,self.folder,self.new_button,self.settings,self.base,self.model,self.key):
            widget.set_sensitive(not state)
        self.entry.busy(state)
        self.status.set_label('Thinking…' if state else '')

    def activity(self,action):
        names = dict(list='Listing files…',read='Reading file…',find='Finding files…',
                     info='Checking file details…',mkdir='Creating folder…',create='Creating file…',
                     shell='Running command…',news='Fetching headlines…',search='Searching the web…')
        self.status.set_label(names.get(action,'Working…'))

    def review(self,task,decision,job,base,root,direct):
        if self.job is not job:
            return
        action = task['action']
        if actions.auto_allowed(task,direct,self.policy):
            self.activity(action)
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
            if response=='allow':
                self.activity(action)
            decision.append(response=='allow')
        self.status.set_label('Waiting for approval…')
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
        try:
            task = actions.direct(prompt)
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
                    if not direct:
                        self.status.set_label('Thinking…')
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
