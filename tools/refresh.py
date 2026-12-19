#!/usr/bin/env python3
"""hariprav.in · refresh.py: rebuild data.json from live public sources, so the site's facts never go stale.

    python3 tools/refresh.py            (run from the site folder)

What it reads:
  The #TiffinPsychology plates, the Paavam AI episodes, the latest uploads and the channel's subscriber and video counts:
  the YouTube Data API if YT_API_KEY is set (the reliable way, free), otherwise YouTube's public feeds and channel page
  (these often fail from GitHub's servers: the feeds answer 503 and the channel page no longer shows the counts)
  Medium's feed: the latest essays

If a source fails, the last good value in data.json is kept and the failure is listed under "problems".
On the real site a scheduled GitHub Action runs this once a day and commits data.json; nobody has to remember.
The years in technology are not stored at all: the page counts them from the year 2000.
"""
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'data.json')
CHANNEL = 'UCe0-wSvYHMLaEaqTcGiaajg'
HANDLE = 'HariPravinOfficial'
PLAYLISTS = {'tiffin': 'PLYvCRsDYNmBY', 'paavam': 'PLLc3niEuL9sE'}
MEDIUM = 'https://haripravin.medium.com/feed'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36', 'Accept-Language': 'en'}


def get(url, tries=3):
    # YouTube's feeds and pages now and then answer 404, 429 or 5xx for a moment, so try again before giving up
    for n in range(1, tries + 1):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read().decode('utf-8', 'replace')
        except (urllib.error.URLError, TimeoutError) as ex:
            code = getattr(ex, 'code', None)
            if n == tries or (code is not None and code not in (404, 408, 429) and code < 500):
                raise
            time.sleep(10 * n)


def yt_feed(url):
    out = []
    for e in re.findall(r'<entry>(.*?)</entry>', get(url), re.S):
        g = lambda p: (re.search(p, e, re.S) or [None, ''])[1]
        out.append({'id': g(r'<yt:videoId>(.*?)<'), 'title': html.unescape(g(r'<title>(.*?)</title>')), 'published': g(r'<published>(.*?)<')[:10], 'views': int(g(r'views="(\d+)"') or 0)})
    return out


def yt_api(path, **params):
    q = urllib.parse.urlencode(dict(params, key=os.environ['YT_API_KEY']))
    return json.loads(get(f'https://www.googleapis.com/youtube/v3/{path}?{q}'))


def yt_videos(playlist):
    # With YT_API_KEY the YouTube Data API lists the videos (YouTube's public feeds often answer 503 to GitHub's servers);
    # without it, the public feed is read as before. Both give the same fields.
    if not os.environ.get('YT_API_KEY'):
        if playlist.startswith('UU'):
            return yt_feed('https://www.youtube.com/feeds/videos.xml?channel_id=UC' + playlist[2:])
        return yt_feed('https://www.youtube.com/feeds/videos.xml?playlist_id=' + playlist)
    items = yt_api('playlistItems', part='snippet,contentDetails', maxResults=50, playlistId=playlist)['items']
    items = [i for i in items if i['contentDetails'].get('videoPublishedAt')]   # skip private or deleted videos
    ids = [i['contentDetails']['videoId'] for i in items]
    stats = {v['id']: v for v in (yt_api('videos', part='statistics,contentDetails', id=','.join(ids))['items'] if ids else [])}
    return [{'id': i['contentDetails']['videoId'], 'title': i['snippet']['title'], 'published': i['contentDetails']['videoPublishedAt'][:10],
             'views': int(stats.get(i['contentDetails']['videoId'], {}).get('statistics', {}).get('viewCount', 0)),
             'duration': clock(stats.get(i['contentDetails']['videoId'], {}).get('contentDetails', {}).get('duration', ''))} for i in items]


def clock(iso):
    # PT2M57S -> 2:57, PT1H2M3S -> 1:02:03
    m = re.fullmatch(r'P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', iso or '')
    if not iso or not m:
        return ''
    h, mi, se = (int(x or 0) for x in m.groups())
    return f'{h}:{mi:02d}:{se:02d}' if h else f'{mi}:{se:02d}'


