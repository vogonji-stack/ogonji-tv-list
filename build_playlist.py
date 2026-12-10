#!/usr/bin/env python3
"""Compile a clean, English-only, categorised free-channel M3U from public GitHub playlist collections."""
import csv, glob, os, re, sys, json
from collections import defaultdict, Counter
from urllib.parse import urlparse

import tempfile
SRC = os.environ.get('SRC_DIR', '_src')
IPTV = os.environ.get('SRC_IPTV', f'{SRC}/iptv/streams')
DB = os.environ.get('SRC_DB', f'{SRC}/database/data')
FREETV = os.environ.get('SRC_FREETV', f'{SRC}/free-tv/playlist.m3u8')
RADIO = os.environ.get('SRC_RADIO', f'{SRC}/radio/+checked+')
OUT = os.environ.get('OUT_PATH', 'Ogonji-FreeChannels-v2.m3u')
REPORT = os.path.join(tempfile.gettempdir(), 'playlist_report.json')
MIN_TV, MIN_RADIO = 1200, 2000   # refuse to overwrite the playlist if a source looks broken (normal run: ~1800 TV, ~3200 radio)

# ---------------------------------------------------------------- helpers
def parse_m3u(path):
    items, cur, opts = [], None, []
    with open(path, encoding='utf-8', errors='replace') as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            if line.startswith('#EXTINF'):
                body = line[line.index(':') + 1:]
                inq, comma = False, -1
                for i, ch in enumerate(body):
                    if ch == '"': inq = not inq
                    elif ch == ',' and not inq: comma = i; break
                head = body[:comma] if comma >= 0 else body
                title = body[comma + 1:].strip() if comma >= 0 else ''
                attrs = {k.lower(): v for k, v in re.findall(r'([A-Za-z0-9_\-]+)="([^"]*)"', head)}
                cur = {'attrs': attrs, 'title': title, 'opts': []}
            elif line.startswith('#EXTVLCOPT') or line.startswith('#EXTHTTP'):
                if cur is not None: cur['opts'].append(line)
            elif line.startswith('#'):
                continue
            else:
                if cur is not None:
                    cur['url'] = line
                    items.append(cur)
                cur = None
    return items

def host_ok(url):
    try:
        u = urlparse(url)
    except Exception:
        return False
    if u.scheme not in ('http', 'https') or not u.hostname:
        return False
    h = u.hostname
    if h in ('localhost',) or h.startswith(('127.', '10.', '192.168.', '0.')) or re.match(r'^172\.(1[6-9]|2\d|3[01])\.', h):
        return False
    if ' ' in url or '[' in url or '{' in url or '%5B' in url.upper():
        return False
    return True

# ---------------------------------------------------------------- content rules
ISLAMIC = re.compile(
    r"\b(islam\w*|quran\w*|qur'?an\w*|koran\w*|muslim\w*|makk?ah|mecca|madin[ae]h?|medina|ahl\s?-?ul\s?-?bayt|ahlulbayt|ahlebait|ahlulbait|shia|shi'?ite|sunni|hadith|iqra|madani|huda|hidaya\w*|peace\s?tv|noor\s?tv|noor\b|kauthar|kawthar|qtv|hajj|umrah|azan|adhan|ramadan|sharia|sufi\w*|dawah|da'?wah|deen|imam\w*|masjid|mosque|fatwa|salat|salah|al\s?-?anwar|mustafa|rahma\w*|quba|zahra|hussain|husayn|karbala|iman\s?tv|ary\s?qtv|saudi|sunnah|ummah|mihrab|tarbiyah|nabawi|haramain|harmain|manar\w*|ilmi|ahmadiyya|sunna|qausain|waffi|mta\s?(intl|international|africa|tv))\b", re.I)

