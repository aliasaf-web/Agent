"""Provider editor and searchable model picker."""
import threading
from urllib.error import HTTPError, URLError

import interface as ui
from interface import Adw, Gtk, GLib, Pango
import engine
import providers as pv


def failure(exc):
    if isinstance(exc,HTTPError):
        return engine.provider_error(exc.code)
    if isinstance(exc,(URLError,TimeoutError)):
        return 'Server unavailable. Check the URL and connection.'
    if type(exc) is ValueError:
        return str(exc)
    return 'Model discovery unavailable. Enter a model ID manually.'


def background(work,done):
    def worker():
        try:
            value = work()
        except Exception as exc:
            GLib.idle_add(done,None,failure(exc))
        else:
            GLib.idle_add(done,value,'')
    threading.Thread(target=worker,daemon=True).start()


def summary(p,keys):
    status = 'Enabled' if p['enabled'] else 'Disabled'
    if pv.identity(p) in keys.session:
        status += ' · Session key only'
    elif p['stored']:
        status += ' · Key saved'
    elif p['kind'] in pv.FIXED:
        status += ' · Key required'
    return status+' · '+str(len(pv.choices(p)))+' models'


class Editor:
    def __init__(self,app):
        self.app = app
        self.dialog = Adw.Dialog(title='Provider Settings',content_width=590,content_height=610)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.dialog.set_child(view)
        self.box = Gtk.Box(orientation=ui.VERTICAL,spacing=12)
        view.set_content(Gtk.ScrolledWindow(child=ui.padded(self.box),vexpand=True,
                                            hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.box.append(ui.label('Enable a provider, enter its key and choose Save. Keys are stored in your desktop keyring. Leave a saved key blank to keep it.','dim-label'))
        for kind,old_url in app.catalog.changed_endpoints.items():
            self.box.append(ui.label(pv.PRESETS[kind][0]+' changed its server address. '
                'The old key remains linked to '+old_url+'. Check the new URL before entering a key.','warning'))
        for pid,p in app.catalog.providers.items():
            self.row(pid,p)
        self.dialog.present(app.win)

    def row(self,pid,p):
        group = Adw.PreferencesGroup()
        self.box.append(group)
        kind = p['kind']
        title = pv.PRESETS[kind][0] if ':' not in pid else pv.name(p)
        row = Adw.ExpanderRow(title=title,subtitle=summary(p,self.app.keys),use_markup=False)
        group.add(row)
        enabled = Adw.SwitchRow(title='Enabled',active=p['enabled'])
        row.add_row(enabled)
        url = Adw.EntryRow(title='API base URL · include version',text=p['url'],
                           editable=kind not in pv.FIXED)
        row.add_row(url)
        key = Adw.PasswordEntryRow(title='API key' if kind in pv.FIXED else 'API key · optional')
        row.add_row(key)
        url.connect('changed',lambda *_:key.set_text(''))
        key.connect('changed',lambda w:enabled.set_active(True) if w.get_text() else None)
        manual = Adw.EntryRow(title='Manual model IDs · comma separated',text=', '.join(p['manual']))
        row.add_row(manual)
        status = ui.label('Test checks access to the model list. Save also refreshes this provider.','caption')
        bar = Gtk.Box(spacing=6,homogeneous=True)
        for title,op in [('Test connection','test'),('Refresh models','refresh'),('Save','save')]:
            b = Gtk.Button(label=title)
            if op=='save':
                b.add_css_class('suggested-action')
            b.connect('clicked',lambda _,action=op:run(action))
            bar.append(b)
        body = Gtk.Box(orientation=ui.VERTICAL,spacing=8)
        body.append(bar)
        body.append(status)
        forget = Gtk.Button(label='Forget saved key',halign=ui.START,css_classes=['flat','error'])
        forget.set_visible(p['stored'] or pv.identity(p) in self.app.keys.session)
        def forget_click(button):
            if button.get_label()=='Forget saved key':
                button.set_label('Confirm removal')
            else:
                run('forget')
        forget.connect('clicked',forget_click)
        body.append(forget)
        row.add_row(Gtk.ListBoxRow(child=ui.padded(body,12),activatable=False,selectable=False))

        def run(op,accept_unverified=False):
            old = self.app.catalog.providers[pid]
            entered = key.get_text().strip()
            try:
                base = pv.endpoint(url.get_text()) if op!='forget' else old['url']
            except ValueError as exc:
                status.set_label(str(exc))
                return
            draft = dict(old) if old['url']==base else pv.spec(kind,base)
            if op!='forget':
                draft['enabled'] = enabled.get_active()
                draft['manual'] = list(dict.fromkeys(x.strip() for x in manual.get_text().split(',') if x.strip()))
            if op=='save' and base!=old['url'] and (old['stored'] or pv.identity(old) in self.app.keys.session):
                status.set_label('Forget the old key before replacing this server address.')
                return
            if op=='refresh' and (entered or base!=old['url']):
                status.set_label('Save your changes before refreshing.')
                return
            if op=='save' and draft['enabled'] and not entered and kind in pv.FIXED and not (
                    draft['stored'] or pv.identity(draft) in self.app.keys.session):
                status.set_label('Enter an API key before enabling this provider.')
                return
            self.box.set_sensitive(False)
            self.dialog.set_can_close(False)
            status.set_label('Checking provider…' if op in ('save','test','refresh') else 'Removing key…')

            def work():
                if op=='forget':
                    self.app.keys.forget(draft)
                    if kind in pv.FIXED:
                        draft['enabled'] = False
                    return 'Key removed.'
                # Keep an existing key if a replacement fails authentication.
                models = None
                problem = ''
                if op!='save' or draft['enabled'] or entered:
                    try:
                        secret = entered or self.app.keys.read(draft)
                        models = pv.discover(draft,secret)
                    except Exception as exc:
                        if entered and not accept_unverified:
                            if op=='save':
                                return ('unverified',failure(exc))
                            raise
                        problem = failure(exc)
                note = ''
                if op=='save':
                    note = 'Saved. '
                    if entered and not self.app.keys.store(draft,entered):
                        note = 'Keyring unavailable. Key is for this session only. '
                    if not draft['enabled']:
                        return note+'Provider disabled.'
                if problem:
                    return note+problem+' You can use a manual model ID.'
                if op!='test':
                    draft['models'] = models
                return note+f'Connected · {len(models)} models found.'+(' Use a manual ID if needed.' if not models else '')

            def done(result,error):
                self.dialog.set_can_close(True)
                self.box.set_sensitive(True)
                if error:
                    status.set_label(error)
                    return
                if isinstance(result,tuple):
                    confirm = Adw.AlertDialog.new('Save an unverified key?',
                        result[1]+' Saving replaces the key for this provider. Cancel keeps the current key.')
                    confirm.add_response('cancel','Cancel')
                    confirm.add_response('save','Save anyway')
                    confirm.set_default_response('cancel')
                    confirm.set_close_response('cancel')
                    confirm.connect('response',lambda _,response:run('save',True) if response=='save' else None)
                    confirm.present(self.app.win)
                    status.set_label('The current key is unchanged.')
                    return
                if op!='test':
                    if op=='refresh':
                        draft.update(enabled=old['enabled'],manual=old['manual'])
                    self.app.catalog.update(pid,draft)
                    if op in ('forget','save'):
                        key.set_text('')
                        enabled.set_active(draft['enabled'])
                    if op=='save' and draft['enabled'] and pv.choices(draft):
                        if not self.app.catalog.active and (draft['manual'] or len(draft['models'])==1):
                            self.app.catalog.select([pid,pv.choices(draft)[0]])
                    if not self.app.persist():
                        result = 'Could not save settings to disk.'
                    self.app.model_title()
                    row.set_subtitle(summary(draft,self.app.keys))
                    forget.set_visible(draft['stored'] or pv.identity(draft) in self.app.keys.session)
                    forget.set_label('Forget saved key')
                status.set_label(result)
            background(work,done)


class Picker(Gtk.Popover):
    def __init__(self,app):
        super().__init__()
        self.app = app
        box = Gtk.Box(orientation=ui.VERTICAL,spacing=7)
        self.set_child(box)
        top = Gtk.Box(spacing=4)
        self.search = Gtk.SearchEntry(placeholder_text='Search models',hexpand=True)
        self.search.connect('search-changed',self.render)
        top.append(self.search)
        self.refresh = Gtk.Button(icon_name='view-refresh-symbolic',tooltip_text='Refresh enabled providers',
                                  css_classes=['flat'])
        self.refresh.connect('clicked',self.reload)
        top.append(self.refresh)
        box.append(top)
        self.status = ui.label('','caption')
        self.status.set_visible(False)
        box.append(self.status)
        self.scroll = Gtk.ScrolledWindow(width_request=320,min_content_height=236,max_content_height=320,
                            propagate_natural_height=True,hscrollbar_policy=Gtk.PolicyType.NEVER)
        box.append(self.scroll)
        box.append(ui.flat('preferences-system-symbolic','Provider Settings',app.open_settings))
        self.connect('show',self.opened)
        self.updating = False

    def opened(self,*_):
        self.search.set_text('')
        if not self.updating:
            self.status.set_visible(False)
        self.render()
        self.search.grab_focus()

    def render(self,*_):
        box = Gtk.Box(orientation=ui.VERTICAL,spacing=2)
        catalog = self.app.catalog
        for title,pairs in catalog.groups(self.search.get_text()):
            box.append(ui.padded(ui.label(title,'caption-heading'),5))
            for pair in pairs:
                pid,model = pair
                row = Gtk.Box(spacing=3)
                extra = pv.PRESETS[catalog.providers[pid]['kind']][0]
                caption = model+' · '+extra if title in ('Recent','Favourites') else model
                if pair==catalog.active:
                    caption = '✓  '+caption
                b = Gtk.Button(child=Gtk.Label(label=caption,ellipsize=Pango.EllipsizeMode.END,xalign=0),
                               css_classes=['flat'],hexpand=True,tooltip_text=model+'\n'+catalog.providers[pid]['url'])
                b.connect('clicked',lambda _,item=pair:self.choose(item))
                row.append(b)
                starred = pair in catalog.stars
                star = Gtk.Button(icon_name='starred-symbolic' if starred else 'non-starred-symbolic',
                                  tooltip_text='Remove favourite' if starred else 'Add favourite',css_classes=['flat'])
                star.connect('clicked',lambda _,item=pair:self.star(item))
                row.append(star)
                box.append(row)
        if box.get_first_child() is None:
            box.append(ui.padded(ui.label('No matching models.' if self.search.get_text() else
                        'Enable and save a provider in Provider Settings to load its models.','dim-label')))
        self.scroll.set_child(box)

    def choose(self,pair):
        self.popdown()
        self.app.catalog.select(pair)
        self.app.persist()
        self.app.model_title()
        self.app.entry.editor.grab_focus()

    def star(self,pair):
        stars = self.app.catalog.stars
        if pair in stars:
            stars.remove(pair)
        else:
            stars.append(pair)
        self.app.persist()
        self.render()

    def reload(self,*_):
        if self.updating:
            return
        enabled = [(i,p) for i,p in self.app.catalog.providers.items() if p['enabled']]
        self.status.set_visible(True)
        if not enabled:
            self.status.set_label('Enable a provider first.')
            return
        self.updating = True
        self.refresh.set_sensitive(False)
        self.status.set_label('Refreshing models…')
        pending = set(i for i,_ in enabled)
        failures = []
        def finish(pid,source,models,error):
            pending.remove(pid)
            if self.app.catalog.providers[pid] is source:
                if error:
                    failures.append(pv.name(source))
                else:
                    self.app.catalog.update(pid,dict(source,models=models))
            if not pending:
                self.updating = False
                self.refresh.set_sensitive(True)
                self.app.persist()
                self.app.model_title()
                self.render()
                self.status.set_label('Refresh failed for '+', '.join(failures)+'. Check Provider Settings.'
                                      if failures else 'Model lists refreshed.')
        for pid,p in enabled:
            background(lambda item=p:pv.discover(item,self.app.keys.read(item)),
                       lambda value,error,i=pid,source=p:finish(i,source,value,error))
