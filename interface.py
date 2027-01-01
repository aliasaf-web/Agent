"""Chat widgets for GTK4. All widget access happens on the main thread."""
import gi
gi.require_version('Gtk','4.0')
gi.require_version('Adw','1')
gi.require_version('Gdk','4.0')
from gi.repository import Adw, Gtk, Gdk, GLib, Pango
import presentation as fmt
from attachment_ui import Tray, sent_card
import storage

VERTICAL = Gtk.Orientation.VERTICAL
START = Gtk.Align.START
END = Gtk.Align.END
CSS = """
.agent-composer {
  background-color: @card_bg_color;
  border: 1px solid alpha(currentColor, 0.19);
  border-radius: 7px;
  padding: 11px 11px 8px 14px;
}
.agent-composer:focus-within { border-color: alpha(@accent_color, 0.8); }
.agent-composer textview, .agent-composer textview text { background-color: transparent; }
.agent-composer textview, .agent-hint, .agent-message { font-size: 1.055em; }
.agent-composer button { border-radius: 6px; }
.attachment-chip { background-color: alpha(currentColor, 0.065); padding: 6px 5px 6px 10px; border-radius: 8px; }
.attachment-file { background-color: alpha(@accent_bg_color, 0.12); border-radius: 12px; padding: 12px 16px; }
.attachment-image { border-radius: 12px; padding: 0; background-color: alpha(currentColor, 0.06); }
.attachment-image:hover { outline: 2px solid alpha(@accent_color, 0.75); }
.agent-composer .workspace { padding: 4px 8px; }
.agent-user {
  background-color: alpha(@accent_bg_color, 0.16);
  border-radius: 12px 12px 3px 12px;
  padding: 11px 15px;
}
.agent-source { border-radius: 9px; background-color: alpha(currentColor, 0.045); padding: 14px; }
.agent-source-title { font-size: 1.09em; font-weight: 700; }
.agent-copy { min-height: 22px; min-width: 22px; padding: 3px; }
.agent-code { background-color: alpha(currentColor, 0.06); border-radius: 8px; padding: 12px; }
.agent-sidebar button { padding: 7px 9px; }
.agent-sidebar .recent { border-radius: 9px; }
.agent-sidebar .recent.current-chat { background-color: alpha(@accent_bg_color, 0.19); }
.agent-sidebar .recent.current-chat .chat-title { font-weight: bold; }
.agent-sidebar .recent menubutton > button { padding: 6px; min-width: 20px; }
"""


def install_style():
    provider = Gtk.CssProvider()
    provider.load_from_string(CSS)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(),provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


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


def flat(icon, title, callback):
    b = Gtk.Button(css_classes=['flat'])
    b.set_child(Adw.ButtonContent(icon_name=icon,label=title))
    b.connect('clicked',callback)
    return b


class ChatRow(Gtk.Box):
    def __init__(self,caption,open_chat,manage):
        super().__init__(css_classes=['recent'])
        self.title = Gtk.Label(xalign=0,ellipsize=Pango.EllipsizeMode.END,css_classes=['chat-title'])
        self.open = Gtk.Button(child=self.title,hexpand=True,css_classes=['flat'])
        self.open.connect('clicked',open_chat)
        self.append(self.open)
        self.menu = Gtk.MenuButton(icon_name='view-more-horizontal-symbolic',has_frame=False)
        self.menu.set_create_popup_func(lambda button,*_:self.build_menu(button,manage))
        self.append(self.menu)
        self.set_title(caption)

    def set_title(self,caption):
        self.title.set_label(caption)
        self.open.set_tooltip_text(caption)
        self.menu.set_tooltip_text('Chat options · '+caption)

    def build_menu(self,button,manage):
        options = Gtk.Box(orientation=VERTICAL,spacing=2)
        def choose(action):
            button.popdown()
            manage(action)
        options.append(flat('document-edit-symbolic','Rename',lambda _:choose('rename')))
        delete = flat('user-trash-symbolic','Delete',lambda _:choose('delete'))
        delete.add_css_class('error')
        options.append(delete)
        button.set_popover(Gtk.Popover(child=options))


