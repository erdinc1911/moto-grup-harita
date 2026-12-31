"""Ücret tablosunda konumu eksik otoyol gişelerini OpenStreetMap'ten bulur.

Kullanım: python3 tools/giseler.py ucretler.json giseler.osm.pbf sonuc.json

Genel kural (gişe başına elle konum girilmez):
  1. Gişenin adı, OSM'de adı aynı olan bir gişe (barrier=toll_booth) ya da otoyol kavşağıyla
     (highway=motorway_junction) eşleştirilir. Adlar Türkçe harfler sadeleştirilerek ve
     "gişe(leri)", "kavşağı" gibi ekler atılarak karşılaştırılır.
  2. Aday, aynı otoyolun konumu bilinen gişelerinden en çok YAKIN_KM uzakta olmalı
     (başka bölgedeki adaşları elenir).
  3. Kavşak eşleşirse kavşağa KAVSAK_GISE_M içindeki gişe noktaları aday olur. Kavşağın kendisi
     kullanılmaz: uygulama gişeyi rotanın 60 m yakınında arar, kavşak noktası ana yolda durur ve
     otoyola giren rota oradan geçmeyebilir. Gişe işaretli değilse "bulunamayan".
  4. Gişe noktaları AYNI_YER_M içinde kümelenir (bir gişenin iki yöndeki kulübeleri); küme
     ortası tek nokta olur. Birden çok küme kalırsa tahmin edilmez: "belirsiz".
  5. Birden çok küme kalırsa en yakın olan seçilir: kavşaktan bulunduysa kavşağa en yakın küme
     (ikinciden en az 1,5 kat yakınsa), adından bulunduysa aynı otoyolun bilinen gişelerine en yakın
     küme. Ayırt edilemezse "belirsiz".
  6. Tablodaki bilinen bir gişeye verilmiş küme tekrar verilmez ("belirsiz"). İki eksik gişeye aynı
     küme düşerse kavşağına en yakın olana verilir (adından bulunan önce), diğeri "belirsiz".
Çıktı: {otoyol: {gişe: {e, b, kaynak, osm}}} + belirsiz + bulunamayan.
"""
import json
import math
import re
import sys
import unicodedata

import osmium

YAKIN_KM = 150
KAVSAK_GISE_M = 3000
AYNI_YER_M = 250


def sade(s):
    s = s.replace('İ', 'i').replace('I', 'ı').lower()
    s = s.replace('ı', 'i').replace('ğ', 'g').replace('ü', 'u').replace('ş', 's').replace('ö', 'o').replace('ç', 'c')
    s = unicodedata.normalize('NFKD', s)
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r'\(.*?\)', ' ', s)
    s = re.sub(r'\b(gisesi|giseleri|gise|kavsagi|kavsak|otoyol|ucret|toplama|istasyonu|hgs|ogs)\b', ' ', s)
    s = re.sub(r'[^a-z0-9]+', ' ', s)
    return ' '.join(s.split())


def mesafe(a, b):
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


