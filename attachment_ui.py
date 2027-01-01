"""The composer attachment queue. GTK objects stay on the main thread."""
import threading
from gi.repository import Gtk, Gdk, GLib, Gio, Pango, GObject, Adw
from attachments import Item, MAX_ITEMS, IMAGES


def sent_card(card,fetch):
    name,kind = card['name'],card['kind']

    def load(large):
        data = fetch(card.get('preview'),large) if fetch else None
        if data:
            try:
                return Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
            except GLib.Error:
                pass
        return None

    if kind=='image' and (thumb:=load(False)):
        picture = Gtk.Picture(paintable=thumb,alternative_text=name,can_shrink=True)
        button = Gtk.Button(child=picture,halign=Gtk.Align.END,tooltip_text='Enlarge '+name,
                            overflow=Gtk.Overflow.HIDDEN,css_classes=['flat','attachment-image'])
        def enlarge(widget):
            texture = load(True) or thumb
            dialog = Adw.Dialog(title=name,content_width=940,content_height=650)
            view = Adw.ToolbarView()
            bar = Adw.HeaderBar()
            view.add_top_bar(bar)
            image = Gtk.Picture(paintable=texture,alternative_text=name,can_shrink=True)
            scroll = Gtk.ScrolledWindow(child=image,hscrollbar_policy=Gtk.PolicyType.NEVER,
                                       vscrollbar_policy=Gtk.PolicyType.NEVER)
            zoom = Gtk.ToggleButton(icon_name='zoom-original-symbolic',tooltip_text='Actual size')
            def toggle(button):
                full = button.get_active()
                policy = Gtk.PolicyType.AUTOMATIC if full else Gtk.PolicyType.NEVER
                image.set_can_shrink(not full)
                scroll.set_policy(policy,policy)
                button.set_icon_name('zoom-fit-best-symbolic' if full else 'zoom-original-symbolic')
                button.set_tooltip_text('Fit to window' if full else 'Actual size')
            zoom.connect('toggled',toggle)
            bar.pack_start(zoom)
            view.set_content(scroll)
            dialog.set_child(view)
            dialog.present(widget.get_root())
        button.connect('clicked',enlarge)
        return button

    row = Gtk.Box(spacing=12,halign=Gtk.Align.END,css_classes=['attachment-file'],tooltip_text=name)
    icon = {'folder':'folder-symbolic','image':'image-x-generic-symbolic'}.get(kind,'text-x-generic-symbolic')
    row.append(Gtk.Image(icon_name=icon,pixel_size=28,css_classes=['accent']))
    info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
    info.append(Gtk.Label(label=name,ellipsize=Pango.EllipsizeMode.MIDDLE,max_width_chars=31,
                          xalign=0,css_classes=['heading']))
    detail = 'Preview unavailable' if kind=='image' else card['detail']
    info.append(Gtk.Label(label=detail,xalign=0,ellipsize=Pango.EllipsizeMode.END,
                          max_width_chars=31,css_classes=['caption','dim-label']))
    row.append(info)
    return row