def copy_text(button,text):
    button.get_clipboard().set(text)
    button.set_icon_name('object-select-symbolic')
    GLib.timeout_add(1400,button.set_icon_name,'edit-copy-symbolic')


def copy_button(text, what='message'):
    b = Gtk.Button(icon_name='edit-copy-symbolic',tooltip_text='Copy '+what,
                   css_classes=['flat','agent-copy'],halign=START)
    b.connect('clicked',copy_text,text)
    return b


def code_block(text,language):
    box = Gtk.Box(orientation=VERTICAL,spacing=6,css_classes=['agent-code'])
    row = Gtk.Box(spacing=8)
    row.append(Gtk.Label(label=language or 'Code',xalign=0,hexpand=True,
                         ellipsize=Pango.EllipsizeMode.END,css_classes=['caption-heading']))
    row.append(copy_button(text,'code'))
    box.append(row)
    code = label(text,'monospace')
    code.set_wrap(False)
    box.append(Gtk.ScrolledWindow(child=code,propagate_natural_height=True,
                                 vscrollbar_policy=Gtk.PolicyType.NEVER))
    return box


def message(title,text,cards=(),fetch=None):
    if title.endswith(' results') and title.removesuffix(' results') in (
            'Search','News','Page','Read','Shell','List','Find','Info','Package Search'):
        kind = title.removesuffix(' results')
        caption = title
        if kind in ('News','Search'):
            count = sum(1 for *_,url in fmt.stories(text) if url)
            caption = f'{kind} · {count} '+('source' if count==1 else 'sources')
        elif kind=='Page' and fmt.host(text.partition('\n')[0]):
            caption = 'Read · '+fmt.host(text.partition('\n')[0])
        return Gtk.Expander(label=caption,expanded=False,child=padded(message(kind,text),6))
    block = Gtk.Box(orientation=VERTICAL,spacing=8)
    copy = copy_button(text)
    if title=='You':
        caption,cards = storage.displayed(text,cards)
        for card in cards:
            block.append(sent_card(card,fetch))
        if caption:
            bubble = label(caption,'agent-user')
            bubble.add_css_class('agent-message')
            bubble.set_max_width_chars(58)
            bubble.set_halign(END)
            block.append(bubble)
        copy.set_halign(END)
    else:
        block.append(label(title,'heading'))
        if title in ('News','Search'):
            for headline,stamp,summary,url in fmt.stories(text):
                card = Gtk.Box(orientation=VERTICAL,spacing=6,css_classes=['agent-source'])
                card.append(label(headline,'agent-source-title'))
                if stamp:
                    date = label(stamp,'caption')
                    date.add_css_class('dim-label')
                    card.append(date)
                if summary:
                    card.append(label(summary,'agent-message'))
                if url:
                    link = Gtk.LinkButton(uri=url,label='Open '+fmt.host(url),
                                          halign=START,tooltip_text=url)
                    card.append(link)
                block.append(card)
        elif title=='Page' and fmt.host(text.partition('\n')[0]):
            url,_,body = text.partition('\n')
            block.append(Gtk.LinkButton(uri=url,label='Open '+fmt.host(url),halign=START,tooltip_text=url))
            block.append(label(body,'agent-message'))
        elif title=='Agent':
            parts = list(fmt.blocks(text))
            if not any(body.strip() for _,body,_ in parts):
                block.append(label(text.strip() or 'No response received. Try again.'))
                parts = []
            for kind,body,language in parts:
                if kind=='code':
                    block.append(code_block(body,language))
                else:
                    part = label('', 'title-4' if kind=='heading' else 'agent-message')
                    part.set_markup(fmt.inline(body.replace('\x00','�')))
                    if body.strip() and not part.get_text().strip():
                        part.set_text(body)
                    block.append(part)
        else:
            block.append(label(text,'agent-message'))
    block.append(copy)
    return block


