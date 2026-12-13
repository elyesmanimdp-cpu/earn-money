"""Test d'accès aux sources de cours depuis les serveurs GitHub (rien n'est enregistré)."""
import io, urllib.request, urllib.error

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
      'Accept-Language': 'fr-FR,fr;q=0.9'}

def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
            b = r.read(); print(f'[OK {r.status}] {url} : {len(b)} octets'); return b
    except urllib.error.HTTPError as e:
        print(f'[ERREUR {e.code}] {url}')
    except Exception as e:
        print(f'[ERREUR] {url} : {e}')
    return None

get('https://fr.investing.com/equities/tunisia')
get('https://www.bvmt.com.tn/')
pdf = get('https://www.bvmt.com.tn/sites/default/files/bulletin/pdf/bull20261211.pdf')
if pdf:
    try:
        from pypdf import PdfReader
        rd = PdfReader(io.BytesIO(pdf))
        print('Pages :', len(rd.pages))
        for i, p in enumerate(rd.pages[:3]):
            t = p.extract_text() or ''
            print(f'===== PAGE {i+1} =====')
            print(t[:6000])
    except Exception as e:
        print('Lecture PDF impossible :', e)
