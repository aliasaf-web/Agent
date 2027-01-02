#!/usr/bin/python3
import sys
import runtime
if __name__=='__main__' and '--version' in sys.argv:
    print('Agent '+runtime.VERSION)
    raise SystemExit(0)

import json
import os
from pathlib import Path
import threading
import subprocess
from urllib.error import URLError, HTTPError

import gi
gi.require_version('Gtk','4.0')
gi.require_version('Adw','1')
from gi.repository import Adw, Gtk, GLib, Pango
from urllib.parse import urlsplit
import engine
import attachments
import permissions
import conversation
import actions
import facts
import logs
import services
import mcp
import storage
import providers as pv
import provider_ui
import presentation as fmt
import interface as ui
from interface import Gdk, label, padded

CONFIG = Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')/'aliasaf-agent'/'settings.json'


class Agent(Adw.Application):
    def do_activate(self):
        if self.get_active_window():
            self.get_active_window().present()
            return
        self.history = []
        self.job = None
        self.preparing = False
        self.step = ''
        try:
            saved = json.loads(CONFIG.read_text())
            if not isinstance(saved,dict):
                saved = {}
        except (OSError, ValueError):
            saved = {}
        self.catalog = pv.Catalogue(saved,(d for _,_,d in storage.items('profiles')))
        engine.CUSTOM = self.catalog.search_url
        self.shortcuts = self.catalog.shortcuts
        self.keys = pv.Keyring()
        self.previous = ''
        self.root = Path.home().resolve()
        if isinstance(saved.get('folder'),str) and Path(saved['folder']).is_absolute() and Path(saved['folder']).is_dir():
            self.root = Path(saved['folder']).resolve()
        self.default_root = self.root
        self.places = {}
        for entry in GLib.UserDirectory.__enum_values__.values():
            if entry==GLib.UserDirectory.N_DIRECTORIES:
                continue
            folder = GLib.get_user_special_dir(entry)
            if folder:
                path = Path(folder).resolve()
                if path!=Path.home().resolve():
                    self.places[path.name.casefold()] = path
        mcp.discover()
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
        self.copy_chat = Gtk.Button(icon_name='edit-copy-symbolic',
                                    tooltip_text='Copy whole chat (Ctrl+Shift+C)')
        self.copy_chat.connect('clicked',lambda button:ui.copy_text(button,fmt.transcript_text(self.transcript)))
        bar.pack_start(self.copy_chat)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed',self.chat_shortcut)
        self.win.add_controller(keys)
        self.title_label = Gtk.Label(max_width_chars=40,ellipsize=Pango.EllipsizeMode.END,
                                     css_classes=['heading'])
        self.title_button = Gtk.Button(child=self.title_label,css_classes=['flat'])
        self.title_button.connect('clicked',lambda _:self.manage_chat(self.active_chat,'rename'))
        bar.set_title_widget(self.title_button)
        view.add_top_bar(bar)
        body = Gtk.Box(orientation=ui.VERTICAL,spacing=10)
        view.set_content(Adw.Clamp(maximum_size=800,child=padded(body,16)))
        self.scroll = Gtk.ScrolledWindow(vexpand=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        body.append(self.scroll)
        self.save_warning = Gtk.Button(label='Some chats could not be saved. Retry',visible=False,
                                       css_classes=['error','flat'])
        self.save_warning.connect('clicked',self.flush_chats)
        body.append(self.save_warning)
        self.status = Gtk.Label(xalign=0,css_classes=['dim-label','caption'],
                                ellipsize=Pango.EllipsizeMode.END)
        self.status.connect('notify::label',lambda w,_:w.set_visible(bool(w.get_label())))
        self.status.set_visible(False)
        body.append(self.status)
        self.models = provider_ui.Picker(self)
        self.entry = ui.Composer(self.send,self.models,self.status.set_label)
        self.folder = self.entry.folder
        self.folder.connect('clicked',self.choose)
        body.append(self.entry)
        self.model_title()
        self.sidebar()
        self.clear()
        if self.catalog.changed_endpoints:
            self.status.set_label('A provider address changed. Check Provider Settings to reconnect.')
        self.win.present()
        self.entry.editor.grab_focus()

    def chat_shortcut(self,controller,keyval,keycode,state):
        modifiers = state & Gtk.accelerator_get_default_mod_mask()
        if (Gdk.keyval_to_lower(keyval)==Gdk.KEY_c and
                modifiers==(Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK) and
                self.transcript and not self.win.get_visible_dialog()):
            self.copy_chat.emit('clicked')
            return True
        return False

    def folder_title(self):
        self.entry.folder_name.set_label((self.root.name or '/') if self.root.is_dir() else 'Choose workspace')
        self.folder.set_tooltip_text('Choose workspace · '+str(self.root))

    def update_title(self):
        data = self.chats.records.get(self.active_chat)
        title = storage.title(data) if data else 'New chat'
        self.title_label.set_label(title)
        self.title_button.set_tooltip_text(title+' · Rename chat' if data else None)
        self.title_button.set_can_target(bool(data) and not self.job)
        self.title_button.set_focusable(bool(data) and not self.job)

    def sidebar(self):
        self.chats = storage.Chats()
        self.active_chat = None
        self.recent_rows = {}
        panel = Adw.ToolbarView()
        self.split.set_sidebar(panel)
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title='Agent'))
        panel.add_top_bar(header)
        side = Gtk.Box(orientation=ui.VERTICAL,spacing=9,css_classes=['agent-sidebar'])
        panel.set_content(padded(side,12))
        side.append(ui.flat('document-new-symbolic','New chat',self.clear))
        self.search = Gtk.SearchEntry(placeholder_text='Search chats')
        side.append(self.search)
        side.append(Gtk.Label(label='Recent chats',xalign=0,margin_start=8,margin_top=10,
                              css_classes=['caption-heading','dim-label']))
        self.recent = Gtk.Box(orientation=ui.VERTICAL,spacing=3)
        self.recent_scroll = Gtk.ScrolledWindow(vexpand=True,hscrollbar_policy=Gtk.PolicyType.NEVER,
                                                child=self.recent)
        side.append(self.recent_scroll)
        for path in self.chats.recent():
            self.recent.append(self.make_row(path))
        self.empty = padded(label('','dim-label'),8)
        self.recent.append(self.empty)
        self.search.connect('search-changed',self.filter_recents)
        self.filter_recents()
        side.append(Gtk.Separator())
        self.controls = ui.flat('preferences-other-symbolic','Tools and approvals',self.preferences)
        self.settings = ui.flat('preferences-system-symbolic','Provider Settings',self.open_settings)
        side.append(self.controls)
        side.append(self.settings)
        self.side = side

    def make_row(self,path):
        row = ui.ChatRow(storage.title(self.chats.records[path]),
                         lambda _:self.restore_chat(path),lambda action:self.manage_chat(path,action))
        self.recent_rows[path] = row
        return row

    def select_chat(self,path):
        if self.active_chat in self.recent_rows:
            self.recent_rows[self.active_chat].remove_css_class('current-chat')
        self.active_chat = path
        self.update_title()
        if path is not None:
            self.recent_rows[path].add_css_class('current-chat')

    def filter_recents(self,*_):
        query = self.search.get_text().strip().casefold()
        any_visible = False
        for path,row in self.recent_rows.items():
            visible = (not query or query in row.title.get_label().casefold()
                       or fmt.matches(self.chats.records[path]['log'],query))
            row.set_visible(visible)
            any_visible |= visible
        self.empty.set_label('No matches' if query else 'Chats are saved here automatically.')
        self.empty.set_visible(not any_visible)

    def restore_chat(self,path):
        if self.job or path not in self.chats.records:
            return
        if path==self.active_chat:
            if self.split.get_collapsed():
                self.split.set_show_sidebar(False)
            return
        data = self.chats.records[path]
        self.clear(reset_search=False)
        self.select_chat(path)
        workspace = data.get('workspace')
        if isinstance(workspace,str) and '\0' not in workspace and Path(workspace).is_absolute():
            self.root = Path(workspace)
            self.folder_title()
        # Rendering an older chat must never save a partial log or change its order.
        self.transcript = list(data['log'])
        for index,(title,text) in enumerate(self.transcript):
            self.render_message(title,text,index)
        self.last_direct = conversation.local_result(self.transcript)
        self.previous = data.get('provider','')
        self.history = list(data.get('history',[]))
        if not self.root.is_dir():
            self.status.set_label('Saved workspace unavailable. Choose a folder beside the model.')

    def manage_chat(self,path,action):
        if self.job or path not in self.chats.records:
            return
        name = storage.title(self.chats.records[path])
        if action=='rename':
            dialog = Adw.AlertDialog.new('Rename chat',None)
            entry = Gtk.Entry(text=name,max_length=100,activates_default=True)
            entry.select_region(0,-1)
            dialog.set_extra_child(entry)
            dialog.add_response('cancel','Cancel')
            dialog.add_response('rename','Rename')
            dialog.set_response_appearance('rename',Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response('rename')
            entry.connect('changed',lambda w:dialog.set_response_enabled('rename',bool(w.get_text().strip())))
        else:
            dialog = Adw.AlertDialog.new('Delete chat?',f'“{name}” will be deleted from this computer. This cannot be undone.')
            dialog.add_response('cancel','Cancel')
            dialog.add_response('delete','Delete')
            dialog.set_response_appearance('delete',Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response('cancel')
        dialog.set_close_response('cancel')

        def respond(_,response):
            if response!=action or self.job or path not in self.chats.records:
                return
            if action=='rename':
                self.chats.rename(path,entry.get_text())
                self.recent_rows[path].set_title(storage.title(self.chats.records[path]))
                self.update_title()
            else:
                try:
                    cleaned = self.chats.delete(path)
                except OSError:
                    self.status.set_label('Could not delete this chat.')
                    return
                self.recent.remove(self.recent_rows.pop(path))
                if path==self.active_chat:
                    self.clear()
                if not cleaned:
                    self.status.set_label('Chat removed. Check the local previews folder for remaining copies.')
            self.flush_chats()
            self.filter_recents()
        dialog.connect('response',respond)
        dialog.present(self.win)
        if action=='rename':
            entry.grab_focus()

    def flush_chats(self,*_):
        saved = self.chats.flush()
        self.save_warning.set_visible(not saved)
        return saved

    def autosave(self,items=()):
        path = self.chats.update(self.active_chat,self.transcript,self.history,self.previous,self.root,items)
        if path is None:
            return
        if path not in self.recent_rows:
            self.recent.prepend(self.make_row(path))
            self.select_chat(path)
        else:
            row = self.recent_rows[path]
            row.set_title(storage.title(self.chats.records[path]))
            self.update_title()
            if row is not self.recent.get_first_child():
                self.recent.reorder_child_after(row,None)
        if self.job and self.transcript[-1][0].endswith(' results'):
            if not getattr(self,'pending_flush',0):
                def flush():
                    self.pending_flush = 0
                    self.flush_chats()
                    return False
                self.pending_flush = GLib.timeout_add(250,flush)
        else:
            self.flush_chats()
        self.filter_recents()
        self.recent_scroll.get_vadjustment().set_value(0)

    def open_settings(self,*_):
        self.models.popdown()
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        provider_ui.Editor(self)

    def persist(self):
        try:
            self.catalog.save(CONFIG,self.default_root)
            return True
        except OSError:
            runtime.event('settings','failed')
            self.status.set_label('Unable to save settings.')
            return False

    def model_title(self):
        self.catalog.reconcile()
        if self.catalog.active:
            pid,model = self.catalog.active
            provider = self.catalog.providers[pid]
            title = pv.name(provider)+' · '+model
            self.entry.destination.set_label('Send attachments to '+pv.name(provider))
            self.entry.destination.set_tooltip_text(provider['url'])
        else:
            model,title = 'Choose model','Choose a model or open Provider Settings'
            self.entry.destination.set_label('Choose a model to send attachments')
            self.entry.destination.set_tooltip_text(None)
        self.entry.model_name.set_label(model)
        self.entry.picker.set_tooltip_text(title)

    def confirm_history(self,provider):
        dest = pv.identity(provider)
        dialog = Adw.AlertDialog.new('Share previous messages?',
            'Send conversation messages and action summaries to '+pv.name(provider)+' at '+provider['url']+
            '? Direct local results are excluded. Start fresh to send only your new message.')
        for action,title in [('cancel','Cancel'),('fresh','Start fresh'),('share','Share history')]:
            dialog.add_response(action,title)
        dialog.set_close_response('cancel')
        dialog.set_default_response('cancel')
        def respond(_,response):
            if response=='fresh':
                self.clear(keep_draft=True)
                self.send()
            elif response=='share':
                self.send(share_with=dest)
        dialog.connect('response',respond)
        dialog.present(self.win)

    def preferences(self,*_):
        self.models.popdown()
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        dialog = Adw.Dialog(title='Tools and approvals',content_width=480,content_height=540)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        dialog.set_child(view)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        view.set_content(Gtk.ScrolledWindow(child=padded(box),vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER))
        permissions_group = Adw.PreferencesGroup(title='Permissions',
            description='Applies to all chats. Administrator and unconfined commands, recycling and suspected secrets require review.')
        index = permissions.MODES.index(self.catalog.approval_mode)
        mode = Adw.ComboRow(title='Approval level',model=Gtk.StringList.new(permissions.LABELS),
                            selected=index,subtitle=permissions.DESCRIPTIONS[index])
        def change_mode(widget,_):
            selected = widget.get_selected()
            if selected>=len(permissions.MODES):
                return
            self.catalog.approval_mode = permissions.MODES[selected]
            widget.set_subtitle(permissions.DESCRIPTIONS[selected])
            self.persist()
        mode.connect('notify::selected',change_mode)
        permissions_group.add(mode)
        box.append(permissions_group)
        search_group = Adw.PreferencesGroup(title='Search',
            description='The app tries a few keyless search pages. Give it one of your own and that is tried first.')
        self.search_row = search = Adw.EntryRow(title='Your own search address (optional)',
            text=self.catalog.search_url,show_apply_button=True)
        def change_search(widget):
            address = widget.get_text().strip()
            if address:
                parts = urlsplit(address)
                if parts.scheme not in ('http','https') or not parts.hostname or parts.username is not None:
                    search_group.set_description('Enter an HTTP or HTTPS address without embedded credentials.')
                    return
            self.catalog.search_url = address
            engine.CUSTOM = self.catalog.search_url
            search_group.set_description('Search address saved.' if self.persist() else 'Could not save the search address.')
        search.connect('apply',change_search)
        search_group.add(search)
        box.append(search_group)
        shortcuts = Adw.EntryRow(title='Optional /shortcuts · alias=tool',show_apply_button=True,
                                  text=', '.join(k+'='+v for k,v in self.shortcuts.items()))
        def apply_shortcuts(widget):
            try:
                aliases = actions.aliases(widget.get_text())
            except ValueError as exc:
                search_group.set_description(str(exc))
                return
            self.catalog.shortcuts = self.shortcuts = aliases
            if self.persist():
                search_group.set_description('Shortcuts saved.')
        shortcuts.connect('apply',apply_shortcuts)
        shortcuts.set_tooltip_text('Available tools · '+', '.join(actions.single_input_tools()))
        search_group.add(shortcuts)
        self.mode_row = mode
        system = Adw.PreferencesGroup(title='This system',
            description='Probed on this computer when this window opens. Nothing here is assumed.')
        system.add(Adw.ActionRow(title='Detected',subtitle=facts.summary()))
        system.add(Adw.ActionRow(title='System services',
            subtitle=(services.backend()+' detected. Agent can check one, and change one only with your approval.'
                      if services.available() else
                      'No service manager detected, so the service tools are not offered.')))
        system.add(Adw.ActionRow(title='System log',
            subtitle=('Readable: '+logs.source() if logs.available() else
                      'No readable system log was found, so the log tool is not offered.')))
        box.append(system)
        group = Adw.PreferencesGroup(title='This conversation only')
        for key,title,detail in [
            ('confirm_changes','Review changes','Ask before changes proposed by the model. Turn off to allow automatic changes under your selected approval level.'),
            ('online','Web access','Allow the search and page tools. Turn off to keep these tools offline. Your chosen provider still receives messages.'),
            ('local','Other personal folders','Allow local listings outside the workspace in Balanced and Autonomous. Results stay on this computer.'),
            ('web','Quick web results','Enable your search shortcut without sending the request to a model.'),
            ('shell','Allow terminal and service requests','Turn off to block both. Commands can work outside your folder, and sudo asks for your password.')]:
            toggle = Adw.SwitchRow(title=title,subtitle=detail,active=self.policy[key])
            toggle.connect('notify::active',lambda w,_,k=key:self.policy.update({k:w.get_active()}))
            group.add(toggle)
        box.append(group)
        style = Adw.PreferencesGroup(title='Reply preferences',
            description='Optional. Saved on this computer and sent to your model. Leave out private information.')
        instructions = Adw.EntryRow(title='For example, use short answers in English',
                                    text=self.catalog.preferences,show_apply_button=True)
        def apply_style(widget):
            self.catalog.preferences = widget.get_text().strip()
            self.persist()
        instructions.connect('apply',apply_style)
        style.add(instructions)
        box.append(style)
        box.append(label('How tools work','heading'))
        box.append(label('Send shares selected files and images with your model. An attached folder gives read-only access for this request. Tool results can go to your model. Image previews stay on this computer until you delete the chat.','dim-label'))
        box.append(label('Diagnostics · Agent '+runtime.VERSION,'heading'))
        box.append(label('Local log of action types, approvals and outcomes. No message text or command arguments.','dim-label'))
        box.append(label(str(runtime.log_path()),'caption'))
        dialog.present(self.win)

    def clear(self,*_,reset_search=True,keep_draft=False):
        self.select_chat(None)
        if not keep_draft:
            self.root = self.default_root
            self.folder_title()
            self.entry.tray.clear()
            self.entry.set_text('')
        self.previous = ''
        if reset_search:
            self.search.set_text('')
            self.filter_recents()
        self.transcript = []
        self.copy_chat.set_sensitive(False)
        self.last_direct = ''
        self.policy = dict(local=False,web=False,shell=True,online=True,confirm_changes=True)
        self.history = []
        self.status.set_label('')
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self.entry.editor.grab_focus()
        self.log = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14)
        self.welcome = Adw.StatusPage(icon_name='io.github.aliasaf_web.Agent',
                    title='What can I help with?',vexpand=True)
        self.log.append(self.welcome)
        self.scroll.set_child(self.log)

    def set_workspace(self,path):
        if self.job:
            return
        if not path or not Path(path).is_dir():
            self.status.set_label('Choose an available local folder.')
            return
        self.root = self.default_root = Path(path).resolve()
        self.folder_title()
        self.last_direct = ''
        self.policy = dict(local=False,web=False,shell=True,online=True,confirm_changes=True)
        self.status.set_label('')
        self.persist()
        if self.active_chat:
            self.autosave()

    def choose(self,*_):
        current = self.active_chat
        def selected(dialog,res):
            try:
                path = dialog.select_folder_finish(res).get_path()
            except GLib.Error:
                return
            if current==self.active_chat:
                self.set_workspace(path)

        Gtk.FileDialog(title='Choose a local workspace').select_folder(self.win,None,selected)

    def add(self,title,text,items=()):
        self.transcript.append([title,text])
        self.autosave(items)
        self.render_message(title,text,len(self.transcript)-1)

    def render_message(self,title,text,index):
        self.copy_chat.set_sensitive(True)
        self.welcome.set_visible(False)
        path = self.active_chat
        cards = self.chats.records[path].get('attachments',{}).get(str(index),())
        block = ui.message(title,text,cards,lambda key,large:self.chats.preview(path,key,large))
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
            self.send()
            self.status.set_label('Stopping… Close again after the operation finishes.')
            return True
        if not self.flush_chats():
            dialog = Adw.AlertDialog.new('Close with unsaved chats?',
                'Recent changes could not be saved on this computer. Keep Agent open to retry.')
            dialog.add_response('stay','Keep open')
            dialog.add_response('close','Close anyway')
            dialog.set_default_response('stay')
            dialog.set_close_response('stay')
            dialog.set_response_appearance('close',Adw.ResponseAppearance.DESTRUCTIVE)
            def respond(_,response):
                if response=='close':
                    self.stop_job()
                    self.win.destroy()
            dialog.connect('response',respond)
            dialog.present(self.win)
            return True
        self.stop_job()
        return False

    def stop_job(self):
        if self.job:
            runtime.event('request','stopped')
            self.job.set()
        self.job = None

    def busy(self,state):
        self.step = ''
        for widget in (self.side,self.folder,self.new_button):
            widget.set_sensitive(not state)
        self.entry.busy(state)
        self.update_title()
        self.status.set_label('Thinking…' if state else '')

    def activity(self,action):
        names = dict(list='Listing files…',read='Reading file…',find='Finding files…',
                     info='Checking file details…',mkdir='Creating folder…',create='Creating file…',
                     context='Thinking…',
                     attached='Checking attached item…',
                     page='Reading web page…',edit='Updating and verifying the file…',system_info='Checking system details…',
                     shell='Running command…',search='Searching the web…',
                     move='Moving and verifying…',copy='Copying and verifying…',
                     trash='Recycling and verifying…',logs='Reading the system log…',
                     service_status='Checking the service…',service_action='Changing the service…')
        self.status.set_label(self.step+names.get(action,'Working…'))

    def review(self,task,decision,job,base,root,direct):
        if self.job is not job or job.is_set():
            return
        action = task['action']
        if action in ('shell','service_action') and not self.policy['shell']:
            self.add('Terminal disabled','Enable terminal and service requests in Tools and approvals.')
            decision.append(False)
            return
        notice = 'No data goes to the model.' if direct else 'Results go to '+str(urlsplit(base).hostname)+'.'
        if action == 'shell':
            if engine.elevated(task.get('command','')):
                prefix = ('Runs as administrator. The desktop will ask for your password, and nothing'
                          ' confines this command.')
            elif permissions.changes(task):
                prefix = 'This command can create or change files with your permissions.'
            else:
                prefix = 'This computer cannot confine a read-only command, so it could change files.'
            plan = task.get('_plan')
            if plan and plan[1]:
                prefix = 'Confined command. '+('The workspace is read-only.' if plan[3] else prefix)
                notice = prefix+' No network access. '+notice
            else:
                notice = prefix+' Unconfined. It can reach your files and network. '+notice
        elif action=='edit':
            notice = 'Review the removed (−) and added (+) lines. The saved file will be checked. '+notice
        elif action=='context':
            notice = 'Share this previous result with '+str(urlsplit(base).hostname)+' for this follow-up?'
        elif action=='attached':
            notice = 'Share the names in this folder or the text of this file, read-only. '+notice
        elif action=='sensitive':
            notice = 'Review before sharing this result. '+notice
        elif action=='page':
            notice = 'Request this page from '+str(urlsplit(task['url']).hostname)+'. '+notice
        elif action == 'search':
            notice = 'The search service receives the query. '+notice
        elif action=='trash':
            notice = 'The item moves to the wastebasket, where you can restore it. '+notice
        elif action=='move':
            notice = 'The item moves to a new place. Nothing is overwritten. '+notice
        elif action=='copy':
            notice = 'A second copy is written. The original stays where it is. '+notice
        elif action=='logs':
            notice = ('The system log can contain device names, addresses and user names. '+notice)
        elif action=='service_action':
            notice = ('This changes this computer now. Your desktop may ask you to authenticate. '
                      'Agent checks the resulting state and shares the result with your model.')
        elif action.startswith(mcp.PREFIX):
            notice = ('This runs a tool from an external server. It is not part of Agent and it can do'
                      ' anything you can. ')+notice
        names = dict(list='List folder',read='Read file',find='Find files',info='Show details',
                     mkdir='Create folder',create='Create file',shell='Run command',
                     context='Share previous result',
                     page='Read this web page',edit='Apply this file change',system_info='Check system details',
                     attached='Inspect attached item',
                     search='Search the web',sensitive='Share sensitive text',
                     move='Move this item',copy='Copy this item',trash='Recycle this item',
                     logs='Read the system log',service_status='Check this service',
                     service_action='Change this service')
        reason = task.get('reason','')
        heading = names[action] if action in names else mcp.describe(action)
        dialog = Adw.AlertDialog.new(heading+'?',(reason+'\n\n' if reason else '')+notice)
        if action in ('context','attached','sensitive','move','copy','trash','service_action'):
            preview = task['preview']
        elif action=='service_status':
            preview = task['name']
        elif action=='logs':
            count = logs.scope(task.get('query',''),task.get('count',''))
            preview = ((f'The latest {count} system log entries' if count else 'All accessible system log entries')+
                       (f' matching “{task.get("query","")}”' if task.get('query') else ''))
        elif action=='system_info':
            preview = engine.perform({'action':'system_info'},root,job)
        elif action=='edit':
            preview = str((root/task['path']).resolve())+'\n\n'+task['preview']
        elif action=='page':
            preview = task['url']
        elif action=='search':
            preview = task['query']
        elif action=='shell':
            preview = str(root)+'\n\n'+json.dumps(task['command'],ensure_ascii=True)
            if engine.elevated(task['command']):
                preview += '\n\nRuns as administrator. The desktop will ask for your password.'
                if task.get('_plan'):
                    preview += '\n'+json.dumps(task['_plan'][0],ensure_ascii=True)
        elif action.startswith(mcp.PREFIX):
            preview = mcp.task_preview(task)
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
        dialog.add_response('allow',{'trash':'Recycle',
                                      'service_action':task.get('change','Change').title()+' service'}.get(action,'Allow once'))
        if reason==permissions.CHANGE_REVIEW:
            dialog.add_response('turn','Allow eligible changes this turn')
        dialog.set_close_response('cancel')
        dialog.set_default_response('cancel')
        if action in ('shell','create','edit','mkdir','trash','service_action'):
            dialog.set_response_appearance('allow',Adw.ResponseAppearance.DESTRUCTIVE)
        def answered(widget,response):
            if self.job is not job or job.is_set() or decision:
                return
            if response in ('allow','turn'):
                self.activity(action)
            decision.append(response if response in ('allow','turn') else False)
        self.status.set_label(self.step+'Waiting for approval…')
        dialog.connect('response',answered)
        dialog.present(self.win)

    def prepare_attachments(self,items,provider):
        destination = pv.identity(provider)
        selection = tuple(self.catalog.active)
        epoch = self.entry.tray.epoch
        self.job = job = threading.Event()
        self.preparing = True
        self.busy(True)
        self.status.set_label('Preparing attachments…')

        def prepared(bundle,error,warnings):
            if self.job is not job:
                return
            self.job = None
            self.preparing = False
            self.busy(False)
            if error:
                self.status.set_label(error)
                return

            def submit():
                if (not self.job and epoch==self.entry.tray.epoch and items==tuple(self.entry.tray.items)
                        and selection==tuple(self.catalog.active or ())
                        and destination==pv.identity(self.catalog.providers[selection[0]])):
                    self.send(share_with=destination,bundle=bundle)

            if not warnings:
                submit()
                return
            dialog = Adw.AlertDialog.new('Share sensitive files?',
                'These items may contain private information. Send to '+pv.name(provider)+
                ' at '+provider['url']+'?')
            dialog.set_extra_child(label('\n'.join(warnings)))
            dialog.add_response('cancel','Cancel')
            dialog.add_response('allow','Send once')
            dialog.set_response_appearance('allow',Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response('cancel')
            dialog.set_close_response('cancel')
            dialog.connect('response',lambda _,response:submit() if response=='allow' else None)
            dialog.present(self.win)

        def worker():
            try:
                bundle = attachments.Bundle(items)
                warnings = permissions.sensitive_inputs(bundle)
            except Exception as exc:
                runtime.event('attachments','failed')
                GLib.idle_add(prepared,None,engine.failure(exc,Path.home()),[])
            else:
                GLib.idle_add(prepared,bundle,None,warnings)
        threading.Thread(target=worker,daemon=True).start()

    def send(self,*_,share_with=None,bundle=None):
        if self.job:
            if self.preparing:
                self.stop_job()
                self.busy(False)
                self.preparing = False
                self.status.set_label('Cancelled. Attachments were not sent.')
                return
            if not self.job.is_set():
                runtime.event('request','stopped')
                self.job.set()
                self.status.set_label('Stopping… Waiting for the current operation to settle.')
            return
        if self.entry.tray.pending:
            return
        items = tuple(self.entry.tray.items)
        caption = self.entry.get_text().strip()
        prompt = caption or ('Describe the attached items.' if items else '')
        if not prompt:
            return
        if not self.root.is_dir():
            self.folder_title()
            self.status.set_label('Workspace unavailable. Choose a folder beside the model.')
            return
        base = ''
        try:
            connected = self.catalog.valid(self.catalog.active)
            # A shortcut is only for a request no model can answer. With a model
            # selected, every request goes to it: no phrase decides in advance.
            task = None if items else actions.direct(prompt,connected=connected,
                quick_web=self.policy['web'] and self.policy['online'],shortcuts=self.shortcuts)
            if task:
                if task['action']=='search' and not (self.policy['web'] and self.policy['online']):
                    raise ValueError('Enable Web access and Quick web results to use a search shortcut.')
                task,root = actions.target(task,self.root,self.places)
                if 'path' in task:
                    task['path'] = str(actions.local_folder(task,root))
            else:
                root = self.root
                if not connected:
                    self.status.set_label('Choose a model in the writing box or enable a provider in Provider Settings.')
                    self.entry.picker.popup()
                    return
                pid,model = self.catalog.active
                provider = self.catalog.providers[pid]
                base = provider['url']
                if pv.needs_consent(self.history,self.previous,provider) and share_with!=pv.identity(provider):
                    self.confirm_history(provider)
                    return
                if items and bundle is None:
                    self.prepare_attachments(items,provider)
                    return
                self.catalog.select([pid,model])
                self.persist()
        except (ValueError,OSError) as exc:
            self.status.set_label(str(exc))
            return
        self.entry.tray.clear()
        self.entry.set_text('')
        message = caption
        if items:
            message += ('\n\n' if caption else '')+'Attached · '+', '.join(i.name for i in items)
        direct = task is not None
        history = self.history+[dict(role='user',content=prompt)]
        prior = self.history
        saved_turn = self.history+[dict(role='user',content=message)]
        if not direct:
            # Checkpoint the turn before any tool runs. Direct results stay local.
            self.previous = pv.identity(provider)
            self.history = conversation.remember(saved_turn,'No final answer yet.',[],interrupted=True)
        self.add('You',message,items)
        private = self.last_direct if not task and not items else ''
        if task or items:
            self.last_direct = ''
        receipts = []
        declined = False
        preferences = self.catalog.preferences
        self.job = job = threading.Event()
        self.busy(True)
        policy = permissions.Policy(self.catalog.approval_mode,self.root,self.policy.copy(),
                                    private=bool(items))
        runtime.event('request','start')

        def progress(number):
            def update():
                if self.job is job:
                    self.step = f'Action {number} · '
            GLib.idle_add(update)

        def approve(task):
            nonlocal declined
            if job.is_set():
                return False
            reason = policy.reason(task,direct,root)
            if not direct and conversation.repeat_change(prior,task):
                reason = 'A similar change already finished before the interruption. Check before repeating it.'
            action = task['action']
            if not reason:
                def working():
                    if self.job is job:
                        self.activity(action)
                GLib.idle_add(working)
                runtime.event(action,'automatic')
                return permissions.AUTO
            decision = []
            GLib.idle_add(self.review,dict(task,reason=reason),decision,job,base,root,direct)
            while not decision:
                if job.wait(.1):
                    runtime.event(action,'cancelled')
                    return False
            allowed = bool(decision[0]) and not job.is_set()
            if allowed and decision[0]=='turn':
                policy.settings['confirm_changes'] = False
            if not allowed:
                declined = True
            runtime.event(action,'allowed' if allowed else 'denied')
            return allowed

        def show(title,text):
            completed = receipts.copy()
            def update():
                if self.job is job and not job.is_set():
                    heading = title
                    if not direct and title in ('Search','Page','Read','Shell','List','Find','Info'):
                        if not engine.result_failed(title.lower(),text):
                            heading += ' results'
                    if not direct:
                        self.history = conversation.remember(saved_turn,conversation.summary(completed),
                                                             completed,interrupted=True)
                    self.add(heading,text)
                    if direct:
                        self.last_direct = conversation.local_result(self.transcript)
                    else:
                        self.status.set_label(self.step+'Thinking…')
            GLib.idle_add(update)

        def finish(answer):
            if self.job is job:
                if job.is_set():
                    self.add('Stopped','No more steps will run. Check the current state before repeating a change.')
                    answer = None
                if not direct:
                    interrupted = not answer or isinstance(answer,engine.Paused)
                    note = answer or ('No final answer. '+conversation.summary(receipts))
                    if declined:
                        note = 'Approval declined. Do not retry the declined step. '+conversation.summary(receipts)
                    self.history = conversation.remember(saved_turn,note,receipts,interrupted=interrupted)
                    self.autosave()
                    self.last_direct = ''
                    runtime.event('request','denied' if declined else 'interrupted' if interrupted else 'success')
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
                        show(task['action'].title(),engine.perform(task,root,job))
                    runtime.event(task['action'],'success')
                    return
                tools = engine.available(bool(private),policy.settings['shell'],
                                         folders=bool(bundle and bundle.folders))
                if not policy.settings['online']:
                    tools = [name for name in tools if name not in ('page','search')]
                if job.is_set():
                    return
                key = self.keys.read(provider)
                if not job.is_set():
                    session = pv.Session(provider,model,key,tools)
                    outcome = engine.run(session,history,root,approve,show,job,preferences=preferences,
                                         private=private,receipts=receipts,names=tools,bundle=bundle,
                                         progress=progress)
                    answer = outcome
            except HTTPError as e:
                runtime.event(task['action'] if direct else 'provider','failed')
                if direct:
                    show('Source unavailable',f'HTTP {e.code}. Try another source or search term.')
                else:
                    show('Provider error',engine.provider_error(e.code))
            except URLError:
                runtime.event(task['action'] if direct else 'provider','unavailable')
                show('Connection failed','The search service could not be reached.' if direct else 'Check Provider Settings. For local use, start Ollama and install the selected model.')
            except Exception as e:
                runtime.event(task['action'] if direct else 'provider','failed')
                show('Request failed',engine.failure(e,root))
            finally:
                GLib.idle_add(finish,answer)
        threading.Thread(target=worker,daemon=True).start()


if __name__ == '__main__':
    runtime.configure('--verbose' in sys.argv)
    if '--verbose' in sys.argv:
        sys.argv.remove('--verbose')
    Agent(application_id='io.github.aliasaf_web.Agent').run()