class Okuyucu(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.giseler = []    # (lat, lon, ad, osm)
        self.kavsaklar = []  # (lat, lon, ad, osm)

    def _ekle(self, tags, lat, lon, osm):
        adlar = [tags.get(k) for k in ('name', 'name:tr', 'official_name') if tags.get(k)]
        # Kulübeli gişe ya da serbest geçiş (HGS) köprüsü: ikisi de giriş/çıkış noktası.
        if tags.get('barrier') == 'toll_booth' or tags.get('highway') == 'toll_gantry':
            self.giseler.append((lat, lon, ' / '.join(adlar), osm))
        elif tags.get('highway') == 'motorway_junction' and adlar:
            self.kavsaklar.append((lat, lon, ' / '.join(adlar), osm))

    def node(self, n):
        if n.location.valid():
            self._ekle(n.tags, n.location.lat, n.location.lon, f'node/{n.id}')

    def way(self, w):
        noktalar = [(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]
        if noktalar:
            lat = sum(p[0] for p in noktalar) / len(noktalar)
            lon = sum(p[1] for p in noktalar) / len(noktalar)
            self._ekle(w.tags, lat, lon, f'way/{w.id}')


def ad_uyar(gise_ad, osm_ad):
    a = sade(gise_ad)
    if not a:
        return False
    for parca in osm_ad.split(' / '):
        b = sade(parca)
        if b == a or re.search(r'\b' + re.escape(a) + r'\b', b):
            return True
    return False


def main():
    ucretler, pbf, cikti = sys.argv[1:4]
    u = json.load(open(ucretler, encoding='utf-8'))
    o = Okuyucu()
    o.apply_file(pbf, locations=True)
    print(f'OSM: {len(o.giseler)} gişe noktası, {len(o.kavsaklar)} adlı kavşak')

    bulunan, belirsiz, yok = {}, [], []
    for yol in u['otoyollar']:
        bilinen = [(g[1], g[2]) for g in yol['g'] if g[1] is not None and g[2] is not None]
        for g in yol['g']:
            if g[1] is not None and g[2] is not None:
                continue
            ad = g[0]

            def yakin(p):
                return not bilinen or min(mesafe(p, k) for k in bilinen) <= YAKIN_KM * 1000

            adaylar = []
            for (lat, lon, oad, osm) in o.giseler:
                if oad and ad_uyar(ad, oad) and yakin((lat, lon)):
                    adaylar.append({'e': round(lat, 5), 'b': round(lon, 5), 'kaynak': 'gişe', 'osm': osm, 'osm_ad': oad})
            if not adaylar:
                for (lat, lon, oad, osm) in o.kavsaklar:
                    if ad_uyar(ad, oad) and yakin((lat, lon)):
                        for (glat, glon, _, gosm) in o.giseler:
                            m = mesafe((lat, lon), (glat, glon))
                            if m <= KAVSAK_GISE_M:
                                adaylar.append({'e': round(glat, 5), 'b': round(glon, 5), 'uzak': m,
                                                'kaynak': f'"{oad}" kavşağına {int(m)} m', 'osm': gosm, 'osm_ad': oad})
            # Aynı yerdeki adayları (gişenin iki yönü) tek say.
            kumeler = []
            for a in adaylar:
                for k in kumeler:
                    if mesafe((a['e'], a['b']), (k[0]['e'], k[0]['b'])) <= AYNI_YER_M:
                        k.append(a)
                        break
                else:
                    kumeler.append([a])
            if len(kumeler) > 1:
                if all('uzak' in a for a in adaylar):
                    sirali = sorted(kumeler, key=lambda k: min(a['uzak'] for a in k))
                    d1 = min(a['uzak'] for a in sirali[0])
                    d2 = min(a['uzak'] for a in sirali[1])
                    if d1 * 1.5 <= d2:
                        kumeler = [sirali[0]]
                elif bilinen:
                    def bilinene(k):
                        return min(mesafe((k[0]['e'], k[0]['b']), b) for b in bilinen)
                    sirali = sorted(kumeler, key=bilinene)
                    if bilinene(sirali[0]) * 1.5 <= bilinene(sirali[1]):
                        kumeler = [sirali[0]]
            if len(kumeler) == 1:
                k = kumeler[0]
                e = round(sum(a['e'] for a in k) / len(k), 5)
                b = round(sum(a['b'] for a in k) / len(k), 5)
                bulunan.setdefault(yol['ad'], {})[ad] = {'e': e, 'b': b, 'kaynak': k[0]['kaynak'],
                                                         'uzak': min(a.get('uzak', 0) for a in k),
                                                         'osm': [a['osm'] for a in k], 'osm_ad': k[0]['osm_ad']}
            elif kumeler:
                belirsiz.append({'otoyol': yol['ad'], 'gise': ad, 'adaylar': [k[0] for k in kumeler]})
            else:
                yok.append({'otoyol': yol['ad'], 'gise': ad})

    # Çakışma: bilinen bir gişeyle aynı yer ya da iki eksik gişeye aynı küme.
    bilinenler = [(g[1], g[2], y['ad'], g[0]) for y in u['otoyollar'] for g in y['g'] if g[1] is not None and g[2] is not None]
    tum = [(y, ad, d) for y, v in bulunan.items() for ad, d in v.items()]
    for (y, ad, d) in tum:
        p = (d['e'], d['b'])
        cakisan = [f'{b[2]} / {b[3]} (bilinen)' for b in bilinenler if mesafe(p, (b[0], b[1])) <= AYNI_YER_M]
        # Eksik iki gişe aynı yerde: kavşağına en yakın olan alır (eşitse ikisi de belirsiz).
        for (y2, ad2, d2) in tum:
            if (y2, ad2) == (y, ad) or mesafe(p, (d2['e'], d2['b'])) > AYNI_YER_M:
                continue
            if d['uzak'] < d2['uzak']:
                continue
            cakisan.append(f'{y2} / {ad2}')
        if cakisan:
            d['cakisan'] = cakisan
    for (y, ad, d) in tum:
        if d.get('cakisan'):
            belirsiz.append({'otoyol': y, 'gise': ad, 'adaylar': [d], 'neden': 'aynı yer: ' + ', '.join(d['cakisan'])})
            del bulunan[y][ad]
    bulunan = {y: v for y, v in bulunan.items() if v}
    sonuc = {'bulunan': bulunan, 'belirsiz': belirsiz, 'bulunamayan': yok}
    json.dump(sonuc, open(cikti, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    n = sum(len(v) for v in bulunan.values())
    print(f'Bulunan {n}, belirsiz {len(belirsiz)}, bulunamayan {len(yok)}')
    print(json.dumps(sonuc, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
