"""
gps_logic.py — pure, UI-independent logic for the GPS Packet Sender.

Shared by the desktop (tkinter) and mobile (KivyMD) builds. Nothing here touches
a GUI, so it is easy to test. Three jobs:

  * build the login / location packets (same wire format as the desktop tool),
  * parse coordinates out of a Google Maps link,
  * verify a device on the Rajasthan Mines VTS portal (AES-256-GCM).

Crypto backend is auto-detected: `cryptography` on desktop, `pycryptodome` on
Android (whichever is installed). HTTPS uses certifi's CA bundle when present.
"""

import os
import ssl
import json
import base64
import socket
import re
import urllib.request
from datetime import datetime, timezone
from urllib.parse import unquote_plus

# ---------------------------------------------------------------------------
# Configuration (same defaults as the desktop tool)
# ---------------------------------------------------------------------------
DEFAULT_HOST = "103.203.137.199"
DEFAULT_PORT = "7001"
DEFAULT_IMEI = "861919084442705"
DEFAULT_VEHICLE = "RJ09GE7266"
DEFAULT_FIRMWARE = "1.1.1"
DEFAULT_PROTOCOL = "PRTCL_1.0"
DEFAULT_LAT = "24.66257510"
DEFAULT_LONG = "73.61068980"

VENDORS = ["ROADRPA", "KRI1"]
VENDOR_VERSIONS = {"ROADRPA": "1.0.0", "KRI1": "1.1.1"}

LOCATION_TEMPLATE = (
    "$1,ROADRPA,1.0.0,NR,01,L,861919084442705,RJ09GE7266,1,"
    "23092026,161835,24.66257510,N,73.61068980,E,"
    "11.2,1.58,16,649.2,1.20,0.90,BSNL Mobile,1,1,28.9,4.0,0,C,"
    "30,404,59,913E,2502,"
    "0000|0000|00 0000|0000|00 0000|0000|00 0000|0000|00,0000,00,000059,513C,*"
)
IDX_VENDOR, IDX_VERSION, IDX_IMEI, IDX_VEHICLE = 1, 2, 6, 7
IDX_DATE, IDX_TIME, IDX_LAT, IDX_LAT_DIR = 9, 10, 11, 12
IDX_LONG, IDX_LONG_DIR, IDX_SPEED, IDX_CHECKSUM = 13, 14, 15, 37

CONNECT_TIMEOUT = 10
RECV_TIMEOUT = 3


# ---------------------------------------------------------------------------
# Packet building
# ---------------------------------------------------------------------------
def utc_now_fields():
    now = datetime.now(timezone.utc)
    return now.strftime("%d%m%Y"), now.strftime("%H%M%S")


def build_login_packet(v):
    return "$1,{veh},{imei},{fw},{proto},{lat},{latd},{lng},{lngd},*".format(
        veh=v["vehicle"], imei=v["imei"], fw=v["firmware"], proto=v["protocol"],
        lat=v["lat"], latd=v["lat_dir"], lng=v["long"], lngd=v["long_dir"],
    )


def build_location_packet(v, date_str, time_str):
    parts = LOCATION_TEMPLATE.split(",")
    parts[IDX_VENDOR] = v["vendor"]
    parts[IDX_VERSION] = VENDOR_VERSIONS.get(v["vendor"], parts[IDX_VERSION])
    parts[IDX_IMEI] = v["imei"]
    parts[IDX_VEHICLE] = v["vehicle"]
    parts[IDX_DATE] = date_str
    parts[IDX_TIME] = time_str
    parts[IDX_LAT] = v["lat"]
    parts[IDX_LAT_DIR] = v["lat_dir"]
    parts[IDX_LONG] = v["long"]
    parts[IDX_LONG_DIR] = v["long_dir"]
    parts[IDX_SPEED] = v["speed"]
    parts[IDX_CHECKSUM] = v["checksum"]
    return ",".join(parts)


