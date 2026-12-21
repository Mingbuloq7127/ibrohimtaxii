import math, time
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.storage.jsonstore import JsonStore
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput
from kivy.utils import platform

try:
    from plyer import gps as plyer_gps
    PLYER_GPS = True
except Exception:
    plyer_gps, PLYER_GPS = None, False

try:
    from jnius import autoclass, PythonJavaClass, java_method
    JNIUS_AVAILABLE = (platform == "android")
except Exception:
    JNIUS_AVAILABLE = False

Window.clearcolor = (0.055, 0.075, 0.13, 1)
START_PRICES = [0, 2000, 3000, 4500, 7000, 10000]
KM_TARIFS = [2000, 3000, 4000, 5000, 6000]


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def fmt(val):
    return f"{int(val):,}".replace(",", " ")


if JNIUS_AVAILABLE:
    class _AndroidLocationListener(PythonJavaClass):
        __javainterfaces__ = ["android/location/LocationListener"]
        __javacontext__ = "app"

        def __init__(self, callback):
            super().__init__()
            self.callback = callback

        @java_method("(Landroid/location/Location;)V")
        def onLocationChanged(self, loc):
            if loc is None:
                return
            spd = loc.getSpeed() if loc.hasSpeed() else None
            acc = loc.getAccuracy() if loc.hasAccuracy() else 0.0
            self.callback(lat=loc.getLatitude(), lon=loc.getLongitude(), accuracy=acc, speed=spd)

        @java_method("(Ljava/lang/String;)V")
        def onProviderEnabled(self, provider):
            self.callback(status=f"{provider} yoqildi")

        @java_method("(Ljava/lang/String;)V")
        def onProviderDisabled(self, provider):
            self.callback(status=f"{provider} o'chiq")

        @java_method("(Ljava/lang/String;ILandroid/os/Bundle;)V")
        def onStatusChanged(self, provider, status, extras):
            pass


