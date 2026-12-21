#!/usr/bin/env python3
"""OpenStreetMap'teki sabit hız kameralarını (highway=speed_camera) çıkarır.

Kullanım: kameralar.py kameralar.osm.pbf kameralar.json [koridorlar.osm.pbf]
Çıktı: {"t": tarih, "k": [[id, enlem, boylam, yön|null, hız|null], ...],
        "c": [[ilişki id, baş enlem, baş boylam, son enlem, son boylam, yön, hız|null], ...]}
Yön derece (0 = kuzey): kameranın denetlediği gidiş yönü, biliniyorsa.
"c": ortalama hız koridorları (type=enforcement + enforcement=average_speed ilişkisi; from ve to
üyeleri). Yön baştan sona kuş uçuşu; uygulama bu yüzden geniş tolerans kullanır.
"""
import math
import json
import sys
from datetime import date

YONLER = {'N': 0, 'NNE': 22, 'NE': 45, 'ENE': 67, 'E': 90, 'ESE': 112, 'SE': 135, 'SSE': 157,
          'S': 180, 'SSW': 202, 'SW': 225, 'WSW': 247, 'W': 270, 'WNW': 292, 'NW': 315, 'NNW': 337}


def yon(deger):
    if not deger:
        return None
    d = deger.strip().upper()
    if d in YONLER:
        return YONLER[d]
    try:
        v = float(d.split(';')[0])
        return round(v % 360)
    except ValueError:
        return None  # forward/backward/both: yola göre, burada bilinmiyor


def hiz(deger):
    try:
        return int(''.join(c for c in (deger or '') if c.isdigit())[:3]) or None
    except ValueError:
        return None


def main():
    import osmium
    kayitlar = []

    class Okuyucu(osmium.SimpleHandler):
        def node(self, n):
            if n.tags.get('highway') != 'speed_camera' or not n.location.valid():
                return
            kayitlar.append([
                n.id,
                round(n.location.lat, 6),
                round(n.location.lon, 6),
                yon(n.tags.get('direction') or n.tags.get('camera:direction')),
                hiz(n.tags.get('maxspeed')),
            ])

    Okuyucu().apply_file(sys.argv[1])
    koridorlar = koridorlari_oku(sys.argv[3]) if len(sys.argv) > 3 else []
    with open(sys.argv[2], 'w', encoding='utf-8') as f:
        json.dump({'t': date.today().isoformat(), 'k': kayitlar, 'c': koridorlar}, f, separators=(',', ':'))
    yonlu = sum(1 for k in kayitlar if k[3] is not None)
    print(f'{len(kayitlar)} kamera ({yonlu} tanesinin yönü belli), {len(koridorlar)} ortalama hız koridoru')


def aci(e1, b1, e2, b2):
    f1, f2 = math.radians(e1), math.radians(e2)
    db = math.radians(b2 - b1)
    y = math.sin(db) * math.cos(f2)
    x = math.cos(f1) * math.sin(f2) - math.sin(f1) * math.cos(f2) * math.cos(db)
    return round(math.degrees(math.atan2(y, x)) % 360)


def koridorlari_oku(dosya):
    """from/to üyesi nokta ya da yol olabilir (yolun ilk noktası alınır)."""
    import osmium
    noktalar, yollar, iliskiler = {}, {}, []

    class Okuyucu(osmium.SimpleHandler):
        def node(self, n):
            if n.location.valid():
                noktalar[n.id] = (round(n.location.lat, 6), round(n.location.lon, 6))

        def way(self, w):
            yollar[w.id] = [nd.ref for nd in w.nodes]

        def relation(self, r):
            if r.tags.get('type') != 'enforcement' or r.tags.get('enforcement') != 'average_speed':
                return
            uyeler = {}
            for m in r.members:
                if m.role in ('from', 'to') and m.role not in uyeler:
                    uyeler[m.role] = (m.type, m.ref)
            iliskiler.append((r.id, uyeler, hiz(r.tags.get('maxspeed'))))

    Okuyucu().apply_file(dosya)

    def konum(uye):
        if not uye:
            return None
        tur, ref = uye
        if tur == 'n':
            return noktalar.get(ref)
        if tur == 'w' and yollar.get(ref):
            return noktalar.get(yollar[ref][0])
        return None

    sonuc = []
    for rid, uyeler, h in iliskiler:
        bas, son = konum(uyeler.get('from')), konum(uyeler.get('to'))
        if not bas or not son or bas == son:
            continue
        sonuc.append([rid, bas[0], bas[1], son[0], son[1], aci(bas[0], bas[1], son[0], son[1]), h])
    return sonuc


if __name__ == '__main__':
    main()
