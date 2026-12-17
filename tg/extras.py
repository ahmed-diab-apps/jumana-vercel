# -*- coding: utf-8 -*-
"""خدمات خارجية مجانية بدون مفاتيح: مواقيت الصلاة والطقس.

كلها بكاش، ولو الخدمة وقعت بنرد برسالة مفهومة بدل ما نقع.
"""
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("tg.extras")

_cache = {}
_lock = threading.Lock()
CACHE_TTL = 600


def _get_json(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "jumana-bot/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _cached(key, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return hit[1]
    value = fn()
    with _lock:
        _cache[key] = (now, value)
    return value


PRAYER_AR = {"Fajr": "الفجر", "Sunrise": "الشروق", "Dhuhr": "الظهر",
             "Asr": "العصر", "Maghrib": "المغرب", "Isha": "العشاء"}


def prayer_times(city="Cairo", country="Egypt"):
    """مواقيت الصلاة من aladhan.com (مجاني، مفيش مفتاح)."""

    def fetch():
        q = urllib.parse.urlencode({"city": city, "country": country, "method": 5})
        data = _get_json("https://api.aladhan.com/v1/timingsByCity?" + q)
        timings = ((data or {}).get("data") or {}).get("timings") or {}
        out = []
        for key in ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha"):
            if timings.get(key):
                out.append((PRAYER_AR[key], timings[key][:5]))
        date = ((data or {}).get("data") or {}).get("date") or {}
        hijri = ((date.get("hijri") or {}).get("day") or "", (date.get("hijri") or {}).get("month") or {})
        hijri_txt = ""
        if hijri[0]:
            month = hijri[1].get("ar") if isinstance(hijri[1], dict) else ""
            hijri_txt = "%s %s" % (hijri[0], month or "")
        return {"city": city, "times": out, "hijri": hijri_txt}

    return _cached("prayer:%s:%s" % (city, country), fetch)


def currency(base="USD"):
    """أسعار العملات مقابل الجنيه من open.er-api.com (مجاني، مفيش مفتاح)."""

    def fetch():
        data = _get_json("https://open.er-api.com/v6/latest/%s" % base)
        rates = (data or {}).get("rates") or {}
        return {"base": base, "egp": rates.get("EGP"), "sar": rates.get("SAR"),
                "aed": rates.get("AED"), "usd": rates.get("USD"),
                "updated": (data or {}).get("time_last_update_utc") or ""}

    return _cached("currency:%s" % base, fetch)


WEATHER_AR = {
    "Sunny": "صافي", "Clear": "صافي", "Partly cloudy": "غائم جزئيًا",
    "Cloudy": "غايم", "Overcast": "غايم", "Mist": "شبورة", "Fog": "شبورة",
    "Patchy rain possible": "ممكن مطر متقطع", "Patchy rain nearby": "مطر متقطع قريب",
    "Light rain": "مطر خفيف", "Moderate rain": "مطر متوسط", "Heavy rain": "مطر غزير",
    "Light drizzle": "رشّة خفيفة", "Patchy light rain": "مطر خفيف متقطع",
    "Thundery outbreaks possible": "ممكن رعد", "Patchy light rain with thunder": "مطر ورعد",
    "Moderate or heavy rain with thunder": "مطر ورعد",
    "Light rain shower": "زخّة مطر", "Moderate or heavy rain shower": "زخّة مطر قوية",
    "Torrential rain shower": "مطر شديد", "Smoke": "دخان", "Haze": "أتربة",
    "Dust": "أتربة", "Sand": "رمل", "Blowing dust": "أتربة",
}


def weather(city="Cairo"):
    """حالة الجو من wttr.in (مجاني، مفيش مفتاح)."""

    def fetch():
        url = "https://wttr.in/%s?format=j1&lang=ar" % urllib.parse.quote(city)
        data = _get_json(url)
        cur = ((data or {}).get("current_condition") or [{}])[0]
        desc = ((cur.get("lang_ar") or [{}])[0].get("value")
                or cur.get("weatherDesc", [{}])[0].get("value") or "")
        desc = WEATHER_AR.get(desc, desc)
        return {
            "city": city,
            "temp": cur.get("temp_C"),
            "feels": cur.get("FeelsLikeC"),
            "humidity": cur.get("humidity"),
            "desc": desc,
            "wind": cur.get("windspeedKmph"),
        }

    return _cached("weather:%s" % city.lower(), fetch)