class TaxiMeter(App):
    def build(self):
        self.store = JsonStore("taksometr.json")
        data = self.store.get("settings") if self.store.exists("settings") else {}
        self.tarif = data.get("tarif", 2000)
        self.start_price = data.get("start_price", 0)
        self.masofa = self.speed_kmh = 0.0
        self.running = self.trip_started = self.gps_enabled = False
        self.gps_mode = None
        self.start_time = self.elapsed = self.sim_step = 0
        self.last_lat = self.last_lon = self.last_loc_time = None
        self._loc_manager = self._loc_listener = None

        root = BoxLayout(orientation="vertical", padding=dp(15), spacing=dp(9))

        header = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        header.add_widget(Label(text="TAKSOMETR", font_size=dp(28), bold=True))
        settings_btn = Button(text="TARIF", font_size=dp(15), bold=True, size_hint_x=None, width=dp(82), background_normal="", background_color=(0.1, 0.14, 0.23, 1))
        settings_btn.bind(on_press=self.open_settings)
        header.add_widget(settings_btn)
        root.add_widget(header)

        start_bar = BoxLayout(size_hint_y=None, height=dp(44), padding=(dp(10), dp(4)), spacing=dp(8))
        self.start_price_label = Label(text="", font_size=dp(15), bold=True, color=(0.55, 0.85, 1, 1), halign="left", valign="middle")
        self.start_price_label.bind(size=lambda w, s: setattr(w, "text_size", (s[0], None)))
        start_price_btn = Button(text="BOSHLANG'ICH", font_size=dp(13), bold=True, size_hint_x=None, width=dp(125), background_normal="", background_color=(0.14, 0.22, 0.36, 1))
        start_price_btn.bind(on_press=self.open_start_price_popup)
        start_bar.add_widget(self.start_price_label)
        start_bar.add_widget(start_price_btn)
        root.add_widget(start_bar)

        self.tarif_label = Label(text="", font_size=dp(21), color=(1, 0.75, 0.2, 1), size_hint_y=None, height=dp(36))
        self.gps_label = Label(text="GPS: O'CHIQ", font_size=dp(14), color=(0.7, 0.8, 1, 1), size_hint_y=None, height=dp(30))
        self.money = Label(text="0 SO'M", font_size=dp(48), bold=True, color=(0, 1, 0.55, 1), size_hint_y=None, height=dp(90))
        self.distance_label = Label(text="0.00 KM  |  0 KM/H", font_size=dp(21), color=(1, 1, 1, 1), size_hint_y=None, height=dp(34))
        self.clock_label = Label(text="00:00", font_size=dp(18), color=(0.7, 0.75, 0.85, 1), size_hint_y=None, height=dp(28))
        self.status = Label(text="TAYYOR", font_size=dp(19), color=(1, 0.75, 0.2, 1), size_hint_y=None, height=dp(36))
        for w in (self.tarif_label, self.gps_label, self.money, self.distance_label, self.clock_label, self.status):
            root.add_widget(w)

        start_btn = Button(text="START", font_size=dp(34), bold=True, background_normal="", background_color=(0, 0.65, 0.38, 1), size_hint_y=None, height=dp(82))
        stop_btn = Button(text="STOP", font_size=dp(34), bold=True, background_normal="", background_color=(0.85, 0.12, 0.12, 1), size_hint_y=None, height=dp(82))
        start_btn.bind(on_press=self.start_trip)
        stop_btn.bind(on_press=self.stop_trip)
        root.add_widget(start_btn)
        root.add_widget(stop_btn)

        gps_row = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(50))
        self.gps_btn = Button(text="GPS YOQISH", font_size=dp(15), background_normal="", background_color=(0.12, 0.35, 0.65, 1))
        test_gps_btn = Button(text="TEST GPS (+0.35 KM)", font_size=dp(14), background_normal="", background_color=(0.45, 0.28, 0.08, 1))
        self.gps_btn.bind(on_press=self.toggle_gps)
        test_gps_btn.bind(on_press=self.simulate_gps_move)
        gps_row.add_widget(self.gps_btn)
        gps_row.add_widget(test_gps_btn)
        root.add_widget(gps_row)

        bottom_row = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(48))
        distance_btn = Button(text="MASOFA (KM)", font_size=dp(15), background_normal="", background_color=(0.18, 0.25, 0.38, 1))
        reset_btn = Button(text="TOZALASH", font_size=dp(15), background_normal="", background_color=(0.3, 0.3, 0.35, 1))
        distance_btn.bind(on_press=self.enter_distance)
        reset_btn.bind(on_press=self.reset_trip)
        bottom_row.add_widget(distance_btn)
        bottom_row.add_widget(reset_btn)
        root.add_widget(bottom_row)

        self.update_tarif_label()
        self.update_money()
        Clock.schedule_interval(self.update_clock, 0.5)
        return root

    def save_settings(self):
        self.store.put("settings", tarif=self.tarif, start_price=self.start_price)

    def _price_popup(self, title, presets, on_select, hint):
        if self.running:
            self.status.text = "AVVAL STOP BOSING"
            return
        layout = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        popup = Popup(title=title, content=layout, size_hint=(0.88, 0.78))
        for p in presets:
            btn = Button(text=f"{fmt(p)} SO'M", font_size=dp(20))
            btn.bind(on_press=lambda x, val=p: on_select(val, popup))
            layout.add_widget(btn)
        inp = TextInput(hint_text=hint, input_filter="int", multiline=False, size_hint_y=None, height=dp(48))
        save = Button(text="SAQLASH", size_hint_y=None, height=dp(50))
        save.bind(on_press=lambda x: on_select(int(inp.text), popup) if inp.text.strip().isdigit() else None)
        layout.add_widget(inp)
        layout.add_widget(save)
        popup.open()

    def open_start_price_popup(self, instance):
        self._price_popup("BOSHLANG'ICH NARX", START_PRICES, self.change_start_price, "Boshqa boshlang'ich narx")

    def open_settings(self, instance):
        self._price_popup("TARIFNI TANLASH", KM_TARIFS, self.change_tarif, "Boshqa tarif (masalan: 2500)")

    def change_start_price(self, price, popup):
        self.start_price = max(0, price)
        self.save_settings()
        self.update_tarif_label()
        self.update_money()
        self.status.text = "BOSHLANG'ICH NARX SAQLANDI"
        popup.dismiss()

    def change_tarif(self, price, popup):
        if price <= 0:
            return
        self.tarif = price
        self.save_settings()
        self.update_tarif_label()
        self.update_money()
        self.status.text = "YANGI TARIF TANLANDI"
        popup.dismiss()

    def toggle_gps(self, instance):
        self.stop_gps() if self.gps_enabled else self.start_gps()

    def start_gps(self):
        if platform == "android":
            try:
                from android.permissions import Permission, check_permission, request_permissions
                perms = [Permission.ACCESS_FINE_LOCATION, Permission.ACCESS_COARSE_LOCATION]
                missing = [p for p in perms if not check_permission(p)]
                if missing:
                    request_permissions(missing, self._on_permissions_result)
                    self.gps_label.text = "GPS: RUXSAT SO'RALMOQDA..."
                    return
            except Exception:
                pass
        self._activate_gps_sensor()

    def _on_permissions_result(self, permissions, grants):
        if grants and all(grants):
            Clock.schedule_once(lambda dt: self._activate_gps_sensor())
        else:
            Clock.schedule_once(lambda dt: setattr(self.gps_label, "text", "GPS: RUXSAT BERILMADI"))

    def _activate_gps_sensor(self):
        if PLYER_GPS:
            try:
                plyer_gps.configure(on_location=self.on_location, on_status=self.on_gps_status)
                plyer_gps.start(minTime=1000, minDistance=3)
                self.gps_enabled, self.gps_mode = True, "plyer"
                self.gps_btn.text = "GPS O'CHIRISH"
                self.gps_label.text = "GPS (PLYER): SIGNAL KUTILMOQDA..."
                return
            except Exception:
                pass
        if JNIUS_AVAILABLE and self._start_jnius_gps():
            return
        self.gps_label.text = "GPS: SENSOR TOPILMADI (TEST GPS ishlaydi)"

    def _start_jnius_gps(self):
        try:
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Context = autoclass("android.content.Context")
            Looper = autoclass("android.os.Looper")
            LocationManager = autoclass("android.location.LocationManager")
            lm = PythonActivity.mActivity.getSystemService(Context.LOCATION_SERVICE)
            listener = _AndroidLocationListener(self._on_jnius_callback)
            registered = 0
            for provider in (LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER):
                try:
                    if lm.isProviderEnabled(provider):
                        lm.requestLocationUpdates(provider, 1000, 3.0, listener, Looper.getMainLooper())
                        registered += 1
                except Exception:
                    pass
            if registered == 0:
                self.gps_label.text = "GPS: TELEFONDA JOYLASHUV O'CHIQ"
                return False
            self._loc_manager, self._loc_listener = lm, listener
            self.gps_enabled, self.gps_mode = True, "jnius"
            self.gps_btn.text = "GPS O'CHIRISH"
            self.gps_label.text = "GPS (ANDROID): SIGNAL KUTILMOQDA..."
            return True
        except Exception as e:
            self.gps_label.text = f"GPS XATO: {e}"
            return False

    def _on_jnius_callback(self, **kwargs):
        if "status" in kwargs:
            self.on_gps_status("android", kwargs["status"])
        else:
            self.on_location(**kwargs)

    def stop_gps(self):
        if self.gps_mode == "plyer" and PLYER_GPS and self.gps_enabled:
            try:
                plyer_gps.stop()
            except Exception:
                pass
        elif self.gps_mode == "jnius" and self._loc_manager and self._loc_listener:
            try:
                self._loc_manager.removeUpdates(self._loc_listener)
            except Exception:
                pass
        self._loc_manager = self._loc_listener = None
        self.gps_enabled = False
        self.gps_mode = None
        self.last_lat = self.last_lon = self.last_loc_time = None
        self.speed_kmh = 0.0
        self.gps_btn.text = "GPS YOQISH"
        self.gps_label.text = "GPS: O'CHIQ"
        self.update_money()

    def on_gps_status(self, stype, status):
        Clock.schedule_once(lambda dt: setattr(self.gps_label, "text", f"GPS: {status}"))

    def on_location(self, **kwargs):
        lat, lon, acc, gps_speed = kwargs.get("lat"), kwargs.get("lon"), kwargs.get("accuracy", 0), kwargs.get("speed")
        if lat is None or lon is None or (acc and acc > 45):
            return
        now = time.time()
        def apply_loc(dt):
            if self.running and self.last_lat is not None:
                d_km = haversine_km(self.last_lat, self.last_lon, lat, lon)
                if d_km >= 0.012:
                    self.masofa += d_km
                    if gps_speed is not None and gps_speed >= 0:
                        self.speed_kmh = gps_speed * 3.6
                    elif self.last_loc_time and (now - self.last_loc_time) > 0:
                        self.speed_kmh = (d_km / (now - self.last_loc_time)) * 3600.0
                    self.update_money()
                elif (now - (self.last_loc_time or now)) > 4:
                    self.speed_kmh = 0.0
                    self.update_money()
            self.last_lat, self.last_lon, self.last_loc_time = lat, lon, now
            tag = (self.gps_mode or "gps").upper()
            self.gps_label.text = f"GPS ({tag}): {lat:.5f}, {lon:.5f} (±{int(acc)}m)"
        Clock.schedule_once(apply_loc)

    def simulate_gps_move(self, instance):
        if not self.running:
            self.status.text = "AVVAL START BOSING"
            return
        self.sim_step += 1
        self.on_location(lat=41.31108 + self.sim_step * 0.0031, lon=69.24056 + self.sim_step * 0.0012, accuracy=8, speed=12.5)

    def update_tarif_label(self):
        self.start_price_label.text = f"START NARX: {fmt(self.start_price)} SO'M"
        self.tarif_label.text = f"1 KM = {fmt(self.tarif)} SO'M"

    def start_trip(self, instance):
        if self.running:
            return
        self.running = self.trip_started = True
        self.masofa = self.speed_kmh = 0.0
        self.elapsed = self.sim_step = 0
        self.start_time = time.time()
        self.update_money()
        self.status.text = "HISOB BOSHLANDI"

    def stop_trip(self, instance):
        if not self.running:
            return
        self.running = False
        self.speed_kmh = 0.0
        self.update_money()
        self.status.text = "HISOB YAKUNLANDI"

    def reset_trip(self, instance):
        if self.running:
            self.status.text = "AVVAL STOP BOSING"
            return
        self.trip_started = False
        self.masofa = self.speed_kmh = 0.0
        self.elapsed = self.sim_step = 0
        self.last_lat = self.last_lon = self.last_loc_time = None
        self.clock_label.text = "00:00"
        self.update_money()
        self.status.text = "TAYYOR"

    def enter_distance(self, instance):
        layout = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        field = TextInput(hint_text="Masofa (km)", input_filter="float", multiline=False, font_size=dp(22))
        popup = Popup(title="MASOFA KIRITISH", content=layout, size_hint=(0.85, 0.42))
        btn = Button(text="QO'SHISH", size_hint_y=None, height=dp(55))
        def add_dist(inst):
            try:
                val = float(field.text)
                if val >= 0:
                    self.trip_started = True
                    self.masofa += val
                    self.update_money()
                    popup.dismiss()
            except ValueError:
                field.text = ""
        btn.bind(on_press=add_dist)
        layout.add_widget(field)
        layout.add_widget(btn)
        popup.open()

    def update_money(self):
        base = self.start_price if self.trip_started else 0
        self.money.text = f"{fmt(round(base + self.masofa * self.tarif))} SO'M"
        self.distance_label.text = f"{self.masofa:.2f} KM  |  {int(round(self.speed_kmh))} KM/H"

    def update_clock(self, dt):
        if self.running:
            self.elapsed = int(time.time() - self.start_time)
        self.clock_label.text = f"{self.elapsed // 60:02d}:{self.elapsed % 60:02d}"

    def on_stop(self):
        self.stop_gps()


if __name__ == "__main__":
    TaxiMeter().run()