def send_packets(host, port, v, cb, stop_flag, repeat, interval):
    """Open one TCP connection, send login then location packet(s).

    `cb(kind, text)` reports progress; kind is 'status' | 'log'. `stop_flag()`
    returns True when the caller wants to stop. Runs on a background thread.
    """
    try:
        cb("status", "Connecting…")
        cb("log", f"--- Connecting to {host}:{port} ---")
        with socket.create_connection((host, int(port)), timeout=CONNECT_TIMEOUT) as s:
            cb("status", "Connected")
            login = build_login_packet(v)
            cb("log", "--- Sending Login packet ---")
            cb("log", login)
            s.sendall(login.encode())
            _recv(s, "Login", cb)

            cycle = 0
            while True:
                date_str, time_str = utc_now_fields()
                location = build_location_packet(v, date_str, time_str)
                cycle += 1
                label = f"Location #{cycle}" if repeat else "Location"
                cb("log", f"--- Sending {label} packet ---")
                cb("log", location)
                s.sendall(location.encode())
                _recv(s, label, cb)
                if not repeat or stop_flag():
                    break
                waited = 0.0
                cb("status", f"Waiting {interval:.0f}s…")
                while waited < interval and not stop_flag():
                    _sleep(0.1)
                    waited += 0.1
                if stop_flag():
                    break
            cb("log", "--- Done. Connection closed. ---")
            cb("status", "Idle")
    except Exception as e:  # noqa: BLE001 — surface any socket error to the UI
        cb("log", f"[ERROR] {e}")
        cb("status", "Connection failed")


def _recv(s, label, cb):
    s.settimeout(RECV_TIMEOUT)
    try:
        reply = s.recv(1024)
        cb("log", f"{label} reply: {reply if reply else '(closed, 0 bytes)'}")
    except socket.timeout:
        cb("log", f"{label} reply: (no reply within {RECV_TIMEOUT}s)")


def _sleep(sec):
    import time
    time.sleep(sec)


# ---------------------------------------------------------------------------
# Google Maps link -> coordinates (direction fixed to N / E by the apps)
# ---------------------------------------------------------------------------
def _split_dir(value_str, pos, neg):
    value_str = value_str.strip()
    direction = neg if value_str.startswith("-") else pos
    return value_str.lstrip("+-"), direction


def _coords_from_strings(lat_s, lng_s):
    lat_abs, lat_dir = _split_dir(lat_s, "N", "S")
    lng_abs, lng_dir = _split_dir(lng_s, "E", "W")
    return (lat_abs, lat_dir, lng_abs, lng_dir)


def _dms_to_decimal(deg, mn, sec, hemi):
    val = float(deg) + float(mn) / 60 + float(sec) / 3600
    return -val if hemi in ("S", "W") else val


def _trim_float(x):
    s = f"{x:.7f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-", "-0") else "0"


def parse_gmaps_link(text):
    """Extract (lat, lat_dir, lng, lng_dir); @ map-view centre wins, verbatim."""
    if not text or not text.strip():
        raise ValueError("Paste a Google Maps link first.")
    raw = text.strip()
    decoded = unquote_plus(raw)

    ma = re.search(r'@(-?\d+\.\d+),(-?\d+\.\d+)', raw)
    if ma:
        return _coords_from_strings(ma.group(1), ma.group(2))

    mq = re.search(
        r'[?&](?:q|query|ll|sll|daddr|destination)=(?:loc:)?'
        r'(-?\d+\.\d+),\s*(-?\d+\.\d+)', decoded)
    if mq:
        return _coords_from_strings(mq.group(1), mq.group(2))

    m3 = re.search(r'!3d(-?\d+(?:\.\d+)?)', raw)
    m4 = re.search(r'!4d(-?\d+(?:\.\d+)?)', raw)
    if m3 and m4:
        return _coords_from_strings(m3.group(1), m4.group(1))

    lat = lng = None
    for deg, mn, sec, hemi in re.findall(
            r"(\d+)\s*[°º]\s*(\d+)\s*'\s*([\d.]+)\s*\"?\s*([NSEW])", decoded):
        val = _dms_to_decimal(deg, mn, sec, hemi)
        if hemi in ("N", "S") and lat is None:
            lat = val
        elif hemi in ("E", "W") and lng is None:
            lng = val
    if lat is not None and lng is not None:
        return _coords_from_strings(_trim_float(lat), _trim_float(lng))

    mb = re.match(r'^\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)\s*$', raw)
    if mb:
        return _coords_from_strings(mb.group(1), mb.group(2))

    raise ValueError("Couldn't find coordinates in that link. Paste the full "
                     "Google Maps URL (the long one containing @ or !3d).")