class Tray:
    def __init__(self,composer,report):
        self.composer = composer
        self.report = report
        self.items = []
        self.epoch = self.pending = self.serial = 0
        self.working = False
        self.row = Gtk.Box(spacing=6)
        self.preview = Gtk.ScrolledWindow(child=self.row,visible=False,propagate_natural_height=True,
                       max_content_height=78,vscrollbar_policy=Gtk.PolicyType.NEVER)
        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        self.button = Gtk.MenuButton(icon_name='list-add-symbolic',has_frame=False,
                       direction=Gtk.ArrowType.UP,tooltip_text='Attach files, folders or images',
                       popover=Gtk.Popover(child=options))
        for kind,title,icon in [('file','Attach files','text-x-generic-symbolic'),
                                ('folder','Attach folder','folder-symbolic'),
                                ('image','Attach images','image-x-generic-symbolic')]:
            line = Gtk.Box(spacing=10)
            line.append(Gtk.Image(icon_name=icon))
            line.append(Gtk.Label(label=title))
            button = Gtk.Button(child=line,css_classes=['flat'])
            button.connect('clicked',self.pick,kind,title)
            options.append(button)
        target = Gtk.DropTarget.new(Gdk.FileList,Gdk.DragAction.COPY)
        target.set_gtypes([Gdk.FileList,Gdk.Texture])
        target.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        target.connect('drop',self.drop)
        composer.add_controller(target)

    def pick(self,button,kind,title):
        self.button.popdown()
        dialog = Gtk.FileDialog(title=title)
        if kind=='image':
            images = Gtk.FileFilter(name='Images')
            for suffix in sorted(IMAGES):
                images.add_suffix(suffix[1:])
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(images)
            dialog.set_filters(filters)
        epoch = self.epoch
        def selected(dialog,res):
            if epoch!=self.epoch:
                return
            try:
                model = (dialog.select_multiple_folders_finish(res) if kind=='folder'
                         else dialog.open_multiple_finish(res))
                self.files([model.get_item(i) for i in range(model.get_n_items())])
            except GLib.Error as exc:
                if not exc.matches(Gtk.dialog_error_quark(),Gtk.DialogError.DISMISSED):
                    self.report('Could not open the selection.')
        choose = dialog.select_multiple_folders if kind=='folder' else dialog.open_multiple
        choose(self.composer.get_root(),None,selected)

    def drop(self,controller,value,x,y):
        if self.working:
            return False
        if isinstance(value,Gdk.FileList):
            self.files(value.get_files())
        elif isinstance(value,Gdk.Texture):
            self.image(value)
        else:
            return False
        return True

    def paste(self):
        clipboard = self.composer.get_clipboard()
        formats = clipboard.get_formats()
        epoch = self.epoch
        files = formats.contain_gtype(Gdk.FileList)
        # Local GTK sources can advertise a concrete type such as GdkMemoryTexture.
        texture = next((t for t in formats.get_gtypes() if GObject.type_is_a(t,Gdk.Texture)),None)
        value_type = Gdk.FileList if files else texture
        def ready(clipboard,res):
            if epoch!=self.epoch or self.working:
                return
            try:
                if value_type:
                    value = clipboard.read_value_finish(res)
                    if hasattr(value,'get_value'):
                        value = value.get_value()
                    if files:
                        self.files(value.get_files())
                    else:
                        self.image(value)
                else:
                    self.image(clipboard.read_texture_finish(res))
            except (AttributeError,GLib.Error):
                self.report('Could not paste this attachment.')
        if value_type:
            clipboard.read_value_async(value_type,GLib.PRIORITY_DEFAULT,None,ready)
        elif any(mime in formats.get_mime_types() for mime in ('image/png','image/jpeg','image/webp')):
            clipboard.read_texture_async(None,ready)
        else:
            return False
        return True

    def image(self,texture):
        if texture.get_width()*texture.get_height()>32_000_000:
            self.report('Choose an image up to 32 megapixels.')
            return
        self.serial += 1
        name = f'Clipboard {self.serial}.png'
        data = texture.save_to_png_bytes().get_data()
        self.enqueue([lambda:Item.pasted(name,data)])

    def files(self,files):
        paths = [f.get_path() for f in files]
        if not all(paths):
            self.report('Choose local files or folders.')
            return
        self.enqueue([lambda path=p:Item.local(path) for p in paths])

    def enqueue(self,loaders):
        if self.working or not loaders:
            return
        if len(self.items)+self.pending+len(loaders)>MAX_ITEMS:
            self.report('Attach up to 12 items per message.')
            return
        epoch = self.epoch
        self.pending += len(loaders)
        self.report('Adding attachments…')
        self.composer.changed()

        def loaded(items,errors):
            if epoch!=self.epoch:
                return
            self.pending -= len(loaders)
            for item in items:
                if item.path and any(i.path==item.path for i in self.items):
                    errors.append('Already attached · '+item.name)
                    continue
                self.items.append(item)
                self.row.append(self.card(item))
            self.preview.set_visible(bool(self.items))
            self.report(errors[0] if errors else '')
            self.composer.changed()
            self.composer.editor.grab_focus()

        def worker():
            items,errors = [],[]
            for load in loaders:
                try:
                    items.append(load())
                except Exception as exc:
                    errors.append(str(exc))
            GLib.idle_add(loaded,items,errors)
        threading.Thread(target=worker,daemon=True).start()

    def card(self,item):
        card = Gtk.Box(spacing=7,css_classes=['attachment-chip'],tooltip_text=str(item.path or item.name))
        if item.preview:
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(item.preview))
            icon = Gtk.Image.new_from_paintable(texture)
            icon.set_pixel_size(38)
        else:
            icon = Gtk.Image(icon_name='folder-symbolic' if item.kind=='folder' else 'text-x-generic-symbolic',
                             pixel_size=24)
        card.append(icon)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,valign=Gtk.Align.CENTER)
        info.append(Gtk.Label(label=item.name,xalign=0,max_width_chars=21,
                              ellipsize=Pango.EllipsizeMode.MIDDLE,css_classes=['heading']))
        info.append(Gtk.Label(label=item.detail,xalign=0,max_width_chars=26,
                              ellipsize=Pango.EllipsizeMode.END,css_classes=['caption','dim-label']))
        card.append(info)
        remove = Gtk.Button(icon_name='window-close-symbolic',valign=Gtk.Align.CENTER,
                            tooltip_text='Remove '+item.name,css_classes=['flat','circular','agent-copy'])
        def discard(*_):
            self.items.remove(item)
            self.row.remove(card)
            self.preview.set_visible(bool(self.items))
            self.report('')
            self.composer.changed()
            self.composer.editor.grab_focus()
        remove.connect('clicked',discard)
        card.append(remove)
        return card

    def clear(self):
        self.epoch += 1
        self.items.clear()
        self.pending = 0
        while self.row.get_first_child():
            self.row.remove(self.row.get_first_child())
        self.preview.set_visible(False)
        self.composer.changed()

    def busy(self,state):
        self.working = state
        self.button.set_sensitive(not state)
        self.row.set_sensitive(not state)