CHRISTIAN = re.compile(
    r"\b(christ\w*|jesus|yeshua|gospel|bible\w*|church\w*|god|faith|3abn|tbn|trinity|hillsong|daystar|ewtn|catholic\w*|cbn|praise\w*|worship\w*|shalom|hope\s?(channel|tv)|salvation|prayer\w*|ministr\w*|miracle\w*|kingdom|sid\s?roth|joyce\s?meyer|benny\s?hinn|lord|holy|saints?|rosary|vatican|bethel|revelation|glory|emmanuel|grace|sonlife|son\s?life|shepherd|evangel\w*|pentecost\w*|orthodox|salt\s?(and|&)\s?light|crossings?|vision\s?tv|loveworld|love\s?world|nrb|jctv|jbs|jewish\s?broadcasting|sbn|sid\s?roth|word\s?network|the\s?word|the\s?miracle|angel\s?tv|enlace|tct|lesea|lamb|cross|believers?|gloryland|kcm|tv\s?gospel|gospel\s?tv)\b", re.I)

PAY_TV = re.compile(
    r"\b(hbo|cinemax|showtime|starz|epix|mgm\+?|amc|syfy|usa\s?network|paramount\s?network|discovery|nat(ional)?\s?geo\w*|history(\s?(channel|asia|hd))?|a&e|a\s?&\s?e|animal\s?planet|tlc|tnt|tbs|espn\w*|fox\s?sports|fs1|sky\w*|bt\s?sport|bein|eurosport|dazn|cartoon\s?network|nickelodeon|nick\s?jr|disney\w*|hallmark|cine\s?sony|sony\s?(movies|entertainment|pal|max|sab)|star\s?(action|movies|plus|gold|world|utsav|sports)|zee\s?\w*|lifetime|oxygen|bravo|e!|fx\w*|comedy\s?central|mtv\w*|vh1|bet\b|axn|investigation\s?discovery|american\s?heroes|ifc|sundance|ovation|cmt|ion\b|reelz|dateline|travel\s?channel|food\s?network|hgtv|own\b|we\s?tv|logo|tvland|pop\b|freeform|abc\s?family|universal\s?(cinema|tv)|paramount|nbc\s?sports|golf\s?channel|mlb|nfl|nba|nhl|wwe|ufc|ppv)\b", re.I)
FOREIGN_REGION_NAME = re.compile(
    r"\b(romania|hungary|poland|czech|slovak\w*|bulgaria|croatia|serbia|germany|deutsch\w*|france|french|spain|spanish|portugal|portuguese|italy|italia|turkey|turkish|greece|netherlands|dutch|russia\w*|ukrain\w*|brazil|mexico|latin\w*|arab\w*|thai\w*|indonesia\w*|vietnam\w*|korea\w*|japan\w*|hindi|tamil|telugu|punjabi|bangla|urdu|pakistan\w*)\b", re.I)

CAT_MAP = [  # priority order: first channel category hit wins
    ('movies', 'Movies'),
    ('documentary', 'Documentaries'),
    ('series', 'TV Series'),
    ('kids', 'Kids & Family'), ('animation', 'Kids & Family'), ('family', 'Kids & Family'),
    ('news', 'News & Business'), ('business', 'News & Business'), ('weather', 'News & Business'),
    ('music', 'Music TV'),
    ('comedy', 'Comedy'),
    ('sports', 'Sports'),
    ('science', 'Education & Science'), ('education', 'Education & Science'), ('culture', 'Education & Science'),
    ('lifestyle', 'Lifestyle & Travel'), ('cooking', 'Lifestyle & Travel'), ('travel', 'Lifestyle & Travel'),
    ('outdoor', 'Lifestyle & Travel'), ('auto', 'Lifestyle & Travel'), ('relax', 'Lifestyle & Travel'),
    ('classic', 'Classic TV'),
    ('entertainment', 'Entertainment'),
    ('general', 'General'), ('public', 'General'),
]
DROP_CATS = {'xxx', 'shop', 'legislative', 'interactive'}

GROUP_ORDER = ['Kenya', 'Christian TV', 'Christian Radio - Gospel', 'Christian Radio - Praise & Worship',
               'Christian Radio - Christian Music', 'Christian Radio - Teaching & Talk', 'Christian Radio - Catholic & Orthodox',
               'Movies', 'TV Series', 'Documentaries', 'News & Business', 'Kids & Family', 'Music TV', 'Comedy',
               'Entertainment', 'Sports', 'Lifestyle & Travel', 'Education & Science', 'Classic TV', 'General']

