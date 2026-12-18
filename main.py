"""
GPS Packet Sender — mobile (KivyMD) build.

Same job as the desktop tool, rebuilt for Android: fill in the device, drop a
location (or paste a Google Maps link), and Send. Sending also polls the Mines
VTS portal on the same interval so you can watch the signal land — all from the
phone. All non-UI logic lives in gps_logic.py and is shared with the desktop.
"""

import threading
from datetime import datetime

from kivy.core.window import Window
from kivy.clock import mainthread
from kivy.metrics import dp
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from kivymd.app import MDApp
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.card import MDCard, MDSeparator
from kivymd.uix.label import MDLabel
from kivymd.uix.textfield import MDTextField
from kivymd.uix.button import MDRaisedButton, MDFlatButton
from kivymd.uix.selectioncontrol import MDCheckbox
from kivymd.uix.toolbar import MDTopAppBar
from kivymd.uix.menu import MDDropdownMenu
from kivymd.uix.dropdownitem import MDDropDownItem

import gps_logic as L

Window.softinput_mode = "below_target"   # keep fields above the keyboard


class GpsApp(MDApp):
    def build(self):
        # Show any startup error on screen instead of crashing silently.
        try:
            return self._build()
        except Exception:
            import traceback
            return self._error_screen(traceback.format_exc())

    def _error_screen(self, tb):
        from kivy.core.window import Window
        from kivy.uix.scrollview import ScrollView
        from kivy.uix.label import Label
        Window.clearcolor = (1, 1, 1, 1)
        lbl = Label(text="Startup error:\n\n" + tb, size_hint_y=None,
                    halign="left", valign="top", font_size="12sp",
                    color=(0.1, 0.1, 0.1, 1), padding=(dp(10), dp(10)))
        def _fit(*_):
            lbl.text_size = (lbl.width - dp(20), None)
            lbl.height = lbl.texture_size[1] + dp(40)
        lbl.bind(width=_fit, texture_size=_fit)
        sv = ScrollView()
        sv.add_widget(lbl)
        return sv

    def _build(self):
        self.title = "GPS Packet Sender"
        self.theme_cls.theme_style = "Light"
        self.theme_cls.primary_palette = "Indigo"
        self.theme_cls.primary_hue = "600"
        self.stop_event = threading.Event()
        Window.clearcolor = (0.937, 0.945, 0.957, 1)   # soft grey-blue page

        root = MDBoxLayout(orientation="vertical")
        root.add_widget(MDTopAppBar(
            title="GPS Packet Sender", anchor_title="left", elevation=3,
            md_bg_color=self.theme_cls.primary_color))

        scroll = ScrollView()
        self.root_box = MDBoxLayout(
            orientation="vertical", adaptive_height=True,
            padding=dp(14), spacing=dp(14))
        scroll.add_widget(self.root_box)
        root.add_widget(scroll)

        self._build_header()
        self._build_server()
        self._build_device()
        self._build_location()
        self._build_timestamp()
        self._build_advanced()
        self._build_send_verify()
        self._build_log()
        return root

    # -- small builders ---------------------------------------------------
    def _card(self, title):
        # MDCard (KivyMD 1.1.1) has no adaptive_height; size to content via
        # minimum_height -> height.
        card = MDCard(orientation="vertical", padding=dp(16), spacing=dp(10),
                      size_hint_y=None, elevation=2, radius=[dp(14)],
                      md_bg_color=(1, 1, 1, 1))
        card.bind(minimum_height=card.setter("height"))
        if title:
            card.add_widget(MDLabel(
                text=title, bold=True, adaptive_height=True, font_style="Subtitle1",
                theme_text_color="Custom", text_color=self.theme_cls.primary_color))
        self.root_box.add_widget(card)
        return card

    def _mk_field(self, hint, value="", **kw):
        # One consistent field style everywhere: filled, dark readable text.
        return MDTextField(
            hint_text=hint, text=value, mode="fill",
            fill_color_normal=(0.945, 0.953, 0.965, 1),
            fill_color_focus=(0.91, 0.93, 0.98, 1),
            text_color_normal=(0.13, 0.15, 0.20, 1),
            text_color_focus=(0.13, 0.15, 0.20, 1),
            hint_text_color_normal=(0.45, 0.48, 0.54, 1),
            line_color_focus=self.theme_cls.primary_color,
            radius=[dp(10), dp(10), 0, 0], **kw)

    def _field(self, parent, hint, value="", **kw):
        tf = self._mk_field(hint, value, **kw)
        parent.add_widget(tf)
        return tf

    # -- sections ---------------------------------------------------------
    def _build_header(self):
        self.root_box.add_widget(MDLabel(
            text="Fill in the device, drop a location, and send.",
            theme_text_color="Secondary", adaptive_height=True, font_style="Caption"))

    def _build_server(self):
        c = self._card("Server")
        self.ti_host = self._field(c, "Host / IP", L.DEFAULT_HOST)
        self.ti_port = self._field(c, "Port", L.DEFAULT_PORT, input_filter="int")

    def _build_device(self):
        c = self._card("Device")
        vrow = MDBoxLayout(adaptive_height=True, size_hint_y=None, spacing=dp(8),
                           padding=(0, dp(4)))
        vrow.add_widget(MDLabel(text="Vendor", size_hint_x=None, width=dp(72),
                                pos_hint={"center_y": 0.5},
                                theme_text_color="Secondary"))
        # NB: passing text= to the constructor crashes (on_text fires before the
        # widget's label_item id exists); set it after init via set_item().
        self.vendor_item = MDDropDownItem(pos_hint={"center_y": 0.5})
        self.vendor_item.set_item(L.VENDORS[0])
        self.vendor_item.bind(on_release=lambda *_: self.vendor_menu.open())
        vrow.add_widget(self.vendor_item)
        vrow.add_widget(MDLabel())   # spacer pushes dropdown to the left
        c.add_widget(vrow)
        self.vendor_menu = MDDropdownMenu(
            caller=self.vendor_item, width_mult=3,
            items=[{"viewclass": "OneLineListItem", "text": v, "height": dp(48),
                    "on_release": (lambda x=v: self._set_vendor(x))}
                   for v in L.VENDORS])
        self.ti_imei = self._field(c, "IMEI", L.DEFAULT_IMEI)
        self.ti_vehicle = self._field(c, "Vehicle No.", L.DEFAULT_VEHICLE)

    def _set_vendor(self, v):
        self.vendor_item.set_item(v)
        self.vendor_menu.dismiss()

    def _build_location(self):
        c = self._card("Location")
        row = MDBoxLayout(adaptive_height=True, size_hint_y=None, spacing=dp(8))
        self.ti_maplink = self._mk_field("Google Maps link")
        row.add_widget(self.ti_maplink)
        row.add_widget(MDRaisedButton(
            text="Extract", md_bg_color=self.theme_cls.primary_color,
            size_hint_x=None, width=dp(96), pos_hint={"center_y": 0.55},
            on_release=lambda *_: self._on_extract()))
        c.add_widget(row)
        c.add_widget(MDLabel(
            text="Paste a Maps link and tap Extract — or type coordinates.",
            theme_text_color="Secondary", adaptive_height=True, font_style="Caption"))
        latrow = MDBoxLayout(adaptive_height=True, size_hint_y=None, spacing=dp(10))
        self.ti_lat = self._mk_field("Latitude", L.DEFAULT_LAT)
        latrow.add_widget(self.ti_lat)
        latrow.add_widget(MDLabel(text="N", bold=True, size_hint_x=None, width=dp(24),
                                  halign="center", theme_text_color="Custom",
                                  text_color=self.theme_cls.primary_color))
        c.add_widget(latrow)
        lngrow = MDBoxLayout(adaptive_height=True, size_hint_y=None, spacing=dp(10))
        self.ti_long = self._mk_field("Longitude", L.DEFAULT_LONG)
        lngrow.add_widget(self.ti_long)
        lngrow.add_widget(MDLabel(text="E", bold=True, size_hint_x=None, width=dp(24),
                                  halign="center", theme_text_color="Custom",
                                  text_color=self.theme_cls.primary_color))
        c.add_widget(lngrow)

    def _build_timestamp(self):
        c = self._card("Timestamp (UTC)")
        row = MDBoxLayout(adaptive_height=True, size_hint_y=None, spacing=dp(8))
        self.cb_auto = MDCheckbox(size_hint=(None, None), size=(dp(40), dp(40)), active=True)
        self.cb_auto.bind(active=lambda *_: self._toggle_time())
        row.add_widget(self.cb_auto)
        row.add_widget(MDLabel(text="Use current UTC time (recommended)", adaptive_height=True))
        c.add_widget(row)
        d, t = L.utc_now_fields()
        self.ti_date = self._field(c, "Date (DDMMYYYY)", d)
        self.ti_time = self._field(c, "Time (HHMMSS)", t)
        self._toggle_time()

    def _build_advanced(self):
        # Collapsible accordion — rarely used, so collapsed by default.
        self.adv_open = False
        card = MDCard(orientation="vertical", padding=dp(8), spacing=dp(6),
                      size_hint_y=None, elevation=2, radius=[dp(14)],
                      md_bg_color=(1, 1, 1, 1))
        card.bind(minimum_height=card.setter("height"))
        self.adv_card = card
        self.adv_toggle_btn = MDFlatButton(
            text="\u25b8  Advanced settings",
            theme_text_color="Custom", text_color=self.theme_cls.primary_color,
            on_release=lambda *_: self._toggle_advanced())
        card.add_widget(self.adv_toggle_btn)
        self.adv_box = MDBoxLayout(orientation="vertical", adaptive_height=True,
                                   size_hint_y=None, spacing=dp(10),
                                   padding=(dp(8), 0, dp(8), dp(8)))
        self.ti_firmware = self._field(self.adv_box, "Firmware", L.DEFAULT_FIRMWARE)
        self.ti_protocol = self._field(self.adv_box, "Protocol", L.DEFAULT_PROTOCOL)
        self.ti_speed = self._field(self.adv_box, "Speed", "0.0")
        self.ti_checksum = self._field(self.adv_box, "Checksum", "513C")
        self.root_box.add_widget(card)   # adv_box added only when expanded

    def _toggle_advanced(self):
        self.adv_open = not self.adv_open
        if self.adv_open:
            self.adv_card.add_widget(self.adv_box)
            self.adv_toggle_btn.text = "\u25be  Advanced settings"
        else:
            self.adv_card.remove_widget(self.adv_box)
            self.adv_toggle_btn.text = "\u25b8  Advanced settings"

    def _build_send_verify(self):
        c = self._card("Send & Verify")
        btns = MDBoxLayout(adaptive_height=True, size_hint_y=None, spacing=dp(12))
        self.btn_send = MDRaisedButton(
            text="Send", md_bg_color=self.theme_cls.primary_color, font_size="16sp",
            size_hint=(0.5, None), height=dp(48), on_release=lambda *_: self._on_send())
        self.btn_stop = MDRaisedButton(
            text="Stop", md_bg_color=(0.85, 0.30, 0.30, 1), font_size="16sp",
            disabled=True, size_hint=(0.5, None), height=dp(48),
            on_release=lambda *_: self._on_stop())
        btns.add_widget(self.btn_send)
        btns.add_widget(self.btn_stop)
        c.add_widget(btns)

        rep = MDBoxLayout(adaptive_height=True, size_hint_y=None, spacing=dp(6))
        self.cb_repeat = MDCheckbox(size_hint=(None, None), size=(dp(36), dp(36)),
                                    active=True, pos_hint={"center_y": 0.5})
        rep.add_widget(self.cb_repeat)
        rep.add_widget(MDLabel(text="Repeat & verify every", size_hint_x=None,
                               width=dp(150), pos_hint={"center_y": 0.5}))
        self.ti_interval = self._mk_field("", "10", input_filter="float",
                                          size_hint_x=None, width=dp(64),
                                          pos_hint={"center_y": 0.5})
        rep.add_widget(self.ti_interval)
        rep.add_widget(MDLabel(text="sec", size_hint_x=None, width=dp(40),
                               pos_hint={"center_y": 0.5}))
        rep.add_widget(MDLabel())   # spacer
        c.add_widget(rep)

        self.lbl_status = MDLabel(text="Idle", theme_text_color="Secondary",
                                  adaptive_height=True, font_style="Caption")
        c.add_widget(self.lbl_status)
        c.add_widget(MDSeparator())
        c.add_widget(MDLabel(
            text="Mines portal — live device status", bold=True, adaptive_height=True,
            font_style="Subtitle2", theme_text_color="Custom",
            text_color=self.theme_cls.primary_color))
        self.lbl_verify = MDLabel(text="Press Send to begin live verification.",
                                  theme_text_color="Secondary", adaptive_height=True,
                                  font_style="Caption")
        c.add_widget(self.lbl_verify)
        self.results = MDBoxLayout(orientation="vertical", adaptive_height=True,
                                   size_hint_y=None, spacing=dp(2))
        c.add_widget(self.results)

    def _build_log(self):
        c = self._card("Activity log")
        self.log = TextInput(readonly=True, size_hint_y=None, height=dp(160),
                             background_color=(0.95, 0.96, 0.97, 1),
                             foreground_color=(0.12, 0.16, 0.22, 1), font_size=dp(12))
        c.add_widget(self.log)

    # -- helpers ----------------------------------------------------------
    def _collect(self):
        return {
            "vendor": (self.vendor_item.current_item or self.vendor_item.text).strip(),
            "imei": self.ti_imei.text.strip(),
            "vehicle": self.ti_vehicle.text.strip(),
            "lat": self.ti_lat.text.strip(),
            "lat_dir": "N",
            "long": self.ti_long.text.strip(),
            "long_dir": "E",
            "firmware": self.ti_firmware.text.strip(),
            "protocol": self.ti_protocol.text.strip(),
            "speed": self.ti_speed.text.strip(),
            "checksum": self.ti_checksum.text.strip(),
        }

    def _toggle_time(self):
        auto = self.cb_auto.active
        self.ti_date.disabled = auto
        self.ti_time.disabled = auto
        if auto:
            d, t = L.utc_now_fields()
            self.ti_date.text, self.ti_time.text = d, t

    def _time_fields(self):
        if self.cb_auto.active:
            return L.utc_now_fields()
        return self.ti_date.text.strip(), self.ti_time.text.strip()

    @mainthread
    def _log(self, text):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log.text += f"[{ts}] {text}\n"

    @mainthread
    def _set_status(self, text):
        self.lbl_status.text = text

    @mainthread
    def _set_verify(self, text):
        self.lbl_verify.text = text

    # -- maps extraction --------------------------------------------------
    def _on_extract(self):
        link = self.ti_maplink.text.strip()
        if not link:
            return
        if L._is_short_link(link):
            self._set_verify("Expanding link…")
            threading.Thread(target=self._extract_worker, args=(link,), daemon=True).start()
        else:
            self._apply_link(link)

    def _extract_worker(self, link):
        try:
            final_url, body = L.expand_short_link(link)
        except Exception as e:
            self._log(f"[link] couldn't expand short link: {e}")
            return
        for cand in (final_url, body):
            try:
                self._apply_coords(L.parse_gmaps_link(cand)); return
            except ValueError:
                continue
        self._log("[link] no coordinates found in that link.")

    def _apply_link(self, link):
        try:
            self._apply_coords(L.parse_gmaps_link(link))
        except ValueError as e:
            self._log(f"[link] {e}")

    @mainthread
    def _apply_coords(self, coords):
        lat, _latd, lng, _lngd = coords   # direction fixed N / E
        self.ti_lat.text, self.ti_long.text = lat, lng
        self._log(f"Extracted {lat} N, {lng} E from link.")

    # -- send + verify ----------------------------------------------------
    def _on_send(self):
        v = self._collect()
        if not v["imei"] or not v["vehicle"] or not v["vendor"]:
            self._log("[send] IMEI, Vehicle and Vendor are required.")
            return
        try:
            float(v["lat"]); float(v["long"]); int(self.ti_port.text)
        except ValueError:
            self._log("[send] Check coordinates and port.")
            return

        self.stop_event.clear()
        self.btn_send.disabled = True
        self.btn_stop.disabled = False
        repeat = self.cb_repeat.active
        try:
            interval = float(self.ti_interval.text) if repeat else 0.0
        except ValueError:
            interval = 10.0

        host, port = self.ti_host.text.strip(), self.ti_port.text.strip()
        threading.Thread(target=self._send_worker,
                         args=(host, port, v, repeat, interval), daemon=True).start()

        search = v["vehicle"] or v["imei"]
        poll_interval = interval if (repeat and interval > 0) else 10
        if not L.HAVE_CRYPTO:
            self._set_verify("Verification unavailable (crypto backend missing).")
        elif search:
            threading.Thread(target=self._verify_poll_worker,
                             args=(search, poll_interval, repeat), daemon=True).start()

    def _on_stop(self):
        self.stop_event.set()
        self._log("Stopping after current cycle…")

    def _send_worker(self, host, port, v, repeat, interval):
        L.send_packets(host, port, v, lambda k, t: self._cb(k, t),
                       self.stop_event.is_set, repeat, interval)
        self._done()

    def _cb(self, kind, text):
        if kind == "log":
            self._log(text)
        else:
            self._set_status(text)

    @mainthread
    def _done(self):
        self.btn_send.disabled = False
        self.btn_stop.disabled = True

    def _verify_poll_worker(self, search, interval, repeat):
        import time
        while not self.stop_event.is_set():
            self._set_verify("Checking Mines portal…")
            try:
                out = L.fetch_device_signal_status(search)
                self._render_verify(out)
            except Exception as e:
                self._set_verify("Couldn't fetch status — check number / network.")
                self._log(f"[verify] {e}")
            if not repeat or self.stop_event.is_set():
                break
            waited = 0.0
            while waited < interval and not self.stop_event.is_set():
                time.sleep(0.1)
                waited += 0.1

    @mainthread
    def _render_verify(self, out):
        self.lbl_verify.text = f"Last checked {datetime.now().strftime('%H:%M:%S')}"
        self.results.clear_widgets()

        def line(text, secondary=False):
            self.results.add_widget(MDLabel(
                text=text, adaptive_height=True, font_style="Caption",
                theme_text_color="Secondary" if secondary else "Primary"))

        line(f"Vendor: {out.get('vendorName') or '—'}   Phone: {out.get('vendorPhone') or '—'}")
        line(f"Device: {out.get('device') or '—'}   IMEI: {out.get('imei') or '—'}")
        line(f"Fitment: {out.get('fitmentStatus') or '—'}   Tracking: {out.get('trackingStatus') or '—'}")
        if out.get("message"):
            line(out["message"], secondary=True)
        live = out.get("live")
        if live:
            line("Live tracking", )
            line(f"Coordinate: {live.get('coordinate')}   Last: {live.get('lastUpdate')}", secondary=True)
            line(f"Ignition: {live.get('ignStatus')}   Status: {live.get('status')}   Speed: {live.get('speed')} km/h", secondary=True)
            line(f"GPS fix: {live.get('gpsFix')}   Alt: {live.get('altitude')} m   In: {live.get('inputVoltage')} V   Int: {live.get('internalVoltage')} V", secondary=True)
        else:
            line("No live signal received yet.", secondary=True)


if __name__ == "__main__":
    GpsApp().run()