class Composer(Gtk.Box):
    def __init__(self,send,popover,report):
        super().__init__(orientation=VERTICAL,spacing=6,css_classes=['agent-composer'])
        self.tray = Tray(self,report)
        self.append(self.tray.preview)
        self.destination = Gtk.Label(xalign=0,visible=False,ellipsize=Pango.EllipsizeMode.END,
                                     css_classes=['caption','dim-label'])
        self.append(self.destination)
        self.editor = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR,accepts_tab=False,
                                   pixels_inside_wrap=3)
        self.buffer = self.editor.get_buffer()
        self.viewport = Gtk.ScrolledWindow(child=self.editor,min_content_height=42,
                   max_content_height=154,propagate_natural_height=True,
                   hscrollbar_policy=Gtk.PolicyType.NEVER)
        overlay = Gtk.Overlay(child=self.viewport)
        self.hint = Gtk.Label(label='Ask a question or describe a task…',xalign=0,
                   valign=START,can_target=False,ellipsize=Pango.EllipsizeMode.END,
                   css_classes=['agent-hint','dim-label'])
        overlay.add_overlay(self.hint)
        self.append(overlay)
        self.buffer.connect('changed',self.changed)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed',self.key_press,send)
        self.editor.add_controller(keys)
        row = Gtk.Box(spacing=4)
        row.append(self.tray.button)
        self.model_name = Gtk.Label(ellipsize=Pango.EllipsizeMode.END,max_width_chars=24)
        self.picker = Gtk.MenuButton(child=self.model_name,popover=popover,has_frame=False,
                        direction=Gtk.ArrowType.UP,always_show_arrow=True,tooltip_text='Switch model')
        row.append(self.picker)
        folder = Gtk.Box(spacing=6)
        folder.append(Gtk.Image(icon_name='folder-open-symbolic'))
        self.folder_name = Gtk.Label(max_width_chars=18,ellipsize=Pango.EllipsizeMode.MIDDLE)
        folder.append(self.folder_name)
        self.folder = Gtk.Button(child=folder,css_classes=['flat','workspace'])
        row.append(self.folder)
        row.append(Gtk.Box(hexpand=True))
        self.button = Gtk.Button(icon_name='go-up-symbolic',css_classes=['suggested-action'],
                                 tooltip_text='Send (Enter) · New line (Shift+Enter)',sensitive=False)
        self.button.connect('clicked',send)
        row.append(self.button)
        self.append(row)

    def key_press(self,controller,keyval,keycode,state,send):
        if (Gdk.keyval_to_lower(keyval)==Gdk.KEY_v and
                state & Gtk.accelerator_get_default_mod_mask()==Gdk.ModifierType.CONTROL_MASK):
            return self.tray.paste()
        if keyval in (Gdk.KEY_Return,Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            if self.button.get_sensitive():
                send()
            return True
        return False

    def get_text(self):
        return self.buffer.get_text(*self.buffer.get_bounds(),True)

    def set_text(self,text):
        self.buffer.set_text(text)

    def changed(self,*_):
        self.destination.set_visible(bool(self.tray.items))
        self.hint.set_visible(not self.buffer.get_char_count())
        text = self.get_text()
        self.button.set_sensitive(self.tray.working or
                                  (not self.tray.pending and bool(text.strip() or self.tray.items)))
        # Size even when the TextView only reports the size of its viewport.
        height = 42
        if text:
            layout = self.editor.create_pango_layout(text[:4096])
            layout.set_width(max(100,self.editor.get_width()-6)*Pango.SCALE)
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_spacing(3*Pango.SCALE)
            height = min(154,max(42,layout.get_pixel_size()[1]+4))
        self.viewport.set_min_content_height(height)

    def busy(self,state):
        self.editor.set_sensitive(not state)
        self.picker.set_sensitive(not state)
        self.tray.busy(state)
        self.changed()
        self.button.set_icon_name('media-playback-stop-symbolic' if state else 'go-up-symbolic')
        self.button.set_tooltip_text('Stop' if state else 'Send (Enter) · New line (Shift+Enter)')
        if not state:
            self.editor.grab_focus()