# FAST/aggregator platform files: mostly US-only and short-lived links, so left out
SKIP_FILE_SUFFIX = ('pluto', 'samsung', 'roku', 'plex', 'tubi', 'xumo', 'vizio', 'tcl', 'stirr', 'firetv',
                    'sofast', 'rakuten', 'distro', 'canelatv', 'local', 'amagi', 'frequency', 'zabava', 'yowi',
                    'yeslivetv', 'xploretv', 'vegasplus', 'wowza', 'uplynk')
COUNTRY_PRIO = {'ke': 0, 'ug': 1, 'tz': 1, 'za': 1, 'ng': 1, 'gh': 1, 'us': 2, 'uk': 2, 'ca': 2, 'au': 2, 'ie': 2, 'nz': 2}
ENGLISH_COUNTRIES = {'us', 'uk', 'gb', 'ca', 'au', 'nz', 'ie', 'za', 'ke', 'ng', 'gh', 'ug', 'tz', 'zm', 'zw', 'jm', 'sg'}

# ---------------------------------------------------------------- database
channels = {r['id']: r for r in csv.DictReader(open(f'{DB}/channels.csv', encoding='utf-8'))}
feeds = defaultdict(dict)
main_feed_langs = {}
for r in csv.DictReader(open(f'{DB}/feeds.csv', encoding='utf-8')):
    langs = set(x for x in r['languages'].split(';') if x)
    feeds[r['channel']][r['id']] = langs
    if r['is_main'] == 'TRUE':
        main_feed_langs[r['channel']] = langs
blocked = {r['channel'] for r in csv.DictReader(open(f'{DB}/blocklist.csv', encoding='utf-8'))}
logos = {}
for r in csv.DictReader(open(f'{DB}/logos.csv', encoding='utf-8')):
    if r['in_use'] == 'TRUE' and r['channel'] not in logos and r['url'].startswith('http'):
        logos[r['channel']] = r['url']

def lang_set(cid, feed):
    langs = feeds.get(cid, {}).get(feed) if feed else None
    if not langs:
        langs = main_feed_langs.get(cid) or (set().union(*feeds.get(cid, {}).values()) if feeds.get(cid) else set())
    return langs

EXCLUDE_COUNTRIES = {'ir', 'kp'}
CORE_ENGLISH = {'us', 'uk', 'gb', 'ca', 'au', 'nz', 'ie', 'za', 'ke', 'ng', 'gh', 'ug', 'tz', 'zm', 'zw', 'jm', 'tt', 'bb', 'rw', 'bw', 'na', 'mw'}
SEMI_ENGLISH = {'in', 'sg', 'ph'}
AFRICA = {'za','ng','gh','ug','tz','zm','zw','rw','bw','na','mw','et','sn','ci','cm','cd','ao','mz','mu','sc','ls','sz','ss','sd','so','lr','sl','gm','bi','dj','er','ga','gn','ml','ne','tg','bj','bf','cg','cv','td','km','mg','mr','ly','eg','dz','ma','tn'}

GROUP_ORDER = ['Kenya', 'African TV (English)', 'Swahili TV', 'Christian TV',
               'Christian Radio - Gospel', 'Christian Radio - Praise & Worship', 'Christian Radio - Christian Music',
               'Christian Radio - Teaching & Talk', 'Christian Radio - Catholic & Orthodox', 'Swahili & East Africa Radio',
               'Movies', 'Drama & Telenovelas', 'TV Series', 'Comedy', 'Crime & Mystery',
               'Documentaries', 'Wildlife & Nature', 'Tech & Gaming', 'News & Business',
               'Kids & Family', 'Animation & Cartoons', 'Music TV', 'Entertainment', 'Sports',
               'Cooking & Food', 'Travel & Adventure', 'Lifestyle & Motors', 'Relax & Ambient',
               'Arts & Culture', 'Education & Science', 'Classic TV', 'General']