def main():
    old = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
    data = dict(old)
    problems = []

    def attempt(name, fn):
        try:
            data[name] = fn()
        except Exception as ex:  # keep the last good value
            problems.append(f'{name}: {type(ex).__name__}: {ex}')

    def tiffin():
        plates = []
        trailer = None
        for v in yt_videos(PLAYLISTS['tiffin']):
            m = re.search(r'தட்டு\s*(\d+)', v['title'])
            head = re.split(r'\s*\|\s*', v['title'])[0].strip()
            if m:
                plates.append({'n': int(m.group(1)), 'id': v['id'], 'title': head, 'published': v['published'], 'views': v['views']})
            else:
                trailer = {'id': v['id'], 'title': head}
        plates.sort(key=lambda p: p['n'])
        return {'total': 16, 'plates': plates, 'trailer': trailer}

    def paavam():
        eps = []
        for v in yt_videos(PLAYLISTS['paavam']):
            m = re.search(r'Ep\.?\s*(\d+)', v['title'])
            if m:
                eps.append({'n': int(m.group(1)), 'id': v['id'], 'title': re.split(r'\s*\|\s*', v['title'])[0].strip(), 'published': v['published'], 'duration': v.get('duration', '')})
        eps.sort(key=lambda p: p['n'])
        return {'episodes': eps}

    def latest():
        return yt_videos('UU' + CHANNEL[2:])[:8]   # the channel's uploads, newest first

    def medium():
        out = []
        for it in re.findall(r'<item>(.*?)</item>', get(MEDIUM), re.S):
            cd = lambda s: s.replace('<![CDATA[', '').replace(']]>', '')
            title = html.unescape(cd(re.search(r'<title>(.*?)</title>', it, re.S).group(1)))
            link = re.search(r'<link>(.*?)</link>', it, re.S).group(1).split('?')[0]
            date = datetime.datetime.strptime(re.search(r'<pubDate>(.*?)</pubDate>', it).group(1)[5:16], '%d %b %Y')
            body = re.search(r'<content:encoded>(.*?)</content:encoded>', it, re.S)
            text = re.sub(r'<[^>]+>', ' ', html.unescape(cd(body.group(1)))) if body else ''
            img = re.search(r'<img[^>]+src="https://cdn-images-1\.medium\.com/max/\d+/([^"]+)"', it)
            first = re.search(r'<h4[^>]*>(.*?)</h4>|<p[^>]*>(.*?)</p>', cd(body.group(1)) if body else '', re.S)
            blurb = html.unescape(re.sub(r'<[^>]+>', '', (first.group(1) or first.group(2)) if first else '')).strip()
            out.append({'title': title, 'link': link, 'date': date.strftime('%b %Y'), 'minutes': max(1, round(len(text.split()) / 230)),
                        'image': f'https://miro.medium.com/v2/resize:fit:900/format:jpeg/{img.group(1)}' if img else '', 'blurb': blurb[:220]})
        return out

    def channel():
        key = os.environ.get('YT_API_KEY')
        if key:
            st = json.loads(get(f'https://www.googleapis.com/youtube/v3/channels?part=statistics&id={CHANNEL}&key={key}'))['items'][0]['statistics']
            n = int(st['subscriberCount'])
            subs = f'{n / 1000:.1f}K'.replace('.0K', 'K') if n >= 1000 else str(n)
            return {'subscribers': subs, 'videos': int(st['videoCount']), 'source': 'YouTube Data API'}
        page = get(f'https://www.youtube.com/@{HANDLE}')
        m = re.search(r'"([\d.]+[KM]?) subscribers".{0,600}?"([\d,]+) videos"', page, re.S)   # the two counts sit together in the header
        if not m:
            raise ValueError('the channel page no longer shows the counts in the form expected; set YT_API_KEY')
        return {'subscribers': m.group(1), 'videos': int(m.group(2).replace(',', '')), 'source': 'channel page'}

    for name, fn in [('tiffin', tiffin), ('paavam', paavam), ('latest', latest), ('medium', medium), ('channel', channel)]:
        attempt(name, fn)
    data['updated'] = datetime.date.today().isoformat()
    data['problems'] = problems
    json.dump(data, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    t = data.get('tiffin', {})
    print(f"data.json written: {len(t.get('plates', []))} of {t.get('total', '?')} plates, {len(data.get('paavam', {}).get('episodes', []))} Paavam episodes, "
          f"{len(data.get('medium', []))} essays, channel {data.get('channel')}")
    for p in problems:
        print('  PROBLEM', p)
        if os.environ.get('GITHUB_ACTIONS'):
            print(f'::warning title=Live facts source kept its last good value::{p}')
    # One source failing is not a failed refresh: the others are fresh and the failed one keeps its last good value
    # (listed under "problems" in data.json). Fail the job only when every source failed, so nothing new was read.
    return 1 if len(problems) == 5 else 0


if __name__ == '__main__':
    sys.exit(main())