def _is_short_link(url):
    return any(h in url for h in ("goo.gl", "maps.app.goo.gl", "g.co/"))


def expand_short_link(url, timeout=6):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
        return resp.geturl(), resp.read(300000).decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# Mines VTS portal verification (AES-256-GCM, base64( iv[12] | ct | tag[16] ))
# Crypto backend auto-detected so this builds on both desktop and Android.
# ---------------------------------------------------------------------------
MINES_BASE = "https://minesportal.rajasthan.gov.in"
MINES_KEY = b"RAJMINES_AES_SECRET_KEY_32BYTE!X"   # 32 bytes, from the portal's JS
MINES_FITMENT = "/gateway/vtsmodule/api/v1/device/fitment"
MINES_LIVE = "/gateway/vtsmodule/device-tagging/deviceLiveData"

try:  # preferred on desktop
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    def _gcm_encrypt(iv, pt):
        return AESGCM(MINES_KEY).encrypt(iv, pt, None)      # ct includes tag

    def _gcm_decrypt(iv, ct):
        return AESGCM(MINES_KEY).decrypt(iv, ct, None)

    HAVE_CRYPTO = True
except Exception:
    try:  # preferred on Android (pycryptodome has a reliable buildozer recipe)
        from Crypto.Cipher import AES

        def _gcm_encrypt(iv, pt):
            c = AES.new(MINES_KEY, AES.MODE_GCM, nonce=iv)
            ct, tag = c.encrypt_and_digest(pt)
            return ct + tag

        def _gcm_decrypt(iv, ct):
            c = AES.new(MINES_KEY, AES.MODE_GCM, nonce=iv)
            return c.decrypt_and_verify(ct[:-16], ct[-16:])

        HAVE_CRYPTO = True
    except Exception:
        HAVE_CRYPTO = False


def _ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _mines_encrypt(plain):
    iv = os.urandom(12)
    return base64.b64encode(iv + _gcm_encrypt(iv, plain.encode("utf-8"))).decode("ascii")


def _mines_decrypt(b64s):
    raw = base64.b64decode(b64s.strip())
    return _gcm_decrypt(raw[:12], raw[12:]).decode("utf-8")


def _mines_post(path, payload, timeout=15):
    body = _mines_encrypt(json.dumps(payload)).encode("ascii")
    req = urllib.request.Request(
        MINES_BASE + path, data=body, method="POST",
        headers={"Content-Type": "text/plain;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
        txt = resp.read().decode("utf-8", "replace").strip()
    return json.loads(_mines_decrypt(txt)) if len(txt) >= 20 else json.loads(txt)


def fetch_device_signal_status(search):
    fit = _mines_post(MINES_FITMENT, {"searchParam": search})
    d = fit.get("data") or {}
    out = {
        "ok": fit.get("status") == "success",
        "message": fit.get("message"),
        "fitmentStatus": fit.get("fitmentStatus"),
        "trackingStatus": d.get("trackingStatus"),
        "vendorName": d.get("vendorName"),
        "vendorPhone": d.get("vendorPhoneNo"),
        "device": d.get("device"),
        "rfidNo": d.get("rfidNo"),
        "imei": d.get("imeiSerial"),
        "live": None,
    }
    if out["imei"]:
        try:
            res = _mines_post(MINES_LIVE, {"imei": out["imei"]})
            if res.get("status") == "success":
                out["live"] = res.get("data")
        except Exception:
            pass
    return out