CAT_MAP2 = [
    ('movies', 'Movies'), ('documentary', 'Documentaries'), ('series', 'TV Series'),
    ('animation', 'Animation & Cartoons'), ('kids', 'Kids & Family'), ('family', 'Kids & Family'),
    ('news', 'News & Business'), ('business', 'News & Business'), ('weather', 'News & Business'),
    ('music', 'Music TV'), ('sports', 'Sports'),
    ('cooking', 'Cooking & Food'), ('travel', 'Travel & Adventure'), ('outdoor', 'Travel & Adventure'),
    ('lifestyle', 'Lifestyle & Motors'), ('auto', 'Lifestyle & Motors'), ('relax', 'Relax & Ambient'),
    ('culture', 'Arts & Culture'), ('science', 'Education & Science'), ('education', 'Education & Science'),
    ('classic', 'Classic TV'), ('entertainment', 'Entertainment'), ('general', 'General'), ('public', 'General'),
]
WILD = re.compile(r"\b(wild\w*|nature|animals?|safari|zoo|oceans?|marine|birds?|pets?|horses?|earth|jungle|savanna\w*|aquarium|reptiles?|elephants?|lions?)\b", re.I)
TECH = re.compile(r"\b(tech(nology)?|cloudflare|cyber\w*|coding|developers?|computers?|space|nasa|gaming|video\s?games?|esports?|robots?)\b", re.I)
CRIME = re.compile(r"\b(crime|mystery|mysteries|detectives?|investigat\w*|cops?|police|patrol|forensic\w*|court|law)\b", re.I)
COMEDY_RX = re.compile(r"\b(comed\w*|laugh\w*|funny|gags?|stand-?up|pranks?|humou?r|sitcoms?|fails?|jokes?)\b", re.I)
DRAMA_RX = re.compile(r"\b(novelas?|telenovelas?|soaps?|drama\w*|k-?drama|teleserye|romance)\b", re.I)
NOVELA = re.compile(r"novela", re.I)

stats = Counter()
def clean_title(t):
    t = re.sub(r'\s*\[[^\]]*\]', '', t)
    t = re.sub('[Ⓐ-ⓩ]', '', t)
    t = re.sub(r'(\(\d{3,4}[pi]\))(\s*\1)+', r'\1', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t

def res_of(t):
    m = re.search(r'\((\d{3,4})p\)', t)
    return int(m.group(1)) if m else 0

tv = {}
def add_tv(title, url, tvg_id, source, logo_hint='', provider=''):
    cid = tvg_id.split('@')[0]
    feed = tvg_id.split('@')[1] if '@' in tvg_id else ''
    row = channels.get(cid)
    if row is None:
        stats['tv_unknown_channel'] += 1; return
    if row['closed'] or row['is_nsfw'] == 'TRUE' or cid in blocked:
        stats['tv_closed_nsfw_blocked'] += 1; return
    if 'Ⓖ' in title:
        stats['tv_geoblocked'] += 1; return
    if re.search(r'(youtube\.com|youtu\.be)', url):
        stats['tv_youtube_link_removed'] += 1; return
    cc = row['country'].lower()
    if cc in EXCLUDE_COUNTRIES:
        stats['tv_excluded_country'] += 1; return
    langs = lang_set(cid, feed)
    eng, swa = 'eng' in langs, 'swa' in langs
    not247 = 'Not 24/7' in title
    name = clean_title(title)
    text = f"{name} {row['name']} {row['alt_names']} {row['network']}"
    novela = bool(NOVELA.search(text)) and bool(langs & {'spa', 'por'})
    if not (eng or swa or novela):
        stats['tv_other_language_removed'] += 1; return
    if PAY_TV.search(name) or PAY_TV.search(row['name']):
        stats['tv_paytv_removed'] += 1; return
    if ISLAMIC.search(text):
        stats['tv_islamic_removed'] += 1; return
    if re.search(r'[^\x00-ɏ]', name) or re.search(r'\b(belgesel|haber|gzt|kanal|btb\s?info)\b', name, re.I):
        stats['tv_non_latin_name_removed'] += 1; return
    if not (swa or novela):
        if cc not in CORE_ENGLISH and langs != {'eng'}:
            stats['tv_mixed_language_removed'] += 1; return
        if cc in SEMI_ENGLISH and langs != {'eng'}:
            stats['tv_mixed_language_removed'] += 1; return
    cats = [c for c in row['categories'].split(';') if c]
    if any(c in DROP_CATS for c in cats) and not any(c in ('movies', 'documentary', 'news') for c in cats):
        stats['tv_dropped_category'] += 1; return

    topic = f"{name} {row['name']}"
    group = None
    if 'religious' in cats:
        if CHRISTIAN.search(text): group = 'Christian TV'
        else:
            stats['tv_other_religion_removed'] += 1; return
    elif CHRISTIAN.search(name) and not any(c in ('movies', 'series', 'news', 'sports', 'music', 'kids') for c in cats):
        group = 'Christian TV'
    if group is None:
        if cc == 'ke': group = 'Kenya'
        elif swa: group = 'Swahili TV'
        elif cc in AFRICA and eng and not WILD.search(topic): group = 'African TV (English)'
        elif novela or (DRAMA_RX.search(topic) and any(c in ('series', 'entertainment', 'movies', 'general') for c in cats)):
            group = 'Drama & Telenovelas'
        elif WILD.search(topic) and any(c in ('documentary', 'science', 'education', 'outdoor', 'general', 'family', 'lifestyle', 'relax', 'entertainment') for c in cats):
            group = 'Wildlife & Nature'
        elif TECH.search(topic) and 'sports' not in cats and 'movies' not in cats:
            group = 'Tech & Gaming'
        elif CRIME.search(topic) and any(c in ('series', 'documentary', 'entertainment', 'general', 'movies') for c in cats):
            group = 'Crime & Mystery'
        elif 'comedy' in cats or COMEDY_RX.search(name):
            group = 'Comedy'
        else:
            for key, g in CAT_MAP2:
                if key in cats: group = g; break
            if group is None: group = 'General'
    if not247:
        name += ' (not 24/7)'
    tv[url] = {'cid': cid, 'name': name, 'url': url, 'group': group, 'country': cc.upper(), 'provider': provider,
               'logo': logos.get(cid) or logo_hint, 'res': res_of(title), 'source': source,
               'https': url.startswith('https'), 'lang': 'swa' if swa and not eng else ('spa/por' if novela and not eng else 'eng')}
    stats['tv_kept_candidates'] += 1

for it in parse_m3u(FREETV):
    if it['opts'] or not host_ok(it['url']):
        stats['tv_skipped_headers_or_badurl'] += 1; continue
    a = it['attrs']; tid = a.get('tvg-id', '')
    if '.' not in tid: continue
    add_tv(it['title'], it['url'], tid, 'freetv', a.get('tvg-logo', ''))

for path in sorted(glob.glob(f'{IPTV}/*.m3u')):
    base = os.path.basename(path)[:-4]
    provider = ''
    if '_' in base and base.split('_')[-1] in ('local', 'wowza', 'uplynk', 'zabava', 'yowi', 'yeslivetv', 'xploretv', 'vegasplus'):
        stats['files_skipped_local_hosting'] += 1
        continue
    if '_' in base and base.split('_')[-1] in SKIP_FILE_SUFFIX:
        provider = base.split('_')[-1].capitalize()
    for it in parse_m3u(path):
        if 'Geo-blocked' in it['title']:
            stats['tv_geoblocked'] += 1; continue
        if it['opts'] or not host_ok(it['url']):
            stats['tv_skipped_headers_or_badurl'] += 1; continue
        tid = it['attrs'].get('tvg-id', '')
        if '.' not in tid: continue
        add_tv(it['title'], it['url'], tid, 'iptv-org', provider=provider)

by_chan = defaultdict(list)
for e in tv.values():
    by_chan[e['cid']].append(e)
tv_final = []
for cid, lst in by_chan.items():
    lst.sort(key=lambda e: (e['source'] != 'freetv', bool(e['provider']), not e['https'], -e['res']))
    for i, e in enumerate(lst[:2]):
        e = dict(e); e['alt'] = i == 1
        tv_final.append(e)

# ---- hand-picked extra channels (extra.m3u next to this script; survives every update)
EXTRA = os.environ.get('SRC_EXTRA', 'extra.m3u')
_have = {e['url'] for e in tv_final}
if os.path.exists(EXTRA):
    for it in parse_m3u(EXTRA):
        if it['url'] in _have: continue
        g = it['attrs'].get('group-title', 'African TV (English)')
        if g not in GROUP_ORDER: g = 'African TV (English)'
        tv_final.append({'cid': it['attrs'].get('tvg-id', ''), 'name': it['title'], 'url': it['url'], 'group': g,
                         'country': 'AFRICA', 'provider': '', 'logo': '', 'res': 0, 'source': 'extra', 'https': True,
                         'lang': 'eng', 'alt': False})
        stats['extra_channels_added'] += 1
stats['tv_channels_unique'] = len(by_chan)
stats['tv_streams_final'] = len(tv_final)

# ---------------------------------------------------------------- radio
FOREIGN_WORDS = set("""cristiana cristiano cristianas cristianos evangelica evangelico evangelicas catolica catolico iglesia ministerio ministerios
nuevo nueva tiempo vida amor paz esperanza fe dios alabanza adoracion musica mensaje palabra verdad luz reino fuente cielo gloria vivo viva buenas noticias emisora comunidad
louvor igreja deus senhor evangelho palavra gospel? crestin crestina crestine dumnezeu speranta nadejde bucuria radiou
la el los las del de da do das dos um uma em para und der die das le les du des et un una il lo di con por pour sur dans ist mit fur
kerk christelijk evangelisch christlich kristen kristna kirkko krestanske crestine chretienne chretien catholique eglise
iman allah kristus jezus isus gospodin bog""".replace('gospel?', '').split())
FOREIGN_TLD = ('.es', '.br', '.pt', '.ro', '.de', '.fr', '.it', '.pl', '.ru', '.ua', '.hu', '.cz', '.sk', '.gr', '.tr', '.nl',
               '.se', '.no', '.fi', '.dk', '.bg', '.rs', '.hr', '.si', '.lt', '.lv', '.ee', '.mx', '.ar', '.cl', '.co', '.pe', '.ve', '.by', '.kz')
ENGLISH_HINTS = set("""christian gospel praise worship faith hope jesus bible church grace life joy truth kingdom voice light family word lord god holy spirit
blessed miracle heaven salvation prayer power love real new best top the of and for with your my our his radio fm am network broadcast ministries ministry teaching talk
music hits gold classic contemporary southern urban inspirational inspiration encouragement positive family-friendly way air1 klove k-love moody salem bott""".split())
ENGLISH_GENRE_FILES = {'southern_gospel', 'contemporary_gospel', 'christian_contemporary', 'praise_worship', 'praise_n_worship',
                       'christian_rock', 'christian_talk', 'classic_christian', 'urban_gospel', 'gospel_rock', 'christian_hip_hop',
                       'christian_rap', 'christian_metal', 'christian_teaching_talk', 'african_gospel'}
RADIO_FILES = {
    'g/gospel': 'Christian Radio - Gospel', 'c/christian_gospel': 'Christian Radio - Gospel', 'u/urban_gospel': 'Christian Radio - Gospel',
    'a/african_gospel': 'Christian Radio - Gospel', 's/southern_gospel': 'Christian Radio - Gospel', 'c/contemporary_gospel': 'Christian Radio - Gospel',
    'g/gospel_rock': 'Christian Radio - Christian Music',
    'p/praise_worship': 'Christian Radio - Praise & Worship', 'p/praise_n_worship': 'Christian Radio - Praise & Worship',
    'c/christian': 'Christian Radio - Christian Music', 'c/christian_music': 'Christian Radio - Christian Music',
    'c/christian_contemporary': 'Christian Radio - Christian Music', 'c/christian_rock': 'Christian Radio - Christian Music',
    'c/classic_christian': 'Christian Radio - Christian Music', 'c/christian_hip_hop': 'Christian Radio - Christian Music',
    'c/christian_rap': 'Christian Radio - Christian Music', 'c/christian_metal': 'Christian Radio - Christian Music',
    'c/christian_talk': 'Christian Radio - Teaching & Talk', 'c/christian_teaching_talk': 'Christian Radio - Teaching & Talk',
    'b/bible': 'Christian Radio - Teaching & Talk', 'c/church': 'Christian Radio - Teaching & Talk',
    'c/catholic': 'Christian Radio - Catholic & Orthodox', 'c/catholic_talk': 'Christian Radio - Catholic & Orthodox',
    'o/orthodox_church': 'Christian Radio - Catholic & Orthodox',
}

ISLAMIC_RADIO = re.compile(r"(abdul\w*|abdel\w*|sheikh|shaikh|shaykh|sheik|mishary|sudais|shuraim|alafasy|qari\w*|tilawa\w*|tafsir|nasheed\w*|naat|hamd|allah|bismillah|rahman|rahim|jum+u?a\w*|mawlid|adhkar|dua|ayat|surah|sura|sunnah|salaf\w*|darul|dar\s?ul|ummah|muhammad|mohammed|mohamed|ahmed|ali\s?(bin|ibn)|ibn\s|bin\s|al-?\s?(fatiha|baqara|kahf)|taraweeh|tarawih|zikr|dhikr|ilm|tawhid|tauhid|furqan|noor|nur\s?fm|hidayat\w*|baraka?t?\s?islam|salam\s?(fm|radio)|assalam|masjid|mosque|muslim\w*|islam\w*|quran\w*|koran\w*)", re.I)

def norm_name(n):
    return re.sub(r'[^a-z0-9]+', '', n.lower())

STRONG = set("christian gospel praise worship faith hope jesus bible church grace joy truth kingdom lord god holy spirit blessed miracle heaven salvation prayer ministries ministry inspiration inspirational encouragement hallelujah family life word light voice love".split())
FUNC = set("the of and for with your my our from best top new power only way".split())
CALLSIGN = re.compile(r"^(w[a-z]{2,3}|k[a-z]{2,3}|c[fhjk][a-z]{2})(-?fm|-?am)?$")

def radio_score(name, url):
    toks = re.findall(r"[a-z0-9']+", name.lower())
    sc = 0
    sc += 3 * sum(1 for t in toks if t in STRONG)
    sc += 1 * sum(1 for t in toks if t in FUNC)
    sc += 2 if any(CALLSIGN.match(t) for t in toks) else 0
    sc += 1 if url.startswith('https') else 0
    return sc

def radio_ok(name, url, srcbase):
    if not name.isascii() or len(name) < 3:
        return False, 'non_ascii_or_short'
    if ISLAMIC.search(name) or ISLAMIC_RADIO.search(name):
        return False, 'islamic'
    toks = re.findall(r"[a-z0-9']+", name.lower())
    if any(t in FOREIGN_WORDS for t in toks):
        return False, 'foreign_word'
    if re.search(r"\b(iptv|tv)\b", name, re.I) and ' - ' in name and len(name) > 60:
        return False, 'mislabeled_tv'
    if re.search(r"\b(dance|techno|trance|edm|balearic|lounge|dj|disco|reggaeton)\b", name, re.I):
        return False, 'not_christian_genre'
    host = (urlparse(url).hostname or '').lower()
    if host.endswith(FOREIGN_TLD):
        return False, 'foreign_tld'
    path = urlparse(url).path.lower()
    if path.endswith(('.pls', '.asx', '.m3u', '.xspf', '.ram', '.wax')):
        return False, 'playlist_pointer'
    if any(t in STRONG or t in FUNC or CALLSIGN.match(t) for t in toks):
        return True, ''
    return False, 'no_english_signal'

radio, radio_seen_url, radio_seen_name, rstats = [], set(), set(), Counter()
for rel, group in RADIO_FILES.items():
    path = f'{RADIO}/{rel}.m3u'
    if not os.path.exists(path):
        rstats['missing_file'] += 1; continue
    base = rel.split('/')[-1]
    for it in parse_m3u(path):
        name = re.sub(r'\s+', ' ', it['title']).strip()
        url = it['url']
        if it['opts'] or not host_ok(url):
            rstats['bad_url'] += 1; continue
        ok, why = radio_ok(name, url, base)
        if not ok:
            rstats['rej_' + why] += 1; continue
        key = re.sub(r'^https?://', '', url).rstrip('/').lower()
        nk = norm_name(name)
        if key in radio_seen_url or nk in radio_seen_name:
            rstats['duplicate'] += 1; continue
        radio_seen_url.add(key); radio_seen_name.add(nk)
        radio.append({'name': name, 'url': url, 'group': group})
        rstats['kept'] += 1


SW_RADIO = ['k/kenya', 'k/kiswahili', 's/swahili', 't/tanzania', 't/tanzania_united_republic_of', 'u/united_republic_of_tanzania', 'u/uganda']
sw_count = 0
for rel in SW_RADIO:
    path = f'{RADIO}/{rel}.m3u'
    if not os.path.exists(path):
        continue
    for it in parse_m3u(path):
        name = re.sub(r'\s+', ' ', it['title']).strip()
        url = it['url']
        if it['opts'] or not host_ok(url) or not name.isascii() or len(name) < 3 or ISLAMIC.search(name) or ISLAMIC_RADIO.search(name):
            continue
        if (urlparse(url).hostname or '').lower().endswith(FOREIGN_TLD) or any(t in FOREIGN_WORDS for t in re.findall(r"[a-z0-9']+", name.lower())):
            continue
        if urlparse(url).path.lower().endswith(('.pls', '.asx', '.m3u', '.xspf', '.ram', '.wax')):
            continue
        key = re.sub(r'^https?://', '', url).rstrip('/').lower(); nk = norm_name(name)
        if key in radio_seen_url or nk in radio_seen_name:
            continue
        radio_seen_url.add(key); radio_seen_name.add(nk)
        radio.append({'name': name, 'url': url, 'group': 'Swahili & East Africa Radio'})
        sw_count += 1
rstats['swahili_east_africa_radio'] = sw_count

ranked = []
for g in GROUP_ORDER:
    lst = [r for r in radio if r['group'] == g]
    if not lst: continue
    if g.startswith('Christian Radio'):
        lst.sort(key=lambda r: -radio_score(r['name'], r['url']))
    else:
        lst.sort(key=lambda r: (not r['url'].startswith('https'), r['name'].lower()))
    rstats['final_' + g] = len(lst)
    ranked += lst
radio = ranked

def esc_attr(s):
    return s.replace('"', "'")

def tv_sort(e):
    cprio = COUNTRY_PRIO.get(e['country'].lower(), 9)
    return (GROUP_ORDER.index(e['group']), cprio, e['country'], e['name'].lower(), e['alt'])

entries = []
for e in sorted(tv_final, key=tv_sort):
    tag = e['country'] + (' ' + e['provider'] if e['provider'] else '')
    title = f"{e['name']} [{tag}]" + (' (alt link)' if e['alt'] else '')
    attrs = f'tvg-id="{esc_attr(e["cid"])}"'
    if e['logo']:
        attrs += f' tvg-logo="{esc_attr(e["logo"])}"'
    attrs += f' group-title="{e["group"]}"'
    entries.append((GROUP_ORDER.index(e['group']), f'#EXTINF:-1 {attrs},{title}', e['url'], e['group']))
for e in radio:
    entries.append((GROUP_ORDER.index(e['group']), f'#EXTINF:-1 group-title="{e["group"]}",{e["name"]}', e['url'], e['group']))
entries.sort(key=lambda x: x[0])
_seen=set(); _e=[]
for x in entries:
    if x[2] in _seen: continue
    _seen.add(x[2]); _e.append(x)
entries=_e
lines = ['#EXTM3U']
count = Counter()
for _, inf, url, g in entries:
    lines.append(inf); lines.append(url); count[g] += 1

if len(tv_final) < MIN_TV or len(radio) < MIN_RADIO:
    print(f'ERROR: built {len(tv_final)} TV streams (need {MIN_TV}) and {len(radio)} radio stations (need {MIN_RADIO}). A source is probably down. Keeping the old playlist.')
    sys.exit(1)
_tmp = OUT + '.tmp'
with open(_tmp, 'w', encoding='utf-8', newline='\n') as f:
    f.write('\n'.join(lines) + '\n')
os.replace(_tmp, OUT)
json.dump({'tv_stats': stats, 'radio_stats': rstats, 'groups': {g: count[g] for g in GROUP_ORDER if count[g]}}, open(REPORT, 'w'), indent=1)
print(json.dumps({'tv_stats': stats}, indent=1))
for g in GROUP_ORDER:
    if count[g]: print(f'{count[g]:6d}  {g}')
print('TOTAL', sum(count.values()))
